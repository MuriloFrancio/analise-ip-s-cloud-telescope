#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Investiga padroes COLETIVOS entre IPs B1 por prefixo IPv4.

B1 = 1 pacote por IP durante TODO o periodo do Cloud Telescope Dataset 3.
Um /24 aqui e um agrupamento numerico (256 enderecos IPv4), NAO uma prova
sobre propriedade, ASN, autoria, equipamento ou coordenacao entre origens.

Entrada (uma das duas):
  --banco outputs/populacao_completa/populacao.sqlite
  --eventos outputs/analise_b1/eventos_b1.csv

Tudo e lido em streaming. O banco e aberto somente para leitura e nao e alterado.
"""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
import csv
from datetime import datetime, timezone
import ipaddress
import json
from pathlib import Path
import sqlite3
from dataclasses import dataclass, field


@dataclass
class Estatisticas:
    ips: int = 0
    dias: Counter = field(default_factory=Counter)
    meses: Counter = field(default_factory=Counter)
    protocolos: Counter = field(default_factory=Counter)
    portas: Counter = field(default_factory=Counter)
    # Contagem de IPs distintos observados em cada data, para cada porta.
    # Como B1 tem somente um pacote, cada elemento contribui uma vez.
    porta_dia: dict = field(default_factory=lambda: defaultdict(set))
    flags: Counter = field(default_factory=Counter)
    primeiro: str = ''
    ultimo: str = ''

    def adicionar(self, dia: str, mes: str, proto: str, porta: int | None, flag: str):
        self.ips += 1
        self.dias[dia] += 1
        self.meses[mes] += 1
        self.protocolos[proto] += 1
        if proto in ('TCP', 'UDP') and porta is not None:
            chave = (proto, porta)
            self.portas[chave] += 1
            self.porta_dia[chave].add(dia)
        if flag:
            self.flags[flag] += 1
        if not self.primeiro or dia < self.primeiro:
            self.primeiro = dia
        if not self.ultimo or dia > self.ultimo:
            self.ultimo = dia


def linhas_do_csv(arquivo: Path):
    with arquivo.open('r', newline='', encoding='utf-8-sig') as f:
        reader = csv.DictReader(f)
        esperado = {'ip_origem', 'dia_utc', 'mes_utc', 'protocolo', 'porta_destino'}
        if not esperado.issubset(reader.fieldnames or []):
            raise ValueError(f'CSV sem colunas {sorted(esperado - set(reader.fieldnames or []))}')
        for row in reader:
            porta_texto = (row['porta_destino'] or '').strip()
            yield (row['ip_origem'], row['dia_utc'], row['mes_utc'], row['protocolo'],
                   int(porta_texto) if porta_texto else None,
                   (row.get('flags_tcp_resumo') or ''))


def linhas_do_sqlite(arquivo: Path):
    con = sqlite3.connect(arquivo.resolve().as_uri() + '?mode=ro', uri=True, timeout=120)
    try:
        nomes = {x[0] for x in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if not {'origens', 'ip_portas'}.issubset(nomes):
            raise ValueError('Banco sem tabelas origens e ip_portas')
        sql = '''
            SELECT o.ip, o.tcp, o.udp, o.icmp, o.outros,
                   o.syn, o.synack, o.rst, o.primeira_observacao,
                   p.protocolo, p.porta
            FROM origens o
            LEFT JOIN ip_portas p ON p.ip = o.ip
            WHERE o.pacotes = 1
            ORDER BY o.ip
        '''
        for ip, tcp, udp, icmp, outros, syn, synack, rst, ts, pp, porta in con.execute(sql):
            if ts is None:
                raise ValueError(f'IP B1 sem data: {ip}')
            dt = datetime.fromtimestamp(float(ts), tz=timezone.utc)
            proto = 'TCP' if tcp else 'UDP' if udp else 'ICMP' if icmp else 'OUTROS'
            flag = ('SYN-ACK' if synack else 'SYN_sem_ACK' if syn else 'RST' if rst else 'TCP_outro') if proto == 'TCP' else ''
            if proto == 'TCP' and pp not in (None, 6):
                raise ValueError(f'Inconsistencia de protocolo TCP: {ip}')
            if proto == 'UDP' and pp not in (None, 17):
                raise ValueError(f'Inconsistencia de protocolo UDP: {ip}')
            yield (ip, dt.date().isoformat(), dt.strftime('%Y-%m'), proto,
                   int(porta) if porta is not None else None, flag)
    finally:
        con.close()


def gravar_csv(path: Path, cabecalho, linhas):
    with path.open('w', encoding='utf-8-sig', newline='') as f:
        w = csv.writer(f)
        w.writerow(cabecalho)
        w.writerows(linhas)


def descrever_prefixo(prefixo: str, e: Estatisticas):
    (proto, porta), principal = e.portas.most_common(1)[0] if e.portas else (('', ''), 0)
    return [prefixo, e.ips, len(e.dias), len(e.meses), e.primeiro, e.ultimo,
            e.ips / int(ipaddress.ip_network(prefixo).num_addresses) * 100,
            e.protocolos['TCP'], e.protocolos['UDP'], e.protocolos['ICMP'], e.protocolos['OUTROS'],
            len(e.portas), f'{proto}/{porta}' if principal else '', principal,
            round(100 * principal / e.ips, 2) if e.ips else 0,
            e.flags['SYN_sem_ACK']]


def graficos(saida: Path, blocos: dict, foco, id_foco: str, topn):
    try:
        import matplotlib.pyplot as plt
    except ImportError:
        print('matplotlib nao instalado; arquivos CSV gerados sem graficos PNG.')
        return
    if not blocos:
        return
    top = sorted(blocos.items(), key=lambda x: (-x[1].ips, x[0]))[:topn]
    fig, ax = plt.subplots(figsize=(12, max(5, topn * .31)))
    ax.barh([p for p, e in top][::-1], [e.ips for p, e in top][::-1])
    ax.set(xlabel='IPs B1 distintos por /24', title=f'{topn} blocos /24 com mais IPs B1 observados')
    ax.grid(axis='x', alpha=.2)
    fig.tight_layout()
    fig.savefig(saida/'01_top_blocos_24.png', dpi=160)
    plt.close(fig)

    faixas = [(1, 1, '1'), (2, 2, '2'), (3, 4, '3–4'), (5, 9, '5–9'),
              (10, 19, '10–19'), (20, 49, '20–49'), (50, 99, '50–99'),
              (100, 256, '100–256')]
    hist = [sum(lo <= e.ips <= hi for e in blocos.values()) for lo, hi, _ in faixas]
    gravar_csv(saida/'distribuicao_ips_por_bloco.csv',
               ['faixa_de_ips_b1_por_24', 'blocos'], zip([f[2] for f in faixas], hist))
    fig, ax = plt.subplots(figsize=(10, 4.5))
    ax.bar([f[2] for f in faixas], hist)
    ax.set_yscale('log')
    ax.set(xlabel='IPs B1 distintos por bloco /24', ylabel='Quantidade de blocos /24 (escala log)',
           title='Distribuicao da quantidade de IPs B1 por bloco /24')
    ax.grid(axis='y', alpha=.2)
    fig.tight_layout()
    fig.savefig(saida/'02_distribuicao_blocos_24.png', dpi=160)
    plt.close(fig)

    if foco and foco.dias:
        xs = sorted(foco.dias)
        fig, ax = plt.subplots(figsize=(12, 4.5))
        ax.bar(xs, [foco.dias[d] for d in xs], width=.8)
        # Eixo rotulado de forma esparsa, para periodos extensos.
        passo = max(1, len(xs)//12)
        ax.set_xticks(range(0, len(xs), passo))
        ax.set_xticklabels(xs[::passo], rotation=40, ha='right')
        ax.set(xlabel='Dias UTC com observacoes', ylabel='IPs B1 distintos',
               title=f'Atividade coletiva de IPs B1 em {id_foco}')
        ax.grid(axis='y', alpha=.2)
        fig.tight_layout()
        fig.savefig(saida/'03_bloco_foco_por_dia.png', dpi=160)
        plt.close(fig)


def executar(args):
    saida = Path(args.saida)
    saida.mkdir(parents=True, exist_ok=True)
    foco_rede = ipaddress.ip_network(args.bloco_foco, strict=False) if args.bloco_foco else None
    if foco_rede is not None and foco_rede.version != 4:
        raise ValueError('Bloco foco deve ser IPv4.')
    grupos = defaultdict(Estatisticas)
    registros_foco = []
    ids = set()
    invalidos = 0
    for ip, dia, mes, proto, porta, flag in (linhas_do_csv(Path(args.eventos)) if args.eventos else linhas_do_sqlite(Path(args.banco))):
        try:
            endereco = ipaddress.ip_address(ip)
        except ValueError:
            invalidos += 1
            continue
        if endereco.version != 4:
            invalidos += 1
            continue
        if ip in ids:
            raise ValueError(f'IP duplicado na entrada (B1 exige 1 linha por IP): {ip}')
        ids.add(ip)
        if not dia or not mes:
            raise ValueError(f'Dia/mes ausente para {ip}')
        if proto in ('TCP', 'UDP') and porta is None:
            raise ValueError(f'Porta de destino ausente para {ip}/{proto}')
        # Prefixo /24 e apenas agrupamento numerico, nao anuncio BGP ou ASN.
        prefixo = str(ipaddress.ip_network(f'{ip}/{args.prefixo}', strict=False))
        grupos[prefixo].adicionar(dia, mes, proto, porta, flag)
        if foco_rede is not None and endereco in foco_rede:
            registros_foco.append((ip, dia, mes, proto, '' if porta is None else porta, flag))
        if len(ids) % 100000 == 0:
            print(f'IPs B1 processados: {len(ids):,}', flush=True)
    if invalidos:
        print(f'AVISO: {invalidos} enderecos invalidos/IPv6 ignorados.')

    cab = ['bloco', 'ips_b1', 'dias_distintos', 'meses_distintos', 'primeiro_dia', 'ultimo_dia',
           'percentual_dos_enderecos_do_bloco', 'tcp', 'udp', 'icmp', 'outros',
           'combinacoes_protocolo_porta', 'porta_mais_comum', 'ips_porta_mais_comum',
           'pct_na_porta_mais_comum', 'syn_sem_ack']
    ordenados = sorted(grupos.items(), key=lambda z:(-z[1].ips, z[0]))
    gravar_csv(saida/'blocos_24_resumo.csv', cab, (descrever_prefixo(p, e) for p, e in ordenados))
    gravar_csv(saida/'blocos_24_com_atividade_em_varios_dias.csv', cab,
               (descrever_prefixo(p, e) for p, e in ordenados
                if e.ips >= args.min_ips and len(e.dias) >= args.min_dias))
    gravar_csv(saida/'blocos_24_por_mes.csv', ['bloco','mes_utc','ips_b1'],
               ((p,m,n) for p,e in sorted(grupos.items()) for m,n in sorted(e.meses.items())))
    gravar_csv(saida/'blocos_24_por_dia.csv', ['bloco','dia_utc','ips_b1'],
               ((p,d,n) for p,e in sorted(grupos.items()) for d,n in sorted(e.dias.items())))
    gravar_csv(saida/'blocos_24_por_porta.csv', ['bloco','protocolo','porta_destino','ips_b1','dias_distintos'],
               ((p, pr, port, n, len(e.porta_dia[(pr,port)])) for p,e in sorted(grupos.items())
                for (pr,port),n in sorted(e.portas.items())))
    gravar_csv(saida/'blocos_24_mesma_porta_em_varios_dias.csv',
               ['bloco','protocolo','porta_destino','ips_b1','dias_distintos','percentual_dos_ips_do_bloco'],
               ((p,pr,port,n,len(e.porta_dia[(pr,port)]),round(100*n/e.ips,2))
                for p,e in sorted(grupos.items()) for (pr,port),n in sorted(e.portas.items())
                if n >= args.min_ips and len(e.porta_dia[(pr,port)]) >= args.min_dias))

    if foco_rede is not None:
        gravar_csv(saida/'bloco_foco_ips_b1.csv',
                   ['ip_origem','dia_utc','mes_utc','protocolo','porta_destino','flag_tcp_resumo'],
                   sorted(registros_foco))
        foco = Estatisticas()
        redes_menores = defaultdict(Estatisticas)
        for ip, dia, mes, proto, porta, flag in registros_foco:
            porta = int(porta) if porta != '' else None
            foco.adicionar(dia,mes,proto,porta,flag)
            p29 = str(ipaddress.ip_network(f'{ip}/29',strict=False))
            redes_menores[p29].adicionar(dia,mes,proto,porta,flag)
        gravar_csv(saida/'bloco_foco_subblocos_29.csv', cab,
                   (descrever_prefixo(p,e) for p,e in sorted(redes_menores.items())))
    else:
        foco = None

    graficos(saida, grupos, foco, str(foco_rede) if foco_rede else '', args.top)
    resumo = {
        'ips_b1_ipv4_lidos':len(ids), 'enderecos_invalidos_ou_ipv6_ignorados':invalidos,
        'blocos_distintos':len(grupos), 'prefixo_agrupamento':args.prefixo,
        'blocos_com_2_ou_mais_ips':sum(e.ips>=2 for e in grupos.values()),
        'blocos_com_ips_em_2_ou_mais_dias':sum(len(e.dias)>=2 for e in grupos.values()),
        'blocos_elegiveis_filtro':sum(e.ips>=args.min_ips and len(e.dias)>=args.min_dias for e in grupos.values()),
        'bloco_foco':str(foco_rede) if foco_rede else None,
        'ips_b1_no_foco':len(registros_foco),
        'avisos':["Os prefixos /24 (e /29) sao agrupamentos numericos, nao prefixos BGP anunciados comprovados.",
                  "Todos os IPs B1 tem exatamente um pacote; recorrencia aqui e de blocos, nao de IPs individuais.",
                  "Um bloco com varios IPs nao comprova origem comum, campanha ou ataque; pode haver spoofing.",
                  "Regiao AWS do destino nao esta neste banco; sera uma analise posterior com metadados dos PCAPs.",
                  "Os CSVs completos preservam todas as portas, sem filtro de popularidade."]
    }
    (saida/'resumo_blocos_b1.json').write_text(json.dumps(resumo,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps(resumo,ensure_ascii=False,indent=2))
    print('Saidas em',saida.resolve())


def main():
    p=argparse.ArgumentParser(description='Agrupa IPs B1 em blocos IPv4 numericos; nao exige reler PCAPs.')
    origem=p.add_mutually_exclusive_group(required=True)
    origem.add_argument('--banco',help='populacao.sqlite completo')
    origem.add_argument('--eventos',help='eventos_b1.csv da analise anterior')
    p.add_argument('--saida',default='outputs/analise_b1_blocos')
    p.add_argument('--prefixo',type=int,choices=range(8,33),metavar='8..32',default=24)
    p.add_argument('--bloco-foco',default='181.34.6.0/24',help='Bloco para listagem detalhada e subdivisao /29')
    p.add_argument('--min-ips',type=int,default=3,help='Criterio de destaque, nao remove blocos do CSV completo')
    p.add_argument('--min-dias',type=int,default=2,help='Criterio de destaque, nao remove blocos do CSV completo')
    p.add_argument('--top',type=int,default=20)
    args=p.parse_args()
    if args.prefixo != 24:
        p.error('Nesta versao de estudo o agrupamento principal e /24; use --prefixo 24.')
    if args.min_ips<1 or args.min_dias<1 or args.top<1:
        p.error('min-ips, min-dias e top precisam ser positivos.')
    if args.banco and not Path(args.banco).is_file():
        p.error(f'Banco nao encontrado: {args.banco}')
    if args.eventos and not Path(args.eventos).is_file():
        p.error(f'CSV nao encontrado: {args.eventos}')
    executar(args)


if __name__=='__main__':
    main()
