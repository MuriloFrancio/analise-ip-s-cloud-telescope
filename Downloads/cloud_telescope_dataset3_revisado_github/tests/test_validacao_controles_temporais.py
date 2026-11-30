from pathlib import Path
import sys

import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from validacao_controles_temporais import diagnosticar_controles


def entradas():
    eventos = pd.DataFrame([
        ('E', '2024-03-01'),
        ('C', '2024-02-24'),
        ('A', '2024-02-05'),
        ('A2', '2024-02-05'),
        ('B', '2024-02-18'),
        ('D', '2024-01-22'),
    ], columns=['evento_id', 'data_referencia'])
    comparacoes = pd.DataFrame([
        ('A', 'norte', 'completo'),
        ('A', 'sul', 'incompleto'),
        ('A2', 'norte', 'completo'),
        ('B', 'norte', 'completo'),
        ('C', 'norte', 'completo'),
        ('D', 'norte', 'incompleto'),
        ('E', 'norte', 'incompleto'),
    ], columns=['evento_id', 'regiao_aws', 'status']).assign(janela_dias='3', escopo_trafego='REGIONAL_TOTAL')
    comparacoes['data_evento'] = comparacoes.evento_id.map(eventos.set_index('evento_id').data_referencia)
    controles = pd.DataFrame([
        ('A', 'norte', '2024-02-12'),
        ('A2', 'norte', '2024-02-12'),
        ('A', 'sul', '2024-02-12'),
        ('A', 'norte', '2024-01-29'),
    ], columns=['evento_id', 'regiao_aws', 'data_controle']).assign(janela_dias=3, escopo_trafego='REGIONAL_TOTAL')
    return comparacoes, controles, eventos


def test_janelas_fechadas_e_carga_com_eventos_na_mesma_data():
    resumo, controles, eventos = diagnosticar_controles(*entradas())
    por_centro = controles.groupby(controles.data_controle.dt.strftime('%Y-%m-%d'))
    limiar = por_centro.get_group('2024-02-12')
    # A janela placebo toca a do evento B, cujo centro está 2w dias depois.
    assert limiar.controle_sem_evento_na_janela.all()
    assert not limiar.controle_estrito.any()
    assert limiar.n_eventos_concorrentes_sobrepostos_controle.eq(1).all()
    assert limiar.controle_mesma_carga.all()
    assert limiar.par_contido_teste.all()
    estrito = por_centro.get_group('2024-01-29').iloc[0]
    assert estrito.controle_estrito
    assert not estrito.controle_mesma_carga
    assert not estrito.par_contido_teste
    por_evento = eventos.set_index('evento_id')
    assert por_evento.loc['A', 'n_eventos_na_mesma_data'] == 2
    assert por_evento.loc['A', 'n_eventos_concorrentes_sobrepostos_evento'] == 1
    assert por_evento.loc['A', 'n_datas_sobrepostas_evento_incluindo_ancora'] == 1
    assert por_evento.loc['B', 'bloco_eventos'] == por_evento.loc['E', 'bloco_eventos']
    assert por_evento.loc['B', 'n_eventos_concorrentes_sobrepostos_evento'] == 1
    linha = resumo.iloc[0]
    assert linha.blocos_eventos_catalogo == 3
    assert linha.blocos_eventos_com_comparacao_completa == 2
    assert linha.datas_ancora_compartilhadas_catalogo == 1
    assert linha.eventos_com_comparacao_completa == 4
    assert linha.datas_evento_com_comparacao_completa_distintas == 3


def test_reuso_e_suporte_pareado_sem_contar_comparacao_incompleta():
    resumo, controles, _ = diagnosticar_controles(*entradas())
    linha = resumo.iloc[0]
    assert linha.linhas_controle_originais == 4
    assert linha.candidatos_controle_distintos == 3
    assert linha.datas_controle_distintas == 2
    assert linha.datas_controle_compartilhadas_entre_eventos == 1
    assert linha.candidatos_controle_reutilizados == 1
    assert linha.max_usos_por_data_controle == 3
    assert linha.linhas_controle_mesma_carga == 3
    assert linha.linhas_controle_mesma_carga_pareadas_teste == 2
    assert linha.linhas_controle_estritas_pareadas_teste == 0
    assert linha.comparacoes_completas_com_controle_mesma_carga_teste == 2
    assert linha.datas_controle_mesma_carga_pareadas_teste_distintas == 1
    assert controles.loc[controles.regiao_aws.eq('sul'), 'usos_candidato_controle'].item() == 1


def test_janela_sem_controle_mantem_comparacoes_completas():
    comparacoes, _, eventos = entradas()
    comparacoes['janela_dias'] = 7
    resumo, controles, por_evento = diagnosticar_controles(comparacoes, pd.DataFrame(), eventos)
    assert controles.empty
    assert resumo.linhas_controle_originais.item() == 0
    assert resumo.comparacoes_completas.item() == 4
    assert len(por_evento) == 6


def test_rejeita_controle_que_toca_a_janela_do_proprio_evento():
    comparacoes, controles, eventos = entradas()
    controles.loc[0, 'data_controle'] = '2024-02-11'
    with pytest.raises(ValueError, match='próprio evento'):
        diagnosticar_controles(comparacoes, controles, eventos)
