#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Dataset B v0.2 x series REGIONAIS do Cloud Telescope.

Le o SQLite somente em modo leitura. Uma linha de resultado = evento, janela,
regiao AWS, escopo (TOTAL ou porta tecnicamente documentada).

Controles: mesma regiao, escopo e dia da semana; todos os centros possiveis
fora de +/-2w do evento. Sao DESCRITIVOS; podem ter dependencia temporal.
Janela do evento nao e escolhida pelo melhor resultado; compara 3,7,14 dias.
A pontuacao IF e opcional; e produzida em experimento independente.
"""
from __future__ import annotations
import argparse
from collections import defaultdict
from contextlib import closing
import json
from pathlib import Path
import sqlite3
import numpy as np
import pandas as pd

try:
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
except ImportError:
    plt=None


def ler_eventos(pasta: Path):
    def ler(fn):
        return pd.read_csv(pasta/fn,encoding='utf-8-sig',dtype=str,keep_default_na=False)
    ev=ler('eventos.csv');ind=ler('eventos_indicadores.csv')
    if ev.evento_id.duplicated().any():raise ValueError('ID de evento duplicado')
    if ((ind.evento_id!='')&(~ind.evento_id.isin(ev.evento_id))).any():
        raise ValueError('Indicador sem evento')
    hip=ler('hipoteses_regionais.csv') if (pasta/'hipoteses_regionais.csv').is_file() else pd.DataFrame(columns=['evento_id','regiao_aws','fundamento'])
    portas=defaultdict(list)
    for x in ind.itertuples(index=False):
        if x.tipo_indicador!='porta_servico' or not x.porta:continue
        pp=x.protocolo.strip().upper(); po=int(x.porta)
        if pp not in {'TCP','UDP'} or not 0<=po<=65535:raise ValueError('Indicador de porta invalido')
        if not x.fonte_id:raise ValueError('Porta nao tem fonte')
        if (pp,po) not in portas[x.evento_id]:portas[x.evento_id].append((pp,po))
    return ev,ind,hip,portas


def ler_banco(path:Path,inicio,fim,portas):
    if not path.is_file():raise FileNotFoundError(path)
    with closing(sqlite3.connect(path.resolve().as_uri()+'?mode=ro',uri=True,timeout=180)) as db:
        db.execute('PRAGMA query_only=ON')
        tabelas={r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if not {'diario','sensor_dia','portas_diarias'}.issubset(tabelas):
            raise ValueError('Banco deve conter diario, sensor_dia e portas_diarias')
        a=pd.read_sql_query('''SELECT regiao,dia AS data_utc,SUM(pacotes) AS pacotes
           FROM diario WHERE dia BETWEEN ? AND ? GROUP BY regiao,dia''',db,params=(inicio,fim))
        b=pd.read_sql_query('''SELECT regiao,dia AS data_utc,COUNT(DISTINCT sensor) AS sensores
           FROM sensor_dia WHERE dia BETWEEN ? AND ? GROUP BY regiao,dia''',db,params=(inicio,fim))
        portas_df=[]
        for proto in ('TCP','UDP'):
            lista=sorted(n for p,n in portas if p==proto)
            if not lista:continue
            qs=','.join('?' for _ in lista)
            sql=f'''SELECT regiao,dia AS data_utc,protocolo,porta,SUM(pacotes) AS pacotes
              FROM portas_diarias WHERE dia BETWEEN ? AND ? AND protocolo=? AND porta IN ({qs})
              GROUP BY regiao,dia,protocolo,porta'''
            portas_df.append(pd.read_sql_query(sql,db,params=(inicio,fim,proto,*lista)))
    p=pd.concat(portas_df,ignore_index=True) if portas_df else pd.DataFrame(columns=['regiao','data_utc','protocolo','porta','pacotes'])
    return a,b,p


def construir_series(traf,sens,pac_portas,inicio,fim,pares):
    chaves=['regiao','data_utc']
    if traf.duplicated(chaves).any() or sens.duplicated(chaves).any():
        raise ValueError('Chave regiao-dia duplicada no SQLite')
    if len(traf):
        s=traf.merge(sens[chaves],on=chaves,how='left',indicator=True)
        if (s._merge=='left_only').any():raise ValueError('Ha dia com pacotes sem sensor')
    regs=sorted(set(traf.regiao).union(sens.regiao))
    if not regs:raise ValueError('Sem regioes no banco')
    base=pd.MultiIndex.from_product([regs,pd.date_range(inicio,fim)],names=chaves).to_frame(index=False)
    for f in (traf,sens,pac_portas):
        if len(f):f['data_utc']=pd.to_datetime(f['data_utc'])
    base=base.merge(sens,on=chaves,how='left',validate='one_to_one').merge(traf,on=chaves,how='left',validate='one_to_one')
    base['observado']=(base.sensores>0)&base.sensores.notna()
    base.loc[base.observado,'pacotes']=base.loc[base.observado,'pacotes'].fillna(0)
    base.loc[~base.observado,'pacotes']=np.nan
    base['taxa']=base.pacotes/base.sensores
    d={'REGIONAL_TOTAL':base[['regiao','data_utc','taxa','pacotes','sensores','observado']].copy()}
    for proto,porta in sorted(pares):
        p=pac_portas[(pac_portas.protocolo==proto)&(pac_portas.porta==porta)]
        tmp=base[chaves+['sensores','observado']].merge(p[chaves+['pacotes']],on=chaves,how='left',validate='one_to_one')
        tmp.loc[tmp.observado,'pacotes']=tmp.loc[tmp.observado,'pacotes'].fillna(0)
        tmp.loc[~tmp.observado,'pacotes']=np.nan
        tmp['taxa']=tmp.pacotes/tmp.sensores
        d[f'{proto}/{porta}']=tmp
    return d,regs


def efeito(serie, dia, w):
    """Sem completar artificialmente cobertura ausente. Exige todos 2*w dias."""
    idx=serie.set_index('data_utc')
    antes=idx.reindex(pd.date_range(dia-pd.Timedelta(days=w),dia-pd.Timedelta(days=1)))
    depois=idx.reindex(pd.date_range(dia+pd.Timedelta(days=1),dia+pd.Timedelta(days=w)))
    taxas_a=antes.taxa.dropna();taxas_d=depois.taxa.dropna()
    n_a=len(taxas_a); n_d=len(taxas_d)
    out={'n_dias_antes':n_a,'n_dias_depois':n_d,'cobertura_antes':n_a/w,'cobertura_depois':n_d/w,
         'mediana_antes':float(taxas_a.median()) if n_a else np.nan,
         'mediana_depois':float(taxas_d.median()) if n_d else np.nan,
         'efeito_log':np.nan,'razao_medianas':np.nan,'status':'incompleto'}
    if n_a==w and n_d==w:
        out['status']='completo'
        out['efeito_log']=float(np.median(np.log1p(taxas_d))-np.median(np.log1p(taxas_a)))
        if out['mediana_antes']>0:
            out['razao_medianas']=float(out['mediana_depois']/out['mediana_antes'])
    return out


def efeitos_precomputados(serie, w):
    """Mesmo estimador de efeito(), calculado vetorialmente para todos os dias.

    Reutilizar os historicos evita executar milhares de janelas Python/SQL.
    """
    s=serie.set_index('data_utc').sort_index().taxa.astype(float)
    anteriores=s.shift(1)
    posteriores=s.shift(-1).iloc[::-1]
    nantes=anteriores.rolling(w,min_periods=1).count()
    ndepois=posteriores.rolling(w,min_periods=1).count().iloc[::-1]
    ma=anteriores.rolling(w,min_periods=1).median()
    md=posteriores.rolling(w,min_periods=1).median().iloc[::-1]
    l=np.log1p(s)
    loga=l.shift(1).rolling(w,min_periods=w).median()
    logd=l.shift(-1).iloc[::-1].rolling(w,min_periods=w).median().iloc[::-1]
    out={}
    for dt in s.index:
        aa=int(nantes.loc[dt]);bb=int(ndepois.loc[dt]);ok=(aa==w and bb==w)
        va=float(ma.loc[dt]) if aa else np.nan
        vb=float(md.loc[dt]) if bb else np.nan
        out[dt]=dict(n_dias_antes=aa,n_dias_depois=bb,cobertura_antes=aa/w,cobertura_depois=bb/w,
          mediana_antes=va,mediana_depois=vb,
          efeito_log=float(logd.loc[dt]-loga.loc[dt]) if ok else np.nan,
          razao_medianas=vb/va if ok and va>0 else np.nan,
          status='completo' if ok else 'incompleto')
    return out

def controles(serie,dia,w,ini,fim,ref_eventos,precalculadas=None):
    """Controles em mesmo dia da semana fora da janela do evento, em TODA a coleta.
    Registra também quais janelas ficam inteiramente fora das janelas do catálogo.
    """
    rows=[]
    concorrentes = [ref for ref in ref_eventos if ref != dia]
    for dt in pd.date_range(ini+pd.Timedelta(days=w),fim-pd.Timedelta(days=w),freq='D'):
        if dt.dayofweek!=dia.dayofweek or abs((dt-dia).days)<=2*w:continue
        m=precalculadas.get(dt) if precalculadas is not None else efeito(serie,dt,w)
        if m is None or m['status']!='completo':continue
        distancias = [abs((dt-ref).days) for ref in concorrentes]
        concorrente = any(distancia <= w for distancia in distancias)
        sem_sobreposicao = all(distancia > 2*w for distancia in distancias)
        rows.append({'data_controle':dt.strftime('%Y-%m-%d'),'efeito_log_controle':m['efeito_log'],
                     'distancia_dias':int(abs((dt-dia).days)),
                     'outro_evento_proximo':concorrente,
                     'controle_sem_sobreposicao_eventos':sem_sobreposicao})
    # A ordem cronológica maximiza o número de intervalos disjuntos de igual duração.
    ultimo = ultimo_sem_sobreposicao = None
    for x in rows:
        dt = pd.Timestamp(x['data_controle'])
        disjunto = ultimo is None or (dt-ultimo).days > 2*w
        x['controle_bloco_nao_sobreposto'] = disjunto
        if disjunto:
            ultimo = dt
        disjunto_sem_sobreposicao = x['controle_sem_sobreposicao_eventos'] and (
            ultimo_sem_sobreposicao is None or (dt-ultimo_sem_sobreposicao).days > 2*w
        )
        x['controle_bloco_disjunto_sem_sobreposicao_eventos'] = disjunto_sem_sobreposicao
        if disjunto_sem_sobreposicao:
            ultimo_sem_sobreposicao = dt
    return rows


def ler_if(raiz:Path|None, regional_legado:Path|None=None):
    out={}
    if regional_legado is not None:
        if not regional_legado.is_file():raise FileNotFoundError(regional_legado)
        d=pd.read_csv(regional_legado,encoding='utf-8-sig',low_memory=False)
        d=d.rename(columns={'dia_utc':'data_utc','score_anomalia':'pontuacao_anomalia',
                            'sinalizado_iforest':'anomalia_iforest'})
        if not {'regiao','data_utc','pontuacao_anomalia'}.issubset(d.columns):
            raise ValueError('CSV regional IF sem colunas de data, regiao ou pontuacao')
        d['data_utc']=pd.to_datetime(d.data_utc)
        if 'anomalia_iforest' in d:
            d['anomalia_iforest']=d.anomalia_iforest.astype(str).str.lower().eq('true')
        out['REGIONAL_TOTAL']=d
    if raiz is None:return out
    for scope,nivel in [('REGIONAL_TOTAL','regional'),('PORTA','servicos')]:
        path=raiz/nivel/'modelo'/'pontuacoes.csv'
        if not path.is_file():continue
        if scope=='REGIONAL_TOTAL' and regional_legado is not None:continue
        d=pd.read_csv(path,encoding='utf-8-sig',low_memory=False)
        if not {'regiao','data_utc','pontuacao_anomalia'}.issubset(d.columns):continue
        d['data_utc']=pd.to_datetime(d.data_utc)
        if 'anomalia_iforest' in d:d['anomalia_iforest']=d.anomalia_iforest.astype(str).str.lower().eq('true')
        if 'protocolo' in d:d['protocolo']=d.protocolo.astype(str).str.upper()
        out[scope]=d
    return out


def avaliar_if(cache,reg,scope,dia,w):
    tipo='REGIONAL_TOTAL' if scope=='REGIONAL_TOTAL' else 'PORTA'
    df=cache.get(tipo)
    vazio={'if_disponivel':False,'if_n_antes':0,'if_n_depois':0,
           'if_score_mediano_antes':np.nan,'if_score_mediano_depois':np.nan,
           'if_delta_score_mediano':np.nan,'if_anomalias_antes':np.nan,'if_anomalias_depois':np.nan,
           'if_particoes_posteriores':''}
    if df is None:return vazio
    d=df[df.regiao==reg]
    if tipo=='PORTA':
        proto,port=scope.split('/')
        if not {'protocolo','porta'}.issubset(d.columns):return vazio
        d=d[(d.protocolo==proto)&(pd.to_numeric(d.porta,errors='coerce')==int(port))]
    a=d[d.data_utc.between(dia-pd.Timedelta(days=w),dia-pd.Timedelta(days=1))]
    b=d[d.data_utc.between(dia+pd.Timedelta(days=1),dia+pd.Timedelta(days=w))]
    if a.empty and b.empty:return vazio
    ret=dict(vazio);ret['if_disponivel']=True;ret['if_n_antes']=len(a);ret['if_n_depois']=len(b)
    for nm,f in [('antes',a),('depois',b)]:
        z=pd.to_numeric(f.pontuacao_anomalia,errors='coerce').dropna()
        ret[f'if_score_mediano_{nm}']=float(z.median()) if len(z) else np.nan
        if 'anomalia_iforest' in f:ret[f'if_anomalias_{nm}']=int(f.anomalia_iforest.sum())
    if pd.notna(ret['if_score_mediano_antes']) and pd.notna(ret['if_score_mediano_depois']):
        ret['if_delta_score_mediano']=ret['if_score_mediano_depois']-ret['if_score_mediano_antes']
    if 'particao' in b:ret['if_particoes_posteriores']=';'.join(sorted(set(b.particao.astype(str))))
    return ret


def analisar(dados,regioes,ev,hip,portas,inicio,fim,janelas,cache):
    init=pd.Timestamp(inicio);end=pd.Timestamp(fim)
    fechas={r.evento_id:pd.Timestamp(r.data_referencia) for r in ev.itertuples(index=False)}
    regmap={k:set(g.regiao_aws) for k,g in hip.groupby('evento_id')} if len(hip) else {}
    linhas=[];ctrl=[];efeitos_cache={}
    agrupadas={(scope,rg):g.sort_values('data_utc') for scope,base in dados.items() for rg,g in base.groupby('regiao')}
    for e in ev.itertuples(index=False):
        dia=fechas[e.evento_id]
        escopos=['REGIONAL_TOTAL']+[f'{p}/{n}' for p,n in portas.get(e.evento_id,[])]
        for scope in escopos:
            for rg in regioes:
                ser=agrupadas[(scope,rg)]
                for w in janelas:
                    chave_cache=(scope,rg,w)
                    if chave_cache not in efeitos_cache:
                        efeitos_cache[chave_cache]=efeitos_precomputados(ser,w)
                    tabela=efeitos_cache[chave_cache]
                    m=tabela.get(dia,{'status':'incompleto','n_dias_antes':0,'n_dias_depois':0,
                          'cobertura_antes':0.,'cobertura_depois':0.,'mediana_antes':np.nan,
                          'mediana_depois':np.nan,'efeito_log':np.nan,'razao_medianas':np.nan})
                    cs=controles(ser,dia,w,init,end,list(fechas.values()),tabela)
                    efeitos=np.array([c['efeito_log_controle'] for c in cs],dtype=float)
                    # valor absoluto e sinal preservados; percentis exploratorios SEM p-value.
                    rank=(sum(x>=m['efeito_log'] for x in efeitos)/len(efeitos)) if len(efeitos) and m['status']=='completo' else np.nan
                    rank_abs=(sum(abs(x)>=abs(m['efeito_log']) for x in efeitos)/len(efeitos)) if len(efeitos) and m['status']=='completo' else np.nan
                    row={'evento_id':e.evento_id,'categoria':e.categoria,'data_evento':e.data_referencia,
                         'tipo_data':e.tipo_data_referencia,'data_publica':getattr(e,'data_disponibilidade_publica',''),
                         'pais_contexto':e.pais_contexto,'regiao_aws':rg,'escopo_trafego':scope,
                         'tipo_comparacao':('porta_documentada' if scope!='REGIONAL_TOTAL' else 'contexto_regional_total'),
                         'hipotese_regiao_explicitada':rg in regmap.get(e.evento_id,set()),'janela_dias':w,
                         **m,'n_controles_semanais':len(cs),'n_controles_sem_evento_conhecido':sum(not x['outro_evento_proximo'] for x in cs),
                         'n_controles_blocos_disjuntos':sum(x['controle_bloco_nao_sobreposto'] for x in cs),
                         'n_controles_sem_sobreposicao_eventos':sum(x['controle_sem_sobreposicao_eventos'] for x in cs),
                         'n_controles_blocos_disjuntos_sem_sobreposicao_eventos':sum(x['controle_bloco_disjunto_sem_sobreposicao_eventos'] for x in cs),
                         'fracao_controles_efeito_maior_igual':rank,
                         'fracao_controles_efeito_absoluto_maior_igual':rank_abs,
                         'resolucao_minima_rank_aprox':1/(len(cs)+1) if cs else np.nan,
                         **avaliar_if(cache,rg,scope,dia,w)}
                    linhas.append(row)
                    for c in cs:ctrl.append({'evento_id':e.evento_id,'regiao_aws':rg,'escopo_trafego':scope,'janela_dias':w,**c})
    return pd.DataFrame(linhas),pd.DataFrame(ctrl)


def graficos(df,saida,janela):
    if plt is None:return []
    destino=saida/'graficos';destino.mkdir(parents=True,exist_ok=True)
    created=[]
    for (eid,scope),group in df[(df.janela_dias==janela)&(df.status=='completo')].groupby(['evento_id','escopo_trafego']):
        if len(created)>=6:break
        # Seleção pela ORDEM DO DATASET, não pelo efeito observado.
        sub=group.sort_values('regiao_aws')
        fig,ax=plt.subplots(figsize=(11,5))
        ax.bar(sub.regiao_aws,sub.efeito_log)
        ax.axhline(0,linestyle='--',color='gray')
        ax.set(xlabel='Região AWS (destino do sensor)',ylabel='Δ mediana log(1+taxa)',title=f'{eid} · {scope} · ±{janela} dias')
        ax.tick_params(axis='x',rotation=85,labelsize=7);fig.tight_layout()
        file=destino/f'{eid}_{scope.replace("/","-")}.png';fig.savefig(file,dpi=140);plt.close(fig);created.append(str(file))
    return created


def resumir_suporte_controles(comparacoes, controles):
    por_janela = {}
    for w, grupo in comparacoes.groupby('janela_dias', sort=True):
        completas = grupo.loc[grupo.status == 'completo']
        com_controle = completas.n_controles_blocos_disjuntos_sem_sobreposicao_eventos > 0
        if controles.empty:
            n_linhas = n_datas = 0
        else:
            elegiveis = controles.loc[
                (controles.janela_dias == w) & controles.controle_sem_sobreposicao_eventos
            ]
            n_linhas = len(elegiveis)
            n_datas = elegiveis.data_controle.nunique()
        por_janela[str(w)] = {
            'comparacoes_completas': len(completas),
            'comparacoes_completas_com_controle_disjunto_sem_sobreposicao_eventos': int(com_controle.sum()),
            'linhas_controle_sem_sobreposicao_eventos': n_linhas,
            'datas_controle_distintas_sem_sobreposicao_eventos': int(n_datas),
        }
    return por_janela


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--eventos',type=Path,default=Path('./dados_externos/dataset_b_v02'))
    p.add_argument('--banco',type=Path,default=Path('./outputs/analise_regional/regional.sqlite'))
    p.add_argument('--exp4',type=Path,default=None,help='outputs/experimento_04/completo, opcional')
    p.add_argument('--scores-regional',type=Path,default=None,
          help='CSV de scores do Experimento 1 regional, opcional (pontuacoes_regiao_dia.csv)')
    p.add_argument('--saida',type=Path,default=Path('./outputs/integracao_eventos/experimento_regional_02'))
    p.add_argument('--inicio',default='2023-10-01');p.add_argument('--fim',default='2024-03-04')
    p.add_argument('--janelas',default='3,7,14');p.add_argument('--janela-principal',type=int,default=7)
    a=p.parse_args()
    windows=sorted(set(int(x.strip()) for x in a.janelas.split(',') if x.strip()))
    if not windows or any(w<1 or w>30 for w in windows):p.error('janelas devem estar entre 1 e 30')
    if a.janela_principal not in windows:p.error('janela principal deve constar das janelas')
    ev,ind,hip,ports=ler_eventos(a.eventos)
    allports={pair for v in ports.values() for pair in v}
    traf,sens,pacport=ler_banco(a.banco,a.inicio,a.fim,allports)
    d,regs=construir_series(traf,sens,pacport,a.inicio,a.fim,allports)
    cache=ler_if(a.exp4,a.scores_regional)
    resultado,controls=analisar(d,regs,ev,hip,ports,a.inicio,a.fim,windows,cache)
    a.saida.mkdir(parents=True,exist_ok=True)
    resultado.to_csv(a.saida/'comparacoes_regionais.csv',index=False,encoding='utf-8-sig')
    controls.to_csv(a.saida/'controles_regionais.csv',index=False,encoding='utf-8-sig')
    principal=resultado[resultado.janela_dias==a.janela_principal].copy()
    # Nunca selecionar só regiões com efeito alto: preserva todas as linhas na saída.
    principal.to_csv(a.saida/'comparacoes_janela_principal.csv',index=False,encoding='utf-8-sig')
    res=[]
    for (eid,esc),group in principal.groupby(['evento_id','escopo_trafego'],sort=False):
        completo=group[group.status=='completo']
        res.append({'evento_id':eid,'escopo_trafego':esc,'regioes_completas':len(completo),
                    'regioes_com_aumento':int((completo.efeito_log>0).sum()),
                    'regioes_com_queda':int((completo.efeito_log<0).sum()),
                    'mediana_dos_efeitos_regionais':float(completo.efeito_log.median()) if len(completo) else np.nan,
                    'regioes_com_if_disponivel':int(completo.if_disponivel.sum()),
                    'regioes_com_controle_disjunto':int((completo.n_controles_blocos_disjuntos>0).sum()),
                    'regioes_com_controle_disjunto_sem_sobreposicao_eventos':int(
                        (completo.n_controles_blocos_disjuntos_sem_sobreposicao_eventos>0).sum())})
    pd.DataFrame(res).to_csv(a.saida/'resumo_eventos_por_regiao.csv',index=False,encoding='utf-8-sig')
    imagens=graficos(resultado,a.saida,a.janela_principal)
    meta={'eventos':len(ev),'fontes_dataset_b':int(len(pd.read_csv(a.eventos/'fontes.csv'))),
          'regioes':len(regs),'regiao_dia_esperados':len(regs)*len(pd.date_range(a.inicio,a.fim)),
          'regiao_dia_com_sensor':int(d['REGIONAL_TOTAL'].observado.sum()),
          'eventos_com_porta':len(ports),'janelas':windows,'linhas_comparacao':len(resultado),
          'linhas_controle':len(controls),'comparacoes_completas':int((resultado.status=='completo').sum()),
          'comparacoes_janela_principal_completas':int((principal.status=='completo').sum()),
          'suporte_controles_por_janela':resumir_suporte_controles(resultado,controls),
          'scores_if_regionais_disponiveis':bool('REGIONAL_TOTAL' in cache),
          'scores_if_servicos_disponiveis':bool('PORTA' in cache),'graficos':len(imagens),
          'metricas':{'efeito':'mediana(log1p(taxa)) pos - pre','controle':'mesmo dia da semana, sem sobrepor a janela do evento; marca outros eventos',
                      'controle_sem_sobreposicao_eventos':'janelas fechadas de raio w; distancia de cada data de referencia do catalogo > 2w',
                      'unidade':'pacotes por sensor identificado/dia; nao normalizado por hora efetiva'},
          'avisos':['Fração de controles é descritiva, não p-valor.',
                    'Janelas parcialmente cobertas permanecem incompletas.',
                    'Evento em outro país não implica origem do tráfego na região AWS do país.',
                    'Eventos de 2023-10 a 2023-11 podem estar no período de treino do IF; não são validação independente.',
                    'Sem arquivo pontuacoes.csv completo, scores do IF ficam ausentes; não são zero.',
                    'Múltiplas regiões/datas/eventos criam comparações dependentes.']}
    (a.saida/'resumo_regional.json').write_text(json.dumps(meta,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps(meta,ensure_ascii=False,indent=2));print('Arquivos em:',a.saida)

if __name__=='__main__':main()
