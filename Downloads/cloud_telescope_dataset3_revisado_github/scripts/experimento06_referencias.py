"""Referências cronológicas Poisson e binomial negativa para contagens regionais."""

from __future__ import annotations

import warnings

import numpy as np
import pandas as pd
import scipy
from scipy.stats import nbinom, poisson
import statsmodels
import statsmodels.api as sm
from threadpoolctl import threadpool_limits


MINIMO_DATAS_TREINO = 21
MODELOS = ('poisson', 'nb')
CHAVES = ['regiao', 'data_utc', 'escopo']
MEDIDAS = ['pacotes', 'sensores']
COLUNAS_PONTUACAO = ('mu', 'residuo_log', 'residuo_pearson', 'neg_log_score')
FALHAS_AJUSTE = (ValueError, np.linalg.LinAlgError, FloatingPointError, OverflowError, ZeroDivisionError)
DIAGNOSTICO_SEM_AJUSTE = {
    'alpha_nb': np.nan, 'alpha_nb_inicial_momentos': np.nan,
    'log_verossimilhanca_poisson_treino': np.nan, 'log_verossimilhanca_nb_treino': np.nan,
    'aic_poisson_treino': np.nan, 'aic_nb_treino': np.nan,
    'avisos_poisson': '', 'avisos_nb': '',
    'erro_poisson': '', 'erro_nb_ml': '', 'erro_nb_glm': '',
}


def _preparar_painel(painel):
    faltantes = set(CHAVES + MEDIDAS) - set(painel)
    if faltantes:
        raise ValueError(f'Colunas ausentes no painel de contagens: {sorted(faltantes)}')
    dados = painel.copy()
    datas = pd.to_datetime(dados.data_utc, errors='raise', utc=True).dt.tz_localize(None)
    if (datas != datas.dt.normalize()).any():
        raise ValueError('data_utc exige datas diárias à meia-noite UTC.')
    dados['data_utc'] = datas
    if dados.empty or dados[CHAVES].isna().any().any() or dados.duplicated(CHAVES).any():
        raise ValueError('O painel precisa conter chaves únicas de região, data e escopo.')
    dados[MEDIDAS] = dados[MEDIDAS].apply(pd.to_numeric, errors='raise').astype(float)
    valores = dados[MEDIDAS].to_numpy().ravel()
    presentes = valores[~np.isnan(valores)]
    if not np.isfinite(presentes).all() or (presentes < 0).any() or (presentes % 1 != 0).any():
        raise ValueError('Pacotes e sensores presentes devem ser contagens inteiras não negativas.')

    dados = dados.sort_values(['escopo', 'data_utc', 'regiao']).reset_index(drop=True)
    dados['bloco_contagem'] = dados.data_utc - pd.to_timedelta(dados.data_utc.dt.dayofweek, unit='D')
    dados['periodo_contagem'] = np.select(
        [dados.data_utc.lt('2024-02-01'), dados.data_utc.lt('2024-03-01'), dados.data_utc.lt('2024-04-01')],
        ['desenvolvimento', 'fevereiro', 'marco_parcial'], default='posterior',
    )
    dados['data_max_treino_contagem'] = pd.NaT
    dados['alpha_nb'] = np.nan
    for modelo in MODELOS:
        for medida in COLUNAS_PONTUACAO:
            dados[f'{medida}_{modelo}'] = np.nan
        dados[f'pi90_{modelo}_lo'] = np.nan
        dados[f'pi90_{modelo}_hi'] = np.nan
        dados[f'estado_{modelo}'] = np.where(dados.sensores.gt(0), 'sem_ajuste', 'sem_exposicao')
    return dados


def _matriz(dados, regioes, dias_semana):
    regiao = dados.regiao.to_numpy()[:, None] == regioes[1:]
    dia_semana = dados.data_utc.dt.dayofweek.to_numpy()[:, None] == dias_semana[1:]
    return np.column_stack((np.ones(len(dados)), regiao, dia_semana))


def _avisos(capturados):
    return '|'.join(sorted({aviso.category.__name__ for aviso in capturados}))


def _discreta_nb(y, x, exposicao, inicio):
    return sm.NegativeBinomial(y, x, exposure=exposicao, loglike_method='nb2').fit(
        start_params=inicio, method='lbfgs', maxiter=500, disp=False, skip_hessian=True,
    )


