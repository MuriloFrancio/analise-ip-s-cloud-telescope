"""Check the 28-day regional rank candidate on common cases and across seeds."""
from __future__ import annotations

import json
from itertools import combinations
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter

import numpy as np
import pandas as pd
from threadpoolctl import threadpool_limits

from cloud_telescope.deteccao.atributos import CHAVE, selecionar_colunas
from cloud_telescope.deteccao.modelagem import pontuar_configuracao
from cloud_telescope.deteccao.treinar import assinatura, conferir_cortes, configuracoes, construir_blocos
from experiments.validacao_if_v01.dados import Insumos, RAIZ, aferir_arquivo, json_ler
from experiments.validacao_if_v01.metricas import medidas_concordancia
from experiments.validacao_if_v01.recalibracao import _ancoras_calibracao

from .calibracao import calibrar_escores
from .rede import CHAVE_CASO, FASES, PASTA, SAIDA, comp_sintetica, escrever_csv, ler_assinados, parear


CANDIDATO = "abc28_regional_mais_um"


def comparar_candidato(pasta, cfg, fontes):
    cal = SAIDA / "calibracao"
    manifest = json_ler(cal / "manifesto.json")
    novo = cal / "pares_caso.csv"
    aferir_arquivo(novo, manifest["saidas_sha256"][novo.name])
    fontes[novo.relative_to(RAIZ).as_posix()] = assinatura(novo)
    c = pd.read_csv(novo, usecols=[
        "floresta_pai", "reserva", "janela_dias", "regra", "alfa_pct", "periodo", "caso_id", "regiao",
        "tipo", "quantil_magnitude", "inicio_utc", "completo", "alerta_original", "alerta_injetado",
    ], low_memory=False)
    c = c.loc[c.floresta_pai.eq("calibracao_28d") & c.reserva.eq("regional") & c.janela_dias.eq(28)
              & c.regra.eq("mais_um") & c.alfa_pct.eq(5)]
    c = c.assign(configuracao_id=CANDIDATO, escopo="TOTAL", limiar=.05, alvo_direto=True)
    c = c.rename(columns={"completo":"caso_completo"})
    origem = RAIZ / cfg["origem"]
    colunas = [*CHAVE_CASO, "configuracao_id", "caso_completo", "alvo_direto", "alerta_original", "alerta_injetado"]
    antigas, insumos = ler_assinados(origem, FASES, "casos_pareados.csv", colunas)
    fontes.update(insumos)
    antigas = antigas.loc[antigas.escopo.eq("TOTAL") & antigas.limiar.eq(.05)]
    modos = [*cfg["configuracoes"], CANDIDATO]
    coorte = parear(pd.concat([antigas, c[colunas]], ignore_index=True), modos)
    m, dif = comp_sintetica(coorte, modos, cfg)
    escrever_csv(pasta, "comparacao_coorte_comum", m)
    escrever_csv(pasta, "contrastes_coorte_comum", dif)


def recalibrar(scores, cortes, modelos, painel, semente, min_datas):
    quadros = []
    for id_, bloco in scores.groupby("modelo_id", sort=True):
        if id_ not in modelos:
            raise ValueError(f"Faltou floresta ABC compartilhada em {id_}")
        modelo = modelos[id_]
        corte = cortes.loc[id_]
        ancora = _ancoras_calibracao(modelo, painel)
        if (ancora.data_utc.le(corte.data_max_treino_utc).any()
                or ancora.data_utc.ge(corte.inicio_bloco_utc).any()):
            raise ValueError("A reserva de teste de sementes cruza o treino ou a prova.")
        for r, g in bloco.groupby("regiao", sort=True):
            a = ancora.loc[ancora.regiao.eq(r)]
            p, alerta, estado, limite, _ = calibrar_escores(
                np.sort(a.escore.to_numpy()), g.escore_anomalia.to_numpy(),
                alfa_pct=5, regra="mais_um", suporte=a.data_utc.nunique() >= min_datas,
            )
            quadros.append(g[[*CHAVE, "escore_anomalia", "periodo"]].assign(
                modelo_id=id_, semente=semente, n_reserva=len(a), cauda=p, alerta=alerta,
                estado_decisao=estado, corte_estrito=limite,
            ))
    return pd.concat(quadros, ignore_index=True)


