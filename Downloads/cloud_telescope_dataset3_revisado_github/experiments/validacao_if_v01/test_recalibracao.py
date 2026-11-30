from __future__ import annotations

import numpy as np
import pandas as pd

from cloud_telescope.deteccao.modelagem import pontuar_modelo

from experiments.validacao_if_v01.recalibracao import recalibrar_regional


class EscoresFixos:
    def score_samples(self, matriz):
        return -matriz["atributo"].to_numpy(dtype=float)


def test_floresta_partilhada_fica_intacta_e_reserva_regional_insuficiente_fica_vazia():
    painel = pd.DataFrame({
        "regiao": ["a", "a", "b", "a", "b"],
        "escopo": ["TOTAL"] * 5,
        "data_utc": ["2024-01-02", "2024-01-03", "2024-01-03", "2024-01-04", "2024-01-04"],
        "cobertura": ["observada"] * 5,
        "atributo": [0.2, 0.3, 0.9, 0.5, 0.6],
    })
    modelo = {
        "modelo_id": "origem",
        "regiao_ajuste": None,
        "escopo": "TOTAL",
        "atributos": ("atributo",),
        "configuracao": {"id": "referencia"},
        "offset_if": -0.5,
        "coorte_calibracao": tuple(painel[["regiao", "escopo", "data_utc"]].iloc[:3].itertuples(index=False, name=None)),
        "escores_calibracao": np.array([0.2, 0.3, 0.9]),
        "pipeline": EscoresFixos(),
    }
    prova = painel.iloc[3:].copy()
    antes = pd.concat([prova, pontuar_modelo(modelo, prova)], axis=1)
    antes["modelo_id"] = "origem"
    antes["configuracao_id"] = "referencia"
    auditoria = pd.DataFrame([{
        "modelo_id": "origem", "data_max_treino_utc": "2024-01-01", "inicio_bloco_utc": "2024-01-04",
        "estado_ajuste": "ajustado", "gap_dias": 0, "hash_treino": "assinado",
    }])
    depois, audit, modelos = recalibrar_regional(
        painel, antes, auditoria, {"origem": modelo}, {"id": "local_cal", "min_datas_calibracao": 2},
    )
    a, b = [depois.loc[depois.regiao.eq(r)].iloc[0] for r in ["a", "b"]]
    assert a.escore_anomalia == 0.5 and a.probabilidade_cauda == 0 and bool(a.sinalizado_p05)
    assert b.estado == "calibracao_insuficiente" and pd.isna(b.escore_anomalia) and pd.isna(b.sinalizado_p05)
    assert modelos[a.modelo_id]["pipeline"] is modelo["pipeline"]
    assert audit.set_index("regiao_calibracao").loc["a", "corte_temporal_ok"]
    assert audit.hash_treino.tolist() == ["assinado", "assinado"]
    assert np.array_equal(modelo["escores_calibracao"], [0.2, 0.3, 0.9])

