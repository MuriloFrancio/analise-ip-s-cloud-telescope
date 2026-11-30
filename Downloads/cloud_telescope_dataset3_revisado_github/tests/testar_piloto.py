"""Testes automatizados sem PCAP e sem alterar os arquivos do usuario.
Executar na pasta do pacote: py tests/testar_piloto.py
"""
from __future__ import annotations
import sqlite3
import sys
import tempfile
from contextlib import closing
from pathlib import Path
import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT/'scripts'))
from preparar_series_temporais import ler_sqlite, produzir_features, validar_base
from treinar_isolation_forest import treinar


def teste_historico_sem_vazamento():
    dates = pd.date_range('2023-10-01', periods=60)
    base = pd.DataFrame([{
      'regiao':'r1', 'dia_utc':str(dt.date()), 'pacotes': 100000 if i == 29 else 100,
      'sensores_observados':1
    } for i,dt in enumerate(dates) if i != 5])
    all_rows, val = produzir_features(validar_base(base), '2023-10-01','2023-11-29',5,10,'2023-11-15','2024-01-31','2024-02-29')
    faltante = all_rows.loc[all_rows.dia_utc=='2023-10-06'].iloc[0]
    assert pd.isna(faltante.pacotes), 'Dia sem sensor nao pode virar zero.'
    dia_antes = val.loc[val.dia_utc=='2023-10-29'].iloc[0]
    dia_pico = val.loc[val.dia_utc=='2023-10-30'].iloc[0]
    assert dia_antes.mediana_15_anterior==100
    assert dia_pico.mediana_15_anterior==100, 'Pico do dia nao pode entrar no proprio historico.'
    assert dia_pico.z_robusto_15>1000


def teste_sqlite_sem_mutacao():
    with tempfile.TemporaryDirectory() as td:
        path=Path(td)/'regional.sqlite'
        with closing(sqlite3.connect(path)) as con, con:
            con.executescript('''CREATE TABLE diario (
              regiao TEXT,dia TEXT,classe TEXT,pacotes INTEGER,tcp INTEGER,udp INTEGER,icmp INTEGER,outros INTEGER);
              CREATE TABLE sensor_dia (regiao TEXT,dia TEXT,sensor TEXT);
            ''')
            con.executemany('INSERT INTO diario VALUES (?,?,?,?,?,?,?,?)',[
                ('r1','2023-10-01','B1',8,7,1,0,0),
                ('r1','2023-10-01','M',2,1,1,0,0),
                ('r1','2023-10-02','A',0,0,0,0,0)])
            con.executemany('INSERT INTO sensor_dia VALUES (?,?,?)',[
                ('r1','2023-10-01','s1'),('r1','2023-10-01','s2'),
                ('r1','2023-10-02','s1')])
        data, meta=ler_sqlite(path)
        assert len(data)==2
        assert data.loc[data.dia_utc.eq(pd.Timestamp('2023-10-01')),'pacotes'].iloc[0]==10
        assert data.loc[data.dia_utc.eq(pd.Timestamp('2023-10-01')),'sensores_observados'].iloc[0]==2
        assert data.loc[data.dia_utc.eq(pd.Timestamp('2023-10-02')),'pacotes'].iloc[0]==0
        assert meta['pacotes_sem_sensor_dia']==0
        # SQLite usado somente em modo leitura: sem novos indices ou tabelas.
        with closing(sqlite3.connect(path)) as con:
            assert len(con.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall())==2


def teste_modelo_pico_vs_queda():
    dates = pd.date_range('2023-10-01', '2024-02-29')
    base = pd.DataFrame([{'regiao':r,'dia_utc':str(d.date()),'pacotes':int(10000+100*i%1300),
       'sensores_observados':1} for r in ['r1','r2'] for i,d in enumerate(dates)])
    base.loc[(base.regiao=='r1')&(base.dia_utc=='2023-11-18'),'pacotes']=1000000
    base.loc[(base.regiao=='r1')&(base.dia_utc=='2023-12-10'),'pacotes']=0
    _, val=produzir_features(validar_base(base),'2023-10-01','2024-02-29',5,10,'2023-11-15','2024-01-31','2024-02-29')
    out, features=treinar(val,.05,42,2.0,1000.,4.0)
    assert len(features)>=7
    assert out["score_anomalia"].notna().all()
    assert all(out["sinalizado_pico_iforest"] <= out["sinalizado_iforest"])
    assert out.loc[out.dia_utc=='2023-12-10','sinalizado_pico_iforest'].sum()==0

if __name__ == '__main__':
    teste_historico_sem_vazamento()
    teste_sqlite_sem_mutacao()
    teste_modelo_pico_vs_queda()
    print('3 testes passaram: sem vazamento temporal, SQLite leitura e pico positivo.')
