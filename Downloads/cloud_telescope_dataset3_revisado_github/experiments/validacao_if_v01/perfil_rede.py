"""Join the frozen alerts to descriptive traffic features across the 26 regions."""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np
import pandas as pd

from cloud_telescope.deteccao.atributos import CHAVE, selecionar_colunas
from cloud_telescope.deteccao.treinar import assinatura

from .dados import Insumos, PASTA, RAIZ, json_ler
from .execucao import FASES, verificar_lote


MODOS = {"referencia": "ABC", "local": "ABC", "intensidade_dinamica": "AB",
         "compartilhado_calibracao_regional": "ABC"}
CONTEXTO = (
    "taxa_por_sensor", "log_taxa", "mediana_taxa_15", "desvio_log15", "delta_log_dia",
    "dispersao_log_7", "prop_tcp", "prop_udp", "prop_icmp", "distancia_composicao",
    "hhi_tcp", "hhi_udp", "participacao_escopo", "participacao_top_porta_tcp", "participacao_top_porta_udp",
)


def contextualizar(run):
    registrado = json_ler(run / "pre_registro.json")["identidade"]
    rede = verificar_lote(run / "rede", registrado)
    if rede["n_regioes"] != 26:
        raise ValueError("O catálogo descritivo exige replicação nas 26 regiões.")
    config = json_ler(PASTA / "config.json")
    insumos = Insumos(config)
    uniao = []
    for fase in FASES:
        verificar_lote(run / fase, registrado)
        dados = pd.read_csv(run / fase / "pontuacoes.csv", low_memory=False)
        uniao.append(dados.loc[dados.configuracao_id.isin(MODOS) & dados.sinalizado_p05.eq(True)])
    alertas = pd.concat(uniao, ignore_index=True)
    if alertas.duplicated(["configuracao_id", *CHAVE]).any():
        raise ValueError("Chaves de alerta duplicadas na contextualização.")
    atributos = insumos.painel[[*CHAVE, *CONTEXTO]].copy()
    atributos["data_utc"] = atributos.data_utc.dt.strftime("%Y-%m-%d")
    tabela = alertas.merge(atributos, on=CHAVE, how="left", validate="many_to_one")
    if not tabela.cobertura.eq("observada").all() or tabela.taxa_por_sensor.isna().any():
        raise ValueError("Um alerta publicado ficou sem dado observado.")
    tabela["direcao_vs_historico"] = np.select(
        [tabela.desvio_log15.gt(0), tabela.desvio_log15.lt(0), tabela.desvio_log15.eq(0)],
        ["acima", "abaixo", "igual"], default="indisponivel",
    )
    def campos(r):
        return "|".join(selecionar_colunas(MODOS[r.configuracao_id], r.escopo))
    tabela["atributos_usados"] = [campos(r) for r in tabela.itertuples(index=False)]
    tabela["rotulo_independente"] = ""
    pri = ["configuracao_id", *CHAVE, "periodo", "modelo_id", "inicio_bloco_utc", "cobertura", "sensores", "pacotes",
           "escore_anomalia", "probabilidade_cauda", "sinalizado_p05", "anomalia_nb2", "anomalia_simples",
           "direcao_vs_historico", "atributos_usados", "rotulo_independente", *CONTEXTO]
    saida = run / "contexto_alertas_rede.csv"
    tabela.sort_values(["regiao", "escopo", "data_utc", "configuracao_id"])[pri].to_csv(
        saida, index=False, lineterminator="\n", encoding="utf-8",
    )
    manifesto = {
        "linhas": len(tabela), "regioes_com_alerta": int(tabela.regiao.nunique()),
        "versao": registrado["versao"], "sha256_contexto": assinatura(saida),
        "origem": {f: assinatura(run / f / "pontuacoes.csv") for f in FASES},
        "atributos": "Atributos descritivos. O campo atributos_usados identifica entradas, sem atribuir importância ao escore.",
    }
    (run / "manifesto_contexto_rede.json").write_text(
        json.dumps(manifesto, ensure_ascii=False, indent=2) + "\n", encoding="utf-8",
    )
    print(saida)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run", type=Path, default=RAIZ / "outputs/validacao_if/v01")
    contextualizar(parser.parse_args().run)


if __name__ == "__main__":
    main()

