"""Check the case correction and freeze the evidence for academic handoff."""
from __future__ import annotations

import argparse
import csv
import json
import platform
import re
import subprocess
import sys
from importlib.metadata import version
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
import pandas as pd
from pandas.api.types import is_numeric_dtype

from cloud_telescope.deteccao.treinar import assinatura
from experiments.investigacao_if_v03.casos import VARIAVEIS
from experiments.investigacao_if_v03.dados import CHAVE, PRINCIPAL, RAIZ, V02, carregar
from experiments.investigacao_if_v03.gate import ler_regressao
from experiments.investigacao_if_v03.regional import NOMES, caracterizar
from experiments.validacao_if_v01.dados import aferir_arquivo, json_ler


SAIDA=RAIZ/"outputs/fechamento_ia_2026_2"
V03=RAIZ/"outputs/investigacao_if_v03"
CASOS_CODIGO="experiments/investigacao_if_v03/casos.py"
ORIGINAL=SAIDA/"auditoria/fontes_v03/casos.py"
MEDIANAS={"mediana_proporcao_udp_pre15":"prop_udp","mediana_proporcao_icmp_pre15":"prop_icmp"}
COLS_ATRIBUTOS=["valor","mediana_pre15","q25_pre15","q75_pre15","n_dias_referencia",
                "desvio_absoluto","desvio_relativo","dias_contiguos_mesmo_lado_iqr"]


def exigir(ok, msg):
    if not ok:
        raise ValueError(msg)


def ler(path):
    return pd.read_csv(path,float_precision="round_trip",low_memory=False)


def arquivo_json(path, data):
    path.write_text(json.dumps(data,ensure_ascii=False,sort_keys=True,indent=2,allow_nan=False)+"\n",encoding="utf-8")


def verificar_v03():
    m=json_ler(V03/"manifesto.json")
    for n,h in m["saidas_sha256"].items():
        aferir_arquivo(V03/n,h)
    for sec in ("codigo_sha256","fontes_sha256"):
        for rel,h in m[sec].items():
            aferir_arquivo(ORIGINAL if rel==CASOS_CODIGO else RAIZ/rel,h)
    exigir(assinatura(RAIZ/CASOS_CODIGO)!=assinatura(ORIGINAL),"Correção da origem não encontrada.")
    return m


def verificar_casos():
    a,b=V03/"casos",SAIDA/"casos"
    antigo,novo=[json_ler(p/"resumo.json") for p in (a,b)]
    exigir(set(antigo["saidas_sha256"])==set(novo["saidas_sha256"]),"Inventário de casos mudou.")
    for nome,h in novo["saidas_sha256"].items():
        aferir_arquivo(b/nome,h)
    mudou=sorted(n for n,h in novo["saidas_sha256"].items() if antigo["saidas_sha256"][n]!=h)
    exigir(mudou==["atributos.csv","casos.csv"],f"Arquivos alterados fora dos descritores: {mudou}")
    exigir(novo["n_reajustes"]==0 and novo["n_alertas"]==8 and novo["n_controles"]==2,
           "Classificação dos casos ou número de reajustes.")
    chaves=["caso_id","atributo"]
    antes,depois=[ler(p/"atributos.csv") for p in (a,b)]
    dup=antes.loc[antes.duplicated(chaves)]
    exigir(dup.atributo.value_counts().to_dict()=={"prop_udp":10,"prop_icmp":10},"Duplicatas iniciais inesperadas.")
    exigir(not depois.duplicated(chaves).any() and len(depois)==10*len(VARIAVEIS)==160,
           "Chave caso–atributo precisa ser única e completa.")
    exigir(all(set(g.atributo)==set(VARIAVEIS) for _,g in depois.groupby("caso_id")),
           "Atributos ausentes na ficha normalizada.")
    ordenar=lambda q:q.sort_values(chaves).reset_index(drop=True)
    pd.testing.assert_frame_equal(ordenar(antes.drop_duplicates(chaves)),ordenar(depois),check_exact=True)
    for k in COLS_ATRIBUTOS:
        exigir(is_numeric_dtype(depois[k]),f"Tipo de descritor não numérico: {k}")

    f_antiga,f_nova=[ler(p/"casos.csv").set_index("caso_id",verify_integrity=True) for p in (a,b)]
    pd.testing.assert_frame_equal(f_antiga.drop(columns=list(MEDIANAS)),
                                  f_nova.drop(columns=list(MEDIANAS)),check_exact=True)
    contexto=ler(b/"contexto.csv")
    ref=contexto.loc[contexto.deslocamento_dias.lt(0)&contexto.cobertura.eq("observada")]
    for campo,atributo in MEDIANAS.items():
        exigir(is_numeric_dtype(f_nova[campo]) and f_nova[campo].between(0,1).all(),
               f"Mediana de proporção inválida: {campo}.")
        esperado=ref.groupby("caso_id")[atributo].median().reindex(f_nova.index)
        np.testing.assert_allclose(f_nova[campo],esperado,rtol=0,atol=1e-12)
        linha=depois.loc[depois.atributo.eq(atributo)].set_index("caso_id").reindex(f_nova.index)
        np.testing.assert_allclose(linha.mediana_pre15,f_nova[campo],rtol=0,atol=1e-12)
    for caminho in sorted(b.glob("*.csv")):
        with caminho.open(encoding="utf-8",newline="") as buf:
            colunas=next(csv.reader(buf))
            exigir(len(set(colunas))==len(colunas),f"Colunas repetidas: {caminho.name}.")
        q=ler(caminho)
        num=q.select_dtypes(include="number")
        exigir(not np.isinf(num.to_numpy(dtype=float)).any(),f"Valor infinito: {caminho.name}.")
        txt=q.select_dtypes(include=["object","string"])
        for c in txt:
            exigir(not txt[c].astype("string").str.contains(r"Name: .*dtype:|dtype: float64",regex=True,na=False).any(),
                   f"Representação de Series remanescente: {caminho.name}/{c}.")
    return {"linhas_atributos_antes":len(antes),"linhas_atributos_depois":len(depois),"duplicatas_removidas":len(dup),
            "fichas":len(f_nova),"campos_de_mediana_validos":len(f_nova)*len(MEDIANAS),
            "csvs_investigados":len(list(b.glob("*.csv"))),"mudaram":mudou,
            "artefatos_casos_identicos":len(novo["saidas_sha256"])-len(mudou),
            "n_escores_ou_rotulos_alterados":0,"n_treinamentos":0}


