"""Gráficos e revisão descritiva de dias naturais do piloto de IF."""
from __future__ import annotations

from pathlib import Path

import matplotlib.dates as mdates
from matplotlib.backends.backend_agg import FigureCanvasAgg
from matplotlib.figure import Figure
from matplotlib.lines import Line2D
import numpy as np
import pandas as pd

from cloud_telescope.deteccao.atributos import CHAVE

ESCOPOS = ("TOTAL", "TCP", "UDP", "ICMP")
ATRIBUTOS = (
    "sensores", "pacotes", "taxa_por_sensor", "log_taxa", "mediana_log15",
    "desvio_log15", "delta_log_dia", "dispersao_log_7", "prop_tcp", "prop_udp",
    "prop_icmp", "hhi_tcp", "hhi_udp", "participacao_escopo", "distancia_composicao",
)
ESCORE = (
    "modelo_id", "periodo", "inicio_bloco_utc", "estado", "escore_anomalia",
    "probabilidade_cauda", "sinalizado_p05", "anomalia_nb2", "anomalia_simples",
    "residuo_pearson_nb2", "pi90_nb_lo", "pi90_nb_hi",
)
REFERENCIAS = (("anomalia_nb2", "NB2"), ("anomalia_simples", "Histórica robusta"))
CLASSES = ("ambos", "somente_IF", "somente_referencia", "IF_sem_referencia_disponivel")
CORES = {"serie": "#174461", "hist": "#6d818c", "if": "#a84525", "ref": "#04796d"}


def _booleano(s):
    return s.astype("string").str.lower().map({"true": True, "false": False}).astype("boolean")


def _datas(s):
    return pd.to_datetime(s, utc=True, errors="raise").dt.tz_localize(None)


def _quadro(painel, scores, piloto):
    filtro = painel.regiao.eq(piloto) & painel.escopo.isin(ESCOPOS)
    series = painel.loc[filtro, [*CHAVE, "cobertura", *[c for c in ATRIBUTOS if c in painel]]].copy()
    filtro = scores.regiao.eq(piloto) & scores.configuracao_id.eq("referencia")
    operacionais = scores.loc[filtro, [*CHAVE, *[c for c in ESCORE if c in scores]]].copy()
    for tabela in (series, operacionais):
        tabela["data_utc"] = _datas(tabela.data_utc)
    q = series.merge(operacionais, on=CHAVE, how="left", validate="one_to_one")
    for coluna in ("sinalizado_p05", *(nome for nome, _ in REFERENCIAS)):
        q[coluna] = _booleano(q[coluna]) if coluna in q else pd.array([pd.NA] * len(q), dtype="boolean")
    return q.sort_values(["escopo", "data_utc"], ignore_index=True)


