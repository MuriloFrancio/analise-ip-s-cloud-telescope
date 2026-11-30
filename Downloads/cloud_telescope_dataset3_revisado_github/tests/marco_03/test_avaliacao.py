"""Invariantes da comparação sem rótulo e das janelas de cobertura."""

import numpy as np
import pandas as pd
import pytest

from cloud_telescope.associacoes.avaliacao import (
    avaliar_taxa_ancora, buscar_controles, classificar_dias, quadros, sintetizar_taxas,
)


def test_controles_preservam_dia_da_semana_excluem_proprias_e_contam_concorrentes():
    datas=pd.date_range('2024-01-01','2024-03-31')
    data=pd.Timestamp('2024-02-07')
    refs=pd.DataFrame({'evento_id':['a','b','c'],
                       'data_ancora':pd.to_datetime(['2024-02-14','2024-02-08','2024-02-08'])})
    t,ids=buscar_controles(datas,data,3,refs,'a',42)
    assert ids==['b','c']
    assert t.data_controle.dt.dayofweek.eq(data.dayofweek).all()
    assert t.deslocamento_dias.abs().gt(6).all()
    assert t.data_controle.sub(refs.iloc[0].data_ancora).dt.days.abs().gt(6).all()
    assert t.mesma_carga.eq(t.n_concorrentes_controle.eq(2)).all()


def test_efeito_exclui_dia_zero_e_preserva_zero_observado_contra_lacuna():
    d=pd.date_range('2024-01-01',periods=9)
    p=pd.DataFrame({'regiao':'r','escopo':'TOTAL','data_utc':d,
        'log_taxa':np.log1p([1,0,2,99,10,12,15,14,20]),'residuo_log_nb':1.0,'sinalizado_p05':False})
    p['sinalizado_p05']=p.sinalizado_p05.astype('boolean')
    p.loc[3,'sinalizado_p05']=True
    x,_,q=quadros(p,[3])
    c=('r','TOTAL')
    assert q[3]['efeito'].loc[d[3],c]==pytest.approx(np.log1p(12)-np.log1p(1))
    assert q[3]['n_pre'].loc[d[3],c]==3
    assert q[3]['com_alerta'].loc[d[3],c]
    p.loc[1,['log_taxa','sinalizado_p05']]=[np.nan,None]
    x,_,q=quadros(p,[3])
    assert pd.isna(q[3]['efeito'].loc[d[3],c])
    assert q[3]['n_pre'].loc[d[3],c]==2
    assert not q[3]['completo'].loc[d[3],c]


def test_ausencia_de_detectores_nao_se_converte_em_alerta_negativo():
    i=pd.Series([True,True,False,False,None,False,None],dtype='boolean')
    n=pd.Series([True,False,True,False,True,None,None],dtype='boolean')
    assert classificar_dias(i,n).tolist()==['ambos','so_if','so_nb2','nenhum',
        'somente_nb2_disponivel','somente_if_disponivel','sem_decisao']


def test_coorte_pareada_conserva_denominadores_e_nao_da_p():
    d=pd.date_range('2024-01-01',periods=45)
    p=pd.DataFrame({'regiao':'r','escopo':'TOTAL','data_utc':d,
        'log_taxa':1.0,'residuo_log_nb':0.0,'sinalizado_p05':False})
    p['sinalizado_p05']=p.sinalizado_p05.astype('boolean')
    p.loc[14,'sinalizado_p05']=True
    p.loc[39,'sinalizado_p05']=None
    _,_,q=quadros(p,[3])
    a=d[14]
    controles=pd.DataFrame({'data_controle':[d[21],d[28],d[42]],'deslocamento_dias':[7,14,28],
        'n_concorrentes_controle':0,'calendario':True,'mesmo_mes':True,'mesma_carga':True,'estrito':True})
    ch={'evento_id':'e','data_ancora':a,'tipo_data_ancora':'referencia'}
    mapa={'temporal_total':{'TOTAL'},'servico_documentado':{'UDP/65534'}}
    obs,pl=avaliar_taxa_ancora(ch,a,3,mapa,q[3],controles,True)
    assert obs[0]['corresponde_if'] is True
    assert obs[1]['estado']=='escopo_sem_cobertura_if'
    assert obs[1]['corresponde_if'] is None
    r,ds=sintetizar_taxas(pd.DataFrame(obs),pd.DataFrame(pl),2)
    t=r.loc[r.familia.eq('temporal_total')&r.controle.eq('calendario')].iloc[0]
    assert t.n_eventos_coorte_pareada==t.n_eventos_elegiveis==1
    assert t.n_centros_distintos==2 and t.excesso==1.0
    assert pd.isna(t.p_empirico)
    assert len(ds)==2
