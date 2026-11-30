import numpy as np
import pandas as pd

from experiments.investigacao_if_v03.regional import _janelas, sequencia


def test_lacuna_quebra_sequencia_e_distingue_zero():
    d = pd.Series([True, True, pd.NA, True, False, True], dtype="boolean")
    a = sequencia(d)
    assert a.tolist() == [1, 2, pd.NA, 1, 0, 1]


def test_q95_exclui_dia_atual_e_posterior_e_preserva_ausencia():
    q = pd.DataFrame({
        "data_utc": pd.date_range("2023-10-01", periods=70),
        "cobertura": ["observada"]*70,
        "desvio_log15": [0.0]*70,
        "delta_log_dia": [0.0]*70,
        "distancia_composicao": [0.0]*70,
        "hhi_tcp": [.1]*70,
        "hhi_udp": [.05]*70,
        "alerta": pd.array([False]*70,dtype="boolean"),
    })
    q.loc[59:61,"desvio_log15"] = [1.,2.,3.]
    q.loc[62,["desvio_log15","delta_log_dia","distancia_composicao","hhi_tcp","hhi_udp"]] = np.nan
    q.loc[62,"cobertura"] = "sem_registro"
    q.loc[62,"alerta"] = pd.NA
    a = _janelas(q)
    b = _janelas(q.assign(desvio_log15=q.desvio_log15.where(q.index<60,900)))
    assert a.loc[59,"q95_intensidade"] == b.loc[59,"q95_intensidade"] == 0
    assert a.loc[61,"sequencia_aumento_intensidade"] == 3
    assert a.loc[61,"persistencia_descritiva"]
    assert pd.isna(a.loc[62,"aumento_intensidade"])
    assert pd.isna(a.loc[62,"sequencia_alertas"])
    assert a.loc[62,"situacao_caracterizacao"] == "sem_captura"

