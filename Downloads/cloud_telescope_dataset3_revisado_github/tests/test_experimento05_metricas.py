import json
from pathlib import Path
import sys

import numpy as np
import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from experimento05_metricas import avaliar_previsoes, bootstrap_blocos


def previsoes_sinteticas(observacoes):
    linhas = []
    for data, regiao, erros, ids in observacoes:
        for modelo, erro in zip(('M0', 'M1', 'M2', 'M3'), erros, strict=True):
            linhas.append({
                'cenario': 'expansivo',
                'periodo': 'fevereiro',
                'bloco': 'b1' if data <= '2024-02-07' else 'b2',
                'data_alvo': data,
                'regiao': regiao,
                'modelo': modelo,
                'taxa_observada': 20,
                'alvo_log': np.log1p(20),
                'previsao_log': np.log1p(20) + erro,
                'previsao_taxa': 20 + 2 * erro,
                'categorias_eventos_ativos': '|'.join(ids),
                'ids_eventos_por_categoria_json': json.dumps(ids),
            })
    return pd.DataFrame(linhas)


def test_media_pareada_da_peso_igual_as_datas():
    entradas = previsoes_sinteticas([
        ('2024-02-01', 'norte', [1, 1, 0.5, 0], {}),
        ('2024-02-01', 'sul', [1, 1, 0.5, 0], {}),
        ('2024-02-02', 'norte', [9, 9, 8.5, 5], {}),
    ]).sample(frac=1, random_state=42)
    tabelas = avaliar_previsoes(entradas, n_boot=30)
    modelos = tabelas['comparacao_modelos'].set_index(['periodo', 'modelo'])
    assert modelos.loc[('fevereiro', 'M0'), 'mae_log'] == pytest.approx(5)
    assert modelos.loc[('fevereiro', 'M3'), 'mae_log'] == pytest.approx(2.5)
    assert modelos.loc[('geral', 'M3'), 'ganho_vs_m0_taxa'] == pytest.approx(5)
    ab = tabelas['ablacoes'].query('periodo == "fevereiro" and contraste == "eventos_com_if"')
    assert ab.n_regiao_dias.eq(3).all() and ab.n_datas.eq(2).all()
    assert ab.delta_mae_log.to_numpy() == pytest.approx([2.5] * 3)
    assert ab.delta_relativo_log_pct.to_numpy() == pytest.approx([50] * 3)
    assert ab.delta_mae_taxa.to_numpy() == pytest.approx([5] * 3)
    assert ab.ic95_log_inf.isna().all()


def test_chaves_divergentes_e_duplicadas_sao_rejeitadas():
    previsoes = previsoes_sinteticas([
        ('2024-02-01', 'norte', [2, 1, 1, 0], {}),
        ('2024-02-02', 'sul', [1, 1, 1, 0], {}),
    ])
    with pytest.raises(ValueError, match='mesmas chaves'):
        avaliar_previsoes(previsoes.iloc[1:], n_boot=30)
    with pytest.raises(ValueError, match='duplicadas'):
        avaliar_previsoes(pd.concat([previsoes, previsoes.iloc[[0]]]), n_boot=30)
    divergente = previsoes.copy()
    divergente.loc[divergente.modelo.eq('M3'), 'alvo_log'] = 10
    with pytest.raises(ValueError, match='Alvos'):
        avaliar_previsoes(divergente, n_boot=30)


def test_bootstrap_respeita_lacunas_e_particoes():
    perdas = pd.DataFrame({
        'data_alvo': pd.to_datetime(['2024-01-28', '2024-01-29', '2024-01-31', '2024-02-01', '2024-02-02']),
        'periodo': ['desenvolvimento'] * 3 + ['fevereiro'] * 2,
        'delta_mae_log': [1, 3, 5, 2, 1],
        'delta_mae_taxa': [2, 6, 10, 4, 2],
    })
    resultado = bootstrap_blocos(perdas, 3, 30, np.random.default_rng(1))
    assert resultado['n_trechos_contiguos'] == 3
    assert resultado['n_blocos_candidatos'] == 0
    assert resultado['n_datas_com_suporte_bootstrap'] == 0
    assert resultado['estado_ic'] == 'trecho_menor_que_bloco'
    assert np.isnan(resultado['ic95_taxa_sup'])


def test_bootstrap_movimento_reprodutivel_e_centragem_a_margem():
    perdas = pd.DataFrame({
        'data_alvo': pd.date_range('2024-02-01', periods=7),
        'periodo': 'fevereiro',
        'delta_mae_log': [10] + [0] * 6,
        'delta_mae_taxa': [20] + [0] * 6,
    })
    resultado = bootstrap_blocos(perdas, 3, 200, np.random.default_rng(1))
    assert resultado == bootstrap_blocos(perdas, 3, 200, np.random.default_rng(1))
    assert resultado['n_blocos_candidatos'] == 5
    assert resultado['n_blocos_disjuntos'] == 2
    assert resultado['poucos_blocos']
    assert resultado['deslocamento_centro_bootstrap_log'] == pytest.approx(-4 / 7)
    assert resultado['deslocamento_centro_bootstrap_taxa'] == pytest.approx(-8 / 7)
    assert resultado['ic95_log_inf'] <= 10 / 7 <= resultado['ic95_log_sup']


def test_categorias_contam_ids_distintos_e_ocultam_estimativa_esparsa():
    observacoes = []
    for dia in range(1, 9):
        ids = {'vulnerabilidade': ['A' if dia <= 4 else 'B'], 'operacao': ['C']}
        if dia <= 2:
            ids['incidente'] = ['D', 'E']
        observacoes.append((f'2024-02-{dia:02}', 'norte', [2, 1, 1, 0], ids))
    tabelas = avaliar_previsoes(previsoes_sinteticas(observacoes), n_boot=30)
    categorias = tabelas['ganho_por_categoria'].query('periodo == "fevereiro"').set_index('categoria')
    assert categorias.loc['vulnerabilidade', 'n_datas'] == 8
    assert categorias.loc['vulnerabilidade', 'n_eventos_liberados_distintos'] == 2
    assert categorias.loc['vulnerabilidade', 'estado_categoria'] == 'estimativa_descritiva'
    assert categorias.loc['vulnerabilidade', 'delta_mae_log'] == pytest.approx(1)
    assert categorias.loc['operacao', 'intervalo_calendario_dias'] == 8
    assert categorias.loc['operacao', 'n_eventos_liberados_distintos'] == 1
    assert categorias.loc['operacao', 'estado_categoria'] == 'esparsa_poucos_eventos'
    assert pd.isna(categorias.loc['operacao', 'delta_mae_log'])
    assert categorias.loc['incidente', 'estado_categoria'] == 'esparsa_poucas_datas'