def _selecionar(quadro, campos):
    casos, trilhas = [], []
    for escopo, g in quadro.groupby("escopo", sort=False):
        elegiveis = g.loc[g.sinalizado_p05.notna() & g.cobertura.eq("observada")].copy()
        if elegiveis.empty:
            continue
        nome_ref, rotulo_ref = next(
            ((c, r) for c, r in REFERENCIAS if elegiveis[c].notna().any()), REFERENCIAS[0],
        )
        ifv, ref = elegiveis.sinalizado_p05, elegiveis[nome_ref]
        elegiveis["classe"] = np.select(
            [(ifv & ref).fillna(False).to_numpy(bool), (ifv & ~ref).fillna(False).to_numpy(bool),
             (~ifv & ref).fillna(False).to_numpy(bool), (ifv & ref.isna()).to_numpy(bool)],
            CLASSES,
            default="sem_alerta_nos_dois",
        )
        controles = elegiveis.loc[(~ifv & ~ref).fillna(False)]
        for classe in CLASSES:
            candidatos = elegiveis.loc[elegiveis.classe.eq(classe)]
            if candidatos.empty:
                continue
            caso = candidatos.iloc[0]
            dia = caso.data_utc
            id_caso = f"{escopo.lower()}-{dia:%Y%m%d}-{classe}"
            elegiveis_controle = controles.loc[controles.periodo.eq(caso.periodo)]
            controle = None
            if not elegiveis_controle.empty:
                ordenados = elegiveis_controle.assign(
                    dia_semana_distinto=elegiveis_controle.data_utc.dt.dayofweek.ne(dia.dayofweek),
                    diferenca_sensores=(elegiveis_controle.sensores - caso.sensores).abs(),
                    distancia_dias=(elegiveis_controle.data_utc - dia).abs().dt.days,
                ).sort_values(["dia_semana_distinto", "diferenca_sensores", "distancia_dias", "data_utc"])
                controle = ordenados.iloc[0]
            registro = caso[campos].to_dict()
            registro.update(caso_id=id_caso, grupo_decisao=classe, referencia_comparada=rotulo_ref,
                            data_controle_utc=pd.NaT if controle is None else controle.data_utc,
                            rotulo_independente="")
            casos.append(registro)

            alvos = [(dia, "observacao")]
            if controle is not None:
                alvos.append((controle.data_utc, "controle_descritivo"))
            for alvo, papel in alvos:
                trecho = g.loc[g.data_utc.between(alvo - pd.Timedelta(days=7), alvo + pd.Timedelta(days=7)), campos]
                trilhas.append(trecho.assign(
                    caso_id=id_caso, papel=papel, data_central_utc=alvo,
                    dia_relativo=(trecho.data_utc - alvo).dt.days,
                ))
    cols = ["caso_id", "grupo_decisao", "referencia_comparada", "data_controle_utc", "rotulo_independente", *campos]
    contexto_cols = ["caso_id", "papel", "data_central_utc", "dia_relativo", *campos]
    contexto = (pd.concat(trilhas, ignore_index=True)[contexto_cols] if trilhas else pd.DataFrame(columns=contexto_cols))
    return pd.DataFrame(casos, columns=cols), contexto


def _salvar(fig, path, **kwargs):
    FigureCanvasAgg(fig)
    fig.savefig(path, dpi=155, facecolor="white", **kwargs)


def _series_grafico(q, path, piloto):
    fig = Figure(figsize=(11.7, 8), layout="constrained")
    axs = fig.subplots(len(ESCOPOS), 1, sharex=True)
    marcador = {
        "sinalizado_p05": ("^", CORES["if"], "Isolation Forest (≤ 5% nominal)"),
        "anomalia_nb2": ("x", CORES["ref"], "NB2"),
        "anomalia_simples": ("x", CORES["ref"], "Histórica robusta"),
    }
    ref_col, _ = next(((c, r) for c, r in REFERENCIAS if q[c].notna().any()), REFERENCIAS[0])
    legendas = [
        Line2D([], [], color=CORES["serie"], lw=1.4, label="Taxa diária em log(1 + x)"),
        Line2D([], [], color=CORES["hist"], ls="--", label="Mediana dos 15 dias anteriores"),
        Line2D([], [], color="#9aa3a6", marker="|", ls="", label="Sem captura"),
    ]
    for col in ("sinalizado_p05", ref_col):
        if q[col].notna().any():
            mk, cor, label = marcador[col]
            legendas.append(Line2D([], [], color=cor, marker=mk, ls="", label=label))
    for ax, escopo in zip(axs, ESCOPOS, strict=True):
        trecho = q.loc[q.escopo.eq(escopo)]
        if trecho.empty:
            ax.text(.5, .5, "Escopo indisponível", ha="center", va="center", transform=ax.transAxes)
        else:
            observado = trecho.cobertura.eq("observada")
            ax.plot(trecho.data_utc, trecho.log_taxa.where(observado), color=CORES["serie"], lw=1.25)
            ax.plot(trecho.data_utc, trecho.mediana_log15.where(observado), color=CORES["hist"], lw=.95, ls="--")
            ax.vlines(trecho.loc[~observado, "data_utc"], .015, .06, color="#9aa3a6", lw=1,
                      transform=ax.get_xaxis_transform())
            for col in (ref_col, "sinalizado_p05"):
                pts = trecho.loc[trecho[col].fillna(False) & observado]
                mk, cor, _ = marcador[col]
                ax.scatter(pts.data_utc, pts.log_taxa, s=29, marker=mk, color=cor, linewidths=1.15, zorder=4)
        ax.set_ylabel(escopo, color=CORES["serie"], weight="bold", labelpad=10)
        ax.grid(axis="y", color="#dfe6e8", lw=.55)
        ax.spines[["top", "right"]].set_visible(False)
    axs[-1].xaxis.set_major_locator(mdates.WeekdayLocator(interval=3))
    axs[-1].xaxis.set_major_formatter(mdates.DateFormatter("%d/%m"))
    axs[-1].set_xlabel("Data UTC · captura ausente interrompe a série")
    axs[0].legend(handles=legendas, loc="lower left", bbox_to_anchor=(0, 1.01), ncol=3,
                  frameon=False, fontsize=8.5)
    fig.suptitle(f"{piloto} · taxa de pacotes por sensor identificado", fontsize=16, weight="bold")
    _salvar(fig, path)


