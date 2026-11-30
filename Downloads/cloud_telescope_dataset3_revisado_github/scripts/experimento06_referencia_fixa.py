"""Sensibilidade do efeito residual NB2 a uma referência anterior às duas janelas."""

from __future__ import annotations

import numpy as np
import pandas as pd

from experimento06_estudo import CHAVE_CASO, DIA, criar_ancoras


CHAVES = [*CHAVE_CASO, 'janela_dias']
CAMPOS_SNAPSHOT = ['bloco_referencia_fixa', 'data_max_treino_referencia_fixa', 'inicio_janela_pre']


def _recuperar_perfis(diario):
    medias_validas = np.isfinite(diario.mu_nb) & diario.mu_nb.gt(0)
    exposicoes_validas = np.isfinite(diario.sensores) & diario.sensores.gt(0)
    modelos = diario.loc[medias_validas & exposicoes_validas].copy()
    modelos['taxa_esperada'] = modelos.mu_nb / modelos.sensores
    modelos['dia_semana'] = modelos.data_utc.dt.dayofweek
    perfis = {}
    for (escopo, bloco), semana in modelos.groupby(['escopo', 'bloco_contagem'], sort=True):
        datas_treino = semana.data_max_treino_contagem
        if datas_treino.nunique(dropna=False) != 1 or datas_treino.isna().any():
            raise ValueError('O bloco NB2 deve registrar uma única data de fim do treino.')
        ultima_data = datas_treino.iloc[0]
        taxa = semana.pivot(index='dia_semana', columns='regiao', values='taxa_esperada')
        perfis.setdefault(escopo, []).append((bloco, ultima_data, taxa))
    return perfis


def _calcular_caso(grupo, taxa, perfis, data, janela):
    regioes = grupo.regiao
    primeiro_dia_pre = data - janela * DIA
    snapshot = next((
        (bloco, fim_treino, perfil)
        for bloco, fim_treino, perfil in reversed(perfis)
        if bloco <= primeiro_dia_pre and fim_treino < primeiro_dia_pre
    ), None)
    resultado = grupo.assign(
        inicio_janela_pre=primeiro_dia_pre, bloco_referencia_fixa=pd.NaT,
        data_max_treino_referencia_fixa=pd.NaT, n_dias_pre_fixa=0, n_dias_pos_fixa=0,
        efeito_nb_fixo=np.nan,
    )
    if snapshot is not None:
        bloco, fim_treino, perfil = snapshot
        pre = pd.date_range(primeiro_dia_pre, periods=janela, freq='D')
        pos = pd.date_range(data + DIA, periods=janela, freq='D')
        dias = pre.append(pos)
        esperado = perfil.reindex(index=dias.dayofweek, columns=regioes)
        esperado.index = dias
        residuo = taxa.reindex(index=dias, columns=regioes) - np.log1p(esperado)
        antes, depois = residuo.loc[pre], residuo.loc[pos]
        n_pre, n_pos = antes.count(), depois.count()
        efeito = (depois.median() - antes.median()).where(n_pre.eq(janela) & n_pos.eq(janela))
        resultado = resultado.assign(
            bloco_referencia_fixa=bloco, data_max_treino_referencia_fixa=fim_treino,
            n_dias_pre_fixa=n_pre.to_numpy(), n_dias_pos_fixa=n_pos.to_numpy(),
            efeito_nb_fixo=efeito.to_numpy(),
        )
    par = np.isfinite(resultado[['efeito_nb_rolante', 'efeito_nb_fixo']]).all(axis=1)
    concordancia = np.sign(resultado.efeito_nb_fixo).eq(np.sign(resultado.efeito_nb_rolante))
    resultado['par_completo'] = par
    resultado['mesmo_sinal_nb'] = concordancia.astype('boolean').where(par)
    resultado['delta_fixo_menos_rolante'] = (resultado.efeito_nb_fixo - resultado.efeito_nb_rolante).where(par)
    return resultado


def _resumir_caso(grupo, chave):
    pares = grupo.loc[grupo.par_completo]
    return {
        **dict(zip(CHAVES, chave, strict=True)),
        **grupo[CAMPOS_SNAPSHOT].iloc[0].to_dict(),
        'n_regioes_rolante': int(np.isfinite(grupo.efeito_nb_rolante).sum()),
        'n_regioes_fixa': int(np.isfinite(grupo.efeito_nb_fixo).sum()),
        'n_regioes_pareadas': len(pares),
        'mediana_efeito_nb_rolante_pareado': pares.efeito_nb_rolante.median(),
        'mediana_efeito_nb_fixo_pareado': pares.efeito_nb_fixo.median(),
        'mediana_delta_fixo_menos_rolante': pares.delta_fixo_menos_rolante.median(),
        'mediana_delta_absoluto': pares.delta_fixo_menos_rolante.abs().median(),
        'fracao_regioes_mesmo_sinal': pares.mesmo_sinal_nb.mean(),
    }


def avaliar_referencia_fixa(eventos, mapeamento, diario, efeitos) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Compara efeitos na mesma região com um perfil NB2 congelado antes da janela pré.

    O perfil de cada bloco vem do quociente entre a média prevista e a exposição.
    Os dias sem uma combinação região × dia da semana no perfil ficam ausentes.
    """
    casos = criar_ancoras(eventos)[['evento_id', 'data_ancora']].merge(
        mapeamento[['evento_id', 'escopo']].drop_duplicates(), on='evento_id', validate='many_to_many',
    )
    colunas = [*CHAVES, 'regiao', 'efeito_nb']
    base = efeitos[colunas].rename(columns={'efeito_nb': 'efeito_nb_rolante'}).copy()
    if base.empty:
        return base, pd.DataFrame(columns=CHAVES)
    if base[[*CHAVES, 'regiao']].isna().any().any() or base.duplicated([*CHAVES, 'regiao']).any():
        raise ValueError('Os efeitos precisam conter chaves únicas e completas por região e janela.')
    if not pd.MultiIndex.from_frame(base[CHAVE_CASO]).isin(pd.MultiIndex.from_frame(casos[CHAVE_CASO])).all():
        raise ValueError('Há efeitos sem caso correspondente nas âncoras e escopos do catálogo.')

    perfis = _recuperar_perfis(diario)
    taxas = diario.assign(log_taxa=np.log1p(diario.pacotes / diario.sensores.where(diario.sensores.gt(0))))
    taxas = {
        escopo: dados.pivot(index='data_utc', columns='regiao', values='log_taxa')
        for escopo, dados in taxas.groupby('escopo', sort=False)
    }
    saidas, resumos = [], []
    for chave, grupo in base.groupby(CHAVES, sort=True):
        _, data, escopo, janela = chave
        resultado = _calcular_caso(grupo, taxas[escopo], perfis.get(escopo, []), data, int(janela))
        saidas.append(resultado)
        resumos.append(_resumir_caso(resultado, chave))
    return pd.concat(saidas, ignore_index=True), pd.DataFrame(resumos)
