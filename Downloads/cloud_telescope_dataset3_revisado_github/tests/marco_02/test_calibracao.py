"""Verifica resolução, desigualdade estrita e efeito dos empates sem treinamento."""

import numpy as np
import pandas as pd
import pytest

from cloud_telescope.deteccao.calibracao import resumir_resolucao


NIVEIS = [.02, .05, .10]


def auditoria(m, datas, distintos, estado='ajustado'):
    return pd.DataFrame([{
        'modelo_id': 'modelo-teste', 'escopo': 'TOTAL', 'estado_ajuste': estado,
        'n_calibracao': m, 'n_dias_calibracao': datas, 'n_escores_distintos_calibracao': distintos,
    }])


def test_local_14_dias_equivale_niveis_2_e_5_mesmo_com_empates():
    tabela = resumir_resolucao(auditoria(14, 14, None), NIVEIS)
    assert tabela.max_excedencias_calibracao.tolist() == [0, 0, 1]
    assert tabela.n_regras_distintas_lattice.eq(2).all()
    assert tabela.passo_lattice.eq(1/14).all()
    assert tabela.loc[1, 'regra_equivalente_nivel_anterior_empates']
    assert pd.isna(tabela.loc[2, 'regra_equivalente_nivel_anterior_empates'])
    assert tabela.loc[0, 'frequencia_rank_iid_continuo_teorica'] == pytest.approx(1/15)
    assert tabela.loc[2, 'frequencia_rank_iid_continuo_teorica'] == pytest.approx(2/15)


def test_pool_tem_resolucao_numerica_sem_aumentar_datas():
    tabela = resumir_resolucao(auditoria(364, 14, 364), NIVEIS)
    assert tabela.max_excedencias_calibracao.tolist() == [7, 18, 36]
    assert tabela.max_excedencias_atingiveis.tolist() == [7, 18, 36]
    assert tabela.n_regras_distintas_com_empates.eq(3).all()
    assert tabela.n_dias_calibracao.eq(14).all()
    assert tabela.observacoes_por_data_calibracao.eq(26).all()


def test_empates_no_topo_colapsam_limiares_e_corte_e_estrito():
    escores = np.r_[np.arange(17, dtype=float), [100., 100., 100.]]
    modelos = {'modelo-teste': {'escores_calibracao': escores}}
    tabela = resumir_resolucao(auditoria(20, 20, 18), [*NIVEIS, .15], modelos=modelos)
    assert tabela.max_excedencias_calibracao.tolist() == [0, 1, 2, 3]
    assert tabela.max_excedencias_atingiveis.tolist() == [0, 0, 0, 3]
    assert tabela.corte_estrito_escore.tolist() == [100., 100., 100., 16.]
    assert tabela.n_regras_distintas_com_empates.eq(2).all()
    assert tabela.menor_cauda_positiva.eq(.15).all()
    prova = np.array([16., 16.01, 100., 100.01])
    caudas = (escores[:, None] >= prova).mean(axis=0)
    for r in tabela.itertuples(index=False):
        np.testing.assert_array_equal(caudas <= r.fracao_nominal, prova > r.corte_estrito_escore)


def test_falta_de_suporte_fica_explicita_e_auditoria_incompativel_falha():
    tabela = resumir_resolucao(auditoria(0, 0, None, 'calibracao_insuficiente'), NIVEIS)
    assert not tabela.politica_disponivel.any()
    assert tabela.max_excedencias_calibracao.isna().all()
    with pytest.raises(ValueError, match='incompatível com a calibração'):
        resumir_resolucao(auditoria(2, 3, 2), NIVEIS)
