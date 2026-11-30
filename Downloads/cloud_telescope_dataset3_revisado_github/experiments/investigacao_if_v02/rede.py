"""Paired contrasts, regional diagnostics, and bounded AB seed sensitivity."""
from __future__ import annotations

import argparse
import json
from itertools import combinations
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter

import numpy as np
import pandas as pd
from matplotlib.backends.backend_agg import FigureCanvasAgg
from matplotlib.figure import Figure
from threadpoolctl import threadpool_limits

from cloud_telescope.deteccao.atributos import CHAVE, selecionar_colunas
from cloud_telescope.deteccao.modelagem import pontuar_configuracao
from cloud_telescope.deteccao.treinar import assinatura, conferir_cortes, configuracoes, construir_blocos
from cloud_telescope.deteccao.validacao import intervalo_media_blocos
from experiments.validacao_if_v01.dados import Insumos, RAIZ, aferir_arquivo, json_ler
from experiments.validacao_if_v01.metricas import medidas_concordancia

PASTA = Path(__file__).resolve().parent
SAIDA = RAIZ / "outputs/investigacao_if_v02"
FASES = ("piloto", "sentinelas", "replicacao")
REGIOES = 26
JANELA_PRINCIPAL = 7
NOMES = {
    "referencia": "ABC compartilhado",
    "intensidade_dinamica": "AB compartilhado",
    "local": "ABC regional",
    "compartilhado_calibracao_regional": "ABC compartilhado, reserva regional",
}
CORES = dict(zip(NOMES, ["#174461", "#d47640", "#408478", "#826ba2"], strict=True))
CHAVE_CASO = [
    "regiao", "escopo", "periodo", "limiar", "caso_id", "inicio_utc", "tipo", "quantil_magnitude",
]


def escrever_csv(pasta, nome, tabela):
    tabela.to_csv(pasta / (nome + ".csv"), index=False, lineterminator="\n", encoding="utf-8")


def ler_assinados(origem, fases, nome, colunas=None):
    entradas = {}
    lotes = []
    identidade = json_ler(origem / "pre_registro.json")["identidade"]
    for fase in fases:
        manifesto = json_ler(origem / fase / "manifesto.json")
        if manifesto["identidade"] != identidade:
            raise ValueError(f"Lote incompatível com o pré-registro: {fase}")
        arquivo = origem / fase / nome
        digest = manifesto["sha256"][nome]
        aferir_arquivo(arquivo, digest)
        lotes.append(pd.read_csv(arquivo, low_memory=False, usecols=colunas))
        entradas[arquivo.relative_to(RAIZ).as_posix()] = digest
    return pd.concat(lotes, ignore_index=True), entradas


def parear(casos, modos):
    ok = casos.caso_completo & casos.alvo_direto & casos.configuracao_id.isin(modos)
    q = casos.loc[ok, [*CHAVE_CASO, "configuracao_id", "alerta_original", "alerta_injetado"]]
    if q.duplicated([*CHAVE_CASO, "configuracao_id"]).any():
        raise ValueError("Intervenções repetidas na mesma configuração.")
    if q[["alerta_original", "alerta_injetado"]].isna().any().any():
        raise ValueError("Um caso completo tem desfecho ausente.")
    wide = q.pivot(index=CHAVE_CASO, columns="configuracao_id", values=["alerta_original", "alerta_injetado"])
    cols = pd.MultiIndex.from_product([["alerta_original", "alerta_injetado"], modos])
    wide = wide.reindex(columns=cols).dropna()
    wide.columns = [f"{out}__{m}" for out, m in cols]
    wide = wide.astype("int8").reset_index()
    for m in modos:
        wide["ganho__"+m] = wide["alerta_injetado__"+m] - wide["alerta_original__"+m]
    return wide


