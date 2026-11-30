"""Teste offline sintetico, compativel com o esquema real do regional.sqlite."""
from __future__ import annotations
from pathlib import Path
import importlib.util
import json
import sqlite3
import subprocess
import sys
import tempfile
from contextlib import closing
from datetime import date,timedelta

ROOT=Path(__file__).resolve().parents[1]
SCRIPTS=ROOT/'scripts'

def run(*args):
    p=subprocess.run([sys.executable,*map(str,args)],capture_output=True,text=True)
    if p.returncode:
        raise AssertionError('Comando falhou: '+' '.join(map(str,args))+'\n'+p.stdout+'\n'+p.stderr)
    return p

def main():
    with tempfile.TemporaryDirectory() as t:
        base=Path(t); db=base/'regional.sqlite'
        with closing(sqlite3.connect(db)) as c, c:
            c.executescript('''CREATE TABLE diario (regiao TEXT,dia TEXT,classe TEXT,pacotes INTEGER,tcp INTEGER,udp INTEGER,icmp INTEGER,outros INTEGER,PRIMARY KEY(regiao,dia,classe));
                CREATE TABLE sensor_dia(regiao TEXT,dia TEXT,sensor TEXT,PRIMARY KEY(regiao,dia,sensor));
                CREATE TABLE portas_diarias(regiao TEXT,dia TEXT,classe TEXT,protocolo TEXT,porta INTEGER,pacotes INTEGER,tcp_syn INTEGER,PRIMARY KEY(regiao,dia,classe,protocolo,porta));
                CREATE TABLE arquivos(arquivo TEXT,status TEXT,regiao TEXT,pacotes_lidos INTEGER,pacotes_ipv4 INTEGER,pacotes_sem_classe INTEGER,erro TEXT);''')
            for region in ['me-south-1','us-west-2']:
                for i in range(156):
                    d=(date(2023,10,1)+timedelta(days=i)).isoformat()
                    if region=='us-west-2' and i==40:continue # Sem sensor, nao inserir zero.
                    sensores=15 if region=='me-south-1' and i==70 else 5
                    for si in range(sensores):
                        c.execute('INSERT INTO sensor_dia VALUES(?,?,?)',(region,d,f'10.0.0.{si+1}'))
                    port22=25 if i<35 else (700 if i in (55,56,57) else 30)
                    port61616=2 if i<34 else (150 if i in (40,41) else 4)
                    udp=10
                    icmp=22000 if region=='me-south-1' and i in (48,49,50) else 12
                    c.execute('INSERT INTO diario VALUES(?,?,?,?,?,?,?,?)',
                              (region,d,'M',port22+port61616+udp+icmp,port22+port61616,udp,icmp,0))
                    for proto,prt,quant,syn in [('TCP',22,port22,port22),('TCP',61616,port61616,port61616),('UDP',123,udp,0)]:
                        c.execute('INSERT INTO portas_diarias VALUES(?,?,?,?,?,?,?)',
                                  (region,d,'M',proto,prt,quant,syn))
            c.execute('INSERT INTO arquivos VALUES(?,?,?,?,?,?,?)',('teste.pcap','ok','me-south-1',100,100,0,None))
        audit=base/'audit'
        run(SCRIPTS/'diagnosticar_icmp_sensores.py','--banco',db,'--saida',audit)
        import pandas as pd
        d=pd.read_csv(audit/'todas_regioes_dia.csv')
        assert len(d)==311
        assert d.loc[(d.regiao=='me-south-1')&(d.dia_utc=='2023-12-10'),'sensores_distintos'].iloc[0]==15
        assert (audit/'saltos_quantidade_sensores.csv').is_file()
        prep=base/'prep'
        run(SCRIPTS/'preparar_series_portas.py','--banco',db,'--saida',prep,
            '--portas','TCP:22,TCP:61616,UDP:123')
        full=pd.read_csv(prep/'series_portas_com_cobertura.csv')
        miss=full[(full.regiao=='us-west-2')&(full.dia_utc=='2023-11-10')]
        assert len(miss)==3 and miss.pacotes_porta.isna().all()
        zeros=full[(full.regiao=='me-south-1')&(full.protocolo=='UDP')&(full.porta==123)]
        assert (zeros.pacotes_porta==10).all()
        assert not full[['regiao','dia_utc','protocolo','porta']].duplicated().any()
        ml=base/'ml'
        run(SCRIPTS/'treinar_isolation_forest_portas.py','--entrada',prep/'atributos_portas.csv',
            '--saida',ml,'--min-pacotes-sensor','5','--min-pacotes','30')
        res=json.loads((ml/'resumo_modelo_portas.json').read_text(encoding='utf-8'))
        assert res['particoes']['treino']['observacoes']>0
        assert (ml/'pontuacoes_portas.csv').is_file()
        print('PASSOU: cobertura, sensor, PCAP falso, portas, treino temporal, arquivos e graficos.')
if __name__=='__main__':main()
