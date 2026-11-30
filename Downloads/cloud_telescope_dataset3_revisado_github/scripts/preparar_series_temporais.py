#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Prepara features retrospectivas por regiao AWS e dia UTC para o piloto de ML.

Nao consulta eventos/CVEs. Nao le PCAPs. Aceita regional.sqlite OU CSV ja exportado.
Ausencia de cobertura NAO equivale a zero pacotes. Janelas de historico usam
somente dias ANTERIORES ao dia analisado, sem vazamento do futuro.

Exemplo: py scripts/preparar_series_temporais.py --banco outputs/analise_regional/regional.sqlite --saida outputs/ml_regional
"""
from __future__ import annotations
import argparse
from contextlib import closing
import json
import sqlite3
from pathlib import Path
import numpy as np
import pandas as pd


def validar_base(base: pd.DataFrame) -> pd.DataFrame:
    essenciais = ["regiao", "dia_utc", "pacotes", "sensores_observados"]
    faltam = [c for c in essenciais if c not in base]
    if faltam:
        raise ValueError(f"Campos ausentes: {faltam}")
    base = base.copy()
    base["regiao"] = base["regiao"].astype(str).str.strip()
    base["dia_utc"] = pd.to_datetime(base["dia_utc"], format="%Y-%m-%d", errors="raise")
    for c in ["pacotes", "sensores_observados", "tcp", "udp", "icmp", "outros"]:
        if c in base:
            base[c] = pd.to_numeric(base[c], errors="raise")
            if (base[c] < 0).any():
                raise ValueError(f"Valor negativo em {c}")
    if base[["regiao", "dia_utc"]].duplicated().any():
        raise ValueError("Linhas repetidas pela chave regiao+dia_utc")
    if base["regiao"].eq("").any():
        raise ValueError("Regiao vazia")
    return base


def ler_sqlite(caminho: Path) -> tuple[pd.DataFrame, dict]:
    if not caminho.is_file():
        raise FileNotFoundError(caminho)
    # Leitura nao modifica nem cria tabelas no banco original.
    uri = caminho.resolve().as_uri() + "?mode=ro"
    with closing(sqlite3.connect(uri, uri=True, timeout=120)) as db:
        tabelas = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if not {"diario", "sensor_dia"}.issubset(tabelas):
            raise ValueError("O SQLite precisa conter diario e sensor_dia; confirme o caminho de regional.sqlite")
        cobertura = pd.read_sql_query("""SELECT regiao, dia AS dia_utc, COUNT(*) AS sensores_observados
                                           FROM sensor_dia GROUP BY regiao, dia""", db)
        dados = pd.read_sql_query("""SELECT regiao, dia AS dia_utc,
                   SUM(pacotes) AS pacotes, SUM(tcp) AS tcp,
                   SUM(udp) AS udp, SUM(icmp) AS icmp, SUM(outros) AS outros
                   FROM diario GROUP BY regiao, dia""", db)
        dados_antes = len(dados)
        base = cobertura.merge(dados, how="outer", on=["regiao", "dia_utc"], validate="one_to_one")
        pacotes_sem_sensor = int(base.loc[base["sensores_observados"].isna(), "pacotes"].fillna(0).sum())
        # Um sensor-dia existente sem linha de trafego representa zero pacotes observados.
        # Se nao houver sensor-dia, ausencia de observacao (NaN), NUNCA zero.
        mask = base["sensores_observados"].notna()
        for c in ["pacotes", "tcp", "udp", "icmp", "outros"]:
            base.loc[mask, c] = base.loc[mask, c].fillna(0)
        meta = {"tipo_entrada": "sqlite", "linhas_diario_distintas": dados_antes,
                "pacotes_sem_sensor_dia": pacotes_sem_sensor}
    return validar_base(base), meta


def ler_csv(caminho: Path) -> tuple[pd.DataFrame, dict]:
    if not caminho.is_file():
        raise FileNotFoundError(caminho)
    df = pd.read_csv(caminho, encoding="utf-8-sig")
    df = df.rename(columns={"sensores_com_registro": "sensores_observados"})
    return validar_base(df), {"tipo_entrada": "csv_agregado"}


def produzir_features(base: pd.DataFrame, inicio: str, fim: str,
                       minimo_7: int, minimo_15: int, treino_ate: str, validacao_ate: str, teste_ate: str) -> tuple[pd.DataFrame, pd.DataFrame]:
    calendario = pd.date_range(inicio, fim, freq="D")
    base = base[base["dia_utc"].between(calendario[0], calendario[-1])].copy()
    if base.empty:
        raise ValueError("Nao ha observacoes no periodo solicitado")
    reg = sorted(base["regiao"].unique())
    grid = pd.MultiIndex.from_product([reg, calendario], names=["regiao", "dia_utc"]).to_frame(index=False)
    df = grid.merge(base, on=["regiao", "dia_utc"], how="left", validate="one_to_one").sort_values(["regiao", "dia_utc"])
    df["cobertura"] = df["sensores_observados"].notna() & (df["sensores_observados"] > 0)
    # Somente cobertura valida deve permitir zero pacotes.
    df.loc[~df["cobertura"], "pacotes"] = np.nan
    df["pacotes_por_sensor"] = df["pacotes"] / df["sensores_observados"]
    if "tcp" in df:
        for proto in ("tcp", "udp", "icmp", "outros"):
            df[f"participacao_{proto}"] = np.where(df["pacotes"] > 0, df[proto] / df["pacotes"], np.nan)
    conjuntos = []
    for _, parte in df.groupby("regiao", sort=False):
        parte = parte.copy()
        taxa = parte["pacotes_por_sensor"].astype(float)
        anterior = taxa.shift(1)
        for janela, min_validos in ((7, minimo_7), (15, minimo_15)):
            janela_anterior = anterior.rolling(janela, min_periods=min_validos)
            parte[f"validos_{janela}_anteriores"] = anterior.rolling(janela, min_periods=1).count().fillna(0).astype(int)
            med = janela_anterior.median()
            parte[f"mediana_{janela}_anterior"] = med
            parte[f"mudanca_log_{janela}"] = np.log1p(taxa) - np.log1p(med)
        mads = []
        for i in range(len(parte)):
            vals = taxa.iloc[max(0, i-15):i].dropna().to_numpy()
            if len(vals) < minimo_15:
                mads.append(np.nan)
            else:
                centro = np.median(vals)
                mads.append(float(np.median(np.abs(vals-centro))))
        parte["mad_15_anterior"] = mads
        escala = np.maximum(1.4826 * parte["mad_15_anterior"],
                            np.maximum(1., .05 * parte["mediana_15_anterior"]))
        parte["z_robusto_15"] = (taxa - parte["mediana_15_anterior"]) / escala
        parte["mudanca_log_ontem"] = np.log1p(taxa) - np.log1p(anterior)
        parte["log_pacotes_por_sensor"] = np.log1p(taxa)
        parte["log_mediana_7_anterior"] = np.log1p(parte["mediana_7_anterior"])
        parte["log_mediana_15_anterior"] = np.log1p(parte["mediana_15_anterior"])
        parte["elegivel_modelo"] = (parte["cobertura"]
            & (parte["validos_7_anteriores"] >= minimo_7)
            & (parte["validos_15_anteriores"] >= minimo_15))
        conjuntos.append(parte)
    completo = pd.concat(conjuntos, ignore_index=True)
    completo["particao"] = np.select([
        completo["dia_utc"] <= pd.Timestamp(treino_ate),
        completo["dia_utc"] <= pd.Timestamp(validacao_ate),
        completo["dia_utc"] <= pd.Timestamp(teste_ate),
    ], ["treino", "validacao", "teste"], default="fora_divisao")
    completo["dia_utc"] = completo["dia_utc"].dt.strftime("%Y-%m-%d")
    validos = completo[completo["elegivel_modelo"]].copy()
    return completo, validos


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    fonte = ap.add_mutually_exclusive_group(required=True)
    fonte.add_argument("--banco", type=Path, help="SQLite da extracao regional")
    fonte.add_argument("--csv-regional", type=Path, help="CSV agregado regiao-dia (piloto sem SQLite)")
    ap.add_argument("--saida", type=Path, required=True)
    ap.add_argument("--inicio", default="2023-10-01")
    ap.add_argument("--fim", default="2024-03-04")
    ap.add_argument("--treino-ate", default="2023-11-15", help="Limite final do treino inclusivo")
    ap.add_argument("--validacao-ate", default="2024-01-31")
    ap.add_argument("--teste-ate", default="2024-02-29")
    ap.add_argument("--min-hist-7", type=int, default=5)
    ap.add_argument("--min-hist-15", type=int, default=10)
    args = ap.parse_args()
    if not (1 <= args.min_hist_7 <= 7 and 1 <= args.min_hist_15 <= 15):
        ap.error("Minimos de historico precisam estar dentro das janelas 7 e 15")
    if not args.treino_ate < args.validacao_ate < args.teste_ate:
        ap.error("Os cortes temporais devem estar em ordem crescente")
    args.saida.mkdir(parents=True, exist_ok=True)
    dados, meta = ler_sqlite(args.banco) if args.banco else ler_csv(args.csv_regional)
    completo, valido = produzir_features(dados, args.inicio, args.fim, args.min_hist_7, args.min_hist_15, args.treino_ate, args.validacao_ate, args.teste_ate)
    completo.to_csv(args.saida / "cobertura_e_series_regiao_dia.csv", index=False, encoding="utf-8-sig")
    valido.to_csv(args.saida / "atributos_regiao_dia.csv", index=False, encoding="utf-8-sig")
    sumario = {**meta,
        "inicio": args.inicio, "fim": args.fim, "treino_ate": args.treino_ate, "validacao_ate": args.validacao_ate, "teste_ate": args.teste_ate, "regioes": int(completo["regiao"].nunique()),
        "regiao_dia_possiveis": int(len(completo)),
        "regiao_dia_com_sensor": int(completo["cobertura"].sum()),
        "regiao_dia_sem_sensor": int((~completo["cobertura"]).sum()),
        "regiao_dia_elegiveis": int(len(valido)),
        "pacotes_validos_periodo": int(completo.loc[completo["cobertura"], "pacotes"].sum()),
        "amostras_por_particao": {k:int(v) for k,v in valido["particao"].value_counts().items()},
        "nota": "Sem sensor-dia, trafego fica ausente (NAO zero). Horas efetivas de captura nao foram normalizadas."}
    (args.saida / "conferencia_preparacao.json").write_text(json.dumps(sumario, indent=2, ensure_ascii=False), encoding="utf-8")
    print(json.dumps(sumario, indent=2, ensure_ascii=False))
    print("Arquivos:", args.saida / "cobertura_e_series_regiao_dia.csv", "|", args.saida / "atributos_regiao_dia.csv")


if __name__ == "__main__":
    main()
