#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Etapa B2. Isolation Forest para regioes / dia / protocolo / porta.

Treina APENAS em datas de treino, usa eventos externos somente depois.
Retorna anomalías gerais e picos positivos (anomalía + aumento material).
"""
from __future__ import annotations
import argparse
import json
from pathlib import Path
import numpy as np
import pandas as pd
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
from sklearn.ensemble import IsolationForest
from sklearn.pipeline import Pipeline
from sklearn.impute import SimpleImputer
from sklearn.preprocessing import StandardScaler

FEATURES=['log_pacotes_sensor','log_mediana_7','log_mediana_15',
          'variacao_log_7','variacao_log_15','variacao_log_ontem',
          'z_robusto_15','participacao_porta_protocolo','fracao_syn_porta']

def executar(df:pd.DataFrame,contaminacao=0.03,semente=42,min_pacotes=50,
             min_pacotes_sensor=8.0,relacao=3.,zmin=4.):
    obrigatorias=['regiao','dia_utc','protocolo','porta','particao','pacotes_porta',
                  'pacotes_sensor','mediana_15_anterior',*FEATURES]
    ausentes=[x for x in obrigatorias if x not in df.columns]
    if ausentes:raise ValueError(f'Atributos ausentes: {ausentes}')
    if df[['regiao','dia_utc','protocolo','porta']].duplicated().any():
        raise ValueError('Chaves repetidas em regiao+dia+protocolo+porta')
    treino=df.particao.eq('treino')
    if treino.sum()<30:raise ValueError('Poucas linhas de treino')
    dados=df.copy()
    dados['z_robusto_15']=dados.z_robusto_15.clip(-30,30)
    modelo=Pipeline([
        ('imputar',SimpleImputer(strategy='median')),
        ('padronizar',StandardScaler()),
        ('iforest',IsolationForest(n_estimators=250,max_samples='auto',
                                    contamination=contaminacao,random_state=semente,n_jobs=-1))])
    modelo.fit(dados.loc[treino,FEATURES])
    dados['score_anomalia']=-modelo.decision_function(dados[FEATURES])
    dados['anomalia_geral']=modelo.predict(dados[FEATURES])==-1
    taxa=dados.pacotes_sensor
    med=dados.mediana_15_anterior.fillna(0)
    aumento=(dados.pacotes_porta>=min_pacotes)&(taxa>=min_pacotes_sensor)&(taxa>=relacao*np.maximum(med,1))
    dados['pico_iforest']=dados.anomalia_geral&aumento
    dados['pico_estatistico']=aumento&(dados.z_robusto_15>=zmin)
    dados['concordancia']=dados.pico_iforest&dados.pico_estatistico
    return dados,modelo

def plotar(dados,saida,portas,max_regioes=3):
    selecionados=dados[dados.pico_iforest].groupby(['regiao','protocolo','porta']).size().sort_values(ascending=False).head(max_regioes)
    if selecionados.empty:
        # Se nenhuma ocorrência, ainda traz séries legíveis para conferência.
        selecionados=dados.groupby(['regiao','protocolo','porta']).size().head(max_regioes)
    for i,(chave,_) in enumerate(selecionados.items(),1):
        r,p,porta=chave
        d=dados[(dados.regiao==r)&(dados.protocolo==p)&(dados.porta==porta)].sort_values('dia_utc')
        if d.empty:continue
        x=pd.to_datetime(d.dia_utc)
        fig,ax=plt.subplots(figsize=(12,4))
        ax.plot(x,d.pacotes_sensor,label='Pacotes / sensor distinto')
        ax.plot(x,d.mediana_15_anterior,label='Mediana 15 dias anteriores',alpha=.75)
        a=d[d.pico_iforest]
        if not a.empty:ax.scatter(pd.to_datetime(a.dia_utc),a.pacotes_sensor,s=40,zorder=4,label='Pico Isolation Forest')
        b=d[d.pico_estatistico]
        if not b.empty:ax.scatter(pd.to_datetime(b.dia_utc),b.pacotes_sensor,s=46,marker='x',zorder=5,label='Pico estatístico')
        ax.set(title=f'{r} — {p}/{porta} (sem rótulos de ataque)',xlabel='Dia UTC',ylabel='Pacotes por sensor observado')
        ax.grid(alpha=.2);ax.legend(fontsize=8);fig.autofmt_xdate();fig.tight_layout()
        fig.savefig(saida/f'perfil_{i:02d}_{r}_{p}_{porta}.png',dpi=150)
        plt.close(fig)

def main():
    a=argparse.ArgumentParser(description=__doc__)
    a.add_argument('--entrada',type=Path,required=True)
    a.add_argument('--saida',type=Path,required=True)
    a.add_argument('--contaminacao',type=float,default=.03)
    a.add_argument('--semente',type=int,default=42)
    a.add_argument('--min-pacotes',type=int,default=50)
    a.add_argument('--min-pacotes-sensor',type=float,default=8.)
    a.add_argument('--relacao-minima',type=float,default=3.)
    a.add_argument('--z-min',type=float,default=4.)
    a.add_argument('--max-graficos',type=int,default=3)
    args=a.parse_args()
    if not (0<args.contaminacao<=.5):a.error('Contaminacao deve estar entre zero e 0.5')
    if args.min_pacotes<0 or args.min_pacotes_sensor<0: a.error('Limiares nao podem ser negativos')
    if not args.entrada.exists():raise FileNotFoundError(args.entrada)
    args.saida.mkdir(parents=True,exist_ok=True)
    df=pd.read_csv(args.entrada,encoding='utf-8-sig')
    d,_=executar(df,args.contaminacao,args.semente,args.min_pacotes,
                 args.min_pacotes_sensor,args.relacao_minima,args.z_min)
    d.sort_values(['dia_utc','regiao','protocolo','porta']).to_csv(
        args.saida/'pontuacoes_portas.csv',index=False,encoding='utf-8-sig')
    d[d.pico_iforest|d.pico_estatistico].sort_values('score_anomalia',ascending=False).to_csv(
        args.saida/'picos_portas.csv',index=False,encoding='utf-8-sig')
    d.sort_values('score_anomalia',ascending=False).head(50).to_csv(
        args.saida/'top_50_anomalias_portas.csv',index=False,encoding='utf-8-sig')
    resumo={'modelo':'Isolation Forest','contaminacao':args.contaminacao,
            'semente':args.semente,'features':FEATURES,
            'limiares':{'min_pacotes':args.min_pacotes,'min_pacotes_sensor':args.min_pacotes_sensor,
                        'relacao_minima':args.relacao_minima,'z_min':args.z_min},
            'particoes':{},
            'avisos':['Treino exclusivamente na particao treino; eventos externos nao participam do treinamento.',
                      'Valores de contaminacao nao representam probabilidades de ataque.',
                      'O modelo detecta quedas; pico positivo exige aumento material.',
                      'Pacotes por sensor distinto nao corrigem tempo efetivo de captura.',
                      'Zero so aparece quando existe sensor-dia observado.',
                      'No geral as portas muito esparsas exigem revisao manual das sinalizacoes.']}
    for nome,g in d.groupby('particao'):
        resumo['particoes'][nome]={
            'observacoes':int(len(g)),
            'anomalias_gerais':int(g.anomalia_geral.sum()),
            'picos_iforest':int(g.pico_iforest.sum()),
            'picos_estatisticos':int(g.pico_estatistico.sum()),
            'concordancias':int(g.concordancia.sum())}
    (args.saida/'resumo_modelo_portas.json').write_text(json.dumps(resumo,indent=2,ensure_ascii=False),encoding='utf-8')
    if args.max_graficos:plotar(d,args.saida,[],args.max_graficos)
    print(json.dumps(resumo,indent=2,ensure_ascii=False))
    print('Resultados:',args.saida)
if __name__=='__main__':main()
