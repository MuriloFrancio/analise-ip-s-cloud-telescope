import numpy as np
import pandas as pd
import pytest

from experiments.investigacao_if_v02.rede import comp_sintetica, mediana_observada, parear, verificar_pontuacoes


def adicionar(caso, modo, *, original=False, injetado=False, completo=True):
    return {
        "regiao": "me-central-1", "escopo": "TOTAL", "periodo": "retro", "limiar": .05,
        "caso_id": caso, "inicio_utc": "2024-02-09", "tipo": "aumento", "quantil_magnitude": .75,
        "configuracao_id": modo, "caso_completo": completo, "alvo_direto": True,
        "alerta_original": original, "alerta_injetado": injetado,
    }


def test_pareamento_conserva_intersecao_e_desconta_alerta_original():
    casos = pd.DataFrame([
        adicionar("comum", "a", original=True, injetado=True),
        adicionar("comum", "b", original=True, injetado=False),
        adicionar("ausente", "a", injetado=True),
        adicionar("ausente", "b", completo=False),
    ])
    w = parear(casos, ["a", "b"])
    assert w.caso_id.tolist() == ["comum"]
    assert w["ganho__a"].tolist() == [0]
    assert w["ganho__b"].tolist() == [-1]
    _, p = comp_sintetica(w, ["a", "b"], {
        "bootstrap_blocos_dias": [7], "semente_original": 42, "bootstrap_replicas": 44,
    })
    assert p.diferenca_por_data.eq(1).all()
    assert p.ic95_inf.isna().all()


def test_dado_ausente_nao_vira_contagem_nula_nem_decisao():
    s = pd.DataFrame({
        "configuracao_id": ["a", "a"], "regiao": ["me-central-1", "me-central-1"], "escopo": ["TOTAL"]*2,
        "data_utc": ["2024-02-01", "2024-02-02"], "cobertura": ["observada", "sem_registro"],
        "sensores": [1, np.nan], "pacotes": [0, np.nan], "estado": ["disponivel", "sem_cobertura"],
        "escore_anomalia": [.8, np.nan], "probabilidade_cauda": [.04, np.nan], "sinalizado_p05": [True, None],
    })
    verificar_pontuacoes(s)
    with pytest.raises(ValueError, match="sem captura"):
        verificar_pontuacoes(s.fillna({"pacotes": 0}))
    with pytest.raises(ValueError, match="alerta P5"):
        verificar_pontuacoes(s.assign(sinalizado_p05=[False, None]))


@pytest.mark.filterwarnings("error:Mean of empty slice")
def test_mediana_ausente_e_zero_observado_sao_distintos():
    assert np.isnan(mediana_observada(pd.Series([np.nan, np.nan])))
    assert mediana_observada(pd.Series([np.nan, 0.0])) == 0.0

