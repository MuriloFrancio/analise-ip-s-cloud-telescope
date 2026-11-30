"""Estabilidade do candidato v02, com os escores e cortes já publicados."""
from __future__ import annotations

import argparse
import json
from itertools import combinations
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
import pandas as pd
from matplotlib.backends.backend_agg import FigureCanvasAgg
from matplotlib.figure import Figure

from cloud_telescope.deteccao.atributos import CHAVE, selecionar_colunas
from cloud_telescope.deteccao.treinar import assinatura
from experiments.validacao_if_v01.dados import RAIZ, Insumos, aferir_arquivo, json_ler
from experiments.investigacao_if_v02.calibracao import limite_ordem
from experiments.investigacao_if_v02.rede import mediana_observada


V02 = RAIZ / "outputs/investigacao_if_v02"
PASTA_V03 = RAIZ / "outputs/investigacao_if_v03"
SAIDA = PASTA_V03 / "estabilidade"
SEMENTES = (42, 711, 2027)
PARES = tuple(combinations(SEMENTES, 2))
PRIORITARIAS = ("us-west-1", "eu-south-1", "me-central-1", "ca-central-1", "eu-west-1")
GRUPO = ["regiao", "periodo"]
CHAVE_DIA = [*CHAVE, "periodo", "inicio_bloco_utc"]
CORTES = [
    "modelo_id", "configuracao_id", "escopo", "semente", "periodo", "inicio_bloco_utc",
    "fim_bloco_utc", "data_max_treino_utc", "data_min_calibracao_utc", "data_max_calibracao_utc",
    "hash_treino", "hash_calibracao", "n_treino", "n_calibracao", "n_dias_calibracao", "corte_temporal_ok",
]
MEDIDAS = [
    "escore_anomalia", "corte_estrito", "cauda", "alerta", "modelo_id",
]
CONTEXTO = [
    "cobertura", "pacotes", "sensores", "taxa_por_sensor", "mediana_taxa_15",
    "prop_tcp", "distancia_composicao", *selecionar_colunas("ABC", "TOTAL"),
]
LEITURA = {"float_precision": "round_trip", "low_memory": False}


def carregar():
    ins = Insumos({"config_historica": "config/marco_02/fase_22.json"})
    m = json_ler(V02 / "candidato/manifesto.json")
    publico = json_ler(V02 / "manifesto.json")
    fontes = dict(ins.assinaturas)
    for relativo in [
        "candidato/pontuacoes_testes_sementes.csv", "candidato/cortes_testes_sementes.csv",
        "candidato/estabilidade_sementes.csv",
    ]:
        origem = V02 / relativo
        digest = m["saidas_sha256"][origem.name]
        if publico["saidas_sha256"][relativo] != digest:
            raise ValueError(f"Assinaturas v02 conflitantes: {relativo}")
        aferir_arquivo(origem, digest)
        fontes[origem.relative_to(RAIZ).as_posix()] = digest

    arquivo_historico = ins.f22 / "auditoria_vazamento_temporal.csv"
    digest = ins.manifesto["resultados"][arquivo_historico.name]
    aferir_arquivo(arquivo_historico, digest)
    fontes[arquivo_historico.relative_to(RAIZ).as_posix()] = digest
    anterior = pd.read_csv(arquivo_historico, usecols=CORTES, **LEITURA)
    anterior = anterior.loc[anterior.configuracao_id.eq("calibracao_28d") & anterior.escopo.eq("TOTAL")]
    novas = pd.read_csv(V02 / "candidato/cortes_testes_sementes.csv", usecols=CORTES, **LEITURA)
    cortes = pd.concat([anterior, novas], ignore_index=True)
    resultados = pd.read_csv(
        V02 / "candidato/pontuacoes_testes_sementes.csv", dtype={"alerta": "boolean"}, **LEITURA,
    )
    publicado = pd.read_csv(V02 / "candidato/estabilidade_sementes.csv", **LEITURA)
    painel = ins.painel.loc[ins.painel.escopo.eq("TOTAL"), [*CHAVE, *CONTEXTO]].copy()
    painel["data_utc"] = painel.data_utc.dt.strftime("%Y-%m-%d")
    return resultados, cortes, publicado, painel, fontes