def comp_sintetica(wide, modos, cfg):
    blocos = cfg["bootstrap_blocos_dias"]
    replicas = cfg["bootstrap_replicas"]
    estratos = []
    contr = []
    grupos = [("todos", ["escopo", "periodo", "limiar"]),
              ("por_tipo", ["escopo", "periodo", "limiar", "tipo"]),
              ("tipo_e_quantil", ["escopo", "periodo", "limiar", "tipo", "quantil_magnitude"])]
    for rotulo, chaves in grupos:
        for chave, g in wide.groupby(chaves, sort=True):
            n = len(g)
            dias = g.inicio_utc
            dat = dict(zip(chaves, chave, strict=True), estrato=rotulo, n_casos=n, n_datas_inicio=dias.nunique())
            for modo in modos:
                gan = g["ganho__"+modo]
                media = gan.groupby(dias).mean().mean()
                for bloco in blocos:
                    li, ls, nb = intervalo_media_blocos(dias, gan, bloco, replicas, cfg["semente_original"])
                    estratos.append(dict(
                        dat, configuracao_id=modo, janela_bootstrap_dias=bloco, blocos_disjuntos=nb,
                        n_injetados=g["alerta_injetado__"+modo].sum(),
                        n_originais=g["alerta_original__"+modo].sum(),
                        ganho_por_caso=gan.mean(), ganho_por_data=media, ic95_inf=li, ic95_sup=ls,
                    ))
            if rotulo == "tipo_e_quantil":
                continue
            for a, b in combinations(modos, 2):
                dif = g["ganho__"+a] - g["ganho__"+b]
                for bloco in blocos:
                    li, ls, nb = intervalo_media_blocos(dias, dif, bloco, replicas, cfg["semente_original"])
                    contr.append(dict(dat, a=a, b=b, medida="ganho_a_menos_ganho_b", janela_bootstrap_dias=bloco,
                                      blocos_disjuntos=nb, diferenca_por_caso=dif.mean(),
                                      diferenca_por_data=dif.groupby(dias).mean().mean(), ic95_inf=li, ic95_sup=ls))
    return pd.DataFrame(estratos), pd.DataFrame(contr)


def verificar_pontuacoes(s):
    if s.duplicated(["configuracao_id", *CHAVE]).any():
        raise ValueError("Escores duplicados entre os lotes históricos.")
    cob = s.cobertura.eq("observada")
    if not s.loc[~cob, ["sensores", "pacotes", "escore_anomalia", "probabilidade_cauda"]].isna().all().all():
        raise ValueError("O dia sem captura recebeu exposição, pacotes ou escore.")
    if not s.loc[cob, "sensores"].gt(0).all() or not s.loc[cob, "pacotes"].ge(0).all():
        raise ValueError("Contagens observadas inválidas.")
    disp = s.estado.eq("disponivel")
    if not s.escore_anomalia.notna().eq(disp).all() or not s.probabilidade_cauda.notna().eq(disp).all():
        raise ValueError("Escore ou cauda inconsistentes com o estado.")
    if not s.sinalizado_p05.notna().eq(disp).all() or not s.loc[disp, "sinalizado_p05"].astype(bool).eq(
        s.loc[disp, "probabilidade_cauda"].le(.05)
    ).all():
        raise ValueError("O alerta P5 diverge da cauda publicada.")


def mediana_observada(serie):
    validos = serie.dropna()
    return validos.median() if not validos.empty else np.nan


def resumir_naturais(scores, painel, cfg):
    atributos = painel[[*CHAVE, "log_taxa", "desvio_log15", "distancia_composicao",
                        "prop_tcp", "prop_udp", "prop_icmp", "hhi_udp"]].copy()
    atributos["data_utc"] = atributos.data_utc.dt.strftime("%Y-%m-%d")
    q = scores.merge(atributos, on=CHAVE, how="left", validate="many_to_one", indicator=True)
    if not q["_merge"].eq("both").all():
        raise ValueError("Faltam atributos para uma chave de pontuação.")
    linhas = []
    for escopo, g in q.groupby("escopo", sort=True):
        exigidos = set(g.configuracao_id.unique())
        disp = g.loc[g.estado.eq("disponivel")]
        m = disp.groupby(CHAVE).configuracao_id.nunique().eq(len(exigidos)).rename("coorte_comum")
        g = g.join(m, on=CHAVE)
        g["coorte_comum"] = g.coorte_comum.eq(True)
        for chave, r in g.groupby(["regiao", "periodo", "configuracao_id"], sort=True):
            aptos = r.loc[r.estado.eq("disponivel")]
            escore = aptos.escore_anomalia
            for al in cfg["limiares"]:
                alertas = aptos.loc[aptos.probabilidade_cauda.le(al)]
                comum = aptos.loc[aptos.coorte_comum]
                linhas.append({
                    **dict(zip(["regiao", "periodo", "configuracao_id"], chave, strict=True)),
                    "escopo": escopo, "limiar": al,
                    "n_previstas": len(r), "n_pontuadas": len(aptos), "n_coorte_comum": len(comum),
                    "n_ausentes_captura": int(r.cobertura.eq("sem_registro").sum()),
                    "n_sem_escore_com_captura": int(len(r) - len(aptos) - r.cobertura.eq("sem_registro").sum()),
                    "n_alertas": len(alertas), "n_alertas_comum": int(comum.probabilidade_cauda.le(al).sum()),
                    "sensor_dias_observados": r.sensores.sum(min_count=1),
                    "sensores_mediana": r.sensores.median(),
                    "escore_q25": escore.quantile(.25), "escore_mediano": mediana_observada(escore),
                    "escore_q75": escore.quantile(.75), "cauda_minima": aptos.probabilidade_cauda.min(),
                    "log_taxa_mediana": mediana_observada(r.log_taxa),
                    "prop_tcp_mediana": mediana_observada(r.prop_tcp), "prop_udp_mediana": mediana_observada(r.prop_udp),
                    "prop_icmp_mediana": mediana_observada(r.prop_icmp), "hhi_udp_mediano": mediana_observada(r.hhi_udp),
                    "n_alertas_acima_historico": int(alertas.desvio_log15.gt(0).sum()),
                    "n_alertas_abaixo_historico": int(alertas.desvio_log15.lt(0).sum()),
                    "alerta_desvio_log_abs_mediana": mediana_observada(alertas.desvio_log15.abs()),
                    "alerta_distancia_composicao_mediana": mediana_observada(alertas.distancia_composicao),
                    "alerta_hhi_udp_mediano": mediana_observada(alertas.hhi_udp),
                })
    return pd.DataFrame(linhas), q.drop(columns="_merge")


