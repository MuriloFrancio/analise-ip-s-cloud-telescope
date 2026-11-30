"""Atributos região-dia do Experimento 5, disponíveis na véspera do alvo UTC."""

from __future__ import annotations

import numpy as np
import pandas as pd
from sklearn.ensemble import IsolationForest
from sklearn.impute import SimpleImputer
from sklearn.pipeline import make_pipeline

from preparar_series_temporais import produzir_features, validar_base
from treinar_isolation_forest import BASE_FEATURES


ATRIBUTOS_TRAFEGO = (
    'log_taxa_lag_1', 'log_taxa_lag_7',
    'log_mediana_taxa_7d', 'log_mediana_taxa_15d',
    'variacao_log_taxa_lag_1', 'z_robusto_taxa_lag_1',
    'dia_semana_seno', 'dia_semana_cosseno',
)
ATRIBUTOS_IF = ('escore_if_lag_1',)

COLUNAS_CONTAGEM = ('pacotes', 'sensores_observados')
MINIMO_HISTORICO_7 = 5
MINIMO_HISTORICO_15 = 10
MINIMO_DATAS_IF = 14
ARVORES_IF = 100


def _historico_diario(painel):
    chaves = ['regiao', 'dia_utc']
    colunas = chaves + list(COLUNAS_CONTAGEM)
    faltantes = set(colunas) - set(painel.columns)
    if faltantes:
        raise ValueError(f'Colunas ausentes no painel: {sorted(faltantes)}')
    if painel.empty or painel.regiao.isna().any():
        raise ValueError('O painel precisa conter datas e regiões identificadas.')

    base = painel[colunas].copy()
    datas = pd.to_datetime(base.dia_utc, errors='raise', utc=True).dt.tz_localize(None)
    if datas.isna().any() or (datas != datas.dt.normalize()).any():
        raise ValueError('dia_utc precisa conter datas diárias à meia-noite UTC.')
    base['dia_utc'] = datas
    if 'cobertura' in painel:
        observados = painel.cobertura.map({True: True, False: False, 'True': True, 'False': False})
        if observados.isna().any():
            raise ValueError('O painel precisa indicar a cobertura de cada linha.')
    else:
        observados = pd.to_numeric(base.sensores_observados, errors='raise').gt(0)
    medidas = list(COLUNAS_CONTAGEM)
    base[medidas] = base[medidas].apply(pd.to_numeric, errors='raise')
    contagens = base.loc[observados, medidas]
    if (
        not np.isfinite(contagens).all().all()
        or contagens.isna().any().any()
        or (contagens.pacotes < 0).any()
        or (contagens.sensores_observados <= 0).any()
        or (contagens % 1 != 0).any().any()
    ):
        raise ValueError('Dias cobertos exigem contagens inteiras e exposição positiva.')
    base.loc[~observados, medidas] = np.nan

    # Reusa a grade calendário, o MAD e os cortes de histórico do piloto regional.
    # As partições legadas calculadas pela função são descartadas nesta etapa.
    inicio, fim = datas.min(), datas.max()
    completo, _ = produzir_features(
        validar_base(base), inicio, fim, MINIMO_HISTORICO_7, MINIMO_HISTORICO_15,
        inicio, fim, fim,
    )
    completo['dia_utc'] = pd.to_datetime(completo.dia_utc, format='%Y-%m-%d')
    return completo.drop(columns='particao')


def _pontuar_historico(completo, semente):
    elegiveis = completo.loc[completo.elegivel_modelo, ['regiao', 'dia_utc', *BASE_FEATURES]].copy()
    elegiveis = elegiveis.sort_values(['dia_utc', 'regiao'])
    elegiveis['z_robusto_15'] = elegiveis.z_robusto_15.clip(-30, 30)
    inicio_semana = elegiveis.dia_utc - pd.to_timedelta(elegiveis.dia_utc.dt.dayofweek, unit='D')
    escore = pd.Series(np.nan, index=completo.index, dtype=float)
    max_treino = pd.Series(pd.NaT, index=completo.index, dtype='datetime64[ns]')
    resumo_treinos = []

    for segunda, semana in elegiveis.groupby(inicio_semana, sort=True):
        treino = elegiveis.loc[elegiveis.dia_utc.lt(segunda)]
        n_datas = treino.dia_utc.nunique()
        if n_datas < MINIMO_DATAS_IF:
            continue
        modelo = make_pipeline(
            SimpleImputer(strategy='median', keep_empty_features=True),
            IsolationForest(
                n_estimators=ARVORES_IF, max_samples='auto', contamination='auto',
                random_state=semente, n_jobs=1,
            ),
        )
        modelo.fit(treino[BASE_FEATURES])
        ultima_data = treino.dia_utc.max()
        escore.loc[semana.index] = -modelo.score_samples(semana[BASE_FEATURES])
        max_treino.loc[semana.index] = ultima_data
        resumo_treinos.append({
            'inicio_semana_utc': segunda.strftime('%Y-%m-%d'),
            'data_max_treino': ultima_data.strftime('%Y-%m-%d'),
            'dias_treino': int(n_datas),
            'linhas_treino': len(treino),
            'linhas_pontuadas': len(semana),
        })
    return escore, max_treino, resumo_treinos


