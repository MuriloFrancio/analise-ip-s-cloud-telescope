"""Regressões da comparação retrospectiva sobre amostras comuns."""

from pathlib import Path
import sys

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'scripts'))

from validar_metodologia_regional import comparar_referencias_controle, resumir_efeitos


def test_sensibilidade_usa_mesmas_datas_e_colapsa_eventos_na_mesma_data():
    colunas = ['evento_id', 'data_evento', 'regiao_aws', 'janela_dias', 'efeito_log']
    comparacoes = pd.DataFrame([
        ('A', '2024-01-15', 'r1', 3, .1),
        ('B', '2024-01-15', 'r1', 3, .1),
        ('A', '2024-01-15', 'r1', 7, -.3),
        ('B', '2024-01-15', 'r1', 7, -.3),
        ('C', '2024-01-22', 'r1', 3, .9),
    ], columns=colunas).assign(escopo_trafego='REGIONAL_TOTAL', status='completo')
    totais, sensibilidade = resumir_efeitos(comparacoes)
    assert totais.set_index('janela_dias').loc[3, 'datas_com_efeito_regional'] == 2
    comuns = sensibilidade.loc[sensibilidade.janela_b.eq(7)].iloc[0]
    assert comuns.pares_data_regiao_comuns == 1
    assert comuns.datas_comuns == 1
    assert comuns.fracao_mesmo_sinal_por_data == 0
    assert comuns.mediana_efeito_a_por_data_comum == .1


def test_placebo_estrito_compara_referencia_original_na_mesma_amostra():
    comparacoes = pd.DataFrame({
        'evento_id': ['A', 'B', 'C'],
        'data_evento': ['2024-01-15', '2024-01-22', '2024-01-15'],
        'efeito_log': [3., 10., 3.],
        'regiao_aws': 'r1',
        'escopo_trafego': 'REGIONAL_TOTAL',
        'janela_dias': 3,
        'status': 'completo',
    })
    controles = pd.DataFrame({
        'evento_id': ['A', 'A', 'B', 'C'],
        'efeito_log_controle': [1., 3., 0., 5.],
        'controle_estrito': [True, False, False, False],
        'controle_sem_evento_na_janela': [True, False, False, False],
        'controle_mesma_carga': [True, True, True, True],
        'regiao_aws': 'r1',
        'escopo_trafego': 'REGIONAL_TOTAL',
        'janela_dias': 3,
    })
    resumo = comparar_referencias_controle(comparacoes, controles)
    tres_dias = resumo.loc[resumo.janela_dias.eq(3)].set_index('referencia')
    estrito = tres_dias.loc['janelas_inteiras_disjuntas']
    assert estrito.datas_evento == 1
    assert estrito.mediana_efeito_centrado_por_data == 2.
    assert estrito.mediana_sem_exclusao_mesmas_linhas == 1.
    assert tres_dias.loc['sem_exclusao_catalogo', 'mediana_efeito_centrado_por_data'] == 4.75