def verificar_entradas(resultados, cortes):
    if cortes.modelo_id.duplicated().any() or len(cortes) != 24:
        raise ValueError("Esperava 3 coortes de semente para cada um dos 8 blocos.")
    chaves_corte = [
        "periodo", "fim_bloco_utc", "data_max_treino_utc", "data_min_calibracao_utc",
        "data_max_calibracao_utc", "hash_treino", "hash_calibracao", "n_treino",
        "n_calibracao", "n_dias_calibracao",
    ]
    agrupado = cortes.groupby("inicio_bloco_utc")
    coortes = agrupado[chaves_corte].nunique(dropna=False)
    if (not coortes.eq(1).all().all()
            or not agrupado.semente.agg(lambda s: tuple(sorted(s)) == SEMENTES).all()):
        raise ValueError("As sementes alteraram alguma coorte, período ou corte temporal.")
    ordem = (cortes.data_max_treino_utc.lt(cortes.data_min_calibracao_utc)
             & cortes.data_min_calibracao_utc.le(cortes.data_max_calibracao_utc)
             & cortes.data_max_calibracao_utc.lt(cortes.inicio_bloco_utc)
             & cortes.inicio_bloco_utc.le(cortes.fim_bloco_utc))
    if not (ordem & cortes.corte_temporal_ok.eq(True)).all():
        raise ValueError("Um bloco possui cronologia inválida.")
    if resultados.duplicated([*CHAVE, "semente"]).any():
        raise ValueError("Chave diária e semente duplicadas.")
    vinculadas = resultados.merge(
        cortes[["modelo_id", "semente", "periodo", "escopo", "inicio_bloco_utc", "fim_bloco_utc",
                "data_max_treino_utc", "data_min_calibracao_utc", "data_max_calibracao_utc"]],
        on=["modelo_id", "semente", "periodo", "escopo"], how="left", validate="many_to_one", indicator=True,
    )
    if (not vinculadas["_merge"].eq("both").all() or
            not vinculadas.data_utc.between(vinculadas.inicio_bloco_utc, vinculadas.fim_bloco_utc).all()):
        raise ValueError("Há uma chave fora do ajuste, semente ou cronologia aplicável.")
    suporte = vinculadas.groupby(CHAVE_DIA).agg(
        n_sementes=("semente", "nunique"), n_tamanhos=("n_reserva", "nunique"),
        n_estados=("estado_decisao", "nunique"),
    )
    if not (suporte.n_sementes.eq(3) & suporte.n_tamanhos.eq(1) & suporte.n_estados.eq(1)).all():
        raise ValueError("Universo, tamanho da reserva ou elegibilidade divergente entre sementes.")

    com_escore = vinculadas.escore_anomalia.notna()
    disponivel = vinculadas.estado_decisao.eq("disponivel")
    ordens = vinculadas.n_reserva.map(lambda n: limite_ordem(int(n), 5, "mais_um"))
    if (not com_escore.eq(vinculadas.estado_decisao.ne("sem_escore")).all()
            or not disponivel.eq(vinculadas.alerta.notna()).all()
            or not ordens.ge(0).eq(vinculadas.corte_estrito.notna()).all()
            or not disponivel.eq(com_escore & ordens.ge(0)).all()):
        raise ValueError("Escore, limiar e decisão inconsistentes com o suporte.")
    d = vinculadas.loc[disponivel]
    if not d.alerta.eq(d.escore_anomalia.gt(d.corte_estrito)).all() or not d.alerta.eq(d.cauda.le(.05)).all():
        raise ValueError("Decisão não reproduzível a partir de cauda e limiar.")
    if not d.cauda.ge(1 / (d.n_reserva + 1) - 1e-15).all():
        raise ValueError("A cauda ficou abaixo da resolução de sua reserva.")
    return vinculadas.drop(columns="_merge")


