"""Testes documentais e de calendário, sem valores de tráfego ou modelos."""

from datetime import date, timedelta

import pandas as pd
import pytest

from cloud_telescope.piloto_regional_contextual.planejamento import (
    CRITERIOS, _documental, _hipotese, _ordenar, _validar_fichas, avaliar_fichas,
)
from cloud_telescope.piloto_regional_contextual.sorteio import RAIZ, ler_json, sortear


def _evento(**alteracoes):
    return {
        'id': 'doc', 'titulo': 'Interrupção documentada', 'pais_evento': 'JP', 'pais_vitima': None,
        'ancora_utc': '2024-01-11', 'precisao_ancora': 'dia_documentado', 'natureza_ancora': 'ocorrencia',
        'escopo': 'TOTAL', 'variavel': 'taxa', 'direcao': 'bilateral', 'mecanismo': 'Interrupção de rede',
        'observabilidade': 'contextual', 'justificativa_observabilidade': 'Agregado', 'indicadores': [],
        'fontes': [{'id': 's'}], 'alternativas': [], 'limitacoes': [],
        **alteracoes,
    }


def test_sorteio_eh_permutacao_reproduzivel_da_coleta():
    a, b = sortear(RAIZ), sortear(RAIZ)
    assert a == b and a['semente'] == 20261126
    assert sorted(x['regiao_aws'] for x in a['ordem']) == a['universo_ordenado']
    assert len(a['ordem']) == 26


def test_documentacao_rejeita_intervalo_intradario_e_pais_de_ator_isolado():
    regras = ler_json(RAIZ / CRITERIOS)
    periodo = ['2023-10-01', '2024-02-29']
    assert _documental(_evento(), 'JP', periodo, regras) == []
    e = _evento(precisao_ancora='intervalo', duracao_documentada='subdiaria_sem_persistencia',
                pais_evento=None, pais_ator='JP')
    assert _documental(e, 'JP', periodo, regras) == [
        'geografia_local_insuficiente', 'ancora_diaria_insuficiente', 'mecanismo_ou_medida_insuficiente',
    ]


def test_hipotese_bilateral_de_ipv4_separa_porta_e_dia_zero():
    e = _evento(tipo_medida='presenca_ipv4_aparente', indicadores=[
        {'tipo': 'ipv4', 'papel': 'origem_aparente', 'valor': '192.0.2.1', 'fonte_id': 's'},
        {'tipo': 'porta_configuracao', 'papel': 'configuração', 'valor': 'TCP/443', 'fonte_id': 's'},
    ])
    _validar_fichas([e])
    h = _hipotese(e, 'ap-northeast-3', ler_json(RAIZ / CRITERIOS))
    assert h['medida'] == 'proporcao_de_dias_com_ipv4_pos_menos_pre'
    assert h['indicador_primario']['tipo'] == 'ipv4'
    assert h['periodo_pre_utc'] == ['2024-01-04', '2024-01-10']
    assert h['periodo_pos_utc'] == ['2024-01-12', '2024-01-18']
    assert 'abaixo de q10 ou acima de q90' in h['favoravel']
    e['indicadores'][0]['fonte_id'] = 'sem-fonte'
    with pytest.raises(ValueError, match='vínculo'):
        _validar_fichas([e])


def test_controles_unilaterais_excluem_caso_com_cobertura(monkeypatch):
    import cloud_telescope.piloto_regional_contextual.planejamento as p

    def grade(_, regiao, escopo, ancora, janelas):
        return None, pd.DataFrame([
            {'janela_dias': w, 'escopo_publicado_marco_02_series': True,
             'n_dias_disponiveis_marco_02_series': 2*w+1}
            for w in janelas
        ])

    def controles(*args, **kwargs):
        return pd.DataFrame([{'data_utc': (date(2024, 1, 11) + timedelta(days=21)).isoformat()}]), {
            'n_centros_distintos': 4, 'n_centros_antes': 0, 'n_centros_depois': 4,
            'n_janelas_disjuntas': 2, 'janela_focal_completa': True,
        }

    monkeypatch.setattr(p, 'provar_cobertura', grade)
    monkeypatch.setattr(p, 'planejar_placebos', controles)
    regras = ler_json(RAIZ / CRITERIOS)
    e = _evento()
    matriz, _, _ = avaliar_fichas([e], 'JP', 'ap-northeast-3', ['2023-10-01', '2024-02-29'], {}, {}, regras)
    assert matriz[0]['dias_disponiveis_primario'] == 15
    assert matriz[0]['motivos'] == 'controles_primarios_insuficientes_ou_unilaterais'
    assert not _ordenar([e], matriz, regras, 3)


def test_fila_prioriza_observabilidade_e_respeita_limite():
    fichas = [
        _evento(id='contexto'), _evento(id='parcial', observabilidade='parcial'),
        _evento(id='direta', observabilidade='direta'),
    ]
    matriz = [{'evento_id': e['id'], 'situacao': 'elegivel_primario'} for e in fichas]
    escolhidas = _ordenar(fichas, matriz, ler_json(RAIZ / CRITERIOS), 2)
    assert [e['id'] for e in escolhidas] == ['direta', 'parcial']
