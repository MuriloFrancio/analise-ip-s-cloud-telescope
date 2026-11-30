"""Casos sintéticos de cronologia, elegibilidade e escalas do Isolation Forest."""

import numpy as np
import pandas as pd
import pytest

from cloud_telescope.deteccao.modelagem import _tail, pontuar_configuracao, pontuar_modelo


ATRIBUTOS = ('log_nivel', 'desvio_historico')
BLOCOS = [{'inicio_utc': '2023-11-08', 'fim_utc': '2023-11-14', 'periodo': 'avaliacao'}]
CONFIG = {
    'id': 'modelo_teste', 'estrategia': 'compartilhado', 'n_estimators': 10,
    'max_samples': 256, 'max_features': 1., 'semente': 291,
    'historico_dias': 21, 'gap_dias': 2,
}


def painel_sintetico(escopos=('TOTAL',)):
    datas = pd.date_range('2023-10-01', periods=45)
    chaves = pd.MultiIndex.from_product(
        [['me-south-1', 'sa-east-1'], escopos, datas], names=['regiao', 'escopo', 'data_utc'],
    )
    quadro = chaves.to_frame(index=False)
    t = (quadro.data_utc - datas.min()).dt.days
    regiao = quadro.regiao.eq('sa-east-1').astype(int)
    servico = quadro.escopo.ne('TOTAL').astype(int)
    quadro['sensores'] = 2
    quadro['pacotes'] = (40 + (t * t) % 17 + 5 * regiao) // (1 + 4 * servico)
    quadro['cobertura'] = 'observada'
    quadro['log_nivel'] = np.log1p(quadro.pacotes / quadro.sensores)
    quadro['desvio_historico'] = np.cos(t / 3) + regiao / 10
    return quadro


def test_calendario_tem_cortes_comuns_escopos_distintos_e_cauda_congelada():
    painel = painel_sintetico(('TOTAL', 'TCP/80'))
    scores, auditoria, modelos = pontuar_configuracao(painel, ATRIBUTOS, CONFIG, BLOCOS)

    assert len(scores) == 28
    assert len(auditoria) == len(modelos) == 2
    assert (auditoria.escopo.sort_values().to_list() == ['TCP/80', 'TOTAL'])
    assert auditoria.n_regioes_treino.eq(2).all()
    assert auditoria.n_dias_treino.eq(21).all()
    assert auditoria.n_dias_calibracao.eq(14).all()
    assert auditoria.n_amostras_arvore.eq(42).all()
    assert auditoria.data_min_treino_utc.eq('2023-10-02').all()
    assert auditoria.data_max_treino_utc.eq('2023-10-22').all()
    assert auditoria.data_min_calibracao_utc.eq('2023-10-23').all()
    assert auditoria.data_max_calibracao_utc.eq('2023-11-05').all()
    assert scores.estado.eq('disponivel').all()
    assert scores.data_utc.min() == '2023-11-08'
    np.testing.assert_allclose(scores.escore_anomalia, -scores.score_samples)
    np.testing.assert_allclose(scores.decision_function, scores.score_samples - scores.offset_if)
    assert scores.sinalizado_p05.tolist() == scores.probabilidade_cauda.le(.05).tolist()

    modelo = modelos[auditoria.set_index('escopo').at['TOTAL', 'modelo_id']]
    prova = painel.loc[painel.escopo.eq('TOTAL') & painel.data_utc.ge('2023-11-08')]
    novos = pontuar_modelo(modelo, prova)
    assert novos.index.equals(prova.index)
    np.testing.assert_allclose(novos.score_samples, modelo['pipeline'].score_samples(prova[list(ATRIBUTOS)]))
    assert all(chave[1] == 'TOTAL' for chave in modelo['coorte_treino'])
    assert set(modelo['coorte_treino']).isdisjoint(modelo['coorte_calibracao'])
    assert len(modelo['escores_treino']) == len(modelo['coorte_treino'])
    assert (np.diff(modelo['escores_treino']) >= 0).all()
    with pytest.raises(ValueError, match='escopo'):
        pontuar_modelo(modelo, prova.assign(escopo='TCP/80'))


