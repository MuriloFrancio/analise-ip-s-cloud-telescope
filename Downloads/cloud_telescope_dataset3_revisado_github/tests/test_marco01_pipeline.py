"""Integração reprodutível com um SQLite e artefatos pequenos, sem tocar no acervo."""

from contextlib import closing
import csv
import hashlib
import json
from pathlib import Path
import sqlite3
import sys
from tempfile import TemporaryDirectory

import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from cloud_telescope.pipeline import executar


def gravar_csv(arquivo, colunas, linhas):
    with arquivo.open('w', encoding='utf-8', newline='') as f:
        escritor = csv.writer(f)
        escritor.writerow(colunas)
        escritor.writerows(linhas)


def preparar_fontes(raiz):
    banco = raiz/'regional.sqlite'
    with closing(sqlite3.connect(banco)) as db, db:
        db.executescript("""
            CREATE TABLE diario (
                regiao TEXT, dia TEXT, classe TEXT, pacotes INTEGER, tcp INTEGER, udp INTEGER,
                icmp INTEGER, outros INTEGER, PRIMARY KEY (regiao, dia, classe)
            ) WITHOUT ROWID;
            CREATE TABLE sensor_dia (
                regiao TEXT, dia TEXT, sensor TEXT, PRIMARY KEY (regiao, dia, sensor)
            ) WITHOUT ROWID;
            CREATE TABLE portas_diarias (
                regiao TEXT, dia TEXT, classe TEXT, protocolo TEXT, porta INTEGER,
                pacotes INTEGER, tcp_syn INTEGER, PRIMARY KEY (regiao, dia, classe, protocolo, porta)
            ) WITHOUT ROWID;
            INSERT INTO diario VALUES ('me-south-1','2023-11-16','B1',10,10,0,0,0);
            INSERT INTO diario VALUES ('us-east-1','2023-11-17','B1',13,13,0,0,0);
            INSERT INTO sensor_dia VALUES ('me-south-1','2023-11-16','s1');
            INSERT INTO sensor_dia VALUES ('us-east-1','2023-11-17','s2');
            INSERT INTO portas_diarias VALUES ('me-south-1','2023-11-16','B1','TCP',80,8,3);
        """)
    catalogo = raiz/'catalogo'
    catalogo.mkdir()
    gravar_csv(catalogo/'eventos.csv', (
        'evento_id', 'categoria', 'titulo', 'escopo_contexto', 'data_referencia', 'data_ocorrencia',
        'data_divulgacao', 'data_disponibilidade_publica', 'instante_inicio_utc',
    ), [('evt-1', 'contexto', 'Acontecimento sintético', '', '2023-11-16', '', '', '',
         '2023-11-15T22:30:00-03:00')])
    gravar_csv(catalogo/'fontes.csv', ('fonte_id', 'tipo_fonte', 'publicador', 'data_publicacao_fonte', 'url'),
               [('f1', 'primaria', 'Fonte sintética', '', '')])
    gravar_csv(catalogo/'eventos_fontes.csv', ('evento_id', 'fonte_id', 'papel'),
               [('evt-1', 'f1', 'confirmacao_do_evento')])
    gravar_csv(catalogo/'eventos_indicadores.csv', (
        'indicador_id', 'evento_id', 'tipo_indicador', 'valor', 'protocolo', 'porta',
        'forca_associacao', 'fonte_id', 'observacoes',
    ), [])
    gravar_csv(raiz/'scores.csv',
               ('regiao', 'data_utc', 'pontuacao_anomalia', 'anomalia_iforest', 'particao'),
               [('me-south-1', '2023-11-16', .25, True, 'validacao')])
    gravar_csv(raiz/'episodios.csv', (
        'episodio_id', 'nivel', 'regiao', 'protocolo', 'porta', 'particao',
        'inicio_utc', 'fim_utc', 'dias_sinalizados',
    ), [('EP1', 'regional', 'me-south-1', '-', -1, 'validacao', '2023-11-16', '2023-11-16', 1)])
    gravar_csv(raiz/'dias.csv', (
        'episodio_id', 'nivel', 'regiao', 'protocolo', 'porta', 'particao', 'dia_utc',
        'pontuacao_anomalia', 'pico_iforest', 'pico_estatistico',
    ), [('EP1', 'regional', 'me-south-1', '-', -1, 'validacao', '2023-11-16', .25, True, False)])
    gravar_csv(raiz/'efeitos.csv', (
        'evento_id', 'regiao', 'escopo', 'data_ancora', 'janela_dias', 'ancora_referencia',
        'efeito_taxa', 'efeito_nb', 'n_placebo_nb_calendario', 'n_eventos_concorrentes',
    ), [('evt-1', 'me-south-1', 'TOTAL', '2023-11-16', 3, True, .1, None, 2, 0)])
    config = {
        'versao_config': '1.0.0', 'banco': banco.name, 'regioes': ['me-south-1'],
        'inicio_utc': '2023-11-16', 'fim_utc': '2023-11-17', 'escopos': ['TOTAL', 'TCP/80'],
        'pontuacoes': [{
            'fonte_id': 'sint-if', 'arquivo': 'scores.csv', 'layout': 'if_exp04',
            'escopos': ['TOTAL'], 'versao_modelo': 'sint-if-v1', 'fim_ajuste_utc': '2023-11-15',
        }],
        'episodios': {
            'fonte_id': 'sint-ep', 'arquivo': 'episodios.csv', 'fonte_id_dias': 'sint-dias',
            'arquivo_dias': 'dias.csv', 'namespace': 'teste', 'versoes_detector': {'regional': 'sint-if-v1'},
        },
        'eventos': {'fonte_id': 'sint-b', 'pasta': 'catalogo', 'versao_dataset': 'teste'},
        'avaliacoes': {'fonte_id': 'sint-av', 'arquivo': 'efeitos.csv', 'versao_avaliador': 'teste',
                       'janelas_dias': [3]},
    }
    caminho = raiz/'config.json'
    caminho.write_text(json.dumps(config), encoding='utf-8')
    return caminho


