#!/usr/bin/env python3
# -*- coding: utf-8 -*-
r"""Compara eventos documentados com sinalizacoes ja produzidas pelo Isolation Forest.

NAO treina nenhum modelo, NAO reprocessa PCAPs, NAO altera dados originais.
A correspondencia e apenas temporal + protocolo/porta de referencia. Eventos sem
mapeamento tecnico e portas nao monitoradas sao marcados como NAO AVALIAVEIS.

Exemplo (PowerShell):
  py .\scripts\correlacionar_eventos.py `
    --eventos .\dados_externos\eventos_iniciais.csv `
    --anomalias .\outputs\experimento_02\modelo_portas\picos_portas.csv `
    --conferencia .\outputs\experimento_02\portas\conferencia_portas.json `
    --saida .\outputs\eventos_externos\correlacao_v1
"""
from __future__ import annotations
import argparse
from datetime import date, timedelta
import json
from pathlib import Path
import csv

EVENT_FIELDS = ["evento_id", "tipo", "data_referencia", "tipo_data_referencia", "descricao",
                "protocolo", "porta_ref", "confianca_porta", "fonte_principal_url"]
ANOM_FIELDS = ["regiao", "dia_utc", "protocolo", "porta", "particao", "pacotes_porta",
               "pico_iforest", "pico_estatistico", "score_anomalia"]


def ler_csv(path:Path, campos:list[str])->list[dict]:
    with path.open(encoding="utf-8-sig", newline="") as f:
        r=csv.DictReader(f)
        faltantes=set(campos)-set(r.fieldnames or [])
        if faltantes: raise ValueError(f"Campos faltando em {path.name}: {sorted(faltantes)}")
        return list(r)


def bool_csv(value)->bool:
    if isinstance(value,bool):return value
    v=str(value).strip().lower()
    if v in {"true", "1", "sim"}:return True
    if v in {"false", "0", "nao", "não", ""}:return False
    raise ValueError(f"Indicador booleano desconhecido: {value!r}")


def validar_eventos(eventos:list[dict]):
    ids=set()
    for e in eventos:
        eid=e["evento_id"].strip()
        if not eid:raise ValueError("evento_id vazio")
        par=(eid,e["protocolo"].strip(),e["porta_ref"].strip())
        if par in ids:raise ValueError(f"Evento repetido (id+protocolo+porta): {par}")
        ids.add(par)
        d=date.fromisoformat(e["data_referencia"])
        if not e["fonte_principal_url"].strip().startswith("https://"):
            raise ValueError(f"Fonte URL ausente ou inválida: {eid}")
        if e["porta_ref"].strip():
            proto=e["protocolo"].strip().upper()
            porta=int(e["porta_ref"])
            if proto not in {"TCP","UDP"} or not 0<=porta<=65535:
                raise ValueError(f"Protocolo/porta inválidos para evento {eid}")
        if e["data_publicacao"].strip(): date.fromisoformat(e["data_publicacao"].strip())
        if e["data_ocorrencia"].strip(): date.fromisoformat(e["data_ocorrencia"].strip())


def correlacionar(eventos, anomalias, portas_monitoradas:set[str], janela:int):
    if janela<0:raise ValueError("A janela não pode ser negativa")
    correlacoes=[];resumos=[]
    # A mesma observacao pode aparecer em varios eventos; nao somar pacotes do merge.
    for e in eventos:
        eid=e["evento_id"].strip(); dia=date.fromisoformat(e["data_referencia"])
        proto=e["protocolo"].strip().upper(); porta=e["porta_ref"].strip()
        par=f"{proto}/{int(porta)}" if porta else ""
        if not porta:
            status="somente_contexto_sem_porta_verificada";selecionadas=[]
        elif par not in portas_monitoradas:
            status="porta_nao_monitorada_no_experimento";selecionadas=[]
        else:
            selecionadas=[a for a in anomalias if a["protocolo"].upper()==proto
                          and int(a["porta"])==int(porta)
                          and abs((date.fromisoformat(a["dia_utc"])-dia).days)<=janela]
            status="picos_coincidentes_na_janela" if selecionadas else "sem_pico_sinalizado_na_janela"
        identidades=set()
        for a in selecionadas:
            k=(eid,a["regiao"],a["dia_utc"],proto,int(porta))
            if k in identidades: raise ValueError(f"Chave duplicada de sinalização: {k}")
            identidades.add(k)
            delta=(date.fromisoformat(a["dia_utc"])-dia).days
            correlacoes.append({
                "evento_id":eid,"data_evento":e["data_referencia"],"data_sinalizacao":a["dia_utc"],
                "dias_relativos":delta,"regiao_sensor_aws":a["regiao"],"protocolo":proto,
                "porta":int(porta),"particao_ml":a["particao"],
                "pacotes_porta_observados":a["pacotes_porta"],
                "pico_iforest":bool_csv(a["pico_iforest"]),
                "pico_estatistico":bool_csv(a["pico_estatistico"]),
                "score_anomalia":a["score_anomalia"],
                "tipo_correspondencia":"coincidencia_temporal_de_porta_sem_causalidade",
                "confianca_mapeamento_porta":e["confianca_porta"],
                "fonte_evento":e["fonte_principal_url"]})
        resumos.append({"evento_id":eid,"tipo":e["tipo"],"data_referencia":e["data_referencia"],
                        "protocolo":proto,"porta":porta,"status":status,
                        "sinalizacoes":len(selecionadas),"dias_distintos":len({a['dia_utc'] for a in selecionadas}),
                        "regioes_distintas":len({a['regiao'] for a in selecionadas}),
                        "sinalizacoes_no_treino":sum(a['particao']=='treino' for a in selecionadas),
                        "sinalizacoes_na_validacao":sum(a['particao']=='validacao' for a in selecionadas),
                        "sinalizacoes_no_teste":sum(a['particao']=='teste' for a in selecionadas),
                        "fonte":e["fonte_principal_url"]})
    return correlacoes,resumos


