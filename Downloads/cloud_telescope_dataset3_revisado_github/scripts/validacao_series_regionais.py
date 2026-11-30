"""Diagnósticos descritivos das séries regionais e dos efeitos de calendário."""

from __future__ import annotations

import numpy as np
import pandas as pd


DEFASAGENS_DIAS = tuple(range(1, 29))
DIAS_HISTORICO_SAZONAL = 56
MINIMO_POR_DIA_DA_SEMANA = 3


def _datas_utc(valores: pd.Series, coluna: str) -> pd.Series:
    datas = pd.to_datetime(valores, errors="raise", utc=True).dt.tz_localize(None)
    if datas.isna().any() or (datas != datas.dt.normalize()).any():
        raise ValueError(f"{coluna} deve conter datas completas à meia-noite UTC")
    return datas


def _series_calendario(painel: pd.DataFrame) -> dict[str, pd.DataFrame]:
    colunas = ["regiao", "dia_utc", "pacotes", "sensores_observados", "cobertura"]
    faltantes = set(colunas) - set(painel.columns)
    if faltantes:
        raise ValueError(f"Colunas ausentes no painel: {sorted(faltantes)}")
    if painel.empty or painel.regiao.isna().any():
        raise ValueError("O painel precisa conter datas e regiões identificadas")
    dados = painel[colunas].copy()
    dados["dia_utc"] = _datas_utc(dados.dia_utc, "dia_utc")
    if dados.duplicated(["regiao", "dia_utc"]).any():
        raise ValueError("O painel contém chaves região-dia repetidas")

    cobertura = dados.cobertura.map({True: True, False: False, "True": True, "False": False})
    if cobertura.isna().any():
        raise ValueError("O painel precisa indicar a cobertura de cada linha")
    medidas = ["pacotes", "sensores_observados"]
    dados[medidas] = dados[medidas].apply(pd.to_numeric, errors="coerce")
    dias_observados = dados.loc[cobertura, medidas]
    if (
        not np.isfinite(dias_observados).all().all()
        or (dias_observados.pacotes < 0).any()
        or (dias_observados.sensores_observados <= 0).any()
        or (dias_observados % 1 != 0).any().any()
    ):
        raise ValueError("Dias observados exigem contagens inteiras e exposição positiva")
    dados.loc[~cobertura, medidas] = np.nan
    calendario = pd.date_range(dados.dia_utc.min(), dados.dia_utc.max(), freq="D")
    return {
        regiao: grupo.set_index("dia_utc")[medidas].reindex(calendario)
        for regiao, grupo in dados.groupby("regiao", sort=True)
    }


def _diagnostico_poisson(observados: pd.DataFrame) -> dict:
    """Ajusta uma taxa por dia da semana com exposição como offset fixo."""
    taxa_semana = observados.groupby(observados.index.dayofweek).transform("sum")
    taxa_semana = taxa_semana.pacotes / taxa_semana.sensores_observados
    media_ajustada = taxa_semana * observados.sensores_observados
    media_positiva = media_ajustada > 0
    contagens = observados.pacotes[media_positiva]
    esperados = media_ajustada[media_positiva]
    niveis = contagens.index.dayofweek.nunique()
    graus_liberdade = len(contagens) - niveis
    pearson = ((contagens - esperados) ** 2 / esperados).sum()
    return {
        "dispersao_pearson_poisson": float(pearson / graus_liberdade) if graus_liberdade else np.nan,
        "gl_pearson_poisson": graus_liberdade,
        "n_dias_poisson": len(contagens),
        "n_dias_media_poisson_zero": int((~media_positiva).sum()),
        "n_dias_semana_poisson": niveis,
    }


def _correlacao_lag(serie: pd.Series, lag: int) -> tuple[int, float]:
    pares = pd.concat([serie, serie.shift(lag)], axis=1).dropna()
    atual, anterior = pares.iloc[:, 0], pares.iloc[:, 1]
    if len(pares) < 3 or atual.nunique() < 2 or anterior.nunique() < 2:
        return len(pares), np.nan
    return len(pares), float(atual.corr(anterior))


