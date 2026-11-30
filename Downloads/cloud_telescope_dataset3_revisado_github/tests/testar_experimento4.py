#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Testes de integração com dados FICTÍCIOS (nunca usados como achado científico)."""
from __future__ import annotations
from contextlib import closing
from datetime import timedelta
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import unittest

import pandas as pd

ROOT=Path(__file__).resolve().parent.parent
SCRIPTS=ROOT/'scripts'
sys.path.insert(0,str(SCRIPTS))
from preparar_atributos_multiescala import (
    abrir_leitura, checar_esquema, ler_regional, inventariar_portas,
    escolher_portas, grade_regional, adicionar_historico)


def criar_sqlite_ficticio(path):
    dias=pd.date_range('2023-10-01','2024-03-04')
    regioes=['me-south-1','ap-southeast-3','us-west-2','sa-east-1']
    with closing(sqlite3.connect(path)) as db, db:
        db.executescript('''
        CREATE TABLE diario (regiao TEXT,dia TEXT,classe TEXT,pacotes INTEGER,
          tcp INTEGER,udp INTEGER,icmp INTEGER,outros INTEGER);
        CREATE TABLE sensor_dia (regiao TEXT,dia TEXT,sensor TEXT);
        CREATE TABLE portas_diarias (regiao TEXT,dia TEXT,classe TEXT,
          protocolo TEXT,porta INTEGER,pacotes INTEGER,tcp_syn INTEGER);
        ''')
        diarios=[];sensores=[];portas=[]
        for r_idx,reg in enumerate(regioes):
            for i,dt in enumerate(dias):
                dia=str(dt.date())
                if reg=='sa-east-1' and dia=='2023-10-10':
                    # dia ausente, sem cobertura de sensor
                    continue
                sensores.extend([(reg,dia,f'sensor_{reg}_0'),(reg,dia,f'sensor_{reg}_1')])
                # Gerar volumes por porta e protocolo de forma controlada e heterogênea.
                n23=40+(i%6)*3+r_idx*2
                n22=20+(i%9) if i%3 else 0
                n123=12+i%4
                if reg=='me-south-1' and dia in ('2023-11-19','2023-11-20','2023-11-21'):
                    n23*=25
                if reg=='ap-southeast-3' and dia in ('2024-02-05','2024-02-06'):
                    n123*=30
                # Novo serviço após o treino - não pode entrar pela seleção baseada no futuro.
                n8443=600 if dt>=pd.Timestamp('2023-11-20') and i%3==0 else 0
                # Porta raríssima, presente no primeiro dia apenas.
                n3333=50 if i==0 else 0
                icmp=300+i%15
                tcp=n23+n22+n8443+n3333
                udp=n123
                diarios.append((reg,dia,'M',tcp+udp+icmp,tcp,udp,icmp,0))
                for proto,port,count,syn in [('TCP',23,n23,int(n23*.85)),('TCP',22,n22,int(n22*.9)),
                    ('UDP',123,n123,0),('TCP',8443,n8443,int(n8443*.8)),('TCP',3333,n3333,50 if n3333 else 0)]:
                    if count:
                        portas.append((reg,dia,'M',proto,port,int(count),int(syn)))
        db.executemany('INSERT INTO sensor_dia VALUES (?,?,?)',sensores)
        db.executemany('INSERT INTO diario VALUES (?,?,?,?,?,?,?,?)',diarios)
        db.executemany('INSERT INTO portas_diarias VALUES (?,?,?,?,?,?,?)',portas)
        db.commit()


class Experimento4Testes(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.base=Path(self.temp.name)
        self.db=self.base/'regional_teste.sqlite'
        criar_sqlite_ficticio(self.db)
    def tearDown(self):self.temp.cleanup()

    def test_historico_sem_futuro_e_sem_cobertura(self):
        with closing(abrir_leitura(self.db)) as con:
            checar_esquema(con)
            pac,sens,sem=ler_regional(con,'2023-10-01','2023-11-30')
            self.assertEqual(sem,0)
            r=grade_regional(pac,sens,'2023-10-01','2023-11-30')
            self.assertTrue(pd.isna(r[(r.regiao=='sa-east-1')&
                  (r.data_utc==pd.Timestamp('2023-10-10'))].pacotes.iloc[0]))
            atributos=adicionar_historico(r,['regiao'],5,10)
            antes=atributos[(atributos.regiao=='me-south-1')&
                (atributos.data_utc==pd.Timestamp('2023-11-19'))].iloc[0]
            spike=atributos[(atributos.regiao=='me-south-1')&
                (atributos.data_utc==pd.Timestamp('2023-11-20'))].iloc[0]
            self.assertLess(antes.mediana_15_anterior,1000)
            self.assertLess(spike.mediana_15_anterior,1000)
            self.assertGreater(spike.z_robusto_15,4)

    def test_selecao_portas_nao_vaza_futuro(self):
        with closing(abrir_leitura(self.db)) as con:
            catalogo=inventariar_portas(con,'2023-10-01','2024-03-04','2023-11-15')
            escolhas=escolher_portas(catalogo,10,7,200)
            self.assertIn(('TCP',23),escolhas)
            self.assertIn(('UDP',123),escolhas)
            self.assertNotIn(('TCP',8443),escolhas)
            self.assertNotIn(('TCP',3333),escolhas)
            novo=catalogo[(catalogo.protocolo=='TCP')&(catalogo.porta==8443)].iloc[0]
            self.assertEqual(novo.pacotes_treino,0)
            self.assertGreaterEqual(novo.primeiro_dia,'2023-11-20')

    def test_pipeline_completo_piloto(self):
        out=self.base/'outputs'/'experimento_04'
        comandos=[
            [sys.executable,str(SCRIPTS/'preparar_atributos_multiescala.py'),
              '--banco',str(self.db),'--saida',str(out),'--inicio','2023-10-01','--fim','2023-11-30',
              '--max-portas','5','--min-pacotes-treino-porta','200'],
            [sys.executable,str(SCRIPTS/'treinar_modelos_multiescala.py'),
              '--raiz-saida',str(out),'--arvores','30'],
            [sys.executable,str(SCRIPTS/'consolidar_episodios.py'),
              '--raiz-saida',str(out)]
        ]
        for cmd in comandos:
            proc=subprocess.run(cmd,capture_output=True,text=True,timeout=120)
            self.assertEqual(proc.returncode,0,msg=proc.stdout+'\n'+proc.stderr)
        self.assertTrue((out/'global/graficos/01_global_trafego_picos.png').exists())
        self.assertTrue((out/'regional/graficos/01_regioes_mais_sinalizadas.png').exists())
        self.assertTrue((out/'servicos/graficos/01_portas_mais_sinalizadas.png').exists())
        p=pd.read_csv(out/'servicos/dados/atributos.csv')
        self.assertEqual(p[['regiao','data_utc','protocolo','porta']].duplicated().sum(),0)
        # O output não deve criar ou alterar tabelas no banco de origem.
        with closing(sqlite3.connect(self.db)) as con:
            self.assertEqual(len(con.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()),3)

if __name__=='__main__':unittest.main(verbosity=2)
