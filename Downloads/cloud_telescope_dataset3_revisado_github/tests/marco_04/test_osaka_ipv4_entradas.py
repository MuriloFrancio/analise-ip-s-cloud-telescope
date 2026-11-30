"""Exercita as chaves de consulta e os estados de cobertura sem dados reais."""

from ipaddress import IPv4Address
import sqlite3

import pandas as pd
import pytest

from cloud_telescope.osaka_ipv4.entradas import REGIAO, _ler_presencas, marcar_presencas


def test_consulta_blob_exata_isolada_por_regiao_e_data(tmp_path):
    caminho = tmp_path / 'origens.sqlite'
    ip = '192.0.2.1'
    with sqlite3.connect(caminho) as con:
        con.execute('''CREATE TABLE ip_regiao_dia (
            ip BLOB NOT NULL, regiao TEXT NOT NULL, dia TEXT NOT NULL, prefixo24 BLOB NOT NULL,
            PRIMARY KEY(ip, regiao, dia)) WITHOUT ROWID''')
        alt = '192.0.2.2'
        valores = [(ip, REGIAO, '2024-01-11'), (ip, 'ap-northeast-1', '2024-01-12'),
                   (alt, REGIAO, '2024-01-12'), (ip, REGIAO, '2024-01-13')]
        con.executemany('INSERT INTO ip_regiao_dia VALUES (?, ?, ?, ?)', [
            (IPv4Address(endereco).packed, regiao, dia, IPv4Address(endereco).packed[:3])
            for endereco, regiao, dia in valores
        ])
    dias, meta = _ler_presencas(caminho, ip, REGIAO, '2024-01-11', '2024-01-12')
    assert dias == {'2024-01-11'}
    assert meta['ip_blob_hex'] == 'c0000201'
    assert meta['modo'] == 'somente_leitura'
    with pytest.raises(ValueError, match='Osaka'):
        _ler_presencas(caminho, ip, 'ap-northeast-1', '2024-01-11', '2024-01-12')


def test_presenca_validada_e_ausencia_sem_completude_sao_distintas():
    tabela = pd.DataFrame({
        'regiao': [REGIAO]*4,
        'data_utc': [f'2024-01-{d:02}' for d in range(11, 15)],
        'observacao_valida': [True, True, False, False],
        'ausencia_pode_ser_zero': [True, True, False, False],
    })
    r = marcar_presencas(tabela, {'2024-01-11', '2024-01-14'})
    assert r.estado_presenca.tolist() == [
        'presenca_observada', 'ausencia_validada', 'sem_cobertura_adequada', 'sem_cobertura_adequada',
    ]
    assert r.presente.iloc[:2].tolist() == [1, 0]
    assert r.presente.iloc[2:].isna().all()
    assert r.registro_ip_indice.tolist() == [True, False, False, True]
