from contextlib import closing
from pathlib import Path
import sqlite3
import sys
from tempfile import TemporaryDirectory

import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from cloud_telescope.contratos import COLUNAS
from cloud_telescope.repositorio_sqlite import ler_series


@pytest.fixture
def banco():
    with TemporaryDirectory(prefix='sqlite marco ') as pasta:
        caminho = Path(pasta) / 'regional teste.sqlite'
        with closing(sqlite3.connect(caminho)) as conexao, conexao:
            conexao.executescript('''
                CREATE TABLE diario (
                    regiao TEXT, dia TEXT, classe TEXT, pacotes INTEGER, tcp INTEGER,
                    udp INTEGER, icmp INTEGER, outros INTEGER, PRIMARY KEY (regiao,dia,classe)
                ) WITHOUT ROWID;
                CREATE TABLE sensor_dia (
                    regiao TEXT, dia TEXT, sensor TEXT, PRIMARY KEY (regiao,dia,sensor)
                ) WITHOUT ROWID;
                CREATE TABLE portas_diarias (
                    regiao TEXT, dia TEXT, classe TEXT, protocolo TEXT, porta INTEGER,
                    pacotes INTEGER, tcp_syn INTEGER, PRIMARY KEY (regiao,dia,classe,protocolo,porta)
                ) WITHOUT ROWID;
                CREATE INDEX idx_diario_classe ON diario(classe, dia DESC);
                INSERT INTO diario VALUES
                    ('sa-east-1','2024-02-01','A',8,3,4,1,0),
                    ('sa-east-1','2024-02-01','M',4,0,3,0,1),
                    ('us-east-1','2024-02-02','B2',10,2,0,7,1);
                INSERT INTO sensor_dia VALUES
                    ('sa-east-1','2024-02-01','sensor_a'),
                    ('sa-east-1','2024-02-01','sensor_b'),
                    ('sa-east-1','2024-02-03','sensor_a'),
                    ('us-east-1','2024-02-02','sensor_c');
                INSERT INTO portas_diarias VALUES
                    ('sa-east-1','2024-02-01','A','TCP',443,2,2),
                    ('sa-east-1','2024-02-01','M','TCP',443,1,0),
                    ('sa-east-1','2024-02-01','A','UDP',53,2,0),
                    ('sa-east-1','2024-02-01','M','TCP',80,1,0);
            ''')
        yield caminho


def test_agrega_classes_sem_multiplicar_sensores_e_reune_regioes_e_servicos(banco):
    antes = banco.read_bytes()
    escopos = ['TOTAL', 'TCP', 'UDP', 'ICMP', 'OUTROS', 'TCP/443', 'UDP/53']
    series, meta = ler_series(banco, 'todas', '2024-02-01', '2024-02-03', escopos)
    assert list(series) == list(COLUNAS['series'])
    assert len(series) == 2 * 3 * len(escopos)
    assert str(series.pacotes.dtype) == str(series.sensores.dtype) == 'Int64'
    assert meta['regioes_disponiveis'] == ['sa-east-1', 'us-east-1']
    dados = series.set_index(['regiao', 'data_utc', 'escopo'])
    dia1 = dados.loc['sa-east-1', '2024-02-01']
    assert dia1.pacotes.to_dict() == {
        'ICMP': 1, 'OUTROS': 1, 'TCP': 3, 'TCP/443': 3, 'TOTAL': 12, 'UDP': 7, 'UDP/53': 2,
    }
    assert dia1.sensores.eq(2).all()
    assert dia1.estado_trafego.eq('observado_positivo').all()
    assert dados.loc[('us-east-1', '2024-02-02', 'TCP/443'), 'pacotes'] == 0
    assert banco.read_bytes() == antes
    assert meta['tabelas']['portas_diarias']['chave_primaria'] == ['regiao', 'dia', 'classe', 'protocolo', 'porta']
    indices = {indice['nome']: indice for indice in meta['tabelas']['diario']['indices']}
    assert indices['idx_diario_classe']['chaves'][1]['ordem_descendente']
    for chave in ('sha256_esquema', 'sha256_resultados', 'sha256'):
        assert len(meta[chave]) == 64


def test_ausencia_e_zero_em_servico_e_agregado(banco):
    series, meta = ler_series(banco, ['sa-east-1'], '2024-02-01', '2024-02-03', ['TCP/1234', 'TOTAL'])
    dados = series.set_index(['data_utc', 'escopo'])
    assert dados.loc[('2024-02-01', 'TCP/1234'), 'estado_trafego'] == 'observado_zero'
    assert dados.loc[('2024-02-03', 'TOTAL'), 'pacotes'] == 0
    assert dados.loc[('2024-02-03', 'TOTAL'), 'cobertura'] == 'observada'
    assert dados.loc['2024-02-02', 'cobertura'].eq('sem_registro').all()
    assert dados.loc['2024-02-02', 'estado_trafego'].eq('ausente').all()
    assert dados.loc['2024-02-02', ['pacotes', 'sensores']].isna().all().all()
    invertida, repetida = ler_series(banco, ['sa-east-1'], '2024-02-01', '2024-02-03', ['TOTAL', 'TCP/1234'])
    pd.testing.assert_frame_equal(invertida, series)
    assert repetida['sha256'] == meta['sha256']


def test_chave_primaria_incompativel_falha_antes_da_consulta(banco):
    with closing(sqlite3.connect(banco)) as conexao, conexao:
        conexao.executescript('''
            ALTER TABLE sensor_dia RENAME TO sensor_dia_original;
            CREATE TABLE sensor_dia (
                regiao TEXT, dia TEXT, sensor TEXT, PRIMARY KEY (regiao,sensor,dia)
            ) WITHOUT ROWID;
        ''')
    with pytest.raises(ValueError, match='chave primária de sensor_dia'):
        ler_series(banco, 'todas', '2024-02-01', '2024-02-03', ['TOTAL'])


def test_volume_sem_sensor_e_regiao_desconhecida_falham(banco):
    with pytest.raises(ValueError, match='Regiões inexistentes'):
        ler_series(banco, ['af-south-1'], '2024-02-01', '2024-02-03', ['TOTAL'])
    with closing(sqlite3.connect(banco)) as conexao, conexao:
        conexao.execute("DELETE FROM sensor_dia WHERE regiao='us-east-1'")
    with pytest.raises(ValueError, match='pacotes em região e dia sem sensor'):
        ler_series(banco, ['us-east-1'], '2024-02-02', '2024-02-02', ['TOTAL'])
