from contextlib import closing
from ipaddress import IPv4Address
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory

import pandas as pd
import pytest

from cloud_telescope.estudo_regional.geografia import BANCO, origens_por_dia, resumir_cobertura


@pytest.fixture
def origem_sintetica():
    with TemporaryDirectory(prefix='f42_geo_') as pasta:
        raiz = Path(pasta)
        banco = raiz / BANCO
        banco.parent.mkdir(parents=True)
        with closing(sqlite3.connect(banco)) as c, c:
            c.executescript('''
                CREATE TABLE diario (
                    regiao TEXT, dia TEXT, classe TEXT, pacotes INTEGER, tcp INTEGER, udp INTEGER, icmp INTEGER,
                    outros INTEGER, PRIMARY KEY(regiao,dia,classe)
                ) WITHOUT ROWID;
                CREATE TABLE sensor_dia (
                    regiao TEXT, dia TEXT, sensor TEXT, PRIMARY KEY(regiao,dia,sensor)
                ) WITHOUT ROWID;
                CREATE TABLE ip_regiao_dia (
                    ip BLOB, regiao TEXT, dia TEXT, classe TEXT, prefixo24 BLOB, PRIMARY KEY(ip,regiao,dia)
                ) WITHOUT ROWID;
                CREATE TABLE ip_regiao (
                    ip BLOB, regiao TEXT, classe TEXT, prefixo24 BLOB, PRIMARY KEY(ip,regiao)
                ) WITHOUT ROWID;
                CREATE INDEX idx_ipregiao_dia_regiao ON ip_regiao_dia(regiao,dia,classe);
                INSERT INTO sensor_dia VALUES
                    ('us-east-1','2024-01-02','s1'),
                    ('us-east-1','2024-01-02','s2'),
                    ('us-east-1','2024-01-03','s1'),
                    ('sa-east-1','2024-01-02','s1');
            ''')
            for texto, regiao, classe in (
                ('192.0.2.2','us-east-1','B1'), ('192.0.2.3','us-east-1','A'),
                ('198.51.100.4','us-east-1','M'), ('192.0.2.3','sa-east-1','A'),
            ):
                ip = IPv4Address(texto).packed
                c.execute('INSERT INTO ip_regiao_dia VALUES (?,?,"2024-01-02",?,?)',(ip,regiao,classe,ip[:3]))
                c.execute('INSERT INTO ip_regiao VALUES (?,?,?,?)',(ip,regiao,classe,ip[:3]))
        yield raiz, banco


def test_presenca_ipv4_prefixo_e_exposicao_preservam_destino(origem_sintetica):
    raiz, banco = origem_sintetica
    original = banco.read_bytes()
    t = origens_por_dia(raiz,'us-east-1','2024-01-01T23:30:00-03:00','2024-01-04').set_index('data_utc')
    assert t.index.to_list() == ['2024-01-02','2024-01-03','2024-01-04']
    assert t.loc['2024-01-02',['sensores','ips_distintos','prefixos24_distintos']].to_list() == [2,3,2]
    assert t.loc['2024-01-03',['sensores','ips_distintos','prefixos24_distintos']].to_list() == [1,0,0]
    assert t.loc['2024-01-04',['sensores','ips_distintos','prefixos24_distintos']].isna().all()
    assert t.at['2024-01-02','estado_atribuicao_origem'] == 'nao_atribuivel_sem_base_historica'
    assert t.at['2024-01-04','estado_atribuicao_origem'] == 'sem_registro_sensor'
    outra = origens_por_dia(raiz,'sa-east-1','2024-01-02','2024-01-02')
    assert outra.ips_distintos.to_list() == [1]
    assert outra.prefixos24_distintos.to_list() == [1]
    assert set(t.columns) == {'regiao','sensores','ips_distintos','prefixos24_distintos','cobertura','estado_atribuicao_origem'}
    assert banco.read_bytes() == original


def test_resumo_conserva_ipv4_nao_atribuido_e_ausencia(origem_sintetica):
    raiz, _ = origem_sintetica
    t = origens_por_dia(raiz,'us-east-1','2024-01-02','2024-01-04')
    r = resumir_cobertura(t, {'sintetico':('2024-01-02','2024-01-04')}).iloc[0]
    assert r.n_regiao_dias_esperados == 3
    assert r.n_regiao_dias_sem_sensor == 1
    assert r.n_incidencias_ip_regiao_dia_pais_indisponivel == r.n_incidencias_ip_regiao_dia == 3
    assert r.n_incidencias_ip_regiao_dia_asn_indisponivel == 3
    assert r.n_incidencias_ip_regiao_dia_pais_atribuido == r.n_incidencias_ip_regiao_dia_asn_atribuido == 0
    assert r.disponivel_origem_ip and r.disponivel_origem_prefixo24
    assert not r.disponivel_pais_asn_historico and not r.disponivel_vinculo_origem_servico

    t.loc[t.cobertura.eq('sem_registro'),'ips_distintos'] = 0
    with pytest.raises(ValueError, match='discordam'):
        resumir_cobertura(t, {'sintetico':('2024-01-02','2024-01-04')})


def test_recorte_ipv4_nao_varre_sem_indice_publicado(origem_sintetica):
    raiz, banco = origem_sintetica
    with closing(sqlite3.connect(banco)) as c, c:
        c.execute('DROP INDEX idx_ipregiao_dia_regiao')
    with pytest.raises(ValueError, match='índice cobridor'):
        origens_por_dia(raiz,'us-east-1','2024-01-02','2024-01-03')

