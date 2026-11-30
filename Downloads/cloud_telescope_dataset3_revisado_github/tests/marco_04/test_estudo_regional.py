import json

import numpy as np
import pandas as pd
import pytest

from cloud_telescope.estudo_regional.avaliacao import EXTRAS, avaliar_regioes


def _cenario():
    datas=pd.date_range('2023-10-01',periods=91)
    fonte=pd.DataFrame([
        (r,d,s) for r in ('regiao-a','regiao-b') for d in datas for s in ('TOTAL','TCP','UDP','ICMP','TCP/19999')
    ],columns=['regiao','data_utc','escopo'])
    fonte['sensores']=2.
    fonte['log_taxa']=np.log1p(3.)
    fonte['residuo_log_nb']=0.
    fonte['sinalizado_p05']=pd.Series(False,index=fonte.index,dtype='boolean')
    fonte['anomalia_nb2']=pd.Series(False,index=fonte.index,dtype='boolean')
    fonte['escore_anomalia']=.2
    fonte['residuo_pearson_nb2']=.4
    for c in EXTRAS:
        fonte[c]=0.
    d=pd.Timestamp('2023-11-20')
    v=fonte.regiao.eq('regiao-a')&fonte.escopo.eq('TOTAL')
    fonte.loc[v&fonte.data_utc.between(d+pd.Timedelta(days=1),d+pd.Timedelta(days=3)),'log_taxa']=np.log1p(9.)
    fonte.loc[v&fonte.data_utc.eq(d-pd.Timedelta(days=1)),'log_taxa']=0.
    fonte.loc[v&fonte.data_utc.eq(d),'sinalizado_p05']=True
    porta=fonte.escopo.eq('TCP/19999')
    fonte.loc[porta,'sinalizado_p05']=pd.NA
    fonte.loc[fonte.data_utc.lt('2023-10-20'),'sinalizado_p05']=pd.NA
    b=fonte.regiao.eq('regiao-b')&fonte.data_utc.eq(d)
    fonte.loc[b,['sensores','log_taxa']]=np.nan
    fonte.loc[b,['sinalizado_p05','anomalia_nb2']]=pd.NA
    ev=pd.DataFrame([
        ('doc-1','referencia','incidente','BR',[],['TCP/19999']),
        ('doc-2','divulgacao','contexto','',[],[]),
    ],columns=['evento_id','tipo_data_referencia','categoria','pais_contexto',
               'protocolos_transporte_documentados_json','servicos_documentados'])
    for c in ['protocolos_transporte_documentados_json','servicos_documentados']:
        ev[c]=ev[c].map(json.dumps)
    ev=ev.assign(hipoteses_regionais_json='[]',n_fontes='1',n_indicadores='0',documentacao_temporal_insuficiente='False')
    ancora=pd.DataFrame([
        ('doc-1',d,'referencia','referencia',True),
        ('doc-2',pd.Timestamp('2023-10-10'),'referencia','referencia|divulgacao',True),
    ],columns=['evento_id','data_ancora','tipo_data_ancora','tipos_data_ancora','ancora_referencia'])
    episodios=pd.DataFrame([('ep-a','regiao-a','TOTAL','2023-11-20','2023-11-20',1)],
                           columns=['episodio_id','regiao','escopo','inicio_utc','fim_utc','duracao_calendario_dias'])
    cfg={'janelas':[3,7,14],'raio_controles':42,'minimo_centros_contraste':4,'minimo_centros_descritivo':2,
         'bloco_reamostragem_dias':3,'replicas':40,'semente':4219,'inicio_if':'2023-10-20','fim_if':'2023-12-30'}
    return fonte,ev,ancora,episodios,cfg


def test_faltas_e_escopos_sao_conservados_em_cada_regiao():
    p,e,a,ep,cfg=_cenario()
    t,c,v=avaliar_regioes(p,e,a,ep,['regiao-a','regiao-b'],cfg)
    b=t.query("evento_id == 'doc-1' and escopo == 'TOTAL' and janela_dias == 3").set_index('regiao')
    assert b.loc['regiao-a','efeito_taxa_log']==pytest.approx(np.log1p(9)-np.log1p(3))
    assert b.loc['regiao-a','sinal_if_janela']
    assert b.loc['regiao-a','compatibilidade_geografica']=='contexto_sem_vinculo_origem_destino'
    assert b.loc['regiao-a','evento_durante_episodio']
    assert pd.isna(b.loc['regiao-b','sinal_if_janela'])
    assert pd.isna(b.loc['regiao-b','efeito_taxa_log'])
    assert t.query("evento_id == 'doc-2'").sinal_if_janela.isna().all()
    assert t.loc[t.escopo.eq('TCP/19999'),'compatibilidade_tecnica'].eq('porta_exata_documentada').all()
    assert t.loc[t.escopo.eq('TCP/19999'),'sinal_if_janela'].isna().all()
    assert (c.deslocamento_dias.abs()>2*c.janela_dias).all()
    assert len(v)==3 and set(v.episodio_id)=={'ep-a'}


def test_transferencia_preserva_calculo_e_reprodutibilidade_do_piloto():
    p,e,a,ep,cfg=_cenario()
    t,ctrl,v=avaliar_regioes(p,e,a,ep,['regiao-a'],cfg)
    junto,contr,jv=avaliar_regioes(p,e,a,ep,['regiao-a','regiao-b'],cfg)
    r,rc,rv=avaliar_regioes(p,e,a,ep,['regiao-a'],cfg)
    pd.testing.assert_frame_equal(t,r)
    pd.testing.assert_frame_equal(ctrl,rc)
    pd.testing.assert_frame_equal(v,rv)
    pd.testing.assert_frame_equal(t,junto.loc[junto.regiao.eq('regiao-a')].reset_index(drop=True))