def matriz_diaria(vinculadas, painel):
    w = vinculadas.pivot(index=CHAVE_DIA, columns="semente", values=MEDIDAS)
    w.columns = [f"{nome}_s{semente}" for nome, semente in w.columns]
    comuns = vinculadas.loc[vinculadas.semente.eq(42), CHAVE_DIA + [
        "n_reserva", "estado_decisao", "data_max_treino_utc",
        "data_min_calibracao_utc", "data_max_calibracao_utc",
    ]]
    w = w.reset_index().merge(comuns, on=CHAVE_DIA, validate="one_to_one")
    d = w.merge(painel, on=CHAVE, how="left", validate="one_to_one", indicator=True)
    if not d["_merge"].eq("both").all():
        raise ValueError("O painel assinado não cobre todas as chaves de comparação.")
    d = d.drop(columns="_merge")
    d["desvio_relativo_taxa"] = d.taxa_por_sensor / d.mediana_taxa_15.where(d.mediana_taxa_15.gt(0)) - 1
    for s in SEMENTES:
        d[f"margem_s{s}"] = d[f"escore_anomalia_s{s}"] - d[f"corte_estrito_s{s}"]
    escores = d[[f"escore_anomalia_s{s}" for s in SEMENTES]].astype(float)
    cortes = d[[f"corte_estrito_s{s}" for s in SEMENTES]].astype(float)
    d["escore_mediano_tres"] = escores.median(axis=1)
    d["amplitude_escores"] = escores.max(axis=1) - escores.min(axis=1)
    d["amplitude_cortes"] = cortes.max(axis=1) - cortes.min(axis=1)
    decisoes = d[[f"alerta_s{s}" for s in SEMENTES]]
    candidatas = decisoes.notna().all(axis=1)
    d["n_sementes_com_alerta"] = decisoes.astype("Int8").sum(axis=1, min_count=3).astype("Int8")
    votos = d.n_sementes_com_alerta
    d["classe_estabilidade"] = np.select(
        [~candidatas, votos.eq(3).fillna(False), votos.eq(0).fillna(False)],
        ["sem_decisao", "alerta_unanime", "sem_alerta_unanime"],
        default="alerta_divergente",
    )
    d["regiao_prioritaria"] = d.regiao.isin(PRIORITARIAS)
    return d.sort_values(CHAVE_DIA, ignore_index=True)


def cruzar_par(diario, a, b):
    """Diagnóstico contrafactual para as mesmas chaves, sem alterar o detector."""
    q = diario.loc[diario.estado_decisao.eq("disponivel")]
    ea, eb = q[f"escore_anomalia_s{a}"], q[f"escore_anomalia_s{b}"]
    ca, cb = q[f"corte_estrito_s{a}"], q[f"corte_estrito_s{b}"]
    aa, bb, ab, ba = ea.gt(ca), eb.gt(cb), ea.gt(cb), eb.gt(ca)
    por_escore = ba.ne(aa) | ab.ne(bb)
    por_corte = ab.ne(aa) | ba.ne(bb)
    nativos_diferem = aa.ne(bb)
    categorias = np.select(
        [~nativos_diferem & por_escore & por_corte, ~nativos_diferem,
         por_escore & por_corte, por_escore, por_corte],
        ["compensacao", "iguais", "ambos", "somente_escore", "somente_corte"],
        default="incoerente",
    )
    if np.any(categorias == "incoerente"):
        raise ValueError("Divergência sem explicação aritmética no cruzamento.")
    return q[CHAVE_DIA + ["n_reserva"]].assign(
        semente_a=a, semente_b=b,
        escore_a=ea, escore_b=eb, corte_a=ca, corte_b=cb,
        escore_a_corte_a=aa, escore_b_corte_b=bb, escore_a_corte_b=ab, escore_b_corte_a=ba,
        classe_cruzamento=categorias,
    )


def correlacao_ranks(a, b):
    pares = pd.concat([a, b], axis=1).dropna()
    if len(pares) < 3 or pares.nunique().min() < 2:
        return np.nan
    rank = pares.rank(method="average")
    return float(rank.iloc[:, 0].corr(rank.iloc[:, 1]))