def verificar_denominadores():
    dados=carregar()
    base=dados.series.loc[dados.series.escopo.eq("TOTAL")]
    p=dados.decisoes.loc[dados.decisoes.configuracao_id.eq(PRINCIPAL)]
    fev=p.loc[p.periodo.eq("retrospectivo")]
    exigir(len(fev)==754 and fev.alerta.count()==754 and fev.groupby("regiao").data_utc.nunique().eq(29).all(),
           "A coorte de fevereiro precisa de 29 decisões × todas as regiões.")
    aa=fev.loc[fev.alerta.eq(True)]
    exigir(len(aa)==35 and aa.regiao.nunique()==12 and int(p.alerta.sum())==142,"Denominadores do candidato.")
    casos=ler(SAIDA/"casos/casos.csv")
    q=casos.merge(fev,on=CHAVE,suffixes=("_ficha","_origem"),validate="one_to_one")
    exigir(len(q)==10 and q.alerta_candidato.eq(q.alerta).all() and int(q.alerta.sum())==8,
           "Os casos e controles devem corresponder ao candidato de fevereiro.")
    np.testing.assert_allclose(q.escore,q.escore_anomalia,rtol=0,atol=1e-12)
    for c in ("corte_estrito","cauda","n_reserva"):
        np.testing.assert_allclose(q[c+"_ficha"],q[c+"_origem"],rtol=0,atol=1e-12)
    exigir(q.modelo_id_ficha.eq(q.modelo_id_origem).all(),"Modelo da ficha não corresponde à chave.")

    sementes=dados.candidato_sementes.loc[dados.candidato_sementes.periodo.eq("retrospectivo")]
    pivot=sementes.pivot(index=CHAVE,columns="semente",values="alerta")
    exigir(len(pivot)==754 and pivot.notna().all().all(),"Coorte conjunta das sementes.")
    n=pivot.sum(axis=1)
    consenso={str(i):int(n.eq(i).sum()) for i in range(4)}
    exigir(consenso=={"0":694,"1":24,"2":12,"3":24},"Contagem de concordância por dia-região.")
    car=ler(V03/"regional/alertas_caracterizados.csv")
    pp=p.loc[p.alerta.eq(True),CHAVE].merge(car,on=CHAVE,validate="one_to_one",how="outer",indicator=True)
    exigir(len(pp)==142 and pp._merge.eq("both").all(),"Todos os alertas caracterizados devem ser do candidato.")
    fever=pp.loc[pp.periodo_historico.eq("retrospectivo")]
    sinais=["aumento_intensidade","reducao_intensidade","salto_dinamico","mudanca_composicao","mudanca_hhi_tcp","mudanca_hhi_udp"]
    ext=fever[sinais].eq(True).any(axis=1)
    exigir(int(ext.sum())==32 and ext.eq(fever.situacao_caracterizacao.eq("extremos_descritivos")).all(),
           "Extremos descritivos devem corresponder aos componentes da ficha.")
    painel=caracterizar(dados.series, dados.decisoes, dados.candidato_sementes)
    sinais_publicados=fever.set_index(CHAVE)[NOMES].astype("boolean").sort_index()
    sinais_recalculados=painel.set_index(CHAVE).loc[sinais_publicados.index, NOMES]
    pd.testing.assert_frame_equal(sinais_recalculados, sinais_publicados)
    chaves_fev=pd.MultiIndex.from_frame(fev[CHAVE])
    extremos_coorte=int(painel.set_index(CHAVE).loc[chaves_fev, NOMES].eq(True).fillna(False).any(axis=1).sum())
    exigir(extremos_coorte==222,"Extremos descritivos na coorte conjunta.")
    perfil=ler(V03/"regional/comparativo_regional.csv").query("periodo == 'retrospectivo'").set_index("regiao")
    alertas_regiao=fev.groupby("regiao").alerta.sum().sort_index()
    np.testing.assert_array_equal(perfil.loc[alertas_regiao.index,"n_alertas"],alertas_regiao)
    total_observado=int(base.cobertura.eq("observada").sum())
    exigir(len(base)==4056 and total_observado==3972 and base.regiao.nunique()==26,"Cobertura histórica divergente.")
    periodos={}
    for nome,g in p.groupby("periodo"):
        periodos[nome]={"chaves":len(g),"escores":int(g.escore_anomalia.count()),
                          "decisoes":int(g.alerta.count()),"alertas":int(g.alerta.sum())}
    return {
        "regioes":int(base.regiao.nunique()),"primeiro_dia_utc":base.data_utc.min(),"ultimo_dia_utc":base.data_utc.max(),
        "dias_regiao_previstos":len(base),"dias_regiao_com_captura":total_observado,"lacunas":len(base)-total_observado,
        "sensor_dias":int(base.sensores.sum()),"pacotes_total_ipv4_local":int(base.pacotes.sum()),
        "periodos":periodos,"regioes_com_alertas_fev":int(aa.regiao.nunique()),"alertas_caracterizados":len(car),
        "alertas_fev_com_extremos_descritivos":int(ext.sum()),"chaves_fev_com_extremos_descritivos":extremos_coorte,
        "decisoes_por_numero_de_sementes_alertadas":consenso,
        "alertas_por_semente":{str(k):int(v) for k,v in pivot.sum().items()},
        "alertas_fev_por_regiao":{str(k):int(v) for k,v in alertas_regiao.items()},
        "fontes_sha256":dados.fontes,
    }


