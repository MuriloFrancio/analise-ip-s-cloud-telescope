import numpy as np
import pandas as pd

from experiments.validacao_if_v01.metricas import medidas_concordancia, politicas, sinteticos_em_comum


def test_ausencia_zero_e_taxas_entre_apenas_dias_com_decisao():
    dados = pd.DataFrame({
        "regiao": ["r"] * 4, "escopo": ["TOTAL"] * 4, "periodo": ["retrospectivo"] * 4,
        "configuracao_id": ["referencia"] * 4,
        "cobertura": ["sem_registro", "observada", "observada", "observada"],
        "probabilidade_cauda": [np.nan, .04, np.nan, 0.5],
        "pacotes": [np.nan, 0, 17, 19],
    })
    p02, p05 = politicas(dados, [.02, .05]).to_dict(orient="records")
    assert p05["n_datas_previstas"] == 4 and p05["n_pontuadas"] == 2
    assert p05["n_sem_captura"] == p05["n_zero_observado"] == 1
    assert p05["taxa_alertas"] == .5 and p02["taxa_alertas"] == 0
    assert np.isnan(medidas_concordancia(pd.Series([False]), pd.Series([False]))["jaccard"])


def test_contraste_comum_preserva_parelhas_completas_e_mesmo_caso():
    rows = []
    for caso in ["completo", "falha_no_local"]:
        for cfg in ["referencia", "local", "intensidade_dinamica"]:
            rows.append({
                "regiao": "r", "escopo": "TOTAL", "configuracao_id": cfg,
                "periodo": "retrospectivo", "limiar": .05, "caso_id": caso, "alvo_direto": True,
                "caso_completo": caso == "completo" or cfg != "local",
            })
    resultado = sinteticos_em_comum(pd.DataFrame(rows))
    assert len(resultado) == 3 and resultado.caso_id.eq("completo").all()