def pares_sintese(diario, por_bloco=False):
    chaves = GRUPO + (["inicio_bloco_utc"] if por_bloco else [])
    linhas = []
    for chave, g in diario.groupby(chaves, sort=True):
        for a, b in PARES:
            ea, eb = g[f"escore_anomalia_s{a}"], g[f"escore_anomalia_s{b}"]
            ids = g[[f"alerta_s{a}", f"alerta_s{b}"]].dropna().astype(bool)
            x, y = ids.iloc[:, 0], ids.iloc[:, 1]
            inter = int((x & y).sum())
            uniao = int((x | y).sum())
            linhas.append({
                **dict(zip(chaves, chave, strict=True)),
                "semente_a": a, "semente_b": b,
                "n_escores_comuns": int((ea.notna() & eb.notna()).sum()),
                "n_comum": len(ids), "spearman_bruto": correlacao_ranks(ea, eb),
                "ambos_alerta": inter, "so_a": int((x & ~y).sum()), "so_b": int((~x & y).sum()),
                "nenhum": int((~x & ~y).sum()),
                "jaccard": inter / uniao if uniao else np.nan,
                "dif_escore_abs_mediana": mediana_observada((ea-eb).abs()),
                "dif_corte_abs_mediana": mediana_observada((g[f"corte_estrito_s{a}"]-g[f"corte_estrito_s{b}"]).abs()),
            })
    return pd.DataFrame(linhas)


def verificar_referencia(pares, v02):
    ordem = [*GRUPO, "semente_a", "semente_b"]
    cols = [*ordem, "n_comum", "spearman_bruto", "ambos_alerta", "so_a", "so_b", "nenhum", "jaccard"]
    def normalizar(p):
        return p[cols].sort_values(ordem, ignore_index=True)
    pd.testing.assert_frame_equal(normalizar(pares), normalizar(v02), atol=1e-12, rtol=0, check_dtype=False)


def resumo_regional(diario, pares, blocos, cruzados):
    filas = []
    for (regiao, periodo), g in diario.groupby(GRUPO, sort=True):
        p = pares.loc[pares.regiao.eq(regiao) & pares.periodo.eq(periodo)]
        b = blocos.loc[blocos.regiao.eq(regiao) & blocos.periodo.eq(periodo)]
        c = cruzados.loc[cruzados.regiao.eq(regiao) & cruzados.periodo.eq(periodo)]
        mar = g["margem_s42"].abs()
        div = g.loc[g.classe_estabilidade.eq("alerta_divergente")]
        iqr = g.escore_mediano_tres.quantile(.75) - g.escore_mediano_tres.quantile(.25)
        amp = g.amplitude_escores.dropna()
        dif_amp = amp.median() if len(amp) else np.nan
        decisao = g.estado_decisao.eq("disponivel")
        filas.append({
            "regiao": regiao, "periodo": periodo, "escopo": "TOTAL", "regiao_prioritaria": regiao in PRIORITARIAS,
            "n_datas_previstas": len(g), "n_datas_observadas": int(g.cobertura.eq("observada").sum()),
            "n_datas_escores_tres": int(g.escore_mediano_tres.notna().sum()),
            "n_datas_decisoes_tres": int(decisao.sum()), "n_decisoes_indisponiveis_s42": int((~decisao).sum()),
            "n_sem_escore_com_corte_s42": int((g.escore_anomalia_s42.isna() & g.corte_estrito_s42.notna()).sum()),
            "n_reserva_min": int(g.n_reserva.min()), "n_reserva_max": int(g.n_reserva.max()),
            "n_reserva_decisao_min": g.loc[decisao, "n_reserva"].min(),
            "n_reserva_decisao_max": g.loc[decisao, "n_reserva"].max(),
            "n_datas_suporte_insuficiente": int(g.estado_decisao.eq("apoio_insuficiente").sum()),
            "n_datas_resolucao_insuficiente": int(g.estado_decisao.eq("resolucao_insuficiente").sum()),
            "n_blocos": int(g.inicio_bloco_utc.nunique()),
            "n_pares_bloco_spearman": int(b.spearman_bruto.notna().sum()),
            "n_pares_spearman": int(p.spearman_bruto.notna().sum()),
            "spearman_mediana": mediana_observada(p.spearman_bruto), "spearman_min": p.spearman_bruto.min(),
            "spearman_mediana_em_blocos": mediana_observada(b.spearman_bruto),
            "jaccard_mediana": mediana_observada(p.jaccard), "n_pares_jaccard": int(p.jaccard.notna().sum()),
            "n_alertas_s42": int(g.alerta_s42.sum()), "n_alertas_s711": int(g.alerta_s711.sum()),
            "n_alertas_s2027": int(g.alerta_s2027.sum()),
            "n_alertas_unanimes": int(g.classe_estabilidade.eq("alerta_unanime").sum()),
            "n_alertas_divergentes": len(div),
            "n_sem_alerta_unanime": int(g.classe_estabilidade.eq("sem_alerta_unanime").sum()),
            "amplitude_escores_mediana": dif_amp, "amplitude_escores_q95": amp.quantile(.95),
            "iqr_escore_mediano": iqr, "mediana_amplitude_sobre_iqr": dif_amp / iqr if iqr > 0 else np.nan,
            "mediana_margem_abs_s42": mediana_observada(mar),
            "mediana_margem_abs_s42_divergentes": mediana_observada(div.margem_s42.abs()),
            "n_pares_data_decididos": len(c),
            "n_pares_data_so_escore": int(c.classe_cruzamento.eq("somente_escore").sum()),
            "n_pares_data_so_corte": int(c.classe_cruzamento.eq("somente_corte").sum()),
            "n_pares_data_ambos": int(c.classe_cruzamento.eq("ambos").sum()),
            "n_pares_data_compensacao": int(c.classe_cruzamento.eq("compensacao").sum()),
        })
    return pd.DataFrame(filas)


