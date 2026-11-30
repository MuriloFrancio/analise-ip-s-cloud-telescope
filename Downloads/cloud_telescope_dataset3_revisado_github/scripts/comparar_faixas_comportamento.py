#!/usr/bin/env python3
# -*- coding: utf-8 -*-
r"""Compara criterios de intensidade usando caracteristicas comportamentais.

A leitura e feita a partir de resumos de IPs ja reconstruidos; nao abre PCAPs.
Compara cortes 10/1000, Multi-Otsu 4/52 e P75/P99 9/1480. Medidas:
  - persistencia: dias observados;
  - diversidade: numero de combinacoes protocolo/porta e de protocolos observados;
  - recorrencia: observacoes em mais de um dia e retornos apos pausas >=30 dias.

IMPORTANTE: A amostra do Cloud Telescope foi estratificada por 10/1000.
Por isso, para estimar caracteristicas da POPULACAO, usamos pesos inversos
as fracoes de amostragem originais (dentro de cada faixa, assumindo sorteio
aleatorio). Sem essa correcao, percentuais dos outros metodos sao enviesados.
Medidas por IP nao implicam ataques e nao demonstram que os cortes sao otimos.

Exemplos (PowerShell, a partir da raiz do projeto):
    py .\scripts\comparar_faixas_comportamento.py `
      --entrada ".\outputs\completo\amostra_60000\resumo_ips.csv" `
      --saida ".\outputs\completo\validacao_comportamento"

Se a entrada for uma pasta, procura resumo_ips.csv e, em seguida,
ips_clusterizados.csv. Tambem aceita ips_clusterizados.csv diretamente.

Requer: py -m pip install numpy matplotlib
"""
from __future__ import annotations

import argparse
import csv
from collections import defaultdict
from pathlib import Path

import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
import numpy as np

# Quantidades da auditoria completa. Ajuste APENAS ao usar outro dataset.
POP_ORIG = {"baixa": 1_456_097, "media": 386_082, "alta": 22_932}
METODOS = {
    "Atual 10/1000": (10, 1000),
    "Multi-Otsu 4/52": (4, 52),
    "P75/P99 9/1480": (9, 1480),
}
FAIXAS = ("Baixa", "Média", "Alta")


def escolher_arquivo(entrada: Path) -> Path:
    if entrada.is_file():
        return entrada
    for nome in ("resumo_ips.csv", "ips_clusterizados.csv"):
        p = entrada / nome
        if p.is_file():
            return p
    raise FileNotFoundError(f"Sem resumo_ips.csv ou ips_clusterizados.csv em {entrada}")


def ler_resumos(caminho: Path):
    campos = {
        "ip", "faixa_amostragem", "pacotes_lidos_piloto", "dias_observados",
        "portas_tcp_distintas_todo_periodo", "portas_udp_distintas_todo_periodo",
        "maior_intervalo_sem_observacao_dias", "tcp", "udp", "icmp"
    }
    linhas = []
    with caminho.open('r', newline='', encoding='utf-8-sig') as arq:
        rd = csv.DictReader(arq)
        faltam = campos.difference(rd.fieldnames or [])
        if faltam:
            raise ValueError(f"Colunas ausentes: {sorted(faltam)}")
        vistos = set()
        for r in rd:
            ip = r['ip']
            if ip in vistos:
                raise ValueError(f"IP duplicado no arquivo: {ip}")
            vistos.add(ip)
            faixa = r['faixa_amostragem'].strip().lower().replace('é', 'e')
            if faixa not in POP_ORIG:
                raise ValueError(f"Faixa original desconhecida para {ip}: {faixa}")
            def numero(c):
                return int(float(r[c]))
            total = numero('pacotes_lidos_piloto')
            dias = numero('dias_observados')
            if total < 1 or dias < 1 or dias > total:
                raise ValueError(f"Total/dias inconsistentes em {ip}: {total}/{dias}")
            portas_tcp = numero('portas_tcp_distintas_todo_periodo')
            portas_udp = numero('portas_udp_distintas_todo_periodo')
            tcp = numero('tcp'); udp = numero('udp'); icmp = numero('icmp')
            gap = numero('maior_intervalo_sem_observacao_dias')
            linhas.append((ip, faixa, total, dias, portas_tcp + portas_udp,
                           int(tcp > 0) + int(udp > 0) + int(icmp > 0),
                           int(tcp == 0 and udp == 0 and icmp > 0),
                           max(0, gap)))
    if not linhas:
        raise ValueError('Arquivo vazio')
    return linhas


