from pathlib import Path

import pandas as pd
import pytest

from cloud_telescope.estudo_regional import revisao_independente as revisao


def _avaliacao(aid, evento, regiao, escopo='TOTAL', **extras):
    linha = dict.fromkeys(revisao.COLUNAS_AVALIACAO)
    linha.update(avaliacao_id=aid, evento_id=evento, regiao=regiao, escopo=escopo, janela_dias=7,
                 data_ancora='2024-01-10', tipo_data_ancora='ocorrencia', ancora_referencia=True,
                 janela_trafego_completa=True, janela_if_completa=True, janela_nb2_completa=False,
                 estado_avaliacao='observavel', compatibilidade_tecnica='contexto_temporal',
                 n_episodios_if=0, n_controles_calendario=0, n_controles_if_calendario=0,
                 sinal_if_janela=False, sinal_nb2_janela=False)
    return linha | extras


def _insumos():
    med = _avaliacao('A-contraria', 'V-1', 'regiao-transferida', n_episodios_if=1, sinal_if_janela=True,
                    n_controles_if_calendario=4, taxa_placebo_if_calendario=0.5)
    avaliacoes = pd.DataFrame([
        _avaliacao('A-historica', 'V-1', 'regiao-piloto', 'TCP/8443', janela_if_completa=False,
                   compatibilidade_tecnica='porta_exata_documentada'),
        _avaliacao('A-sem-episodio', 'V-1', 'regiao-piloto'),
        _avaliacao('A-incompleta', 'V-2', 'regiao-piloto', janela_trafego_completa=False, janela_if_completa=False),
        med, med | {'avaliacao_id': 'A-auxiliar', 'janela_dias': 3},
    ])
    vinculos = pd.DataFrame([{'avaliacao_id': aid, 'episodio_id': 'EP-1'}
                             for aid in ('A-contraria', 'A-auxiliar')])
    episodios = pd.DataFrame([
        ['EP-1', 'regiao-transferida', 'TOTAL', '2024-01-10', '2024-01-12'],
        ['EP-2', 'regiao-transferida', 'TOTAL', '2024-02-21', '2024-02-23'],
        ['EP-3', 'regiao-piloto', 'TOTAL', '2024-01-15', '2024-01-17'],
    ], columns=revisao.COLUNAS_EPISODIO)
    series = pd.DataFrame([
        {'regiao': 'regiao-piloto', 'escopo': 'TCP/8443', 'data_utc': '2024-01-10', 'sensores': 1,
         'pacotes': 0, 'taxa_por_sensor': 0, 'escore_anomalia': 1.7, 'sinalizado_p05': True},
    ], columns=list(revisao.COLUNAS_SERIE_CEGA + revisao.COLUNAS_SERIE_DETECTORES))
    eventos = pd.DataFrame([
        {'evento_id': 'V-1', 'categoria': 'teste', 'titulo': 'Publicação de teste', 'referencia_utc': '2024-01-10',
         'ocorrencia_utc': '2024-01-08', 'divulgacao_utc': '2024-01-09', 'primeira_publica_utc': '2024-01-11',
         'servicos_documentados': '["TCP/8443"]', 'cves_documentadas_json': '["CVE-2024-1234"]',
         'fontes_documentais_json': '[{"fonte_id":"F1","url":"https://example.org/1","escore_if":9}]'},
        {'evento_id': 'V-2', 'categoria': 'teste', 'titulo': 'Outra publicação', 'referencia_utc': '2024-01-10',
         'cves_documentadas_json': '["CVE-2024-1234"]'},
    ])
    controles = pd.DataFrame([
        {'avaliacao_id': 'A-contraria', 'data_controle': d, 'calendario': True, 'janela_if_completa': True,
         'sinal_if_janela': i % 2 == 1}
        for i, d in enumerate(('2023-12-01', '2023-12-08', '2023-12-15', '2023-12-22'))
    ], columns=list(revisao.COLUNAS_CONTROLE))
    proveniencia = {
        'gates_sha256': {k: 'a' * 64 for k in ('piloto', 'transferencia_inicial', 'transferencia_final')},
        'regioes': {'piloto': 'regiao-piloto', 'transferencia_inicial': ['regiao-transferida'],
                    'transferencia_demais': []},
    }
    return dict(avaliacoes=avaliacoes, vinculos_if=vinculos, episodios=episodios, series=series, eventos=eventos,
                controles=controles, proveniencia=proveniencia)


