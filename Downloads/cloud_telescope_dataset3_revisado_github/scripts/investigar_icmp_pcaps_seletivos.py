#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Opcional: examina somente capturas de regiões/datas selecionadas no ZIP original.

Conta tipos/códigos ICMPv4, prefixos /24 e sensores de destino; não tenta
identificar ataques. É um recorte dos PCAPs, nunca uma reextração integral.
Roda com o leitor capturas.py existente na pasta scripts do projeto.
"""
from __future__ import annotations
import argparse
from collections import Counter
from contextlib import closing
from datetime import date,timedelta,datetime,timezone
import gzip
import json
from pathlib import Path
import re
import struct
import zipfile
try:
    import pyzipper
except ImportError:
    pyzipper=None
try:
    from capturas import iterar_pcap
except ImportError:
    from extrair_metricas_pcaps import iterar_pcap

REGEX = re.compile(r'(?P<zona>[a-z]{2}(?:-[a-z]+)+-\d+[a-z])-(?P<sensor>(?:\d{1,3}\.){3}\d{1,3})-(?P<data>20\d{6})-\d{4}\.pcap(?:\.gz)?$',re.I)

def recorte(txt):
    try:
        reg, ini, fim = txt.split(':')
        de,ate=date.fromisoformat(ini),date.fromisoformat(fim)
    except Exception as e:
        raise ValueError('Formato --recorte REGIAO:AAAA-MM-DD:AAAA-MM-DD') from e
    if de>ate:
        raise ValueError('Data inicial maior que final')
    return (reg,de,ate)

def dados_icmp(frame: bytes, linktype: int):
    """Retorna (src_ipv4, tipo, codigo), inclusive tipo não disponível se fragmentado.
    Garante IPv4 protocolo ICMP. Somente fragmento inicial possui cabeçalho ICMP.
    """
    n=len(frame)
    if linktype==101:
        offset=0
    elif linktype==1:
        if n<14:return None
        eth=struct.unpack_from('!H',frame,12)[0];offset=14
        while eth in (0x8100,0x88a8,0x9100):
            if n<offset+4:return None
            eth=struct.unpack_from('!H',frame,offset+2)[0];offset+=4
        if eth!=0x0800:return None
    elif linktype==113:
        if n<16 or struct.unpack_from('!H',frame,14)[0]!=0x0800:return None
        offset=16
    elif linktype==276:
        if n<20 or struct.unpack_from('!H',frame,0)[0]!=0x0800:return None
        offset=20
    else:return None
    if n<offset+20 or frame[offset]>>4!=4 or frame[offset+9]!=1:return None
    ihl=4*(frame[offset]&0x0F)
    if ihl<20 or n<offset+ihl:return None
    ip=frame[offset+12:offset+16]
    frag=struct.unpack_from('!H',frame,offset+6)[0] & 0x1FFF
    if frag or n<offset+ihl+2:return ip,-1,-1
    return ip,frame[offset+ihl],frame[offset+ihl+1]

def main():
    a=argparse.ArgumentParser(description=__doc__)
    a.add_argument('--zip',type=Path,required=True)
    a.add_argument('--saida',type=Path,required=True)
    a.add_argument('--recorte',action='append',required=True,
                   help='Ex.: me-south-1:2023-11-18:2023-11-25; repetir para outras regioes')
    a.add_argument('--senha',default='')
    a.add_argument('--max-arquivos',type=int,default=0,help='Teste: limita PCAPs; 0=sem limite')
    a.add_argument('--relatorio-a-cada',type=int,default=20)
    args=a.parse_args()
    recortes=[recorte(x) for x in args.recorte]
    if not args.zip.exists():raise FileNotFoundError(args.zip)
    args.saida.mkdir(parents=True,exist_ok=True)
    por_tipo=Counter();por_prefixo=Counter();por_sensor=Counter();tc=Counter();pcaps=0
    leitor=pyzipper.AESZipFile if pyzipper else zipfile.ZipFile
    import csv
    with leitor(args.zip,'r',allowZip64=True) as z:
        lista=[]
        for info in z.infolist():
            m=REGEX.search(Path(info.filename).name)
            if not m:continue
            d=date.fromisoformat(f"{m['data'][:4]}-{m['data'][4:6]}-{m['data'][6:8]}")
            reg=re.sub(r'[a-z]$','',m['zona'])
            if any(reg==r and ini-timedelta(days=2)<=d<=fim for r,ini,fim in recortes):
                lista.append((info,reg,m['sensor']))
        print('PCAPs candidatos pela data de INICIO:',len(lista))
        if args.max_arquivos:
            lista=lista[:args.max_arquivos]
        for info,reg,sensor in lista:
            with z.open(info,pwd=args.senha.encode() if args.senha else None) as f:
                payload=gzip.GzipFile(fileobj=f,mode='rb') if info.filename.lower().endswith('.gz') else f
                with closing(payload):
                    for t,lt,frame in iterar_pcap(payload):
                        if not (0<=t<4102444800):continue
                        dia=datetime.fromtimestamp(int(t),timezone.utc).date()
                        if not any(reg==r and ini<=dia<=fim for r,ini,fim in recortes):continue
                        parsed=dados_icmp(frame,lt)
                        if parsed is None:continue
                        ip,ty,co=parsed; ds=dia.isoformat()
                        por_tipo[(reg,ds,ty,co)]+=1
                        prefixo='.'.join(str(v) for v in ip[:3])+'.0/24'
                        por_prefixo[(reg,ds,prefixo)]+=1
                        por_sensor[(reg,ds,sensor)]+=1
                        tc[(reg,ds)]+=1
            pcaps+=1
            if args.relatorio_a_cada and pcaps%args.relatorio_a_cada==0:
                print(f'[{pcaps}/{len(lista)}] ICMPv4 em recortes: {sum(tc.values()):,}')
    def salvar(nome,campos,contador):
        with (args.saida/nome).open('w',newline='',encoding='utf-8-sig') as f:
            w=csv.writer(f);w.writerow(campos)
            for k,v in sorted(contador.items()):w.writerow([*k,v])
    salvar('icmp_tipo_codigo_por_dia.csv',['regiao','dia_utc','tipo','codigo','pacotes'],por_tipo)
    salvar('icmp_prefixos_24_por_dia.csv',['regiao','dia_utc','prefixo24_origem','pacotes'],por_prefixo)
    salvar('icmp_destinos_sensor_por_dia.csv',['regiao','dia_utc','sensor_ip_destino','pacotes'],por_sensor)
    salvar('icmp_total_dia.csv',['regiao','dia_utc','pacotes_icmp_ipv4'],tc)
    meta={'pcaps_lidos':pcaps,'icmp_ipv4_selecionados':sum(tc.values()),'recortes':args.recorte,
          'limitado_por_max_arquivos':bool(args.max_arquivos),
          'atencao':('Contagens do PCAP abrangem todo ICMP IPv4 bruto; regional.sqlite filtra '
                     'origens segundo a populacao classificada. Diferenças sao possiveis. '
                     'Atribuir atividade a botnet/ataque exige evidencias adicionais.')}
    (args.saida/'resumo_icmp_seletivo.json').write_text(json.dumps(meta,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps(meta,ensure_ascii=False,indent=2))
if __name__=='__main__':main()
