#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Etapa B1. Gera series regiao/dia/protocolo/porta sem reler PCAPs.

- So le regional.sqlite. Nao altera o banco original.
- So considera 0 pacotes quando existe sensor_dia observado.
- Atributos de historico usam exclusivamente dias anteriores (shift(1)).
- Nao assume IPs distintos por porta (tabela portas_diarias nao contem isso).
- Selecionar portas manualmente evita escolha baseada em dados futuros.
"""
from __future__ import annotations
import argparse
import json
from pathlib import Path
import sqlite3
import numpy as np
import pandas as pd

DEFAULT_PORTAS='TCP:23,TCP:22,TCP:80,TCP:443,TCP:61616,TCP:37215,UDP:54321,UDP:49715'

def parse_portas(spec):
    pares=[]
    for raw in spec.split(','):
        item=raw.strip()
        if not item:continue
        try:
            proto,pstr=item.split(':');proto=proto.upper();porta=int(pstr)
        except Exception as e:raise ValueError(f'Porta inválida: {item}. Use TCP:22,UDP:123') from e
        if proto not in ('TCP','UDP') or not (0<=porta<=65535):
            raise ValueError(f'Porta/protocolo inválido: {item}')
        pares.append((proto,porta))
    if not pares:raise ValueError('Nenhuma porta informada')
    return list(dict.fromkeys(pares))

def ler_sqlite(path:Path, pares):
    if not path.is_file():raise FileNotFoundError(path)
    with sqlite3.connect(path.resolve().as_uri()+'?mode=ro',uri=True,timeout=120) as con:
        tab={r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if not {'diario','sensor_dia','portas_diarias'}.issubset(tab):
            raise ValueError('SQLite incorreto; faltam tabelas diario, sensor_dia ou portas_diarias')
        sens=pd.read_sql_query('SELECT regiao,dia AS dia_utc,COUNT(DISTINCT sensor) AS sensores FROM sensor_dia GROUP BY regiao,dia',con)
        total=pd.read_sql_query('''SELECT regiao,dia AS dia_utc,
            SUM(pacotes) AS pacotes_regiao, SUM(tcp) AS tcp_regiao,
            SUM(udp) AS udp_regiao, SUM(icmp) AS icmp_regiao
            FROM diario GROUP BY regiao,dia''',con)
        # Filtra apenas as portas desejadas para evitar carregar todas as portas na memoria.
        cond=' OR '.join('(protocolo=? AND porta=?)' for _ in pares)
        params=[v for p in pares for v in p]
        ps=pd.read_sql_query(f'''SELECT regiao,dia AS dia_utc,protocolo,porta,
             SUM(pacotes) AS pacotes_porta,SUM(tcp_syn) AS syn_porta
             FROM portas_diarias WHERE {cond}
             GROUP BY regiao,dia,protocolo,porta''', con, params=params)
    return sens,total,ps

def features_da_base(sens,total,ps,pares,inicio,fim,minhist7,minhist15,treino,validacao,teste):
    cov=sens.merge(total,on=['regiao','dia_utc'],how='left',validate='one_to_one')
    for c in ('pacotes_regiao','tcp_regiao','udp_regiao','icmp_regiao'):
        cov[c]=cov[c].fillna(0)
    if cov[['regiao','dia_utc']].duplicated().any():raise ValueError('Duplicidade de sensor-dia/regiao')
    # Evita tratar ausencias de cobertura como zero: grid faz regiao x dia, mas dia sem sensor tem NaN.
    calendario=pd.date_range(inicio,fim,freq='D')
    regioes=sorted(cov.regiao.unique())
    grid=pd.MultiIndex.from_product([regioes,calendario],names=['regiao','dia_utc']).to_frame(index=False)
    cov['dia_utc']=pd.to_datetime(cov.dia_utc)
    grid=grid.merge(cov,on=['regiao','dia_utc'],how='left',validate='one_to_one')
    grid['cobertura']=grid.sensores.notna() & (grid.sensores>0)
    if ps.empty:
        # Garante mesmo esquema de entrada se portas informadas tiverem zero eventos.
        ps=pd.DataFrame(columns=['regiao','dia_utc','protocolo','porta','pacotes_porta','syn_porta'])
    else:
        ps=ps.copy();ps['dia_utc']=pd.to_datetime(ps.dia_utc)
    resultados=[]
    for proto,porta in pares:
        sel=ps[(ps.protocolo==proto)&(ps.porta==porta)]
        d=grid.merge(sel.drop(columns=['protocolo','porta']),on=['regiao','dia_utc'],how='left',validate='one_to_one')
        d['protocolo']=proto;d['porta']=porta
        for c in ('pacotes_porta','syn_porta'):
            d.loc[d.cobertura,c]=d.loc[d.cobertura,c].fillna(0)
            d.loc[~d.cobertura,c]=np.nan
        d['pacotes_sensor']=d.pacotes_porta/d.sensores
        d['protocolo_total']=np.where(proto=='TCP',d.tcp_regiao,d.udp_regiao)
        d['participacao_porta_protocolo']=np.where(d.protocolo_total>0,d.pacotes_porta/d.protocolo_total,0.)
        d.loc[~d.cobertura,'participacao_porta_protocolo']=np.nan
        d['fracao_syn_porta']=np.where((proto=='TCP')&(d.pacotes_porta>0),d.syn_porta/d.pacotes_porta,0.)
        d.loc[~d.cobertura,'fracao_syn_porta']=np.nan
        for _,sub in d.groupby('regiao',sort=False):
            sub=sub.sort_values('dia_utc').copy()
            t=sub.pacotes_sensor.astype(float)
            prev=t.shift(1)
            for janela,minimos in ((7,minhist7),(15,minhist15)):
                rol=prev.rolling(janela,min_periods=minimos)
                sub[f'mediana_{janela}_anterior']=rol.median()
                sub[f'historico_{janela}_validos']=prev.rolling(janela,min_periods=1).count().fillna(0).astype(int)
                sub[f'variacao_log_{janela}']=np.log1p(t)-np.log1p(sub[f'mediana_{janela}_anterior'])
            vals=t.to_numpy()
            mads=[]
            for i in range(len(sub)):
                janela_passado=vals[max(0,i-15):i]
                janela_passado=janela_passado[np.isfinite(janela_passado)]
                if len(janela_passado)<minhist15:mads.append(np.nan)
                else:
                    centro=np.median(janela_passado)
                    mads.append(float(np.median(np.abs(janela_passado-centro))))
            sub['mad_15_anterior']=mads
            escala=np.maximum(1.4826*sub.mad_15_anterior,np.maximum(1.0,0.05*sub.mediana_15_anterior))
            sub['z_robusto_15']=(t-sub.mediana_15_anterior)/escala
            sub['log_pacotes_sensor']=np.log1p(t)
            sub['log_mediana_7']=np.log1p(sub.mediana_7_anterior)
            sub['log_mediana_15']=np.log1p(sub.mediana_15_anterior)
            sub['variacao_log_ontem']=np.log1p(t)-np.log1p(prev)
            sub['elegivel']=sub.cobertura & (sub.historico_7_validos>=minhist7) & (sub.historico_15_validos>=minhist15)
            resultados.append(sub)
    completo=pd.concat(resultados,ignore_index=True)
    completo['particao']=np.select([
        completo.dia_utc<=pd.Timestamp(treino),
        completo.dia_utc<=pd.Timestamp(validacao),
        completo.dia_utc<=pd.Timestamp(teste)],
        ['treino','validacao','teste'],default='fora_divisao')
    completo['dia_utc']=completo.dia_utc.dt.strftime('%Y-%m-%d')
    return completo, completo[completo.elegivel].copy()

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--banco',type=Path,required=True)
    p.add_argument('--saida',type=Path,required=True)
    p.add_argument('--portas',default=DEFAULT_PORTAS,help='Lista protocolo:porta, ex.: TCP:22,TCP:61616,UDP:123')
    p.add_argument('--inicio',default='2023-10-01');p.add_argument('--fim',default='2024-03-04')
    p.add_argument('--treino-ate',default='2023-11-15')
    p.add_argument('--validacao-ate',default='2024-01-31')
    p.add_argument('--teste-ate',default='2024-02-29')
    p.add_argument('--min-hist-7',type=int,default=5)
    p.add_argument('--min-hist-15',type=int,default=10)
    a=p.parse_args();pares=parse_portas(a.portas)
    if not (1<=a.min_hist_7<=7 and 1<=a.min_hist_15<=15):p.error('Valores minimos invalidos')
    if not (a.inicio<=a.treino_ate<a.validacao_ate<a.teste_ate<=a.fim):p.error('Datas de corte invalidas')
    a.saida.mkdir(parents=True,exist_ok=True)
    sens,total,ps=ler_sqlite(a.banco,pares)
    completo,elegivel=features_da_base(sens,total,ps,pares,a.inicio,a.fim,a.min_hist_7,a.min_hist_15,a.treino_ate,a.validacao_ate,a.teste_ate)
    completo.to_csv(a.saida/'series_portas_com_cobertura.csv',index=False,encoding='utf-8-sig')
    elegivel.to_csv(a.saida/'atributos_portas.csv',index=False,encoding='utf-8-sig')
    resumo={'portas_analisadas':[f'{p}/{v}' for p,v in pares],
            'regioes':int(completo.regiao.nunique()),
            'linhas_series':int(len(completo)),
            'linhas_com_cobertura':int(completo.cobertura.sum()),
            'linhas_elegiveis':int(len(elegivel)),
            'linhas_com_pacotes_porta':int((completo.pacotes_porta>0).sum()),
            'pacotes_das_portas_consultadas':int(completo.pacotes_porta.fillna(0).sum()),
            'divisao':elegivel.particao.value_counts().to_dict(),
            'observacao':('As contagens da porta sao PACOTES, nao IPs distintos por porta. '
                          'Sem sensor-dia = ausencia de observacao, nunca zero. '
                          'Sensor distinto nao corresponde necessariamente a 24h de cobertura.')}
    (a.saida/'conferencia_portas.json').write_text(json.dumps(resumo,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps(resumo,ensure_ascii=False,indent=2))
if __name__=='__main__':main()
