"""Casos sintéticos dos contratos versionados do Marco 1."""

from datetime import date, datetime, timezone

import numpy as np
import pandas as pd
import pytest

from cloud_telescope.contratos import (
    COLUNAS,
    VERSAO_CONTRATOS,
    normalizar_dia_utc,
    normalizar_instante_utc,
    validar_escopo,
    validar_relacoes,
    validar_tabela,
)


def tabela(nome, *linhas):
    return pd.DataFrame(linhas, columns=COLUNAS[nome])


def series_exemplo():
    return tabela(
        'series',
        ('me-south-1', '2023-11-20', 'TOTAL', 'observada', 5, 100, 'observado_positivo', 'sqlite'),
        ('me-south-1', '2023-11-21', 'TOTAL', 'observada', 5, 0, 'observado_zero', 'sqlite'),
        ('me-south-1', '2023-11-22', 'TOTAL', 'sem_registro', pd.NA, pd.NA, 'ausente', 'sqlite'),
    )


def evento_exemplo(**alteracoes):
    linha = {
        'evento_id': 'EVENTO-01', 'versao_dataset': 'dataset_b_v02', 'categoria': 'incidente',
        'titulo': 'Acontecimento de teste', 'alcance_contextual': 'Contexto documental',
        'referencia_utc': '2023-11-21', 'instante_inicio_utc': '2023-11-20T23:30:00Z',
        'fontes_ids': '["DOC-01"]', 'servicos_documentados': '["TCP/80"]', 'fonte_id': 'eventos_v02',
    }
    return tabela('eventos', {**linha, **alteracoes})


def test_normalizacao_distingue_data_civil_e_instante():
    assert VERSAO_CONTRATOS == '1.0.0'
    assert normalizar_dia_utc('2024-02-29') == '2024-02-29'
    assert normalizar_dia_utc(date(2024, 2, 29)) == '2024-02-29'
    assert normalizar_dia_utc('2024-03-01T01:00:00+03:00') == '2024-02-29'
    assert normalizar_dia_utc('2024-02-29T23:30:00-03:00') == '2024-03-01'
    assert normalizar_instante_utc('2024-02-29T23:30:00.123456789-03:00') == '2024-03-01T02:30:00.123456789Z'
    assert normalizar_instante_utc(datetime(2024, 2, 29, tzinfo=timezone.utc)) == '2024-02-29T00:00:00Z'
    for ausente in (None, '', pd.NaT, pd.NA, np.nan):
        assert normalizar_instante_utc(ausente) is None
        with pytest.raises(ValueError, match='ausente'):
            normalizar_dia_utc(ausente)

    for sem_fuso in ('2024-02-29T01:00:00', datetime(2024, 2, 29), pd.Timestamp('2024-02-29')):
        with pytest.raises(ValueError, match='offset explícito'):
            normalizar_dia_utc(sem_fuso)
    with pytest.raises(ValueError):
        normalizar_dia_utc('2023-02-29')
    with pytest.raises(ValueError, match='offset explícito'):
        normalizar_instante_utc('2024-02-29')


def test_escopo_exige_limites_e_representacao_canonica():
    for valido in ('TOTAL', 'TCP', 'UDP', 'ICMP', 'OUTROS', 'TCP/0', 'UDP/65535'):
        assert validar_escopo(valido) == valido
    for invalido in ('all', 'tcp', 'udp/80', 'TCP/080', 'TCP/-1', 'TCP/65536', 'ICMP/8', 'TCP/80 ', None):
        with pytest.raises(ValueError, match='Escopo'):
            validar_escopo(invalido)


def test_serie_distingue_zero_observado_ausencia_e_esquema():
    series = series_exemplo()
    validar_tabela('series', series)
    sem_sensor_com_zero = series.copy()
    sem_sensor_com_zero.loc[2, 'pacotes'] = 0
    with pytest.raises(ValueError, match='ficam ausentes'):
        validar_tabela('series', sem_sensor_com_zero)
    cobertura_false = series.copy()
    cobertura_false.loc[1, 'sensores'] = False
    with pytest.raises(ValueError, match='Contagem inteira'):
        validar_tabela('series', cobertura_false)
    with pytest.raises(ValueError, match='chave repetida'):
        validar_tabela('series', pd.concat([series, series.iloc[:1]], ignore_index=True))
    with pytest.raises(ValueError, match='em ordem'):
        validar_tabela('series', series.assign(legado=True))


