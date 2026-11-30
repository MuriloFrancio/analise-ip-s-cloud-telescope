#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Extrai indicadores POR IP de TODOS os PCAPs, sem amostragem.

Lê os PCAPs diretamente do ZIP (inclusive ZIP AES, com pyzipper).
Grava resultados transacionais por arquivo, com retomada segura.
Não presume que origem com poucos pacotes seja benigna ou maliciosa.

Depende do leitor já existente no projeto: `capturas.py` ou
`extrair_metricas_pcaps.py` (funções iterar_pcap e ler_campos).

Exemplo:
  py scripts/extrair_comportamento_populacao.py --zip data/raw/dataset3.zip \\
      --saida outputs/populacao --max-arquivos 30
  py scripts/extrair_comportamento_populacao.py --zip data/raw/dataset3.zip \\
      --saida outputs/populacao
  py scripts/extrair_comportamento_populacao.py --saida outputs/populacao --somente-resumir
"""
from __future__ import annotations

import argparse
from contextlib import closing
import gzip
import json
import os
from pathlib import Path
import sqlite3
import sys
import time
import zipfile

try:
    import pyzipper
except ImportError:
    pyzipper = None

# Reutilizamos o parser do repositório para manter a mesma interpretação de
# Ethernet, IPv4/IPv6, TCP/UDP/ICMP e fragmentação IP.
try:
    from capturas import iterar_pcap, ler_campos
except ImportError:
    try:
        from extrair_metricas_pcaps import iterar_pcap, ler_campos
    except ImportError as exc:
        raise SystemExit(
            "Leitor de PCAP ausente: mantenha este script junto de scripts/capturas.py "
            "ou scripts/extrair_metricas_pcaps.py do projeto."
        ) from exc

VERSAO = "1.0"
LIMITE_TS = 4102444800  # Até 2100-01-01; evita timestamps inválidos.


def banco_abrir(caminho: Path) -> sqlite3.Connection:
    caminho.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(caminho, timeout=120)
    con.execute("PRAGMA journal_mode=WAL")
    con.execute("PRAGMA synchronous=NORMAL")
    con.execute("PRAGMA busy_timeout=120000")
    con.execute("PRAGMA temp_store=FILE")
    con.executescript("""
    CREATE TABLE IF NOT EXISTS meta (chave TEXT PRIMARY KEY, valor TEXT NOT NULL);
    CREATE TABLE IF NOT EXISTS arquivos (
        arquivo TEXT PRIMARY KEY,
        status TEXT NOT NULL,
        pacotes_lidos INTEGER NOT NULL DEFAULT 0,
        pacotes_com_ip INTEGER NOT NULL DEFAULT 0,
        erro TEXT
    );
    CREATE TABLE IF NOT EXISTS origens (
        ip TEXT PRIMARY KEY,
        pacotes INTEGER NOT NULL DEFAULT 0,
        tcp INTEGER NOT NULL DEFAULT 0,
        udp INTEGER NOT NULL DEFAULT 0,
        icmp INTEGER NOT NULL DEFAULT 0,
        outros INTEGER NOT NULL DEFAULT 0,
        syn INTEGER NOT NULL DEFAULT 0,
        synack INTEGER NOT NULL DEFAULT 0,
        rst INTEGER NOT NULL DEFAULT 0,
        primeira_observacao REAL,
        ultima_observacao REAL
    );
    -- Presença por dia UTC: permite contar dias e medir intervalos exatos.
    CREATE TABLE IF NOT EXISTS ip_dias (
        ip TEXT NOT NULL, dia_epoch INTEGER NOT NULL,
        PRIMARY KEY(ip, dia_epoch)
    ) WITHOUT ROWID;
    -- DISTINCT (IP, protocolo, porta): diversidade global exata de TCP/UDP.
    CREATE TABLE IF NOT EXISTS ip_portas (
        ip TEXT NOT NULL, protocolo INTEGER NOT NULL, porta INTEGER NOT NULL,
        PRIMARY KEY(ip, protocolo, porta)
    ) WITHOUT ROWID;
    """)
    return con


def garantir_identidade(con, caminho_zip: Path, sem_portas: bool):
    st = caminho_zip.stat()
    identidade = json.dumps({
        "caminho": str(caminho_zip.resolve()), "tamanho": st.st_size,
        "modificado_ns": st.st_mtime_ns, "versao": VERSAO,
        "sem_portas": sem_portas,
    }, sort_keys=True)
    row = con.execute("SELECT valor FROM meta WHERE chave='identidade'").fetchone()
    if row and row[0] != identidade:
        raise ValueError("ZIP/configuração diferentes da execução anterior. Use outra --saida.")
    with con:
        con.execute("INSERT OR IGNORE INTO meta VALUES ('identidade',?)", (identidade,))


def acumular_packet(pacote, hora, linktype, origem, dias, portas):
    """Acumula métricas num lote em memória, não o pacote bruto."""
    protocolo, flags, _, _, _, porta_dest, versao, ip = ler_campos(pacote, linktype, True)
    if not ip or versao not in (4, 6):
        return False
    a = origem.get(ip)
    if a is None:
        # pacotes TCP UDP ICMP outros SYN SYNACK RST, timestamps minimo/maximo
        a = [0, 0, 0, 0, 0, 0, 0, 0, hora, hora]
        origem[ip] = a
    a[0] += 1
    if protocolo == 6:
        a[1] += 1
        a[5] += int(bool(flags & 2) and not bool(flags & 16))
        a[6] += int((flags & 18) == 18)
        a[7] += int(bool(flags & 4))
    elif protocolo == 17:
        a[2] += 1
    elif protocolo in (1, 58):
        a[3] += 1
    else:
        a[4] += 1
    if hora < a[8]:
        a[8] = hora
    if hora > a[9]:
        a[9] = hora
    dias.add((ip, int(hora // 86400)))
    if portas is not None and protocolo in (6, 17) and porta_dest >= 0:
        portas.add((ip, protocolo, porta_dest))
    return True


def salvar_lote(con, origem, dias, portas):
    """Insere lote na transação do PCAP; não faz COMMIT antecipado."""
    if origem:
        con.executemany("""
          INSERT INTO origens(ip,pacotes,tcp,udp,icmp,outros,syn,synack,rst,
                              primeira_observacao,ultima_observacao)
          VALUES (?,?,?,?,?,?,?,?,?,?,?)
          ON CONFLICT(ip) DO UPDATE SET
            pacotes=origens.pacotes+excluded.pacotes,
            tcp=origens.tcp+excluded.tcp,
            udp=origens.udp+excluded.udp,
            icmp=origens.icmp+excluded.icmp,
            outros=origens.outros+excluded.outros,
            syn=origens.syn+excluded.syn,
            synack=origens.synack+excluded.synack,
            rst=origens.rst+excluded.rst,
            primeira_observacao=MIN(origens.primeira_observacao, excluded.primeira_observacao),
            ultima_observacao=MAX(origens.ultima_observacao, excluded.ultima_observacao)
        """, ((ip, *v) for ip, v in origem.items()))
    if dias:
        con.executemany("INSERT OR IGNORE INTO ip_dias(ip,dia_epoch) VALUES (?,?)", dias)
    if portas:
        con.executemany("INSERT OR IGNORE INTO ip_portas(ip,protocolo,porta) VALUES (?,?,?)", portas)
    origem.clear()
    dias.clear()
    if portas is not None:
        portas.clear()


def processar_arquivo(con, z, info, senha, limite_lote, sem_portas):
    origem = {}
    dias = set()
    portas = None if sem_portas else set()
    lidos = com_ip = em_lote = 0
    # Transação POR ARQUIVO: falha ou Ctrl+C durante o PCAP não
    # contabiliza parcialmente o arquivo na população.
    con.execute("BEGIN IMMEDIATE")
    try:
        with z.open(info, pwd=senha.encode("utf-8") if senha else None) as bruto:
            fonte = gzip.GzipFile(fileobj=bruto, mode="rb") if info.filename.lower().endswith(".gz") else bruto
            with closing(fonte):
                for hora, linktype, pacote in iterar_pcap(fonte):
                    lidos += 1
                    if not 0 <= hora < LIMITE_TS:
                        continue
                    com_ip += int(acumular_packet(pacote, hora, linktype, origem, dias, portas))
                    em_lote += 1
                    if em_lote >= limite_lote:
                        salvar_lote(con, origem, dias, portas)
                        em_lote = 0
        salvar_lote(con, origem, dias, portas)
        con.execute("""INSERT INTO arquivos(arquivo,status,pacotes_lidos,pacotes_com_ip,erro)
                       VALUES (?,'ok',?,?,NULL)
                       ON CONFLICT(arquivo) DO UPDATE SET status='ok',
                       pacotes_lidos=excluded.pacotes_lidos,
                       pacotes_com_ip=excluded.pacotes_com_ip,erro=NULL""",
                    (info.filename, lidos, com_ip))
        con.commit()
        return lidos, com_ip
    except BaseException:
        con.rollback()
        raise


def processar_zip(args, con):
    if args.zip is None or not args.zip.is_file():
        raise ValueError("Informe --zip com caminho existente")
    garantir_identidade(con, args.zip, args.sem_portas)
    classe_zip = pyzipper.AESZipFile if pyzipper else zipfile.ZipFile
    with classe_zip(args.zip, "r", allowZip64=True) as z:
        arquivos = sorted((f for f in z.infolist() if not f.is_dir() and f.filename.lower().endswith((".pcap", ".pcap.gz"))), key=lambda i: i.filename)
        criptografados = any(f.flag_bits & 0x1 for f in arquivos)
        if criptografados and pyzipper is None:
            raise ValueError("ZIP protegido por senha: instale pyzipper (py -m pip install pyzipper).")
        if criptografados and not args.senha:
            raise ValueError("ZIP protegido: informe --senha ou a variável CLOUD_TELESCOPE_ZIP_PASSWORD.")
        concluidos = {r[0] for r in con.execute("SELECT arquivo FROM arquivos WHERE status='ok'")}
        restantes = [f for f in arquivos if f.filename not in concluidos]
        if args.max_arquivos:
            # Escolhe de forma espalhada pelo inventário; não é amostra para inferência.
            n = min(len(restantes), args.max_arquivos)
            restos = [restantes[round(i*(len(restantes)-1)/max(n-1,1))] for i in range(n)] if n > 1 else restantes[:n]
            restantes = restos
        print(f"PCAPs no ZIP: {len(arquivos):,} | concluídos: {len(concluidos):,} | novos: {len(restantes):,}", flush=True)
        if not pyzipper:
            print("Observação: ZIP AES requer pyzipper (py -m pip install pyzipper).", flush=True)
        inicio = time.monotonic()
        for i, info in enumerate(restantes, 1):
            try:
                lidos, com_ip = processar_arquivo(con, z, info, args.senha, args.lote_pacotes, args.sem_portas)
                if i <= 3 or i % args.relatorio_a_cada == 0:
                    print(f"[{i:,}/{len(restantes):,}] OK {lidos:,} pacotes ({com_ip:,} com IP) | {info.filename}", flush=True)
            except KeyboardInterrupt:
                print("Interrompido: arquivos OK ficam salvos; execute novamente com os mesmos parâmetros.", file=sys.stderr)
                return
            except Exception as exc:
                with con:
                    con.execute("""INSERT INTO arquivos(arquivo,status,erro)
                                   VALUES (?,'erro',?) ON CONFLICT(arquivo)
                                   DO UPDATE SET status='erro',erro=excluded.erro""",
                                (info.filename, str(exc)[:400]))
                print(f"ERRO {info.filename}: {exc}", file=sys.stderr, flush=True)
            if i % args.relatorio_a_cada == 0:
                dt = time.monotonic() - inicio
                print(f"  Progresso: {i:,}/{len(restantes):,} | {i/max(dt,1):.2f} PCAP/s", flush=True)
        ok = con.execute("SELECT COUNT(*) FROM arquivos WHERE status='ok'").fetchone()[0]
        erros = con.execute("SELECT COUNT(*) FROM arquivos WHERE status='erro'").fetchone()[0]
        print(f"Concluídos: {ok:,}/{len(arquivos):,} | erros: {erros:,}", flush=True)


def proximo(cursor):
    return next(cursor, None)


def resumir(con, pasta):
    """Junta os três índices, todos ordenados por IP, com consumo pequeno de RAM."""
    pasta.mkdir(parents=True, exist_ok=True)
    # Cria tabela do zero: qualquer reprocessamento fica refletido no resumo.
    with con:
        con.execute("DROP TABLE IF EXISTS origens_resumo")
        con.execute("""CREATE TABLE origens_resumo (
            ip TEXT PRIMARY KEY, pacotes INTEGER NOT NULL,
            tcp INTEGER NOT NULL, udp INTEGER NOT NULL,
            icmp INTEGER NOT NULL, outros INTEGER NOT NULL,
            syn INTEGER NOT NULL, synack INTEGER NOT NULL, rst INTEGER NOT NULL,
            primeira_observacao REAL, ultima_observacao REAL,
            dias_observados INTEGER NOT NULL,
            maior_intervalo_sem_observacao_dias INTEGER NOT NULL,
            portas_tcp_udp_distintas INTEGER NOT NULL,
            portas_tcp_distintas INTEGER NOT NULL,
            portas_udp_distintas INTEGER NOT NULL
        )""")
    origens_cur = iter(con.execute("""SELECT ip,pacotes,tcp,udp,icmp,outros,syn,synack,rst,
                              primeira_observacao,ultima_observacao
                              FROM origens ORDER BY ip"""))
    dias_cur = iter(con.execute("SELECT ip,dia_epoch FROM ip_dias ORDER BY ip,dia_epoch"))
    portas_cur = iter(con.execute("""SELECT ip,protocolo,COUNT(*) FROM ip_portas
                                 GROUP BY ip,protocolo ORDER BY ip,protocolo"""))
    dia = proximo(dias_cur)
    porta = proximo(portas_cur)
    inserir = []
    total = 0
    for r in origens_cur:
        ip = r[0]
        n_dias = 0
        maior_ausencia = 0
        anterior = None
        while dia is not None and dia[0] == ip:
            d = dia[1]
            if anterior is not None:
                maior_ausencia = max(maior_ausencia, d - anterior - 1)
            anterior = d
            n_dias += 1
            dia = proximo(dias_cur)
        n_tcp = n_udp = 0
        while porta is not None and porta[0] == ip:
            if porta[1] == 6:
                n_tcp = porta[2]
            elif porta[1] == 17:
                n_udp = porta[2]
            porta = proximo(portas_cur)
        inserir.append((*r, n_dias, maior_ausencia, n_tcp + n_udp, n_tcp, n_udp))
        if len(inserir) >= 5000:
            with con:
                con.executemany("INSERT INTO origens_resumo VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", inserir)
            total += len(inserir)
            inserir.clear()
            if total % 100000 == 0:
                print(f"Resumidos: {total:,} IPs", flush=True)
    if inserir:
        with con:
            con.executemany("INSERT INTO origens_resumo VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", inserir)
        total += len(inserir)
    ok, packets, parsed = con.execute("""SELECT COUNT(*),COALESCE(SUM(pacotes_lidos),0),
                                            COALESCE(SUM(pacotes_com_ip),0)
                                            FROM arquivos WHERE status='ok'""").fetchone()
    origens, pacotes = con.execute("SELECT COUNT(*), COALESCE(SUM(pacotes),0) FROM origens_resumo").fetchone()
    info = {"pcaps_ok": ok, "pacotes_pcaps": packets, "pacotes_com_ip": parsed,
            "origens_distintas": origens, "pacotes_origens": pacotes,
            "notas": ["Há apenas registros dos PCAPs concluídos com status ok.",
                      "Sem observação num dia não significa que o IP ficou inativo.",
                      "Intervalo sem observação é a quantidade de dias INTEIROS entre datas observadas.",
                      "Portas TCP/UDP globais são distintas por combinação IP, protocolo e porta."]}
    (pasta / "conferencia_populacao.json").write_text(json.dumps(info, indent=2, ensure_ascii=False), encoding="utf-8")
    print(json.dumps(info, indent=2, ensure_ascii=False))


def main():
    p = argparse.ArgumentParser(description="Extrai histórico comportamental completo por IP")
    p.add_argument("--zip", type=Path)
    p.add_argument("--saida", type=Path, default=Path("outputs/populacao"))
    p.add_argument("--senha", default=os.getenv("CLOUD_TELESCOPE_ZIP_PASSWORD", ""))
    p.add_argument("--max-arquivos", type=int, default=0)
    p.add_argument("--lote-pacotes", type=int, default=100000)
    p.add_argument("--relatorio-a-cada", type=int, default=25)
    p.add_argument("--sem-portas", action="store_true", help="Economiza armazenamento, mas impossibilita analisar diversidade de portas")
    p.add_argument("--somente-resumir", action="store_true", help="Gera origens_resumo a partir das tabelas já processadas")
    args = p.parse_args()
    if args.max_arquivos < 0 or args.lote_pacotes < 1 or args.relatorio_a_cada < 1:
        p.error("Parâmetros numéricos inválidos")
    args.saida.mkdir(parents=True, exist_ok=True)
    con = banco_abrir(args.saida / "populacao.sqlite")
    try:
        if not args.somente_resumir:
            if not args.zip:
                p.error("Informe --zip, ou utilize --somente-resumir")
            processar_zip(args, con)
        resumir(con, args.saida)
    except ValueError as exc:
        p.error(str(exc))
    finally:
        con.close()


if __name__ == "__main__":
    main()
