"""Executar: python .\tests\test_regional_v02.py"""
from pathlib import Path
import sys
import tempfile
import sqlite3
import pandas as pd
ROOT=Path(__file__).resolve().parent.parent
sys.path.insert(0,str(ROOT/'scripts'))
from avaliar_eventos_regionais import (
    construir_series, efeito, controles, ler_eventos, ler_banco, resumir_suporte_controles,
)
from contextlib import closing

def test_controles_sem_sobreposicao_de_janelas():
    inicio, fim = pd.Timestamp('2023-12-25'), pd.Timestamp('2024-03-19')
    evento, concorrente = pd.Timestamp('2024-02-12'), pd.Timestamp('2023-12-25')
    serie = pd.DataFrame({'data_utc': pd.date_range(inicio, fim), 'taxa': 100})
    linhas = controles(serie, evento, 7, inicio, fim, [concorrente, evento])
    por_data = {c['data_controle']: c for c in linhas}
    toque = por_data['2024-01-08']  # distância 2w: as janelas compartilham uma extremidade
    assert not toque['outro_evento_proximo']
    assert not toque['controle_sem_sobreposicao_eventos']
    primeiro_elegivel = por_data['2024-01-15']
    assert primeiro_elegivel['controle_sem_sobreposicao_eventos']
    assert not primeiro_elegivel['controle_bloco_nao_sobreposto']
    assert primeiro_elegivel['controle_bloco_disjunto_sem_sobreposicao_eventos']
    assert por_data['2024-01-22']['controle_sem_sobreposicao_eventos']
    assert not por_data['2024-01-22']['controle_bloco_disjunto_sem_sobreposicao_eventos']
    assert '2024-01-29' not in por_data

    comparacoes = pd.DataFrame({
        'janela_dias': [7, 7, 7],
        'status': ['completo', 'incompleto', 'completo'],
        'n_controles_blocos_disjuntos_sem_sobreposicao_eventos': [1, 1, 0],
    })
    controles_repetidos = pd.DataFrame(linhas * 2).assign(janela_dias=7)
    resumo = resumir_suporte_controles(comparacoes, controles_repetidos)['7']
    assert resumo['comparacoes_completas'] == 2
    assert resumo['comparacoes_completas_com_controle_disjunto_sem_sobreposicao_eventos'] == 1
    assert resumo['linhas_controle_sem_sobreposicao_eventos'] == 8
    assert resumo['datas_controle_distintas_sem_sobreposicao_eventos'] == 4
    assert resumir_suporte_controles(comparacoes, pd.DataFrame())['7'][
        'datas_controle_distintas_sem_sobreposicao_eventos'
    ] == 0


def main():
    test_controles_sem_sobreposicao_de_janelas()
    d=pd.date_range('2023-10-01','2024-03-04')
    with tempfile.TemporaryDirectory() as td:
        root=Path(td);path=root/'test.sqlite'
        with closing(sqlite3.connect(path)) as c, c:
            c.executescript('''CREATE TABLE diario(regiao TEXT,dia TEXT,classe TEXT,pacotes INT);
              CREATE TABLE sensor_dia (regiao TEXT,dia TEXT,sensor TEXT);
              CREATE TABLE portas_diarias (regiao TEXT,dia TEXT,protocolo TEXT,porta INT,pacotes INT);''')
            for reg in ('me-south-1','us-east-1'):
                for day in d:
                    if reg=='me-south-1' and day.strftime('%Y-%m-%d')=='2023-11-19':continue
                    v=1000 if day>=pd.Timestamp('2023-11-21') and day<=pd.Timestamp('2023-12-01') else 100
                    c.execute('INSERT INTO sensor_dia VALUES(?,?,?)',(reg,day.strftime('%Y-%m-%d'),'sensor'))
                    c.execute('INSERT INTO diario VALUES(?,?,?,?)',(reg,day.strftime('%Y-%m-%d'),'B1',v))
                    c.execute('INSERT INTO portas_diarias VALUES(?,?,?,?,?)',(reg,day.strftime('%Y-%m-%d'),'TCP',61616,v//10))
        a,b,p=ler_banco(path,'2023-10-01','2024-03-04',{('TCP',61616)})
        series,regions=construir_series(a,b,p,'2023-10-01','2024-03-04',{('TCP',61616)})
        assert regions==['me-south-1','us-east-1']
        sg=series['REGIONAL_TOTAL']
        assert pd.isna(sg[(sg.regiao=='me-south-1')&(sg.data_utc==pd.Timestamp('2023-11-19'))].pacotes.iloc[0])
        s=sg[sg.regiao=='us-east-1']
        m=efeito(s,pd.Timestamp('2023-11-20'),7)
        assert m['status']=='completo' and m['efeito_log']>1
        m2=efeito(sg[sg.regiao=='me-south-1'],pd.Timestamp('2023-11-20'),7)
        assert m2['status']=='incompleto'
        ref=[pd.Timestamp('2023-11-20'),pd.Timestamp('2024-01-01')]
        cs=controles(s,pd.Timestamp('2023-11-20'),7,pd.Timestamp('2023-10-01'),pd.Timestamp('2024-03-04'),ref)
        assert len(cs)>0 and all(pd.Timestamp(x['data_controle']).dayofweek==pd.Timestamp('2023-11-20').dayofweek for x in cs)
        assert all(abs((pd.Timestamp(x['data_controle'])-pd.Timestamp('2023-11-20')).days)>14 for x in cs)
        assert all('outro_evento_proximo' in x for x in cs)
        ev,ind,hip,pr=ler_eventos(ROOT/'dados_externos/dataset_b_v02')
        assert len(ev)==26 and len(pr)==2
        assert pr['CVE-2023-46604']==[('TCP',61616)]
        assert len(hip)==1 and hip.iloc[0].regiao_aws=='me-south-1'
        print('OK: CSVs, leitura SQLite, regiao sem cobertura, janela, controles e portais validados.')
if __name__=='__main__':main()
