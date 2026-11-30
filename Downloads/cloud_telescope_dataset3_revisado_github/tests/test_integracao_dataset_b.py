#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Testes de integracao; somente SQLite TEMPORARIO e o Dataset B de referencia."""
import sqlite3
import tempfile
import sys
from contextlib import closing
from pathlib import Path
import unittest
import pandas as pd
import numpy as np

ROOT=Path(__file__).resolve().parent.parent
sys.path.insert(0,str(ROOT/'scripts'))
from relacionar_eventos_trafego import (
    ler_dataset_b,portas_documentadas,carregar_banco,criar_series,medir_janela,
    controles_mesmo_mes,analisar
)

# Para os testes, a base de eventos instalada no projeto e opcional.
CANDIDATOS=[
    ROOT/'dados_externos/dataset_b_v01',
    Path('dados_externos/dataset_b_v01'),
    Path('/mnt/data/Dataset_B_CloudTelescope_v01/dados_externos/dataset_b_v01')
]


def criar_sqlite_exemplo(path):
    with closing(sqlite3.connect(path)) as con, con:
        con.executescript('''
        CREATE TABLE diario (regiao TEXT,dia TEXT,classe TEXT,pacotes INTEGER,
                              tcp INTEGER,udp INTEGER,icmp INTEGER,outros INTEGER);
        CREATE TABLE sensor_dia (regiao TEXT,dia TEXT,sensor TEXT);
        CREATE TABLE portas_diarias (regiao TEXT,dia TEXT,protocolo TEXT,porta INTEGER,
                                     classe TEXT,pacotes INTEGER,tcp_syn INTEGER);
        ''')
        base=pd.date_range('2023-10-01','2024-03-04')
        daily=[];sensors=[];portas=[]
        for reg in ['a-region','b-region','c-region']:
            for dt in base:
                d=dt.strftime('%Y-%m-%d')
                # Dias sem sensor SEM PACOTES registrados, para testar cobertura ausente.
                if reg=='c-region' and d=='2023-12-15':
                    continue
                active = 200 if (reg=='a-region' and '2023-10-28'<=d<='2023-11-03') else 5
                active2 = 100 if (reg=='b-region' and '2023-12-27'<=d<='2024-01-04') else 1
                pac=1000+active+active2
                daily.append((reg,d,'B2',pac,pac,0,0,0))
                sensors.append((reg,d,reg+'-sensor'))
                portas.append((reg,d,'TCP',61616,'B2',active,1))
                portas.append((reg,d,'TCP',8443,'B2',active2,1))
        con.executemany('INSERT INTO diario VALUES (?,?,?,?,?,?,?,?)',daily)
        con.executemany('INSERT INTO sensor_dia VALUES (?,?,?)',sensors)
        con.executemany('INSERT INTO portas_diarias VALUES (?,?,?,?,?,?,?)',portas)
    return path


class Experimento1(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dataset=next((p for p in CANDIDATOS if (p/'eventos.csv').is_file()),None)
        if cls.dataset is None:
            raise RuntimeError('Extraia Dataset B v0.1 na raiz do projeto antes dos testes')
        cls.eventos, cls.ind = ler_dataset_b(cls.dataset)

    def test_eventos_sem_portas_inventadas(self):
        p=portas_documentadas(self.ind)
        self.assertEqual(len(self.eventos),20)
        self.assertEqual(len(p),2)
        self.assertEqual(p['CVE-2023-46604'][0]['porta'],61616)
        self.assertEqual(p['CVE-2023-51467'][0]['porta'],8443)
        self.assertNotIn('BH-AL-TOUFAN-2023-11-21',p)

    def test_cobertura_faltante_e_eventos(self):
        with tempfile.TemporaryDirectory() as tmp:
            banco=criar_sqlite_exemplo(Path(tmp)/'teste.sqlite')
            ports={('TCP',61616),('TCP',8443)}
            reg,sen,ps=carregar_banco(banco,'2023-10-01','2024-03-04',ports)
            regseries,glob,meta=criar_series(reg,sen,ps,'2023-10-01','2024-03-04',ports)
            r=regseries[(regseries.regiao=='c-region')&(regseries.data_utc==pd.Timestamp('2023-12-15'))&(regseries.escopo=='TCP/61616')].iloc[0]
            self.assertFalse(r.cobertura)
            self.assertTrue(np.isnan(r.pacotes))
            z=regseries[(regseries.regiao=='b-region')&(regseries.data_utc==pd.Timestamp('2023-10-02'))&(regseries.escopo=='TCP/61616')].iloc[0]
            self.assertEqual(float(z.pacotes),5)
            self.assertEqual(meta['regioes'],3)
            # O pico sintetico de 61616 em a-region aumenta após 27/10,
            # mas não é rotulado como um ataque no resultado.
            esc=glob[glob.escopo=='TCP/61616']
            delta=medir_janela(esc,pd.Timestamp('2023-10-27'),7,pd.Timestamp('2023-10-01'),pd.Timestamp('2024-03-04'))
            self.assertEqual(delta['status'],'completa')
            self.assertGreater(delta['efeito_log'],0.0)
            p=controles_mesmo_mes(esc,pd.Timestamp('2023-10-27'),7,
                                 pd.Timestamp('2023-10-01'),pd.Timestamp('2024-03-04'))
            self.assertTrue(all(abs((pd.Timestamp(x['data_placebo'])-pd.Timestamp('2023-10-27')).days)>14 for x in p))
            results,region,controls,sample=analisar(self.eventos,self.ind,regseries,glob,'2023-10-01','2024-03-04',[3,7,14])
            self.assertEqual(results.evento_id.nunique(),20)
            r=results[(results.evento_id=='CVE-2023-46604')&(results.janela_dias==7)].iloc[0]
            self.assertEqual(r.escopo_trafego,'TCP/61616')
            self.assertGreater(r.efeito_log,0)
            self.assertEqual(len(region[(region.evento_id=='CVE-2023-46604')&(region.janela_dias==7)]),3)
            context=results[(results.evento_id=='BH-AL-TOUFAN-2023-11-21')&(results.janela_dias==7)].iloc[0]
            self.assertEqual(context.escopo_trafego,'REGIONAL_TOTAL')
            early=results[(results.evento_id=='CVE-2023-22515')&(results.janela_dias==14)].iloc[0]
            self.assertEqual(early.status,'fora_intervalo')

if __name__=='__main__':unittest.main(verbosity=2)
