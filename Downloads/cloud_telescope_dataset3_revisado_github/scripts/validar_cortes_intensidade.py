#!/usr/bin/env python3
"""Avalia, na populacao completa do SQLite, cortes de intensidade por origem.

Usa somente a tabela origens (ip_origem, pacotes), criada com --perfil-origens.
Compara cortes operacionais com Multi-Otsu sobre log10(pacotes) e percentis.
Nenhum corte e interpretado como evidencia de ataque ou de autoria.

Instalacao: py -m pip install numpy matplotlib
Execucao: py validar_cortes_intensidade.py --banco ".\\auditoria_integral\\auditoria.sqlite" --saida ".\\validacao_cortes"
"""
from __future__ import annotations

import argparse
import csv
import math
import sqlite3
from pathlib import Path

import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
import numpy as np


def carregar_pacotes(banco: Path) -> np.ndarray:
    with sqlite3.connect(banco) as con:
        existe = con.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='origens'").fetchone()
        if not existe:
            raise ValueError("Tabela origens nao encontrada. Rode a auditoria com --perfil-origens.")
        n = con.execute("SELECT COUNT(*) FROM origens WHERE pacotes > 0").fetchone()[0]
        if not n:
            raise ValueError("A tabela origens nao contem IPs com pacotes.")
        cursor = con.execute("SELECT pacotes FROM origens WHERE pacotes > 0")
        return np.fromiter((r[0] for r in cursor), dtype=np.int64, count=n)


def multi_otsu(logs: np.ndarray, bins: int) -> tuple[int, int]:
    """Dois pontos de corte que maximizam separacao entre 3 classes no histograma log.

    Otsu de 3 classes: maximiza a variancia ponderada ENTRE as classes.
    Aplica-se na contagem de pacotes em escala log10, nao nos IPs textuais.
    """
    freq, edges = np.histogram(logs, bins=bins)
    weight = freq.astype(float)
    centers = (edges[:-1] + edges[1:]) / 2
    cw = np.r_[0.0, np.cumsum(weight)]
    cm = np.r_[0.0, np.cumsum(weight * centers)]
    w_all = cw[-1]
    mean_all = cm[-1] / w_all
    best = (-np.inf, None, None)
    for i in range(1, bins - 1):
        w1 = cw[i]
        if w1 <= 0:
            continue
        mu1 = cm[i] / w1
        for j in range(i + 1, bins):
            w2, w3 = cw[j] - cw[i], cw[-1] - cw[j]
            if w2 <= 0 or w3 <= 0:
                continue
            mu2 = (cm[j] - cm[i]) / w2
            mu3 = (cm[-1] - cm[j]) / w3
            between = (w1 * (mu1 - mean_all)**2
                       + w2 * (mu2 - mean_all)**2
                       + w3 * (mu3 - mean_all)**2)
            if between > best[0]:
                best = (between, i, j)
    if best[1] is None:
        raise ValueError("Distribuicao insuficiente para calcular tres classes.")
    c1 = max(2, int(math.ceil(10.0 ** edges[best[1]])))
    c2 = max(c1 + 1, int(math.ceil(10.0 ** edges[best[2]])))
    return c1, c2


def descrever(pacotes: np.ndarray, c1: int, c2: int, metodo: str) -> list[dict]:
    n, total = len(pacotes), int(pacotes.sum())
    bounds = [(1, c1 - 1, 'Baixa'), (c1, c2 - 1, 'Media'), (c2, int(pacotes.max()), 'Alta')]
    saida = []
    for low, high, nome in bounds:
        mascara = (pacotes >= low) & (pacotes <= high)
        subset = pacotes[mascara]
        count = int(subset.size)
        pacote_total = int(subset.sum())
        saida.append({'metodo': metodo, 'classe': nome, 'pacotes_min': low,
                      'pacotes_max': high, 'ips': count,
                      'pct_ips': round(100 * count / n, 4),
                      'pacotes': pacote_total,
                      'pct_pacotes': round(100 * pacote_total / total, 4)})
    return saida


def separacao(logs: np.ndarray, p: np.ndarray, c1: int, c2: int) -> float:
    """Percentual da variancia log explicada pelas classes, nao qualidade de clusters."""
    classes = np.searchsorted([c1, c2], p, side='right')
    mu = float(logs.mean())
    sst = float(np.sum((logs - mu)**2))
    sse = 0.0
    for k in range(3):
        valores = logs[classes == k]
        if valores.size:
            sse += float(np.sum((valores - valores.mean())**2))
    return 100 * (1 - sse / sst) if sst else float('nan')


