"""Testes de causalidade dos atributos e da intervenção sintética."""

import numpy as np
import pandas as pd
import pytest

from cloud_telescope.deteccao.atributos import preparar_atributos
from cloud_telescope.deteccao.validacao import alterar_serie, comparar_sinteticos_pareados, intervalo_media_blocos
from cloud_telescope.deteccao.treinar import construir_blocos, conferir_cortes

JANELAS={'curta':7,'curta_min':5,'longa':15,'longa_min':10}


def painel():
    dias=pd.date_range('2023-10-01',periods=24)
    n=len(dias)
    trecho=pd.DataFrame({
        'regiao':'duplicavel','escopo':'TOTAL','data_utc':dias,'cobertura':'observada',
        'pacotes':100,'sensores':2,'pacotes_total':100,'pacotes_tcp':60,'pacotes_udp':20,
        'pacotes_icmp':15,'pacotes_outros':5,'hhi_tcp':.5,'hhi_udp':.45,
        'participacao_top_porta_tcp':.5,'participacao_top_porta_udp':.5,
        'ips_distintos':np.arange(n)+10,
    })
    return trecho


def test_historicos_precedem_dia_e_futuro_nao_altera_atributos():
    p=painel()
    ref=preparar_atributos(p,JANELAS)
    p.loc[19,'pacotes']=200
    mod=preparar_atributos(p,JANELAS)
    pd.testing.assert_frame_equal(ref.loc[:18],mod.loc[:18])
    assert mod.loc[19,'mediana_taxa_15']==50
    assert mod.loc[19,'desvio_log15']==np.log1p(100)-np.log1p(50)
    assert mod.loc[19,'dispersao_log_7']==0
    assert mod.loc[20,'dispersao_log_7']>0


def test_zero_e_ausencia_na_grade_sao_distintos():
    p=painel()
    p.loc[14,['pacotes','sensores']]=np.nan
    p.loc[14,'cobertura']='sem_registro'
    p.loc[16,'pacotes']=0
    x=preparar_atributos(p,JANELAS)
    assert pd.isna(x.loc[14,'log_taxa'])
    assert pd.isna(x.loc[15,'delta_log_dia'])
    assert x.loc[16,'log_taxa']==0
    assert x.loc[16,'mediana_taxa_15']==50
    with pytest.raises(ValueError,match='grade diária'):
        preparar_atributos(p.drop(14),JANELAS)


def test_sintetico_preserva_original_sensores_e_total_composicao():
    p=painel()
    datas=[p.data_utc.iloc[18]]
    c=alterar_serie(p,datas,'composicao',.2)
    assert c.loc[18,'pacotes']==100
    assert c.loc[18,'pacotes_tcp']==40
    assert c.loc[18,'pacotes_udp']==40
    h=alterar_serie(p,datas,'concentracao',.25)
    assert h.loc[18,'participacao_top_porta_tcp']==.75
    assert h.loc[18,'hhi_tcp']==pytest.approx(.625)
    v=alterar_serie(p,datas,'aumento',np.log(2))
    assert v.loc[18,'pacotes']==200
    assert v.loc[18,'sensores']==2
    assert p.loc[18,'pacotes']==100 and p.loc[18,'pacotes_tcp']==60


def test_intervalos_sao_por_calendario_e_dias_curto_sem_suporte():
    datas=pd.Series(pd.date_range('2024-02-01',periods=14))
    repetidas=pd.concat([datas,datas],ignore_index=True)
    valores=pd.Series([1.]*14+[3.]*14)
    assert intervalo_media_blocos(repetidas,valores,7,20,42)==(2.,2.,2)
    a,b,n=intervalo_media_blocos(datas[:3],valores[:3],7,20,42)
    assert pd.isna(a) and pd.isna(b) and n==0


def test_comparacao_sintetica_pareia_casos_completos_e_desconta_alerta_original():
    dados = pd.DataFrame([
        ('ref','a',2,'2024-02-01',False,True),
        ('ref','a',2,'2024-02-02',False,False),
        ('alt','a',2,'2024-02-01',True,True),
        ('alt','a',2,'2024-02-02',False,False),
        ('ref','b',2,'2024-02-01',False,True),
        ('ref','b',2,'2024-02-02',False,True),
        ('alt','b',2,'2024-02-01',False,False),
    ],columns=['configuracao_id','caso_id','duracao_dias','data_utc','alerta_original','alerta_injetado'])
    dados=dados.assign(periodo='retrospectivo',tipo='persistencia',quantil_magnitude=.75,inicio_utc='2024-02-01')
    tab=comparar_sinteticos_pareados(dados,'ref',{'bootstrap_dias':[3],'bootstrap_replicas':9})
    alt=tab.loc[tab.configuracao_id.eq('alt')].iloc[0]
    assert alt.n_casos_pareados==1
    assert alt.recuperacao_injetado==alt.recuperacao_injetado_ref==1
    assert alt.diferenca_ganho_media_por_data==-1


def test_blocos_ficam_dentro_do_periodo_e_cortes_invalidos_sao_rejeitados():
    b=construir_blocos({
        'periodos':[{'periodo':'r','inicio_utc':'2024-02-01','fim_utc':'2024-02-29'}],
        'dias_bloco':14,
    })
    assert b[-1]['inicio_utc']==b[-1]['fim_utc']=='2024-02-29'
    ajuste=pd.DataFrame({
        'estado_ajuste':['ajustado'],'data_max_treino_utc':['2024-01-16'],
        'data_min_calibracao_utc':['2024-01-17'],'data_max_calibracao_utc':['2024-01-31'],
        'inicio_bloco_utc':['2024-02-01'],'gap_dias':[0],
    })
    assert conferir_cortes(ajuste).corte_temporal_ok.all()
    with pytest.raises(RuntimeError):
        conferir_cortes(ajuste.assign(gap_dias=2))
