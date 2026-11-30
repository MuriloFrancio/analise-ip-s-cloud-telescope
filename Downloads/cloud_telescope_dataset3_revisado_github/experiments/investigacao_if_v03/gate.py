"""Check the directed validation before allowing the regional investigation."""
from __future__ import annotations

import json
import re

import numpy as np
import pandas as pd

from cloud_telescope.deteccao.treinar import assinatura
from experiments.validacao_if_v01.dados import aferir_arquivo, json_ler

from .dados import CHAVE, CODIGO, PRINCIPAL, SAIDA, carregar


PRIORITARIAS = {"us-west-1", "eu-south-1", "me-central-1", "ca-central-1", "eu-west-1"}


def ler_regressao(path):
    raw = path.read_bytes()
    texto = raw.decode("utf-16" if raw.startswith((b"\xff\xfe", b"\xfe\xff")) else "utf-8-sig")
    n = re.search(r"(\d+) passed", texto)
    if not n or re.search(r"\b[1-9]\d* (?:failed|errors?)\b", texto):
        raise ValueError("Regressão ausente ou com falha.")
    return int(n[1])


def ajuizar():
    d = carregar()
    c = SAIDA/"casos"
    est = SAIDA/"estabilidade"
    site = SAIDA/"dashboard_validacao"
    indices = [(c,"resumo.json"),(est,"resumo.json"),(site,"manifesto.json")]
    for pasta, nome in indices:
        for n,h in json_ler(pasta/nome)["saidas_sha256"].items():
            aferir_arquivo(pasta/n,h)
    casos = pd.read_csv(c/"casos.csv", float_precision="round_trip")
    fev = d.decisoes.loc[d.decisoes.configuracao_id.eq(PRINCIPAL) & d.decisoes.periodo.eq("retrospectivo")]
    q = casos.merge(fev, on=CHAVE, suffixes=("_ficha","_origem"), validate="one_to_one")
    n_alertas = int(q.alerta.sum())
    if len(q) != len(casos) or not 6<=n_alertas<=10 or n_alertas == len(q):
        raise ValueError("Casos não pertencem às chaves naturais do candidato.")
    if not q.alerta_candidato.eq(q.alerta).all() or not q.modelo_id_ficha.eq(q.modelo_id_origem).all():
        raise ValueError("Decisões ou modelos das fichas divergiram da candidata.")
    for k,l in [("escore","escore_anomalia"),("corte_estrito_ficha","corte_estrito_origem"),
                ("cauda_ficha","cauda_origem"),("n_reserva_ficha","n_reserva_origem")]:
        np.testing.assert_allclose(q[k],q[l],rtol=0,atol=1e-12)
    if not q.interpretacao.astype("string").str.len().gt(40).all():
        raise ValueError("O caso precisa de interpretação observável.")
    reg = pd.read_csv(est/"resumo_regional.csv")
    fev_est = reg.loc[reg.periodo.eq("retrospectivo")]
    aud = d.candidato_sementes.loc[d.candidato_sementes.periodo.eq("retrospectivo")]
    pivot = aud.pivot_table(index="regiao", columns="semente", values="alerta", aggfunc="sum")
    ver = fev_est.set_index("regiao")
    for s in pivot.columns:
        np.testing.assert_array_equal(ver.loc[pivot.index, f"n_alertas_s{s}"].to_numpy(), pivot[s].to_numpy())
    if (len(fev_est)!=26 or not PRIORITARIAS.issubset(set(fev_est.regiao))
            or not fev_est.n_datas_decisoes_tres.eq(29).all()):
        raise ValueError("Faltam comparáveis ou regiões no diagnóstico de estabilidade.")
    nav = json_ler(site/"verificacao_navegador.json")
    if nav["status"]!="aprovada" or nav["n_regioes"]<3:
        raise ValueError("Validação do navegador insuficiente.")
    testes = ler_regressao(SAIDA/"regressao_fase_a.txt")
    fontes = {f"{p.name}/{n}":assinatura(p/n) for p,n in indices}
    fontes["dashboard_validacao/verificacao_navegador.json"] = assinatura(site/"verificacao_navegador.json")
    fontes["regressao_fase_a.txt"] = assinatura(SAIDA/"regressao_fase_a.txt")
    return {"estado":"aprovada_para_caracterizacao_exploratoria","alertas_confirmados":n_alertas,
            "controles_descritivos":len(q)-n_alertas,"regioes_prioritarias":sorted(PRIORITARIAS),
            "linhas_com_corte_verificado":int(d.decisoes.alerta.notna().sum()),
            "regioes_validacao_dashboard":nav["n_regioes"],"testes_passaram":testes,
            "codigo_dados_sha256":assinatura(CODIGO/"dados.py"),"evidencias_sha256":fontes}


if __name__=="__main__":
    resultado=ajuizar()
    p = SAIDA/"gate_fase_a.json"
    p.write_text(json.dumps(resultado,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    print(p)