def verificar_reproducao(copia):
    a=SAIDA/"casos"
    esperado=json_ler(a/"resumo.json")["saidas_sha256"]
    for n,h in esperado.items():
        aferir_arquivo(copia/n,h)
    aferir_arquivo(copia/"resumo.json",assinatura(a/"resumo.json"))
    info={"estado":"identica_byte_a_byte","n_artefatos":len(esperado)+1,
          "comando":"python -B -m experiments.investigacao_if_v03.casos --saida <subdiretorio_novo>",
          "ajustes":0,"sha256":{**esperado,"resumo.json":assinatura(a/"resumo.json")}}
    arquivo_json(SAIDA/"auditoria/reproducao_casos.json",info)
    return info


def comparar_fontes():
    manifesto_v02=json_ler(V02/"manifesto.json")
    fontes_v02=["decisao_configuracao.json","calibracao/diagnostico.json","calibracao/contrastes_mesma_floresta.csv",
                "calibracao/resumo_natural.csv","candidato/comparacao_coorte_comum.csv"]
    for rel in fontes_v02:
        aferir_arquivo(V02/rel,manifesto_v02["saidas_sha256"][rel])
    coorte=ler(V02/"candidato/comparacao_coorte_comum.csv").query(
        "escopo == 'TOTAL' and periodo == 'retrospectivo' and estrato == 'todos' "
        "and limiar == 0.05 and janela_bootstrap_dias == 7"
    )
    colunas=["n_casos","n_datas_inicio","blocos_disjuntos","n_injetados","n_originais",
             "ganho_por_data","ic95_inf","ic95_sup"]
    exigir(len(coorte)==5 and coorte.n_casos.eq(3432).all() and coorte.n_datas_inicio.eq(29).all(),
           "Coortes sintéticas incompatíveis.")
    comparacao=coorte.set_index("configuracao_id",verify_integrity=True)[colunas].to_dict(orient="index")
    contraste=ler(V02/"calibracao/contrastes_mesma_floresta.csv").query(
        "floresta_pai == 'calibracao_28d' and alfa_pct == 5 and a == 'compartilhada_28_mais_um' "
        "and b == 'regional_28_mais_um' and coorte in ['rede', 'fora_piloto']"
    )
    exigir(len(contraste)==4,"Contrastes da reserva em coortes fixas ausentes.")
    nb2=ler(RAIZ/"outputs/marco_02/fase_22/comparacao_if_nb2.csv").query(
        "escopo == 'TOTAL' and periodo == 'retrospectivo' and referencia == 'anomalia_nb2' and bloco_dias == 7"
    ).iloc[0]
    exigir(sum(nb2[k] for k in ("ambos","so_if","so_referencia","nenhum"))==nb2.n_comum==754,
           "Comparação contemporânea IF × NB2 da Fase 2.2 inconsistente.")
    return {"coorte_sintetica_fevereiro":comparacao,
            "contrastes_mesma_floresta":contraste.to_dict(orient="records"),
            "if_nb2_historico_fase_22":nb2.to_dict(),
            "piloto_calibracao":json_ler(V02/"calibracao/diagnostico.json")["casos"]}


