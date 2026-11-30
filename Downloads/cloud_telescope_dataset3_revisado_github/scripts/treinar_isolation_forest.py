#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Piloto de deteccao nao supervisionada de anomalias regiao-dia.

Treina somente no periodo de treino, valida em periodo posterior, testa em fevereiro.
Nao usa dados externos, CVEs, data de evento, ou labels de ataque para treinar.
Compara Isolation Forest com referencia simples: mediana/MAD dos dias anteriores.
Nao usa eventos externos para ajustar parametros. Scores NAO sao probabilidades.
"""
from __future__ import annotations
import argparse
import json
from pathlib import Path
import numpy as np
import pandas as pd
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from sklearn.ensemble import IsolationForest
from sklearn.impute import SimpleImputer
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler

BASE_FEATURES = [
    "log_pacotes_por_sensor", "log_mediana_7_anterior", "log_mediana_15_anterior",
    "mudanca_log_7", "mudanca_log_15", "mudanca_log_ontem", "z_robusto_15"
]
OPTIONAL_FEATURES = ["participacao_tcp", "participacao_udp", "participacao_icmp"]


def treinar(df, contaminacao, sementes, min_relacao, min_pacotes_sensor, z_min):
    treino = df[df.particao == "treino"]
    if len(treino) < 30:
        raise ValueError(f"Amostras de treino insuficientes: {len(treino)}")
    features = BASE_FEATURES.copy()
    for c in OPTIONAL_FEATURES:
        if c in treino and treino[c].notna().mean() >= .95:
            features.append(c)
    # Transformacao fixa previa, nao aprende escalas nem rotulos futuros.
    # Evita que um unico pico produza z extremamente grande e domine.
    df = df.copy()
    df["z_robusto_15"] = df["z_robusto_15"].clip(-30,30)
    pipeline = Pipeline([
        ("imputar", SimpleImputer(strategy="median", add_indicator=False)),
        ("padronizar", StandardScaler()),
        ("iforest", IsolationForest(n_estimators=250,
            max_samples="auto", contamination=contaminacao,
            random_state=sementes, n_jobs=-1))
    ])
    pipeline.fit(df.loc[df.particao=="treino", features])
    # Positive anomaly score means more unusual relative to selected train threshold.
    df["score_anomalia"] = -pipeline.decision_function(df[features])
    df["sinalizado_iforest"] = pipeline.predict(df[features]) == -1
    taxa = df["pacotes_por_sensor"].fillna(0)
    hist = df["mediana_15_anterior"].fillna(0)
    df["sinalizado_estatistico"] = (
        (taxa >= min_pacotes_sensor) &
        (taxa >= min_relacao * np.maximum(hist, 1)) &
        (df["z_robusto_15"] >= z_min)
    )
    # O Isolation Forest tambem detecta QUEDAS; para investigar picos positivos,
    # combinamos seu sinal com aumento material em relacao ao historico anterior.
    df["sinalizado_pico_iforest"] = (
        df["sinalizado_iforest"] & (taxa >= min_pacotes_sensor) &
        (taxa >= min_relacao * np.maximum(hist, 1))
    )
    df["concordancia"] = df["sinalizado_pico_iforest"] & df["sinalizado_estatistico"]
    return df, features


def gerar_graficos(df, saida:Path, regioes:list[str]):
    for reg in regioes:
        s = df[df.regiao == reg].copy()
        if s.empty: continue
        s["dt"] = pd.to_datetime(s["dia_utc"])
        fig, ax = plt.subplots(figsize=(12,4))
        ax.plot(s.dt, s.pacotes_por_sensor, label="Pacotes por sensor observado", lw=1.5)
        marc = s[s.sinalizado_pico_iforest]
        ax.scatter(marc.dt, marc.pacotes_por_sensor, s=30, label="Pico positivo / Isolation Forest", zorder=3)
        marc2 = s[s.sinalizado_estatistico]
        ax.scatter(marc2.dt, marc2.pacotes_por_sensor, marker="x", s=46, label="Sinalizacao estatistica", zorder=4)
        ax.set(title=f"Piloto: {reg} | sinais de anomalia (sem rotulos de ataque)", xlabel="Dia UTC",ylabel="Pacotes / sensor-dia observado")
        ax.legend(fontsize=8);ax.grid(alpha=.2);fig.autofmt_xdate();fig.tight_layout()
        fig.savefig(saida/f"grafico_{reg}.png",dpi=150);plt.close(fig)


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--entrada", type=Path, required=True, help="atributos_regiao_dia.csv")
    p.add_argument("--saida", type=Path, required=True)
    p.add_argument("--contaminacao", type=float, default=.03, help="Fraçao operacional estimada de anomalias no treino")
    p.add_argument("--semente", type=int, default=42)
    p.add_argument("--relacao-minima", type=float, default=2.)
    p.add_argument("--min-pacotes-sensor", type=float, default=1000.)
    p.add_argument("--z-min", type=float, default=4.)
    p.add_argument("--regioes-grafico", default="me-south-1,ap-southeast-3,us-west-2")
    a=p.parse_args()
    if not 0 < a.contaminacao <= .5:
        p.error("--contaminacao deve ser >0 e <=0.5")
    if not a.entrada.is_file():
        p.error(f"Arquivo inexistente: {a.entrada}")
    a.saida.mkdir(parents=True, exist_ok=True)
    df=pd.read_csv(a.entrada, encoding="utf-8-sig")
    necessarias = ["particao", "regiao", "dia_utc", "pacotes_por_sensor", "mediana_15_anterior", *BASE_FEATURES]
    ausentes = [c for c in necessarias if c not in df.columns]
    if ausentes: p.error(f"Colunas ausentes: {ausentes}")
    if (df[["regiao", "dia_utc"]].duplicated()).any():
        raise ValueError("Chaves de periodo repetidas no arquivo de atributos")
    resultado, features=treinar(df, a.contaminacao, a.semente, a.relacao_minima, a.min_pacotes_sensor,a.z_min)
    resultado = resultado.sort_values(["dia_utc", "regiao"])
    resultado.to_csv(a.saida/"pontuacoes_regiao_dia.csv",index=False,encoding="utf-8-sig")
    resultado.sort_values("score_anomalia",ascending=False).head(50).to_csv(
        a.saida/"top_50_anomalias.csv",index=False,encoding="utf-8-sig")
    resumo={
        "base":str(a.entrada), "modelo":"Isolation Forest", "contaminacao":a.contaminacao,
        "semente":a.semente,"features_utilizadas":features,
        "divisao":{str(k):{"inicio": str(g.dia_utc.min()), "fim": str(g.dia_utc.max())}
                   for k,g in resultado.groupby("particao")},
        "por_particao":{},"advertencias":["Anomalia estatistica nao comprova ataque.",
          "Contaminacao define limiar operacional, nao probabilidade de ataque.",
          "Ajuste de hiperparametros deve ocorrer somente em treino/validacao; nao no teste.",
          "Pacotes por sensor-dia nao ajustam horas efetivas de captura."]}
    for part, bloco in resultado.groupby("particao"):
        resumo["por_particao"][part]={"amostras":len(bloco),"iforest_qualquer_variacao":int(bloco.sinalizado_iforest.sum()),
          "iforest_picos_positivos":int(bloco.sinalizado_pico_iforest.sum()),
          "estatistico":int(bloco.sinalizado_estatistico.sum()),"ambos":int(bloco.concordancia.sum())}
    (a.saida/"resumo_experimento.json").write_text(json.dumps(resumo,ensure_ascii=False,indent=2),encoding="utf-8")
    gerar_graficos(resultado, a.saida,[v.strip() for v in a.regioes_grafico.split(",") if v.strip()])
    print(json.dumps(resumo,ensure_ascii=False,indent=2))
    print("Resultados em:",a.saida)

if __name__ == "__main__":main()
