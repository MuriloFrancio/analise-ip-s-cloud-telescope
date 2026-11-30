import pandas as pd
import pytest

from experiments.investigacao_if_v03.dados import _validar_datas, carregar, PRINCIPAL, CONJUNTO


def test_series_assinadas_coorte_candidata_e_p5_estrito():
    d = carregar()
    assert len(d.series) == 16224
    assert not d.series.loc[d.series.cobertura.eq("sem_registro"), ["pacotes", "sensores"]].notna().any().any()
    q = d.decisoes.loc[d.decisoes.periodo.eq("retrospectivo") & d.decisoes.configuracao_id.isin([PRINCIPAL,CONJUNTO])]
    assert set(q.escopo)=={"TOTAL"}
    assert q.groupby("configuracao_id").alerta.count().to_dict()=={PRINCIPAL:754,CONJUNTO:754}
    assert q.groupby("configuracao_id").alerta.sum().to_dict()=={PRINCIPAL:35,CONJUNTO:41}
    n = d.decisoes.loc[d.decisoes.configuracao_id.eq(PRINCIPAL)&d.decisoes.alerta.isna()]
    assert n.escore_anomalia.notna().sum()==46


def test_corte_incluindo_prova_e_invalido():
    q=pd.DataFrame({
        "alerta":[False], "fim_treino_utc":["2024-01-02"], "inicio_reserva_utc":["2024-01-03"],
        "fim_reserva_utc":["2024-02-01"], "inicio_bloco_utc":["2024-02-01"], "fim_bloco_utc":["2024-02-14"],
        "data_utc":["2024-02-01"],
    })
    with pytest.raises(ValueError, match="sobreposição"):
        _validar_datas(q)
    _validar_datas(q.assign(fim_reserva_utc="2024-01-31"))

