"""Testa a comparação cronológica em um painel sintético com sinal conhecido."""

from pathlib import Path
import sys

import numpy as np
import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent/'scripts'))

from executar_experimento05 import auditar_base, gerar_previsoes, ATRIBUTOS_TRAFEGO
from experimento05_metricas import avaliar_previsoes

PERIODO_SINTETICO = (('fevereiro', '2024-02-01', '2024-02-14'),)


def painel_sintetico():
    dias = pd.date_range('2024-01-01', '2024-02-14')
    base = pd.MultiIndex.from_product([dias, ['r1', 'r2']], names=['data_alvo', 'regiao']).to_frame(index=False)
    base['data_origem'] = base.data_alvo - pd.Timedelta(days=1)
    base['data_max_trafego_atributos'] = base.data_origem
    base['data_escore_if'] = base.data_origem
    base['data_max_treino_if'] = base.data_escore_if - pd.Timedelta(days=1)
    for coluna in ATRIBUTOS_TRAFEGO:
        base[coluna] = 0.
    base['escore_if_lag_1'] = .2
    ativa = base.data_alvo.dt.day.mod(2).eq(1)
    base['n_eventos_publicos_0a2d'] = ativa.astype(int)
    base['n_eventos_publicos_3a6d'] = 0
    base['dia_com_contexto_eventos'] = ativa
    base['ids_eventos_ativos'] = np.where(ativa, 'A', '')
    base['categorias_eventos_ativos'] = np.where(ativa, 'exemplo', '')
    base['ids_eventos_por_categoria_json'] = np.where(ativa, '{"exemplo":["A"]}', '{}')
    base['data_max_documental_eventos'] = base.data_origem.where(ativa)
    base['alvo_log'] = 3. + 2. * ativa + .25 * base.regiao.eq('r2')
    base['taxa_observada'] = np.expm1(base.alvo_log)
    base['mediana_movel_taxa'] = np.expm1(4.)
    return base


@pytest.mark.parametrize('fonte', ['tráfego', 'if', 'evento'])
def test_auditoria_rejeita_futuro_por_fonte(fonte):
    base = painel_sintetico()
    if fonte == 'tráfego':
        base.loc[0, 'data_max_trafego_atributos'] = base.loc[0, 'data_alvo']
    elif fonte == 'if':
        base.loc[0, 'data_max_treino_if'] = base.loc[0, 'data_escore_if']
    else:
        base.loc[0, 'data_max_documental_eventos'] = base.loc[0, 'data_alvo']
    with pytest.raises(ValueError, match='Falha na ordem temporal'):
        auditar_base(base)


def test_previsoes_independentes_do_alvo_do_bloco_corrente():
    base = painel_sintetico()
    originais, _, _ = gerar_previsoes(auditar_base(base), periodos=PERIODO_SINTETICO)
    dia = base.data_alvo.eq('2024-02-03') & base.regiao.eq('r1')
    base.loc[dia, ['alvo_log', 'taxa_observada']] = np.nan
    outras, auditoria, ajustes = gerar_previsoes(auditar_base(base), periodos=PERIODO_SINTETICO)

    colunas = ['cenario', 'modelo', 'regiao', 'data_alvo', 'previsao_log', 'previsao_taxa']
    bloco = '2024-02-01'
    pd.testing.assert_frame_equal(
        originais.loc[originais.bloco.eq(bloco), colunas],
        outras.loc[outras.bloco.eq(bloco), colunas],
        check_exact=True,
    )
    sem_alvo = auditoria.loc[auditoria.data_alvo.eq('2024-02-03') & auditoria.regiao.eq('r1')]
    assert sem_alvo.prevista.all() and not sem_alvo.avaliada.any()
    assert (ajustes.data_fim_treino < ajustes.data_inicio_bloco).all()
    assert ajustes.data_fim_validacao_interna.eq(pd.Timestamp('2024-01-31')).all()


def test_ablacao_recupera_sinal_externo_do_painel_sintetico():
    previsoes, _, _ = gerar_previsoes(auditar_base(painel_sintetico()), periodos=PERIODO_SINTETICO)
    chaves = ['cenario', 'data_alvo', 'regiao']
    assert previsoes.groupby(chaves).modelo.nunique().eq(5).all()
    metricas = avaliar_previsoes(previsoes, n_boot=100)
    principal = metricas['ablacoes'].loc[
        lambda a: a.contraste.eq('eventos_com_if') & a.periodo.eq('fevereiro')
    ]
    assert principal.delta_mae_log.gt(.8).all()
