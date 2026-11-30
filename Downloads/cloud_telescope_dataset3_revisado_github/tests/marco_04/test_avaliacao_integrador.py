"""Testa o integrador com dias UTC e contrastes de valor conhecido."""

import json

import numpy as np
import pandas as pd
import pytest

from cloud_telescope.estudo_regional.avaliacao_integrador import avaliar_integrador
from cloud_telescope.estudo_regional.sintese_integrador import sintetizar


def _insumos():
    dias = pd.date_range('2023-12-01', '2024-02-29', name='data_utc')
    centro = pd.Timestamp('2024-01-11')
    p = pd.DataFrame({'data_utc': dias, 'regiao': 'regiao-teste', 'escopo': 'TOTAL', 'sensores': 2.0,
                      'pacotes': 2.0, 'sinalizado_p05': False, 'anomalia_nb2': False, 'mu_nb2': 2.,
                      'escore_anomalia': .4, 'residuo_pearson_nb2': 0., 'residuo_log_nb': 0.})
    p.loc[p.data_utc.gt(centro) & p.data_utc.le(centro + pd.Timedelta(days=7)), 'pacotes'] = 6.0
    p.loc[p.data_utc.eq(centro), 'pacotes'] = 100.0
    p['log_taxa'] = np.log1p(p.pacotes / p.sensores)
    e = pd.DataFrame([{'evento_id': 'e1', 'servicos_documentados': '[]', 'servicos_proxy_json': '[]',
                      'protocolos_transporte_documentados_json': '[]', 'alcance_documental': 'nacional',
                      'escopo_documentado': None, 'direcao': 'alta'}])
    a = pd.DataFrame([{'evento_id': 'e1', 'data_ancora_utc': centro, 'ancora_principal': True,
                       'tipo_ancora': 'principal', 'natureza_ancora': 'ocorrencia'}])
    cfg = {'janelas': [3, 7, 14], 'raio_controles': 42, 'minimo_centros_descritivo': 2,
           'minimo_centros_contraste': 4, 'semente': 4219, 'bloco_reamostragem_dias': 3, 'replicas': 30}
    return p, e, a, cfg


def test_delta_exclui_dia_zero_e_preserva_numeradores_exposicao_e_controles():
    p, e, a, cfg = _insumos()
    t, u = avaliar_integrador(p, e, a, cfg)
    r = t.loc[t.janela_dias.eq(7)].iloc[0]
    assert r.efeito_taxa_log == pytest.approx(np.log(2))
    assert (r.pacotes_pre, r.pacotes_pos, r.sensores_dia_pre, r.sensores_dia_pos) == (14, 42, 14, 14)
    assert r.pacotes_dia_evento == 100
    assert r.direcao_documental == 'bilateral'
    assert u.loc[u.janela_dias.eq(7), 'deslocamento_dias'].abs().gt(14).all()
    assert u.loc[u.janela_dias.eq(7), 'deslocamento_dias'].mod(7).eq(0).all()
    assert not u.duplicated(['avaliacao_id', 'data_controle']).any()


def test_cobertura_ausente_interrompe_contraste_sem_transformar_zero_em_lacuna():
    p, e, a, cfg = _insumos()
    m = p.data_utc.eq('2024-01-12')
    p.loc[m, 'pacotes'] = 0
    p.loc[m, 'log_taxa'] = 0
    t, _ = avaliar_integrador(p, e, a, cfg)
    assert t.janela_trafego_completa.all()
    p.loc[m, ['sensores', 'pacotes', 'log_taxa']] = np.nan
    t, _ = avaliar_integrador(p, e, a, cfg)
    assert t.efeito_taxa_log.isna().all()
    assert not t.janela_trafego_completa.any()


def test_documentacao_de_porta_somente_na_derivacao_de_escopo():
    p, e, a, cfg = _insumos()
    p = pd.concat([p, p.assign(escopo='TCP/23')], ignore_index=True)
    e['servicos_documentados'] = json.dumps(['TCP/23'])
    e['protocolos_transporte_documentados_json'] = json.dumps(['TCP'])
    e['escopo_documentado'] = 'TCP/23'
    t, _ = avaliar_integrador(p, e, a, cfg)
    assert set(t.loc[t.escopo.eq('TOTAL'), 'compatibilidade_tecnica']) == {'contexto_temporal'}
    assert set(t.loc[t.escopo.eq('TCP/23'), 'direcao_documental']) == {'alta'}


def test_mesma_entrada_dois_destinos_sinteticos_mesmas_decisoes():
    p, e, a, cfg = _insumos()
    matriz, taxas = [], []
    for regiao in ('desenvolvimento-sintetico', 'transferencia-sintetica'):
        medidas, controles = avaliar_integrador(p.assign(regiao=regiao), e, a, cfg)
        medidas['n_episodios_if'] = 0
        _, _, m, t = sintetizar(medidas, controles, cfg)
        matriz.append(m.drop(columns=['regiao', 'avaliacao_id']))
        taxas.append(t.drop(columns='regiao'))
    pd.testing.assert_frame_equal(*matriz)
    pd.testing.assert_frame_equal(*taxas)