def descrever_atributos(diario):
    valores = [
        "taxa_por_sensor", "desvio_relativo_taxa", "delta_log_dia", "dispersao_log_7",
        "prop_udp", "prop_icmp", "distancia_composicao", "hhi_tcp", "hhi_udp",
        "amplitude_escores", "amplitude_cortes",
    ]
    dados = diario[GRUPO + ["classe_estabilidade", "margem_s42", "data_utc", *valores]].copy()
    dados["margem_s42"] = dados.margem_s42.abs()
    dados["desvio_relativo_taxa"] = dados.desvio_relativo_taxa.abs()
    dados["delta_log_dia"] = dados.delta_log_dia.abs()
    medidas = dados.melt(
        id_vars=[*GRUPO, "classe_estabilidade", "data_utc"],
        value_vars=[*valores, "margem_s42"], var_name="atributo", value_name="valor",
    )
    medidas["valor"] = pd.to_numeric(medidas.valor, errors="raise")
    return medidas.groupby([*GRUPO, "classe_estabilidade", "atributo"], as_index=False).agg(
        n_datas=("data_utc", "size"), n_disponiveis=("valor", "count"), mediana=("valor", "median"),
        q25=("valor", lambda s: s.quantile(.25)), q75=("valor", lambda s: s.quantile(.75)),
    )


