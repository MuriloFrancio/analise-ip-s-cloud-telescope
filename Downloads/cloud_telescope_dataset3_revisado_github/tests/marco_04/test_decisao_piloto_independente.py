import numpy as np
import pandas as pd
import pytest

from cloud_telescope.piloto_independente.decisao import (
    _grupo_disjunto, avaliar_janelas, classificar_correspondencia,
)


ANCORA = pd.Timestamp("2024-02-05")
ESCOPO = "TCP/12345"


def _diario(inicio="2023-12-01", fim="2024-04-08"):
    datas = pd.date_range(inicio, fim, freq="D")
    return pd.DataFrame({
        "data_utc": datas, "regiao": "us-east-1", "escopo": ESCOPO,
        "cobertura": "observada", "pacotes": 20, "sensores": 2,
    })


def _avaliar(diario, refs=None):
    return avaliar_janelas(diario, ANCORA, referencias=refs, evento_id="E", escopo=ESCOPO)


def test_contraste_separa_zero_preserva_taxas_nulas_e_exposicao():
    diario = _diario()
    depois = diario.data_utc.between(ANCORA + pd.Timedelta(days=1), ANCORA + pd.Timedelta(days=7))
    diario.loc[depois, ["pacotes", "sensores"]] = [0, 1]
    diario.loc[diario.data_utc.eq(ANCORA), "pacotes"] = 20_000
    tab, _ = _avaliar(diario)
    r = tab.set_index("janela_dias").loc[7]
    assert r.efeito_log == pytest.approx(-np.log1p(10))
    assert r.razao_menos_um_escala_log == pytest.approx((1 / 11) - 1)
    assert r.taxa_dia_zero == pytest.approx(10_000)
    assert r.n_pre_validos == r.n_pos_validos == 7
    assert (r.soma_sensores_pre, r.soma_sensores_pos) == (14, 7)
    assert (r.inicio_janela_utc, r.fim_janela_utc) == ("2024-01-29", "2024-02-12")
    assert r.limite_reamostragem_025_bloco3 == pytest.approx(r.efeito_log)
    assert pd.isna(tab.set_index("janela_dias").loc[3, "limite_reamostragem_025_bloco3"])


def test_lacuna_de_calendario_e_sensor_zero_nao_viram_trafego_zero():
    vazio = ANCORA - pd.Timedelta(days=1)
    diario = _diario().loc[lambda x: x.data_utc.ne(vazio)].copy()
    diario.loc[diario.data_utc.eq(ANCORA + pd.Timedelta(days=1)), "sensores"] = 0
    tab, _ = _avaliar(diario)
    r = tab.set_index("janela_dias").loc[7]
    assert not r.janela_completa
    assert r.n_pre_validos == r.n_pos_validos == 6
    assert pd.isna(r.efeito_log)


def test_placebos_excluem_ancoras_proprias_e_separam_competicao_no_escopo():
    refs = pd.DataFrame([
        ("E", "2024-02-05", ESCOPO),
        ("E", "2024-01-15", ""),
        ("A", "2024-03-18", ESCOPO),
        ("A", "2024-03-18", "TCP"),
        ("B", "2024-03-18", ""),
    ], columns=["evento_id", "data_utc", "escopo"])
    tab, controles = _avaliar(_diario(), refs)
    c = controles.loc[controles.janela_dias.eq(7)].set_index("deslocamento_dias")
    assert c.index.to_list() == [-42, 21, 28, 35, 42]
    assert c.loc[42, "n_concorrentes_total"] == 2
    assert c.loc[42, "n_concorrentes_mesmo_escopo"] == 1
    assert c.loc[42, "fim_janela_utc"] == "2024-03-25"
    r = tab.set_index("janela_dias").loc[7]
    assert r.n_controles_antes == 1 and r.n_controles_depois == 4
    assert r.n_janelas_disjuntas_controles == 3
    assert r.diferenca_medianas_placebo_depois_menos_antes == 0


def test_janelas_disjuntas_sao_gulosas_e_toque_no_limite_conta_como_intersecao():
    distancias = [42, -42, 21, -21, -28, 28, -35, 35]
    centros = [ANCORA + pd.Timedelta(days=d) for d in distancias]
    escolha = _grupo_disjunto(centros, 7)
    assert [(c - ANCORA).days for c in escolha] == [-42, -21, 21, 42]
    assert _grupo_disjunto([ANCORA, ANCORA + pd.Timedelta(days=14)], 7) == [ANCORA]


def _estado(primario=3.0, secundario=0.5, *, n=4, controles_antes=2, fundamento="especifico", alerta=False, independente=False):
    tab = pd.DataFrame({
        "janela_dias": [3, 7, 14], "efeito_log": [secundario, primario, secundario],
        "janela_completa": [True, True, True], "n_controles_validos": [4, n, 3],
        "placebo_q10": [-1.0, -1.0, np.nan], "placebo_q90": [1.0, 1.0, np.nan],
        "n_controles_antes": [2, controles_antes, 2], "n_controles_depois": [2, n - controles_antes, 1],
        "n_janelas_disjuntas_controles": [4, 2, 2],
    })
    return classificar_correspondencia(
        tab, direcao_prevista="alta", fundamento_tecnico=fundamento, alerta_proximo=alerta,
        sinal_adicional_independente=independente,
    )


@pytest.mark.parametrize(
    ("argumentos", "classificacao"),
    [
        ({}, "suporte_especifico"),
        ({"primario": -3.0, "secundario": -0.5, "fundamento": "parcial"}, "evidencia_contraria"),
        ({"fundamento": "parcial"}, "compatibilidade_parcial"),
        ({"controles_antes": 0}, "compatibilidade_parcial"),
        ({"secundario": -0.5}, "compatibilidade_parcial"),
        ({"primario": 0.2, "independente": True}, "compatibilidade_parcial"),
        ({"primario": 0.2}, "indeterminado"),
        ({"primario": 1.0}, "indeterminado"),
        ({"n": 3, "alerta": True}, "indeterminado"),
        ({"fundamento": "ausente", "alerta": np.bool_(True), "primario": 0.2}, "somente_temporal"),
        ({"fundamento": "ausente", "alerta": None}, "somente_temporal"),
    ],
)
def test_regras_de_classificacao(argumentos, classificacao):
    decisao = _estado(**argumentos)
    assert decisao["classificacao"] == classificacao


def test_controles_escassos_sem_quantile_e_rotulo_inconclusivo():
    tab, controles = _avaliar(_diario(inicio="2024-01-24", fim="2024-02-16"))
    r = tab.set_index("janela_dias").loc[7]
    assert r.janela_completa and r.n_controles_validos == 0 and pd.isna(r.placebo_q90)
    assert controles.loc[controles.janela_dias.eq(7)].empty
    resultado = classificar_correspondencia(
        tab, direcao_prevista=None, fundamento_tecnico="ausente", alerta_proximo=None,
    )
    assert resultado["classificacao"] == "indeterminado"
    assert resultado["motivos"] == ["controles_primarios_insuficientes"]

