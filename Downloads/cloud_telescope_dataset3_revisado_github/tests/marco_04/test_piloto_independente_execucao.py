"""Integração das fontes do piloto e separação entre detector e escopo."""

import pandas as pd
import pytest

from cloud_telescope.piloto_independente.dados import _integrar_referencias
from cloud_telescope.piloto_independente.execucao import _dias_por_detector, _documentacao_controles


def test_consulta_sqlite_preserva_zero_e_falha_se_referencia_divergir():
    extrato = pd.DataFrame({
        'regiao': ['eu-central-2', 'eu-central-2'], 'escopo': ['TCP/8443', 'TCP/8443'],
        'data_utc': pd.to_datetime(['2023-12-26', '2023-12-27']),
        'pacotes': pd.array([0, None], dtype='Int64'), 'sensores': pd.array([2, None], dtype='Int64'),
    })
    ref = extrato.copy().assign(taxa_por_sensor=[0, None], log_taxa=[0, None])
    recorte = _integrar_referencias(extrato, ref)
    assert recorte.taxa_por_sensor.iloc[0] == 0
    assert pd.isna(recorte.taxa_por_sensor.iloc[1])
    ref.loc[0, 'pacotes'] = 3
    with pytest.raises(ValueError, match='pacotes diverge'):
        _integrar_referencias(extrato, ref)


def test_episodio_tcp_nao_vira_episodio_da_porta():
    dia = pd.Timestamp('2023-12-26')
    recorte = pd.DataFrame({
        'data_utc': [dia, dia], 'escopo': ['TCP/8443', 'TCP'], 'escore_anomalia': [None, .6],
        'sinalizado_p05': pd.array([None, True], dtype='boolean'), 'fonte_nb2': ['historico', 'operacional'],
        'pacotes': [4, 8], 'pi90_nb_lo': [0, 1], 'pi90_nb_hi': [2, 5],
    })
    eps = pd.DataFrame({'inicio_utc': [dia], 'fim_utc': [dia], 'escopo': ['TCP']})
    h = {'data_referencia_utc': '2023-12-26', 'janela_primaria': 7, 'escopo': 'TCP/8443', 'protocolo': 'TCP',
         'calendario_if': {'inicio_utc': '2023-12-01', 'fim_utc': '2024-02-29'}}
    d = _dias_por_detector(recorte, eps, h)
    assert d['janela_inteira_no_calendario_if']
    assert d['dias_com_if'] == 0
    assert d['episodios_if'] is None
    assert d['episodios_if_protocolo'] == 1
    assert d['alertas_nb2_acima'] == 1


def test_documentacao_nao_inventa_escopo_a_partir_do_contexto():
    ancoras = pd.DataFrame({'evento_id': ['e1', 'e2'], 'data_ancora': ['2023-12-26'] * 2,
                            'servicos_documentados': ['["TCP/8443"]', '[]']})
    refs = _documentacao_controles(ancoras)
    assert refs.escopo.iloc[0] == 'TCP/8443'
    assert pd.isna(refs.escopo.iloc[1])
