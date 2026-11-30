import json
from pathlib import Path

import pandas as pd
import pytest

from cloud_telescope.estudo_regional import fontes_integrador as f


def _catalogo():
    ep = pd.DataFrame([
        ('longa','ap-northeast-3','TCP','2024-01-01','2024-01-05',2,'v1','b1','aumento',5,0.8),
        ('outra','ap-northeast-3','UDP','2024-01-02','2024-01-02',1,'v2','b1','reducao',1,0.3),
    ],columns=['episodio_id','regiao','escopo','inicio_utc','fim_utc','dias_sinalizados','versao_detector','bloco_id',
               'direcao_taxa','duracao_calendario_dias','escore_if_maximo'])
    dias = pd.DataFrame([
        ('longa','ap-northeast-3','2024-01-01','TCP',True,0.8,0.01,'v1','b1'),
        ('longa','ap-northeast-3','2024-01-05','TCP',True,0.7,0.02,'v1','b1'),
        ('outra','ap-northeast-3','2024-01-02','UDP',True,0.3,0.03,'v2','b1'),
    ],columns=['episodio_id',*f.CHAVE,'sinalizado_p05','escore_anomalia','probabilidade_cauda','versao_modelo','bloco_id'])
    return ep,dias


def test_reconcilia_todos_os_dias_nativos_com_p05_e_ajuste():
    ep,d = _catalogo()
    op = d.drop(columns='episodio_id')
    base = f._comprovar_dias(ep,d[['episodio_id',*f.CHAVE]],op)
    assert base.sinalizado_p05.all()
    assert base.versao_modelo.to_list() == ['v1','v1','v2']
    sem_um = op.copy()
    sem_um.loc[0,'sinalizado_p05'] = False
    with pytest.raises(ValueError,match='P05'):
        f._comprovar_dias(ep,d[['episodio_id',*f.CHAVE]],sem_um)
    outro_bloco = op.copy()
    outro_bloco.loc[0,'bloco_id'] = 'b0'
    with pytest.raises(ValueError,match='bloco'):
        f._comprovar_dias(ep,d[['episodio_id',*f.CHAVE]],outro_bloco)


def test_vinculo_usa_intervalo_fechado_e_preserva_dias_nativos():
    ep,d = _catalogo()
    aval = pd.DataFrame([
        ('a','evento-1','ap-northeast-3','TCP','2024-01-03','1'),
        ('b','evento-2','ap-northeast-3','TCP','2024-01-03',2),
        ('c','evento-3','ap-northeast-3','TCP','2024-01-07',2),
        ('d','evento-4','ap-northeast-3','TCP','2024-01-07',1),
        ('e','evento-5','ap-northeast-3','TCP','2023-12-31T23:00:00-03:00',0),
    ],columns=f.AVALIACAO)
    v = f.vincular_episodios(aval,ep,d).set_index('avaliacao_id')
    assert set(v.index) == {'a','b','c','e'}
    assert v.at['a','evento_durante_episodio'] and v.at['a','episodio_ja_em_curso_na_ancora']
    assert not v.at['a','evento_no_dia_sinalizado']
    assert v.at['a','distancia_inicio_dias'] == -2
    assert v.at['a','distancia_intervalo_dias'] == 0
    assert v.at['a','distancia_minima_dia_sinalizado_dias'] == 2
    assert v.at['a','distancia_dia_sinalizado_mais_proximo_assinada_dias'] == -2
    assert v.at['a','n_dias_sinalizados_na_janela'] == 0
    assert json.loads(v.at['b','datas_sinalizadas_na_janela_json']) == ['2024-01-01','2024-01-05']
    assert v.at['b','escore_if_maximo_na_janela'] == 0.8
    assert v.at['c','distancia_inicio_dias'] == -6 and v.at['c','distancia_intervalo_dias'] == 2
    assert v.at['e','evento_no_dia_sinalizado'] and not v.at['e','episodio_ja_em_curso_na_ancora']


def test_escopos_usam_somente_metadados_das_fontes(monkeypatch):
    projecoes = []
    def adm(arquivo, **kwargs):
        projecoes.append(kwargs['usecols'])
        porta = 'TCP/80' if arquivo.name=='pontuacoes_operacionais.csv' else 'UDP/53'
        return pd.DataFrame({'regiao':['ap-northeast-3','outro'],'escopo':[porta,'UDP/1']})
    monkeypatch.setattr(f.pd,'read_csv',adm)
    assert f._escopos_publicados(Path('.'),'ap-northeast-3') == ['TOTAL','TCP','UDP','ICMP','TCP/80','UDP/53']
    assert projecoes == [['regiao','escopo'],['regiao','escopo']]