def grafico_histograma(logs, atual, auto, pasta):
    fig, ax = plt.subplots(figsize=(10, 5.3))
    freq, edges = np.histogram(logs, bins=95)
    ax.stairs(freq, 10**edges, fill=True, alpha=.45, label='IPs (histograma log)')
    ax.set_xscale('log')
    ax.set_yscale('log')
    for x in atual:
        ax.axvline(x, linestyle='--', color='tab:orange', linewidth=1.7)
    for x in auto:
        ax.axvline(x, linestyle=':', color='tab:green', linewidth=1.7)
    from matplotlib.lines import Line2D
    ax.legend(handles=[Line2D([0],[0],color='tab:orange',linestyle='--',label=f'Cortes atuais: {atual[0]}/{atual[1]}'),
                       Line2D([0],[0],color='tab:green',linestyle=':',label=f'Multi-Otsu: {auto[0]}/{auto[1]}')])
    ax.set_title('Distribuicao completa de pacotes por IP e pontos de corte')
    ax.set_xlabel('Pacotes por IP durante o periodo (escala log)')
    ax.set_ylabel('Quantidade de IPs (escala log)')
    ax.grid(alpha=.13)
    fig.tight_layout()
    fig.savefig(pasta/'histograma_comparacao_cortes.png', dpi=170)
    plt.close(fig)


def grafico_acumuladas(pacotes, atual, auto, pasta):
    ordenado = np.sort(pacotes)
    xs, counts = np.unique(ordenado, return_counts=True)
    n = len(pacotes)
    cum_ips = np.cumsum(counts) / n * 100
    cum_pkts = np.cumsum(xs * counts) / int(pacotes.sum()) * 100
    fig, ax = plt.subplots(figsize=(10, 5.5))
    ax.plot(xs, cum_ips, label='% acumulado de IPs (ate o limite)')
    ax.plot(xs, cum_pkts, label='% acumulado de pacotes (ate o limite)')
    for x in atual:
        ax.axvline(x, linestyle='--', color='tab:orange', alpha=.8)
    for x in auto:
        ax.axvline(x, linestyle=':', color='tab:green', alpha=.7)
    ax.set_xscale('log')
    ax.set_ylim(-2, 102)
    ax.set_title('Curvas acumuladas por intensidade: IPs versus pacotes')
    ax.set_xlabel('Limite maximo de pacotes por IP (log)')
    ax.set_ylabel('Percentual acumulado (%)')
    ax.grid(alpha=.13)
    ax.legend()
    fig.tight_layout()
    fig.savefig(pasta/'curvas_acumuladas_por_intensidade.png', dpi=170)
    plt.close(fig)


def main():
    ap = argparse.ArgumentParser(description='Valida limites de intensidade com toda a populacao de IPs da auditoria')
    ap.add_argument('--banco', type=Path, required=True)
    ap.add_argument('--saida', type=Path, default=Path('validacao_cortes'))
    ap.add_argument('--limite-baixo', type=int, default=10)
    ap.add_argument('--limite-alto', type=int, default=1000)
    args = ap.parse_args()
    if not args.banco.is_file():
        ap.error(f'Banco nao encontrado: {args.banco}')
    if not (1 < args.limite_baixo < args.limite_alto):
        ap.error('Os limites devem satisfazer 1 < baixo < alto')
    args.saida.mkdir(parents=True, exist_ok=True)
    p = carregar_pacotes(args.banco)
    logs = np.log10(p)
    atual = (args.limite_baixo, args.limite_alto)
    auto = multi_otsu(logs, 256)
    quant = np.percentile(p, [75, 99], method='higher')
    percentis = (int(quant[0]) + 1, int(quant[1]) + 1)
    candidatos = [('Atual', atual), ('Multi-Otsu (256 bins)', auto), ('P75/P99', percentis)]
    rows = []
    for nome, (c1, c2) in candidatos:
        rows += descrever(p, c1, c2, nome)
    with (args.saida/'comparacao_cortes.csv').open('w', newline='', encoding='utf-8-sig') as f:
        wr = csv.DictWriter(f, fieldnames=list(rows[0]))
        wr.writeheader(); wr.writerows(rows)
    grafico_histograma(logs, atual, auto, args.saida)
    grafico_acumuladas(p, atual, auto, args.saida)
    print(f'IPs analisados: {len(p):,} | pacotes: {int(p.sum()):,}')
    print(f'Limites atuais: {atual}')
    print(f'Multi-Otsu: {auto}')
    print(f'P75/P99: {percentis}')
    print('\nProporcoes em cada classificacao:')
    for r in rows:
        print(f"  {r['metodo']:22s} {r['classe']:5s}: {r['ips']:>9,d} IPs "
              f"({r['pct_ips']:6.2f}%) | {r['pct_pacotes']:6.2f}% dos pacotes")
    print('\nVariancia log explicada por cada divisao (criterio comparativo, nao prova de significado):')
    for nome, (c1, c2) in candidatos:
        print(f'  {nome}: {separacao(logs, p, c1, c2):.2f}%')
    print('\nSensibilidade a resolucao da segmentacao (Multi-Otsu):')
    for bins in (64, 128, 256, 512):
        print(f'  {bins} bins: {multi_otsu(logs,bins)}')
    print(f'\nResultados: {args.saida.resolve()}')
    print('OBS: cortes matematicos descrevem VOLUME, nao intencao, risco ou padrao de ataque.')

if __name__ == '__main__':
    main()
