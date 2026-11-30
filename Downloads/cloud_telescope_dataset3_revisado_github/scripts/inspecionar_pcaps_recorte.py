#!/usr/bin/env python3
# -*- coding: utf-8 -*-
r"""Inspeciona SOMENTE PCAPs de datas e regioes selecionadas no ZIP original.

Extrai contagens de pacotes, IPs de origem e /24, sensor do nome do PCAP,
flags SYN (quando TCP), tipos ICMP e historico por hora UTC. Nao e um IDS.

Exemplos PowerShell (na pasta raiz do projeto):
  py .\scripts\inspecionar_pcaps_recorte.py --zip "D:\data\cloud_telescope_raw_dataset_3.zip" `
    --caso tcp61616_2024_01_16 --saida ".\outputs\inspecao_61616"

  py .\scripts\inspecionar_pcaps_recorte.py --zip "D:\data\cloud_telescope_raw_dataset_3.zip" `
    --regiao ap-northeast-1 --inicio 2024-01-19 --fim 2024-01-26 --protocolo UDP --porta 49715 `
    --saida ".\outputs\inspecao_udp49715"

Dependencia: Python 3.10+ (pyzipper opcional para ZIP criptografado com AES).

Atenção: este extrator prioriza IPv4 e respeita linktypes Ethernet, RAW, SLL/SLL2.
Respostas com IPv6, fragmentos ou outros linktypes sao contabilizadas como nao
classificadas. Prefixo /24 e agrupamento numerico, nao atribuicao de ASN/botnet.
"""
from __future__ import annotations
import argparse
from collections import Counter
from contextlib import closing
from datetime import datetime, date, timedelta, timezone
import csv
import gzip
import ipaddress
import json
from pathlib import Path
import re
import struct
import zipfile
try:
    import pyzipper
except ImportError:
    pyzipper=None

MAGIC={b'\xd4\xc3\xb2\xa1':('<',1_000_000),b'\xa1\xb2\xc3\xd4':('>',1_000_000),
       b'\x4d\x3c\xb2\xa1':('<',1_000_000_000),b'\xa1\xb2\x3c\x4d':('>',1_000_000_000)}
NOME=re.compile(r'^(?P<zona>.+?-\d+[a-z])-(?P<sensor>(?:\d{1,3}\.){3}\d{1,3})-'
                r'(?P<data>20\d{6})-\d{4}\.pcap(?:\.gz)?$',re.IGNORECASE)
CASOS={
  'tcp61616_2024_01_16':{'regiao':'*','inicio':'2024-01-16','fim':'2024-01-16','protocolo':'TCP','porta':61616},
  'udp54321_indonesia':{'regiao':'ap-southeast-3','inicio':'2023-11-24','fim':'2023-12-03','protocolo':'UDP','porta':54321},
  'udp49715_japao':{'regiao':'ap-northeast-1','inicio':'2024-01-19','fim':'2024-01-26','protocolo':'UDP','porta':49715},
  'icmp_bahrein':{'regiao':'me-south-1','inicio':'2023-11-18','fim':'2023-11-25','protocolo':'ICMP','porta':None},
  'icmp_indonesia':{'regiao':'ap-southeast-3','inicio':'2023-11-24','fim':'2023-11-30','protocolo':'ICMP','porta':None},
}

def metadados(nome):
    m=NOME.match(Path(nome).name)
    if not m:return None
    zona=m['zona'];reg=re.sub(r'(?<=\d)[a-z]$','',zona)
    d=date(int(m['data'][:4]),int(m['data'][4:6]),int(m['data'][6:8]))
    return reg,zona,m['sensor'],d

def iterar_pcap(fonte):
    h=fonte.read(24)
    if len(h)!=24 or h[:4] not in MAGIC:raise ValueError('Cabecalho PCAP classico nao suportado')
    endian,denom=MAGIC[h[:4]]
    link=struct.unpack(endian+'IHHIIII',h)[-1]&0xffff
    unpack=struct.Struct(endian+'IIII').unpack
    while True:
        cab=fonte.read(16)
        if not cab:break
        if len(cab)!=16:raise ValueError('Cabecalho de pacote truncado')
        sec,sub,inc,orig=unpack(cab)
        if inc>32_000_000:raise ValueError('Pacote de tamanho invalido')
        pkt=fonte.read(inc)
        if len(pkt)!=inc:raise ValueError('Pacote incompleto')
        yield sec+sub/denom,link,pkt

