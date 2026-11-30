#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Exporta tabelas e gráficos globais + por região do banco regional.sqlite.

Mostra picos de pacotes, aumentos por porta (com denominador de protocolo)
e blocos de IP /24 por região. Não atribui picos a CVEs ou a eventos políticos.

O SQLite tem contagens de pacotes em portas_diarias e chaves distintas
(IP,região,dia) em ip_regiao_dia. Nunca confunda pacote com IP distinto.
"""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
import csv
from datetime import date, timedelta
import heapq
import json
import math
from pathlib import Path
import sqlite3
from statistics import median

import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt

CLASSES = ('B1','B2','M','A')


def csv_gravar(caminho, cabecalho, linhas):
    caminho.parent.mkdir(parents=True, exist_ok=True)
    with caminho.open('w', newline='', encoding='utf-8-sig') as f:
        w=csv.writer(f)
        w.writerow(cabecalho)
        w.writerows(linhas)


def carrega_diario(con):
    linhas = list(con.execute('SELECT regiao,dia,classe,pacotes,tcp,udp,icmp,outros FROM diario ORDER BY regiao,dia,classe'))
    contagem_sensores = {
        (r,d): int(n) for r,d,n in con.execute(
            'SELECT regiao,dia,COUNT(*) FROM sensor_dia GROUP BY regiao,dia')
    }
    return linhas, contagem_sensores


def criar_indices(con):
    print('Preparando índices de consulta (pode demorar em bancos grandes)...',flush=True)
    con.execute('CREATE INDEX IF NOT EXISTS idx_ipregiao_dia_regiao ON ip_regiao_dia(regiao,dia,classe)')
    con.execute('CREATE INDEX IF NOT EXISTS idx_ipregiao_regiao ON ip_regiao(regiao,classe,prefixo24)')
    con.commit()


def exportar_basicos(con, pasta):
    diario, sensores = carrega_diario(con)
    csv_gravar(pasta/'01_regiao_dia_classe_pacotes.csv',
               ['regiao','dia_utc','classe','pacotes','tcp','udp','icmp','outros','sensores_observados','pacotes_por_sensor_dia'],
               ((r,d,c,n,tcp,udp,icmp,outros,sensores.get((r,d),0),round(n/max(1,sensores.get((r,d),0)),3))
                for r,d,c,n,tcp,udp,icmp,outros in diario))
    print('Contando IPs distintos por região, dia e classe...',flush=True)
    csv_gravar(pasta/'02_regiao_dia_classe_ips_unicos.csv',
               ['regiao','dia_utc','classe','ips_distintos_na_regiao_dia'],
               con.execute('''SELECT regiao,dia,classe,COUNT(*) FROM ip_regiao_dia
                   GROUP BY regiao,dia,classe ORDER BY regiao,dia,classe'''))
    print('Contando IPs distintos por região no período completo...',flush=True)
    csv_gravar(pasta/'03_regiao_classe_ips_unicos_periodo.csv',
               ['regiao','classe','ips_distintos_na_regiao_periodo'],
               con.execute('''SELECT regiao,classe,COUNT(*) FROM ip_regiao
                   GROUP BY regiao,classe ORDER BY regiao,classe'''))
    print('Preparando resumos por bloco /24...',flush=True)
    # Um /24 é agrupamento numérico; não equivale necessariamente a anúncio BGP.
    bloco_top = defaultdict(list)
    todos = Counter()
    for regiao,cl,prefixo,n_ips in con.execute('''
        SELECT regiao,classe,prefixo24,COUNT(*) AS n
        FROM ip_regiao GROUP BY regiao,classe,prefixo24'''):
        prefixo_str='.'.join(map(str,prefixo)) + '.0/24'
        todos[(regiao,cl)] += 1
        h=bloco_top[(regiao,cl)]
        elemento=(int(n_ips),prefixo_str)
        if len(h)<30: heapq.heappush(h,elemento)
        elif elemento>h[0]: heapq.heapreplace(h,elemento)
    linhas=[]
    for (reg,cl),dados in sorted(bloco_top.items()):
        for rank,(num,bloco) in enumerate(sorted(dados,reverse=True),1):
            linhas.append((reg,cl,rank,bloco,num))
    csv_gravar(pasta/'04_top_blocos_24_por_regiao_classe.csv',
               ['regiao','classe','posicao','bloco_24','ips_distintos'],linhas)
    csv_gravar(pasta/'05_total_blocos_24_por_regiao_classe.csv',
               ['regiao','classe','blocos_24_distintos'],
               ((r,c,n) for (r,c),n in sorted(todos.items())))
    print('Exportando presença mensal de blocos /24...',flush=True)
    csv_gravar(pasta/'06_blocos_24_distintos_por_regiao_mes_classe.csv',
               ['regiao','mes_utc','classe','blocos_24_distintos'],
               con.execute('''SELECT regiao,substr(dia,1,7),classe,COUNT(DISTINCT prefixo24)
                   FROM ip_regiao_dia GROUP BY regiao,substr(dia,1,7),classe
                   ORDER BY regiao,substr(dia,1,7),classe'''))
    return diario,sensores,bloco_top


def sensor_e_totais(diario,sensores):
    total_regiao_dia=Counter()
    por_regiao_classe=Counter()
    global_dia=Counter()
    por_regiao_dia_classe={}
    for r,d,cl,n,*outros in diario:
        total_regiao_dia[(r,d)] += n
        por_regiao_classe[(r,cl)] += n
        global_dia[d]+=n
        por_regiao_dia_classe[(r,d,cl)] = (n,*outros)
    return total_regiao_dia,por_regiao_classe,global_dia,por_regiao_dia_classe


def plotar_gerais(saida, diario,sensores,blocotop):
    total,por_regiao_classe,global_dia,por_rdc=sensor_e_totais(diario,sensores)
    dias=sorted(global_dia)
    if not dias: return
    valores=[global_dia[d] for d in dias]
    sen_dia=Counter()
    for (r,d),s in sensores.items(): sen_dia[d]+=s
    normal=[global_dia[d]/max(sen_dia[d],1) for d in dias]
    fig,ax=plt.subplots(figsize=(13,4))
    ax.plot(dias,valores,linewidth=1.3)
    ax.set(title='Todas as regiões: pacotes recebidos por dia (UTC)',xlabel='Dia UTC',ylabel='Pacotes')
    ax.tick_params(axis='x',rotation=65); ax.grid(alpha=.2); fig.tight_layout()
    fig.savefig(saida/'01_global_pacotes_diarios.png',dpi=140);plt.close(fig)
    fig,ax=plt.subplots(figsize=(13,4))
    ax.plot(dias,normal,linewidth=1.3)
    ax.set(title='Todas as regiões: pacotes por sensor-dia observado',xlabel='Dia UTC',ylabel='Pacotes / sensor-dia')
    ax.tick_params(axis='x',rotation=65); ax.grid(alpha=.2);fig.tight_layout()
    fig.savefig(saida/'02_global_taxa_por_sensor.png',dpi=140);plt.close(fig)
    regioes=sorted({r for r,d in total})
    volumes=Counter()
    ativos=Counter()
    for (r,d),v in total.items():volumes[r]+=v
    for (r,d),s in sensores.items():ativos[r]+=s
    nomes=sorted(regioes,key=lambda r:volumes[r])
    fig,ax=plt.subplots(figsize=(11,8))
    ax.barh(nomes,[volumes[r] for r in nomes]);ax.set(title='Pacotes observados por região AWS de destino',xlabel='Pacotes')
    fig.tight_layout();fig.savefig(saida/'03_regioes_volume_bruto.png',dpi=140);plt.close(fig)
    nomes=sorted(regioes,key=lambda r:volumes[r]/max(1,ativos[r]))
    fig,ax=plt.subplots(figsize=(11,8))
    ax.barh(nomes,[volumes[r]/max(1,ativos[r]) for r in nomes])
    ax.set(title='Pacotes / sensor-dia observado (comparação exploratória)',xlabel='Pacotes / sensor-dia')
    fig.tight_layout();fig.savefig(saida/'04_regioes_taxa_normalizada.png',dpi=140);plt.close(fig)
    meses=sorted({d[:7] for d in dias}); regioes=sorted(regioes)
    v=Counter();s=Counter()
    for (r,d),n in total.items():v[(r,d[:7])]+=n
    for (r,d),n in sensores.items():s[(r,d[:7])]+=n
    mat=[[v[(r,m)]/max(1,s[(r,m)]) for m in meses] for r in regioes]
    fig,ax=plt.subplots(figsize=(max(8,len(meses)*1.2),max(8,len(regioes)*.32)))
    im=ax.imshow(mat,aspect='auto')
    ax.set(xticks=range(len(meses)),xticklabels=meses,yticks=range(len(regioes)),yticklabels=regioes,
           title='Média de pacotes por sensor-dia, por região e mês')
    fig.colorbar(im,ax=ax,label='Pacotes / sensor-dia')
    fig.tight_layout();fig.savefig(saida/'05_regioes_meses_heatmap.png',dpi=150);plt.close(fig)
    return total,por_regiao_classe,global_dia,por_rdc


def graficos_por_regiao(saida,diario,sensores,top_por_regiao):
    pasta=saida/'por_regiao';pasta.mkdir(parents=True,exist_ok=True)
    regioes=sorted({r for r,*_ in diario})
    rd=defaultdict(lambda:defaultdict(dict))
    for r,d,cl,n,*_ in diario:rd[r][d][cl]=n
    for r in regioes:
        destino=pasta/r;destino.mkdir(parents=True,exist_ok=True)
        dias=sorted(rd[r]);por_cl={cl:[rd[r][d].get(cl,0) for d in dias] for cl in CLASSES}
        fig,ax=plt.subplots(figsize=(12,4))
        for cl in CLASSES:ax.plot(dias,por_cl[cl],label=cl,linewidth=1.2)
        ax.set(title=f'{r}: pacotes diários por classe global',xlabel='Dia UTC',ylabel='Pacotes')
        ax.legend();ax.grid(alpha=.2);ax.tick_params(axis='x',rotation=65)
        fig.tight_layout();fig.savefig(destino/'01_pacotes_por_classe.png',dpi=130);plt.close(fig)
        fig,ax=plt.subplots(figsize=(12,4))
        x=[sum(rd[r][d].values())/max(sensores.get((r,d),0),1) for d in dias]
        ax.plot(dias,x,linewidth=1.2)
        ax.set(title=f'{r}: pacotes por sensor-dia observado',xlabel='Dia UTC',ylabel='Pacotes / sensor-dia')
        ax.grid(alpha=.2);ax.tick_params(axis='x',rotation=65)
        fig.tight_layout();fig.savefig(destino/'02_taxa_por_sensor_dia.png',dpi=130);plt.close(fig)
        resumo=[]
        for cl in CLASSES:
            principais=sorted(top_por_regiao.get((r,cl),[]),reverse=True)[:12]
            resumo.append((cl,len(principais),sum(n for n,prefixo in principais)))
        csv_gravar(destino/'principais_blocos_resumo.csv',
                   ['classe','blocos_representados_no_top','ips_nesses_blocos'],resumo)


def indicadores_picos_totais(saida,diario,sensores,janela=14,min_pacotes=1000,min_sensores=2):
    total=Counter()
    for r,d,c,n,*_ in diario:total[(r,d)]+=n
    regioes=sorted({r for r,d in total})
    resultado=[]
    for reg in regioes:
        dias=sorted(d for r,d in total if r==reg)
        if not dias:continue
        primeiro=date.fromisoformat(dias[0]);ultimo=date.fromisoformat(dias[-1]);
        data=primeiro+timedelta(days=janela)
        while data<=ultimo:
            s=data.isoformat();n=total[(reg,s)];num_sens=sensores.get((reg,s),0)
            if n>=min_pacotes and num_sens>=min_sensores:
                taxa=n/num_sens
                anteriores=[(data-timedelta(days=i)).isoformat() for i in range(1,janela+1)]
                validos=[total[(reg,d)]/sensores[(reg,d)] for d in anteriores if sensores.get((reg,d),0)>=min_sensores]
                if len(validos)>=7:
                    base=median(validos)
                    mad=median(abs(x-base) for x in validos)
                    z=(taxa-base)/max(1.4826*mad,math.sqrt(base+1))
                    if taxa>=2*max(base,1) and z>=3:
                        resultado.append((reg,s,n,num_sens,round(taxa,2),round(base,2),round(taxa/max(1,base),2),round(z,2)))
            data+=timedelta(days=1)
    resultado.sort(key=lambda x:x[-1],reverse=True)
    csv_gravar(saida/'07_candidatos_picos_regionais.csv',
               ['regiao','dia_utc','pacotes','sensores_observados','pacotes_por_sensor','mediana_14_dias','razao','z_robusto'],resultado)
    return resultado


def candidatos_portas(con,saida,diario,janela=14,min_pacotes=50):
    """Busca aumentos em todas as portas. Preserva a tabela completa no SQLite.

    Normaliza pacotes da porta pelo TCP/UDP total da MESMA região/classe/dia.
    Usa somente 14 dias anteriores, sem olhar eventos posteriores.
    """
    denom={}
    for r,d,cl,n,tcp,udp,icmp,outros in diario:
        denom[(r,d,cl,'TCP')]=tcp
        denom[(r,d,cl,'UDP')]=udp
    sql='''SELECT regiao,classe,protocolo,porta,dia,SUM(pacotes)
        FROM portas_diarias WHERE protocolo IN ('TCP','UDP') AND porta>=0
        GROUP BY regiao,classe,protocolo,porta,dia
        ORDER BY regiao,classe,protocolo,porta,dia'''
    atual=None;dados={};achados=[];n_portas=0
    def finalizar(chave,serie):
        nonlocal n_portas
        if not chave: return
        n_portas+=1
        reg,cl,pro,port=chave
        for dia,n in serie.items():
            if n<min_pacotes:continue
            data=date.fromisoformat(dia)
            dias_prev=[(data-timedelta(days=i)).isoformat() for i in range(1,janela+1)]
            taxa=1e6*n/max(1,denom.get((reg,dia,cl,pro),0))
            historico=[1e6*serie.get(d,0)/max(1,denom[(reg,d,cl,pro)])
                       for d in dias_prev if denom.get((reg,d,cl,pro),0)>0]
            if len(historico)<7:continue
            ref=median(historico)
            mad=median(abs(v-ref) for v in historico)
            z=(taxa-ref)/max(1.4826*mad,math.sqrt(ref+1))
            if taxa>=3*max(ref,1) and z>=3:
                achados.append((reg,dia,cl,pro,port,n,
                                round(taxa,2),round(ref,2),round(z,2)))
    print('Examinando aumentos de portas, inclusive portas raras...',flush=True)
    for reg,cl,pro,port,dia,n in con.execute(sql):
        chave=(reg,cl,pro,port)
        if atual is not None and chave!=atual:
            finalizar(atual,dados);dados={}
        atual=chave;dados[dia]=int(n)
    finalizar(atual,dados)
    achados.sort(key=lambda x:x[-1],reverse=True)
    csv_gravar(saida/'08_candidatos_aumentos_porta_regiao.csv',
               ['regiao','dia_utc','classe','protocolo','porta_destino','pacotes',
                'taxa_por_milhao_pacotes_protocolo','mediana_14_dias','z_robusto'],achados)
    print(f'Avaliadas {n_portas:,} combinações região/classe/protocolo/porta; candidatos: {len(achados):,}',flush=True)
    return achados


def picos_portas_graficos(con,saida,diario,limite_top=5):
    """Para cada região, mostra séries das portas com maior contagem global."""
    regioes=sorted({r for r,*_ in diario})
    por_regiao=defaultdict(lambda:defaultdict(Counter))
    # seleciona as cinco combinações protocolo/porta de maior volume por região.
    top=defaultdict(list)
    for r,proto,porta,n in con.execute('''SELECT regiao,protocolo,porta,SUM(pacotes) AS total
        FROM portas_diarias WHERE protocolo IN ('TCP','UDP') AND porta>=0
        GROUP BY regiao,protocolo,porta ORDER BY regiao,total DESC'''):
        if len(top[r])<limite_top:top[r].append((proto,porta,n))
    interesse={(r,p,porta) for r,series in top.items() for p,porta,n in series}
    for r,d,p,porta,n in con.execute('''SELECT regiao,dia,protocolo,porta,SUM(pacotes)
        FROM portas_diarias WHERE protocolo IN ('TCP','UDP') AND porta>=0
        GROUP BY regiao,dia,protocolo,porta'''):
        if (r,p,porta) in interesse:por_regiao[r][(p,porta)][d]=n
    csv_gravar(saida/'09_top_portas_regionais.csv',
               ['regiao','protocolo','porta','pacotes_periodo'],
               ((r,p,port,n) for r,rows in sorted(top.items()) for p,port,n in rows))
    for r in regioes:
        dias=sorted({d for rr,d,*_ in diario if rr==r})
        fig,ax=plt.subplots(figsize=(12,4))
        for p,port,n in top[r]:
            serie=por_regiao[r][(p,port)]
            ax.plot(dias,[serie.get(d,0) for d in dias],label=f'{p}/{port}',linewidth=1.1)
        ax.legend();ax.grid(alpha=.2)
        ax.set(title=f'{r}: cinco portas de destino com maior volume (todos os IPs)',
               xlabel='Dia UTC',ylabel='Pacotes')
        ax.tick_params(axis='x',rotation=65)
        fig.tight_layout();fig.savefig(saida/'por_regiao'/r/'03_portas_diarias.png',dpi=130);plt.close(fig)


def executar(a):
    banco=a.banco
    if not banco.is_file():raise FileNotFoundError(banco)
    a.saida.mkdir(parents=True,exist_ok=True)
    con=sqlite3.connect(str(banco),timeout=120)
    try:
        linhas=con.execute("SELECT COUNT(*) FROM arquivos WHERE status='ok'").fetchone()[0]
        erros=con.execute("SELECT COUNT(*) FROM arquivos WHERE status='erro'").fetchone()[0]
        identidade=con.execute("SELECT valor FROM meta WHERE chave='identidade'").fetchone()
        total_esperado=21326
        if not a.permitir_parcial and (linhas!=total_esperado or erros):
            raise ValueError(f'Banco regional incompleto: {linhas} PCAPs OK, {erros} erros; use --permitir-parcial apenas para teste')
        criar_indices(con)
        diario,sensores,top=exportar_basicos(con,a.saida)
        plotar_gerais(a.saida,diario,sensores,top)
        graficos_por_regiao(a.saida,diario,sensores,top)
        resultados_picos=indicadores_picos_totais(a.saida,diario,sensores,min_sensores=a.min_sensores)
        aumentos=candidatos_portas(con,a.saida,diario,min_pacotes=a.min_pacotes_porta)
        picos_portas_graficos(con,a.saida,diario)
        resumo={'pcaps_ok':linhas,'pcaps_com_erro':erros,
                'regioes':len({r for r,*_ in diario}),
                'dias_utc':len({d for r,d,*_ in diario}),
                'candidatos_picos_regionais':len(resultados_picos),
                'candidatos_aumentos_portas':len(aumentos),
                'parcial':linhas!=total_esperado or erros!=0,
                'avisos':['Região AWS é a localização do SENSOR (destino), não do IP de origem.',
                          'Classes B1/B2/M/A usam contagem global de todo o período (análise retrospectiva).',
                          'Pacotes por sensor-dia NÃO corrigem uptime, capacidade nem cobertura temporal exata.',
                          'Candidatos a pico não comprovam ataque, CVE, causalidade ou autoria.',
                          'Um IP observado em múltiplas regiões conta em cada região; totais regionais de IPs não são somáveis.',
                          'Prefixos /24 são agrupamentos numéricos; não comprovam anúncios BGP históricos.']}
        (a.saida/'resumo_relatorio_regional.json').write_text(json.dumps(resumo,ensure_ascii=False,indent=2),encoding='utf-8')
        print(json.dumps(resumo,ensure_ascii=False,indent=2),flush=True)
    finally:
        con.close()


def main():
    p=argparse.ArgumentParser(description='Relatório regional e detecção exploratória de picos')
    p.add_argument('--banco',required=True,type=Path)
    p.add_argument('--saida',type=Path,default=Path('outputs/relatorio_regional'))
    p.add_argument('--permitir-parcial',action='store_true',help='Somente para testes; resultados não representativos')
    p.add_argument('--min-sensores',type=int,default=2)
    p.add_argument('--min-pacotes-porta',type=int,default=50)
    a=p.parse_args()
    if a.min_sensores<1 or a.min_pacotes_porta<1:p.error('Parâmetro numérico inválido')
    executar(a)

if __name__=='__main__':main()
