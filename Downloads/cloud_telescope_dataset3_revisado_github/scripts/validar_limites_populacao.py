#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Valida cortes de intensidade na POPULAÇÃO COMPLETA, sem usar clusters/amostras.

Entrada: populacao.sqlite com tabela origens_resumo, gerada por
          extrair_comportamento_populacao.py.
Saída: CSVs e gráficos com as mesmas medidas e unidades nos dois lados de
       10 e 1.000 pacotes, sem selecionar 60 mil IPs previamente.
"""
from __future__ import annotations

import argparse
import csv
import json
from pathlib import Path
import sqlite3

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

JANELAS = {10: (5, 15, 1), 1000: (500, 1499, 100)}


def pct(a):
    return float(np.mean(a) * 100) if len(a) else None


def mediana(a):
    return float(np.median(a)) if len(a) else None


def estrato_por_volume(con):
    """Contagem de IPs e pacotes para toda a população (sem amostragem)."""
    rows = con.execute("""
      SELECT CASE WHEN pacotes=1 THEN 'B1: 1'
                  WHEN pacotes<=9 THEN 'B2: 2-9'
                  WHEN pacotes<=999 THEN 'M: 10-999'
                  ELSE 'A: 1000+' END classe,
             COUNT(*), SUM(pacotes)
      FROM origens_resumo GROUP BY classe
    """).fetchall()
    d = {rotulo: (int(n), int(p)) for rotulo, n, p in rows}
    totais = sum(v[0] for v in d.values()), sum(v[1] for v in d.values())
    result = []
    for classe in ['B1: 1','B2: 2-9','M: 10-999','A: 1000+']:
        n, p = d.get(classe, (0,0))
        result.append({'classe':classe, 'ips':n,'pacotes':p,
                       'pct_ips': n/totais[0]*100 if totais[0] else 0,
                       'pct_pacotes':p/totais[1]*100 if totais[1] else 0})
    return result, totais


def carregar_janelas(con):
    """Busca só IPs próximos aos cortes; mantém distribuição observada EXATA."""
    sql = """SELECT pacotes,dias_observados,portas_tcp_udp_distintas,
                    tcp,udp,icmp,outros,maior_intervalo_sem_observacao_dias
             FROM origens_resumo WHERE pacotes BETWEEN 5 AND 15
                                   OR pacotes BETWEEN 500 AND 1499"""
    grupos = {}
    for corte,(ini,fim,passo) in JANELAS.items():
        grupos[corte] = {x: [] for x in range(ini, fim+1, passo)}
    n = 0
    for pac,dias,portas,tcp,udp,icmp,outros,intervalo in con.execute(sql):
        corte = 10 if pac <= 15 else 1000
        ini,_,passo = JANELAS[corte]
        chave = ini + ((pac-ini)//passo)*passo
        grupos[corte][chave].append((pac,dias,portas,tcp,udp,icmp,outros,intervalo))
        n += 1
    print(f"IPs na população próximos aos limites: {n:,}")
    return grupos


def medidas(rows):
    if not rows:
        return None
    x = np.asarray(rows, dtype=np.int64)
    pac = x[:,0]
    dias = x[:,1]
    portas = x[:,2]
    tcp,udp,icmp,outros = (x[:,j] for j in (3,4,5,6))
    gap = x[:,7]
    protocolos = ((tcp>0).astype(int)+(udp>0).astype(int)+(icmp>0).astype(int)+(outros>0).astype(int))
    com_portas = tcp+udp > 0
    multi_dias = dias >= 2
    return {
        'n_ips':len(x),
        'min_pacotes':int(pac.min()),'max_pacotes':int(pac.max()),
        'mediana_dias':mediana(dias),
        'pct_multidias':pct(multi_dias),
        'pct_multiplos_protocolos':pct(protocolos>=2),
        'n_com_tcp_udp':int(com_portas.sum()),
        'mediana_portas_tcp_udp':mediana(portas[com_portas]),
        'pct_multiplas_portas_entre_tcp_udp':pct(portas[com_portas]>=2),
        'n_com_multidias':int(multi_dias.sum()),
        'pct_retorno_30_entre_multidias':pct(gap[multi_dias]>=30),
        'pacotes_totais':int(pac.sum()),
    }


def salvar_csv(caminho, linhas):
    if not linhas:
        return
    with caminho.open('w', newline='', encoding='utf-8-sig') as f:
        writer=csv.DictWriter(f,fieldnames=list(linhas[0]))
        writer.writeheader()
        writer.writerows(linhas)


def graficos(serie, corte, pasta):
    configuracoes = [
      ('pct_multidias', 'IPs observados em pelo menos 2 dias', 'IPs (%)', 'multidias'),
      ('mediana_dias','Mediana de dias observados','Dias (mediana)','dias'),
      ('mediana_portas_tcp_udp','Mediana de portas distintas em IPs TCP/UDP','Portas (mediana)','portas'),
      ('pct_multiplos_protocolos','IPs com 2+ categorias de protocolos','IPs (%)','protocolos'),
    ]
    for coluna,titulo,eixo,sufixo in configuracoes:
        xs = np.arange(len(serie))
        ys = [row[coluna] if row[coluna] is not None else float('nan') for row in serie]
        fig,ax=plt.subplots(figsize=(10,4.8))
        ax.plot(xs, ys, marker='o')
        if corte == 10:
            labels = [str(row['faixa_inicio']) for row in serie]
            limite_no_x = 4.5
        else:
            labels = [f"{row['faixa_inicio']}–{row['faixa_fim']}" for row in serie]
            limite_no_x = 4.5
        ax.axvline(limite_no_x, linestyle='--', label=f'Corte operacional: {corte}')
        ax.set_xticks(xs, labels, rotation=40, ha='right')
        ax.set_ylabel(eixo)
        ax.set_xlabel('Pacotes por IP no período completo')
        ax.set_title(f'Corte {corte} — {titulo} (população completa)')
        ax.grid(alpha=0.2)
        ax.legend()
        fig.tight_layout()
        fig.savefig(pasta/f'limite_{corte}_{sufixo}.png',dpi=150)
        plt.close(fig)


def main():
    p=argparse.ArgumentParser(description='Estuda os limites 10/1000 em todos os IPs da população')
    p.add_argument('--banco',required=True,type=Path)
    p.add_argument('--saida',type=Path,default=Path('outputs/validacao_limites_populacao'))
    p.add_argument('--pcaps-esperados',type=int,default=21326,
                   help='Quantidade de PCAPs esperados no dataset completo (padrão 21326)')
    p.add_argument('--permitir-parcial',action='store_true',
                   help='Permite gerar gráficos de teste com banco incompleto, marcados como parciais')
    args=p.parse_args()
    if not args.banco.is_file():
        p.error(f'Banco não encontrado: {args.banco}')
    args.saida.mkdir(parents=True,exist_ok=True)
    with sqlite3.connect(f'file:{args.banco.resolve().as_posix()}?mode=ro',uri=True) as con:
        tabelas = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if 'origens_resumo' not in tabelas:
            p.error('Falta a tabela origens_resumo; rode a etapa de extração e sumarização primeiro.')
        n_ok=con.execute("SELECT COUNT(*) FROM arquivos WHERE status='ok'").fetchone()[0]
        n_erro=con.execute("SELECT COUNT(*) FROM arquivos WHERE status='erro'").fetchone()[0]
        parcial=n_ok!=args.pcaps_esperados or n_erro>0
        if parcial and not args.permitir_parcial:
            p.error(f'Banco incompleto: {n_ok} PCAPs OK de {args.pcaps_esperados} esperados; {n_erro} erro(s). Use --permitir-parcial APENAS para teste.')
        faixas, totais = estrato_por_volume(con)
        grupos = carregar_janelas(con)
    salvar_csv(args.saida/'populacao_por_faixa.csv',faixas)
    resumos = []
    bins = []
    for corte,(inicio,fim,passo) in JANELAS.items():
        dados = grupos[corte]
        for rotulo,linhas in (('abaixo',[p for k,rows in dados.items() if k < corte for p in rows]),
                             ('acima',[p for k,rows in dados.items() if k >= corte for p in rows])):
            resultado=medidas(linhas)
            if resultado:
                resumos.append({'limite':corte,'lado':rotulo,**resultado})
        for a in sorted(dados):
            r=medidas(dados[a])
            if r:
                bins.append({'limite':corte,'faixa_inicio':a,
                             'faixa_fim':min(a+passo-1,fim),**r})
        graf_rows = [v for v in bins if v['limite']==corte]
        graficos(graf_rows,corte,args.saida)
    salvar_csv(args.saida/'comparacao_janelas_populacao.csv',resumos)
    salvar_csv(args.saida/'indicadores_por_intervalo_populacao.csv',bins)
    metadata={'origens':totais[0],'pacotes':totais[1], 'pcaps_ok':n_ok,
              'pcaps_esperados':args.pcaps_esperados,'pcaps_com_erro':n_erro,
              'populacao_completa':not parcial,
              'aviso':('PARCIAL: não usar para fundamentar cortes' if parcial else
                       'Contagens descritivas de todos os IPs; transições não provam limites naturais.'),
              'nota':('Mais pacotes aumentam a oportunidade de novos dias/portas. '
                      'Não comparar como efeito causal. Uma porta não comprova ataque.')}
    (args.saida/'metodologia.json').write_text(json.dumps(metadata,indent=2,ensure_ascii=False),encoding='utf-8')
    print('RESULTADO:',json.dumps(metadata,ensure_ascii=False))
    for r in resumos:
        print(f"  Corte {r['limite']} {r['lado']}: {r['n_ips']:,} IPs | mediana de dias {r['mediana_dias']} | 2+ dias {r['pct_multidias']:.1f}%")
    print('Arquivos em:',args.saida.resolve())

if __name__ == '__main__':
    main()
