#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Etapa A. Auditoria do tráfego ICMP agregado e dos sensores no regional.sqlite.

Leitura somente. Não atribui tipo ICMP nem origem/protocolo por bloco, pois
essas relações não estão disponíveis no esquema agregado.
"""
from __future__ import annotations
import argparse
import json
import sqlite3
from pathlib import Path
import pandas as pd
import numpy as np

CASOS = [("me-south-1", "2023-11-18", "2023-11-25"),
         ("ap-southeast-3", "2023-11-24", "2023-11-30"),
         ("us-west-2", "2023-12-18", "2023-12-18"),
         ("me-south-1", "2023-12-10", "2023-12-10"),
         ("ap-southeast-3", "2023-12-10", "2023-12-10")]

def ler(banco: Path):
    if not banco.exists():
        raise FileNotFoundError(banco)
    with sqlite3.connect(banco.resolve().as_uri() + '?mode=ro', uri=True, timeout=120) as con:
        req = {'diario', 'sensor_dia', 'arquivos', 'portas_diarias'}
        existentes = {x[0] for x in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if not req.issubset(existentes):
            raise ValueError(f'Tabelas ausentes do banco: {sorted(req - existentes)}')
        diario = pd.read_sql_query('''
            SELECT regiao, dia AS dia_utc, SUM(pacotes) AS pacotes,
                   SUM(tcp) AS tcp, SUM(udp) AS udp, SUM(icmp) AS icmp,
                   SUM(outros) AS outros
            FROM diario GROUP BY regiao,dia''', con)
        sensores = pd.read_sql_query('''
            SELECT regiao, dia AS dia_utc, COUNT(DISTINCT sensor) AS sensores_distintos
            FROM sensor_dia GROUP BY regiao,dia''', con)
        totais = dict(con.execute("SELECT 'diario', COALESCE(SUM(pacotes),0) FROM diario UNION ALL SELECT 'portas_diarias', COALESCE(SUM(pacotes),0) FROM portas_diarias").fetchall())
        arquivos = pd.read_sql_query('''
            SELECT regiao, COUNT(*) AS pcaps_concluidos,
                   SUM(pacotes_lidos) AS pacotes_lidos,
                   SUM(pacotes_ipv4) AS pacotes_ipv4
            FROM arquivos WHERE status='ok' GROUP BY regiao''', con)
    return diario, sensores, arquivos, totais

def preparar(diario, sensores):
    dados = diario.merge(sensores, how='outer', on=['regiao','dia_utc'], validate='one_to_one', indicator=True)
    dados['com_registro_sensor'] = dados['sensores_distintos'].notna()
    dados['com_registro_trafego'] = dados['pacotes'].notna()
    if ((dados['_merge'] == 'left_only') & (dados['pacotes'] > 0)).any():
        raise ValueError('Existem pacotes agregados sem sensor-dia; auditar o banco antes de prosseguir')
    for c in ('pacotes','tcp','udp','icmp','outros'):
        dados.loc[dados.com_registro_sensor,c] = dados.loc[dados.com_registro_sensor,c].fillna(0)
    dados['icmp_percentual'] = np.where(dados['pacotes'] > 0, 100*dados['icmp']/dados['pacotes'], np.nan)
    dados['pacotes_por_sensor_distinto'] = dados['pacotes']/dados['sensores_distintos']
    dados['icmp_por_sensor_distinto'] = dados['icmp']/dados['sensores_distintos']
    dados['dia_utc'] = pd.to_datetime(dados.dia_utc)
    dados = dados.sort_values(['regiao','dia_utc'])
    dados['sensores_dia_anterior'] = dados.groupby('regiao').sensores_distintos.shift(1)
    dados['mudanca_sensores_absoluta'] = dados.sensores_distintos - dados.sensores_dia_anterior
    return dados

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--banco', type=Path, required=True)
    p.add_argument('--saida', type=Path, required=True)
    p.add_argument('--total-auditoria',type=int,default=None,help='Total de pacotes da auditoria anterior (opcional)')
    args=p.parse_args()
    args.saida.mkdir(parents=True,exist_ok=True)
    diario,sensores,arquivos,totais=ler(args.banco)
    dados=preparar(diario,sensores)
    casos=[]
    for reg,ini,fim in CASOS:
        subset=dados[(dados.regiao==reg) & dados.dia_utc.between(ini,fim)]
        casos.append(subset)
    selecionados=pd.concat(casos,ignore_index=True).drop_duplicates(['regiao','dia_utc']).sort_values(['regiao','dia_utc'])
    suspeitos=dados[dados.mudanca_sensores_absoluta.abs()>=5].sort_values('mudanca_sensores_absoluta',key=lambda s:s.abs(),ascending=False)
    for nome,df in [('todas_regioes_dia.csv',dados),('casos_para_investigar.csv',selecionados),
                     ('saltos_quantidade_sensores.csv',suspeitos),('pcaps_por_regiao.csv',arquivos)]:
        exportar=df.copy()
        if 'dia_utc' in exportar:
            exportar['dia_utc']=exportar.dia_utc.dt.strftime('%Y-%m-%d')
        exportar.to_csv(args.saida/nome,index=False,encoding='utf-8-sig')
    meta={'pacotes_diario':int(totais['diario']),
          'pacotes_portas_diarias':int(totais['portas_diarias']),
          'diferenca_interna_agregados':int(totais['diario']-totais['portas_diarias']),
          'pacotes_auditoria_anterior':args.total_auditoria,
          'diferenca_com_auditoria_anterior':(int(args.total_auditoria-totais['diario']) if args.total_auditoria is not None else None),
          'regioes':int(dados.regiao.nunique()),'dias_regiao_com_sensor':int(dados.com_registro_sensor.sum()),
          'dias_regiao_com_trafego':int(dados.com_registro_trafego.sum()),
          'dias_regiao_com_salto_sensores_5_ou_mais':int(len(suspeitos)),
          'nota':('sensor_dia identifica IPs de sensor que tiveram pacotes classificados, nao sensores '
                  'simultaneos nem horas de funcionamento. ICMP tipo/codigo e IP de origem por '
                  'protocolo NAO podem ser recuperados deste banco; use o extrator PCAP seletivo.')}
    (args.saida/'resumo_auditoria.json').write_text(json.dumps(meta,indent=2,ensure_ascii=False),encoding='utf-8')
    print(json.dumps(meta,indent=2,ensure_ascii=False))
    print('Arquivos:',args.saida)
if __name__=='__main__':main()