def _ajustar_modelos(y, x, exposicao):
    diagnostico = {
        **DIAGNOSTICO_SEM_AJUSTE,
        'estado_poisson': 'falha_ajuste', 'estado_nb': 'poisson_indisponivel',
    }
    with warnings.catch_warnings(record=True) as emitidos:
        warnings.simplefilter('always')
        try:
            ajuste_poisson = sm.GLM(y, x, family=sm.families.Poisson(), exposure=exposicao).fit()
        except FALHAS_AJUSTE as erro:
            diagnostico['erro_poisson'] = type(erro).__name__
            ajuste_poisson = None
    diagnostico['avisos_poisson'] = _avisos(emitidos)
    if ajuste_poisson is None or not ajuste_poisson.converged or not np.isfinite(ajuste_poisson.params).all():
        if ajuste_poisson is not None:
            diagnostico['estado_poisson'] = 'sem_convergencia'
        return {}, diagnostico

    mu = ajuste_poisson.fittedvalues
    if not np.isfinite(mu).all() or (mu <= 0).any():
        diagnostico['estado_poisson'] = 'media_invalida'
        return {}, diagnostico
    # O momento residual serve como ponto de partida e como fallback de estimação.
    alfa_inicial = float(np.clip(np.sum((y - mu) ** 2 - y) / np.sum(mu ** 2), 1e-6, 1e4))
    diagnostico.update({
        'estado_poisson': 'ajustado', 'alpha_nb_inicial_momentos': alfa_inicial,
        'log_verossimilhanca_poisson_treino': float(ajuste_poisson.llf),
        'aic_poisson_treino': float(ajuste_poisson.aic),
        'estado_nb': 'sem_convergencia',
    })
    modelos = {'poisson': ajuste_poisson}
    with warnings.catch_warnings(record=True) as emitidos:
        warnings.simplefilter('always')
        try:
            nb = _discreta_nb(y, x, exposicao, np.r_[ajuste_poisson.params, alfa_inicial])
            convergiu = bool(nb.mle_retvals['converged'])
            valido = np.isfinite(nb.params).all() and nb.params[-1] > 0 and np.isfinite(nb.llf)
            if convergiu and valido:
                modelos['nb'] = nb
                diagnostico.update({
                    'estado_nb': 'ajustado_ml', 'alpha_nb': float(nb.params[-1]),
                    'log_verossimilhanca_nb_treino': float(nb.llf),
                    'aic_nb_treino': float(nb.aic),
                })
        except FALHAS_AJUSTE as erro:
            diagnostico['erro_nb_ml'] = type(erro).__name__

        if 'nb' not in modelos:
            # Reutiliza o mesmo prefixo e desenho. Registra a mudança de estimador.
            try:
                nb = sm.GLM(y, x, family=sm.families.NegativeBinomial(alpha=alfa_inicial),
                            exposure=exposicao).fit()
                if nb.converged and np.isfinite(nb.params).all() and np.isfinite(nb.llf):
                    modelos['nb'] = nb
                    diagnostico.update({
                        'estado_nb': 'ajustado_glm_alpha_momentos', 'alpha_nb': alfa_inicial,
                        'log_verossimilhanca_nb_treino': float(nb.llf),
                    })
            except FALHAS_AJUSTE as erro:
                diagnostico['erro_nb_glm'] = type(erro).__name__
                diagnostico['estado_nb'] = 'falha_ajuste'
    diagnostico['avisos_nb'] = _avisos(emitidos)
    return modelos, diagnostico


def _pontuar_semana(dados, prova, ajuste, modelo, matriz, alpha):
    y = prova.pacotes.to_numpy()
    sensores = prova.sensores.to_numpy()
    mu = ajuste.predict(matriz, exposure=sensores)
    valido = np.isfinite(mu) & (mu > 0)
    dados.loc[prova.index[~valido], f'estado_{modelo}'] = 'media_invalida'
    y, sensores, mu, linhas = y[valido], sensores[valido], mu[valido], prova.index[valido]
    if modelo == 'poisson':
        distribuicao = poisson(mu)
        variancia = mu
    else:
        distribuicao = nbinom(1 / alpha, 1 / (1 + alpha * mu))
        variancia = mu + alpha * mu ** 2
        dados.loc[linhas, 'alpha_nb'] = alpha
    dados.loc[linhas, f'mu_{modelo}'] = mu
    dados.loc[linhas, f'pi90_{modelo}_lo'] = distribuicao.ppf(.05)
    dados.loc[linhas, f'pi90_{modelo}_hi'] = distribuicao.ppf(.95)
    observados = np.isfinite(y)
    dados.loc[linhas[observados], f'neg_log_score_{modelo}'] = -distribuicao.logpmf(y)[observados]
    dados.loc[linhas, f'residuo_log_{modelo}'] = np.log1p(y / sensores) - np.log1p(mu / sensores)
    dados.loc[linhas, f'residuo_pearson_{modelo}'] = (y - mu) / np.sqrt(variancia)
    return linhas


