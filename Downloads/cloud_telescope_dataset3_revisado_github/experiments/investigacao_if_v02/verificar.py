"""Validate the four v02 products and record the reproducible research candidate."""
from __future__ import annotations

import json
import platform
import re
from pathlib import Path

import numpy as np
import pandas as pd
import sklearn

from cloud_telescope.deteccao.treinar import assinatura, configuracoes
from experiments.validacao_if_v01.dados import RAIZ, aferir_arquivo, json_ler

from .candidato import CANDIDATO
from .rede import PASTA, SAIDA
from .calibracao import ALFAS, limite_ordem


def exigir(ok, msg):
    if not ok:
        raise ValueError(msg)


def _registrar(fontes, artefatos, pasta, m, chave_fontes, chave_saidas):
    for n, esperado in m[chave_fontes].items():
        if n in fontes:
            exigir(fontes[n] == esperado, f"Assinaturas de origem conflitantes: {n}")
        else:
            aferir_arquivo(RAIZ/n, esperado)
            fontes[n] = esperado
    for n, esperado in m[chave_saidas].items():
        arq = pasta/n
        aferir_arquivo(arq, esperado)
        artefatos[arq.relative_to(SAIDA).as_posix()] = esperado


def _csv(p):
    return pd.read_csv(p, low_memory=False)


def verificar_rede():
    rede = SAIDA / "rede"
    anterior = SAIDA / "rede_primeira_execucao"
    if not anterior.is_dir():
        return 0
    m = json_ler(anterior / "manifesto.json")
    for nome,h in m["artefatos_sha256"].items():
        aferir_arquivo(anterior/nome,h)
    csvs = sorted(rede.glob("*.csv"))
    for p in csvs:
        q = _csv(p).drop(columns="segundos_ajuste", errors="ignore")
        r = _csv(anterior/p.name).drop(columns="segundos_ajuste", errors="ignore")
        pd.testing.assert_frame_equal(q, r, check_exact=True)
    return len(csvs)


def verificar_politicas(cal, casos):
    j = _csv(cal/"janelas.csv")
    for r in j.loc[j.n_reserva.gt(0)].itertuples(index=False):
        exigir(r.fim_treino_utc < r.inicio_real_reserva_utc <= r.fim_real_reserva_utc < r.primeiro_dia_teste_utc,
               "Treino, reserva e teste sobrepostos.")
        if r.regra == "mais_um" and limite_ordem(r.n_reserva, r.alfa_pct, r.regra) < 0:
            exigir(r.n_decisoes_naturais == 0 and pd.isna(r.corte_estrito), "Cauda sem resolução produziu decisão.")
    q = json_ler(cal/"diagnostico.json")
    exigir(q["n_regioes"] == 26 and q["casos"]["compartilhada"]["n_pares"] == 132
           and q["casos"]["regional"]["n_recuperados"] == 28, "Contraste âncora do piloto")
    c = _csv(casos/"casos.csv")
    e = c.loc[c.caso_id.eq("C01")].iloc[0]
    exigir(len(c) == 9 and c.caso_id.is_unique and e.regiao == "ap-northeast-3" and e.pacotes == 271457,
           "Chaves e contagens dos casos naturais")
    limites = _csv(casos/"decisoes.csv")
    c1 = limites.loc[limites.caso_id.eq("C01") & limites.configuracao_id.isin(
        ["referencia","compartilhado_calibracao_regional"]
    )]
    exigir(len(c1)==2 and np.ptp(c1.escore_anomalia.to_numpy()) <= 1e-12, "Mesmo escore no alerta C01")
    return int(j.n_reserva.gt(0).sum())


def decisao(candidato):
    cfg = json_ler(RAIZ/"config/marco_02/fase_22.json")
    modos = {c["id"]:c for c in configuracoes(cfg)}
    natural = _csv(candidato/"pontuacoes_testes_sementes.csv")
    natural = natural.loc[natural.semente.eq(42)]
    exigir(natural.regiao.nunique() == 26 and len(natural)==2366, "Grade efetiva do candidato.")
    grade = natural.groupby("periodo").agg(
        n_esperados=("regiao","size"), n_escores=("escore_anomalia","count"),
        n_decisoes=("alerta","count"), n_alertas=("alerta","sum"),
    )
    metricas = {p:{n:int(v) for n,v in d.items()} for p,d in grade.to_dict(orient="index").items()}
    exigir(metricas["retrospectivo"] == {"n_esperados":754,"n_escores":754,"n_decisoes":754,"n_alertas":35},
           "Denominadores de fevereiro do candidato.")
    return {
        "estado": "referencia_provisoria_retrospectiva",
        "escopo_testado": "TOTAL",
        "principal": {"id":CANDIDATO,"floresta_historica":modos["calibracao_28d"],
                      "reserva":"apenas região, nos 28 dias civis anteriores ao bloco",
                      "estatistica":"(1 + numero de escores da reserva >= escore observado)/(n + 1)",
                      "limiar":.05,"minimo_para_decisao":19,"falta_suporte":"escore preservado, decisão ausente"},
        "contraponto_mesma_floresta": "Cauda conjunta de 28 dias com a mesma regra. Mantida como contexto entre regiões.",
        "alternativa_comparativa": {"id":"AB_compartilhado","floresta_historica":modos["intensidade_dinamica"],
                                   "papel":"referência de intensidade e dinâmica"},
        "metricas_naturais":metricas,
        "base": "A mesma floresta ABC28 com a reserva regional mostrou ganho sintético retrospectivo e menor carga natural que o desenho conjunto em fevereiro. Preserva composição e usa uma floresta por bloco.",
        "limites": "Diagnóstico retrospectivo. Há perda de suporte no desenvolvimento, a mudança persistente pode entrar na própria reserva e a precisão natural carece de avaliação independente.",
    }