def estabilidade_ab(prev, insumos, cfg):
    campos = selecionar_colunas("AB", "TOTAL")
    historica = {m["id"]: m for m in configuracoes(insumos.cfg)}["intensidade_dinamica"]
    blocos = construir_blocos(insumos.cfg)
    painel = insumos.painel.loc[insumos.painel.escopo.eq("TOTAL")]
    base = prev.loc[prev.configuracao_id.eq("intensidade_dinamica") & prev.escopo.eq("TOTAL")]
    a = []
    escores = [base]
    t = perf_counter()
    with threadpool_limits(limits=1):
        for semente in cfg["sementes_ab"]:
            config = {**historica, "semente": semente, "id": f"ab_v02_{semente}"}
            s, cortes, _ = pontuar_configuracao(painel, campos, config, blocos)
            verificar_pontuacoes(s)
            if set(map(tuple, s[CHAVE].to_numpy())) != set(map(tuple, base[CHAVE].to_numpy())):
                raise ValueError("Comparação de sementes AB em grades diferentes.")
            escores.append(s)
            a.append(conferir_cortes(cortes))
    combinado = pd.concat(escores, ignore_index=True)
    linhas = []
    for (reg, periodo), g in combinado.groupby(["regiao", "periodo"], sort=True):
        for a1, a2 in combinations(combinado.configuracao_id.unique(), 2):
            campos_par = ["data_utc", "escore_anomalia", "probabilidade_cauda"]
            l = g.loc[g.configuracao_id.eq(a1), campos_par]
            r = g.loc[g.configuracao_id.eq(a2), campos_par]
            q = l.merge(r, on="data_utc", suffixes=("_a", "_b"), validate="one_to_one").dropna()
            linha = {"regiao": reg, "periodo": periodo, "a": a1, "b": a2, "n_em_comum": len(q),
                     "spearman_bruto": q.escore_anomalia_a.rank().corr(q.escore_anomalia_b.rank()) if len(q) >= 3 else np.nan}
            for p in cfg["limiares"]:
                linhas.append(dict(linha, limiar=p, **medidas_concordancia(
                    q.probabilidade_cauda_a.le(p), q.probabilidade_cauda_b.le(p),
                )))
    return pd.DataFrame(linhas), pd.concat(a, ignore_index=True), pd.concat(escores[1:], ignore_index=True), perf_counter() - t