def _ajustar_semana(dados, grupo, escopo, segunda, prova):
    anterior = grupo.data_utc.lt(segunda) & grupo.sensores.gt(0) & grupo.pacotes.notna()
    historico = grupo.loc[anterior]
    positivos = historico.loc[historico.pacotes.gt(0)]
    regioes = np.sort(positivos.regiao.unique())
    dias_semana = np.sort(positivos.data_utc.dt.dayofweek.unique())
    mascara_suporte = historico.regiao.isin(regioes) & historico.data_utc.dt.dayofweek.isin(dias_semana)
    treino = historico.loc[mascara_suporte]
    exposicao_valida = prova.sensores.gt(0)
    prova_valida = prova.loc[exposicao_valida]
    ultima_data = treino.data_utc.max()
    max_treino = None if pd.isna(ultima_data) else ultima_data
    n_datas = treino.data_utc.nunique()
    diagnostico = {
        'escopo': escopo, 'bloco_contagem': segunda,
        'data_inicio_treino': treino.data_utc.min(), 'data_max_treino_contagem': max_treino,
        'n_regiao_dias_historico': len(historico), 'n_datas_historico': historico.data_utc.nunique(),
        'n_regiao_dias_treino': len(treino), 'n_datas_treino': n_datas,
        'n_regioes_treino': len(regioes), 'n_dias_semana_treino': len(dias_semana),
        'n_regiao_dias_excluidos_nivel_sem_contagem_positiva': len(historico) - len(treino),
        'n_regiao_dias_exposicao_valida': len(prova_valida),
        'n_regiao_dias_exposicao_com_suporte': 0, 'n_regiao_dias_mu_poisson': 0, 'n_regiao_dias_mu_nb': 0,
        'statsmodels': statsmodels.__version__, 'scipy': scipy.__version__,
    }
    estado = None
    if historico.data_utc.nunique() < MINIMO_DATAS_TREINO:
        estado = 'historico_insuficiente'
    elif positivos.empty:
        estado = 'historico_sem_contagem_positiva'
    elif n_datas < MINIMO_DATAS_TREINO:
        estado = 'historico_insuficiente_apos_exclusao_niveis'
    else:
        desenho = _matriz(treino, regioes, dias_semana)
        if np.linalg.matrix_rank(desenho) < desenho.shape[1]:
            estado = 'desenho_sem_posto_completo'
    if estado:
        dados.loc[prova_valida.index, ['estado_poisson', 'estado_nb']] = estado
        return {**diagnostico, **DIAGNOSTICO_SEM_AJUSTE, 'estado_poisson': estado, 'estado_nb': estado}

    modelos, meta = _ajustar_modelos(treino.pacotes.to_numpy(), desenho, treino.sensores.to_numpy())
    dados.loc[prova_valida.index, 'estado_poisson'] = meta['estado_poisson']
    dados.loc[prova_valida.index, 'estado_nb'] = meta['estado_nb']
    suportados = prova_valida.regiao.isin(regioes) & prova_valida.data_utc.dt.dayofweek.isin(dias_semana)
    dados.loc[prova_valida.index[~suportados], ['estado_poisson', 'estado_nb']] = 'nivel_sem_contagem_positiva_no_treino'
    prova_valida = prova_valida.loc[suportados]
    diagnostico['n_regiao_dias_exposicao_com_suporte'] = len(prova_valida)
    if len(prova_valida):
        matriz_prova = _matriz(prova_valida, regioes, dias_semana)
        for modelo, ajuste in modelos.items():
            linhas = _pontuar_semana(dados, prova_valida, ajuste, modelo, matriz_prova, meta['alpha_nb'])
            dados.loc[linhas, 'data_max_treino_contagem'] = max_treino
            diagnostico[f'n_regiao_dias_mu_{modelo}'] = len(linhas)
    return {**diagnostico, **meta}


def _media_diaria(dados, valores):
    return float(valores.groupby(dados.data_utc).mean().mean())