def diagnosticar_series(painel: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame, dict]:
    """Resume cobertura, dispersão de contagens e autocorrelação por região."""
    cobertura, autocorrelacao = [], []
    for regiao, serie in _series_calendario(painel).items():
        observados = serie.dropna()
        pacotes = observados.pacotes
        sensores = observados.sensores_observados
        media, variancia = pacotes.mean(), pacotes.var(ddof=1)
        cobertura.append({
            "regiao": regiao,
            "n_dias_calendario": len(serie),
            "n_dias_observados": len(observados),
            "n_dias_sem_cobertura": len(serie) - len(observados),
            "fracao_cobertura": len(observados) / len(serie),
            "n_sensores_dia_observados": int(sensores.sum()),
            "min_sensores_observados": sensores.min(),
            "mediana_sensores_observados": sensores.median(),
            "max_sensores_observados": sensores.max(),
            "media_pacotes": media,
            "variancia_pacotes": variancia,
            "indice_dispersao_bruto": variancia / media if media > 0 else np.nan,
            **_diagnostico_poisson(observados),
        })
        log_taxa = np.log1p(serie.pacotes / serie.sensores_observados)
        for nome, medida in {
            "log_taxa": log_taxa,
            "residuo_ingenuo_7d": log_taxa - log_taxa.shift(7),
        }.items():
            for lag in DEFASAGENS_DIAS:
                pares, correlacao = _correlacao_lag(medida, lag)
                autocorrelacao.append({
                    "regiao": regiao,
                    "serie": nome,
                    "defasagem_dias": lag,
                    "n_pares": pares,
                    "autocorrelacao": correlacao,
                })

    metadados = {
        "calendario": "Dias UTC consecutivos entre os extremos do painel, com lacunas ausentes.",
        "exposicao": (
            "Sensores distintos com registro em cada região-dia. "
            "A duração monitorada depende de metadados de captura."
        ),
        "dispersao_bruta": "Variância amostral dividida pela média dos pacotes nos dias observados.",
        "dispersao_pearson_poisson": (
            "Offset log(sensores), taxa por dia da semana = soma(pacotes)/soma(sensores). "
            "Soma de (y−mu)^2/mu dividida por n−k, com k taxas positivas estimadas. "
            "O cálculo usa grupos com média ajustada positiva. A dispersão pode refletir "
            "tendência, mudanças na composição de sensores e dependência temporal."
        ),
        "autocorrelacao": (
            "Correlação de Pearson em pares válidos a cada lag, com mínimo de 3 pares e variância positiva. "
            "Níveis log(1+pacotes/sensores) e resíduos contra a mesma região sete dias antes."
        ),
        "amostra_efetiva": (
            "A contagem de pares descreve disponibilidade. O tamanho amostral efetivo depende "
            "do estimador, das lacunas e da dependência temporal e entre regiões."
        ),
        "sazonal": {
            "dias_historico": DIAS_HISTORICO_SAZONAL,
            "minimo_por_dia_da_semana": MINIMO_POR_DIA_DA_SEMANA,
            "regra": (
                "Subtrai a mediana histórica por dia da semana, ajustada antes da janela anterior "
                "ao evento. Os efeitos bruto e ajustado usam a mesma janela completa e excluem o dia "
                "do evento. O histórico pode conter efeitos de outros eventos."
            ),
        },
    }
    return pd.DataFrame(cobertura), pd.DataFrame(autocorrelacao), metadados