def ler_ipv4(frame:bytes,link:int):
    n=len(frame)
    if link==101:off=0
    elif link==1:
        if n<14:return None
        eth=struct.unpack_from('!H',frame,12)[0]
        off=14
        while eth in (0x8100,0x88a8,0x9100):
            if n<off+4:return None
            eth=struct.unpack_from('!H',frame,off+2)[0]
            off+=4
        if eth!=0x0800:return None
    elif link==113:
        if n<16 or struct.unpack_from('!H',frame,14)[0]!=0x0800:return None
        off=16
    elif link==276:
        if n<20 or struct.unpack_from('!H',frame,0)[0]!=0x0800:return None
        off=20
    else:return None
    if n<off+20 or frame[off]>>4!=4:return None
    ihl=(frame[off]&15)*4
    if ihl<20 or n<off+ihl:return None
    total=struct.unpack_from('!H',frame,off+2)[0]
    if total<ihl:return None
    pro=frame[off+9]
    orig=str(ipaddress.IPv4Address(frame[off+12:off+16]))
    dst=str(ipaddress.IPv4Address(frame[off+16:off+20]))
    fragmento=(struct.unpack_from('!H',frame,off+6)[0] & 0x1fff)!=0
    off+=ihl
    sport=dport=None;flags=None;tipo=codigo=None
    if not fragmento:
        if pro in (6,17) and n>=off+4:
            sport,dport=struct.unpack_from('!HH',frame,off)
        if pro==6 and n>=off+14:flags=frame[off+13]
        if pro==1 and n>=off+2:tipo,codigo=frame[off],frame[off+1]
    return {'protocolo_ip':pro,'src':orig,'dst':dst,'sport':sport,'dport':dport,
            'flags':flags,'icmp_tipo':tipo,'icmp_codigo':codigo,'fragmento':fragmento}

def selecionar_infos(z,regiao,inicio,fim):
    out=[]
    for info in z.infolist():
        if info.is_dir():continue
        meta=metadados(info.filename)
        if meta is None:continue
        reg,zona,sensor,nomedata=meta
        # PCAP tem duracao habitual de ate 24h; amplia 2 dias para inicio anterior.
        if (regiao=='*' or reg==regiao) and inicio-timedelta(days=2)<=nomedata<=fim:
            out.append((info,reg,sensor))
    return sorted(out,key=lambda x:x[0].filename)

def exportar(cont:Counter, caminho:Path,nomes:list[str]):
    with caminho.open('w',newline='',encoding='utf-8-sig') as f:
        w=csv.writer(f);w.writerow(nomes+['pacotes'])
        for chave,quantidade in sorted(cont.items()):
            w.writerow([*chave,quantidade])

