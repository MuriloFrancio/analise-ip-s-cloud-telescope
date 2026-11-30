import numpy as np
import pandas as pd
import pytest

from cloud_telescope.estudo_regional.sintese_integrador import sintetizar


def _a(ident, evento, dia, *, escopo="TOTAL", janela=7, sinal=True, primaria=True, efeito=0.2, episodios=None):
    return {
        "avaliacao_id": ident, "evento_id": evento, "data_ancora": dia,
        "regiao": "ap-northeast-3", "escopo": escopo, "janela_dias": janela,
        "ancora_principal": primaria, "janela_trafego_completa": pd.notna(efeito),
        "janela_if_completa": sinal is not None, "janela_nb2_completa": False,
        "sinal_if_janela": sinal, "sinal_nb2_janela": None,
        "n_episodios_if": int(bool(sinal)) if episodios is None else episodios,
        "efeito_taxa_log": efeito, "compatibilidade_tecnica": "contexto_temporal",
        "estado_indicador": "ausencia_ipv4_validada",
    }


def _c(ident, dia, sinal, efeito=0.0):
    return {
        "avaliacao_id": ident, "data_controle": dia,
        "calendario": True, "mesmo_mes": False, "janela_trafego_completa": pd.notna(efeito),
        "janela_if_completa": sinal is not None, "sinal_if_janela": sinal, "efeito_taxa_log": efeito,
    }


def test_eventos_e_datas_usam_mesma_coorte_com_pesos_distintos():
    avaliacoes = pd.DataFrame([
        _a("a", "E1", "2024-01-10"),
        _a("b", "E2", "2024-01-10"),
        _a("c", "E3", "2024-01-21", sinal=False),
        _a("d", "E4", "2024-01-25", sinal=True),
        _a("e", "E1", "2024-02-01", primaria=False),
        _a("f", "E1", "2024-01-10", escopo="TCP", sinal=False),
    ])
    controles = pd.DataFrame([
        _c("a", "2023-12-20", False), _c("a", "2024-01-31", True),
        _c("b", "2023-12-20", False), _c("b", "2024-02-07", False),
        _c("c", "2024-02-11", True), _c("c", "2024-02-18", True),
        _c("d", "2024-02-15", False), _c("e", "2024-02-22", True),
        _c("f", "2023-12-20", True), _c("f", "2024-01-31", True),
    ])
    eventos, datas, matriz, taxas = sintetizar(avaliacoes, controles, {})
    principal = taxas.loc[taxas.primario].set_index("unidade")
    assert principal.loc["evento", "n_elegiveis"] == 4
    assert principal.loc["evento", "n_pareados"] == 3
    assert principal.loc["evento", "r_evento"] == pytest.approx(2 / 3)
    assert principal.loc["evento", "r_placebo"] == pytest.approx(0.5)
    assert principal.loc["evento", "g"] == pytest.approx(1 / 6)
    assert principal.loc["data_distinta", "n_pareados"] == 2
    assert principal.loc["data_distinta", "g"] == pytest.approx(-0.125)
    assert principal.loc["evento", "n_centros_reutilizados"] == 1
    dia = datas.loc[datas.escopo.eq("TOTAL") & datas.politica.eq("calendario") &
                    datas.data_ancora.eq(pd.Timestamp("2024-01-10"))].iloc[0]
    assert dia.r_placebo == pytest.approx(0.25)
    assert dia.r_placebo_uniao == pytest.approx(1 / 3)
    assert dia.n_centros_comuns == 1 and pd.isna(dia.r_placebo_comuns)
    assert "e" not in set(eventos.avaliacao_id)
    assert "e" in set(matriz.avaliacao_id)
    assert set(taxas.loc[~taxas.primario, "escopo"]) == {"TCP", "TOTAL"}


def test_estatistica_depende_de_sinal_coerente_e_controles_bilaterais():
    linhas = [
        _a("a7", "E1", "2024-01-10", efeito=4.0),
        _a("a3", "E1", "2024-01-10", janela=3, efeito=1.0),
        _a("a14", "E1", "2024-01-10", janela=14, efeito=np.nan),
    ]
    for linha in linhas:
        linha["direcao_documental"] = "queda"
        linha["direcao_observada"] = "aumento" if linha["janela_trafego_completa"] else "indeterminada"
    controles = pd.DataFrame([
        _c("a7", "2023-11-29", False, -0.5), _c("a7", "2023-12-20", False, 0.0),
        _c("a7", "2024-01-31", False, 0.1), _c("a7", "2024-02-21", True, 0.5),
    ])
    _, _, matriz, _ = sintetizar(pd.DataFrame(linhas), controles, {})
    assert matriz.columns.is_unique
    r = matriz.set_index("avaliacao_id").loc["a7"]
    assert r.destaque_estatistico
    assert r.estado_temporal == "episodio_proximo"
    assert r.estado_indicador == "ausencia_ipv4_validada"
    assert r.n_controles_efeito_disjuntos == 4
    assert r.direcao_em_relacao_hipotese == "sinal_oposto"
    linhas[-1]["efeito_taxa_log"], linhas[-1]["janela_trafego_completa"] = -1.0, True
    _, _, matriz, _ = sintetizar(pd.DataFrame(linhas), controles, {})
    assert matriz.set_index("avaliacao_id").at["a7", "estado_estatistico"] == "fora_faixa_sem_robustez"


def test_cobertura_if_parcial_nao_gera_negativos_nem_entra_em_g():
    ava = pd.DataFrame([
        _a("a", "E1", "2024-01-10", sinal=None, episodios=1),
        _a("b", "E2", "2024-01-17", sinal=None),
    ])
    ctrl = pd.DataFrame([_c("a", "2023-12-20", True), _c("b", "2023-12-27", None)])
    _, _, matriz, taxas = sintetizar(ava, ctrl, {})
    assert matriz.estado_temporal.to_list() == ["episodio_proximo_cobertura_if_parcial", "sem_cobertura_if"]
    assert taxas.n_pareados.eq(0).all() and taxas.g.isna().all()


def test_controles_repetidos_em_uma_avaliacao_sao_rejeitados():
    ava = pd.DataFrame([_a("a", "E1", "2024-01-10")])
    ctrl = pd.DataFrame([_c("a", "2023-12-20", False), _c("a", "2023-12-20", False)])
    with pytest.raises(ValueError, match="repetidas"):
        sintetizar(ava, ctrl, {})