def mediana_ponderada(valores, pesos):
    if len(valores) == 0:
        return float('nan')
    ordem = np.argsort(valores, kind='stable')
    cumul = np.cumsum(pesos[ordem])
    return float(valores[ordem][np.searchsorted(cumul, cumul[-1]/2, side='left')])


def media_pct(mascara, pesos):
    return round(float(100 * pesos[mascara].sum() / pesos.sum()), 2) if pesos.sum() else float('nan')


def calcular(linhas):
    arr = np.array([x[2:] for x in linhas], dtype='int64')
    total, dias, portas, protos, icmp_only, gap = arr.T
    origens = np.array([x[1] for x in linhas], dtype='U6')
    contagem_amostra = {x: int((origens == x).sum()) for x in POP_ORIG}
    pesos = np.array([POP_ORIG[f] / contagem_amostra[f] for f in origens], dtype='float64')
    if any(n == 0 for n in contagem_amostra.values()):
        raise ValueError('Todos os estratos originais devem estar representados na amostra')

    dados = []
    distrib_dias = []
    for metodo, (lim1, lim2) in METODOS.items():
        grupo = np.where(total < lim1, 'Baixa', np.where(total < lim2, 'Média', 'Alta'))
        for faixa in FAIXAS:
            idx = grupo == faixa
            n = int(idx.sum())
            if not n:
                continue
            w = pesos[idx]
            d, p, pr, ic, g = dias[idx], portas[idx], protos[idx], icmp_only[idx], gap[idx]
            multi = d >= 2
            retorna_30 = multi & (g >= 30)
            med = lambda a: round(mediana_ponderada(a, w), 2)
            dados.append({
                'metodo': metodo, 'faixa': faixa, 'ips_na_amostra': n,
                'ips_populacao_estimados': round(w.sum()),
                'pct_populacao_estimado': round(100 * w.sum()/sum(POP_ORIG.values()), 2),
                'mediana_dias_observados': med(d),
                'pct_1_dia': media_pct(d == 1, w),
                'pct_2_ou_mais_dias': media_pct(multi, w),
                'pct_30_ou_mais_dias': media_pct(d >= 30, w),
                'mediana_portas_tcp_udp': med(p),
                'pct_2_ou_mais_protocolos': media_pct(pr >= 2, w),
                'pct_apenas_icmp': media_pct(ic == 1, w),
                'pct_retorno_apos_30_dias_todos': media_pct(retorna_30, w),
                'pct_retorno_apos_30_dias_entre_multidia':
                    media_pct(retorna_30[multi], w[multi]) if multi.any() else float('nan'),
                'mediana_maior_pausa_sem_observacao_dias': med(g),
            })
            # Distribuicao de dias distintos observados (ponderada pela origem do IP)
            bins = [('1 dia', d == 1), ('2-9 dias', (d >= 2) & (d <= 9)),
                    ('10-29 dias', (d >= 10) & (d < 30)), ('30+ dias', d >= 30)]
            for titulo, mascara in bins:
                distrib_dias.append({'metodo': metodo, 'faixa': faixa,
                                    'categoria_dias': titulo, 'pct_estimado': media_pct(mascara, w)})
    return dados, distrib_dias, contagem_amostra


def csv_salvar(caminho, linhas):
    if not linhas:
        return
    with caminho.open('w', newline='', encoding='utf-8-sig') as arq:
        w = csv.DictWriter(arq, fieldnames=list(linhas[0]))
        w.writeheader()
        w.writerows(linhas)


