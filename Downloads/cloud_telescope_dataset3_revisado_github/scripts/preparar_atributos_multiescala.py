#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Experimento 4: prepara três escalas de observação, sem editar regional.sqlite.

Tabelas do extrator regional conhecido: diario, sensor_dia, portas_diarias.
Escalas: global=dia; regional=regiao+dia; servicos=regiao+dia+protocolo+porta.
Seleção de serviços baseada APENAS no período de treino, evitando vazamento.
Zero significa 'porta sem pacotes num sensor-dia presente'; falta de sensor-dia = NaN.
"""
from __future__ import annotations
import argparse
import json
import sqlite3
import warnings
from pathlib import Path

import numpy as np
import pandas as pd


def abrir_leitura(path: Path) -> sqlite3.Connection:
    if not path.is_file():
        raise FileNotFoundError(f"Banco não encontrado: {path}")
    con = sqlite3.connect(path.resolve().as_uri()+'?mode=ro', uri=True, timeout=180)
    con.execute('PRAGMA query_only=ON')
    con.execute('PRAGMA temp_store=FILE')  # evita temporários grandes na RAM
    return con


def colunas(con, tabela):
    return {r[1] for r in con.execute(f'PRAGMA table_info({tabela})')}


def checar_esquema(con):
    esquema = {
        'diario': {'regiao','dia','pacotes','tcp','udp','icmp','outros'},
        'sensor_dia': {'regiao','dia','sensor'},
        'portas_diarias': {'regiao','dia','protocolo','porta','pacotes','tcp_syn'}
    }
    for tabela, requeridas in esquema.items():
        faltando = requeridas - colunas(con,tabela)
        if faltando:
            raise ValueError(f'Banco incompatível: tabela {tabela}, colunas ausentes: {sorted(faltando)}')


def ler_regional(con, ini, fim):
    # Uma linha por região+dia, agrupando as classes B1/B2/M/A; classe não é label de ataque.
    pac = pd.read_sql_query('''
        SELECT regiao, dia AS data_utc, SUM(pacotes) AS pacotes,
          SUM(tcp) AS tcp, SUM(udp) AS udp, SUM(icmp) AS icmp, SUM(outros) AS outros
        FROM diario WHERE dia >= ? AND dia <= ? GROUP BY regiao,dia''', con, params=(ini,fim))
    sens = pd.read_sql_query('''
        SELECT regiao,dia AS data_utc,COUNT(DISTINCT sensor) AS sensores_observados
        FROM sensor_dia WHERE dia >= ? AND dia <= ? GROUP BY regiao,dia''',con,params=(ini,fim))
    keys=['regiao','data_utc']
    if pac.duplicated(keys).any() or sens.duplicated(keys).any():
        raise ValueError('Chaves região+dia duplicadas na agregação')
    sem_sensor=pac.merge(sens[keys],on=keys,how='left',indicator=True)
    pacotes_sem_sensor=int(sem_sensor.loc[sem_sensor._merge=='left_only','pacotes'].sum())
    return pac,sens,pacotes_sem_sensor


def inventariar_portas(con, ini, fim, treino_ate):
    print('Lendo inventário de todas as portas TCP/UDP; esta consulta pode ser a mais pesada... ',flush=True)
    # O inventário consulta todo o período para AUDITORIA. A escolha de portas do modelo
    # usa somente pacotes_treino/dias_treino, calculados com dados do treino.
    query='''
        SELECT protocolo,porta,
          SUM(CASE WHEN dia <= ? THEN pacotes ELSE 0 END) AS pacotes_treino,
          COUNT(DISTINCT CASE WHEN dia <= ? AND pacotes > 0 THEN dia END) AS dias_ativos_treino,
          SUM(pacotes) AS pacotes_total,
          COUNT(DISTINCT CASE WHEN pacotes > 0 THEN dia END) AS dias_ativos_total,
          MIN(CASE WHEN pacotes > 0 THEN dia END) AS primeiro_dia
        FROM portas_diarias
        WHERE dia >= ? AND dia <= ? AND protocolo IN ('TCP','UDP')
        GROUP BY protocolo,porta
    '''
    df=pd.read_sql_query(query,con,params=(treino_ate,treino_ate,ini,fim))
    for col in ['pacotes_treino','dias_ativos_treino','pacotes_total','dias_ativos_total']:
        df[col]=pd.to_numeric(df[col],errors='raise').fillna(0)
    return df.sort_values(['pacotes_treino','dias_ativos_treino'],ascending=[False,False]).reset_index(drop=True)


def escolher_portas(inventario, n, min_dias, min_pacotes):
    rec=inventario[(inventario.dias_ativos_treino>=min_dias)&(inventario.pacotes_treino>=min_pacotes)]
    return [(str(r.protocolo),int(r.porta)) for r in rec.head(n).itertuples(index=False)]


def ler_portas_selecionadas(con, ini, fim, pares):
    if not pares:
        return pd.DataFrame(columns=['regiao','data_utc','protocolo','porta','pacotes_porta','syn_porta'])
    partes=[]
    # SQL agrega classes; filtro por protocolo/porta validado e bounded.
    for proto in ('TCP','UDP'):
        nums=[port for p,port in pares if p==proto]
        if not nums: continue
        marcadores=','.join('?' for _ in nums)
        query=f'''SELECT regiao,dia AS data_utc,protocolo,porta,
                 SUM(pacotes) AS pacotes_porta,SUM(tcp_syn) AS syn_porta
                 FROM portas_diarias
                 WHERE dia>=? AND dia<=? AND protocolo=? AND porta IN ({marcadores})
                 GROUP BY regiao,dia,protocolo,porta'''
        partes.append(pd.read_sql_query(query,con,params=(ini,fim,proto,*nums)))
    return pd.concat(partes,ignore_index=True) if partes else pd.DataFrame(
        columns=['regiao','data_utc','protocolo','porta','pacotes_porta','syn_porta'])


def grade_regional(pac,sens,ini,fim):
    keys=['regiao','data_utc']
    regioes=sorted(set(pac.regiao).union(sens.regiao))
    if not regioes: raise ValueError('Nenhuma região identificada no recorte')
    dias=pd.date_range(ini,fim,freq='D')
    idx=pd.MultiIndex.from_product([regioes,dias],names=keys).to_frame(index=False)
    pac=pac.copy();sens=sens.copy()
    pac['data_utc']=pd.to_datetime(pac.data_utc);sens['data_utc']=pd.to_datetime(sens.data_utc)
    data=idx.merge(sens,on=keys,how='left',validate='one_to_one')
    data=data.merge(pac,on=keys,how='left',validate='one_to_one')
    data['cobertura']=data['sensores_observados'].fillna(0)>0
    for c in ('pacotes','tcp','udp','icmp','outros'):
        data.loc[data.cobertura,c]=data.loc[data.cobertura,c].fillna(0)
        data.loc[~data.cobertura,c]=np.nan
    return data


def grade_global(regional, minimo_cobertura):
    # Taxa global = soma dos pacotes dos sensores observados / soma dos sensores observados.
    # Não confundir essa taxa com tráfego por hora efetiva capturada.
    tmp=regional.copy()
    tmp['sensores_observados']=tmp.sensores_observados.fillna(0)
    tmp['regioes_com_sensor']=tmp.cobertura.astype(int)
    cols=['pacotes','tcp','udp','icmp','outros','sensores_observados','regioes_com_sensor']
    agg=tmp.groupby('data_utc',as_index=False)[cols].sum(min_count=1)
    agg['regioes_possiveis']=int(regional.regiao.nunique())
    agg['fracao_regioes_observadas']=agg.regioes_com_sensor/agg.regioes_possiveis
    agg['cobertura']=(agg.sensores_observados>0)&(agg.fracao_regioes_observadas>=minimo_cobertura)
    agg.loc[~agg.cobertura,['pacotes','tcp','udp','icmp','outros']]=np.nan
    agg['regiao']='GLOBAL'
    return agg


def grade_servicos(regional,agregados_porta,pares):
    base=regional[['regiao','data_utc','sensores_observados','cobertura','pacotes','tcp','udp']].rename(columns={'pacotes':'pacotes_regiao'}).copy()
    ps=agregados_porta.copy()
    if not ps.empty:
        ps['data_utc']=pd.to_datetime(ps.data_utc)
        if ps.duplicated(['regiao','data_utc','protocolo','porta']).any():
            raise ValueError('Portas diárias agregadas apresentam chave duplicada')
    saidas=[]
    for proto,porta in pares:
        sel=ps[(ps.protocolo==proto)&(ps.porta==porta)] if not ps.empty else ps
        d=base.merge(sel[['regiao','data_utc','pacotes_porta','syn_porta']],
          on=['regiao','data_utc'],how='left',validate='one_to_one')
        for c in ('pacotes_porta','syn_porta'):
            d.loc[d.cobertura,c]=d.loc[d.cobertura,c].fillna(0)
            d.loc[~d.cobertura,c]=np.nan
        d['protocolo']=proto;d['porta']=int(porta)
        d['total_protocolo']=d.tcp if proto=='TCP' else d.udp
        # Quando não houve tráfego no protocolo e a região estava observada, participação = 0.
        d['participacao_porta']=np.where(d.total_protocolo>0,d.pacotes_porta/d.total_protocolo,0.0)
        d['fracao_syn']=np.where((d.pacotes_porta>0)&(proto=='TCP'),d.syn_porta/d.pacotes_porta,0.0)
        d.loc[~d.cobertura,['participacao_porta','fracao_syn']]=np.nan
        d=d.rename(columns={'pacotes_porta':'pacotes','total_protocolo':'pacotes_protocolo'})
        # O total regional permanece em 'pacotes_regiao', útil para investigação sem misturar medidas.
        saidas.append(d[['regiao','data_utc','protocolo','porta','sensores_observados','cobertura',
                         'pacotes','pacotes_protocolo','participacao_porta','fracao_syn','syn_porta']])
    return pd.concat(saidas,ignore_index=True) if saidas else pd.DataFrame()


def adicionar_historico(data,grupo, min7,min15,escala='iqr'):
    """Cria atributos com história EXCLUSIVAMENTE anterior ao dia alvo.

    A escala padrão é IQR/1.349 (aproximação robusta). MAD exato é opcional.
    """
    if data.empty:return data.copy()
    res=[]
    data=data.sort_values(grupo+['data_utc']).copy()
    for _,g in data.groupby(grupo,sort=False,dropna=False):
        g=g.copy()
        t=g.pacotes/g.sensores_observados
        t=t.where(g.cobertura, np.nan).astype(float)
        prev=t.shift(1)
        g['taxa_por_sensor']=t
        for n,lim in ((7,min7),(15,min15)):
            g[f'dias_validos_{n}']=prev.rolling(n,min_periods=1).count().fillna(0).astype(int)
            g[f'mediana_{n}_anterior']=prev.rolling(n,min_periods=lim).median()
            g[f'variacao_log_{n}']=np.log1p(t)-np.log1p(g[f'mediana_{n}_anterior'])
        if escala=='iqr':
            prevhist=prev.rolling(15,min_periods=min15)
            q1=prevhist.quantile(.25);q3=prevhist.quantile(.75)
            disp=(q3-q1)/1.349
        else:
            disp=prev.rolling(15,min_periods=min15).apply(
                lambda v:float(np.median(np.abs(v-np.median(v)))),raw=True)*1.4826
        # Piso numérico impede divisão por zero em portas com histórico constante.
        g['escala_robusta_15']=np.maximum(disp, np.maximum(1.0, .05*g.mediana_15_anterior))
        g['z_robusto_15']=(t-g.mediana_15_anterior)/g.escala_robusta_15
        g['variacao_log_ontem']=np.log1p(t)-np.log1p(prev)
        g['log_taxa']=np.log1p(t)
        g['log_mediana_7']=np.log1p(g.mediana_7_anterior)
        g['log_mediana_15']=np.log1p(g.mediana_15_anterior)
        g['elegivel_historico']=(g.cobertura&(g.dias_validos_7>=min7)&(g.dias_validos_15>=min15))
        if 'tcp' in g.columns:
            for proto in ('tcp','udp','icmp'):
                g[f'participacao_{proto}']=np.where(g.pacotes>0,g[proto]/g.pacotes,0.0)
                g.loc[~g.cobertura,f'participacao_{proto}']=np.nan
        res.append(g)
    return pd.concat(res,ignore_index=True)


def salvar_csv(df,path):
    path.parent.mkdir(parents=True,exist_ok=True)
    x=df.copy()
    if 'data_utc' in x: x['data_utc']=pd.to_datetime(x.data_utc).dt.strftime('%Y-%m-%d')
    with warnings.catch_warnings():
        warnings.simplefilter('ignore', RuntimeWarning)
        x.to_csv(path,index=False,encoding='utf-8-sig')


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--banco',type=Path,required=True)
    p.add_argument('--saida',type=Path,default=Path('outputs/experimento_04'))
    p.add_argument('--inicio',default='2023-10-01');p.add_argument('--fim',default='2023-11-30')
    p.add_argument('--treino-ate',default='2023-11-15')
    p.add_argument('--validacao-ate',default='2024-01-31')
    p.add_argument('--teste-ate',default='2024-02-29')
    p.add_argument('--max-portas',type=int,default=120)
    p.add_argument('--min-dias-treino-porta',type=int,default=7)
    p.add_argument('--min-pacotes-treino-porta',type=int,default=200)
    p.add_argument('--min-dias-ativos-serie',type=int,default=3,
                   help='Dias >0 no treino na combinação região/porta, exigidos para treinar esta série')
    p.add_argument('--min-hist-7',type=int,default=5)
    p.add_argument('--min-hist-15',type=int,default=10)
    p.add_argument('--min-fracao-cobertura-global',type=float,default=.7)
    p.add_argument('--escala-robusta',choices=['iqr','mad'],default='iqr')
    p.add_argument('--somente-global-regional',action='store_true',help='Teste rápido sem consultar portas')
    a=p.parse_args()
    if a.inicio>a.fim or not(a.inicio<=a.treino_ate<a.validacao_ate<a.teste_ate):p.error('Datas inválidas')
    if not(1<=a.min_hist_7<=7 and 1<=a.min_hist_15<=15):p.error('Histórico mínimo fora de 1–7/1–15')
    if not(0<a.min_fracao_cobertura_global<=1):p.error('Fração mínima global inválida')
    if a.max_portas<0 or a.min_dias_ativos_serie<1:p.error('Quantidade de portas ou dias inválida')
    saida=a.saida
    for level in ('global','regional','servicos'):
        (saida/level/'dados').mkdir(parents=True,exist_ok=True)
        (saida/level/'modelo').mkdir(parents=True,exist_ok=True)
        (saida/level/'graficos').mkdir(parents=True,exist_ok=True)
    (saida/'auditoria').mkdir(parents=True,exist_ok=True)
    con=abrir_leitura(a.banco)
    try:
        checar_esquema(con)
        print('1/3 — Agregando dados globais e regionais...',flush=True)
        pac,sens,pac_sem_sensor=ler_regional(con,a.inicio,a.fim)
        regional=grade_regional(pac,sens,a.inicio,a.fim)
        global_df=grade_global(regional,a.min_fracao_cobertura_global)
        rg=adicionar_historico(regional,['regiao'],a.min_hist_7,a.min_hist_15,a.escala_robusta)
        gl=adicionar_historico(global_df,['regiao'],a.min_hist_7,a.min_hist_15,a.escala_robusta)
        salvar_csv(gl,saida/'global/dados/serie_completa.csv')
        salvar_csv(rg,saida/'regional/dados/serie_completa.csv')
        salvar_csv(gl[gl.elegivel_historico],saida/'global/dados/atributos.csv')
        salvar_csv(rg[rg.elegivel_historico],saida/'regional/dados/atributos.csv')
        inventario=pd.DataFrame(); pares=[]; selecionadas=0; svc=pd.DataFrame()
        if not a.somente_global_regional:
            print('2/3 — Inventariando serviços com corte definido SOMENTE pelo treino...',flush=True)
            inventario=inventariar_portas(con,a.inicio,a.fim,a.treino_ate)
            pares=escolher_portas(inventario,a.max_portas,a.min_dias_treino_porta,a.min_pacotes_treino_porta)
            inventario['selecionada_modelo']=[(str(v.protocolo),int(v.porta)) in set(pares) for v in inventario.itertuples()]
            inventario['nova_apos_treino']=inventario.primeiro_dia.fillna('9999')>a.treino_ate
            salvar_csv(inventario,saida/'auditoria/inventario_portas.csv')
            salvar_csv(inventario[inventario.nova_apos_treino],saida/'auditoria/portas_novas_pos_treino.csv')
            print(f'Serviços recorrentes selecionados: {len(pares)} / {len(inventario)} portas observadas.',flush=True)
            if pares:
                ps=ler_portas_selecionadas(con,a.inicio,a.fim,pares)
                print('3/3 — Calculando histórico por região + serviço...',flush=True)
                svc=grade_servicos(regional,ps,pares)
                # Determina elegibilidade da série exclusivamente com atividade no treino.
                ch=['regiao','protocolo','porta']
                contagem=(svc[(svc.data_utc<=pd.Timestamp(a.treino_ate))&(svc.pacotes>0)]
                          .groupby(ch).size().rename('dias_ativos_treino_serie').reset_index())
                svc=svc.merge(contagem,how='left',on=ch,validate='many_to_one')
                svc['dias_ativos_treino_serie']=svc['dias_ativos_treino_serie'].fillna(0).astype(int)
                svc['serie_modelavel']=svc.dias_ativos_treino_serie>=a.min_dias_ativos_serie
                # Gera histórico somente para séries que possuem suporte no treino.
                aptas=svc[svc.serie_modelavel].copy()
                if not aptas.empty:
                    aptas=adicionar_historico(aptas,ch,a.min_hist_7,a.min_hist_15,a.escala_robusta)
                    salvar_csv(aptas,saida/'servicos/dados/serie_completa.csv')
                    salvar_csv(aptas[aptas.elegivel_historico],saida/'servicos/dados/atributos.csv')
                else:
                    salvar_csv(aptas,saida/'servicos/dados/serie_completa.csv')
                    salvar_csv(aptas,saida/'servicos/dados/atributos.csv')
                # Registra séries com pouca atividade de treino sem forçar treinamento nelas.
                nseries=int(svc[ch].drop_duplicates().shape[0])
                selecionadas=int(svc.loc[svc.serie_modelavel,ch].drop_duplicates().shape[0])
                raras=svc.loc[~svc.serie_modelavel & (svc.pacotes>0),
                         ch+['data_utc','pacotes','dias_ativos_treino_serie']]
                salvar_csv(raras,saida/'auditoria/servicos_sem_historico_suficiente.csv')
            else:nseries=0
        else:nseries=0
        resumo={
            'banco_origem':str(a.banco),'periodo':[a.inicio,a.fim],
            'treino_ate':a.treino_ate,'validacao_ate':a.validacao_ate,'teste_ate':a.teste_ate,
            'metodo_dispersao':a.escala_robusta,
            'global':{'dias':int(len(gl)),'elegiveis':int(gl.elegivel_historico.sum()),
                      'soma_pacotes':int(gl.pacotes.fillna(0).sum())},
            'regional':{'regioes':int(regional.regiao.nunique()),'regiao_dias':int(len(rg)),
                        'com_cobertura':int(rg.cobertura.sum()),
                        'elegiveis':int(rg.elegivel_historico.sum()),
                        'soma_pacotes':int(rg.pacotes.fillna(0).sum()),
                        'pacotes_sem_sensor_dia':pac_sem_sensor},
            'servicos':{'total_portas_no_periodo':int(len(inventario)),
                        'portas_escolhidas_por_treino':len(pares),
                        'series_regiao_porta_possiveis':nseries,
                        'series_com_historico_treino':selecionadas,
                        'pacotes_tcp_udp_inventariados':int(inventario.pacotes_total.sum()) if not inventario.empty else 0,
                        'pacotes_portas_escolhidas':int(inventario.loc[inventario.selecionada_modelo,'pacotes_total'].sum()) if len(pares) else 0,
                        'proporcao_pacotes_tcp_udp_portas_escolhidas':(
                            round(float(inventario.loc[inventario.selecionada_modelo,'pacotes_total'].sum()) /
                                  float(inventario.pacotes_total.sum()),5)
                            if len(pares) and inventario.pacotes_total.sum()>0 else 0.0),
                        'max_portas':a.max_portas,
                        'min_dias_ativos_treino_porta':a.min_dias_treino_porta,
                        'min_pacotes_treino_porta':a.min_pacotes_treino_porta,
                        'min_dias_ativos_treino_serie':a.min_dias_ativos_serie,
                        'selecao':'ordena por pacotes/dias observados no TREINO, nao por CVEs nem por picos posteriores'},
            'advertencias':['Taxa por sensor-dia não mede horas efetivas de captura.',
                'Portas raras/novas são inventariadas, não atribuídas ao modelo sem histórico.',
                'Sem sensor_dia, o volume fica ausente, não zero.',
                'NÃO foram usados indicadores de CVE, notícias ou supostos ataques no treino.']}
        (saida/'auditoria/resumo_preparacao.json').write_text(
            json.dumps(resumo,indent=2,ensure_ascii=False),encoding='utf-8')
        print(json.dumps(resumo,indent=2,ensure_ascii=False))
    finally:
        con.close()

if __name__=='__main__':main()
