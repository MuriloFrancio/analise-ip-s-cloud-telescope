#!/usr/bin/env python3
"""Analise exploratoria da distribuicao de pacotes por IP de origem.

Le a tabela `origens` criada na auditoria integral, nao abre os PCAPs.
Gera medidas, graficos e uma comparacao com uma amostra estratificada.

Exemplo:
    py justificar_amostragem_cloud_telescope.py \
       --banco .\auditoria_integral\auditoria.sqlite \
       --saida .\validacao_amostragem \
       --amostra 12068 25000 22932

Amostra: baixa (1 a 9), media (10 a 999), alta (1000+).
Os cortes sao hipoteses a avaliar, nao pontos otimos provados pelo script.
"""
import argparse
import csv
import math
import sqlite3
from pathlib import Path

import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
import numpy as np

FAIXAS = ['Baixa (1–9)', 'Média (10–999)', 'Alta (1000+)']

def ler_volumes(banco):
    with sqlite3.connect(banco) as con:
        # Uma observacao = um IP, e seu valor = pacotes recebidos dos sensores.
        n = con.execute('SELECT COUNT(*) FROM origens WHERE pacotes > 0').fetchone()[0]
        if n == 0:
            raise ValueError('Tabela origens vazia. Execute auditoria com --perfil-origens.')
        vetor = np.fromiter((p for (p,) in con.execute('SELECT pacotes FROM origens WHERE pacotes > 0')),
                              dtype=np.int64, count=n)
    return vetor

def classificar(volumes, c1=10, c2=1000):
    if not (1 < c1 < c2):
        raise ValueError('Limiar inferior deve ser menor que superior')
    return [volumes < c1, (volumes >= c1) & (volumes < c2), volumes >= c2]

def linhas_faixas(volumes,c1,c2):
    total = volumes.sum(dtype=np.int64)
    masks = classificar(volumes,c1,c2)
    return [dict(faixa=n,n_ips=int(m.sum()),pct_ips=100*int(m.sum())/len(volumes),
                 pacotes=int(volumes[m].sum(dtype=np.int64)),
                 pct_pacotes=100*int(volumes[m].sum(dtype=np.int64))/total)
            for n,m in zip([f'1–{c1-1}',f'{c1}–{c2-1}',f'{c2} ou mais'],masks)]

def tabela_csv(caminho,registros):
    if not registros: return
    with caminho.open('w',encoding='utf-8-sig',newline='') as f:
        w=csv.DictWriter(f,fieldnames=list(registros[0]));w.writeheader();w.writerows(registros)

def salvar_grafico(caminho):
    plt.tight_layout()
    plt.savefig(caminho,dpi=180,bbox_inches='tight')
    plt.close()

