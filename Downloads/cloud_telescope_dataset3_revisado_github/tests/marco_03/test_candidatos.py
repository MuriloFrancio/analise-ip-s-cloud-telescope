"""Testes sintéticos da integração bidirecional de candidatos."""

from hashlib import sha256
import json

import pandas as pd
import pytest

from cloud_telescope.associacoes.candidatos import (
    construir_ancoras, distancias_temporais, executar_fase32, gerar_tabelas_candidatos,
)
from cloud_telescope.contratos import COLUNAS


def evento(eid, data, **extras):
    dados = {
        'evento_id': eid, 'versao_dataset': 'sintetico.v1', 'categoria': 'categoria', 'titulo': eid,
        'alcance_contextual': None, 'referencia_utc': data, 'ocorrencia_utc': None,
        'divulgacao_utc': None, 'primeira_publica_utc': None, 'instante_inicio_utc': None,
        'fontes_ids': '["f1","f2"]', 'servicos_documentados': '[]', 'fonte_id': 'catalogo.v1',
        'indicadores_json': '[]', 'hipoteses_regionais_json': '[]', 'fontes_documentais_json': '[]',
    }
    return {**dados, **extras}


def episodio(eid, inicio, fim, escopo):
    return dict(zip(COLUNAS['episodios'], (
        f'piloto:{eid}', eid, 'me-south-1', escopo, inicio, fim, 1, 'if.versao', 'catalogo.ep',
    ), strict=True))


@pytest.fixture
def entradas():
    eventos = pd.DataFrame([
        evento(
            'A', '2024-01-20', ocorrencia_utc='2024-01-20', divulgacao_utc='2024-01-21',
            primeira_publica_utc='2024-01-21', alcance_contextual='Contexto de país', pais_contexto='BH',
            servicos_documentados='["TCP/80"]',
            indicadores_json=json.dumps([{'tipo_indicador': 'porta_servico', 'protocolo': 'TCP', 'porta': '80', 'fonte_id': 'f1'}]),
            hipoteses_regionais_json=json.dumps([{
                'regiao_aws': 'me-south-1', 'nivel': 'hipotese_exploratoria', 'fundamento': 'Quase geográfico', 'fonte_id': '',
            }]),
            fontes_documentais_json=json.dumps([
                {'fonte_id': 'f1', 'papel': 'confirmacao_do_evento', 'data_publicacao_fonte': '2024-01-21'},
                {'fonte_id': 'f2', 'papel': 'confirmacao_do_evento', 'data_publicacao_fonte': '2024-01-22'},
            ]),
        ),
        evento(
            'B', '2024-01-20', primeira_publica_utc='2024-01-24', pais_contexto='BH',
            indicadores_json=json.dumps([{
                'tipo_indicador': 'protocolo_aplicacao', 'valor': 'HTTP/2', 'fonte_id': 'f1',
            }]),
            fontes_documentais_json=json.dumps([
                {'fonte_id': 'f1', 'papel': 'confirmacao_do_evento', 'data_publicacao_fonte': '2024-01-25'},
                {'fonte_id': 'f2', 'papel': 'contexto', 'data_publicacao_fonte': '2024-01-24'},
            ]),
        ),
        evento('C', '2023-12-25'),
        evento('D', '2024-02-20', servicos_documentados='["TCP/7000"]',
               indicadores_json='[{"tipo_indicador":"porta_servico","protocolo":"TCP","porta":"7000","fonte_id":"f1"}]'),
    ])
    episodios = pd.DataFrame([
        episodio('longo', '2024-01-02', '2024-01-10', 'TCP'),
        episodio('porta', '2024-01-18', '2024-01-19', 'TCP/80'),
        episodio('outra', '2024-01-20', '2024-01-20', 'TCP/443'),
        episodio('na_data', '2024-01-18', '2024-01-20', 'TOTAL'),
        episodio('depois', '2024-01-24', '2024-01-24', 'TOTAL'),
        episodio('isolado', '2024-02-05', '2024-02-05', 'TOTAL'),
    ])
    datas = pd.date_range('2024-01-01', '2024-02-20').strftime('%Y-%m-%d')
    painel = pd.DataFrame([
        {'regiao': 'me-south-1', 'escopo': s, 'data_utc': d, 'cobertura': 'observada', 'estado': 'disponivel'}
        for d in datas for s in ('TOTAL', 'TCP', 'TCP/80', 'TCP/443')
    ])
    lacuna = painel.escopo.eq('TCP/80') & painel.data_utc.eq('2024-01-20')
    painel.loc[lacuna, ['cobertura', 'estado']] = ['sem_registro', 'sem_cobertura']
    return eventos, episodios, painel


def test_distancias_utc_limites_e_sobreposicao():
    d = distancias_temporais('2024-01-19T22:00:00-03:00', '2024-01-20', '2024-01-21')
    assert d['distancia_temporal_dias'] == 0 and d['evento_durante_episodio']
    assert not d['episodio_ja_em_curso']
    d = distancias_temporais('2024-01-20', '2023-12-31', '2024-01-06')
    assert d['distancia_temporal_dias'] == -20 and d['distancia_ao_intervalo_dias'] == 14
    d = distancias_temporais('2024-01-20', '2024-01-23', '2024-01-24')
    assert d['distancia_temporal_dias'] == 3 and d['distancia_ao_intervalo_dias'] == 3
    d = distancias_temporais('2024-01-20', '2024-01-19', '2024-01-20')
    assert d['episodio_ja_em_curso'] and d['distancia_ao_intervalo_dias'] == 0


