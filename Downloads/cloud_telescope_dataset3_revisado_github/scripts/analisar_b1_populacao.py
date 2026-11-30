#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Descreve TODOS os IPs de origem com exatamente um pacote no dataset (B1).

Lê SOMENTE o populacao.sqlite criado por extrair_comportamento_populacao.py.
Não modifica o SQLite e não lê o ZIP de PCAPs.

Observação: cada IP B1 tem somente um pacote durante a coleta inteira.
Logo, as contagens diárias/mensais são de IPs distintos E de pacotes.
Um B1 não pode ter recorrência nem múltiplas portas/protocolos nesse dataset.
"""

import argparse
from collections import Counter
import csv
from datetime import datetime, timezone
import json
from pathlib import Path
import sqlite3


def csv_gravar(caminho, colunas, linhas):
    with caminho.open('w', encoding='utf-8-sig', newline='') as arq:
        w = csv.writer(arq)
        w.writerow(colunas)
        w.writerows(linhas)


def gerar_graficos(saida, mensal, diario, portas, diario_porta):
    try:
        import matplotlib.pyplot as plt
        import matplotlib.dates as mdates
        import numpy as np
    except ImportError:
        print('AVISO: matplotlib/numpy indisponíveis; CSVs gerados sem PNGs.')
        return

    # 1. Contagem de observações B1 por dia, com média móvel de 7 dias.
    serie = sorted(diario.items())
    if serie:
        xs = [datetime.strptime(d, '%Y-%m-%d') for d, _ in serie]
        ys = [v for _, v in serie]
        media = [sum(ys[max(0, i-6):i+1]) / min(7, i+1) for i in range(len(ys))]
        fig, ax = plt.subplots(figsize=(13, 5))
        ax.plot(xs, ys, alpha=.5, label='IPs B1 observados no dia')
        ax.plot(xs, media, label='Média móvel (7 dias)')
        ax.xaxis.set_major_locator(mdates.MonthLocator())
        ax.xaxis.set_major_formatter(mdates.DateFormatter('%b/%Y'))
        ax.set(xlabel='Dia UTC', ylabel='IPs distintos (um pacote por IP)',
               title='B1: observações únicas por dia')
        ax.grid(alpha=.2)
        ax.legend()
        fig.autofmt_xdate()
        fig.tight_layout()
        fig.savefig(saida / '01_b1_ips_por_dia.png', dpi=160)
        plt.close(fig)

    # 2. Participação mensal de TCP/UDP/ICMP/Outros.
    meses = sorted({mes for mes, _ in mensal})
    protocolos = ['TCP', 'UDP', 'ICMP', 'OUTROS']
    if meses:
        fig, ax = plt.subplots(figsize=(10, 5))
        base = np.zeros(len(meses))
        for p in protocolos:
            valores = np.array([mensal.get((mes, p), 0) for mes in meses], dtype=float)
            if np.any(valores):
                ax.bar(meses, valores, bottom=base, label=p)
                base += valores
        ax.set(xlabel='Mês UTC', ylabel='IPs B1 (um pacote por IP)',
               title='B1: distribuição mensal por protocolo')
        ax.legend()
        ax.grid(axis='y', alpha=.2)
        fig.tight_layout()
        fig.savefig(saida / '02_b1_mensal_protocolos.png', dpi=160)
        plt.close(fig)

    # 3. Top portas agregadas, sem descartar nenhuma dos CSVs.
    melhores = sorted(portas.items(), key=lambda item: (-item[1], item[0]))[:20]
    if melhores:
        etiquetas = [f'{p}/{porta}' for (p, porta), _ in melhores][::-1]
        valores = [qt for _, qt in melhores][::-1]
        fig, ax = plt.subplots(figsize=(11, 7))
        ax.barh(etiquetas, valores)
        ax.set(xlabel='IPs distintos com um pacote',
               title='B1: 20 combinações protocolo/porta mais observadas')
        ax.grid(axis='x', alpha=.2)
        fig.tight_layout()
        fig.savefig(saida / '03_b1_top_20_portas.png', dpi=160)
        plt.close(fig)

    # 4. Evolução diária das cinco portas/protocolos mais frequentes.
    melhores5 = [k for k, _ in melhores[:5]]
    if melhores5 and serie:
        fig, ax = plt.subplots(figsize=(13, 5))
        for p, porta in melhores5:
            valores = [diario_porta.get((d, p, porta), 0) for d, _ in serie]
            ax.plot(xs, valores, label=f'{p}/{porta}')
        ax.xaxis.set_major_locator(mdates.MonthLocator())
        ax.xaxis.set_major_formatter(mdates.DateFormatter('%b/%Y'))
        ax.set(xlabel='Dia UTC', ylabel='IPs B1 únicos',
               title='B1: evolução das cinco portas/protocolos mais frequentes')
        ax.legend()
        ax.grid(alpha=.2)
        fig.autofmt_xdate()
        fig.tight_layout()
        fig.savefig(saida / '04_b1_top_5_portas_por_dia.png', dpi=160)
        plt.close(fig)


def analisar(banco: Path, saida: Path, sem_eventos: bool):
    if not banco.is_file():
        raise FileNotFoundError(f'Banco não encontrado: {banco}')
    saida.mkdir(parents=True, exist_ok=True)
    # Modo leitura: não cria tabelas, não altera índices e não ocupa o WAL.
    con = sqlite3.connect(banco.resolve().as_uri() + '?mode=ro', uri=True, timeout=120)
    try:
        tabelas = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        faltam = {'origens', 'ip_dias', 'ip_portas'} - tabelas
        if faltam:
            raise ValueError(f'Tabelas ausentes: {sorted(faltam)}; banco incorreto ou extraído com outra versão.')
        total_ips = con.execute('SELECT COUNT(*) FROM origens').fetchone()[0]
        esperados = con.execute('SELECT COUNT(*) FROM origens WHERE pacotes=1').fetchone()[0]
        diario = Counter()
        diario_protocolo = Counter()
        mensal = Counter()
        mensal_porta = Counter()
        diario_porta = Counter()
        portas = Counter()
        horas = Counter()
        dia_semana = Counter()
        flags = Counter()
        protocolos = Counter()
        diagnosticos = Counter()
        analisados = 0
        saida_csv = None if sem_eventos else (saida / 'eventos_b1.csv').open('w', newline='', encoding='utf-8-sig')
        try:
            writer = csv.writer(saida_csv) if saida_csv else None
            if writer:
                writer.writerow(['ip_origem', 'timestamp_utc', 'dia_utc', 'mes_utc',
                                 'hora_utc', 'protocolo', 'porta_destino', 'flags_tcp_resumo'])
            # JOIN é seguro para B1: um pacote implica no máximo um dia e uma porta.
            # Usamos LEFT JOIN porque ICMP não possui porta TCP/UDP.
            sql = '''
                SELECT o.ip, o.tcp, o.udp, o.icmp, o.outros,
                       o.syn, o.synack, o.rst, o.primeira_observacao,
                       d.dia_epoch, p.protocolo, p.porta
                  FROM origens AS o
                  LEFT JOIN ip_dias AS d ON d.ip = o.ip
                  LEFT JOIN ip_portas AS p ON p.ip = o.ip
                 WHERE o.pacotes = 1
                 ORDER BY o.ip
            '''
            ultimo_ip = None
            for ip, tcp, udp, icmp, outros, syn, synack, rst, ts, dia_epoch, proto_porta, porta in con.execute(sql):
                if ip == ultimo_ip:
                    raise RuntimeError(f'IP B1 duplicado no JOIN: {ip}. Verifique consistência das tabelas.')
                ultimo_ip = ip
                analisados += 1
                if ts is None:
                    diagnosticos['timestamp_ausente'] += 1
                    continue
                dt = datetime.fromtimestamp(float(ts), tz=timezone.utc)
                dia = dt.date().isoformat()
                mes = dt.strftime('%Y-%m')
                hora = dt.hour
                protocolo = 'TCP' if tcp else 'UDP' if udp else 'ICMP' if icmp else 'OUTROS'
                protocolos[protocolo] += 1
                if dia_epoch is None:
                    diagnosticos['dia_ausente'] += 1
                elif int(dia_epoch) != int(float(ts) // 86400):
                    diagnosticos['dia_divergente'] += 1
                if protocolo == 'TCP' and proto_porta not in (None, 6):
                    diagnosticos['porta_protocolo_divergente'] += 1
                if protocolo == 'UDP' and proto_porta not in (None, 17):
                    diagnosticos['porta_protocolo_divergente'] += 1
                if protocolo in ('TCP', 'UDP') and porta is None:
                    diagnosticos['porta_ausente_tcp_udp'] += 1
                if protocolo not in ('TCP', 'UDP') and porta is not None:
                    diagnosticos['porta_indevida'] += 1

                if protocolo == 'TCP':
                    f = 'SYN-ACK' if synack else 'SYN_sem_ACK' if syn else 'RST' if rst else 'TCP_outro'
                    flags[f] += 1
                else:
                    f = ''
                diario[dia] += 1
                diario_protocolo[(dia, protocolo)] += 1
                mensal[(mes, protocolo)] += 1
                horas[hora] += 1
                dia_semana[dt.weekday()] += 1
                if protocolo in ('TCP', 'UDP') and porta is not None:
                    chave = (protocolo, int(porta))
                    portas[chave] += 1
                    mensal_porta[(mes, *chave)] += 1
                    diario_porta[(dia, *chave)] += 1
                if writer:
                    writer.writerow([ip, dt.isoformat(timespec='microseconds'), dia, mes,
                                     hora, protocolo, '' if porta is None else porta, f])
                if analisados % 100000 == 0:
                    print(f'B1 lidos: {analisados:,}/{esperados:,}', flush=True)
        finally:
            if saida_csv:
                saida_csv.close()

        if analisados != esperados:
            raise RuntimeError(f'Esperados {esperados} B1, mas o JOIN gerou {analisados}.')
        if sum(protocolos.values()) != analisados - diagnosticos['timestamp_ausente']:
            raise RuntimeError('Conferência de contagens por protocolo falhou.')
        csv_gravar(saida / 'b1_por_dia.csv', ['dia_utc', 'ips_b1'], sorted(diario.items()))
        csv_gravar(saida / 'b1_por_mes.csv', ['mes_utc', 'ips_b1'],
                   sorted((mes, sum(q for (m, _), q in mensal.items() if m == mes)) for mes in {m for m, _ in mensal}))
        csv_gravar(saida / 'b1_por_dia_protocolo.csv', ['dia_utc','protocolo','ips_b1'],
                   sorted((d,p,n) for (d,p), n in diario_protocolo.items()))
        csv_gravar(saida / 'b1_por_mes_protocolo.csv', ['mes_utc','protocolo','ips_b1'],
                   sorted((m,p,n) for (m,p), n in mensal.items()))
        csv_gravar(saida / 'b1_por_protocolo.csv', ['protocolo','ips_b1'], sorted(protocolos.items()))
        csv_gravar(saida / 'b1_por_porta.csv', ['protocolo','porta_destino','ips_b1'],
                   sorted((p, po, n) for (p, po), n in portas.items()))
        csv_gravar(saida / 'b1_por_mes_porta.csv', ['mes_utc','protocolo','porta_destino','ips_b1'],
                   sorted((m, p, po, n) for (m,p,po), n in mensal_porta.items()))
        csv_gravar(saida / 'b1_por_dia_porta.csv', ['dia_utc','protocolo','porta_destino','ips_b1'],
                   sorted((d,p,po,n) for (d,p,po), n in diario_porta.items()))
        csv_gravar(saida / 'b1_por_hora_utc.csv', ['hora_utc','ips_b1'], sorted(horas.items()))
        csv_gravar(saida / 'b1_por_dia_semana.csv', ['dia_semana_segunda_0','ips_b1'],
                   sorted(dia_semana.items()))
        csv_gravar(saida / 'b1_flags_tcp.csv', ['categoria','ips_b1'], sorted(flags.items()))
        saida_resumo = {
            'populacao_ips': total_ips, 'ips_b1': analisados,
            'percentual_b1_populacao': round(100*analisados / total_ips, 4) if total_ips else None,
            'protocolos': dict(sorted(protocolos.items())),
            'portas_tcp_udp_distintas_observadas': len(portas),
            'top_20_portas': [dict(protocolo=p, porta=po, ips=n)
                              for (p, po), n in sorted(portas.items(), key=lambda x:(-x[1], x[0]))[:20]],
            'meses': sorted({m for m, _ in mensal}),
            'diagnosticos': dict(diagnosticos),
            'limites': [
                'B1 significa 1 pacote NO DATASET INTEIRO, nunca 1 pacote por dia.',
                'Porta é de destino. ICMP não tem porta; tipo ICMP (ex.: Echo Request) não foi preservado.',
                'Região/zona AWS e IP de destino do sensor não estão no populacao.sqlite.',
                'Data e hora em UTC; não há garantia de cobertura idêntica dos sensores em todos os dias.',
                'Pacote isolado não comprova sondagem maliciosa, tentativa de exploração nem origem autêntica do IP.',
                'Todos os valores de portas são preservados, inclusive portas com um único IP.'
            ]
        }
        (saida / 'resumo_b1.json').write_text(json.dumps(saida_resumo, ensure_ascii=False, indent=2),
                                               encoding='utf-8')
        gerar_graficos(saida, mensal, diario, portas, diario_porta)
        print(json.dumps({k: saida_resumo[k] for k in ('populacao_ips', 'ips_b1', 'percentual_b1_populacao', 'protocolos', 'diagnosticos')},
                         indent=2, ensure_ascii=False))
        print('Saídas em:', saida.resolve())
    finally:
        con.close()


def main():
    p = argparse.ArgumentParser(description='Analisa todos os IPs B1 (1 pacote no dataset completo).')
    p.add_argument('--banco', type=Path, required=True, help='populacao.sqlite da extração integral')
    p.add_argument('--saida', type=Path, default=Path('outputs/analise_b1'))
    p.add_argument('--sem-eventos', action='store_true', help='Não exporta CSV com 1 linha por IP; demais resultados permanecem')
    args = p.parse_args()
    analisar(args.banco, args.saida, args.sem_eventos)


if __name__ == '__main__':
    main()