def _composicao_grafico(q, path, piloto):
    total = q.loc[q.escopo.eq("TOTAL") & q.sinalizado_p05.notna()].copy()
    if total.empty or "distancia_composicao" not in total or not total.distancia_composicao.notna().any():
        return False
    nome, ref = next(((c, r) for c, r in REFERENCIAS if total[c].notna().any()), REFERENCIAS[0])
    fig = Figure(figsize=(8.7, 5), layout="constrained")
    ax = fig.subplots()
    ifv, refv = total.sinalizado_p05, total[nome]
    grupos = (
        ((~ifv & ~refv).fillna(False), "Sem alerta nos dois", "#a1afb5", "o"),
        ((~ifv & refv).fillna(False), f"Apenas {ref}", CORES["ref"], "x"),
        ((ifv & ~refv).fillna(False), "Apenas IF", CORES["if"], "^"),
        ((ifv & refv).fillna(False), "Ambos", "#17345a", "D"),
        ((ifv & refv.isna()).fillna(False), "IF, referência indisponível", CORES["if"], "^"),
        ((~ifv & refv.isna()).fillna(False), "IF sem alerta, referência indisponível", "#a1afb5", "."),
    )
    for mascara, legenda, cor, mk in grupos:
        dados = total.loc[mascara].dropna(subset=["desvio_log15", "distancia_composicao"])
        if len(dados):
            ax.scatter(dados.desvio_log15, dados.distancia_composicao, c=cor, marker=mk, s=34,
                       alpha=.82, label=f"{legenda} (n={len(dados)})")
    ax.axvline(0, color="#8d9ba1", ls="--", lw=1)
    ax.legend(loc="best", fontsize=8, frameon=False)
    ax.set(title=f"{piloto} · volume e composição no TOTAL",
           xlabel="Diferença de log(1 + pacotes/sensor) para a mediana histórica",
           ylabel="Distância de composição para a média histórica")
    ax.grid(axis="y", color="#dfe6e8", lw=.55)
    ax.spines[["top", "right"]].set_visible(False)
    _salvar(fig, path)
    return True