def executar(args):
    if args.caso:
        for k,v in CASOS[args.caso].items():setattr(args,k,v)
    inicio=date.fromisoformat(args.inicio);fim=date.fromisoformat(args.fim)
    if inicio>fim:raise ValueError('A data inicial ultrapassa a final')
    if not args.zip.is_file():raise FileNotFoundError(args.zip)
    if args.protocolo in ('TCP','UDP') and args.porta is None:raise ValueError('Informar --porta para TCP/UDP')
    args.saida.mkdir(parents=True,exist_ok=True)
    por_regiao=Counter();por_hora=Counter();por_ip=Counter();por_prefixo=Counter()
    por_sensor=Counter();tipo_codigo=Counter();flags=Counter()
    dados={'selecionados_no_zip':0,'pcaps_concluidos':0,'pcaps_com_erro':0,
           'total_pacotes_lidos_no_recorte_temporal':0,'pacotes_alvo':0,
           'nao_classificados_ipv4_ou_linktype':0,'fragmentos_ipv4':0,
           'alvo_sem_cabecalho_tcp_udp':0,'erros':[]}
    reader=pyzipper.AESZipFile if pyzipper else zipfile.ZipFile
    with reader(args.zip,'r',allowZip64=True) as z:
        infos=selecionar_infos(z,args.regiao,inicio,fim)
        dados['selecionados_no_zip']=len(infos)
        print('Arquivos candidatos com sobreposicao de datas:',len(infos),flush=True)
        if args.max_arquivos>0:
            infos=infos[:args.max_arquivos]
            print('MODO PARCIAL: --max-arquivos limita os primeiros arquivos, sem estimativa populacional.',flush=True)
        for i,(info,reg,sensor) in enumerate(infos,1):
            local=[Counter() for _ in range(7)]
            lr,lh,li,lp,ls,lt,lf=local
            nlocal=0;ntarget=0;naoipv4=0;fragmentos=0;semcab=0
            try:
                with z.open(info,pwd=(args.senha.encode() if args.senha else None)) as raw:
                    stream=gzip.GzipFile(fileobj=raw,mode='rb') if info.filename.lower().endswith('.gz') else raw
                    with closing(stream):
                        for ts,link,packet in iterar_pcap(stream):
                            if not (0<=ts<4102444800):continue
                            dt=datetime.fromtimestamp(ts,timezone.utc)
                            if not (inicio<=dt.date()<=fim):continue
                            nlocal+=1
                            row=ler_ipv4(packet,link)
                            if row is None:
                                naoipv4+=1;continue
                            if row['fragmento']:fragmentos+=1
                            pro=row['protocolo_ip']
                            target={'TCP':6,'UDP':17,'ICMP':1}[args.protocolo]
                            if pro!=target:continue
                            if args.protocolo in ('TCP','UDP'):
                                if row['dport'] is None:
                                    semcab+=1;continue
                                if row['dport']!=args.porta:continue
                            ntarget+=1
                            dia=dt.date().isoformat();hr=dt.strftime('%Y-%m-%dT%H:00:00Z')
                            prefix='.'.join(row['src'].split('.')[:3])+'.0/24'
                            lr[(reg,dia)]+=1
                            lh[(reg,hr)]+=1
                            li[(reg,row['src'])]+=1
                            lp[(reg,prefix)]+=1
                            ls[(reg,sensor)]+=1
                            if args.protocolo=='TCP':
                                flag=row['flags']
                                categoria='SYN_sem_ACK' if flag is not None and flag&2 and not flag&16 else 'outros_ou_sem_flags'
                                lf[(reg,dia,categoria)]+=1
                            elif args.protocolo=='ICMP':
                                lt[(reg,dia,row['icmp_tipo'] if row['icmp_tipo'] is not None else -1,
                                    row['icmp_codigo'] if row['icmp_codigo'] is not None else -1)]+=1
                # Apenas adiciona contagens de um arquivo depois que sua leitura termina sem erro.
                for global_,part in zip((por_regiao,por_hora,por_ip,por_prefixo,por_sensor,tipo_codigo,flags),local):
                    global_.update(part)
                dados['pcaps_concluidos']+=1
                dados['total_pacotes_lidos_no_recorte_temporal']+=nlocal
                dados['pacotes_alvo']+=ntarget
                dados['nao_classificados_ipv4_ou_linktype']+=naoipv4
                dados['fragmentos_ipv4']+=fragmentos
                dados['alvo_sem_cabecalho_tcp_udp']+=semcab
            except Exception as e:
                dados['pcaps_com_erro']+=1
                dados['erros'].append({'arquivo':info.filename,'erro':str(e)[:180]})
            if (i<=3 or i%args.relatorio_a_cada==0):
                print(f'[{i:,}/{len(infos):,}] PCAPs ok: {dados["pcaps_concluidos"]:,}; pacotes alvo: {dados["pacotes_alvo"]:,}',flush=True)
    exportar(por_regiao,args.saida/'pacotes_regiao_dia.csv',['regiao','dia_utc'])
    exportar(por_hora,args.saida/'pacotes_regiao_hora.csv',['regiao','hora_utc'])
    exportar(por_ip,args.saida/'origens_ip.csv',['regiao','ip_origem'])
    exportar(por_prefixo,args.saida/'origens_prefixos24.csv',['regiao','prefixo24_origem'])
    exportar(por_sensor,args.saida/'destinos_sensor_nome_pcap.csv',['regiao','sensor_nome_pcap'])
    exportar(tipo_codigo,args.saida/'icmp_tipos_codigos.csv',['regiao','dia_utc','tipo','codigo'])
    exportar(flags,args.saida/'tcp_flags.csv',['regiao','dia_utc','tipo_flag'])
    dados.update({'filtro':{'regiao':args.regiao,'inicio':args.inicio,'fim':args.fim,'protocolo':args.protocolo,'porta':args.porta},
      'max_arquivos':args.max_arquivos,'contagens_parciais':bool(args.max_arquivos or dados['pcaps_com_erro']),
      'observacao':('IP de origem pode ser forjado; /24 nao comprova rede ou operador. '
         'Sensor do nome do PCAP pode diferir do IP de destino interno por NAT. '
         'ICMP e tratado apenas em IPv4. Dados nao demonstram ataques.')})
    (args.saida/'resumo_pcaps_recorte.json').write_text(json.dumps(dados,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps(dados,ensure_ascii=False,indent=2))
    if dados['pcaps_com_erro']:
        print('ATENCAO: houve erro em capturas; resultados incompletos.',flush=True)
    return dados

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--zip',type=Path,required=True)
    p.add_argument('--saida',type=Path,required=True)
    p.add_argument('--caso',choices=list(CASOS),help='Recorte pré-configurado, substitui os filtros manuais')
    p.add_argument('--regiao',default='*',help='Regiao AWS de destino ou * para todas')
    p.add_argument('--inicio',default='2024-01-16');p.add_argument('--fim',default='2024-01-16')
    p.add_argument('--protocolo',choices=['TCP','UDP','ICMP'],default='TCP')
    p.add_argument('--porta',type=int,default=61616)
    p.add_argument('--senha',default='')
    p.add_argument('--max-arquivos',type=int,default=0,help='Somente teste parcial! 0=sem limite')
    p.add_argument('--relatorio-a-cada',type=int,default=10)
    args=p.parse_args()
    if args.porta is not None and not 0<=args.porta<=65535:p.error('Porta fora de 0 a 65535')
    executar(args)

if __name__=='__main__':main()