def _ler(pasta: Path, nome):
    return pd.read_csv(pasta / nome, dtype=str, keep_default_na=False)


def test_gates_obrigatorios_antes_de_manipular_materiais(tmp_path):
    entradas = _insumos()
    entradas['proveniencia']['gates_sha256'].pop('transferencia_final')
    with pytest.raises(ValueError, match='exige hashes'):
        revisao.preparar_revisao_independente(tmp_path, **entradas)
    assert list(tmp_path.iterdir()) == []


def test_cegamento_unidades_indicadores_e_lacunas(tmp_path):
    resultado = revisao.preparar_revisao_independente(tmp_path, **_insumos())
    amostra = _ler(tmp_path, 'amostra_revisao_independente.csv')
    cego = _ler(tmp_path, 'material_cego/fichas_documentais.csv')
    dias = _ler(tmp_path, 'material_cego/contexto_dias.csv')
    formulario = _ler(tmp_path, 'material_cego/formulario_revisao.csv')
    janelas = _ler(tmp_path, 'contexto_pos_cego/estatisticas_janelas.csv')
    assert set(amostra.estrato) == {
        'tecnica_exata_historica', 'contraria_especificidade', 'evento_sem_episodio_na_janela_coberta',
        'indeterminado', 'episodio_total_sem_evento',
    }
    assert 'EP-3' not in set(amostra.episodio_id)
    assert set(amostra.loc[amostra.episodio_id.ne(''), 'episodio_id']) == {'EP-1', 'EP-2'}
    assert len(dias) == len(amostra) * 15
    assert {'escore_anomalia', 'episodio_id', 'estrato', 'papel_regiao'}.isdisjoint(cego.columns.union(dias.columns))
    assert formulario.drop(columns=['caso_id']).eq('').all().all()
    ficha = cego.loc[cego.escopo.eq('TCP/8443')].iloc[0]
    assert (ficha.ocorrencia_utc, ficha.divulgacao_utc, ficha.primeira_publica_utc) == (
        '2024-01-08', '2024-01-09', '2024-01-11',
    )
    assert 'escore_if' not in ficha.fontes_documentais_json
    contexto = dias.loc[dias.caso_id.eq(ficha.caso_id)].set_index('data_utc')
    assert contexto.loc['2024-01-10', ['cobertura', 'pacotes']].tolist() == ['observada', '0.0']
    assert contexto.loc['2024-01-11', ['cobertura', 'pacotes']].tolist() == ['sem_registro', '']
    assert set(janelas.janela_dias) == {'3', '7'}
    diag = resultado['diagnostico']
    assert diag['n_eventos_distintos_amostra'] == 2 and diag['n_grupos_documentais_amostra'] == 1
    assert diag['n_exemplos_revisados'] == 0 and not diag['treinamento_supervisionado_justificado']


def test_reproducao_independe_da_ordem_e_recusa_vinculo_invalido(tmp_path):
    entradas = _insumos()
    original = revisao.preparar_revisao_independente(tmp_path / 'um', **entradas)
    desordenados = {k: v.iloc[::-1].reset_index(drop=True) if isinstance(v, pd.DataFrame) else v
                   for k, v in entradas.items()}
    repeticao = revisao.preparar_revisao_independente(tmp_path / 'dois', **desordenados)
    assert original == repeticao
    entradas['episodios'].loc[0, 'escopo'] = 'ICMP'
    with pytest.raises(ValueError, match='fora da região ou escopo'):
        revisao.preparar_revisao_independente(tmp_path / 'invalido', **entradas)