def _sintetico_grafico(resumo, path, piloto):
    colunas = {
        "configuracao_id", "regiao", "escopo", "periodo", "limiar", "tipo",
        "n_casos_completos", "n_alertas_original", "n_alertas_injetado",
    }
    if resumo is None or not colunas.issubset(resumo):
        return False
    dados = resumo.loc[
        resumo.configuracao_id.eq("referencia") & resumo.regiao.eq(piloto) & resumo.escopo.eq("TOTAL")
        & resumo.periodo.eq("retrospectivo") & np.isclose(resumo.limiar, .05)
        & resumo.n_casos_completos.gt(0)
    ]
    if dados.empty:
        return False
    tipos = dados.groupby("tipo", sort=True)[["n_alertas_injetado", "n_alertas_original", "n_casos_completos"]].sum()
    x = np.arange(len(tipos))
    fig = Figure(figsize=(9, 4.5), layout="constrained")
    ax = fig.subplots()
    series = (("n_alertas_injetado", "Alterado", CORES["serie"]), ("n_alertas_original", "Original", "#8f9da3"))
    for i, (c, rotulo, cor) in enumerate(series):
        ax.bar(x + (i - .5) * .36, tipos[c] / tipos.n_casos_completos * 100, width=.36, label=rotulo, color=cor)
    rotulos = [f"{t.replace('_', ' ')}\n(n={v})" for t, v in tipos.n_casos_completos.items()]
    ax.set(xticks=x, xticklabels=rotulos, ylim=(0, 100), ylabel="Trechos com alerta (%)",
           title=f"{piloto} · IF de referência em fevereiro, TOTAL, limiar nominal de 5%")
    ax.tick_params(axis="x", labelsize=8)
    ax.legend(frameon=False)
    ax.grid(axis="y", color="#dfe6e8", lw=.55)
    ax.set_axisbelow(True)
    ax.spines[["top", "right"]].set_visible(False)
    _salvar(fig, path)
    return True


def produzir(saida: Path, painel, scores, resumo_sintetico=None, *, piloto: str):
    """Registra casos naturais e gráficos exploratórios da região-piloto.

    Escolhe a primeira data em cada combinação escopo e concordância. Busca um
    controle descritivo sem alertas nos dois métodos no mesmo escopo e período,
    priorizando dia da semana, proximidade de exposição e proximidade no
    calendário, nessa ordem. Os contextos de ±7 dias servem apenas à revisão
    retrospectiva. As colunas de decisão não representam rótulos de campo.
    """
    saida = Path(saida)
    pasta_graficos = saida / "graficos"
    pasta_graficos.mkdir(parents=True, exist_ok=True)
    q = _quadro(painel, scores, piloto)
    campos = [*CHAVE, "cobertura", *[c for c in (*ATRIBUTOS, *ESCORE) if c in q]]
    casos, contexto = _selecionar(q, campos)
    nome_casos = "casos_naturais.csv"
    nome_contexto = "contexto_casos_naturais.csv"
    casos.to_csv(saida / nome_casos, index=False, encoding="utf-8", date_format="%Y-%m-%d")
    contexto.to_csv(saida / nome_contexto, index=False, encoding="utf-8", date_format="%Y-%m-%d")
    serie = pasta_graficos / "serie_temporal_piloto.png"
    composicao = pasta_graficos / "taxa_composicao_piloto.png"
    sintetico = pasta_graficos / "sinteticos_pareados_piloto.png"
    _series_grafico(q, serie, piloto)
    caminhos = [serie]
    if _composicao_grafico(q, composicao, piloto):
        caminhos.append(composicao)
    if _sintetico_grafico(resumo_sintetico, sintetico, piloto):
        caminhos.append(sintetico)
    return {
        "regiao": piloto,
        "graficos": [path.relative_to(saida).as_posix() for path in caminhos],
        "arquivos_revisao": [nome_casos, nome_contexto],
        "n_casos_naturais": len(casos),
        "n_com_controle_descritivo": int(casos.data_controle_utc.notna().sum()),
        "n_rotulos_independentes": 0,
        "selecao": "Primeira data UTC em cada escopo e classe de decisão disponível.",
        "controle": "Mesmo escopo e período, ambos sem alerta; dia da semana, diferença de sensores e distância UTC.",
        "interpretacao": "Contexto descritivo para revisão de dias naturais. As decisões e os atributos não constituem atribuição causal.",
    }