def _atributos_atrasados(completo, escore, max_treino):
    completo = completo.assign(
        escore_if=escore,
        data_max_treino_if=max_treino,
        data_escore_if=completo.dia_utc.where(escore.notna()),
        data_com_taxa=completo.dia_utc.where(completo.pacotes_por_sensor.notna()),
    )
    regioes = completo.groupby('regiao', sort=False)
    resultado = pd.DataFrame({
        'regiao': completo.regiao,
        'data_alvo': completo.dia_utc,
        'data_origem': completo.dia_utc - pd.Timedelta(days=1),
        'taxa_observada': completo.pacotes_por_sensor,
        'alvo_log': completo.log_pacotes_por_sensor,
        'mediana_movel_taxa': completo.mediana_7_anterior,
        'log_taxa_lag_1': regioes.log_pacotes_por_sensor.shift(1),
        'log_taxa_lag_7': regioes.log_pacotes_por_sensor.shift(7),
        'log_mediana_taxa_7d': completo.log_mediana_7_anterior,
        'log_mediana_taxa_15d': completo.log_mediana_15_anterior,
        'variacao_log_taxa_lag_1': regioes.mudanca_log_ontem.shift(1),
        'z_robusto_taxa_lag_1': regioes.z_robusto_15.shift(1).clip(-30, 30),
        'escore_if_lag_1': regioes.escore_if.shift(1),
        'data_escore_if': regioes.data_escore_if.shift(1),
        'data_max_treino_if': regioes.data_max_treino_if.shift(1),
    })
    angulo = 2 * np.pi * resultado.data_alvo.dt.dayofweek / 7
    resultado['dia_semana_seno'] = np.sin(angulo)
    resultado['dia_semana_cosseno'] = np.cos(angulo)

    ultima_observacao = regioes.data_com_taxa.ffill().groupby(completo.regiao, sort=False).shift(1)
    usa_mediana = resultado[['log_mediana_taxa_7d', 'log_mediana_taxa_15d']].notna().any(axis=1)
    datas_utilizadas = pd.concat([
        regioes.data_com_taxa.shift(1),
        regioes.data_com_taxa.shift(7),
        ultima_observacao.where(usa_mediana),
    ], axis=1)
    resultado['data_max_trafego_atributos'] = datas_utilizadas.max(axis=1)
    return resultado


def preparar_atributos(painel: pd.DataFrame, *, semente=42) -> tuple[pd.DataFrame, dict]:
    """Calcula atributos e escores históricos a partir das contagens brutas do painel."""
    completo = _historico_diario(painel)
    escore, max_treino, treinos = _pontuar_historico(completo, semente)
    resultado = _atributos_atrasados(completo, escore, max_treino)
    metadados = {
        'atributos_trafego': list(ATRIBUTOS_TRAFEGO),
        'atributos_if': list(ATRIBUTOS_IF),
        'alvo': 'log(1 + pacotes do dia alvo / sensores identificados no dia alvo)',
        'origem': 'Fechamento do dia UTC anterior ao alvo. Dados ausentes permanecem ausentes por dia.',
        'mediana_movel_taxa': 'Mediana da taxa em até 7 dias antes do alvo, com pelo menos 5 dias observados.',
        'historico_minimo_por_janela': {'7': MINIMO_HISTORICO_7, '15': MINIMO_HISTORICO_15},
        'if': {
            'ajuste': 'Modelo regional compartilhado. Reajuste toda segunda UTC com dados anteriores à segunda.',
            'caracteristicas_ajuste': list(BASE_FEATURES),
            'imputacao': 'Medianas ajustadas exclusivamente nos candidatos de treino de cada refit.',
            'pontuacao': 'Oposto de score_samples. O atributo usa a pontuação da véspera do alvo.',
            'min_dias_elegiveis_treino': MINIMO_DATAS_IF,
            'arvores': ARVORES_IF,
            'max_samples': 'auto',
            'contamination': 'auto',
            'semente': int(semente),
            'treinos': treinos,
            'n_linhas_com_escore_como_atributo': int(resultado.escore_if_lag_1.notna().sum()),
        },
    }
    return resultado, metadados