def main():
    cal, casos, rede, cand = [SAIDA/x for x in ("calibracao","casos","rede","candidato")]
    fontes, saidas = {}, {}
    ms = ((cal, "manifesto.json", "insumos_sha256", "saidas_sha256"),
          (casos,"resumo.json","fontes_sha256","saidas_sha256"),
          (rede,"manifesto.json","fonte_sha256","artefatos_sha256"),
          (cand,"manifesto.json","fontes_sha256","saidas_sha256"))
    for pasta, nome, cf, cs in ms:
        m = json_ler(pasta/nome)
        cod = m.get("codigo_sha256")
        if isinstance(cod, str):
            aferir_arquivo(PASTA/(pasta.name+".py"),cod)
        if isinstance(cod, dict):
            for caminho, esperado in cod.items():
                aferir_arquivo(RAIZ/caminho, esperado)
        for ref in m.get("sqlite_somente_leitura",{}).values():
            stat = (RAIZ/ref["caminho"]).stat()
            exigir(stat.st_size == ref["bytes"] and stat.st_mtime_ns == ref["mtime_ns"],
                   f"SQLite mudou após a consulta: {ref['caminho']}")
        _registrar(fontes,saidas,pasta,m,cf,cs)
        saidas[(pasta/nome).relative_to(SAIDA).as_posix()] = assinatura(pasta/nome)
    escala = json_ler(SAIDA/"diagnostico_historico.json")
    for n,h in escala["fonte_sha256"].items():
        aferir_arquivo(RAIZ/n,h)
        fontes[n] = h
    aferir_arquivo(SAIDA/"sensibilidade_escala_historica.csv", escala["csv_sha256"])
    n_janelas = verificar_politicas(cal,casos)
    n_csv = verificar_rede()
    st = decisao(cand)
    n = SAIDA/"decisao_configuracao.json"
    n.write_text(json.dumps(st, ensure_ascii=False, indent=2)+"\n",encoding="utf-8")
    testes = (SAIDA/"regressao.txt").read_bytes()
    log = testes.decode("utf-16" if testes.startswith((b"\xff\xfe",b"\xfe\xff")) else "utf-8-sig")
    achou = re.search(r"(\d+) passed", log)
    exigir(achou and not re.search(r"\d+ (failed|error)",log), "A regressão precisa estar aprovada.")
    for nome in ["diagnostico_historico.json","sensibilidade_escala_historica.csv","decisao_configuracao.json",
                 "regressao.txt","ANDAMENTO_TECNICO.md"]:
        saidas[nome]=assinatura(SAIDA/nome)
    mf = {
        "versao":"investigacao_if.v02", "estado":"investigacao_verificada",
        "python_modulos": ["rede","calibracao","casos","diagnostico_historico","candidato","verificar"],
        "comando_base":"python -B -m experiments.investigacao_if_v02.<modulo>",
        "comando_regressao":"python -B -m pytest -p no:cacheprovider -q --basetemp <diretorio_temporario_novo> tests experiments/validacao_if_v01 experiments/investigacao_if_v02",
        "precondicao_reexecucao":"Use uma saída nova para a calibração e os casos. Rede e candidato verificam uma publicação existente antes de reutilizá-la.",
        "ambiente":{"python":platform.python_version(),"pandas":pd.__version__,"numpy":np.__version__,"scikit_learn":sklearn.__version__},
        "politicas_calibracao_percentuais":ALFAS, "n_janelas_com_reserva_conferidas":n_janelas,
        "n_csv_reproduzidos_sem_mediana_vazia":n_csv, "n_testes_regressao_passaram":int(achou[1]),
        "codigo_sha256":{a.relative_to(RAIZ).as_posix():assinatura(a) for a in sorted(PASTA.glob("*")) if a.is_file()},
        "insumos_sha256":fontes, "saidas_sha256":saidas,
    }
    log_final=SAIDA/"manifesto.json"
    log_final.write_text(json.dumps(mf,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    print(json.dumps({k:mf[k] for k in ("estado","n_janelas_com_reserva_conferidas",
                                      "n_csv_reproduzidos_sem_mediana_vazia","n_testes_regressao_passaram")}))
    print(log_final)


if __name__=="__main__":
    main()

