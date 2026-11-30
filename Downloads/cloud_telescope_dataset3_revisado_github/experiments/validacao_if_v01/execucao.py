"""Run the frozen regional Isolation Forest validation in three ordered stages."""
from __future__ import annotations

import argparse
import json
import platform
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
import pandas as pd
import sklearn
from threadpoolctl import threadpool_limits

from cloud_telescope.deteccao.atributos import CHAVE
from cloud_telescope.deteccao.treinar import assinatura, configuracoes, construir_blocos, persistir_modelos

from .avaliacao import avaliar_sinteticos, preparar_sinteticos, resumir_sinteticos
from .dados import HIST, PASTA, RAIZ, Insumos, aferir_arquivo, json_ler, seleciona_regioes
from .metricas import (
    comparar_variantes, estabilidade, gate_piloto, politicas, por_tipo, referencias, sinteticos_em_comum,
)
from .recalibracao import recalibrar_regional
from .visualizacao import produzir


FASES = ("piloto", "sentinelas", "replicacao")
MODULOS = ("execucao", "dados", "metricas", "avaliacao", "recalibracao", "visualizacao")


def json_salvar(arquivo, dados):
    arquivo.write_text(json.dumps(dados, ensure_ascii=False, sort_keys=True, indent=2, allow_nan=False) + "\n",
                      encoding="utf-8")


def csv_salvar(arquivo, quadro):
    quadro.to_csv(arquivo, index=False, lineterminator="\n", encoding="utf-8")


def versao_analise(config, ins):
    codigo = {nome: assinatura(PASTA / f"{nome}.py") for nome in MODULOS}
    return {
        "versao": config["versao"], "configuracao_sha256": assinatura(PASTA / "config.json"),
        "protocolo_sha256": assinatura(PASTA / "PROTOCOLO.md"), "codigo_sha256": codigo,
        "historica_sha256": assinatura(ins.historica),
        "ambiente": {
            "python": platform.python_version(), "pandas": pd.__version__, "numpy": np.__version__,
            "scikit_learn": sklearn.__version__,
        },
    }


def arquivo_sel(saida, config, ins, identidade):
    piloto, sentinelas, tab = seleciona_regioes(ins.painel, config["selecao_piloto"])
    trilha = saida / "pre_registro.json"
    tab_path = saida / "selecao_regioes.csv"
    if trilha.exists():
        anterior = json_ler(trilha)
        if anterior["identidade"] != identidade or anterior["piloto"] != piloto or anterior["sentinelas"] != sentinelas:
            raise ValueError("O pré-registro já existe com versão, código ou seleção diferente; use nova saída.")
        aferir_arquivo(tab_path, anterior["selecao_sha256"])
    else:
        csv_salvar(tab_path, tab)
        json_salvar(trilha, {
            "identidade": identidade, "piloto": piloto, "sentinelas": sentinelas,
            "selecao_sha256": assinatura(tab_path), "insumos_pre_selecao_sha256": ins.assinaturas,
        })
    return piloto, sentinelas, tab


def configura_escopos(config):
    mapa = config["configuracoes_por_escopo"]
    resultado = {e: list(mapa["principal"]) for e in config["escopos_principais"]}
    resultado["TOTAL"] += mapa["TOTAL_adicionais"]
    if config["escopo_complementar"]:
        resultado[config["escopo_complementar"]] = mapa["servico"]
    return resultado


def verificar_grade(s, regioes, escopo, blocos):
    n_dias = sum((pd.Timestamp(b["fim_utc"]) - pd.Timestamp(b["inicio_utc"])).days + 1 for b in blocos)
    if len(s) != n_dias * len(regioes) or s.duplicated(CHAVE).any():
        raise ValueError(f"Chaves faltantes ou repetidas na grade de {escopo}.")
    disp = s.estado.eq("disponivel")
    if not s.escore_anomalia.notna().eq(disp).all() or not s.probabilidade_cauda.notna().eq(disp).all():
        raise ValueError("Decisão ou escore ausente fora do estado esperado.")
    if not s.loc[s.cobertura.eq("sem_registro"), ["pacotes", "sensores", "sinalizado_p05"]].isna().all().all():
        raise ValueError("Uma lacuna foi confundida com captura de contagem zero.")
    if not s.loc[disp, "probabilidade_cauda"].between(0, 1).all():
        raise ValueError("A cauda empírica ultrapassa os limites permitidos.")
    if not s.sinalizado_p05.notna().eq(disp).all() or not (
        s.loc[disp, "sinalizado_p05"].astype(bool).eq(s.loc[disp, "probabilidade_cauda"].le(.05)).all()
    ):
        raise ValueError("Decisão de alerta divergente da cauda calibrada.")