def gerar_graficos(pasta, diario, resumo):
    fev = resumo.loc[resumo.periodo.eq("retrospectivo")].sort_values("spearman_mediana")
    fig = Figure(figsize=(11.5, 7.4), layout="constrained")
    FigureCanvasAgg(fig)
    e1, e2 = fig.subplots(1, 2, sharey=True)
    y = np.arange(len(fev))
    cores = np.where(fev.regiao_prioritaria, "#C6542D", "#196980")
    e1.scatter(fev.spearman_mediana, y, c=cores, label="Mediana por região", s=27)
    e1.scatter(fev.spearman_min, y, c=cores, marker="|", label="Menor par", s=46)
    e1.set(yticks=y, yticklabels=fev.regiao, xlabel="Spearman dos escores brutos", title="Ranking entre sementes")
    e1.set_xlim(-.05, 1.02)
    e1.legend(frameon=False, loc="lower right", fontsize=8)
    e2.barh(y, fev.n_alertas_unanimes, color="#196980", label="3/3 alertam")
    e2.barh(y, fev.n_alertas_divergentes, left=fev.n_alertas_unanimes, color="#C6542D", label="1–2/3 alertam")
    e2.set(xlabel="Dias UTC com alerta em alguma semente", title="Decisões P5")
    e2.legend(frameon=False, loc="lower right", fontsize=8)
    for ax in (e1, e2):
        ax.grid(axis="x", color="#EDF0F3")
        ax.spines[["top", "right"]].set_visible(False)
    fig.suptitle("TOTAL · estabilidade do candidato nas 26 regiões · fevereiro de 2024", weight="bold")
    fig.savefig(pasta / "estabilidade_26_regioes.png", dpi=150, facecolor="white")

    fig = Figure(figsize=(11.5, 8.0), layout="constrained")
    FigureCanvasAgg(fig)
    axes = fig.subplots(len(PRIORITARIAS), 1, sharex=True)
    for regiao, ax in zip(PRIORITARIAS, axes, strict=True):
        g = diario.loc[diario.regiao.eq(regiao) & diario.periodo.eq("retrospectivo")]
        datas = pd.to_datetime(g.data_utc)
        for s, cor in zip(SEMENTES, ["#196980", "#C6542D", "#57723B"], strict=True):
            ax.plot(datas, g[f"margem_s{s}"], marker=".", markersize=2, lw=1, color=cor, label=f"Semente {s}")
        ax.axhline(0, color="#283640", lw=.9, linestyle="--")
        ax.axvline(pd.Timestamp("2024-02-15"), color="#CCD4D7", lw=.8)
        ax.axvline(pd.Timestamp("2024-02-29"), color="#CCD4D7", lw=.8)
        ax.set_title(regiao, loc="left", fontsize=9, weight="bold")
        ax.spines[["top", "right"]].set_visible(False)
        ax.grid(axis="y", color="#EDF0F3")
    axes[0].legend(frameon=False, ncol=3, loc="upper right", fontsize=8)
    axes[-1].set_xlabel("Dia UTC de fevereiro de 2024")
    fig.supylabel("Escore bruto − limiar de cada semente")
    fig.suptitle("Regiões prioritárias · margem positiva indica alerta P5", weight="bold")
    fig.savefig(pasta / "margens_regioes_prioritarias.png", dpi=150, facecolor="white")


