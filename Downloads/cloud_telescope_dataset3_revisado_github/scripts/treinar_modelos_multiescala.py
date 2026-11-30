#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Experimento 4: treina Isolation Forest nos níveis global, regional e serviços.

Características e transformadores ajustados apenas no treino. Validação e teste
apenas recebem o transformador/modelo congelado. Não existe rótulo de ataque.
"""
from __future__ import annotations
import argparse
import json
from pathlib import Path
import warnings

import joblib
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from sklearn.ensemble import IsolationForest
from sklearn.impute import SimpleImputer
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler

CORE=['log_taxa','log_mediana_7','log_mediana_15','variacao_log_7',
      'variacao_log_15','variacao_log_ontem','z_robusto_15']
EXTRAS={
 'global':['participacao_tcp','participacao_udp','participacao_icmp','fracao_regioes_observadas'],
 'regional':['participacao_tcp','participacao_udp','participacao_icmp'],
 'servicos':['participacao_porta','fracao_syn']
}

def ler_dados(arquivo):
    df=pd.read_csv(arquivo,encoding='utf-8-sig',low_memory=False)
    if df.empty:raise ValueError(f'Sem observações elegíveis: {arquivo}')
    if 'elegivel_historico' in df and not df.elegivel_historico.fillna(False).astype(bool).all():
        raise ValueError('O CSV contém linhas sem histórico suficiente; use dados/atributos.csv')
    if 'cobertura' in df and not df.cobertura.fillna(False).astype(bool).all():
        raise ValueError('O CSV contém linhas sem cobertura')
    df['data_utc']=pd.to_datetime(df.data_utc)
    return df


def particionar(d,conf):
    dates=[pd.Timestamp(conf['treino_ate']),pd.Timestamp(conf['validacao_ate']),pd.Timestamp(conf['teste_ate'])]
    d=d.copy()
    d['particao']=np.select([d.data_utc<=dates[0],d.data_utc<=dates[1],d.data_utc<=dates[2]],
       ['treino','validacao','teste'],default='marco_parcial')
    return d


def contar_sinalizacoes(d):
    total={}
    for p,z in d.groupby('particao'):
        total[p]={
          'observacoes':int(len(z)),
          'anomalias_iforest':int(z.anomalia_iforest.sum()),
          'picos_iforest':int(z.pico_iforest.sum()),
          'picos_estatisticos':int(z.pico_estatistico.sum()),
          'picos_ambos':int(z.pico_ambos.sum())}
    return total


def renderizar_graficos(nivel,d,dir_saida,mais=10):
    dir_saida.mkdir(parents=True,exist_ok=True)
    df=d.copy();df['data_utc']=pd.to_datetime(df.data_utc)
    def figsave(fig,nome):
        fig.tight_layout();fig.savefig(dir_saida/nome,dpi=140,bbox_inches='tight');plt.close(fig)
    if nivel=='global':
        fig,ax=plt.subplots(figsize=(12,4))
        ax.plot(df.data_utc,df.taxa_por_sensor,label='Pacotes / sensor-dia')
        s=df[df.pico_iforest];ax.scatter(s.data_utc,s.taxa_por_sensor,s=28,label='Pico IF')
        s=df[df.pico_estatistico];ax.scatter(s.data_utc,s.taxa_por_sensor,marker='x',s=42,label='Pico robusto')
        ax.set(title='Global — tráfego observado e picos',ylabel='Pacotes / sensor-dia',xlabel='Data UTC')
        ax.grid(alpha=.2);ax.legend(fontsize=8);figsave(fig,'01_global_trafego_picos.png')
        fig,ax=plt.subplots(figsize=(12,3.5))
        ax.plot(df.data_utc,df.pontuacao_anomalia)
        ax.axhline(0,linestyle='--')
        ax.set(title='Global — pontuação de anomalia (positivo = anômalo)',xlabel='Data UTC',ylabel='Pontuação IF')
        ax.grid(alpha=.2);figsave(fig,'02_global_pontuacao.png')
        return
    if nivel=='regional':
        freq=df[df.pico_iforest].groupby('regiao').size().sort_values(ascending=False)
        plot=freq.head(12)
        fig,ax=plt.subplots(figsize=(9,4.5))
        if len(plot):plot.sort_values().plot.barh(ax=ax)
        else:ax.text(.5,.5,'Nenhum pico IF sinalizado',ha='center')
        ax.set(title='Regional — regiões com mais picos IF',xlabel='Região-dia sinalizados');figsave(fig,'01_regioes_mais_sinalizadas.png')
        regioes=plot.head(7).index.to_list()
        if not regioes:regioes=df.regiao.value_counts().head(7).index.to_list()
        fig,ax=plt.subplots(figsize=(12,5))
        for reg in regioes:
            sub=df[df.regiao==reg]
            ax.plot(sub.data_utc,sub.taxa_por_sensor,label=reg,linewidth=1.2)
        ax.set(title='Regional — evolução das taxas das regiões destacadas',ylabel='Pacotes/sensor-dia',xlabel='Dia UTC')
        ax.legend(fontsize=7,ncol=2);ax.grid(alpha=.2);figsave(fig,'02_regional_serie_taxas.png')
    elif nivel=='servicos':
        spikes=df[df.pico_iforest].copy()
        if len(spikes):
            spikes['servico']=spikes.protocolo.astype(str)+'/'+spikes.porta.astype(str)
            top=spikes.groupby('servico').size().sort_values(ascending=False).head(16)
        else:top=pd.Series(dtype=int)
        fig,ax=plt.subplots(figsize=(9,5))
        if len(top):top.sort_values().plot.barh(ax=ax)
        else:ax.text(.5,.5,'Nenhum pico IF sinalizado',ha='center')
        ax.set(title='Serviços — portas com mais picos IF',xlabel='Região-dia sinalizados');figsave(fig,'01_portas_mais_sinalizadas.png')
        if len(top):
            proto,port=top.index[0].split('/')
            df=df[(df.protocolo==proto)&(df.porta==int(port))].copy()
            titulo=f'Serviço mais sinalizado: {proto}/{port}'
        else:
            df=df.iloc[:0]
            titulo='Sem portas sinalizadas'
    # Heatmap por região-dia; 1 sinalizado, 0 sem sinalização (não equivale ausência tráfego)
    if len(df):
        tmp=df[['regiao','data_utc','pico_iforest']].copy()
        tmp['pico_iforest']=tmp['pico_iforest'].astype(int)
        pivot=tmp.pivot_table(index='regiao',columns='data_utc',values='pico_iforest',aggfunc='max',fill_value=0)
        dates=pivot.columns
        if len(pivot)>30:pivot=pivot.loc[pivot.sum(axis=1).sort_values(ascending=False).head(26).index]
        fig,ax=plt.subplots(figsize=(13,max(3.6,len(pivot)*.24)))
        ax.imshow(pivot.astype(float).to_numpy(),aspect='auto',interpolation='nearest')
        ax.set_yticks(range(len(pivot.index)),pivot.index,fontsize=7)
        if len(dates):
            ticks=np.linspace(0,len(dates)-1,min(9,len(dates))).astype(int)
            ax.set_xticks(ticks,[pd.Timestamp(dates[i]).strftime('%d/%m') for i in ticks],rotation=35)
        ax.set(title= 'Regional — mapa de sinalizações' if nivel=='regional' else titulo+' — mapa de sinalizações',
               xlabel='Dia UTC',ylabel='Região AWS')
        figsave(fig,'03_matriz_regioes_dias.png')


def treinar_nivel(nivel,entrada,saida,conf,a):
    print(f'[{nivel}] lendo {entrada}',flush=True)
    d=particionar(ler_dados(entrada),conf)
    chaves={'global':['data_utc'], 'regional':['regiao','data_utc'],
            'servicos':['regiao','data_utc','protocolo','porta']}[nivel]
    if d.duplicated(chaves).any():
        raise ValueError(f'Chaves repetidas em {nivel}: {chaves}')
    d['z_robusto_15']=pd.to_numeric(d.z_robusto_15,errors='coerce').clip(-30,30)
    atributos=[c for c in CORE+EXTRAS[nivel] if c in d.columns]
    missing=[c for c in CORE if c not in d.columns]
    if missing:raise ValueError(f'Atributos ausentes: {missing}')
    train=d[d.particao=='treino']
    if len(train)<25: raise ValueError(f'Treino do nível {nivel} possui somente {len(train)} exemplos (<25)')
    # Subamostragem reprodutível, sempre no treino. O treino não usa anomalias/eventos externos.
    if len(train)>a.max_treino:
        train=train.sample(n=a.max_treino,random_state=a.semente)
    # Não incluir variáveis 100% vazias no treino e usar SOMENTE treino para fit.
    atributos=[c for c in atributos if train[c].notna().any()]
    pipeline=Pipeline([
        ('imputar',SimpleImputer(strategy='median')),
        ('padronizar',StandardScaler()),
        ('isolation_forest',IsolationForest(n_estimators=a.arvores,contamination=a.contaminacao,
                         random_state=a.semente,n_jobs=-1))])
    pipeline.fit(train[atributos])
    # Valor positivo do score invertido indica anomalia, mas não probabilidade de ataque.
    d['pontuacao_anomalia']=-pipeline.decision_function(d[atributos])
    d['anomalia_iforest']=pipeline.predict(d[atributos])==-1
    min_abs={'global':a.min_pacotes_global,'regional':a.min_pacotes_regional,
             'servicos':a.min_pacotes_servicos}[nivel]
    taxa=d.taxa_por_sensor.astype(float)
    med=d.mediana_15_anterior.astype(float)
    # A condição seguinte transforma anomalia genérica em candidato a aumento POSITIVO.
    cresc=(d.pacotes>=min_abs)&(taxa>=a.relacao_minima*np.maximum(med,1.0))
    d['pico_iforest']=d.anomalia_iforest&cresc
    d['pico_estatistico']=cresc&(d.z_robusto_15>=a.z_min)
    d['pico_ambos']=d.pico_iforest&d.pico_estatistico
    d['nivel']=nivel
    d=d.sort_values(chaves)
    saida.mkdir(parents=True,exist_ok=True)
    result=saida/'modelo'
    result.mkdir(parents=True,exist_ok=True)
    d.to_csv(result/'pontuacoes.csv',index=False,encoding='utf-8-sig')
    signals=d[d.pico_iforest|d.pico_estatistico].sort_values(['data_utc', 'regiao'] if nivel!='global' else ['data_utc'])
    signals.to_csv(result/'picos.csv',index=False,encoding='utf-8-sig')
    d.nlargest(50,'pontuacao_anomalia').to_csv(result/'top_50_anomalias.csv',index=False,encoding='utf-8-sig')
    joblib.dump({'pipeline':pipeline,'features':atributos,'configuracao':{'nivel':nivel,
                'contaminacao':a.contaminacao,'semente':a.semente}},result/'modelo.joblib',compress=3)
    resumo={'nivel':nivel,'amostras_treino_para_fit':int(len(train)),'atributos':atributos,
            'taxa_anomalia_treino':a.contaminacao,'arvores':a.arvores,
            'resultados':contar_sinalizacoes(d),'n_picos_total':int(len(signals)),
            'observacao':'Pontuação IF não é probabilidade de ataque. Concordância estatística não é precisão.'}
    (result/'resumo_modelo.json').write_text(json.dumps(resumo,indent=2,ensure_ascii=False),encoding='utf-8')
    renderizar_graficos(nivel,d,saida/'graficos')
    print(f'[{nivel}] treino={len(train)} | picos IF={int(d.pico_iforest.sum())} | arquivos em {saida}',flush=True)
    return resumo


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--raiz-saida',type=Path,default=Path('outputs/experimento_04'))
    p.add_argument('--niveis',default='global,regional,servicos')
    p.add_argument('--contaminacao',type=float,default=.03)
    p.add_argument('--arvores',type=int,default=250)
    p.add_argument('--semente',type=int,default=42)
    p.add_argument('--max-treino',type=int,default=150000)
    p.add_argument('--relacao-minima',type=float,default=2.0)
    p.add_argument('--z-min',type=float,default=4.0)
    p.add_argument('--min-pacotes-global',type=int,default=25000)
    p.add_argument('--min-pacotes-regional',type=int,default=1000)
    p.add_argument('--min-pacotes-servicos',type=int,default=20)
    a=p.parse_args()
    if not(0<a.contaminacao<=.5) or a.max_treino<25 or a.arvores<10 or a.relacao_minima<=1:
        p.error('Hiperparâmetros inválidos')
    levels=[v.strip() for v in a.niveis.split(',') if v.strip()]
    if not levels or any(v not in EXTRAS for v in levels):p.error('--niveis deve conter global,regional,servicos')
    meta=a.raiz_saida/'auditoria/resumo_preparacao.json'
    if not meta.is_file():p.error(f'Não encontrei {meta}. Execute a preparação primeiro.')
    conf=json.loads(meta.read_text(encoding='utf8'))
    res={}
    for level in levels:
        caminho=a.raiz_saida/level/'dados/atributos.csv'
        if not caminho.is_file():
            print(f'[{level}] não há arquivo de atributos, ignorando.');continue
        try:res[level]=treinar_nivel(level,caminho,a.raiz_saida/level,conf,a)
        except ValueError as e:
            print(f'[{level}] não treinado: {e}')
            res[level]={'erro':str(e)}
    (a.raiz_saida/'auditoria/resumo_modelagem.json').write_text(
        json.dumps(res,indent=2,ensure_ascii=False),encoding='utf8')
    print(json.dumps({n:v.get('resultados',v) for n,v in res.items()},indent=2,ensure_ascii=False))

if __name__=='__main__':main()