def executar_lote(ins, config, cfg, regioes, saida, rodada):
    escopos = configura_escopos(config)
    grade = {c["id"]: c for c in configuracoes(cfg)}
    cal_id = "compartilhado_calibracao_regional"
    grade[cal_id] = {**grade["referencia"], "id": cal_id}
    blocos = construir_blocos(cfg)
    injetadas, casos, escalas = preparar_sinteticos(ins.primitivas, ins.painel, blocos, cfg, regioes, list(escopos))
    scores, cortes, dias = [], [], []
    reaproveitados = verificados = novos = 0
    conferir_novo = rodada == "piloto"
    modelos_novos = {}
    for escopo, configuracoes_escopo in escopos.items():
        sint_escopo = injetadas.loc[injetadas.escopo.eq(escopo)].copy()
        for c in configuracoes_escopo:
            if c == cal_id:
                painel_escopo = ins.painel.loc[ins.painel.escopo.eq(escopo)]
                s, a, modelos = recalibrar_regional(painel_escopo, *referencia_local, grade[c])
                reuso = repeticao = 0
            else:
                s, a, modelos, reuso, repeticao = ins.obter(grade[c], escopo, regioes, blocos, conferir_novo)
                if c == "referencia":
                    referencia_local = (s, a, modelos)
            verificar_grade(s, regioes, escopo, blocos)
            scores.append(s)
            cortes.append(a)
            reaproveitados += reuso
            verificados += repeticao
            if s.fonte_ajuste.str.startswith("ajuste_v01").any():
                novos += len(modelos)
                modelos_novos.update(modelos)
            efeito = avaliar_sinteticos(sint_escopo, casos, s, modelos, grade[c], tuple(cfg["sinais"]))
            if not efeito.empty:
                dias.append(efeito)
        print(f"{rodada}: {escopo}, {len(configuracoes_escopo)} configurações processadas.", flush=True)
    scores = pd.concat(scores, ignore_index=True).merge(ins.referencias, on=CHAVE, how="left", validate="many_to_one")
    auditoria = pd.concat(cortes, ignore_index=True)
    sinteticos_dias = pd.concat(dias, ignore_index=True)
    casos_pareados, estratos = resumir_sinteticos(sinteticos_dias, cfg)
    cob = politicas(scores, cfg["sinais"])
    est = estabilidade(scores, cfg["sinais"])
    for nome, df in {
        "politicas": cob, "estabilidade": est, "comparacao_variantes": comparar_variantes(scores, cfg["sinais"]),
        "comparacao_referencias": referencias(scores), "sinteticos_estratos": estratos,
        "casos_pareados": casos_pareados, "pontuacoes": scores, "sinteticos_dias": sinteticos_dias,
        "cortes_temporais": auditoria.drop(columns=["segundos_ajuste"], errors="ignore"),
        "casos_planejados": casos, "escalas_sinteticas": escalas,
    }.items():
        csv_salvar(saida / (nome + ".csv"), df)
    if modelos_novos:
        csv_salvar(saida / "modelos_novos_manifesto.csv", persistir_modelos(modelos_novos, saida))
    n_cortes = int((auditoria.estado_ajuste.eq("ajustado") & auditoria.configuracao_id.ne(cal_id)).sum())
    stats = {
        "regioes": regioes, "escopos": list(escopos), "n_grade": len(scores),
        "n_ajustes_reusados": n_cortes - novos, "n_ajustes_novos": novos,
        "n_recalibracoes_regionais": int(auditoria.configuracao_id.eq(cal_id).sum()),
        "linhas_historicas_repontuadas": reaproveitados, "linhas_ajuste_novo_repetidas": verificados,
        "n_casos_planejados": len(casos), "n_pares_caso_escopo_modelo_regra": len(casos_pareados),
        "n_registros_sinteticos_dia": len(sinteticos_dias),
        "cortes_temporais_violados": 0,
    }
    if rodada == "piloto":
        figs = produzir(saida, ins.painel, scores, estratos, piloto=regioes[0])
        decisao, detalhe = gate_piloto(regioes[0], config, cfg, cob, est, casos_pareados, figs, stats)
        stats["decisao"] = decisao
        stats["casos_naturais_e_figuras"] = figs
        csv_salvar(saida / "criterio_sintetico_por_tipo.csv", detalhe)
    return stats