def ilustrar(pasta, regioes, sint):
    f = Figure(figsize=(11.8, 7.3), layout="constrained")
    FigureCanvasAgg(f)
    ax = f.subplots()
    g = regioes.loc[regioes.escopo.eq("TOTAL") & regioes.periodo.eq("retrospectivo") & regioes.limiar.eq(.05)]
    m = g.pivot(index="regiao", columns="configuracao_id", values="n_alertas")
    m = m.sort_values(["referencia", "compartilhado_calibracao_regional", "local"], ascending=True)
    pos = np.arange(len(m))
    for i, c in enumerate(NOMES):
        ax.scatter(m[c], pos + (i-1.5)*.14, label=NOMES[c], color=CORES[c], s=23)
    ax.set_yticks(pos, m.index, fontsize=8.5)
    ax.set_xlabel("Alertas em dias UTC com escore · TOTAL · fevereiro de 2024")
    ax.set_title("Distribuição de alertas a 5% nominal por região e configuração")
    ax.set_xticks(range(0, int(m.max().max())+1, 2))
    ax.grid(axis="x", alpha=.22)
    ax.legend(frameon=False, loc="lower right")
    f.savefig(pasta / "alertas_regionais.png", dpi=155, facecolor="white")

    f = Figure(figsize=(9.2, 5.6), layout="constrained")
    FigureCanvasAgg(f)
    ax = f.subplots()
    a = sint.loc[sint.estrato.eq("todos") & sint.escopo.eq("TOTAL") & sint.periodo.eq("retrospectivo")
                 & sint.limiar.eq(.05) & sint.janela_bootstrap_dias.eq(JANELA_PRINCIPAL)]
    for r in a.itertuples():
        cor = CORES[r.configuracao_id]
        x = 100 * r.n_originais / r.n_casos
        y = 100 * r.ganho_por_data
        ax.plot([x, x], [100*r.ic95_inf, 100*r.ic95_sup], color=cor, lw=2)
        ax.scatter(x, y, color=cor, label=NOMES[r.configuracao_id], s=46, zorder=3)
    ax.set_xlabel("Trechos originais sinalizados (%) · casos pareados em comum")
    ax.set_ylabel("Ganho sob intervenção por data (p.p.) · IC95%")
    ax.axhline(0, ls="--", color="#596663", lw=.9)
    ax.legend(frameon=False)
    ax.set_title("Troca entre ganho sintético e carga de alertas · 26 regiões, TOTAL")
    f.savefig(pasta / "ganho_e_carga.png", dpi=155, facecolor="white")


