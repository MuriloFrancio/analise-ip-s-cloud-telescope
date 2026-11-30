from __future__ import annotations

import numpy as np
import pandas as pd

from cloud_telescope.deteccao.atributos import montar_primitivas, preparar_atributos

from experiments.validacao_if_v01 import avaliacao


ESCOPOS = ["TOTAL", "TCP", "UDP", "ICMP", "UDP/53"]
JANELAS = {"curta": 7, "curta_min": 5, "longa": 15, "longa_min": 10}
BLOCOS = [{"inicio_utc": "2024-02-15", "fim_utc": "2024-02-28", "periodo": "retro"}]
CONFIG = {
    "ate_escala_sintetica": "2024-02-05",
    "janelas": JANELAS,
    "quantis_magnitude": [.75, .95],
    "replicas_sinteticas_por_estrato": 1,
    "semente_sintetica": {"retro": 42},
    "duracoes_sinteticas": {
        "aumento": [1], "reducao": [1], "persistencia": [3], "rampa": [3],
        "composicao": [1], "concentracao": [1], "participacao_servico": [1],
    },
    "sinais": [.05],
    "bootstrap_replicas": 50,
    "bloco_bootstrap_sintetico": 7,
}


def painel():
    linhas = []
    for i, d in enumerate(pd.date_range("2024-01-01", "2024-02-28")):
        n = i % 7
        medidas = {"TCP": 220 + 9 * n, "UDP": 110 + 4 * n, "ICMP": 30, "OUTROS": 7, "UDP/53": 20 + 2 * n}
        medidas["TOTAL"] = sum(medidas[k] for k in ("TCP", "UDP", "ICMP", "OUTROS"))
        linhas.extend({
            "regiao": regiao, "escopo": escopo, "data_utc": d, "cobertura": "observada", "sensores": 5,
            "pacotes": valor, "hhi_tcp": .14 + .015 * n, "participacao_top_porta_tcp": .23 + .011 * n,
            "hhi_udp": .205 + .01 * n, "participacao_top_porta_udp": .35 + .005 * n,
            "pacotes_porta_udp": medidas["UDP"],
        } for regiao in ("us-east-1", "sa-east-1") for escopo, valor in medidas.items())
    return montar_primitivas(pd.DataFrame(linhas).astype({"pacotes": "Int64", "sensores": "Int64"}))


def test_pareados_invariantes_e_reproducao():
    base = painel()
    atr = preparar_atributos(base, JANELAS)
    alterada, casos, escala = avaliacao.preparar_sinteticos(base, atr, BLOCOS, CONFIG, ["us-east-1"], ESCOPOS)
    _, lote, _ = avaliacao.preparar_sinteticos(base, atr, BLOCOS, CONFIG, ["sa-east-1", "us-east-1"], ESCOPOS)
    pd.testing.assert_frame_equal(casos, lote.loc[lote.regiao.eq("us-east-1")].reset_index(drop=True))
    assert set(casos.tipo) == set(CONFIG["duracoes_sinteticas"])
    assert escala.fim_calibracao_escala.eq("2024-02-05").all()
    assert not alterada.duplicated(["caso_id", "escopo", "data_utc"]).any()
    assert all(casos.inicio_utc >= "2024-02-15")
    assert all(casos.fim_utc <= "2024-02-28")
    assert alterada.pacotes.ge(0).all()
    base = base.assign(data_utc=base.data_utc.dt.strftime("%Y-%m-%d"))
    pares = alterada.merge(base, on=["regiao", "escopo", "data_utc"], suffixes=("_novo", "_orig"))
    assert pares.sensores_novo.equals(pares.sensores_orig)

    comp = pares.loc[pares.tipo.eq("composicao")]
    assert comp.pacotes_total_novo.eq(comp.pacotes_total_orig).all()
    assert comp.pacotes_tcp_novo.le(comp.pacotes_tcp_orig).all()
    assert comp.pacotes_udp_novo.ge(comp.pacotes_udp_orig).all()
    assert comp.mudou_primitiva.eq(comp.pacotes_tcp_novo.lt(comp.pacotes_tcp_orig)).all()
    c = pares.loc[pares.tipo.eq("concentracao")]
    assert c.pacotes_novo.eq(c.pacotes_orig).all()
    c_total = c.loc[c.escopo.eq("TOTAL")]
    assert c_total.hhi_tcp_novo.gt(c_total.hhi_tcp_orig).all()

    serv = pares.loc[pares.tipo.eq("participacao_servico")]
    assert serv.pacotes_udp_novo.eq(serv.pacotes_udp_orig).all()
    assert serv.pacotes_total_novo.eq(serv.pacotes_total_orig).all()
    udp53 = serv.loc[serv.escopo.eq("UDP/53")]
    assert udp53.pacotes_novo.ge(udp53.pacotes_orig).all()
    assert udp53.pacotes_novo.le(udp53.pacotes_porta_udp_orig).all()
    assert serv.loc[serv.escopo.eq("TOTAL"), "hhi_udp_novo"].between(0, 1).all()
    rampas = pares.loc[pares.tipo.eq("rampa") & pares.escopo.eq("TOTAL")].copy()
    rampas["fator"] = rampas.pacotes_novo.astype(float) / rampas.pacotes_orig.astype(float)
    for _, caso in rampas.sort_values("data_utc").groupby("caso_id"):
        assert caso.fator.is_monotonic_increasing


def test_pareia_com_selecao_do_modelo_e_preserva_ausencia(monkeypatch):
    base = painel()
    atr = preparar_atributos(base, JANELAS)
    alterados, casos, _ = avaliacao.preparar_sinteticos(base, atr, BLOCOS, CONFIG, ["us-east-1"], ESCOPOS)
    alterados = alterados.loc[alterados.tipo.eq("rampa") & alterados.escopo.eq("TOTAL")].copy()
    limpos = alterados[avaliacao.CHAVE_ORIGINAL].drop_duplicates().assign(
        modelo_id="teste", estado="disponivel", escore_anomalia=.5, probabilidade_cauda=.5,
    )
    ausente = limpos.index[0]
    limpos.loc[ausente, "escore_anomalia"] = np.nan
    limpos.loc[ausente, "probabilidade_cauda"] = np.nan
    limpos.loc[ausente, "estado"] = "atributos_ausentes"

    def score(bundle, frame):
        assert bundle == "congelado"
        return pd.DataFrame({
            "estado": "disponivel", "escore_anomalia": .9, "probabilidade_cauda": .01,
        }, index=frame.index)

    monkeypatch.setattr(avaliacao, "pontuar_modelo", score)
    resultado = avaliacao.avaliar_sinteticos(
        alterados, casos, limpos, {"teste": "congelado"}, {"id": "ref", "semente": 42}, CONFIG["sinais"],
    )
    assert resultado.loc[resultado.estado_original.eq("atributos_ausentes"), "alerta_injetado_p05"].isna().all()
    pareados, resumidos = avaliacao.resumir_sinteticos(resultado, CONFIG)
    assert not pareados.caso_completo.all()
    assert pareados.loc[~pareados.caso_completo, "alerta_original"].isna().all()
    assert (resumidos.n_casos_completos <= resumidos.n_casos_planejados).all()

