"""Comparisons on common keys, date-block summaries, and the frozen pilot gate."""
from __future__ import annotations

from itertools import combinations

import numpy as np
import pandas as pd

from cloud_telescope.deteccao.atributos import CHAVE
from cloud_telescope.deteccao.validacao import intervalo_media_blocos

G = ["regiao", "escopo", "periodo"]
SEMENTES = {
    "compartilhado": ["referencia", "semente_711", "semente_2027"],
    "regional": ["local", "local_711", "local_2027"],
}
FAMILIAS = {
    "aumento": "volume", "reducao": "volume", "persistencia": "dinamica",
    "rampa": "dinamica", "composicao": "estrutura", "concentracao": "estrutura",
}


def politicas(scores, limites):
    linhas = []
    for chaves, tabela in scores.groupby([*G, "configuracao_id"], sort=True):
        valido = tabela.dropna(subset=["probabilidade_cauda"])
        n = len(tabela)
        for p in limites:
            n_alertas = int(valido.probabilidade_cauda.le(p).sum())
            linhas.append(dict(
                zip([*G, "configuracao_id"], chaves, strict=True), limiar=p,
                n_datas_previstas=n, n_pontuadas=len(valido), n_nao_pontuadas=n-len(valido),
                n_sem_captura=int(tabela.cobertura.eq("sem_registro").sum()),
                n_zero_observado=int((tabela.cobertura.eq("observada") & tabela.pacotes.eq(0)).sum()),
                n_alertas=n_alertas, cobertura_escore=len(valido)/n,
                taxa_alertas=n_alertas/len(valido) if len(valido) else np.nan,
            ))
    return pd.DataFrame(linhas)


def medidas_concordancia(a, b):
    if len(a) != len(b):
        raise ValueError("A concordância exige as mesmas chaves.")
    uniao = (a | b).sum()
    return {
        "n_comum": len(a),
        "ambos_alerta": int((a & b).sum()),
        "so_a": int((a & ~b).sum()),
        "so_b": int((~a & b).sum()),
        "nenhum": int((~a & ~b).sum()),
        "jaccard": (a & b).sum() / uniao if uniao else np.nan,
    }


def _correlacao(a, b):
    if len(a) < 3 or min(a.nunique(), b.nunique()) < 2:
        return np.nan
    return a.rank().corr(b.rank())


def comparar_variantes(scores, limites):
    ref = scores.loc[scores.configuracao_id.eq("referencia"),
                     [*CHAVE, "escore_anomalia", "probabilidade_cauda"]]
    base = scores.loc[scores.configuracao_id.ne("referencia")].merge(
        ref, on=CHAVE, suffixes=("", "_ref"), validate="many_to_one",
    )
    linhas = []
    for chave, g in base.groupby([*G, "configuracao_id"], sort=True):
        g = g.dropna(subset=["probabilidade_cauda", "probabilidade_cauda_ref"])
        for p in limites:
            a, b = g.probabilidade_cauda.le(p), g.probabilidade_cauda_ref.le(p)
            linhas.append(dict(
                zip([*G, "configuracao_id"], chave, strict=True), limiar=p,
                spearman_bruto=_correlacao(g.escore_anomalia, g.escore_anomalia_ref),
                spearman_cauda=_correlacao(g.probabilidade_cauda, g.probabilidade_cauda_ref),
                **medidas_concordancia(a, b),
            ))
    return pd.DataFrame(linhas)


def estabilidade(scores, limites):
    linhas = []
    for estrategia, modos in SEMENTES.items():
        dados = scores.loc[scores.configuracao_id.isin(modos)]
        brutos = dados.pivot(index=[*G, "data_utc"], columns="configuracao_id", values="escore_anomalia")
        caudas = dados.pivot(index=[*G, "data_utc"], columns="configuracao_id", values="probabilidade_cauda")
        for a, b in combinations(modos, 2):
            for chave, p in caudas.groupby(level=G, sort=True):
                suporte = p[[a, b]].dropna()
                if p[a].isna().all() and p[b].isna().all() and chave[1] != "TOTAL" and estrategia == "regional":
                    continue
                bruto = brutos.loc[suporte.index]
                for limite in limites:
                    linhas.append(dict(
                        zip(G, chave, strict=True), estrategia=estrategia, a=a, b=b, limiar=limite,
                        spearman_bruto=_correlacao(bruto[a], bruto[b]),
                        spearman_cauda=_correlacao(suporte[a], suporte[b]),
                        **medidas_concordancia(suporte[a].le(limite), suporte[b].le(limite)),
                    ))
    return pd.DataFrame(linhas)


