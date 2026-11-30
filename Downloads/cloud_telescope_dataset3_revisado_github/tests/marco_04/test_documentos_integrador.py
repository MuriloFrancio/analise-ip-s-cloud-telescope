from hashlib import sha256
import json

import pandas as pd
import pytest

from cloud_telescope.estudo_regional.documentos_integrador import (
    compatibilidade_tecnica, ler_documentos_integrador, ler_evidencia_ipv4_osaka,
)


def _gravar(arquivo, dados):
    arquivo.write_text(json.dumps(dados), encoding='utf-8')
    return sha256(arquivo.read_bytes()).hexdigest()


def _documentos(tmp_path):
    pasta = tmp_path / 'catalogo'
    pasta.mkdir()
    v03 = tmp_path / 'v03'
    v03.mkdir()
    regiao = 'ap-northeast-3'
    fonte = {'id': 'J1', 'url': 'https://example.org/jp', 'publicador': 'CERT teste', 'data_publicacao': '2024-01-15',
             'descricao': 'Documento primário sintético'}
    indicador = {'tipo': 'ipv4', 'valor': '192.0.2.6', 'fonte_id': 'J1', 'papel': 'origem_aparente'}
    porta = {'tipo': 'porta_configuracao', 'valor': 'TCP/443', 'fonte_id': 'J1', 'papel': 'configuracao'}
    padrao = {'titulo': 'Acontecimento', 'categoria': 'incidente', 'descricao': 'Metadados de teste',
              'ancora_utc': '2024-01-11', 'precisao_ancora': 'dia_documentado', 'pais_vitima': 'JP',
              'natureza_ancora': 'ocorrencia', 'fontes': [fonte], 'indicadores': []}
    fichas = [
        padrao | {'id': 'jp-1', 'dataset_b_v03_ids': ['V03'], 'indicadores': [indicador, porta],
                  'precisao_ancora': 'data_civil_fuso_indeterminado', 'alternativa_fuso_utc': '2024-01-10',
                  'data_publicacao_civil': '2024-01-11', 'publicacao_do_indicador_civil': '2024-01-15'},
        padrao | {'id': 'jp-2'},
        padrao | {'id': 'jp-intervalo', 'ancora_utc': None, 'precisao_ancora': 'intervalo',
                  'publicacao_utc': '2024-02-10'},
        padrao | {'id': 'jp-aprox', 'precisao_ancora': 'aproximada', 'publicacao_utc': '2024-02-10'},
        padrao | {'id': 'somente-ator', 'pais_vitima': None, 'pais_ator': 'JP'},
        padrao | {'id': 'justificado', 'pais_vitima': None, 'alcance_documental': 'global',
                  'justificativa_inclusao_global': 'Mecanismo documentado em fonte independente'},
    ]
    saidas = {n: _gravar(pasta / n, conteudo) for n, conteudo in (
        ('catalogo_acontecimentos.json', fichas), ('fontes_documentais.json', {'J1': fonte}),
        ('resultado_planejamento.json', {'regiao_selecionada': {'regiao_aws': regiao, 'codigo_territorio_destino': 'JP'}}),
    )}
    base = {
        'eventos': [{'evento_id': 'V03', 'data_referencia': '2024-01-10', 'data_ocorrencia': '',
                     'data_divulgacao': '2024-01-10', 'data_disponibilidade_publica': '2024-01-10'}],
        'fontes': [{'fonte_id': 'V03F', 'publicador': 'Autoridade teste', 'url': 'https://example.org/v03',
                    'data_publicacao_fonte': '2024-01-10', 'observacoes': 'Contexto publicado'}],
        'eventos_fontes': [{'evento_id': 'V03', 'fonte_id': 'V03F', 'papel': 'publicacao_do_aviso'}],
        'marcos_documentais': [{'evento_id': 'V03', 'data_admissao_kev': '2024-01-15'}],
        'eventos_indicadores': [{'evento_id': 'V03', 'indicador_id': 'VF1'}],
    }
    assinaturas = {}
    for nome, linhas in base.items():
        arquivo = v03 / f'{nome}.csv'
        pd.DataFrame(linhas).to_csv(arquivo, index=False)
        assinaturas[arquivo.name] = sha256(arquivo.read_bytes()).hexdigest()
    _gravar(v03 / 'manifesto_congelamento.json', {'n_eventos': 1, 'arquivos_sha256': assinaturas})
    _gravar(pasta / 'manifesto_reproducao.json', {'saidas_sha256': saidas, 'arquivos_protocolo_e_fichas_sha256': {},
                                                 'dataset_b_v03_arquivos_sha256': assinaturas})
    return {'pasta_catalogo': 'catalogo', 'pasta_dataset_b': 'v03'}, indicador


