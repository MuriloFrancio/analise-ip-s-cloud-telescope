#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Valida exploratoriamente os limites de 10 e 1.000 pacotes por IP.

Usa as caracteristicas dos IPs ja presentes em ips_clusterizados.csv.
Opcionalmente consulta a tabela origens do SQLite para obter a quantidade
EXATA de IPs da populacao em cada contagem proxima aos limites.

Nao reprocessa PCAPs e nao altera os clusters. Nenhum limite e tratado
como fronteira natural apenas por diferencas observadas em indicadores.

Exemplo:
  py scripts/validar_transicoes_intensidade.py --entrada clusters_60000/ips_clusterizados.csv --saida validacao_transicoes
"""

from __future__ import annotations

import argparse
import json
import math
import sqlite3
from pathlib import Path

import numpy as np
import pandas as pd
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

CONFIG = {
    10: {"minimo": 5, "maximo": 15, "passo": 1},
    1000: {"minimo": 500, "maximo": 1499, "passo": 100},
}


def ler_dados(caminho: Path) -> pd.DataFrame:
    df = pd.read_csv(caminho, encoding="utf-8-sig", low_memory=False)
    obrigatorias = [
        "pacotes_auditoria_todo_periodo", "dias_observados",
        "portas_tcp_udp_distintas", "tcp", "udp", "icmp",
        "maior_intervalo_sem_observacao_dias",
    ]
    faltantes = [c for c in obrigatorias if c not in df.columns]
    if faltantes:
        raise ValueError(f"Colunas ausentes no CSV: {faltantes}\nColunas encontradas: {list(df.columns)}")
    if "ip" in df.columns and df["ip"].duplicated().any():
        raise ValueError("O CSV possui IPs duplicados. Esperava uma linha por IP.")
    for coluna in obrigatorias:
        df[coluna] = pd.to_numeric(df[coluna], errors="coerce")
    if df[obrigatorias].isna().any().any():
        raise ValueError("Existem valores ausentes/não numéricos nas colunas necessárias.")
    if (df["pacotes_auditoria_todo_periodo"] < 1).any():
        raise ValueError("O número de pacotes por IP deve ser positivo.")

    # Indicadores objetivos dos historicos ja reconstruidos.
    df["multidias"] = df["dias_observados"] >= 2
    df["retorno_30d"] = df["maior_intervalo_sem_observacao_dias"] >= 30
    df["multiplos_protocolos"] = (
        (df[["tcp", "udp", "icmp"]] > 0).sum(axis=1) >= 2
    )
    df["tem_porta"] = (df["tcp"] + df["udp"]) > 0
    df["multiplas_portas"] = df["portas_tcp_udp_distintas"] >= 2
    df["pacotes"] = df["pacotes_auditoria_todo_periodo"].astype("int64")
    return df


def dados_populacao(banco: Path) -> dict[int, int]:
    """Uma consulta ao banco, sem recuperar endereços nem reler PCAPs."""
    if not banco.is_file():
        raise FileNotFoundError(f"Banco SQLite não encontrado: {banco}")
    with sqlite3.connect(banco) as con:
        existentes = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if "origens" not in existentes:
            raise ValueError("Tabela 'origens' ausente. Rode a auditoria com --perfil-origens.")
        rows = con.execute("""
            SELECT pacotes, COUNT(*) AS n
            FROM origens
            WHERE (pacotes BETWEEN 5 AND 15)
               OR (pacotes BETWEEN 500 AND 1499)
            GROUP BY pacotes
        """).fetchall()
    return {int(p): int(n) for p, n in rows}


def intervalos(limite: int):
    c = CONFIG[limite]
    passo = c["passo"]
    for inicio in range(c["minimo"], c["maximo"] + 1, passo):
        yield inicio, min(inicio + passo - 1, c["maximo"])


def proporcao(coluna: pd.Series) -> float:
    return float(coluna.mean() * 100) if len(coluna) else float("nan")


def resumo_faixa(df: pd.DataFrame, rotulo: str, limite: int) -> dict:
    tc = df[df["tem_porta"]]
    multidia = df[df["multidias"]]
    return {
        "limite": limite, "lado": rotulo,
        "IPs_amostra": int(len(df)),
        "mediana_pacotes": float(df["pacotes"].median()) if len(df) else None,
        "mediana_dias": float(df["dias_observados"].median()) if len(df) else None,
        "pct_multidias": proporcao(df["multidias"]),
        "pct_multi_protocolos": proporcao(df["multiplos_protocolos"]),
        "IPs_com_TCP_UDP": int(len(tc)),
        "mediana_portas_TCP_UDP": float(tc["portas_tcp_udp_distintas"].median()) if len(tc) else None,
        "pct_2_mais_portas_entre_TCP_UDP": proporcao(tc["multiplas_portas"]),
        "pct_retorno_30d_entre_multidias": proporcao(multidia["retorno_30d"]),
        "IPs_multidias": int(len(multidia)),
    }


def diferenca_pct(a: pd.Series, b: pd.Series) -> tuple[float, float, float]:
    """Diferença (acima - abaixo) e IC normal aproximado de 95% em pontos percentuais.

    É incerteza descritiva sob hipótese de amostragem aleatória independente;
    nao é teste de causalidade nem prova de corte natural.
    """
    if not len(a) or not len(b):
        return float("nan"), float("nan"), float("nan")
    pa, pb = float(a.mean()), float(b.mean())
    delta = (pb - pa) * 100
    se = math.sqrt(pa * (1-pa) / len(a) + pb * (1-pb) / len(b)) * 100
    return delta, delta-1.96*se, delta+1.96*se


def preparar_bin(df: pd.DataFrame, limite: int, pop: dict[int,int] | None):
    serie = []
    for ini, fim in intervalos(limite):
        d = df[(df["pacotes"] >= ini) & (df["pacotes"] <= fim)]
        tcp = d[d["tem_porta"]]
        md = d[d["multidias"]]
        serie.append({
            "limite": limite, "inicio": ini, "fim": fim,
            "faixa": str(ini) if ini == fim else f"{ini}-{fim}",
            "n_amostra": len(d),
            "n_populacao": sum(pop.get(v, 0) for v in range(ini, fim+1)) if pop is not None else None,
            "pct_multidias": proporcao(d["multidias"]),
            "pct_multi_protocolos": proporcao(d["multiplos_protocolos"]),
            "pct_2_mais_portas_TCP_UDP": proporcao(tcp["multiplas_portas"]),
            "pct_retorno_30d_entre_multidias": proporcao(md["retorno_30d"]),
            "mediana_dias": float(d["dias_observados"].median()) if len(d) else None,
            "mediana_portas_TCP_UDP": float(tcp["portas_tcp_udp_distintas"].median()) if len(tcp) else None,
        })
    return pd.DataFrame(serie)


def grafico(df: pd.DataFrame, limite: int, campo: str, titulo: str, eixo_y: str, destino: Path):
    d = df[df["limite"] == limite]
    xs = (d["inicio"] + d["fim"]) / 2
    ys = pd.to_numeric(d[campo], errors="coerce")
    fig, ax = plt.subplots(figsize=(10, 4.5))
    ax.plot(xs, ys, marker="o", linewidth=2)
    ax.axvline(limite, linestyle="--", color="tab:red", label=f"Corte = {limite}")
    ax.set_title(titulo)
    ax.set_xlabel("Pacotes por IP no período completo")
    ax.set_ylabel(eixo_y)
    ax.set_xticks(xs, d["faixa"], rotation=45, ha="right", fontsize=9)
    ax.grid(alpha=0.22)
    ax.legend()
    fig.tight_layout()
    fig.savefig(destino, dpi=160)
    plt.close(fig)


def main():
    p = argparse.ArgumentParser(description="Validação comportamental dos cortes 10 e 1.000")
    p.add_argument("--entrada", type=Path, required=True, help="ips_clusterizados.csv da amostra de 60 mil")
    p.add_argument("--saida", type=Path, default=Path("validacao_transicoes"))
    p.add_argument("--banco", type=Path, help="auditoria.sqlite (opcional, contagem EXATA da população por faixa)")
    args = p.parse_args()
    if not args.entrada.is_file():
        p.error(f"Arquivo não encontrado: {args.entrada}")
    args.saida.mkdir(parents=True, exist_ok=True)
    df = ler_dados(args.entrada)
    pop = dados_populacao(args.banco) if args.banco else None
    resultados = []
    binarios = []
    diffs = []

    for limite, c in CONFIG.items():
        janela = df[df["pacotes"].between(c["minimo"], c["maximo"])].copy()
        abaixo = janela[janela["pacotes"] < limite]
        acima = janela[janela["pacotes"] >= limite]
        resultados.extend([resumo_faixa(abaixo,"abaixo",limite), resumo_faixa(acima,"acima",limite)])
        tab = preparar_bin(janela,limite,pop)
        binarios.append(tab)
        for coluna, campo in [
            ("multidias", "pct_multidias"),
            ("multiplos_protocolos", "pct_multi_protocolos"),
        ]:
            delta, li, ls = diferenca_pct(abaixo[coluna], acima[coluna])
            diffs.append({"limite":limite,"indicador":campo,"diferenca_pontos_percentuais":delta,
                          "ic95_inferior":li,"ic95_superior":ls,
                          "n_abaixo":len(abaixo),"n_acima":len(acima)})

    tab = pd.concat(binarios,ignore_index=True)
    pd.DataFrame(resultados).to_csv(args.saida/"comparacao_janelas.csv",index=False,encoding="utf-8-sig")
    pd.DataFrame(diffs).to_csv(args.saida/"diferencas_aproximadas.csv",index=False,encoding="utf-8-sig")
    tab.to_csv(args.saida/"indicadores_por_intervalo.csv",index=False,encoding="utf-8-sig")

    for limite in CONFIG:
        for campo,titulo,eixo,arq in [
            ("pct_multidias","Origens observadas em 2+ dias","IPs com 2+ dias (%)","multidias"),
            ("pct_multi_protocolos","Origens com 2+ protocolos","IPs com 2+ protocolos (%)","protocolos"),
            ("mediana_dias","Mediana de dias observados","Dias (mediana)","dias"),
            ("mediana_portas_TCP_UDP","Mediana de portas entre origens TCP/UDP","Portas distintas (mediana)","portas"),
        ]:
            grafico(tab,limite,campo,f"Limite {limite} — {titulo}",eixo,args.saida/f"limite_{limite}_{arq}.png")

    info = {
      "ips_na_amostra":len(df), "limites":[10,1000],
      "origem_dos_dados":"CSV agregado dos IPs clusterizados; banco da populacao opcional",
      "alertas":[
          "O CSV de 60 mil IPs e estratificado/desproporcional; a comparacao entre janelas e exploratoria.",
          "Dias e portas diferentes tendem a aumentar com o numero de pacotes: nao inferir causalidade.",
          "ICs aproximados consideram sorteio aleatorio independente; alto volume inclui toda a populacao do estrato.",
          "Metadados de datas e portas foram computados no periodo inteiro; nao indicam ataques confirmados.",
          "Sem fronteira abrupta nao significa que limites operacionais sejam invalidos.",
      ]}
    (args.saida/"leia_me_resultado.json").write_text(json.dumps(info,indent=2,ensure_ascii=False),encoding="utf-8")
    print("\nVALIDACAO DE TRANSICOES (AMOSTRA, nao populacao completa):")
    for row in resultados:
        print(f"  Corte {row['limite']} {row['lado']:6s}: n={row['IPs_amostra']:5d} | dias med={row['mediana_dias']} | portas med={row['mediana_portas_TCP_UDP']} | 2+dias={row['pct_multidias']:.1f}% | 2+ protocolos={row['pct_multi_protocolos']:.1f}%")
    if pop is not None:
        print("Contagens exatas da populacao no SQLite consultadas por faixa de pacotes.")
    print(f"\nGraficos e tabelas em: {args.saida.resolve()}")

if __name__ == "__main__":
    main()
