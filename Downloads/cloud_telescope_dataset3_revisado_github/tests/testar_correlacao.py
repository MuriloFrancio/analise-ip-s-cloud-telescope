"""Testes unitários da Fonte B e da correlação, sem acesso a rede ou PCAPs."""
from pathlib import Path
import sys
HERE=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(HERE/'scripts'))
from correlacionar_eventos import correlacionar, validar_eventos, ler_csv, EVENT_FIELDS


def test_exemplo():
    eventos=ler_csv(HERE/'dados_externos'/'eventos_iniciais.csv',EVENT_FIELDS)
    validar_eventos(eventos)
    anomalias=[{'regiao':'me-south-1','dia_utc':'2023-11-02','protocolo':'TCP','porta':'61616',
                'particao':'treino','pacotes_porta':'70','pico_iforest':'True',
                'pico_estatistico':'True','score_anomalia':'0.12'}]
    corr,res=correlacionar(eventos,anomalias,{'TCP/61616','UDP/49715'},15)
    assert len(corr)==1
    assert corr[0]['dias_relativos']==6
    assert corr[0]['particao_ml']=='treino'
    statuses={r['evento_id']:r['status'] for r in res}
    assert statuses['CVE-2023-46604']=='picos_coincidentes_na_janela'
    assert statuses['CVE-2023-51467']=='porta_nao_monitorada_no_experimento'
    assert statuses['BH-AL-TOUFAN-2023-11-21']=='somente_contexto_sem_porta_verificada'
    corr2,res2=correlacionar(eventos,anomalias,{'TCP/61616','TCP/8443'},0)
    assert all(c['evento_id']!='CVE-2023-46604' for c in corr2)
    statuses2={r['evento_id']:r['status'] for r in res2}
    assert statuses2['CVE-2023-46604']=='sem_pico_sinalizado_na_janela'

if __name__=='__main__':
    test_exemplo();print('Testes OK: fonte valida, janela, porta ausente e eventos sem porta.')
