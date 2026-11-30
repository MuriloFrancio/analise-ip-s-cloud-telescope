"""Testes focais de seleção e duração observada da investigação v03."""
import pandas as pd

from experiments.investigacao_if_v03.casos import VARIAVEIS, _caracterizar_atributos, _sequencias, selecionar


def test_selecao_usa_apenas_decisao_candidata_seed42_e_preserva_negativos():
    regioes = ["ap-northeast-3", *[f"r{i}" for i in range(7)]]
    linhas = []
    for i, regiao in enumerate(regioes, 1):
        inicio = pd.Timestamp(2024, 2, i+1)
        for dia in pd.date_range("2024-01-01", "2024-02-29"):
            sinal = dia == inicio or (i == 2 and dia == inicio + pd.Timedelta(days=1))
            taxa = (130 + i) if sinal and i % 2 else (60 - i) if sinal else 100
            linhas.append({
                "regiao": regiao, "escopo": "TOTAL", "data_utc": dia, "periodo": "retrospectivo",
                "semente": 42, "alerta": sinal, "escore_anomalia": .7 + i/100 if sinal else .45,
                "corte_estrito": .65, "hhi_tcp": .01, "hhi_udp": .7 if sinal else .01,
                "distancia_composicao": .3 if sinal else .02, "taxa_por_sensor": taxa,
                "mediana_taxa_15": 100, "sensores": 3, "cobertura": "observada",
            })
    f = pd.DataFrame(linhas)
    pontuacoes = f[["regiao", "escopo", "data_utc", "periodo", "semente", "alerta", "escore_anomalia", "corte_estrito"]]
    outra = pontuacoes.assign(semente=711, alerta=True, escore_anomalia=.98)
    casos = selecionar(f, pd.concat([pontuacoes, outra], ignore_index=True))
    evidencias = casos.merge(f[["regiao", "escopo", "data_utc", "alerta"]], validate="one_to_one")
    assert casos.iloc[0]["regiao"] == "ap-northeast-3"
    assert 6 <= casos.alerta_candidato.sum() <= 10
    assert (casos.alerta_candidato.eq(False)).sum() == 2
    assert evidencias.alerta_candidato.equals(evidencias.alerta)
    assert casos.loc[~casos.alerta_candidato, "caso_referencia"].isin(casos.caso_id).all()


def test_duracao_interrompe_em_lacunas_e_nao_estima_fora_da_janela():
    sinais = pd.Series([True, pd.NA, True, True, False], dtype="boolean")
    assert _sequencias(sinais).tolist() == [1, 0, 2, 2, 0]
    d = pd.DataFrame({
        "caso_id": "V01",
        "deslocamento_dias": list(range(-15, 3)),
        "data_utc": pd.date_range("2024-01-01", periods=18),
        "cobertura": "observada",
    })
    for atributo in VARIAVEIS:
        d[atributo] = [10] * 15 + [17, 18, 19]
    m = _caracterizar_atributos(d).set_index("atributo")
    assert m.at["taxa_por_sensor", "mediana_pre15"] == 10
    assert m.at["taxa_por_sensor", "dias_contiguos_mesmo_lado_iqr"] == 3
    assert m.at["taxa_por_sensor", "duracao_truncada_na_janela"]

