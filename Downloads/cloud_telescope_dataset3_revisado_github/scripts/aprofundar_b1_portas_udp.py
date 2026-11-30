#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Aprofunda B1 com CSVs previamente exportados: TCP/37215 e UDP em janeiro.

Não acessa PCAPs, não modifica SQLite, não presume exploração de CVE.
Cada IP B1 corresponde a UM pacote em todo o dataset, portanto aqui
quantidade de IPs B1 == quantidade de pacotes B1.

Entrada: --entrada outputs/analise_b1
Saída: CSVs de resultados e, se matplotlib existir, três PNGs.
"""

import argparse
import csv
from collections import defaultdict
from datetime import datetime, date
from pathlib import Path


def ler_csv(arquivo, obrigatorias):
    if not arquivo.is_file():
        raise FileNotFoundError(f'Arquivo ausente: {arquivo}. Gere com analisar_b1_populacao.py')
    with arquivo.open('r', newline='', encoding='utf-8-sig') as f:
        r = csv.DictReader(f)
        if not r.fieldnames or not set(obrigatorias).issubset(r.fieldnames):
            raise ValueError(f'Colunas inesperadas em {arquivo.name}: {r.fieldnames}')
        yield from r


def gravar_csv(arquivo, colunas, linhas):
    with arquivo.open('w', newline='', encoding='utf-8-sig') as f:
        writer = csv.writer(f)
        writer.writerow(colunas)
        writer.writerows(linhas)


def analise(entrada: Path, saida: Path, porta: int, mes_alvo: str, mes_base: str):
    saida.mkdir(parents=True, exist_ok=True)
    dias = {}
    for r in ler_csv(entrada / 'b1_por_dia.csv', ['dia_utc', 'ips_b1']):
        dias[r['dia_utc']] = int(r['ips_b1'])

    # CSV guarda TODAS as portas mesmo com uma única observação.
    por_dia_porta = defaultdict(int)
    por_mes_porta = defaultdict(int)
    for r in ler_csv(entrada / 'b1_por_dia_porta.csv', ['dia_utc','protocolo','porta_destino','ips_b1']):
        p, port = r['protocolo'], int(r['porta_destino'])
        n = int(r['ips_b1'])
        por_dia_porta[(r['dia_utc'], p, port)] += n
    for r in ler_csv(entrada / 'b1_por_mes_porta.csv', ['mes_utc','protocolo','porta_destino','ips_b1']):
        por_mes_porta[(r['mes_utc'], r['protocolo'], int(r['porta_destino']))] += int(r['ips_b1'])
    por_mes_protocolo = defaultdict(int)
    for r in ler_csv(entrada / 'b1_por_mes_protocolo.csv', ['mes_utc','protocolo','ips_b1']):
        por_mes_protocolo[(r['mes_utc'], r['protocolo'])] += int(r['ips_b1'])

    # Conferência: o total de observações B1 em cada dia deve ser
    # >= os pacotes B1 TCP/UDP com porta conhecida nesse mesmo dia.
    por_dia_todas_portas = defaultdict(int)
    for (d,p,port), n in por_dia_porta.items():
        por_dia_todas_portas[d] += n
    invalidos = [(d, n, dias.get(d, 0)) for d,n in por_dia_todas_portas.items() if n > dias.get(d,0)]
    if invalidos:
        raise ValueError(f'Portas excederam total de IPs B1 em {invalidos[:3]}')

    # A: série diária e participação TCP/37215 em relação a TODOS os IPs B1 do dia.
    serie = []
    for d, total in sorted(dias.items()):
        qtd = por_dia_porta.get((d, 'TCP', porta), 0)
        serie.append((d, qtd, total, round(100*qtd/total,4) if total else 0))
    gravar_csv(saida / f'b1_tcp_{porta}_diario.csv',
               ['dia_utc','ips_tcp_porta','ips_b1_dia','participacao_no_b1_pct'], serie)
    mais_ativos = sorted(serie, key=lambda r: (-r[1], r[0]))[:20]
    gravar_csv(saida / f'b1_tcp_{porta}_top_dias.csv',
               ['dia_utc','ips_tcp_porta','ips_b1_dia','participacao_no_b1_pct'], mais_ativos)
    totais_mensais = defaultdict(lambda: [0,0])
    for d, qtd, total, pct in serie:
        m = d[:7]
        totais_mensais[m][0] += qtd
        totais_mensais[m][1] += total
    mensal = []
    for m, (qtd, total) in sorted(totais_mensais.items()):
        mensal.append((m,qtd,total,round(100*qtd/total,4) if total else 0))
    gravar_csv(saida / f'b1_tcp_{porta}_mensal.csv',
               ['mes_utc','ips_tcp_porta','ips_b1_mes','participacao_no_b1_pct'], mensal)

    # B: detalhar todas as portas UDP e sua variação de dezembro para janeiro.
    portas_udp = sorted({port for (m,p,port) in por_mes_porta if p=='UDP'})
    soma_udp_mes = defaultdict(int)
    for (m,p,port), n in por_mes_porta.items():
        if p == 'UDP':
            soma_udp_mes[m] += n
    for m in set(m for m,p in por_mes_protocolo if p=='UDP'):
        esperado = por_mes_protocolo[(m,'UDP')]
        if soma_udp_mes[m] != esperado:
            raise ValueError(f'Divergência UDP em {m}: somatório portas={soma_udp_mes[m]} vs protocolo={esperado}')

    comparacao = []
    for port in portas_udp:
        antes = por_mes_porta.get((mes_base,'UDP',port),0)
        depois = por_mes_porta.get((mes_alvo,'UDP',port),0)
        delta = depois - antes
        percent = round((100*delta/antes), 2) if antes else None
        # Proporção interna ao UDP - evita confundir crescimento do total com porta específica.
        particip_base = 100*antes/soma_udp_mes[mes_base] if soma_udp_mes[mes_base] else 0
        particip_alvo = 100*depois/soma_udp_mes[mes_alvo] if soma_udp_mes[mes_alvo] else 0
        comparacao.append((port,antes,depois,delta,percent,
                           round(particip_base,3),round(particip_alvo,3),
                           round(particip_alvo-particip_base,3)))
    comparacao.sort(key=lambda x:(-x[3],-x[2],x[0]))
    gravar_csv(saida / 'b1_udp_comparacao_meses_todas_portas.csv',
               ['porta_udp','ips_mes_base','ips_mes_alvo','diferenca_ips',
                'variacao_pct_se_base_maior_zero','participacao_udp_base_pct',
                'participacao_udp_alvo_pct','mudanca_participacao_pontos_pct'],comparacao)

    # Série diária apenas das portas UDP que MAIS contribuíram para aumento (não as maiores em total).
    portas_destacadas = [port for port, antes, depois, delta, *_ in comparacao if delta > 0][:5]
    diario_destacadas = []
    for d in sorted(dias):
        diario_destacadas.append([d] + [por_dia_porta.get((d,'UDP',port), 0) for port in portas_destacadas])
    gravar_csv(saida / 'b1_udp_portas_destaque_diario.csv',
               ['dia_utc']+[f'udp_{p}' for p in portas_destacadas], diario_destacadas)

    print(f'IPs B1 (soma dias): {sum(dias.values()):,}')
    print(f'TCP/{porta}: {sum(row[1] for row in serie):,} IPs B1 no período')
    print(f'TOP 5 dias TCP/{porta}:')
    for d,n,tot,pct in mais_ativos[:5]:
        print(f'  {d}: {n:,} origens B1 ({pct:.2f}% do B1 do dia)')
    print(f'UDP em {mes_base}: {soma_udp_mes[mes_base]:,}  |  {mes_alvo}: {soma_udp_mes[mes_alvo]:,}')
    print(f'Portas UDP que MAIS contribuíram para a mudança de {mes_base} para {mes_alvo}:')
    for port,a,b,delta,var,share_a,share_b,ds in comparacao[:8]:
        print(f'  UDP/{port}: {a:,} -> {b:,} (diferença {delta:+,}, mudança na participação {ds:+.2f} p.p.)')

    try:
        import matplotlib.pyplot as plt
        import matplotlib.dates as mdates
    except ImportError:
        print('Matplotlib não instalado: apenas CSVs foram gerados.')
        return

    # Um gráfico por figura (sem sobrepor séries com escalas muito diferentes).
    xs = [datetime.strptime(r[0],'%Y-%m-%d') for r in serie]
    vals = [r[1] for r in serie]
    particip = [r[3] for r in serie]
    for filename, ys, ylabel, title in [
        (f'b1_tcp_{porta}_diario.png', vals, f'IPs B1 com TCP/{porta} por dia', f'B1: atividade diária na TCP/{porta}'),
        (f'b1_tcp_{porta}_participacao.png', particip, 'Participação entre todos os IPs B1 do dia (%)', f'B1: participação diária da TCP/{porta}'),
    ]:
        fig, ax = plt.subplots(figsize=(12,4.6))
        ax.plot(xs,ys)
        ax.xaxis.set_major_locator(mdates.MonthLocator())
        ax.xaxis.set_major_formatter(mdates.DateFormatter('%b/%Y'))
        ax.set(xlabel='Dia UTC',ylabel=ylabel,title=title)
        ax.grid(alpha=.25)
        fig.autofmt_xdate()
        fig.tight_layout()
        fig.savefig(saida / filename, dpi=150)
        plt.close(fig)

    melhores_positivos = [row for row in comparacao if row[3] > 0][:12]
    if melhores_positivos:
        fig, ax = plt.subplots(figsize=(10,5))
        portas_str = [f'UDP/{row[0]}' for row in melhores_positivos][::-1]
        deltas = [row[3] for row in melhores_positivos][::-1]
        ax.barh(portas_str,deltas)
        ax.set(xlabel=f'Aumento absoluto de IPs B1: {mes_alvo} menos {mes_base}',
               title='B1: portas UDP responsáveis pelo crescimento mensal')
        ax.grid(axis='x',alpha=.2)
        fig.tight_layout()
        fig.savefig(saida / 'b1_udp_principais_aumentos.png',dpi=150)
        plt.close(fig)
    print('Arquivos em:',saida.resolve())


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--entrada',type=Path,required=True,help='pasta gerada por analisar_b1_populacao.py')
    p.add_argument('--saida',type=Path,default=Path('outputs/aprofundamento_b1'))
    p.add_argument('--porta',type=int,default=37215)
    p.add_argument('--mes-base',default='2023-12',help='mês de comparação, AAAA-MM')
    p.add_argument('--mes-alvo',default='2024-01',help='mês de interesse, AAAA-MM')
    args=p.parse_args()
    if not 0 <= args.porta <= 65535:
        p.error('Porta precisa estar entre 0 e 65535')
    for m in (args.mes_base,args.mes_alvo):
        try:
            if datetime.strptime(m,'%Y-%m').strftime('%Y-%m') != m:
                raise ValueError()
        except ValueError:
            p.error('Os meses devem estar no formato AAAA-MM')
    if args.mes_base == args.mes_alvo:
        p.error('Informe meses diferentes')
    analise(args.entrada,args.saida,args.porta,args.mes_alvo,args.mes_base)

if __name__=='__main__':
    main()
