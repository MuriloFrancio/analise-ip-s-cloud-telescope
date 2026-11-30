#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Associa cada IP B1 ao sensor/Regiao AWS que recebeu seu UNICO pacote.

B1 = IP de origem com pacotes=1 em toda a populacao do Cloud Telescope.
A tabela origens do populacao.sqlite define essa classificacao.

O programa relê o ZIP de PCAPs sem extraí-lo permanentemente: extrai apenas
origens IPv4 de cada frame e só decodifica portas/flags para IPs B1.
Cada PCAP e salvo em uma transacao SQLite, permitindo retomada segura.

IMPORTANTE: regiao AWS e localidade do SENSOR DE DESTINO, nao do IP de origem.
"""
from __future__ import annotations

import argparse
from contextlib import closing
import csv
from datetime import datetime, timezone
import gzip
import hashlib
import ipaddress
import json
import os
from pathlib import Path
import re
import sqlite3
import sys
import time
import zipfile

try:
    import pyzipper
except ImportError:
    pyzipper = None

try:
    from capturas import iterar_pcap, ler_campos
except ImportError:
    try:
        from extrair_metricas_pcaps import iterar_pcap, ler_campos
    except ImportError as exc:
        raise SystemExit("Coloque este script junto de capturas.py ou extrair_metricas_pcaps.py") from exc

VERSAO = "1.0"
NOME_PCAP = re.compile(r"^(?P<zona>.+)-(?P<sensor>(?:\d{1,3}\.){3}\d{1,3})-(?P<data>20\d{6})-(?P<hora>\d{4})\.pcap(?:\.gz)?$", re.I)
FOCOS_PADRAO = ("112.94.189.0/24", "201.238.32.0/24", "181.34.6.0/24")


def meta_arquivo(nome: str):
    m = NOME_PCAP.match(Path(nome).name)
    if not m:
        raise ValueError(f"Nome de PCAP nao segue o padrao AWS esperado: {nome}")
    zona = m.group("zona")
    regiao = re.sub(r"[a-z]$", "", zona)
    if not re.match(r"^.+-\d+$", regiao):
        raise ValueError(f"Nao foi possivel extrair regiao da zona {zona}")
    return regiao, zona, m.group("sensor")


def origem_ipv4_rapida(dados: bytes, linktype: int):
    """Somente IPv4 origem/destino, sem instanciar ipaddress para cada frame.

    Retorna duas strings binarias de 4 bytes (origem, destino) ou None.
    Suporta Ethernet/VLAN, RAW IP, Linux cooked v1/v2 conforme leitor do projeto.
    """
    n = len(dados)
    if linktype == 1:
        if n < 14:
            return None
        tipo = (dados[12] << 8) | dados[13]
        inicio = 14
        while tipo in (0x8100, 0x88a8, 0x9100):
            if n < inicio + 4:
                return None
            tipo = (dados[inicio + 2] << 8) | dados[inicio + 3]
            inicio += 4
        if tipo != 0x0800:
            return None
    elif linktype == 101:
        inicio = 0
    elif linktype == 113:
        inicio = 16
    elif linktype == 276:
        inicio = 20
    else:
        return None
    if n < inicio + 20 or dados[inicio] >> 4 != 4:
        return None
    ihl = (dados[inicio] & 15) * 4
    if ihl < 20 or n < inicio + ihl:
        return None
    return dados[inicio + 12:inicio + 16], dados[inicio + 16:inicio + 20]


def carregar_b1(caminho: Path):
    if not caminho.is_file():
        raise FileNotFoundError(f"Banco de populacao nao encontrado: {caminho}")
    uri = caminho.resolve().as_uri() + "?mode=ro"
    b1 = {}
    h = hashlib.sha256()
    with closing(sqlite3.connect(uri, uri=True)) as con:
        # IPs sao ordenados para verificacao consistente em retomadas.
        cursor = con.execute("SELECT ip FROM origens WHERE pacotes=1 ORDER BY ip")
        for (ip,) in cursor:
            addr = ipaddress.ip_address(ip)
            if addr.version != 4:
                raise ValueError("Encontrado B1 IPv6; esta versao atende apenas IPv4. Nao omita silenciosamente.")
            b1[addr.packed] = ip
            h.update(addr.packed)
    if not b1:
        raise ValueError("Nenhum IP B1 encontrado na tabela origens")
    return b1, h.hexdigest()


def abrir_saida(caminho: Path, identidade: dict):
    caminho.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(caminho, timeout=120)
    con.execute("PRAGMA journal_mode=WAL")
    con.execute("PRAGMA synchronous=NORMAL")
    con.execute("PRAGMA busy_timeout=120000")
    con.executescript("""
    CREATE TABLE IF NOT EXISTS meta (chave TEXT PRIMARY KEY, valor TEXT NOT NULL);
    CREATE TABLE IF NOT EXISTS arquivos (
        arquivo TEXT PRIMARY KEY, status TEXT NOT NULL, regiao TEXT,
        pacotes_lidos INTEGER DEFAULT 0, b1_encontrados INTEGER DEFAULT 0, erro TEXT
    );
    CREATE TABLE IF NOT EXISTS eventos (
        ip_origem TEXT PRIMARY KEY,
        bloco_24 TEXT NOT NULL, timestamp_utc TEXT NOT NULL,
        dia_utc TEXT NOT NULL, mes_utc TEXT NOT NULL,
        regiao_aws TEXT NOT NULL, zona_aws TEXT NOT NULL,
        sensor_publico_nome TEXT NOT NULL,
        ip_destino_capturado TEXT NOT NULL,
        protocolo TEXT NOT NULL, porta_origem INTEGER, porta_destino INTEGER,
        tcp_flags INTEGER, icmp_tipo INTEGER, icmp_codigo INTEGER,
        tamanho_capturado INTEGER NOT NULL,
        arquivo TEXT NOT NULL
    );
    CREATE INDEX IF NOT EXISTS idx_eventos_regiao ON eventos(regiao_aws);
    CREATE INDEX IF NOT EXISTS idx_eventos_bloco ON eventos(bloco_24);
    CREATE INDEX IF NOT EXISTS idx_eventos_dia ON eventos(dia_utc);
    CREATE INDEX IF NOT EXISTS idx_eventos_porta ON eventos(protocolo,porta_destino);
    """)
    identidade_str = json.dumps(identidade, sort_keys=True, ensure_ascii=False)
    row = con.execute("SELECT valor FROM meta WHERE chave='identidade'").fetchone()
    if row and row[0] != identidade_str:
        con.close()
        raise ValueError("ZIP, populacao B1 ou versao diferentes dos dados salvos. Use outra --saida.")
    with con:
        con.execute("INSERT OR IGNORE INTO meta(chave,valor) VALUES ('identidade',?)", (identidade_str,))
    return con


def linha_evento(ip: str, ip_destino: bytes, hora: float, linktype: int, pacote: bytes,
                  arquivo: str, regiao: str, zona: str, sensor: str):
    protocolo, flags, icmp_tipo, icmp_codigo, porta_origem, porta_destino, versao, ip_decodificado = ler_campos(pacote, linktype, True)
    if ip_decodificado != ip or versao != 4:
        raise RuntimeError(f"Parser lento e rapido discordam no arquivo {arquivo}: {ip} vs {ip_decodificado}")
    dt = datetime.fromtimestamp(hora, tz=timezone.utc)
    cidr = str(ipaddress.IPv4Network((int(ipaddress.IPv4Address(ip)), 24), strict=False))
    nome_proto = {6: "TCP", 17: "UDP", 1: "ICMP"}.get(protocolo, f"OUTRO_{protocolo}")
    return (
        ip, cidr, dt.isoformat(timespec="microseconds"), dt.date().isoformat(),
        dt.strftime("%Y-%m"), regiao, zona, sensor, str(ipaddress.IPv4Address(ip_destino)),
        nome_proto, porta_origem if porta_origem >= 0 else None,
        porta_destino if porta_destino >= 0 else None,
        flags if protocolo == 6 else None,
        icmp_tipo if icmp_tipo >= 0 else None,
        icmp_codigo if icmp_codigo >= 0 else None,
        len(pacote), arquivo
    )


def processar(con, z, info, senha, b1, regiao, zona, sensor):
    # Nenhuma alteracao do PCAP fica parcialmente comprometida no banco.
    linhas = []
    total = 0
    encontrados = 0
    con.execute("BEGIN IMMEDIATE")
    try:
        with z.open(info, pwd=senha.encode("utf-8") if senha else None) as bruto:
            fonte = gzip.GzipFile(fileobj=bruto, mode="rb") if info.filename.lower().endswith(".gz") else bruto
            with closing(fonte):
                for hora, linktype, pacote in iterar_pcap(fonte):
                    total += 1
                    if not 0 <= hora < 4102444800:
                        continue
                    ips = origem_ipv4_rapida(pacote, linktype)
                    if ips is None:
                        continue
                    ip = b1.get(ips[0])
                    if ip is None:
                        continue
                    linhas.append(linha_evento(ip, ips[1], hora, linktype, pacote,
                                              info.filename, regiao, zona, sensor))
                    encontrados += 1
                    if len(linhas) >= 2500:
                        con.executemany("INSERT INTO eventos VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", linhas)
                        linhas.clear()
        if linhas:
            con.executemany("INSERT INTO eventos VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", linhas)
        # UNIQUE de IP evita perder silenciosamente inconsistencia com B1 global.
        con.execute("""INSERT INTO arquivos(arquivo,status,regiao,pacotes_lidos,b1_encontrados,erro)
                       VALUES (?,'ok',?,?,?,NULL)
                       ON CONFLICT(arquivo) DO UPDATE SET status='ok',regiao=excluded.regiao,
                         pacotes_lidos=excluded.pacotes_lidos,b1_encontrados=excluded.b1_encontrados,erro=NULL""",
                    (info.filename, regiao, total, encontrados))
        con.commit()
        return total, encontrados
    except BaseException:
        con.rollback()
        raise


def executar_zip(args, con, b1):
    classe_zip = pyzipper.AESZipFile if pyzipper is not None else zipfile.ZipFile
    with classe_zip(args.zip, "r", allowZip64=True) as z:
        infos = sorted((i for i in z.infolist() if not i.is_dir() and i.filename.lower().endswith((".pcap", ".pcap.gz"))), key=lambda i: i.filename)
        if any(i.flag_bits & 1 for i in infos) and not pyzipper:
            raise RuntimeError("ZIP criptografado: instale pyzipper (py -m pip install pyzipper)")
        if any(i.flag_bits & 1 for i in infos) and not args.senha:
            raise RuntimeError("ZIP criptografado: informe --senha ou CLOUD_TELESCOPE_ZIP_PASSWORD")
        vistos = {r[0] for r in con.execute("SELECT arquivo FROM arquivos WHERE status='ok'")}
        faltantes = [i for i in infos if i.filename not in vistos]
        if args.max_arquivos:
            faltantes = faltantes[:args.max_arquivos]
        print(f"PCAPs no ZIP: {len(infos):,}; concluidos anteriormente: {len(vistos):,}; novos: {len(faltantes):,}", flush=True)
        inicio = time.monotonic()
        for pos, info in enumerate(faltantes, 1):
            try:
                regiao, zona, sensor = meta_arquivo(info.filename)
                n, m = processar(con, z, info, args.senha, b1, regiao, zona, sensor)
                if pos <= 3 or pos % args.relatorio_a_cada == 0:
                    print(f"[{pos:,}/{len(faltantes):,}] {info.filename} | pacotes={n:,} B1={m:,}", flush=True)
            except KeyboardInterrupt:
                print("Interrompido com Ctrl+C; o proximo inicio retoma os PCAPs concluidos.", file=sys.stderr)
                break
            except Exception as exc:
                with con:
                    con.execute("INSERT INTO arquivos(arquivo,status,erro) VALUES (?,'erro',?) ON CONFLICT(arquivo) DO UPDATE SET status='erro',erro=excluded.erro", (info.filename, str(exc)[:300]))
                print(f"ERRO em {info.filename}: {exc}", file=sys.stderr)
            if pos % args.relatorio_a_cada == 0:
                print(f"  Velocidade {pos/max(.01, time.monotonic()-inicio):.2f} PCAPs/s", flush=True)
        return len(infos)


def salvar_csv(caminho, cabecalho, linhas):
    with caminho.open("w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(cabecalho)
        w.writerows(linhas)


def exportar(con, pasta: Path, total_b1: int, total_arquivos_zip: int | None, focos):
    """Gerar agregados regionais sem descartar observacoes pouco frequentes."""
    pasta.mkdir(parents=True, exist_ok=True)
    total = con.execute("SELECT COUNT(*) FROM eventos").fetchone()[0]
    completos = con.execute("SELECT COUNT(*) FROM arquivos WHERE status='ok'").fetchone()[0]
    erros = con.execute("SELECT COUNT(*) FROM arquivos WHERE status='erro'").fetchone()[0]
    total_arquivos = total_arquivos_zip or con.execute("SELECT COUNT(*) FROM arquivos").fetchone()[0]
    if total > total_b1:
        raise RuntimeError("Numero de eventos B1 excede populacao!")
    info = {
        "ips_b1_populacao": total_b1,
        "eventos_b1_regiao_encontrados": total,
        "diferenca_para_populacao": total_b1 - total,
        "pcaps_concluidos": completos,
        "pcaps_total_zip": total_arquivos,
        "pcaps_com_erro": erros,
        "analise_completa": total == total_b1 and completos == total_arquivos and erros == 0,
        "regioes_distintas": con.execute("SELECT COUNT(DISTINCT regiao_aws) FROM eventos").fetchone()[0],
        "avisos": [
            "Regiao AWS corresponde ao sensor de DESTINO, nao a localizacao do IP de origem.",
            "IP de destino no pacote pode diferir do IP publico da instancia por NAT/VPC; ambos sao armazenados separadamente.",
            "B1 tem um pacote por IP na coleta inteira; contagens agregadas sao IPs distintos.",
            "Os dados brutos regionais nao foram normalizados por tempo/cobertura dos sensores.",
            "Blocos /24 sao agrupamentos numericos de IPs, nao comprovacao de prefixo BGP anunciado."
        ]
    }
    (pasta / "resumo_regioes_b1.json").write_text(json.dumps(info, ensure_ascii=False, indent=2), encoding="utf-8")
    queries = {
        "regioes_b1.csv": (
            ("regiao_aws", "ips_b1", "percentual_b1", "blocos_24_distintos", "dias_distintos"),
            """SELECT regiao_aws, COUNT(*), ROUND(100.0 * COUNT(*) / ?, 3),
                      COUNT(DISTINCT bloco_24), COUNT(DISTINCT dia_utc)
                 FROM eventos GROUP BY regiao_aws ORDER BY COUNT(*) DESC""", (total or 1,)
        ),
        "cobertura_regioes_b1.csv": (
            ("regiao_aws", "pcaps_concluidos", "pacotes_lidos", "ips_b1_observados",
             "ips_b1_por_milhao_pacotes"),
            """SELECT a.regiao, COUNT(*), SUM(a.pacotes_lidos), SUM(a.b1_encontrados),
                      ROUND(1000000.0 * SUM(a.b1_encontrados) /
                            NULLIF(SUM(a.pacotes_lidos), 0), 3)
                 FROM arquivos AS a WHERE a.status='ok'
                 GROUP BY a.regiao ORDER BY SUM(a.b1_encontrados) DESC""", ()
        ),
        "regioes_mes_b1.csv": (
            ("regiao_aws", "mes_utc", "ips_b1"),
            """SELECT regiao_aws, mes_utc, COUNT(*) FROM eventos
                 GROUP BY regiao_aws, mes_utc ORDER BY mes_utc, regiao_aws""", ()
        ),
        "regioes_portas_b1.csv": (
            ("regiao_aws", "protocolo", "porta_destino", "ips_b1"),
            """SELECT regiao_aws, protocolo, porta_destino, COUNT(*) FROM eventos
                 GROUP BY regiao_aws, protocolo, porta_destino
                 ORDER BY regiao_aws, COUNT(*) DESC, protocolo, porta_destino""", ()
        ),
        "blocos_24_regioes_b1.csv": (
            ("bloco_24", "regiao_aws", "ips_b1", "dias_distintos", "portas_distintas"),
            """SELECT bloco_24, regiao_aws, COUNT(*), COUNT(DISTINCT dia_utc),
                      COUNT(DISTINCT protocolo || '/' || COALESCE(CAST(porta_destino AS TEXT),'--'))
                 FROM eventos GROUP BY bloco_24, regiao_aws
                 ORDER BY bloco_24, COUNT(*) DESC""", ()
        ),
        "blocos_foco_eventos_b1.csv": (
            ("ip_origem", "bloco_24", "timestamp_utc", "regiao_aws", "zona_aws", "sensor_publico_nome",
             "ip_destino_capturado", "protocolo", "porta_origem", "porta_destino", "tcp_flags", "icmp_tipo", "icmp_codigo", "arquivo"),
            """SELECT ip_origem, bloco_24, timestamp_utc, regiao_aws, zona_aws,
                      sensor_publico_nome, ip_destino_capturado, protocolo,
                      porta_origem, porta_destino, tcp_flags, icmp_tipo, icmp_codigo, arquivo
                 FROM eventos WHERE bloco_24 IN ({FOCOS}) ORDER BY bloco_24, timestamp_utc""", ()
        ),
        "blocos_foco_regioes_mes.csv": (
            ("bloco_24", "regiao_aws", "mes_utc", "ips_b1"),
            """SELECT bloco_24, regiao_aws, mes_utc, COUNT(*) FROM eventos
                 WHERE bloco_24 IN ({FOCOS}) GROUP BY bloco_24, regiao_aws, mes_utc
                 ORDER BY bloco_24, mes_utc, regiao_aws""", ()
        ),
        "blocos_foco_regioes_porta.csv": (
            ("bloco_24", "regiao_aws", "protocolo", "porta_destino", "ips_b1"),
            """SELECT bloco_24, regiao_aws, protocolo, porta_destino, COUNT(*) FROM eventos
                 WHERE bloco_24 IN ({FOCOS}) GROUP BY bloco_24, regiao_aws, protocolo, porta_destino
                 ORDER BY bloco_24, regiao_aws, COUNT(*) DESC""", ()
        )
    }
    foco_params = tuple(focos)
    for arquivo, (cab, sql, params) in queries.items():
        if "{FOCOS}" in sql:
            sql = sql.replace("{FOCOS}", ",".join("?" for _ in focos))
            params = foco_params
        salvar_csv(pasta / arquivo, cab, con.execute(sql, params))
    print(json.dumps(info, ensure_ascii=False, indent=2), flush=True)
    try:
        import matplotlib.pyplot as plt
    except ImportError:
        print("matplotlib ausente: CSVs gerados sem graficos")
        return
    reg = list(con.execute("SELECT regiao_aws, COUNT(*) FROM eventos GROUP BY regiao_aws ORDER BY COUNT(*) DESC"))
    if reg:
        nomes = [r for r, _ in reg][::-1]
        vals = [v for _, v in reg][::-1]
        fig, ax = plt.subplots(figsize=(11, max(5, len(nomes)*0.33)))
        ax.barh(nomes, vals)
        ax.set(title="B1: destino por regiao AWS", xlabel="IPs B1 com um pacote", ylabel="Regiao do sensor")
        ax.grid(axis='x', alpha=.25)
        fig.tight_layout()
        fig.savefig(pasta / "01_regioes_b1.png", dpi=150)
        plt.close(fig)
    if focos and reg:
        import numpy as np
        regioes = [r for r, _ in reg]
        linhas = [list(con.execute("SELECT regiao_aws, COUNT(*) FROM eventos WHERE bloco_24=? GROUP BY regiao_aws", (b,))) for b in focos]
        data = np.array([[dict(v).get(r, 0) for r in regioes] for v in linhas])
        fig, ax = plt.subplots(figsize=(max(10, len(regioes)*.4), max(3, len(focos)*.75+2)))
        im = ax.imshow(data, aspect="auto")
        ax.set(xticks=range(len(regioes)), xticklabels=regioes,
               yticks=range(len(focos)), yticklabels=focos,
               xlabel="Regiao AWS de destino", title="B1: blocos de origem × regioes AWS")
        ax.tick_params(axis="x", labelrotation=65)
        fig.colorbar(im, ax=ax, label="IPs B1")
        fig.tight_layout()
        fig.savefig(pasta / "02_blocos_foco_regioes.png", dpi=150)
        plt.close(fig)


def main():
    p = argparse.ArgumentParser(description="Enriquecimento geografico AWS de origens B1")
    p.add_argument("--zip", type=Path, help="ZIP contendo os 21.326 PCAPs")
    p.add_argument("--banco-populacao", type=Path, help="populacao.sqlite com tabela origens")
    p.add_argument("--saida", type=Path, default=Path("outputs/b1_regioes"))
    p.add_argument("--senha", default=os.getenv("CLOUD_TELESCOPE_ZIP_PASSWORD", ""))
    p.add_argument("--max-arquivos", type=int, default=0)
    p.add_argument("--relatorio-a-cada", type=int, default=100)
    p.add_argument("--somente-exportar", action="store_true")
    p.add_argument("--foco", action="append", help="CIDR /24 de origem (repita opcao)")
    args = p.parse_args()
    focos = args.foco or list(FOCOS_PADRAO)
    focos = [str(ipaddress.ip_network(f, strict=True)) for f in focos]
    if any(ipaddress.ip_network(f).prefixlen != 24 for f in focos):
        p.error("Os focos devem ser blocos IPv4 /24")
    if args.relatorio_a_cada < 1 or args.max_arquivos < 0:
        p.error("Parametros numericos invalidos")
    args.saida.mkdir(parents=True, exist_ok=True)
    if args.somente_exportar:
        banco_saida = args.saida / "b1_regioes.sqlite"
        if not banco_saida.is_file():
            p.error(f"Banco regional nao existe: {banco_saida}")
        with closing(sqlite3.connect(banco_saida)) as con:
            total = int(con.execute("SELECT valor FROM meta WHERE chave='total_b1'").fetchone()[0])
            totzip = int(con.execute("SELECT valor FROM meta WHERE chave='total_pcaps_zip'").fetchone()[0])
            exportar(con, args.saida, total, totzip, focos)
        return
    if not args.zip or not args.zip.is_file() or not args.banco_populacao:
        p.error("Informe --zip e --banco-populacao, ou use --somente-exportar")
    b1, hash_b1 = carregar_b1(args.banco_populacao)
    ident = {
        "zip_resolvido": str(args.zip.resolve()),
        "tamanho_zip": args.zip.stat().st_size,
        "modificado_ns": args.zip.stat().st_mtime_ns,
        "sha256_ips_b1": hash_b1,
        "versao": VERSAO
    }
    with closing(abrir_saida(args.saida / "b1_regioes.sqlite", ident)) as con:
        with con:
            con.execute("INSERT OR IGNORE INTO meta VALUES ('total_b1',?)", (str(len(b1)),))
        total_zip = executar_zip(args, con, b1)
        with con:
            con.execute("INSERT OR REPLACE INTO meta VALUES ('total_pcaps_zip',?)", (str(total_zip),))
        exportar(con, args.saida, len(b1), total_zip, focos)


if __name__ == "__main__":
    main()