def test_preserva_codatas_datas_aproximadas_e_escopo_configuracao(tmp_path):
    config, _ = _documentos(tmp_path)
    e, a, f, m = ler_documentos_integrador(tmp_path, 'ap-northeast-3', config)
    ev = e.set_index('evento_id')
    assert m['n_eventos'] == 6 and m['n_eventos_elegiveis'] == 3
    assert len(a.loc[a.ancora_principal & a.data_ancora_utc.eq('2024-01-11')]) == 3
    assert set(a.loc[a.evento_id.eq('jp-1'), 'data_ancora_utc']) == {'2024-01-10', '2024-01-11', '2024-01-15'}
    dia_fuso = a.loc[a.evento_id.eq('jp-1') & a.data_ancora_utc.eq('2024-01-10')].iloc[0]
    assert {'referencia_v03', 'sensibilidade_fuso'} <= set(json.loads(dia_fuso.tipos_data_ancora_json))
    assert a.loc[a.evento_id.eq('jp-aprox'), 'tipo_ancora'].tolist() == ['sensibilidade']
    assert 'jp-intervalo' not in set(a.evento_id)
    assert ev.loc['somente-ator', 'motivo_documental'] == 'contexto_insuficiente'
    assert ev.loc['justificado', 'alcance_documental'] == 'global_com_justificativa'
    assert ev.loc['jp-2', 'direcao'] == 'bilateral'
    assert compatibilidade_tecnica(ev.loc['jp-1'], 'TCP/443') == 'porta_configuracao_contextual'
    assert compatibilidade_tecnica(ev.loc['jp-1'], 'TCP') == 'sem_indicador_tecnico_no_escopo'
    assert set(f.loc[f.evento_id.eq('jp-1'), 'fonte_id']) == {'J1', 'V03F'}


def test_conserva_negativo_apenas_com_indicador_e_publicacao_assinados(tmp_path):
    config, indicador = _documentos(tmp_path)
    e, _, _, _ = ler_documentos_integrador(tmp_path, 'ap-northeast-3', config)
    pasta = tmp_path / 'arquivado'
    pasta.mkdir()
    config['pasta_evidencia_ipv4_osaka'] = pasta.name
    resultado = {'status': 'hipotese_executada', 'caso': {'evento_id': 'jp-1', 'indicador_primario': indicador,
                                                         'regiao_aws_destino': 'ap-northeast-3'},
                 'indicador': {'n_dias_validados': 7, 'n_dias_presenca': 0, 'n_dias_ausencia_validada': 7,
                               'n_dias_sem_cobertura_adequada': 2}}
    arquivo = pasta / 'resumo_investigacao.json'
    resumo = _gravar(arquivo, resultado)
    _gravar(pasta / 'manifesto_reproducao.json', {'saidas_sha256': {arquivo.name: resumo}})
    t, metadados = ler_evidencia_ipv4_osaka(tmp_path, 'ap-northeast-3', config, e)
    assert t[['evento_id', 'resultado_ipv4_previo']].values.tolist() == [['jp-1', 'ausencia_validada_previamente']]
    assert len(metadados) == 2
    assert ler_evidencia_ipv4_osaka(tmp_path, 'outro-destino', config, e)[0].empty
    _gravar(arquivo, resultado | {'status': 'alterado'})
    with pytest.raises(ValueError, match='Hash documental divergente'):
        ler_evidencia_ipv4_osaka(tmp_path, 'ap-northeast-3', config, e)


def test_integridade_e_regiao_documentais(tmp_path):
    config, _ = _documentos(tmp_path)
    with pytest.raises(ValueError, match='outra região'):
        ler_documentos_integrador(tmp_path, 'outra-regiao', config)
    indice = tmp_path / 'catalogo' / 'fontes_documentais.json'
    indice.write_text('{}', encoding='utf-8')
    with pytest.raises(ValueError, match='Hash documental divergente'):
        ler_documentos_integrador(tmp_path, 'ap-northeast-3', config)
