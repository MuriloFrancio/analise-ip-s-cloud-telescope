"""Read the signed historical scale ablation and audit dates after February."""
from __future__ import annotations

import json
from pathlib import Path

import pandas as pd

from cloud_telescope.deteccao.treinar import assinatura
from experiments.validacao_if_v01.dados import RAIZ, aferir_arquivo, json_ler


M22 = RAIZ / "outputs/marco_02/fase_22"
M21 = M22.parent / "fase_21"
SAIDA = RAIZ / "outputs/investigacao_if_v02"
MODOS = ("referencia", "taxa_bruta")


def executar():
    manifesto = json_ler(M22 / "manifesto_execucao.json")
    fontes = {M22 / n: manifesto["resultados"][n] for n in
              ("comparacao_parametros.csv", "injecoes_por_dia.csv", "configuracao_efetiva.json")}
    fontes[M21 / "series_contrato.csv"] = manifesto["insumos_21"]["series_contrato.csv"]
    for a, sha in fontes.items():
        aferir_arquivo(a, sha)
    p = pd.read_csv(M22 / "comparacao_parametros.csv")
    p = p.loc[p.configuracao_id.isin(MODOS)]
    dos = pd.read_csv(M22 / "injecoes_por_dia.csv", low_memory=False, usecols=[
        "configuracao_id", "periodo", "caso_id", "duracao_dias", "alerta_original", "alerta_injetado",
    ])
    dos = dos.loc[dos.configuracao_id.isin(MODOS)].dropna(subset=["alerta_original", "alerta_injetado"])
    por_caso = dos.groupby(["periodo", "caso_id", "configuracao_id"], as_index=False).agg(
        n_dias=("alerta_original", "size"), duracao=("duracao_dias", "first"),
        n_injetado=("alerta_injetado", "any"), n_original=("alerta_original", "any"),
    )
    por_caso = por_caso.loc[por_caso.n_dias.eq(por_caso.duracao)]
    comum = por_caso.groupby(["periodo", "caso_id"]).configuracao_id.transform("nunique").eq(len(MODOS))
    sint = por_caso.loc[comum].groupby(["periodo", "configuracao_id"], as_index=False).agg(
        n_casos=("caso_id", "size"), injetados=("n_injetado", "sum"), originais=("n_original", "sum"),
    )
    serie = pd.read_csv(M21 / "series_contrato.csv", usecols=["regiao", "escopo", "data_utc", "cobertura"])
    extra = serie.loc[serie.data_utc.gt("2024-02-29") & serie.escopo.eq("TOTAL")].copy()
    extra["observado"] = extra.cobertura.eq("observada")
    datas = extra.groupby("data_utc").observado.agg(["size", "sum"]).reset_index()
    SAIDA.mkdir(parents=True, exist_ok=True)
    csv = SAIDA / "sensibilidade_escala_historica.csv"
    p.merge(sint, on=["periodo", "configuracao_id"], validate="one_to_one").to_csv(
        csv, index=False, lineterminator="\n", encoding="utf-8",
    )
    info = {
        "natureza": "Ablação publicada da Fase 2.2. A troca log1p para taxa bruta afeta o nível, com dinâmicas em log preservadas. Árvores distintas.",
        "marco_periodo_ja_examinado": "Fevereiro de 2024",
        "datas_restantes_no_calendario_total": [
            {"data_utc": d.data_utc, "regioes_previstas": int(d.size), "regioes_observadas": int(d.sum)}
            for d in datas.itertuples()
        ],
        "fonte_sha256": {a.relative_to(RAIZ).as_posix(): s for a,s in fontes.items()},
        "csv_sha256": assinatura(csv),
        "compatibilidade": "Os pares pertencem à Fase 2.2 e diferem das intervenções da v01. Calendário após fevereiro já documentado na caracterização e curto demais para confirmar generalização.",
    }
    (SAIDA / "diagnostico_historico.json").write_text(json.dumps(info, ensure_ascii=False, indent=2)+"\n",
                                                      encoding="utf-8")


if __name__ == "__main__":
    executar()

