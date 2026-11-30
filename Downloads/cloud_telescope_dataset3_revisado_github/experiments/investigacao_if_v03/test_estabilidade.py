from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from experiments.investigacao_if_v03.estabilidade import correlacao_ranks, cruzar_par, descrever_atributos


def test_cruzamento_separa_escores_cortes_e_compensacao():
    diario = pd.DataFrame({
        "regiao": "me-central-1", "escopo": "TOTAL",
        "data_utc": pd.date_range("2024-02-01", periods=6).strftime("%Y-%m-%d"),
        "periodo": "retrospectivo", "inicio_bloco_utc": "2024-02-01",
        "estado_decisao": ["disponivel"] * 5 + ["apoio_insuficiente"],
        "n_reserva": [28] * 5 + [9],
        "escore_anomalia_s42": [.4, .6, .4, .4, .5, .8],
        "escore_anomalia_s711": [.7, .65, .7, .7, .52, .9],
        "corte_estrito_s42": [.5, .7, .5, .5, .5, np.nan],
        "corte_estrito_s711": [.6, .55, .3, .8, .55, np.nan],
    })
    cruzado = cruzar_par(diario, 42, 711)
    assert list(cruzado.classe_cruzamento) == [
        "somente_escore", "somente_corte", "ambos", "compensacao", "compensacao"
    ]
    assert not cruzado.loc[4, "escore_a_corte_a"]
    assert cruzado.loc[4, "escore_b_corte_a"]
    assert "2024-02-06" not in set(cruzado.data_utc)


def test_spearman_usa_somente_escores_pareados_e_evita_constantes():
    a = pd.Series([.4, .5, np.nan, .7, .7])
    b = pd.Series([.7, .8, .1, .9, .9])
    assert np.isclose(correlacao_ranks(a,b), 1)
    assert np.isnan(correlacao_ranks(a, pd.Series([.7, .7, .7, .7, .7])))
    assert np.isnan(correlacao_ranks(a.iloc[:2], b.iloc[:2]))


@pytest.mark.filterwarnings("error:Mean of empty slice")
def test_resumo_de_atributos_totalmente_ausentes_preserva_ausencia():
    base = pd.DataFrame({
        "regiao":["me-central-1"], "escopo":["TOTAL"], "periodo":["desenvolvimento"],
        "data_utc":["2024-01-01"], "classe_estabilidade":["indisponivel"],
        "taxa_por_sensor":[0.0], "desvio_relativo_taxa":[pd.NA], "delta_log_dia":[pd.NA],
        "dispersao_log_7":[pd.NA],"prop_udp":[pd.NA],"prop_icmp":[pd.NA],
        "distancia_composicao":[pd.NA],"hhi_tcp":[pd.NA],"hhi_udp":[pd.NA],
        "amplitude_escores":[pd.NA],"amplitude_cortes":[pd.NA],"margem_s42":[pd.NA],
    })
    s = descrever_atributos(base).set_index("atributo")
    assert pd.isna(s.loc["hhi_udp","mediana"])
    assert s.loc["hhi_udp","n_disponiveis"] == 0
    assert s.loc["taxa_por_sensor","mediana"] == 0

