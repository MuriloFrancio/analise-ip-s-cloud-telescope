from pathlib import Path
from tempfile import TemporaryDirectory

import pandas as pd
import pytest

from cloud_telescope.estudo_regional import selecao


INICIO, FIM = "2023-12-01", "2024-02-29"
ESCOPO = ["TOTAL", "TCP", "UDP", "ICMP"]
REGIOES = ["ap-east-1", "ap-northeast-1", "me-south-1", "sa-east-1", "us-east-1"]


def _quadros():
    series = pd.MultiIndex.from_product(
        [REGIOES, pd.date_range(INICIO, FIM).strftime("%Y-%m-%d"), ESCOPO],
        names=selecao.CHAVE_SERIE,
    ).to_frame(index=False)
    series["cobertura"], series["sensores"], series["pacotes"] = "observada", 1, 0
    ifs = pd.DataFrame({"regiao": REGIOES, selecao.EPISODIOS_IF: True})
    geos = pd.DataFrame({
        "regiao": REGIOES, "disponivel_origem_ip": True, "disponivel_origem_prefixo24": True,
        "disponivel_pais_asn_historico": False, "disponivel_vinculo_origem_servico": False,
    })
    eventos = pd.DataFrame(
        [
            ["E1", "2024-01-15", 0, "Brasil", "[]", "[]", "[]"],
            ["E2", "2024-01-15", 1, "", "[]", "[]", "[]"],
            ["E3", "2023-11-20", 0, "Bahrein", "[]", "[]", '[{"regiao_aws":"me-south-1"}]'],
        ],
        columns=selecao.COLUNAS_EVENTO,
    )
    return series, ifs, eventos, geos


def test_selecao_usa_datas_distintas_e_nao_valores_dos_pacotes():
    args = _quadros()
    comparacao, decisao = selecao.avaliar_regioes(*args, INICIO, FIM)
    linha = comparacao.loc[comparacao.regiao.eq("me-south-1")].iloc[0]
    assert decisao["regiao_piloto"] == "me-south-1"
    assert decisao["regioes_transferencia_inicial"] == ["sa-east-1", "ap-east-1"]
    assert decisao["regioes_transferencia_demais"] == ["ap-northeast-1", "us-east-1"]
    assert linha.n_dias_conjuntos_validos_if == 91
    assert linha.n_eventos_referencia_com_controles_minimos == 2
    assert linha.n_datas_referencia_com_controles_minimos == 1
    assert linha.n_eventos_referencia_antes_if == 1
    assert linha.n_hipoteses_documentais_destino_fora_if == 1
    assert comparacao.n_hipoteses_documentais_destino_referencia_if.sum() == 0
    args[0]["pacotes"] = range(len(args[0]))
    depois, _ = selecao.avaliar_regioes(*args, INICIO, FIM)
    pd.testing.assert_frame_equal(depois, comparacao)


def test_sensor_ausente_reduz_cobertura_e_indisponibilidade_if_e_booleana():
    series, ifs, eventos, geos = _quadros()
    lacuna = series.regiao.eq("me-south-1") & series.data_utc.eq("2024-01-14") & series.escopo.eq("TCP")
    series.loc[lacuna, "sensores"] = 0
    ifs.loc[ifs.regiao.eq("sa-east-1"), selecao.EPISODIOS_IF] = False
    comparacao, decisao = selecao.avaliar_regioes(series, ifs, eventos, geos, INICIO, FIM)
    por_regiao = comparacao.set_index("regiao")
    assert decisao["regiao_piloto"] == "ap-east-1"
    assert decisao["regioes_transferencia_inicial"] == ["us-east-1", "ap-northeast-1"]
    assert por_regiao.at["me-south-1", "motivos_inelegibilidade"] == "sem_referencia_com_janela_completa"
    assert por_regiao.at["sa-east-1", "motivos_inelegibilidade"] == "sem_episodio_if_publicado"


def test_exige_serie_da_porta_exata_e_nao_associa_pais_ao_destino():
    series, ifs, eventos, geos = _quadros()
    eventos.loc[eventos.evento_id.eq("E1"), "servicos_documentados"] = '["TCP/8443"]'
    servicos = series.loc[series.regiao.eq("us-east-1") & series.escopo.eq("TCP")].copy()
    servicos["escopo"] = "TCP/8443"
    comparacao, decisao = selecao.avaliar_regioes(
        series, ifs, eventos, geos, INICIO, FIM, series_servicos=servicos,
    )
    assert decisao["regiao_piloto"] == "us-east-1"
    por_regiao = comparacao.set_index("regiao")
    assert por_regiao.at["sa-east-1", "n_eventos_com_pais_contextual_referencia_if"] == 1
    assert por_regiao.at["sa-east-1", "n_eventos_escopo_explicito_com_janela_base"] == 0
    assert por_regiao.at["us-east-1", "n_eventos_escopo_explicito_com_janela_base"] == 1


def test_placebo_no_mesmo_dia_da_semana_raio_e_sem_sobrepor():
    ancora = pd.Timestamp("2024-01-22")
    centros = {ancora + pd.Timedelta(days=d) for d in [-49, -42, -6, 0, 1, 7, 14, 42, 49]}
    vizinha = ancora + pd.Timedelta(days=7)
    refs = {ancora, vizinha}
    controles = selecao._contar_controles(centros, refs, horizonte=7, raio=42)
    assert {(c - ancora).days for c in controles[ancora]} == {-42, 42}


def test_publicacao_aguarda_auditoria_geografica():
    with TemporaryDirectory() as temporario:
        raiz = Path(temporario)
        with pytest.raises(FileNotFoundError, match=selecao.GATE_A):
            selecao.selecionar(raiz, raiz / "fase_a", raiz / "fase_b")
        assert not (raiz / "fase_b").exists()