def main():
    p=argparse.ArgumentParser(description='Justificativa matematica da estratificacao de IPs do Cloud Telescope')
    p.add_argument('--banco',type=Path,required=True)
    p.add_argument('--saida',type=Path,default=Path('validacao_amostragem'))
    p.add_argument('--amostra',nargs=3,type=int,metavar=('BAIXA','MEDIA','ALTA'),
                   help='Numero de IPs efetivamente selecionados de cada faixa; ex.: 12068 25000 22932')
    args=p.parse_args()
    if not args.banco.is_file():p.error('Banco SQLite nao encontrado: '+str(args.banco))
    args.saida.mkdir(parents=True,exist_ok=True)
    v=ler_volumes(args.banco)
    v.sort()
    total=int(v.sum(dtype=np.int64))
    n=len(v)
    linhas=linhas_faixas(v,10,1000)
    tabela_csv(args.saida/'distribuicao_faixas.csv',linhas)
    for r in linhas:
        print(f"{r['faixa']:12s} IPs={r['n_ips']:>10,} ({r['pct_ips']:6.2f}%) | pacotes={r['pacotes']:>12,} ({r['pct_pacotes']:6.2f}%)")

    # 1) Histograma: escala logaritmica em x, devido a cauda longa.
    plt.figure(figsize=(10,5.5))
    bins=np.logspace(0,math.log10(int(v[-1])+1),40)
    plt.hist(v,bins=bins,color='#3b82ad',edgecolor='white',linewidth=0.4)
    plt.xscale('log');plt.yscale('log')
    plt.axvline(10,color='#d18b34',ls='--',lw=1.8,label='Limite baixa/média: 10')
    plt.axvline(1000,color='#bb4258',ls='--',lw=1.8,label='Limite média/alta: 1000')
    plt.xlabel('Pacotes observados por IP (escala log)')
    plt.ylabel('Quantidade de IPs (escala log)')
    plt.title('Distribuição de intensidade por origem — população completa')
    plt.grid(alpha=.13);plt.legend()
    salvar_grafico(args.saida/'histograma_log_pacotes_por_ip.png')

    # 2) Proporcoes: uso deliberado de duas escalas em paineis separados.
    fig,axes=plt.subplots(1,2,figsize=(11.5,4.7),sharex=True)
    nomes=['Baixa','Média','Alta']
    for ax,campo,title in zip(axes,['pct_ips','pct_pacotes'],['Participação nos IPs','Participação nos pacotes']):
        ys=[row[campo] for row in linhas]
        bars=ax.bar(nomes,ys,color=['#6299c0','#7d9e8d','#b76c65'])
        ax.set_ylim(0,105);ax.set_ylabel('% da população' if campo=='pct_ips' else '% dos pacotes')
        ax.set_title(title);ax.grid(axis='y',alpha=.17)
        for bar,y in zip(bars,ys):ax.text(bar.get_x()+bar.get_width()/2,y+1.2,f'{y:.2f}%',ha='center',fontsize=10)
    fig.suptitle('Duas distribuições distintas: número de IPs vs. tráfego')
    salvar_grafico(args.saida/'participacao_ips_vs_pacotes.png')

    # 3) Curva de Lorenz: desigualdade de participacao no trafego.
    cumul=np.cumsum(v,dtype=np.int64)
    xs=np.arange(1,n+1,dtype=float)/n
    ys=cumul/total
    plt.figure(figsize=(7.5,6))
    plt.plot(np.r_[0,xs],np.r_[0,ys],label='Distribuição observada',lw=2,color='#3275a8')
    plt.plot([0,1],[0,1],ls='--',label='Igualdade hipotética',color='#888888')
    plt.xlabel('Fração acumulada de IPs (ordem crescente de pacotes)')
    plt.ylabel('Fração acumulada de pacotes')
    plt.title('Curva de Lorenz — concentração do tráfego')
    plt.legend();plt.grid(alpha=.15)
    salvar_grafico(args.saida/'curva_lorenz.png')

    # 4) Percentis e participacao da cauda.
    percentis=[25,50,75,90,95,99,99.9]
    registro_perc=[dict(percentil=p,pacotes_por_ip=float(np.percentile(v,p))) for p in percentis]
    tabela_csv(args.saida/'percentis.csv',registro_perc)
    top=[]
    for pct in [0.1,1,5,10]:
        k=max(1,math.ceil(n*pct/100))
        top.append(dict(top_pct_ips=pct,n_ips=k,pct_pacotes=100*int(v[-k:].sum(dtype=np.int64))/total))
    tabela_csv(args.saida/'concentracao_top_ips.csv',top)

    # 5) Sensibilidade aos limiares — alternativas propostas, nao otimizadas.
    cenarios=[]
    for a,b in [(10,100),(10,1000),(10,1500),(100,1000)]:
        for r in linhas_faixas(v,a,b):
            cenarios.append(dict(limiar_1=a,limiar_2=b,**r))
    tabela_csv(args.saida/'sensibilidade_limites.csv',cenarios)

    # 6) Amostra estratificada; compara com a verdadeira proporcao dos estratos.
    if args.amostra:
        amostra=args.amostra
        if any(m<0 or m>r['n_ips'] for m,r in zip(amostra,linhas)):
            p.error('Amostra nao pode exceder o numero disponivel de IPs por faixa.')
        if sum(amostra)==0:p.error('Amostra vazia')
        registro=[]
        for nome,s,r in zip(nomes,amostra,linhas):
            N=r['n_ips']
            p95=0 if s==N else (196*math.sqrt(0.25/s*(N-s)/(N-1)) if s>0 else float('nan'))
            registro.append(dict(faixa=nome,ips_na_populacao=N,percentual_populacao=r['pct_ips'],
                                 ips_na_amostra=s,percentual_amostra=100*s/sum(amostra),
                                 fracao_amostrada_pct=100*s/N,
                                 erro_maximo_95_pct_pontos=p95))
        tabela_csv(args.saida/'comparacao_populacao_amostra.csv',registro)
        pos=np.arange(3); largura=.36
        plt.figure(figsize=(9,5))
        plt.bar(pos-largura/2,[r['percentual_populacao'] for r in registro],largura,label='População')
        plt.bar(pos+largura/2,[r['percentual_amostra'] for r in registro],largura,label='Amostra estratificada')
        plt.xticks(pos,nomes);plt.ylabel('Percentual dos IPs')
        plt.title(f'Composição da população vs. amostra (n={sum(amostra):,})')
        plt.legend();plt.grid(axis='y',alpha=.15)
        salvar_grafico(args.saida/'populacao_vs_amostra.png')
        print('\nComposição da amostra:')
        for r in registro: print(f"{r['faixa']}: {r['ips_na_amostra']:,} IPs | {r['percentual_amostra']:.2f}% da amostra | cobertura da faixa {r['fracao_amostrada_pct']:.2f}%")
    print(f'\nResultados em: {args.saida.resolve()}')
    print('ATENÇÃO: limites 10/1000 são critérios operacionais; teste a sensibilidade e estabilidade dos clusters.')
    print('Margem de erro de proporções só vale para sorteio aleatório simples dentro de cada faixa.')

if __name__=='__main__': main()