def test_fontes_multiplas_ancoras_coincidentes_e_publicacao_confirmada(entradas):
    eventos, _, _ = entradas
    a = construir_ancoras(eventos).set_index(['evento_id', 'data_ancora'])
    assert a.loc[('A', '2024-01-20'), 'tipos_data_ancora'] == 'referencia|ocorrencia'
    assert a.loc[('A', '2024-01-21'), 'tipos_data_ancora'] == 'divulgacao|primeira_publica'
    b = a.loc[('B', '2024-01-20')]
    assert b.primeira_publica_catalogo_utc == '2024-01-24'
    assert b.primeira_publica_utc is None and b.estado_evidencia_data_publica == 'confirmacao_datada_posterior'
    assert len(a) == 5


def test_candidatos_bidirecionais_cobertura_e_compatibilidade(entradas):
    eventos, episodios, painel = entradas
    res = gerar_tabelas_candidatos(eventos, episodios, painel)
    m = res['matriz_correspondencias']
    repetida = gerar_tabelas_candidatos(eventos.iloc[::-1], episodios.iloc[::-1], painel.iloc[::-1])
    pd.testing.assert_frame_equal(m, repetida['matriz_correspondencias'])
    assert m.candidato_id.is_unique
    a = m.loc[m.evento_id.eq('A') & m.ancora_referencia].set_index('episodio_id')
    assert a.at['piloto:longo', 'intervalo_na_janela_14d']
    assert not a.at['piloto:longo', 'inicio_na_janela_14d']
    assert a.at['piloto:longo', 'tipo_compatibilidade_tecnica'] == 'parcial'
    assert a.at['piloto:porta', 'tipo_compatibilidade_tecnica'] == 'exata'
    assert a.at['piloto:porta', 'estado_detector_ancora'] == 'sem_cobertura_sensor_na_ancora'
    assert a.at['piloto:outra', 'tipo_compatibilidade_tecnica'] == 'sem_correspondencia_demonstrada'
    assert a.at['piloto:outra', 'tipo_compatibilidade_geografica'] == 'hipotese_regional_explicita'
    b = m.loc[m.evento_id.eq('B')]
    assert b.tipo_compatibilidade_tecnica.eq('sem_correspondencia_demonstrada').all()
    assert b.tipo_compatibilidade_geografica.eq('sem_correspondencia_demonstrada').all()
    sem = res['eventos_sem_correspondencia'].set_index('evento_id')
    assert sem.at['C', 'estado_candidatura'] == 'fora_periodo_detector'
    assert sem.at['C', 'n_candidatos'] > 0 and not sem.at['C', 'classificavel_como_sem_candidato_observado']
    assert sem.at['D', 'estado_candidatura'] == 'sem_candidato_temporal_observado'
    assert sem.at['D', 'servicos_documentados_com_decisao_if'] == '[]'
    por_ep = res['candidatos_por_episodio'].set_index('episodio_id')
    assert por_ep.at['piloto:isolado', 'n_eventos_distintos'] == 0
    assert json.loads(por_ep.at['piloto:na_data', 'eventos_ids']) == ['A', 'B']


def test_runner_exige_gate_e_preserva_arquivos_fonte(tmp_path, entradas):
    eventos, episodios, painel = entradas
    def gravar(rel, dados):
        destino = tmp_path / rel
        destino.parent.mkdir(parents=True, exist_ok=True)
        dados.to_csv(destino, index=False)
        return destino
    origem = 'outputs/marco_03/fase_31'
    ev = gravar(f'{origem}/auditoria_eventos.csv', eventos)
    ep = gravar('outputs/marco_02/fase_23/catalogo_episodios.csv', episodios)
    op = gravar('outputs/marco_02/fase_22/pontuacoes_operacionais.csv', painel)
    hash_ev = sha256(ev.read_bytes()).hexdigest()
    gate = ev.with_name('resumo_auditoria.json')
    gate.write_text(json.dumps({'status': 'pendente', 'resultados': {ev.name: hash_ev}}), encoding='utf-8')
    novo = 'outputs/marco_03/fase_32'
    with pytest.raises(ValueError, match='auditoria 3.1 verificada'):
        executar_fase32(tmp_path, origem, novo)
    entradas_antes = [arquivo.read_bytes() for arquivo in (ev, ep, op)]
    arquivos = [{'arquivo': p.relative_to(tmp_path).as_posix(), 'sha256': sha256(p.read_bytes()).hexdigest()}
                for p in (ep, op)]
    gate.write_text(json.dumps({'status': 'verificada', 'resultados': {ev.name: hash_ev}, 'entradas': arquivos}), encoding='utf-8')
    resultado = executar_fase32(tmp_path, origem, novo)
    novo2 = 'outputs/marco_03/fase_32_reproducao'
    assert resultado == executar_fase32(tmp_path, origem, novo2)
    assert [arquivo.read_bytes() for arquivo in (ev, ep, op)] == entradas_antes
    assert (tmp_path / novo / 'ancoras.csv').is_file()
    with pytest.raises(FileExistsError):
        executar_fase32(tmp_path, origem, novo)