def test_mutar_dias_de_prova_e_gap_nao_altera_o_ajuste_ou_a_calibracao():
    painel = painel_sintetico()
    original, _, modelos_originais = pontuar_configuracao(painel, ATRIBUTOS, CONFIG, BLOCOS)
    alterado = painel.copy()
    mudou = alterado.data_utc.ge('2023-11-06') & alterado.regiao.eq('me-south-1')
    alterado.loc[mudou, 'log_nivel'] *= 1_000
    novo, _, modelos_novos = pontuar_configuracao(alterado, ATRIBUTOS, CONFIG, BLOCOS)
    assert modelos_originais.keys() == modelos_novos.keys()
    modelo_id = next(iter(modelos_novos))
    np.testing.assert_array_equal(
        modelos_originais[modelo_id]['escores_calibracao'], modelos_novos[modelo_id]['escores_calibracao'],
    )
    outra_regiao = original.regiao.eq('sa-east-1')
    pd.testing.assert_frame_equal(original.loc[outra_regiao], novo.loc[outra_regiao])


def test_modelo_regional_preserva_ausencias_e_historico_insuficiente():
    painel = painel_sintetico()
    a = painel.regiao.eq('me-south-1')
    painel.loc[a & painel.data_utc.lt('2023-10-14'), 'log_nivel'] = np.nan
    sem_cobertura = a & painel.data_utc.eq('2023-11-08')
    painel.loc[sem_cobertura, 'cobertura'] = 'sem_registro'
    painel.loc[sem_cobertura, ['pacotes', 'sensores']] = np.nan
    painel.loc[~a & painel.data_utc.eq('2023-11-08'), 'desvio_historico'] = np.nan
    config = {**CONFIG, 'estrategia': 'regional'}
    scores, auditoria, modelos = pontuar_configuracao(painel, ATRIBUTOS, config, BLOCOS)
    assert len(scores) == 14
    assert auditoria.set_index('regiao_ajuste').estado_ajuste.to_dict() == {
        'me-south-1': 'historico_insuficiente', 'sa-east-1': 'ajustado',
    }
    assert len(modelos) == 1
    dia = scores.loc[scores.data_utc.eq('2023-11-08')].set_index('regiao')
    assert dia.at['me-south-1', 'estado'] == 'sem_cobertura'
    assert dia.at['sa-east-1', 'estado'] == 'atributos_ausentes'
    sem_escore = scores.loc[scores.estado.ne('disponivel')]
    assert sem_escore[['score_samples', 'probabilidade_cauda', 'sinalizado_p05']].isna().all().all()
    assert scores.estado.eq('disponivel').sum() == 6


def test_calibracao_insuficiente_e_empates_preservam_semantica_de_alerta():
    painel = painel_sintetico()
    janela = painel.data_utc.between('2023-10-23', '2023-10-27')
    painel.loc[janela, 'desvio_historico'] = np.nan
    resultado, auditoria, modelos = pontuar_configuracao(painel, ATRIBUTOS, CONFIG, BLOCOS)
    assert not modelos
    assert auditoria.n_dias_calibracao.item() == 9
    assert resultado.estado.eq('calibracao_insuficiente').all()
    assert resultado.sinalizado_p05.isna().all()

    cauda = _tail(np.array([1., 2., 2., 4.]), np.array([.5, 2., 4., 4.1]))
    np.testing.assert_allclose(cauda, [1., .75, .25, 0.])


def test_atributos_e_blocos_rejeitam_chaves_e_sobreposicao():
    painel = painel_sintetico()
    with pytest.raises(ValueError, match='sem chaves'):
        pontuar_configuracao(painel, ('regiao',), CONFIG, BLOCOS)
    duplicados = BLOCOS + [{'inicio_utc': '2023-11-14', 'fim_utc': '2023-11-20', 'periodo': 'avaliacao'}]
    with pytest.raises(ValueError, match='disjuntos'):
        pontuar_configuracao(painel, ATRIBUTOS, CONFIG, duplicados)
