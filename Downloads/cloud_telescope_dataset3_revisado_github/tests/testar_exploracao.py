"""Testes de consistência dos relatórios e parsers.

Execute com ``python tests/testar_exploracao.py``. O teste de relatórios usa
quatro CSVs históricos em ``outputs/experimento_02`` como entradas de referência.
"""
from __future__ import annotations
from datetime import datetime, timezone
import gzip
from pathlib import Path
import shutil
import struct
import sys
import tempfile
import zipfile
import pandas as pd
ROOT=Path(__file__).resolve().parent.parent
sys.path.insert(0,str(ROOT/'scripts'))
import explorar_experimento02 as e
import inspecionar_pcaps_recorte as ip

def frame_ipv4(proto:int,src='112.94.189.7',dst='13.230.30.190',port=None,icmp_tipo=None,flag=2):
    src=bytes(map(int,src.split('.')));dst=bytes(map(int,dst.split('.')))
    if proto==6:
        payload=bytearray(20);payload[:4]=struct.pack('!HH',45555,port);payload[13]=flag
    elif proto==17:
        payload=bytearray(8);payload[:4]=struct.pack('!HH',45555,port)
    elif proto==1:
        payload=bytearray([icmp_tipo,0,0,0])
    else:payload=bytearray()
    iph=bytearray(20)
    iph[0]=0x45;iph[2:4]=struct.pack('!H',20+len(payload));iph[8]=64;iph[9]=proto
    iph[12:16]=src;iph[16:20]=dst
    eth=b'\x00'*12+b'\x08\x00'
    return eth+iph+payload

def pcap_por_frames(frames):
    now=int(datetime(2024,1,16,15,0,tzinfo=timezone.utc).timestamp())
    data=struct.pack('<IHHIIII',0xa1b2c3d4,2,4,0,0,65535,1)
    for i,frame in enumerate(frames):
        data+=struct.pack('<IIII',now+i,0,len(frame),len(frame))+frame
    return gzip.compress(data)

def testar_parser():
    tcp=frame_ipv4(6,port=61616)
    udp=frame_ipv4(17,port=49715)
    icmp=frame_ipv4(1,icmp_tipo=8)
    x=ip.ler_ipv4(tcp,1)
    assert x['src']=='112.94.189.7' and x['dport']==61616 and x['flags']==2
    assert ip.ler_ipv4(udp,1)['dport']==49715
    assert ip.ler_ipv4(icmp,1)['icmp_tipo']==8
    assert ip.metadados('e3/me-south-1a-3.28.237.145-20240116-1411.pcap.gz')[0]=='me-south-1'
    with tempfile.TemporaryDirectory() as tmp:
        root=Path(tmp)
        packed=root/'amostra.zip'
        with zipfile.ZipFile(packed,'w') as z:
            z.writestr('e3/me-south-1a-3.28.237.145-20240116-1411.pcap.gz',
                       pcap_por_frames([tcp,udp,icmp]))
        class O: pass
        a=O();a.zip=packed;a.saida=root/'saida';a.caso=None
        a.regiao='me-south-1';a.inicio='2024-01-16';a.fim='2024-01-16'
        a.protocolo='TCP';a.porta=61616;a.senha='';a.max_arquivos=0;a.relatorio_a_cada=100
        result=ip.executar(a)
        assert result['pcaps_concluidos']==1
        assert result['pacotes_alvo']==1
        assert result['total_pacotes_lidos_no_recorte_temporal']==3
        ips=pd.read_csv(a.saida/'origens_ip.csv')
        assert ips.ip_origem.tolist()==['112.94.189.7']

def testar_relatorios():
    experimento = ROOT / 'outputs' / 'experimento_02'
    artefatos = {
        'picos_portas.csv': 'modelo_portas',
        'top_50_anomalias_portas.csv': 'modelo_portas',
        'casos_para_investigar.csv': 'auditoria',
        'saltos_quantidade_sensores.csv': 'auditoria',
    }
    with tempfile.TemporaryDirectory() as tmp:
        entradas = Path(tmp)
        for nome, subpasta in artefatos.items():
            shutil.copyfile(experimento / subpasta / nome, entradas / nome)
        arquivos = e.carregar(entradas)
    tabs=e.tabelas(arquivos)
    p=arquivos['picos_portas.csv']
    assert len(p)==571
    assert p.pico_iforest.sum()==545
    assert p.pico_estatistico.sum()==541
    assert p.concordancia.sum()==515
    assert len(tabs['04_picos_cruzados_com_saltos_sensores.csv'])==67
    q=tabs['01_sinalizacoes_por_porta.csv']
    match=q[(q.protocolo=='TCP')&(q.porta==61616)].iloc[0]
    assert match.sinalizacoes_iforest==317
    assert match.regioes_com_sinal==26
    m=tabs['02_dias_multirregionais_por_porta.csv']
    assert m[(m.dia_utc==pd.Timestamp('2024-01-16'))&(m.porta==61616)].regioes_com_sinal.iloc[0]==26
    assert tabs['03_sequencias_por_regiao_e_porta.csv'].dias_consecutivos_sinalizados.max()==10

if __name__=='__main__':
    testar_parser();testar_relatorios();print('2 testes passaram (parser PCAP seletivo e relatorios).')