def _comparar(grupo, escopo, periodo):
    observados = grupo.pacotes.notna() & grupo.sensores.gt(0)
    escores_finitos = np.isfinite(grupo[['neg_log_score_poisson', 'neg_log_score_nb']]).all(axis=1)
    pares = grupo.loc[observados & escores_finitos]
    limites = [f'pi90_{modelo}_{lado}' for modelo in MODELOS for lado in ('lo', 'hi')]
    com_intervalos = pares.loc[np.isfinite(pares[limites]).all(axis=1)]
    comparacao = {
        'escopo': escopo, 'periodo': periodo,
        'n_regiao_dias_observados': int(observados.sum()),
        'n_regiao_dias_poisson': int((observados & np.isfinite(grupo.neg_log_score_poisson)).sum()),
        'n_regiao_dias_nb': int((observados & np.isfinite(grupo.neg_log_score_nb)).sum()),
        'n_regiao_dias': len(pares), 'n_datas': pares.data_utc.nunique(),
        'n_blocos': pares.bloco_contagem.nunique(),
        'n_regiao_dias_pi90': len(com_intervalos),
        'n_regiao_dias_nb_alpha_momentos': int(pares.estado_nb.eq('ajustado_glm_alpha_momentos').sum()),
    }
    for modelo in MODELOS:
        erro = pares.pacotes - pares[f'mu_{modelo}']
        massa_prevista = pares[f'mu_{modelo}'].sum()
        cobertura = com_intervalos.pacotes.between(
            com_intervalos[f'pi90_{modelo}_lo'], com_intervalos[f'pi90_{modelo}_hi'],
        )
        largura = com_intervalos[f'pi90_{modelo}_hi'] - com_intervalos[f'pi90_{modelo}_lo']
        dispersao = pares[f'residuo_pearson_{modelo}'] ** 2
        comparacao.update({
            f'neg_log_score_{modelo}': _media_diaria(pares, pares[f'neg_log_score_{modelo}']),
            f'mae_pacotes_{modelo}': _media_diaria(pares, erro.abs()),
            f'mae_taxa_{modelo}': _media_diaria(pares, erro.abs() / pares.sensores),
            f'mae_log_{modelo}': _media_diaria(pares, pares[f'residuo_log_{modelo}'].abs()),
            f'dispersao_pearson_{modelo}': _media_diaria(pares, dispersao),
            f'razao_observado_esperado_{modelo}': pares.pacotes.sum() / massa_prevista if massa_prevista > 0 else np.nan,
            f'cobertura_pi90_{modelo}': _media_diaria(com_intervalos, cobertura),
            f'largura_pi90_taxa_{modelo}': _media_diaria(com_intervalos, largura / com_intervalos.sensores),
        })
    ganho = pares.neg_log_score_poisson - pares.neg_log_score_nb
    ganho_dia = pares.assign(ganho=ganho).groupby(['bloco_contagem', 'data_utc']).ganho.mean()
    ganho_blocos = ganho_dia.groupby(level='bloco_contagem').mean()
    comparacao.update({
        'ganho_neg_log_score_nb': _media_diaria(pares, ganho),
        'n_blocos_favorecem_nb': int(ganho_blocos.gt(0).sum()),
        'fracao_blocos_favorecem_nb': ganho_blocos.gt(0).mean(),
        'q25_ganho_nb_por_bloco': ganho_blocos.quantile(.25),
        'q75_ganho_nb_por_bloco': ganho_blocos.quantile(.75),
        'alpha_nb_mediana': pares.alpha_nb.median(),
    })
    return comparacao


def ajustar_referencias(painel: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    """Ajusta por escopo e pontua semanas futuras condicionadas aos sensores registrados.

    Retorna painel diário, comparação pareada por escopo e período, e histórico de
    cada reajuste semanal. Semanas com divulgação de resultados têm origem no
    bloco de segunda-feira, com último alvo de treino estritamente anterior.
    """
    dados = _preparar_painel(painel)
    diagnosticos, comparacoes = [], []
    with threadpool_limits(limits=1):
        for escopo, grupo in dados.groupby('escopo', sort=True):
            for segunda, prova in grupo.groupby('bloco_contagem', sort=True):
                diagnosticos.append(_ajustar_semana(dados, grupo, escopo, segunda, prova))
            pontuado = dados.loc[grupo.index]
            comparacoes.append(_comparar(pontuado, escopo, 'geral'))
            for periodo, trecho in pontuado.groupby('periodo_contagem', sort=False):
                comparacoes.append(_comparar(trecho, escopo, periodo))

    comparacao = pd.DataFrame(comparacoes)
    ajustes = pd.DataFrame(diagnosticos)
    metodologia = {
        'min_datas_observadas_treino': MINIMO_DATAS_TREINO,
        'frequencia_reajuste': 'segunda-feira UTC com treino expansivo estritamente anterior',
        'media_condicional': 'exp(intercepto + efeitos de região e dia da semana + log(sensores))',
        'dispersao_nb': 'Var(Y|X)=mu+alpha*mu². Alpha por máxima verossimilhança conjunta ou momento residual de treino registrado.',
        'suporte': 'Treino condicionado a exposição positiva e contagens observadas. Níveis sem contagem positiva de treino ficam fora.',
        'comparacao': 'Pareada em alvos observados e escores finitos dos dois modelos. Perdas e cobertura têm peso igual por data.',
        'estimativa_temporal': 'Cobertura preditiva condicional à exposição registrada no dia. Estabilidade entre blocos é descritiva.',
        'ambiente': {'statsmodels': statsmodels.__version__, 'scipy': scipy.__version__},
    }
    for tabela in (dados, comparacao, ajustes):
        tabela.attrs['metodologia_contagens'] = metodologia
    return dados, comparacao, ajustes
