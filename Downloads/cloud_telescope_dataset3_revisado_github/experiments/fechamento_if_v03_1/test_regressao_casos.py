"""Regression for scalar medians in the 03.1 candidate case export."""
import pandas as pd
import pytest
from pandas.api.types import is_numeric_dtype

from experiments.investigacao_if_v03.casos import (
    ID_AB, ID_CAND, VARIAVEIS, _caracterizar_atributos, _fichas,
)


def exemplo():
    q = pd.DataFrame({
        "caso_id":"T01", "cobertura":"observada", "deslocamento_dias":range(-15,1),
        "data_utc":pd.date_range("2024-02-01",periods=16),
    })
    for k in VARIAVEIS:
        q[k] = [5.] * 15 + [6.]
    q["prop_tcp"] = [.7] * 15 + [.62]
    q["prop_udp"] = [.2] * 15 + [.25]
    q["prop_icmp"] = [.1] * 15 + [.13]
    q["taxa_por_sensor"] = [180.] * 15 + [220.]
    return q


def test_chaves_unicas_para_todas_as_variaveis_e_descritores_numericos():
    q = exemplo()
    atributos = _caracterizar_atributos(q)
    assert len(VARIAVEIS) == len(set(VARIAVEIS))
    assert len(atributos) == len(VARIAVEIS)
    assert not atributos.duplicated(["caso_id","atributo"]).any()
    assert all(is_numeric_dtype(atributos[k]) for k in ["valor","mediana_pre15","q25_pre15","q75_pre15"])
    v = atributos.set_index("atributo",verify_integrity=True)
    assert v.at["prop_udp","mediana_pre15"] == pytest.approx(.2)
    assert v.at["prop_icmp","mediana_pre15"] == pytest.approx(.1)
    assert v.at["prop_udp","valor"] == pytest.approx(.25)
    repetida=pd.concat([q,q[["prop_udp"]]],axis=1)
    with pytest.raises(ValueError,match="únicas"):
        _caracterizar_atributos(repetida)


def test_ficha_exporta_mediana_escalar_e_transcreve_decisoes():
    q = exemplo()
    dia = q.data_utc.iloc[-1]
    chave = {"regiao":"ap-northeast-3","escopo":"TOTAL","data_utc":dia}
    casos = pd.DataFrame([dict(chave,caso_id="T01",alerta_candidato=True)])
    atributos = _caracterizar_atributos(q)
    decisao = pd.DataFrame([
        dict(chave,configuracao_id=modo,modelo_id=modo,alerta=alerta,escore_anomalia=escore,
             corte_estrito=.5,cauda=cauda,n_reserva=28,reserva_de="2023-12-20",
             reserva_ate="2024-01-16",fim_treino_utc="2023-12-19")
        for modo,alerta,escore,cauda in [(ID_CAND,True,.6,1/29),(ID_AB,False,.45,.14)]
    ])
    sementes = pd.DataFrame([dict(chave,alerta=a) for a in (True,True,False)])
    portas = pd.DataFrame(columns=["caso_id","protocolo","posicao"])
    flags = pd.DataFrame([{"caso_id":"T01","denominador_conferido":False}])
    sens = pd.DataFrame(columns=["caso_id","familia_substituida","alertas_suprimidos"])
    f = _fichas(casos,q,atributos,decisao,sementes,portas,flags,sens).iloc[0]
    assert f.mediana_proporcao_udp_pre15 == pytest.approx(.2)
    assert f.mediana_proporcao_icmp_pre15 == pytest.approx(.1)
    assert f.desvio_percentual_taxa == pytest.approx(100*(220/180-1))
    assert f.escore == .6 and f.corte_estrito == .5 and f.cauda == pytest.approx(1/29)
    assert f.alerta_candidato and not f.ab_alerta
    assert f.sementes_com_alerta == 2
    invalida = pd.concat([atributos,atributos.iloc[:1]],ignore_index=True)
    with pytest.raises(ValueError,match="duplicate"):
        _fichas(casos,q,invalida,decisao,sementes,portas,flags,sens)