def manifestar(pasta, identidade, resumo):
    arquivos = {p.relative_to(pasta).as_posix(): assinatura(p)
                for p in sorted(pasta.rglob("*")) if p.is_file() and p.name != "manifesto.json"}
    json_salvar(pasta / "manifesto.json", {"identidade": identidade, "resumo": resumo, "sha256": arquivos})


def verificar_lote(pasta, identidade):
    manifesto = json_ler(pasta / "manifesto.json")
    if manifesto["identidade"] != identidade:
        raise ValueError(f"Identidade experimental da saída antiga difere: {pasta}")
    for nome, digest in manifesto["sha256"].items():
        aferir_arquivo(pasta / nome, digest)
    return manifesto["resumo"]


def consolidar(saida, tab, cfg, identidade):
    destino = saida / "rede"
    if destino.exists():
        return verificar_lote(destino, identidade)
    with TemporaryDirectory(prefix="rede_", dir=saida) as temp:
        pasta = Path(temp) / "rede"
        pasta.mkdir()
        lotes = {fase: verificar_lote(saida / fase, identidade) for fase in FASES}
        pos = pd.concat([pd.read_csv(saida / fase / "politicas.csv") for fase in FASES], ignore_index=True)
        pos = pos.merge(tab[["regiao", "dias_observados", "sensor_dias_treino", "diversidade_mediana", "papel"]],
                        on="regiao", validate="many_to_one")
        est = pd.concat([pd.read_csv(saida / fase / "estabilidade.csv") for fase in FASES], ignore_index=True)
        e42 = est.loc[est.limiar.eq(.05)].groupby(["regiao", "escopo", "periodo", "estrategia"], as_index=False).agg(
            spearman_mediano=("spearman_bruto", "median"), jaccard_mediano=("jaccard", "median"),
            n_pares_spearman=("spearman_bruto", "count"), n_pares_jaccard=("jaccard", "count"),
        )
        casos = pd.concat([pd.read_csv(saida / fase / "casos_pareados.csv", low_memory=False)
                           for fase in FASES], ignore_index=True)
        for col in ["caso_completo", "alvo_direto", "alerta_original", "alerta_injetado"]:
            casos[col] = casos[col].astype("boolean")
        coorte = sinteticos_em_comum(casos)
        alvos = ["escopo", "configuracao_id", "periodo", "limiar", "tipo"]
        foca = coorte.loc[coorte.periodo.eq("retrospectivo") & coorte.escopo.isin(["TOTAL", "TCP", "UDP", "ICMP"])]
        sem_piloto = foca.loc[foca.regiao.ne(lotes["piloto"]["regioes"][0])]
        coortes = [foca.assign(universo="26_regioes"), sem_piloto.assign(universo="25_fora_piloto")]
        por_escopo = por_tipo(pd.concat(coortes, ignore_index=True), cfg, ["universo", *alvos])
        resumo_regiao = por_tipo(
            casos.loc[casos.alvo_direto & casos.periodo.eq("retrospectivo") & casos.limiar.eq(.05)],
            cfg, ["regiao", "escopo", "configuracao_id"],
        )
        tab_final = pos.loc[pos.periodo.eq("retrospectivo") & pos.limiar.eq(.05)].merge(
            resumo_regiao, how="left", on=["regiao", "escopo", "configuracao_id"], validate="one_to_one",
        )
        mapa = {nome: chave for chave, modos in {
            "compartilhado": ("referencia", "semente_711", "semente_2027"),
            "regional": ("local", "local_711", "local_2027"),
        }.items() for nome in modos}
        tab_final["estrategia"] = tab_final.configuracao_id.map(mapa)
        tab_final = tab_final.merge(e42, on=["regiao", "escopo", "periodo", "estrategia"], how="left",
                                    validate="many_to_one")
        tab_final["limitacao"] = np.select(
            [tab_final.n_pontuadas.eq(0), tab_final.n_sem_captura.gt(0),
             tab_final.n_nao_pontuadas.gt(0), tab_final.n_casos_completos.fillna(0).eq(0)],
            ["sem_escore", "lacunas_captura", "suporte_parcial", "sem_caso_pareado"], default="retrospectivo_sem_rotulos",
        )
        comparador = por_tipo(coorte, cfg, ["escopo", "configuracao_id", "periodo", "limiar"])
        refs = pd.concat([pd.read_csv(saida / fase / "comparacao_referencias.csv") for fase in FASES], ignore_index=True)
        medias_ref = refs.groupby(["escopo", "periodo", "referencia"], as_index=False)[
            ["n_comum", "ambos_alerta", "so_a", "so_b", "nenhum"]
        ].sum()
        medias_ref["jaccard"] = medias_ref.ambos_alerta / (medias_ref.ambos_alerta + medias_ref.so_a + medias_ref.so_b)
        for nome, df in {
            "comparacao_regioes": tab_final, "sinteticos_coorte_comum": comparador,
            "sinteticos_rede_por_tipo": por_escopo, "comparacao_referencias_rede": medias_ref,
            "estabilidade_rede": est, "politicas_rede": pos,
        }.items():
            csv_salvar(pasta / (nome + ".csv"), df)
        resumo = {
            "n_regioes": int(tab_final.regiao.nunique()), "n_fases": len(lotes),
            "n_registros_comparacao": len(tab_final), "n_casos_comuns_diretos": len(coorte) // 3,
            "n_ajustes_novos_por_lote": {k: v["n_ajustes_novos"] for k, v in lotes.items()},
            "n_ajustes_reusados_por_lote": {k: v["n_ajustes_reusados"] for k, v in lotes.items()},
        }
        if resumo["n_regioes"] != 26:
            raise ValueError("O fechamento da replicação exige as 26 regiões no comparativo.")
        manifestar(pasta, identidade, resumo)
        pasta.rename(destino)
    return resumo


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ate", choices=("selecao", *FASES), default="replicacao")
    parser.add_argument("--saida", type=Path, default=RAIZ / "outputs/validacao_if/v01")
    args = parser.parse_args()
    saida = args.saida.resolve()
    raiz_publicacao = (RAIZ / "outputs/validacao_if").resolve()
    if not saida.is_relative_to(raiz_publicacao) or saida == raiz_publicacao or saida.is_relative_to(HIST):
        raise ValueError("Use um diretório versionado abaixo de outputs/validacao_if.")
    saida.mkdir(parents=True, exist_ok=True)
    config = json_ler(PASTA / "config.json")
    ins = Insumos(config)
    cfg = {**ins.cfg, "replicas_sinteticas_por_estrato": config["replicas_sinteticas_por_estrato"],
           "duracoes_sinteticas": config["duracoes_sinteticas"]}
    identidade = versao_analise(config, ins)
    piloto, sentinelas, tab = arquivo_sel(saida, config, ins, identidade)
    print(f"Piloto congelado: {piloto}. Sentinelas congeladas: {sentinelas}.", flush=True)
    if args.ate == "selecao":
        return
    ins.carregar_pontuacoes()
    definidos = {
        "piloto": [piloto],
        "sentinelas": sorted(sentinelas.values()),
        "replicacao": sorted(set(ins.regioes) - {piloto, *sentinelas.values()}),
    }
    with threadpool_limits(limits=1):
        for fase in FASES[:FASES.index(args.ate)+1]:
            destino = saida / fase
            if destino.exists():
                stats = verificar_lote(destino, identidade)
                print(f"{fase}: resultado existente conferido.", flush=True)
            else:
                with TemporaryDirectory(prefix=f"{fase}_", dir=saida) as temp:
                    pasta = Path(temp) / fase
                    pasta.mkdir()
                    stats = executar_lote(ins, config, cfg, definidos[fase], pasta, fase)
                    stats["insumos_sha256"] = ins.assinaturas
                    manifestar(pasta, identidade, stats)
                    pasta.rename(destino)
                print(f"{fase}: publicado em {destino}", flush=True)
            if fase == "piloto":
                decisao = stats["decisao"]["classificacao"]
                print(f"Classificação: {decisao}", flush=True)
                if decisao == "Necessita correção" and args.ate != "piloto":
                    raise SystemExit("A decisão congelada do piloto interrompeu a replicação.")
    if args.ate == "replicacao":
        print(consolidar(saida, tab, cfg, identidade))


if __name__ == "__main__":
    main()