def salvar_csv(path:Path,rows,campos):
    with path.open('w',encoding='utf-8-sig',newline='') as f:
        w=csv.DictWriter(f,fieldnames=campos,extrasaction='ignore')
        w.writeheader();w.writerows(rows)


def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--eventos',type=Path,required=True)
    ap.add_argument('--anomalias',type=Path,required=True)
    ap.add_argument('--conferencia',type=Path,required=True,
                    help='JSON que lista todas as portas avaliadas no Experimento 2')
    ap.add_argument('--saida',type=Path,required=True)
    ap.add_argument('--janela',type=int,default=15)
    args=ap.parse_args()
    eventos=ler_csv(args.eventos,EVENT_FIELDS)
    anomalias=ler_csv(args.anomalias,ANOM_FIELDS)
    validar_eventos(eventos)
    conf=json.loads(args.conferencia.read_text(encoding='utf-8-sig'))
    monitoradas=set(conf.get('portas_analisadas',[]))
    if not monitoradas: raise ValueError('JSON sem portas_analisadas; use conferencia_portas.json real')
    corr,res=correlacionar(eventos,anomalias,monitoradas,args.janela)
    args.saida.mkdir(parents=True,exist_ok=True)
    salvar_csv(args.saida/'correspondencias_exploratorias.csv',corr,[
        'evento_id','data_evento','data_sinalizacao','dias_relativos','regiao_sensor_aws','protocolo',
        'porta','particao_ml','pacotes_porta_observados','pico_iforest','pico_estatistico',
        'score_anomalia','tipo_correspondencia','confianca_mapeamento_porta','fonte_evento'])
    salvar_csv(args.saida/'resumo_por_evento.csv',res,[
        'evento_id','tipo','data_referencia','protocolo','porta','status','sinalizacoes',
        'dias_distintos','regioes_distintas','sinalizacoes_no_treino',
        'sinalizacoes_na_validacao','sinalizacoes_no_teste','fonte'])
    resumo={"eventos":len(eventos),"portas_monitoradas":sorted(monitoradas),
            "eventos_com_correspondencias":sum(x['status']=='picos_coincidentes_na_janela' for x in res),
            "eventos_nao_avaliaveis":sum(x['status'] in {
                 'somente_contexto_sem_porta_verificada','porta_nao_monitorada_no_experimento'} for x in res),
            "associacoes_evento_regiao_dia":len(corr),
            "janela_dias_antes_e_depois":args.janela,
            "advertencias":[
              'As sinalizacoes podem ser de TREINO, nao significando validacao independente.',
              'Picos de porta nao comprovam exploracao de CVE e porta padrao nao e exclusiva.',
              'A mesma observacao pode corresponder a multiplos eventos; nao somar volumes do merge.',
              'Eventos sem porta verificada e portas nao monitoradas sao NAO AVALIAVEIS; nao falsos negativos.',
              'Regiao AWS identifica destino do sensor, nao local de vitima ou origem do ataque.']}
    (args.saida/'resumo_correlacao.json').write_text(json.dumps(resumo,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps(resumo,ensure_ascii=False,indent=2))
    for r in res:print(r['evento_id'],r['status'],'sinalizacoes=',r['sinalizacoes'],
                       'treino=',r['sinalizacoes_no_treino'])
    print('Arquivos criados em:',args.saida)
if __name__=='__main__':main()
