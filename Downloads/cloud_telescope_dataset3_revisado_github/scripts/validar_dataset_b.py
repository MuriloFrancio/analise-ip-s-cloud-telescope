#!/usr/bin/env python3
# -*- coding: utf-8 -*-
r"""Verifica consistência dos CSVs do Dataset B; não altera dados.

PowerShell (na raiz do projeto):
  py .\scripts\validar_dataset_b.py --pasta .\dados_externos\dataset_b_v01
"""
import argparse
import csv
import json
from collections import Counter
from datetime import date
from pathlib import Path


def ler(p):
    with p.open('r',encoding='utf-8-sig',newline='') as f:
        return list(csv.DictReader(f))


def data_ou_vazia(value):
    if value: date.fromisoformat(value)


def validar(pasta):
    files={k:ler(pasta/(k+'.csv')) for k in ('eventos','eventos_indicadores','fontes','eventos_fontes')}
    eventos,ind,src,link=(files[x] for x in ('eventos','eventos_indicadores','fontes','eventos_fontes'))
    errors=[]; warns=[]
    def erro(msg): errors.append(msg)
    def aviso(msg): warns.append(msg)
    event_ids=[e.get('evento_id','') for e in eventos]
    source_ids=[s.get('fonte_id','') for s in src]
    indicator_ids=[i.get('indicador_id','') for i in ind]
    for key,seq in [('evento_id',event_ids),('fonte_id',source_ids),('indicador_id',indicator_ids)]:
        if len(seq)!=len(set(seq)) or '' in seq:erro(f'{key}: faltante ou duplicado')
    valid_events=set(event_ids);valid_sources=set(source_ids)
    for e in eventos:
        eid=e['evento_id']
        for key in ('data_referencia','data_ocorrencia','data_divulgacao','data_disponibilidade_publica','data_fim_ocorrencia'):
            try:data_ou_vazia(e.get(key,''))
            except ValueError: erro(f'{eid}: data inválida em {key}')
        if not e.get('data_referencia'):erro(f'{eid}: sem data_referencia')
        if e.get('precisao_temporal') not in {'dia','minuto'}:
            erro(f'{eid}: precisão temporal inválida')
        if e.get('precisao_temporal')=='minuto' and not e.get('instante_inicio_utc'):
            erro(f'{eid}: instante UTC obrigatório para precisão de minuto')
        if e.get('tipo_data_referencia') not in {'divulgacao','ocorrencia','anuncio_operacao'}:
            erro(f'{eid}: tipo_data_referencia inválido')
        if e.get('tipo_data_referencia')=='divulgacao' and e.get('data_divulgacao')!=e.get('data_referencia'):
            erro(f'{eid}: data de divulgação incoerente')
        if e.get('tipo_data_referencia')=='ocorrencia' and e.get('data_ocorrencia')!=e.get('data_referencia'):
            erro(f'{eid}: data de ocorrência incoerente')
    for s in src:
        if not s.get('url','').startswith('https://'):erro(f"Fonte {s.get('fonte_id')}: URL ausente/inválida")
        try:data_ou_vazia(s.get('data_publicacao_fonte',''))
        except ValueError:erro(f"Fonte {s.get('fonte_id')}: data inválida")
        if not s.get('data_publicacao_fonte'):aviso(f"Fonte {s.get('fonte_id')}: data de publicação não apurada")
    linked=set()
    for l in link:
        if l.get('evento_id') not in valid_events:erro(f'Vínculo com evento não identificado: {l}')
        if l.get('fonte_id') not in valid_sources:erro(f'Vínculo com fonte não identificada: {l}')
        linked.add(l.get('evento_id'))
    for eid in valid_events-linked:erro(f'{eid}: sem fonte associada')
    for i in ind:
        if i.get('evento_id') not in valid_events:erro(f"Indicador {i.get('indicador_id')}: evento inexistente")
        if i.get('fonte_id') not in valid_sources:erro(f"Indicador {i.get('indicador_id')}: fonte inexistente")
        if (i.get('evento_id'),i.get('fonte_id')) not in {(x.get('evento_id'),x.get('fonte_id')) for x in link}:
            erro(f"Indicador {i.get('indicador_id')}: fonte não vinculada ao evento")
        if i.get('porta'):
            if i.get('tipo_indicador')!='porta_servico':erro(f"Indicador {i.get('indicador_id')}: porta em tipo errado")
            if i.get('protocolo') not in ('TCP','UDP'):erro(f"Indicador {i.get('indicador_id')}: protocolo não TCP/UDP")
            try:
                if not 0<=int(i['porta'])<=65535:raise ValueError()
            except ValueError:erro(f"Indicador {i.get('indicador_id')}: porta inválida")
    resumo={'eventos':len(eventos),'fontes':len(src),'indicadores':len(ind),'ligacoes':len(link),
            'categorias':dict(sorted(Counter(e['categoria'] for e in eventos).items())),
            'eventos_com_porta':len({i['evento_id'] for i in ind if i.get('porta')}),
            'erros':errors,'avisos':warns,'status':'OK' if not errors else 'ERRO'}
    return resumo

if __name__=='__main__':
    a=argparse.ArgumentParser(description=__doc__)
    a.add_argument('--pasta',type=Path,required=True)
    args=a.parse_args()
    summary=validar(args.pasta)
    print(json.dumps(summary,ensure_ascii=False,indent=2))
    raise SystemExit(1 if summary['erros'] else 0)