def executar(pasta):
    cfg = json_ler(PASTA / "config.json")
    origem = RAIZ / cfg["origem"]
    base = json_ler(RAIZ / "config/marco_02/fase_22.json")
    insumos = Insumos({"config_historica": "config/marco_02/fase_22.json"})
    modos = cfg["configuracoes"]
    casos, fonte1 = ler_assinados(origem, FASES, "casos_pareados.csv", [
        *CHAVE_CASO, "configuracao_id", "caso_completo", "alvo_direto", "alerta_original", "alerta_injetado",
    ])
    pont, fonte2 = ler_assinados(origem, FASES, "pontuacoes.csv", [
        *CHAVE, "periodo", "cobertura", "sensores", "pacotes", "estado", "configuracao_id", "modelo_id",
        "escore_anomalia", "probabilidade_cauda", "sinalizado_p05", "anomalia_nb2", "inicio_bloco_utc",
    ])
    cortes, fonte3 = ler_assinados(origem, FASES, "cortes_temporais.csv", [
        "configuracao_id", "modelo_id", "escopo", "periodo", "estado_ajuste", "data_max_treino_utc", "data_min_calibracao_utc",
        "data_max_calibracao_utc", "inicio_bloco_utc", "gap_dias", "n_treino", "n_calibracao", "n_estimators",
    ])
    oficiais = pont.loc[pont.configuracao_id.isin(modos) & pont.escopo.isin(cfg["escopos"])]
    verificar_pontuacoes(oficiais)
    if oficiais.regiao.nunique() != REGIOES:
        raise ValueError("Faltam regiões na publicação histórica.")
    cortes = cortes.loc[cortes.configuracao_id.isin(modos) & cortes.escopo.isin(cfg["escopos"])]
    cortes = conferir_cortes(cortes).drop_duplicates("modelo_id")
    amplo = parear(casos.loc[casos.escopo.eq("TOTAL")], modos)
    sint, contrastes = comp_sintetica(amplo, modos, cfg)
    reg, dados = resumir_naturais(oficiais, insumos.painel, cfg)
    # Coerência exata entre coortes naturais e grade cronológica esperada.
    dias = sum((pd.Timestamp(r["fim_utc"])-pd.Timestamp(r["inicio_utc"])).days+1 for r in base["periodos"])
    if not oficiais.groupby(["configuracao_id", "escopo", "regiao"]).size().eq(dias).all():
        raise ValueError("Uma configuração não preserva a grade região–escopo–dia prevista.")
    est_ab, novos_cortes, novos_escores, duracao = estabilidade_ab(oficiais, insumos, cfg)
    estatistica, fonte4 = ler_assinados(origem, ("rede",), "estabilidade_rede.csv")
    estatistica = estatistica.loc[estatistica.escopo.eq("TOTAL")]
    est_h = estatistica.loc[estatistica.limiar.eq(.05)].groupby(["regiao", "periodo", "estrategia"], as_index=False).agg(
        spearman_mediano=("spearman_bruto", "median"), jaccard_mediano=("jaccard", "median"), pares=("n_comum", "size"),
    )
    est_f = est_ab.loc[est_ab.limiar.eq(.05)].groupby(["regiao", "periodo"], as_index=False).agg(
        spearman_mediano=("spearman_bruto", "median"), jaccard_mediano=("jaccard", "median"), pares=("n_comum", "size"),
    ).assign(estrategia="AB_compartilhado")
    est_h.estrategia = est_h.estrategia.replace({"compartilhado":"ABC_compartilhado", "regional":"ABC_regional"})
    audit = cortes.loc[cortes.escopo.eq("TOTAL")].groupby(["configuracao_id", "estado_ajuste"], as_index=False).agg(
        n_registros_modelo=("modelo_id", "size"), n_min_treino=("n_treino","min"),
        n_max_treino=("n_treino","max"), n_min_calibracao=("n_calibracao","min"), n_max_calibracao=("n_calibracao","max"),
    )
    audit["cria_floresta"] = audit.configuracao_id.ne("compartilhado_calibracao_regional")
    osaka = dados.loc[dados.escopo.eq("TOTAL") & dados.regiao.eq("ap-northeast-3") & dados.periodo.eq("retrospectivo")]
    for nome, quadro in {
        "comparacao_regional": reg, "sinteticos_mesma_coorte": sint, "contrastes_pareados_modelos": contrastes,
        "estabilidade_sementes_ab": est_ab, "estabilidade_regional": pd.concat([est_h, est_f], ignore_index=True),
        "cortes_ab_sementes": novos_cortes, "escores_ab_sementes": novos_escores,
        "custo_estrutural_total": audit, "contexto_osaka_total_fevereiro": osaka,
    }.items():
        escrever_csv(pasta, nome, quadro)
    ilustrar(pasta, reg, sint)
    resumo = {
        "versao": cfg["versao"], "regioes": int(reg.regiao.nunique()),
        "n_cortes_historicos_auditados": len(cortes), "n_cortes_violados": 0,
        "ajustes_ab_sementes_novos": len(novos_cortes), "segundos_estabilidade_ab": duracao,
        "n_pares_sinteticos_total_em_comum": len(amplo),
        "gradiente_sintetico": "Média da diferença de decisões por data UTC. Controle original sem rótulo.",
        "coortes": {"calibracao_e_arvores": "v01", "AB_estabilidade": "16 ajustes focais com novos seeds, sem escolher hiperparâmetro"},
        "fonte_sha256": {**fonte1, **fonte2, **fonte3, **fonte4, **insumos.assinaturas},
        "config_sha256": assinatura(PASTA / "config.json"), "codigo_sha256": assinatura(Path(__file__)),
        "artefatos_sha256": {p.name: assinatura(p) for p in sorted(pasta.iterdir()) if p.is_file()},
    }
    (pasta / "manifesto.json").write_text(json.dumps(resumo, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--saida", type=Path, default=SAIDA)
    args = p.parse_args()
    raiz = args.saida.resolve()
    if not raiz.is_relative_to(RAIZ / "outputs") or raiz.name not in {"investigacao_if_v02", "investigacao_if_v02_replica"}:
        raise ValueError("Use uma saída v02 versionada em outputs.")
    raiz.mkdir(parents=True, exist_ok=True)
    destino = raiz / "rede"
    if destino.exists():
        existente = json_ler(destino / "manifesto.json")
        aferir_arquivo(Path(__file__), existente["codigo_sha256"])
        aferir_arquivo(PASTA / "config.json", existente["config_sha256"])
        for n, h in existente["artefatos_sha256"].items():
            aferir_arquivo(destino / n, h)
        for n, h in existente["fonte_sha256"].items():
            aferir_arquivo(RAIZ / n, h)
    else:
        with TemporaryDirectory(prefix="comp_rede_", dir=raiz) as temp:
            p = Path(temp) / "rede"
            p.mkdir()
            executar(p)
            p.rename(destino)
    print(destino)


if __name__ == "__main__":
    main()

