"""Testes sintéticos do calendário, efeito e concordância do Experimento 6."""

from pathlib import Path
import sys

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))

from experimento06_estudo import (
    candidatos_por_sensibilidade, concordancia_dias_unicos, controles_calendario,
    criar_ancoras, diferencial_quadro, intervalo_blocos, JANELAS,
)


def test_dias_fechados_excluem_propria_referencia_e_conservam_outro_evento_na_data():
    dias = pd.date_range('2024-01-01', '2024-03-31')
    refs = pd.DataFrame({
        'evento_id': ['A', 'B'],
        'data_referencia': pd.to_datetime(['2024-02-12', '2024-02-05']),
    })
    ancora = pd.Timestamp('2024-02-05')
    cs, concorrentes = controles_calendario(dias, ancora, 7, refs, 'A')
    assert concorrentes == ['B']
    assert pd.Timestamp('2024-02-26') not in cs.index
    assert pd.Timestamp('2024-03-04') in cs.index
    assert (abs((cs.index - ancora).days) > 14).all()
    assert (abs((cs.index - refs.iloc[0].data_referencia).days) > 14).all()


def test_efeito_exclui_dia_zero_e_exige_todas_as_datas():
    dias = pd.date_range('2024-01-01', periods=7)
    quadro = pd.DataFrame({'r1': [1, 1, 1, 900, 3, 4, 5],
                           'r2': [1, np.nan, 1, 900, 3, 4, 5]}, index=dias)
    antes, depois, delta = diferencial_quadro(quadro, 3)
    alvo = dias[3]
    assert antes.loc[alvo, 'r1'] == 1
    assert depois.loc[alvo, 'r1'] == 4
    assert delta.loc[alvo, 'r1'] == 3
    assert pd.isna(delta.loc[alvo, 'r2'])


def test_bootstrap_junta_as_regioes_e_explica_falta_de_blocos():
    antes = np.tile([0., 4.], (7, 1))
    depois = np.tile([2., 7.], (7, 1))
    assert intervalo_blocos(antes, depois, np.random.default_rng(42)) == (2.5, 2.5)
    parcial = intervalo_blocos(antes[:3], depois[:3], np.random.default_rng(42))
    assert np.isnan(parcial).all()


def test_ancoras_iguais_sao_unidas_e_dias_compartilhados_nao_se_repetem():
    eventos = pd.DataFrame({'evento_id': ['a'],
                            'data_referencia': pd.to_datetime(['2024-01-01']),
                            'data_ocorrencia': pd.to_datetime(['2024-01-01']),
                            'data_divulgacao': pd.to_datetime(['2024-01-03'])})
    ancoras = criar_ancoras(eventos)
    assert ancoras.tipo_ancora.tolist() == ['referencia|ocorrencia', 'divulgacao']
    matriz = pd.DataFrame({
        'ancora_referencia': [True, True, True], 'dia_relativo': [1, 2, 2], 'regiao': 'r1',
        'escopo': 'TOTAL', 'data_utc': pd.to_datetime(['2024-01-04', '2024-01-04', '2024-01-05']),
        'anomalia_if': pd.array([True, True, pd.NA], dtype='boolean'),
        'anomalia_nb_nominal': pd.array([False, False, True], dtype='boolean'),
    })
    resumo = concordancia_dias_unicos(matriz).iloc[0]
    assert resumo.regiao_dias_distintos_na_uniao == 2
    assert resumo.com_par_if_nb == 1
    assert resumo.so_if == 1


def test_classificacao_respeita_divergencia_e_cobertura():
    dados = []
    for regiao, efeito_nb in [('favoravel', 2.), ('dentro', 0.), ('ausencia', np.nan)]:
        for w in JANELAS:
            dados.append({'evento_id': 'A', 'escopo': 'TOTAL', 'regiao': regiao,
                          'data_ancora': pd.Timestamp('2024-01-05'), 'janela_dias': w,
                          'efeito_taxa': 1., 'efeito_poisson': 2., 'efeito_nb': efeito_nb,
                          'q10_placebo_nb': -.5, 'q90_placebo_nb': .5})
    candidatos = candidatos_por_sensibilidade(pd.DataFrame(dados))
    assert candidatos.set_index('regiao').status_associacao.to_dict() == {
        'favoravel': 'favoravel_exploratoria', 'dentro': 'desfavoravel_pelo_criterio', 'ausencia': 'inconclusiva',
    }
