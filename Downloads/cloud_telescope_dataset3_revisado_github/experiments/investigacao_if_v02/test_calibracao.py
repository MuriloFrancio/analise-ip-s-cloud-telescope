import numpy as np
import pandas as pd
import pytest

from experiments.investigacao_if_v02.calibracao import (
    _movimento_escores, _subreserva, calibrar_escores, limite_ordem,
)


def test_empate_na_fronteira_conserva_comparacao_estrita():
    cal = np.array([.2] * 18 + [.4, .4])
    escores = [.4, np.nextafter(.4, 1), np.nan]
    p, a, estados, corte, limite = calibrar_escores(cal, escores, alfa_pct=5, regra="empirica")
    np.testing.assert_allclose(p, [.1, 0, np.nan])
    assert a.tolist() == [False, True, pd.NA]
    assert estados.tolist() == ["disponivel", "disponivel", "sem_escore"]
    assert corte == .4 and limite == 1


def test_mais_um_remove_cauda_zero_e_explicita_apoio_e_resolucao():
    cal = np.arange(14)
    p, a, estados, corte, limite = calibrar_escores(cal, [99, np.nan], alfa_pct=5, regra="mais_um")
    assert p[0] == 1/15 and limite < 0 and np.isnan(corte)
    assert a.isna().all() and estados.tolist() == ["resolucao_insuficiente", "sem_escore"]
    p, a, estados, _, _ = calibrar_escores(cal, [99], alfa_pct=5, regra="empirica")
    assert p.tolist() == [0.0] and a.tolist() == [True]
    p, a, estados, _, _ = calibrar_escores(cal, [99], alfa_pct=5, regra="empirica", suporte=False)
    assert np.isnan(p[0]) and a.isna().all() and estados.tolist() == ["apoio_insuficiente"]


@pytest.mark.parametrize(("alfa", "minimo"), [(2, 49), (5, 19), (10, 9)])
def test_minimo_de_resolucao_sem_erro_de_arredondamento(alfa, minimo):
    assert limite_ordem(minimo-1, alfa, "mais_um") == -1
    assert limite_ordem(minimo, alfa, "mais_um") == 0
    p, a, _, corte, _ = calibrar_escores(np.arange(minimo), [minimo-1, minimo], alfa_pct=alfa, regra="mais_um")
    assert a.tolist() == [False, True] and corte == minimo-1 and p[1] == alfa/100


def test_subreserva_e_de_dias_civis_e_precisa_respeitar_o_treino():
    base = pd.DataFrame({"data_utc": ["2024-01-02", "2024-01-12", "2024-01-14"]})
    valores = _subreserva(base, "2024-01-14", 3, "2024-01-01", "2024-01-15")
    assert valores.data_utc.tolist() == ["2024-01-12", "2024-01-14"]
    with pytest.raises(ValueError, match="cruza"):
        _subreserva(base, "2024-01-14", 3, "2024-01-12", "2024-01-15")


def test_movimento_substantivo_preserva_contagem_estrita_de_um_ulp():
    q = pd.DataFrame({
        "escore_original": [.4, .4, .4, .4],
        "escore_injetado": [np.nextafter(.4, 1), .45, .35, .4],
    })
    r = _movimento_escores(q)
    assert (r["dias_escore_subiu"], r["dias_escore_igual"], r["dias_escore_caiu"]) == (1, 2, 1)
    assert r["contagem_estrita_sem_tolerancia"] == {"subiu": 2, "igual": 1, "caiu": 1}