def referencias(scores):
    linhas = []
    for nome in ("anomalia_nb2", "anomalia_simples"):
        for chave, g in scores.loc[scores.configuracao_id.eq("referencia")].groupby(G, sort=True):
            par = g[["sinalizado_p05", nome]].dropna().astype(bool)
            linhas.append(dict(zip(G, chave, strict=True), referencia=nome,
                               **medidas_concordancia(par.sinalizado_p05, par[nome])))
    return pd.DataFrame(linhas)


def por_tipo(casos, cfg, chaves):
    """Mean within date first, without treating regions on the same day as independent."""
    linhas = []
    for chave, g in casos.groupby(chaves, sort=True):
        g = g.loc[g.caso_completo]
        delta = g.delta_pareado.astype(float)
        data = g.inicio_utc
        inf, sup, blocos = intervalo_media_blocos(
            data, delta, cfg["bloco_bootstrap_sintetico"], cfg["bootstrap_replicas"], 42,
        )
        linhas.append(dict(
            zip(chaves, chave, strict=True), n_casos_completos=len(g), n_datas_inicio=data.nunique(),
            n_injetados=int(g.alerta_injetado.sum()), n_originais=int(g.alerta_original.sum()),
            recuperacao_injecao=g.alerta_injetado.mean(), taxa_original=g.alerta_original.mean(),
            ganho_pareado=delta.mean(), ganho_medio_datas=delta.groupby(data).mean().mean(),
            ic95_inf=inf, ic95_sup=sup, blocos_disjuntos=blocos,
        ))
    return pd.DataFrame(linhas)


def sinteticos_em_comum(casos):
    chaves = ["regiao", "escopo", "periodo", "limiar", "caso_id"]
    modos = ["referencia", "local", "intensidade_dinamica"]
    alvo = casos.loc[casos.configuracao_id.isin(modos) & casos.alvo_direto & casos.caso_completo].copy()
    n = alvo.groupby(chaves).configuracao_id.transform("nunique")
    return alvo.loc[n.eq(len(modos))]


def gate_piloto(piloto, config, cfg, cobertura, sementes, casos, natural, revisao):
    criterios = config["criterios"]
    p05 = cobertura.loc[
        cobertura.regiao.eq(piloto) & cobertura.escopo.isin(config["escopos_principais"])
        & cobertura.configuracao_id.eq("referencia") & cobertura.limiar.eq(.05)
    ]
    min_escore = float(p05.cobertura_escore.min())
    suporte = len(p05) == 2 * len(config["escopos_principais"]) and min_escore >= criterios["cobertura_minima_pontuacao_piloto"]
    est = sementes.loc[
        sementes.escopo.isin(config["escopos_principais"]) & sementes.periodo.eq("retrospectivo")
        & sementes.estrategia.eq("compartilhado") & sementes.limiar.eq(.05)
    ]
    med = est.groupby("escopo").spearman_bruto.agg(["median", "count"])
    estavel = (len(med) == len(config["escopos_principais"]) and med["count"].eq(3).all()
               and med["median"].ge(criterios["spearman_mediano_entre_sementes_por_escopo"]).all())
    sint = casos.loc[
        casos.escopo.eq("TOTAL") & casos.periodo.eq("retrospectivo") & casos.limiar.eq(.05) & casos.alvo_direto
        & casos.configuracao_id.eq("referencia") & casos.tipo.isin(FAMILIAS)
    ]
    tipos = por_tipo(sint, cfg, ["tipo"])
    favor = tipos.loc[
        tipos.n_datas_inicio.ge(criterios["dias_minimos_no_estrato_sintetico_do_gate"]) &
        tipos.blocos_disjuntos.ge(2) & tipos.ic95_inf.gt(0)
    ]
    n_familias = favor.tipo.map(FAMILIAS).nunique()
    favoravel = n_familias >= criterios["exigir_ic95_inferior_positivo_em_familias_distintas"]
    interpretavel = natural["n_com_controle_descritivo"] > 0 and tipos.n_casos_completos.sum() > 0
    integridade = revisao["linhas_historicas_repontuadas"] > 0 and revisao["linhas_ajuste_novo_repetidas"] > 0
    if not (integridade and suporte and interpretavel):
        decisao = "Necessita correção"
    elif estavel and favoravel:
        decisao = "Aprovado para replicação exploratória"
    else:
        decisao = "Aprovado com ressalvas"
    resumo = {
        "regiao": piloto, "classificacao": decisao, "integridade_reproducao": bool(integridade),
        "cobertura_suporte": bool(suporte), "cobertura_minima_observada": min_escore,
        "estabilidade": bool(estavel), "spearman_mediano_por_escopo": med["median"].dropna().to_dict(),
        "interpretacao_descritiva": bool(interpretavel), "ganho_incremental_em_duas_familias": bool(favoravel),
        "n_familias_favoraveis": int(n_familias), "tipos_favoraveis": favor.tipo.tolist(),
    }
    return resumo, tipos

