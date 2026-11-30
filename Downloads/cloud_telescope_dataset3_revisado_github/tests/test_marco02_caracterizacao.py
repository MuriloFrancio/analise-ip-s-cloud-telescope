from contextlib import closing
import json
from pathlib import Path
import sqlite3
import sys
from tempfile import TemporaryDirectory

import numpy as np
import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from cloud_telescope.deteccao.caracterizacao import CONFIG_PADRAO, RAIZ, caracterizar
from cloud_telescope.deteccao.caracterizacao_sqlite import consultar_diversidade


@pytest.fixture
def entrada():
    with TemporaryDirectory(prefix='caracterizacao_m2_') as tmp:
        pasta = Path(tmp)
        banco = pasta / 'regional.sqlite'
        with closing(sqlite3.connect(banco)) as conexao, conexao:
            conexao.executescript('''
                CREATE TABLE diario(regiao TEXT,dia TEXT,classe TEXT,pacotes INTEGER,tcp INTEGER,udp INTEGER,
                    icmp INTEGER,outros INTEGER,PRIMARY KEY(regiao,dia,classe)) WITHOUT ROWID;
                CREATE TABLE sensor_dia(regiao TEXT,dia TEXT,sensor TEXT,PRIMARY KEY(regiao,dia,sensor)) WITHOUT ROWID;
                CREATE TABLE portas_diarias(regiao TEXT,dia TEXT,classe TEXT,protocolo TEXT,porta INTEGER,
                    pacotes INTEGER,tcp_syn INTEGER,PRIMARY KEY(regiao,dia,classe,protocolo,porta)) WITHOUT ROWID;
                CREATE TABLE ip_regiao_dia(ip BLOB,regiao TEXT,dia TEXT,classe TEXT,PRIMARY KEY(ip,regiao,dia)) WITHOUT ROWID;
                CREATE INDEX idx_ip_regiao_dia ON ip_regiao_dia(regiao,dia,classe);
                INSERT INTO diario VALUES
                    ('sa-east-1','2023-10-01','A',10,8,2,0,0),
                    ('sa-east-1','2023-10-01','M',2,2,0,0,0),
                    ('sa-east-1','2023-10-02','A',2,1,0,1,0),
                    ('sa-east-1','2023-10-04','A',101,100,1,0,0);
                INSERT INTO sensor_dia VALUES
                    ('sa-east-1','2023-10-01','1'),('sa-east-1','2023-10-01','2'),
                    ('sa-east-1','2023-10-02','1'),('sa-east-1','2023-10-04','3');
                INSERT INTO portas_diarias VALUES
                    ('sa-east-1','2023-10-01','A','TCP',80,3,0),('sa-east-1','2023-10-01','M','TCP',80,2,0),
                    ('sa-east-1','2023-10-01','A','TCP',443,5,0),('sa-east-1','2023-10-01','A','UDP',53,2,0),
                    ('sa-east-1','2023-10-02','A','TCP',-1,1,0),
                    ('sa-east-1','2023-10-04','A','TCP',22,100,0),('sa-east-1','2023-10-04','A','UDP',80,1,0);
                INSERT INTO ip_regiao_dia VALUES
                    (x'01000001','sa-east-1','2023-10-01','A'),(x'01000002','sa-east-1','2023-10-01','M'),
                    (x'01000001','sa-east-1','2023-10-02','A'),(x'01000001','sa-east-1','2023-10-04','A');
            ''')
        config = json.loads((RAIZ / CONFIG_PADRAO).read_text(encoding='utf-8'))
        config.update(banco=banco.name, inicio_utc='2023-10-01', fim_utc='2023-10-04',
                      particoes={'treino_inicial': ['2023-10-01', '2023-10-02'], 'desenvolvimento': ['2023-10-03', '2023-10-04']},
                      janelas_historicas={'7': 1, '15': 2})
        (pasta / 'config.json').write_text(json.dumps(config), encoding='utf-8')
        yield pasta, banco


def test_ranking_restringe_datas_e_devolve_empate_canonico(entrada):
    _, banco = entrada
    antes = banco.read_bytes()
    portas, ips, ranking, meta = consultar_diversidade(banco, ['sa-east-1'], '2023-10-01', '2023-10-04', '2023-10-02', 2)
    assert ranking.escopo.tolist() == ['TCP/80', 'TCP/443', 'UDP/53']
    assert ranking.pacotes_treino.tolist() == [5, 5, 2]
    tcp = portas.query('protocolo == "TCP" and data_utc == "2023-10-01"').iloc[0]
    assert (tcp.portas_distintas, tcp.soma_quadrados, tcp.pacotes_porta) == (2, 50, 10)
    assert ips.ips_distintos.tolist() == [2, 1, 1]
    assert meta['ips_distintos_calculados']
    assert banco.read_bytes() == antes


def test_execucao_preserva_ausencia_zero_e_passado_e_protege_destino(entrada):
    pasta, banco = entrada
    antes = banco.read_bytes()
    resumo = caracterizar(pasta, 'config.json', 'resultado')
    caminho = pasta / 'resultado'
    assert resumo['n_regiao_dias'] == 4
    assert resumo['n_regiao_dias_observados'] == 3
    assert resumo['soma_pacotes_por_escopo'] == {'TOTAL': 115, 'TCP': 111, 'UDP': 3, 'ICMP': 1, 'OUTROS': 0}
    painel = pd.read_csv(caminho / 'painel_atributos_diarios.csv').set_index('data_utc')
    assert painel.loc['2023-10-01', 'hhi_tcp'] == .5
    assert painel.loc['2023-10-02', 'portas_tcp_distintas'] == 0
    assert painel.loc['2023-10-02', 'pacotes_sem_porta_tcp'] == 1
    assert painel.loc['2023-10-02', 'variacao_log_7'] == pytest.approx(np.log1p(2) - np.log1p(6))
    assert pd.isna(painel.loc['2023-10-03', 'pacotes_total'])
    assert pd.isna(painel.loc['2023-10-04', 'variacao_log_ontem'])
    assert (caminho / 'relatorio_fase_21.md').is_file()
    assert banco.read_bytes() == antes
    with pytest.raises(FileExistsError, match='saída já existe'):
        caracterizar(pasta, 'config.json', 'resultado')
    repetido = caracterizar(pasta, 'config.json', 'resultado_repetido')
    for arquivo in ('series_contrato.csv', 'series_servicos_contrato.csv', 'escopos_selecionados.csv',
                    'metricas_portas_diarias.csv', 'distribuicao_atributos.csv'):
        assert repetido['arquivos'][arquivo]['sha256'] == resumo['arquivos'][arquivo]['sha256']
    assert banco.read_bytes() == antes
