#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Agrega tráfego de TODOS os PCAPs por região AWS de DESTINO, dia UTC e classe.

Não armazena os pacotes brutos. Mantém contagens por porta/dia/região e
presenças distintas (IP, região, dia) e (IP, região) para calcular IPs exatos.
Também guarda o sensor observado por dia para taxas por sensor-dia.

Requer o leitor original do projeto: capturas.py ou extrair_metricas_pcaps.py
(com a função `iterar_pcap`). Compatível com retomada por PCAP e ZIP AES.

As classes B1/B2/M/A são definidas PELO TOTAL global por IP na população
completa. Isso é uma classificação retrospectiva, não preditiva.
"""
from __future__ import annotations

import argparse
from collections import Counter
from contextlib import closing
from datetime import datetime, timezone
import gzip
import hashlib
import ipaddress
import json
import os
from pathlib import Path
import re
import sqlite3
import struct
import sys
import time
import zipfile

try:
    import pyzipper
except ImportError:
    pyzipper = None

try:
    from capturas import iterar_pcap
except ImportError:
    try:
        from extrair_metricas_pcaps import iterar_pcap
    except ImportError as exc:
        raise SystemExit(
            "Coloque este arquivo junto de scripts/capturas.py ou "
            "scripts/extrair_metricas_pcaps.py"
        ) from exc

VERSAO = '1.1'
REGEX_NOME = re.compile(
    r'^(?P<zona>.+)-(?P<sensor>(?:\d{1,3}\.){3}\d{1,3})-'
    r'(?P<data>20\d{6})-(?P<hora>\d{4})\.pcap(?:\.gz)?$', re.I
)
CLASSES = ('B1', 'B2', 'M', 'A')
PROTO_NOMES = {6: 'TCP', 17: 'UDP', 1: 'ICMP'}


def classe(n):
    if n == 1: return 'B1'
    if 2 <= n <= 9: return 'B2'
    if 10 <= n <= 999: return 'M'
    if n >= 1000: return 'A'
    raise ValueError(f'Contagem inválida no banco: {n}')


def metadata_pcap(nome):
    m = REGEX_NOME.fullmatch(Path(nome).name)
    if not m:
        raise ValueError(f'Nome incompatível com convenção AWS: {nome}')
    zona = m['zona']
    regiao = re.sub(r'[a-z]$', '', zona)
    if not re.search(r'-\d+$', regiao):
        raise ValueError(f'Zona inesperada: {zona}')
    return regiao, zona, m['sensor']


def campos_ipv4(dados: bytes, linktype: int):
    """Decodificação mínima de IPv4, protocolo, porta DESTINO e SYN.

    Fragmentos com offset >0 não têm porta atribuível com segurança.
    Retorna (ip_origem_bytes, protocolo_str, porta_int/-1, eh_syn_int) ou None.
    Aceita os mesmos linktypes IPv4 comuns do leitor de capturas.
    """
    n = len(dados)
    if linktype == 1:     # Ethernet com tags VLAN opcionais
        if n < 14: return None
        tipo, off = struct.unpack_from('!H', dados, 12)[0], 14
        while tipo in (0x8100, 0x88a8, 0x9100):
            if n < off + 4: return None
            tipo = struct.unpack_from('!H', dados, off + 2)[0]
            off += 4
        if tipo != 0x0800: return None
    elif linktype == 101:  # RAW IPv4
        off = 0
    elif linktype == 113:  # Linux cooked v1
        if n < 16 or struct.unpack_from('!H', dados, 14)[0] != 0x0800:
            return None
        off = 16
    elif linktype == 276:  # Linux cooked v2
        if n < 20 or struct.unpack_from('!H', dados, 0)[0] != 0x0800:
            return None
        off = 20
    else:
        return None
    if n < off + 20 or dados[off] >> 4 != 4: return None
    ihl = (dados[off] & 15) * 4
    if ihl < 20 or n < off + ihl: return None
    proto_id = dados[off + 9]
    proto = PROTO_NOMES.get(proto_id, f'OUTRO_{proto_id}')
    flags_fragment = struct.unpack_from('!H', dados, off + 6)[0]
    # Offset (13 bits) == 0 => primeiro fragmento; portas TCP/UDP presentes.
    primeiro_fragmento = (flags_fragment & 0x1FFF) == 0
    porta, syn = -1, 0
    inicio_transporte = off + ihl
    if primeiro_fragmento and proto_id in (6, 17) and n >= inicio_transporte + 4:
        porta = struct.unpack_from('!H', dados, inicio_transporte + 2)[0]
        if proto_id == 6 and n >= inicio_transporte + 14:
            flags = dados[inicio_transporte + 13]
            syn = int(bool(flags & 2) and not bool(flags & 16))
    return dados[off + 12:off + 16], proto, porta, syn


def carregar_classes(banco: Path):
    """Carrega classes dos endereços IPv4 do banco de população.

    Alguns registros da população podem ser IPv6. Como a análise regional
    abaixo só decodifica IPv4, esses endereços são contabilizados e ignorados,
    sem interromper a execução ou fingir que foram processados.
    """
    if not banco.is_file():
        raise FileNotFoundError(banco)
    classes, hashpop = {}, hashlib.sha256()
    ipv6_ips = 0
    ipv6_pacotes_populacao = 0
    with closing(sqlite3.connect(banco.resolve().as_uri() + '?mode=ro', uri=True)) as con:
        nomes = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if 'origens' not in nomes:
            raise ValueError('Falta tabela origens no populacao.sqlite')
        pcaps = con.execute("SELECT COUNT(*) FROM arquivos WHERE status='ok'").fetchone()[0]
        for ip, pacotes in con.execute('SELECT ip,pacotes FROM origens ORDER BY ip'):
            endereco = ipaddress.ip_address(ip)
            if endereco.version == 6:
                ipv6_ips += 1
                ipv6_pacotes_populacao += int(pacotes)
                continue
            packed = endereco.packed
            cl = classe(int(pacotes))
            classes[packed] = cl
            hashpop.update(packed + cl.encode('ascii'))
    print(f'População carregada: {len(classes):,} IPv4; PCAPs auditados: {pcaps:,}', flush=True)
    if ipv6_ips:
        print(f'AVISO: {ipv6_ips:,} origens IPv6 ({ipv6_pacotes_populacao:,} pacotes na população) '
              'não serão analisadas pelo extrator regional IPv4.', flush=True)
    return classes, hashpop.hexdigest(), pcaps, ipv6_ips, ipv6_pacotes_populacao


def conectar_saida(banco: Path, identidade: dict):
    banco.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(banco, timeout=120)
    con.execute('PRAGMA journal_mode=WAL')
    con.execute('PRAGMA synchronous=NORMAL')
    con.execute('PRAGMA busy_timeout=120000')
    con.execute('PRAGMA temp_store=FILE')
    con.executescript('''
    CREATE TABLE IF NOT EXISTS meta (chave TEXT PRIMARY KEY, valor TEXT NOT NULL);
    CREATE TABLE IF NOT EXISTS arquivos (
        arquivo TEXT PRIMARY KEY, status TEXT NOT NULL, regiao TEXT,
        pacotes_lidos INTEGER NOT NULL DEFAULT 0,
        pacotes_ipv4 INTEGER NOT NULL DEFAULT 0,
        pacotes_sem_classe INTEGER NOT NULL DEFAULT 0, erro TEXT
    );
    CREATE TABLE IF NOT EXISTS diario (
        regiao TEXT NOT NULL, dia TEXT NOT NULL, classe TEXT NOT NULL,
        pacotes INTEGER NOT NULL, tcp INTEGER NOT NULL, udp INTEGER NOT NULL,
        icmp INTEGER NOT NULL, outros INTEGER NOT NULL,
        PRIMARY KEY (regiao,dia,classe)
    ) WITHOUT ROWID;
    CREATE TABLE IF NOT EXISTS portas_diarias (
        regiao TEXT NOT NULL, dia TEXT NOT NULL, classe TEXT NOT NULL,
        protocolo TEXT NOT NULL, porta INTEGER NOT NULL,
        pacotes INTEGER NOT NULL, tcp_syn INTEGER NOT NULL,
        PRIMARY KEY (regiao,dia,classe,protocolo,porta)
    ) WITHOUT ROWID;
    -- Presença exata: IP só é contado uma vez por região e dia.
    CREATE TABLE IF NOT EXISTS ip_regiao_dia (
        ip BLOB NOT NULL, regiao TEXT NOT NULL, dia TEXT NOT NULL,
        classe TEXT NOT NULL, prefixo24 BLOB NOT NULL,
        PRIMARY KEY (ip,regiao,dia)
    ) WITHOUT ROWID;
    CREATE TABLE IF NOT EXISTS ip_regiao (
        ip BLOB NOT NULL, regiao TEXT NOT NULL, classe TEXT NOT NULL,
        prefixo24 BLOB NOT NULL,
        PRIMARY KEY (ip,regiao)
    ) WITHOUT ROWID;
    CREATE TABLE IF NOT EXISTS sensor_dia (
        regiao TEXT NOT NULL, dia TEXT NOT NULL, sensor TEXT NOT NULL,
        PRIMARY KEY (regiao,dia,sensor)
    ) WITHOUT ROWID;
    ''')
    texto = json.dumps(identidade, sort_keys=True, ensure_ascii=False)
    anterior = con.execute("SELECT valor FROM meta WHERE chave='identidade'").fetchone()
    if anterior and anterior[0] != texto:
        con.close()
        raise ValueError('ZIP ou população mudou. Use outra pasta --saida.')
    with con:
        con.execute("INSERT OR IGNORE INTO meta VALUES ('identidade',?)", (texto,))
    return con


def gravar_buffer(con, regiao, sensor, contagem_dia, contagem_portas, ips_dias, ips_regiao, sensor_dias):
    """Lotes pertencem à transação aberta do PCAP: falha -> ROLLBACK."""
    if contagem_dia:
        con.executemany('''INSERT INTO diario VALUES (?,?,?,?,?,?,?,?)
          ON CONFLICT(regiao,dia,classe) DO UPDATE SET
          pacotes=pacotes+excluded.pacotes, tcp=tcp+excluded.tcp,
          udp=udp+excluded.udp,icmp=icmp+excluded.icmp,outros=outros+excluded.outros''',
          ((regiao,dia,cl,n,tc,ud,ic,ou)
           for (dia,cl),(n,tc,ud,ic,ou) in contagem_dia.items()))
    if contagem_portas:
        con.executemany('''INSERT INTO portas_diarias VALUES (?,?,?,?,?,?,?)
          ON CONFLICT(regiao,dia,classe,protocolo,porta) DO UPDATE SET
          pacotes=pacotes+excluded.pacotes,tcp_syn=tcp_syn+excluded.tcp_syn''',
          ((regiao,dia,cl,p,porta,n,syn)
           for (dia,cl,p,porta),(n,syn) in contagem_portas.items()))
    if ips_dias:
        con.executemany('INSERT OR IGNORE INTO ip_regiao_dia VALUES (?,?,?,?,?)',
                        ((ip,regiao,dia,cl,ip[:3]) for ip,dia,cl in ips_dias))
    if ips_regiao:
        con.executemany('INSERT OR IGNORE INTO ip_regiao VALUES (?,?,?,?)',
                        ((ip,regiao,cl,ip[:3]) for ip,cl in ips_regiao))
    if sensor_dias:
        con.executemany('INSERT OR IGNORE INTO sensor_dia VALUES (?,?,?)',
                        ((regiao,dia,sensor) for dia in sensor_dias))
    contagem_dia.clear(); contagem_portas.clear(); ips_dias.clear()
    ips_regiao.clear(); sensor_dias.clear()


def processar_pcap(con, z, info, senha: str, classes, lote: int):
    regiao, zona, sensor = metadata_pcap(info.filename)
    contagem_dia, contagem_portas = {}, {}
    ips_dias, ips_regiao, sensor_dias = set(), set(), set()
    lidos = ipv4 = desconhecidos = n_lote = 0
    cache_dia = {}
    con.execute('BEGIN IMMEDIATE')
    try:
        with z.open(info, pwd=senha.encode('utf-8') if senha else None) as bruto:
            fonte = gzip.GzipFile(fileobj=bruto, mode='rb') if info.filename.lower().endswith('.gz') else bruto
            with closing(fonte):
                for timestamp, linktype, frame in iterar_pcap(fonte):
                    lidos += 1
                    if not (0 <= timestamp < 4102444800):
                        desconhecidos += 1
                        continue
                    campos = campos_ipv4(frame, linktype)
                    if campos is None:
                        desconhecidos += 1
                        continue
                    ip, protocolo, porta, syn = campos
                    ipv4 += 1
                    cl = classes.get(ip)
                    if cl is None:
                        desconhecidos += 1
                        continue
                    dia_num = int(timestamp // 86400)
                    dia = cache_dia.get(dia_num)
                    if dia is None:
                        dia = datetime.fromtimestamp(dia_num*86400, timezone.utc).date().isoformat()
                        cache_dia[dia_num] = dia
                    k = (dia, cl)
                    a = contagem_dia.get(k)
                    if a is None:
                        a = [0,0,0,0,0]
                        contagem_dia[k] = a
                    a[0] += 1
                    a[{'TCP':1, 'UDP':2, 'ICMP':3}.get(protocolo,4)] += 1
                    pk = (dia,cl,protocolo,porta)
                    p = contagem_portas.get(pk)
                    if p is None:
                        p = [0,0]
                        contagem_portas[pk] = p
                    p[0] += 1; p[1] += syn
                    ips_dias.add((ip,dia,cl))
                    ips_regiao.add((ip,cl))
                    sensor_dias.add(dia)
                    n_lote += 1
                    if n_lote >= lote:
                        gravar_buffer(con,regiao,sensor,contagem_dia,contagem_portas,
                                      ips_dias,ips_regiao,sensor_dias)
                        n_lote = 0
        gravar_buffer(con,regiao,sensor,contagem_dia,contagem_portas,
                      ips_dias,ips_regiao,sensor_dias)
        con.execute('''INSERT INTO arquivos(arquivo,status,regiao,pacotes_lidos,pacotes_ipv4,pacotes_sem_classe,erro)
          VALUES (?,'ok',?,?,?,?,NULL) ON CONFLICT(arquivo) DO UPDATE SET
          status='ok', regiao=excluded.regiao,pacotes_lidos=excluded.pacotes_lidos,
          pacotes_ipv4=excluded.pacotes_ipv4,
          pacotes_sem_classe=excluded.pacotes_sem_classe,erro=NULL''',
          (info.filename,regiao,lidos,ipv4,desconhecidos))
        con.commit()
        return lidos, ipv4, desconhecidos
    except BaseException:
        con.rollback()
        raise


def executar(args):
    if not args.zip.is_file(): raise FileNotFoundError(args.zip)
    classes, hashpop, pcaps_auditados, ipv6_ips, ipv6_pacotes_populacao = carregar_classes(args.banco_populacao)
    if pcaps_auditados != 21326:
        print(f'AVISO: população tem {pcaps_auditados} PCAPs concluídos (esperado 21.326)', file=sys.stderr)
    st = args.zip.stat()
    identidade = {
        'zip': str(args.zip.resolve()), 'tamanho': st.st_size,
        'modificado_ns': st.st_mtime_ns, 'hash_populacao': hashpop,
        'versao': VERSAO, 'classes': ['B1=1','B2=2-9','M=10-999','A>=1000'], 'familia_ip': 'IPv4'
    }
    saida = args.saida
    saida.mkdir(parents=True,exist_ok=True)
    with closing(conectar_saida(saida/'regional.sqlite', identidade)) as con:
        tipo = pyzipper.AESZipFile if pyzipper is not None else zipfile.ZipFile
        with tipo(args.zip,'r',allowZip64=True) as z:
            infos = sorted((i for i in z.infolist()
                            if not i.is_dir() and i.filename.lower().endswith(('.pcap','.pcap.gz'))),
                           key=lambda x:x.filename)
            if any(i.flag_bits & 1 for i in infos) and pyzipper is None:
                raise RuntimeError('ZIP AES requer pyzipper: py -m pip install pyzipper')
            if any(i.flag_bits & 1 for i in infos) and not args.senha:
                raise RuntimeError('ZIP criptografado: forneça --senha ou CLOUD_TELESCOPE_ZIP_PASSWORD')
            completados = {r[0] for r in con.execute("SELECT arquivo FROM arquivos WHERE status='ok'")}
            novos = [i for i in infos if i.filename not in completados]
            if args.max_arquivos: novos = novos[:args.max_arquivos]
            print(f'ZIP: {len(infos):,} PCAPs; concluídos: {len(completados):,}; novos: {len(novos):,}', flush=True)
            ti = time.monotonic()
            for idx, info in enumerate(novos,1):
                try:
                    n,ipv4,err = processar_pcap(con,z,info,args.senha,classes,args.lote)
                    if idx <= 3 or idx % args.relatorio_a_cada == 0:
                        print(f'[{idx:,}/{len(novos):,}] {info.filename} | pacotes={n:,} IP={ipv4:,} sem classificação={err:,}', flush=True)
                except KeyboardInterrupt:
                    print('Interrompido; execução pode continuar do último PCAP OK.',file=sys.stderr)
                    break
                except Exception as exc:
                    with con:
                        con.execute('''INSERT INTO arquivos(arquivo,status,erro) VALUES (?,'erro',?)
                            ON CONFLICT(arquivo) DO UPDATE SET status='erro',erro=excluded.erro''',
                            (info.filename,str(exc)[:500]))
                    print(f'ERRO em {info.filename}: {exc}',file=sys.stderr)
                if idx % args.relatorio_a_cada == 0:
                    print(f'  Ritmo: {idx / max(.01,time.monotonic()-ti):.2f} PCAPs/s',flush=True)
            resumo = {
                'pcaps_zip':len(infos),
                'origens_ipv4_carregadas':len(classes),
                'origens_ipv6_excluidas':ipv6_ips,
                'pacotes_ipv6_populacao_excluidos':ipv6_pacotes_populacao,
                'pcaps_ok':con.execute("SELECT COUNT(*) FROM arquivos WHERE status='ok'").fetchone()[0],
                'pcaps_erro':con.execute("SELECT COUNT(*) FROM arquivos WHERE status='erro'").fetchone()[0],
                'pacotes_lidos':con.execute('SELECT COALESCE(SUM(pacotes_lidos),0) FROM arquivos WHERE status=\'ok\'').fetchone()[0],
                'pacotes_ipv4':con.execute('SELECT COALESCE(SUM(pacotes_ipv4),0) FROM arquivos WHERE status=\'ok\'').fetchone()[0],
                'pacotes_sem_classe_ou_parse':con.execute('SELECT COALESCE(SUM(pacotes_sem_classe),0) FROM arquivos WHERE status=\'ok\'').fetchone()[0],
                'parcial':True,
                'notas':['Região AWS identifica DESTINO.',
                         'Classes baseadas no volume GLOBAL durante toda a coleta.',
                         'Somente IPv4; endereços IPv6 na população são registrados como excluídos.',
                         'IP/dia/região é distinto por combinação, podendo aparecer em mais de uma região.',
                         'Portas em portas_diarias são PACOTES, não IPs distintos.',
                         'Sensor-dia é aproximação de cobertura, não uptime exato.']
            }
            resumo['parcial']=not (resumo['pcaps_ok']==len(infos) and resumo['pcaps_erro']==0)
            (saida/'conferencia_regional.json').write_text(json.dumps(resumo,indent=2,ensure_ascii=False),encoding='utf-8')
            print(json.dumps(resumo,indent=2,ensure_ascii=False),flush=True)


def main():
    p=argparse.ArgumentParser(description='Agregação regional Cloud Telescope B1/B2/M/A')
    p.add_argument('--zip',type=Path,required=True)
    p.add_argument('--banco-populacao',type=Path,required=True)
    p.add_argument('--saida',type=Path,default=Path('outputs/analise_regional'))
    p.add_argument('--senha',default=os.getenv('CLOUD_TELESCOPE_ZIP_PASSWORD',''))
    p.add_argument('--max-arquivos',type=int,default=0)
    p.add_argument('--lote',type=int,default=50000,help='Pacotes por lote gravado na transação (padrão: 50 mil)')
    p.add_argument('--relatorio-a-cada',type=int,default=100)
    a=p.parse_args()
    if a.lote<100 or a.relatorio_a_cada<1 or a.max_arquivos<0: p.error('Parâmetros numéricos inválidos')
    executar(a)

if __name__=='__main__':
    main()
