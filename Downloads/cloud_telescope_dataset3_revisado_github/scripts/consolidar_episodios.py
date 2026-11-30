#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Agrupa alertas do Experimento 4 em episódios consecutivos, sem labels externos.

Um episódio: sinalizações em datas consecutivas da mesma série (global,
região ou região+serviço) e da mesma partição temporal. Um episódio não
é necessariamente um ataque/incidente. O arquivo de CSV guarda as evidências.
"""
from __future__ import annotations
import argparse
import json
from pathlib import Path
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
import pandas as pd


def gerar(raiz:Path,hiato:int):
    frames=[]
    for nivel in ('global','regional','servicos'):
        path=raiz/nivel/'modelo/picos.csv'
        if not path.is_file():continue
        d=pd.read_csv(path,encoding='utf-8-sig',low_memory=False)
        if d.empty:continue
        d=d[d.pico_iforest.astype(bool)|d.pico_estatistico.astype(bool)].copy()
        if d.empty:continue
        d['nivel']=nivel
        d['data_utc']=pd.to_datetime(d.data_utc)
        if nivel=='global':d['regiao']='GLOBAL'
        if nivel!='servicos':d['protocolo']='-';d['porta']=-1
        frames.append(d)
    if not frames:
        print('Sem alertas de pico para consolidar.')
        return pd.DataFrame(),pd.DataFrame()
    dados=pd.concat(frames,ignore_index=True)
    ch=['nivel','regiao','protocolo','porta','particao']
    episodes=[]; rel=[]
    for key,g in dados.groupby(ch,dropna=False,sort=True):
        g=g.sort_values('data_utc').copy()
        if g.data_utc.duplicated().any():
            raise ValueError(f'Duplicidade inesperada em série {key}')
        group_id=((g.data_utc.diff().dt.days.fillna(999)>hiato+1)).cumsum()
        for _,part in g.groupby(group_id):
            level,reg,proto,port,split=key
            inicio=part.data_utc.min();fim=part.data_utc.max()
            eid=f'E{len(episodes)+1:05d}'
            episodes.append({
                'episodio_id':eid,'nivel':level,'regiao':reg,'protocolo':proto,
                'porta':int(port),'particao':split,
                'inicio_utc':inicio.strftime('%Y-%m-%d'),
                'fim_utc':fim.strftime('%Y-%m-%d'),
                'duracao_calendario_dias':int((fim-inicio).days+1),
                'dias_sinalizados':int(len(part)),
                'pacotes_dias_sinalizados':int(part.pacotes.fillna(0).sum()),
                'pontuacao_maxima':float(part.pontuacao_anomalia.max()),
                'taxa_por_sensor_maxima':float(part.taxa_por_sensor.max()),
                'picos_iforest':int(part.pico_iforest.sum()),
                'picos_estatisticos':int(part.pico_estatistico.sum()),
                'concordancias':int(part.pico_ambos.sum())})
            for _,r in part.iterrows():
                rel.append({'episodio_id':eid,'nivel':level,'regiao':reg,'protocolo':proto,
                  'porta':int(port),'dia_utc':r.data_utc.strftime('%Y-%m-%d'),
                  'particao':split,'pacotes':int(r.pacotes),
                  'pontuacao_anomalia':float(r.pontuacao_anomalia),
                  'pico_iforest':bool(r.pico_iforest),'pico_estatistico':bool(r.pico_estatistico)})
    return pd.DataFrame(episodes),pd.DataFrame(rel)


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--raiz-saida',type=Path,default=Path('outputs/experimento_04'))
    p.add_argument('--hiato-maximo',type=int,default=0,
                   help='0 = somente dias consecutivos; 1 = permite um dia sem sinalização')
    a=p.parse_args()
    if not 0<=a.hiato_maximo<=7:p.error('--hiato-maximo deve ser 0..7')
    path=a.raiz_saida/'catalogo';path.mkdir(parents=True,exist_ok=True)
    episodio,detalhe=gerar(a.raiz_saida,a.hiato_maximo)
    if episodio.empty:
        (path/'resumo_catalogo.json').write_text('{"episodios":0}',encoding='utf8');return
    episodio.sort_values(['pontuacao_maxima','dias_sinalizados'],ascending=False).to_csv(
        path/'catalogo_episodios.csv',index=False,encoding='utf-8-sig')
    detalhe.to_csv(path/'dias_sinalizados_por_episodio.csv',index=False,encoding='utf-8-sig')
    episodio.sort_values(['dias_sinalizados','pontuacao_maxima'],ascending=False).head(50).to_csv(
        path/'top_50_episodios.csv',index=False,encoding='utf-8-sig')
    co=(detalhe.groupby('dia_utc').agg(
            escalas_sinalizadas=('nivel','nunique'),
            regioes_sinalizadas=('regiao','nunique'),
            observacoes_sinalizadas=('episodio_id','size')).reset_index())
    co.to_csv(path/'coincidencias_de_escalas_por_dia.csv',index=False,encoding='utf-8-sig')
    resumo={'total_episodios':int(len(episodio)),
            'por_nivel':{str(k):int(v) for k,v in episodio.nivel.value_counts().items()},
            'dias_distintos_sinalizados':int(detalhe.dia_utc.nunique()),
            'dias_com_mais_de_uma_escala':int((co.escalas_sinalizadas>=2).sum()),
            'nota':'Agrupamentos de alerta não comprovam ataque, campanha, CVE ou causa. '
                   'Partições treino/validação/teste não foram fundidas.'}
    (path/'resumo_catalogo.json').write_text(json.dumps(resumo,ensure_ascii=False,indent=2),encoding='utf8')
    mes=episodio.assign(mes=episodio.inicio_utc.str.slice(0,7)).groupby(['mes','nivel']).size().unstack(fill_value=0)
    fig,ax=plt.subplots(figsize=(10,4.5));mes.plot.bar(ax=ax)
    ax.set(title='Episódios sinalizados por mês de início e escala',ylabel='Quantidade de episódios',xlabel='Mês UTC')
    fig.tight_layout();fig.savefig(path/'grafico_episodios_mensais.png',dpi=140);plt.close(fig)
    print(json.dumps(resumo,indent=2,ensure_ascii=False));print('Catálogo:',path)
if __name__=='__main__':main()