def confirmar_preservacao_academica():
    base=RAIZ/"entrega_final_ia_2026_2"
    indices={base/"verificacao_entrega.json":"arquivos_entrega_sha256",
             base/"revisao_validacao_if_v01/verificacao.json":"sha256_entrega"}
    for path,chave in indices.items():
        for nome,hash_publicado in json_ler(path)[chave].items():
            aferir_arquivo(path.parent/nome,hash_publicado)
    return {p.relative_to(RAIZ).as_posix():assinatura(p) for p in indices}


def fechar(reproduzir_casos):
    m=verificar_v03()
    casos=verificar_casos()
    metricas=verificar_denominadores()
    comparacoes=comparar_fontes()
    if reproduzir_casos:
        with TemporaryDirectory(prefix="repro_casos_",dir=SAIDA) as tmp:
            copia=Path(tmp)/"casos"
            subprocess.run([sys.executable,"-B","-m","experiments.investigacao_if_v03.casos",
                            "--saida",str(copia)],cwd=RAIZ,check=True)
            verificar_reproducao(copia)
    reproduzido=json_ler(SAIDA/"auditoria/reproducao_casos.json")
    for nome,h in reproduzido["sha256"].items():
        aferir_arquivo(SAIDA/"casos"/nome,h)
    dashboard=json_ler(SAIDA/"verificacao_dashboard.json")
    navegador=dashboard["navegador"]
    aferir_arquivo(RAIZ/dashboard["dashboard"]/"manifesto.json",dashboard["manifesto_dashboard_sha256"])
    exigir(dashboard["status"]=="aprovada" and navegador["status"]=="aprovada"
           and navegador["regioes"]==26 and navegador["combinacoes_regiao_periodo"]==130
           and navegador["alertas_abertos"]==35 and navegador["decisoes_fevereiro"]==754
           and not dashboard["depende_dos_csvs_de_casos"],"Verificação no navegador incompleta.")
    aca=confirmar_preservacao_academica()
    n_testes=ler_regressao(SAIDA/"regressao.txt")
    exigir(n_testes>=m["n_testes_regressao"]+2,"Regressão incompleta.")
    cfg_path=V02/"decisao_configuracao.json"
    cfg=json_ler(cfg_path)
    congelado={
        "versao":"investigacao_if.v03.1","estatuto":"referencia_experimental_retrospectiva_da_entrega",
        "escopo":cfg["escopo_testado"],"unidade":["regiao","escopo","data_utc"],"fuso":"UTC",
        "atributos":["log_taxa","delta_log_dia","dispersao_log_7","desvio_log15","prop_udp","prop_icmp","hhi_tcp","hhi_udp"],
        "principal":cfg["principal"],"alternativa_comparativa":cfg["alternativa_comparativa"],
        "contraponto_mesma_floresta":cfg["contraponto_mesma_floresta"],
        "bloco_avaliacao_max_dias":14,"fallback_reserva_regional":False,
        "desenvolvimento_utc":["2023-12-01","2024-01-31"],
        "avaliacao_retrospectiva_fev_utc":["2024-02-01","2024-02-29"],
        "validacao_temporal_independente":False,
        "fontes_sha256":{cfg_path.relative_to(RAIZ).as_posix():assinatura(cfg_path),
                         CASOS_CODIGO:assinatura(RAIZ/CASOS_CODIGO),
                         (V03/"manifesto.json").relative_to(RAIZ).as_posix():assinatura(V03/"manifesto.json")},
    }
    arquivo_json(SAIDA/"configuracao_congelada.json",congelado)
    classificacao="Pronto com ressalvas documentadas"
    auditoria={"classificacao":classificacao,"casos":casos,"trafego_e_denominadores":metricas,
               "comparacoes_publicadas":comparacoes,"testes_aprovados":n_testes,
               "reproducao_casos":reproduzido["estado"],"n_artefatos_reproduzidos":reproduzido["n_artefatos"],
               "reproducao_estabilidade_v03_preservada":m["reproducao_estabilidade"],
               "dashboard":navegador,"validacao_temporal_independente":False,
               "n_artefatos_v03_preservados":len(m["saidas_sha256"]),"arquivos_academicos":aca}
    arquivo_json(SAIDA/"auditoria/resultados.json",auditoria)
    resumo=SAIDA/"RESUMO_TECNICO_ENTREGA.md"
    exigir(list(SAIDA.rglob("*.md"))==[resumo],"O fechamento exige um único Markdown técnico.")
    for destino in re.findall(r"\]\(([^)]+)\)",resumo.read_text(encoding="utf-8")):
        exigir(destino=="manifesto.json" or (SAIDA/destino).exists(),f"Referência do resumo ausente: {destino}.")
    arquivos=sorted(p for p in SAIDA.rglob("*") if p.is_file() and p!=SAIDA/"manifesto.json")
    exigir(not any(p.suffix.lower() in {".pdf",".docx",".pptx",".zip"} for p in arquivos),
           "Foi encontrado um formato fora do fechamento.")
    codigo=sorted(p for p in Path(__file__).parent.iterdir() if p.suffix in {".py",".js"})
    manifesto={
        "versao":congelado["versao"],"classificacao":classificacao,
        "validacao_temporal_independente":False,"novos_treinamentos_em_dados_reais":0,
        "ambiente":{"python":platform.python_version(),
                    **{p:version(p) for p in ("numpy","pandas","scikit-learn","matplotlib","pytest")}},
        "codigo_sha256":{p.relative_to(RAIZ).as_posix():assinatura(p) for p in [*codigo,RAIZ/CASOS_CODIGO]},
        "fontes_sha256":{
            **metricas["fontes_sha256"],**aca,**dashboard["fontes_sha256"],
            **{f"outputs/investigacao_if_v02/{rel}":assinatura(V02/rel) for rel in [
                "calibracao/contrastes_mesma_floresta.csv","calibracao/diagnostico.json","calibracao/resumo_natural.csv",
                "candidato/comparacao_coorte_comum.csv"]},
            "outputs/marco_02/fase_22/comparacao_if_nb2.csv":
                assinatura(RAIZ/"outputs/marco_02/fase_22/comparacao_if_nb2.csv"),
            "outputs/investigacao_if_v03/manifesto.json":assinatura(V03/"manifesto.json"),
            "outputs/investigacao_if_v03/dashboard/manifesto.json":dashboard["manifesto_dashboard_sha256"],
        },
        "origem_arquivada":{CASOS_CODIGO:ORIGINAL.relative_to(RAIZ).as_posix()},
        "saidas_sha256":{p.relative_to(SAIDA).as_posix():assinatura(p) for p in arquivos},
        "testes_aprovados":n_testes,
        "reproducao":{
            "casos":"python -B -m experiments.investigacao_if_v03.casos --saida <subdiretorio_novo_de_fechamento_ia_2026_2>",
            "dashboard":"python -B -m experiments.fechamento_if_v03_1.verificar_dashboard",
            "auditoria":"python -B -m experiments.fechamento_if_v03_1.auditoria --reproduzir-casos",
        },
    }
    arquivo_json(SAIDA/"manifesto.json",manifesto)
    print(json.dumps({"classificacao":classificacao,"testes_aprovados":n_testes,
                      "artefatos_assinados":len(arquivos)}, ensure_ascii=False))


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--reproduzir-casos",action="store_true",help="Regenera as fichas em pasta temporária.")
    fechar(parser.parse_args().reproduzir_casos)