def test_pipeline_reproduz_e_preserva_banco_e_destino():
    with TemporaryDirectory() as tmp:
        raiz = Path(tmp)
        config = preparar_fontes(raiz)
        banco = raiz/'regional.sqlite'
        antes = hashlib.sha256(banco.read_bytes()).hexdigest()
        primeira = executar(raiz, config, raiz/'a')
        segunda = executar(raiz, config, raiz/'b')
        assert primeira == segunda
        assert {p.name: p.read_bytes() for p in (raiz/'a').iterdir()} == {
            p.name: p.read_bytes() for p in (raiz/'b').iterdir()
        }
        assert primeira['suporte'] == {
            'series_observadas': 2, 'series_zero_observado': 0, 'series_sem_registro': 2,
            'pontuacoes_disponiveis': 1, 'avaliacoes_sem_vinculo_original': 1,
            'dias_episodio_com_pontuacao_original': 1,
        }
        eventos = pd.read_csv(raiz/'a/eventos.csv')
        assert eventos.instante_inicio_utc.item() == '2023-11-16T01:30:00Z'
        assert pd.read_csv(raiz/'a/dias_episodio.csv').episodio_id.item() == 'teste:EP1'
        assert pd.read_csv(raiz/'a/correspondencias.csv').empty
        avaliacoes = pd.read_csv(raiz/'a/avaliacoes.csv')
        assert avaliacoes.episodio_id.isna().all()
        assert not avaliacoes.recorte_contem_janela.any()
        todas = executar(raiz, config, raiz/'todas', todas_regioes=True)
        assert todas['recorte']['regioes'] == ['me-south-1', 'us-east-1']
        assert todas['saidas']['series.csv']['linhas'] == 8
        assert todas['suporte']['series_zero_observado'] == 1
        assert hashlib.sha256(banco.read_bytes()).hexdigest() == antes
        with pytest.raises(FileExistsError):
            executar(raiz, config, raiz/'a')
        assert (raiz/'a/manifesto_execucao.json').read_bytes() == (raiz/'b/manifesto_execucao.json').read_bytes()


def test_pipeline_publica_contratos_vazios_para_etapas_sem_fonte():
    with TemporaryDirectory() as tmp:
        raiz = Path(tmp)
        caminho = preparar_fontes(raiz)
        config = json.loads(caminho.read_text(encoding='utf-8'))
        config.update(episodios=None, avaliacoes=None, pontuacoes=[])
        alternativa = raiz/'sem_fontes_opcionais.json'
        alternativa.write_text(json.dumps(config), encoding='utf-8')
        m = executar(raiz, alternativa, raiz/'parcial')
        for nome in ('pontuacoes', 'episodios', 'dias_episodio', 'avaliacoes', 'correspondencias'):
            assert m['saidas'][f'{nome}.csv']['linhas'] == 0
            assert pd.read_csv(raiz/f'parcial/{nome}.csv').empty
        assert m['saidas']['eventos.csv']['linhas'] == 1
