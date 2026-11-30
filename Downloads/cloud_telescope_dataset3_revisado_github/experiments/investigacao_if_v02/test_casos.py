import numpy as np
import pandas as pd

from experiments.investigacao_if_v02.casos import CHAVE, MODOS, cruzamento_calibracao, selecionar


def test_limiar_estrito_preserva_empates_e_resolucao_da_reserva():
    reserva = np.sort([.2] * 12 + [.8] * 2)
    for alpha in (.02, .05, .1):
        limiar, p, alerta = cruzamento_calibracao(.8, reserva, alpha)
        assert limiar == .8 and np.isclose(p, 2/14) and not alerta
        limiar, p, alerta = cruzamento_calibracao(np.nextafter(.8, np.inf), reserva, alpha)
        assert limiar == .8 and p == 0 and alerta
    reserva = np.arange(1, 15)
    assert cruzamento_calibracao(14, reserva, .05) == (14, 1/14, False)
    assert cruzamento_calibracao(14, reserva, .10) == (13, 1/14, True)


def test_selecao_cronologica_com_discordancias_e_controle_sem_falsa_ausencia():
    dia = pd.Timestamp("2024-02-01")
    ref, local, ab, recal = MODOS
    rows = [
        ("ap-northeast-3", "TOTAL", 0, [True, False, False, False], True, 1.1),
        ("ap-northeast-3", "TOTAL", 1, [True, False, False, False], False, 2.5),
        ("ap-northeast-3", "TOTAL", 2, [True, False, False, False], False, 1.05),
        ("ap-northeast-3", "TOTAL", 3, [False, False, None, False], False, 1),
        ("ap-northeast-3", "TOTAL", 4, [False, False, False, False], False, 1),
        ("ap-northeast-3", "TCP", 0, [True, True, False, None], False, 1),
        ("ap-southeast-1", "ICMP", 2, [True, False, False, None], False, 1),
        ("ap-northeast-2", "TOTAL", 7, [False, True, False, False], False, 1),
        ("ap-northeast-2", "TOTAL", 0, [False, False, False, False], False, 1),
        ("ap-northeast-1", "TOTAL", 4, [True, True, False, True], False, 1.1),
        ("ap-southeast-1", "UDP", 3, [False, True, False, None], False, 1),
    ]
    pont, atributos = [], []
    for r, escopo, passo, v, nb2, taxa in rows:
        k = dict(zip(CHAVE, (r, escopo, dia + pd.Timedelta(days=passo)), strict=True))
        atributos.append({**k, "taxa_por_sensor": taxa, "mediana_taxa_15": 1.0})
        for modo, flag in zip((ref, local, ab, recal), v, strict=True):
            pont.append({**k, "configuracao_id": modo, "sinalizado_p05": flag, "periodo": "retrospectivo",
                         "sensores": 5, "anomalia_nb2": nb2, "cobertura": "observada"})
    s, p = pd.DataFrame(pont), pd.DataFrame(atributos)
    a = selecionar(s, p).set_index("caso_id")
    pd.testing.assert_frame_equal(a, selecionar(s.sample(frac=1, random_state=10), p).set_index("caso_id"))
    assert len(a) == 9
    assert a.at["C02", "data_utc"] == dia + pd.Timedelta(days=2)
    assert a.at["C08", "data_utc"] == dia + pd.Timedelta(days=4)
    assert a.at["C09", "data_utc"] == dia
    assert a.loc[["C08", "C09"], "caso_referencia"].tolist() == ["C01", "C05"]