def _efeito_sazonal(taxa: pd.Series, data: pd.Timestamp, janela: int) -> dict:
    um_dia = pd.Timedelta(days=1)
    amplitude = pd.Timedelta(days=janela)
    inicio_antes = data - amplitude
    antes = taxa.reindex(pd.date_range(inicio_antes, data - um_dia, freq="D"))
    depois = taxa.reindex(pd.date_range(data + um_dia, data + amplitude, freq="D"))
    if antes.isna().any() or depois.isna().any():
        return {"status_sazonal": "janela_painel_incompleta"}

    inicio_historico = inicio_antes - pd.Timedelta(days=DIAS_HISTORICO_SAZONAL)
    historico = taxa.loc[inicio_historico : inicio_antes - um_dia].dropna()
    perfil = historico.groupby(historico.index.dayofweek).agg(["count", "median"])
    dias_usados = antes.index.dayofweek.union(depois.index.dayofweek).unique()
    menor_n = int(perfil["count"].reindex(dias_usados, fill_value=0).min())
    resultado = {
        "n_dias_historico_sazonal": len(historico),
        "menor_n_dia_semana_sazonal": menor_n,
    }
    if menor_n < MINIMO_POR_DIA_DA_SEMANA:
        return {**resultado, "status_sazonal": "historico_sazonal_insuficiente"}

    antes_ajustado = antes - perfil["median"].loc[antes.index.dayofweek].to_numpy()
    depois_ajustado = depois - perfil["median"].loc[depois.index.dayofweek].to_numpy()
    bruto = float(depois.median() - antes.median())
    sazonal = float(depois_ajustado.median() - antes_ajustado.median())
    return {
        **resultado,
        "status_sazonal": "completo",
        "efeito_log_bruto_mesma_amostra": bruto,
        "efeito_log_sazonal": sazonal,
        "delta_ajuste_sazonal": sazonal - bruto,
        "mesmo_sinal": np.sign(bruto) == np.sign(sazonal),
    }


def estimar_efeitos_sazonais(painel: pd.DataFrame, comparacoes: pd.DataFrame) -> pd.DataFrame:
    """Compara o efeito bruto ao efeito ajustado na mesma janela regional completa."""
    requeridas = {"evento_id", "regiao_aws", "escopo_trafego", "data_evento", "janela_dias", "status"}
    faltantes = requeridas - set(comparacoes.columns)
    if faltantes:
        raise ValueError(f"Colunas ausentes nas comparações: {sorted(faltantes)}")
    series = {
        regiao: np.log1p(serie.pacotes / serie.sensores_observados)
        for regiao, serie in _series_calendario(painel).items()
    }
    datas = _datas_utc(comparacoes.data_evento, "data_evento")
    janelas = pd.to_numeric(comparacoes.janela_dias, errors="raise")
    if not np.isfinite(janelas).all() or (janelas < 1).any() or (janelas % 1 != 0).any():
        raise ValueError("janela_dias deve conter números inteiros positivos")

    ajustes, cache = [], {}
    for linha, data, janela in zip(comparacoes.itertuples(index=False), datas, janelas):
        if linha.escopo_trafego != "REGIONAL_TOTAL":
            ajuste = {"status_sazonal": "escopo_sem_serie_regional"}
        elif linha.status != "completo":
            ajuste = {"status_sazonal": "janela_original_incompleta"}
        elif linha.regiao_aws not in series:
            ajuste = {"status_sazonal": "regiao_ausente"}
        else:
            chave = linha.regiao_aws, data, int(janela)
            if chave not in cache:
                cache[chave] = _efeito_sazonal(series[linha.regiao_aws], data, int(janela))
            ajuste = cache[chave]
        ajustes.append(ajuste)

    colunas = {
        "status_sazonal": "string",
        "n_dias_historico_sazonal": "Int64",
        "menor_n_dia_semana_sazonal": "Int64",
        "efeito_log_bruto_mesma_amostra": "float64",
        "efeito_log_sazonal": "float64",
        "delta_ajuste_sazonal": "float64",
        "mesmo_sinal": "boolean",
    }
    ajustado = pd.DataFrame(ajustes, index=comparacoes.index, columns=list(colunas))
    return pd.concat([comparacoes, ajustado.astype(colunas)], axis=1)