def test_pontuacao_false_explicito_e_estado_vinculado_a_cobertura():
    pontuacoes = tabela(
        'pontuacoes',
        ('me-south-1', '2023-11-20', 'TOTAL', 'if', 'if_v1', 'escore_anomalia_if', 0., False,
         'disponivel', '2023-11-19', True, 'if_csv'),
        ('me-south-1', '2023-11-21', 'TOTAL', 'if', 'if_v1', 'escore_anomalia_if', None, None,
         'sem_pontuacao', '2023-11-19', None, 'if_csv'),
        ('me-south-1', '2023-11-22', 'TOTAL', 'if', 'if_v1', 'escore_anomalia_if', None, None,
         'sem_cobertura', '2023-11-19', None, 'if_csv'),
    )
    fontes = {'sqlite', 'if_csv'}
    validar_relacoes({'series': series_exemplo(), 'pontuacoes': pontuacoes}, fontes)
    invalida = pontuacoes.copy()
    invalida.loc[2, 'sinalizado'] = False
    with pytest.raises(ValueError, match='indisponível'):
        validar_tabela('pontuacoes', invalida)
    invalida = pontuacoes.copy()
    invalida.loc[0, 'valor'] = np.inf
    with pytest.raises(ValueError, match='finito'):
        validar_tabela('pontuacoes', invalida)
    invalida = pontuacoes.copy()
    invalida.loc[0, 'fim_ajuste_utc'] = '2023-11-20'
    with pytest.raises(ValueError, match='corte compatível'):
        validar_tabela('pontuacoes', invalida)
    invalida = pontuacoes.copy()
    invalida.loc[2, 'estado'] = 'sem_pontuacao'
    with pytest.raises(ValueError, match='cobertura da série'):
        validar_relacoes({'series': series_exemplo(), 'pontuacoes': invalida}, fontes)


def test_episodio_preserva_namespace_intervalo_e_contagem_originais():
    episodios = tabela(
        'episodios', ('exp04:E01', 'E01', 'me-south-1', 'TOTAL', '2023-11-18', '2023-11-25', 8, 'if_v1', 'catalogo'),
    )
    dias = tabela('dias_episodio', ('exp04:E01', '2023-11-20', 'me-south-1', 'TOTAL', 'dias_catalogo'))
    tabelas = {'series': series_exemplo(), 'episodios': episodios, 'dias_episodio': dias}
    fontes = {'sqlite', 'catalogo', 'dias_catalogo'}
    validar_relacoes(tabelas, fontes)
    invalida = episodios.copy()
    invalida.loc[0, 'episodio_id'] = 'E01'
    with pytest.raises(ValueError, match='namespace'):
        validar_tabela('episodios', invalida)
    invalida = episodios.copy()
    invalida.loc[0, 'dias_sinalizados'] = 9
    with pytest.raises(ValueError, match='duração'):
        validar_tabela('episodios', invalida)
    invalida = dias.copy()
    invalida.loc[0, 'data_utc'] = '2023-11-19'
    with pytest.raises(ValueError, match='referência inexistente'):
        validar_relacoes({**tabelas, 'dias_episodio': invalida}, fontes)


def test_eventos_vinculos_e_faixa_avaliada_usam_chaves_explicitas():
    avaliacoes = tabela('avaliacoes', (
        'A-01', 'EVENTO-01', 'me-south-1', 'TOTAL', '2023-11-21', 7, 'exp06',
        .8, .9, 0, 0, False, None, 'sem_vinculo_original', 'exp06_csv',
    ))
    tabelas = {
        'series': series_exemplo(), 'eventos': evento_exemplo(), 'avaliacoes': avaliacoes,
        'correspondencias': tabela('correspondencias'),
    }
    fontes = {'sqlite': {}, 'eventos_v02': {}, 'exp06_csv': {}}
    validar_relacoes(tabelas, fontes)
    with pytest.raises(ValueError, match='protocolo e porta'):
        validar_tabela('eventos', evento_exemplo(servicos_documentados='["TOTAL"]'))
    with pytest.raises(ValueError, match='sem registro no manifesto'):
        validar_relacoes(tabelas, {'sqlite', 'eventos_v02'})
    with pytest.raises(ValueError, match='referência inexistente'):
        validar_relacoes({**tabelas, 'eventos': evento_exemplo(evento_id='FORA')}, fontes)
    errada = avaliacoes.assign(recorte_contem_janela=True)
    with pytest.raises(ValueError, match='inclusão da janela'):
        validar_relacoes({**tabelas, 'avaliacoes': errada}, fontes)
    repetida = avaliacoes.assign(avaliacao_id='A-02')
    with pytest.raises(ValueError, match='chave natural repetida'):
        validar_tabela('avaliacoes', pd.concat([avaliacoes, repetida]))