def testar_sementes(pasta, cfg, fontes):
    ins = Insumos({"config_historica":"config/marco_02/fase_22.json"})
    fontes.update(ins.assinaturas)
    p = SAIDA / "calibracao/escores_naturais.csv"
    m = json_ler(p.parent / "manifesto.json")
    aferir_arquivo(p, m["saidas_sha256"][p.name])
    fontes[p.relative_to(RAIZ).as_posix()] = assinatura(p)
    base = pd.read_csv(p, low_memory=False)
    base = base.loc[base.floresta_pai.eq("calibracao_28d") & base.reserva.eq("regional")
                    & base.janela_dias.eq(28) & base.regra.eq("mais_um") & base.alfa_pct.eq(5)]
    base = base.assign(semente=42).rename(columns={"modelo_id_pai":"modelo_id"})
    base = base[[*CHAVE, "escore_anomalia", "periodo", "modelo_id", "semente", "n_reserva",
                 "cauda", "alerta", "estado_decisao", "corte_estrito"]]
    tab = ins.painel.loc[ins.painel.escopo.eq("TOTAL")]
    anc = tab.assign(data_utc=tab.data_utc.dt.strftime("%Y-%m-%d"))
    matriz = selecionar_colunas("ABC", "TOTAL")
    config_28 = {c["id"]: c for c in configuracoes(ins.cfg)}["calibracao_28d"]
    blocos = construir_blocos(ins.cfg)
    saidas = [base]
    cortes = []
    t = perf_counter()
    with threadpool_limits(limits=1):
        for seed in cfg["sementes_ab"]:
            config = {**config_28, "id":f"abc28_v02_{seed}", "semente":seed}
            s, audit, modelos = pontuar_configuracao(tab, matriz, config, blocos)
            audit = conferir_cortes(audit)
            q = recalibrar(s, audit.set_index("modelo_id"), modelos, anc, seed, config["min_datas_calibracao"])
            saidas.append(q)
            cortes.append(audit)
    all_ = pd.concat(saidas, ignore_index=True)
    matriz_chaves = all_.groupby(CHAVE).semente.nunique()
    if not matriz_chaves.eq(len(saidas)).all() or all_.duplicated([*CHAVE, "semente"]).any():
        raise ValueError("As sementes precisam usar a mesma grade TOTAL.")
    est = []
    for chave, g in all_.groupby(["regiao","periodo"], sort=True):
        u = dict(zip(["regiao","periodo"], chave, strict=True))
        a = g.pivot(index="data_utc", columns="semente", values="alerta")
        b = g.pivot(index="data_utc", columns="semente", values="escore_anomalia")
        for s1, s2 in combinations(sorted(a.columns), 2):
            pares = a[[s1,s2]].dropna().astype(bool)
            e_a, e_b = b[s1], b[s2]
            rank = e_a.rank().corr(e_b.rank()) if min(e_a.nunique(), e_b.nunique()) > 1 else np.nan
            est.append(dict(u, semente_a=s1, semente_b=s2, spearman_bruto=rank,
                            **medidas_concordancia(pares[s1], pares[s2])))
    escrever_csv(pasta, "estabilidade_sementes", pd.DataFrame(est))
    escrever_csv(pasta, "cortes_testes_sementes", pd.concat(cortes, ignore_index=True))
    escrever_csv(pasta, "pontuacoes_testes_sementes", all_)
    return len(pd.concat(cortes)), perf_counter()-t


def main():
    cfg = json_ler(PASTA / "config.json")
    destino = SAIDA / "candidato"
    if destino.exists():
        m = json_ler(destino / "manifesto.json")
        for k, h in m["saidas_sha256"].items():
            aferir_arquivo(destino/k,h)
        for k, h in m["fontes_sha256"].items():
            aferir_arquivo(RAIZ/k,h)
        aferir_arquivo(Path(__file__),m["codigo_sha256"])
    else:
        fontes = {}
        with TemporaryDirectory(prefix="candidato_", dir=SAIDA) as t:
            pasta = Path(t)/"candidato"
            pasta.mkdir()
            comparar_candidato(pasta, cfg, fontes)
            n, seg = testar_sementes(pasta, cfg, fontes)
            m = {
                "configuracao":CANDIDATO, "limiar_pct":5, "sementes":[42,*cfg["sementes_ab"]],
                "ajustes_novos_exclusivamente_para_estabilidade":n, "segundos_estabilidade":seg,
                "fontes_sha256":fontes, "codigo_sha256":assinatura(Path(__file__)),
                "saidas_sha256":{p.name:assinatura(p) for p in sorted(pasta.iterdir()) if p.is_file()},
            }
            (pasta/"manifesto.json").write_text(json.dumps(m, ensure_ascii=False, indent=2)+"\n",encoding="utf-8")
            pasta.rename(destino)
    print(destino)


if __name__ == "__main__":
    main()