def publicar(destino):
    r, cortes, v02, painel, fontes = carregar()
    vinculadas = verificar_entradas(r, cortes)
    dia = matriz_diaria(vinculadas, painel)
    pares = pares_sintese(dia)
    verificar_referencia(pares, v02)
    b = pares_sintese(dia, por_bloco=True)
    c = pd.concat([cruzar_par(dia, a, b_) for a, b_ in PARES], ignore_index=True)
    resumo = resumo_regional(dia, pares, b, c)
    if len(dia) != 2366 or dia.regiao.nunique() != 26 or len(resumo) != 52:
        raise ValueError("O universo precisa ter 26 regiões e 91 dias UTC por região.")
    fev = resumo.loc[resumo.periodo.eq("retrospectivo")]
    nomes = [
        "resumo_regional.csv", "pares.csv", "pares_por_bloco.csv", "dia_tres_sementes.csv",
        "casos_divergentes.csv", "cruzamento_escore_corte.csv", "atributos_por_consenso.csv", "coortes.csv",
    ]
    tabelas = [
        resumo, pares, b, dia, dia.loc[dia.classe_estabilidade.eq("alerta_divergente")],
        c, descrever_atributos(dia), cortes,
    ]
    destino.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix="estabilidade_", dir=destino.parent) as temp:
        novo = Path(temp) / "publicacao"
        novo.mkdir()
        for nome, tabela in zip(nomes, tabelas, strict=True):
            tabela.to_csv(novo / nome, index=False, encoding="utf-8", lineterminator="\n")
        gerar_graficos(novo, dia, resumo)
        meta = {
            "versao": "investigacao_if.v03.estabilidade",
            "escopo": "TOTAL", "candidato": "abc28_regional_mais_um", "sementes": list(SEMENTES),
            "n_regioes": int(resumo.regiao.nunique()), "n_ajustes_novos": 0,
            "n_chaves_regiao_dia": len(dia), "n_chaves_dia_semente": len(vinculadas),
            "n_decisoes_reproduzidas": int(vinculadas.alerta.notna().sum()),
            "n_dias_semente_com_corte_sem_escore": int((vinculadas.corte_estrito.notna() & vinculadas.escore_anomalia.isna()).sum()),
            "n_pares_conferidos_v02": len(pares), "n_blocos_com_coortes_identicas": int(cortes.inicio_bloco_utc.nunique()),
            "n_janelas_retrospectivas": 3, "ultimo_bloco_retro_dias": 1,
            "regioes_prioritarias": list(PRIORITARIAS),
            "retrospectivo": {
                "n_datas_por_regiao": 29, "n_alertas_por_semente": {str(s): int(fev[f"n_alertas_s{s}"].sum()) for s in SEMENTES},
                "n_regioes_spearman": int(fev.spearman_mediana.notna().sum()),
                "n_regioes_jaccard": int(fev.jaccard_mediana.notna().sum()),
                "spearman_mediana_regioes": float(fev.spearman_mediana.median()),
                "n_alertas_unanimes": int(fev.n_alertas_unanimes.sum()),
                "n_alertas_divergentes": int(fev.n_alertas_divergentes.sum()),
                "n_regioes_sem_alertas_tres_sementes": int((fev.n_alertas_unanimes + fev.n_alertas_divergentes).eq(0).sum()),
            },
            "interpretacao": {
                "pareamento": "Mesmas chaves e SHA de treino/reserva nas três sementes. A dependência temporal continua.",
                "escores": "Spearman usa postos com empates médios e exige três escores comuns e variação em ambos os vetores. O resumo por bloco separa as florestas do calendário.",
                "decisoes": "Jaccard fica ausente quando a união dos alertas está vazia. Cobertura, escore disponível e decisão disponível são diferentes.",
                "cruzamento": "Para cada par de sementes, comparam-se as duas decisões nativas e as duas combinações cruzadas usando escore > corte. Somente escore ou somente corte indica mudança isolada em algum dos dois níveis da outra variável. Compensação indica diagonais iguais com mudança em combinações cruzadas. Diagnóstico aritmético sem recalibração ou decisão operacional.",
                "magnitude": "Amplitude é máximo menos mínimo entre sementes na mesma chave. IQR usa a distribuição temporal da mediana dos três escores da região. Comparação exploratória entre escores na mesma orientação.",
                "atributos": "Desvio relativo de taxa, diferença diária log e margem nos estratos são absolutos. HHI e proporções mantêm sua escala original. Estratos condicionados pela decisão e sem interpretação causal.",
                "alcance": "Fevereiro é retrospectivo, com 29 dias correlacionados, dois blocos de 14 dias e um de um dia. Consistência entre sementes não mede acerto em anomalias reais.",
            },
            "fontes_sha256": fontes,
            "codigo_sha256": assinatura(Path(__file__)),
            "saidas_sha256": {p.name: assinatura(p) for p in sorted(novo.iterdir())},
        }
        (novo / "resumo.json").write_text(json.dumps(meta, indent=2, ensure_ascii=False, allow_nan=False) + "\n", encoding="utf-8")
        novo.rename(destino)
    return meta


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--saida", type=Path, default=SAIDA)
    args = p.parse_args()
    destino = args.saida.resolve()
    if not destino.is_relative_to(PASTA_V03) or destino == PASTA_V03:
        raise ValueError("Use uma subpasta nova de outputs/investigacao_if_v03.")
    if destino.exists():
        m = json_ler(destino / "resumo.json")
        aferir_arquivo(Path(__file__), m["codigo_sha256"])
        for k, v in m["fontes_sha256"].items():
            aferir_arquivo(RAIZ / k, v)
        for k, v in m["saidas_sha256"].items():
            aferir_arquivo(destino / k, v)
    else:
        m = publicar(destino)
    print(json.dumps({"saida": str(destino), **m["retrospectivo"]}, ensure_ascii=False))


if __name__ == "__main__":
    main()