def graficos(saida, dados, distribuicao):
    plt.rcParams.update({'font.size': 10, 'axes.grid': True, 'grid.alpha': .15})
    fig, axs = plt.subplots(2, 2, figsize=(12, 8), constrained_layout=True)
    metricas = [
        ('mediana_dias_observados', 'Mediana de dias observados'),
        ('mediana_portas_tcp_udp', 'Mediana de portas TCP/UDP distintas'),
        ('pct_2_ou_mais_protocolos', 'IPs com 2+ protocolos (%)'),
        ('pct_retorno_apos_30_dias_entre_multidia',
         'Retorno após ≥30 dias, entre IPs com 2+ dias (%)'),
    ]
    for ax, (col, nome) in zip(axs.ravel(), metricas):
        x = np.arange(len(METODOS)); largura = .25
        for i, faixa in enumerate(FAIXAS):
            yy = [next((r[col] for r in dados if r['metodo'] == met and r['faixa'] == faixa), np.nan)
                  for met in METODOS]
            ax.bar(x + (i-1)*largura, yy, largura, label=faixa)
        ax.set_xticks(x, list(METODOS), rotation=12, ha='right')
        ax.set_title(nome)
        if ax in (axs[0,0], axs[0,1]):
            ax.legend(ncol=3, fontsize=8)
    fig.suptitle('Perfis comportamentais por método de corte — estimativas ponderadas', fontsize=13)
    fig.savefig(saida / 'comparacao_comportamentos.png', dpi=170)
    plt.close(fig)

    fig, axes = plt.subplots(1, 3, figsize=(14, 4.7), sharey=True, constrained_layout=True)
    categorias = ['1 dia', '2-9 dias', '10-29 dias', '30+ dias']
    for ax, metodo in zip(axes, METODOS):
        base = np.zeros(3)
        for cat in categorias:
            val = [next((r['pct_estimado'] for r in distribuicao
                         if r['metodo'] == metodo and r['faixa'] == f and r['categoria_dias'] == cat), 0)
                   for f in FAIXAS]
            ax.bar(FAIXAS, val, bottom=base, label=cat)
            base += np.array(val)
        ax.set_title(metodo)
        ax.set_ylim(0, 100)
    axes[0].set_ylabel('Participação estimada dos IPs da faixa (%)')
    axes[-1].legend(loc='center left', bbox_to_anchor=(1.01, 0.5))
    fig.suptitle('Distribuição de dias observados dentro das faixas de intensidade', fontsize=13)
    fig.savefig(saida / 'distribuicao_dias_por_faixa.png', dpi=170, bbox_inches='tight')
    plt.close(fig)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--entrada', required=True, type=Path,
                    help='resumo_ips.csv, ips_clusterizados.csv ou pasta que contenha um deles')
    ap.add_argument('--saida', type=Path, default=Path('validacao_comportamento'))
    args = ap.parse_args()
    arquivo = escolher_arquivo(args.entrada)
    args.saida.mkdir(parents=True, exist_ok=True)
    linhas = ler_resumos(arquivo)
    dados, dist, cnt = calcular(linhas)
    csv_salvar(args.saida / 'comparacao_comportamental_faixas.csv', dados)
    csv_salvar(args.saida / 'distribuicao_dias_por_faixa.csv', dist)
    graficos(args.saida, dados, dist)
    print('Arquivo analisado:', arquivo)
    print('IPs na amostra:', len(linhas), '| Faixas originais:', cnt)
    print('Pesos por estrato: ', {f: round(POP_ORIG[f]/cnt[f], 3) for f in POP_ORIG})
    print('\nResumo do criterio atual (medidas com ponderacao):')
    for r in dados:
        if r['metodo'] == 'Atual 10/1000':
            print(f" {r['faixa']:5s} | mediana dias={r['mediana_dias_observados']:5.0f} | "
                  f"mediana portas={r['mediana_portas_tcp_udp']:5.0f} | "
                  f"2+ protocolos={r['pct_2_ou_mais_protocolos']:5.1f}% | "
                  f"retorno apos 30d (entre multidia)={r['pct_retorno_apos_30_dias_entre_multidia']:5.1f}%")
    print('\nArquivos em:', args.saida.resolve())
    print('Nota: estatisticas comportamentais sao estimadas pela amostra, nao observadas em todos os IPs.')


if __name__ == '__main__':
    main()
