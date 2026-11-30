"""Auditoria de calibração com florestas ABC congeladas, no escopo TOTAL."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
import pandas as pd

from cloud_telescope.deteccao.treinar import assinatura
from cloud_telescope.deteccao.validacao import intervalo_media_blocos
from experiments.validacao_if_v01.dados import Insumos, PASTA, RAIZ, aferir_arquivo, json_ler
from experiments.validacao_if_v01.recalibracao import _ancoras_calibracao


ORIGEM = RAIZ / "outputs/validacao_if/v01"
SAIDA = RAIZ / "outputs/investigacao_if_v02/calibracao"
LOTES = ("piloto", "sentinelas", "replicacao")
ALFAS = (2, 5, 10)
PAIS = {"referencia": (14,), "calibracao_28d": (14, 28)}
REGIONAL_V01 = "compartilhado_calibracao_regional"
CHAVE = ["regiao", "escopo", "data_utc"]
CHAVE_SINTETICA = [*CHAVE, "caso_id"]
GRUPOS_CASOS = ["caso_id", "regiao", "periodo", "tipo", "duracao_dias", "quantil_magnitude", "inicio_utc"]


def _vetor_calibracao(calibracao):
    cal = np.asarray(calibracao, dtype=float)
    if cal.ndim != 1 or not np.isfinite(cal).all() or (np.diff(cal) < 0).any():
        raise ValueError("A reserva precisa de um vetor de escores finitos em ordem crescente.")
    return cal


def limite_ordem(n, alfa_pct, regra):
    """Máximo de escores de reserva permitidos ≥ ao observado, sem arredondar."""
    if n < 0 or alfa_pct not in ALFAS or regra not in {"empirica", "mais_um"}:
        raise ValueError("Tamanho, política ou regra de cauda inválida.")
    if regra == "empirica":
        return n * alfa_pct // 100
    return ((n + 1) * alfa_pct - 100) // 100


def calibrar_escores(calibracao, escores, *, alfa_pct, regra, suporte=True):
    """Conta empates como excedências e mantém a ausência de decisão explícita."""
    cal = _vetor_calibracao(calibracao)
    esc = np.asarray(escores, dtype=float)
    n = len(cal)
    limite = limite_ordem(n, alfa_pct, regra)
    finitos = np.isfinite(esc)
    apoio = n > 0 and suporte
    p = np.full(esc.shape, np.nan)
    alerta = pd.array([pd.NA] * len(esc), dtype="boolean")
    estado = np.full(len(esc), "sem_escore", dtype=object)
    if not apoio:
        estado[finitos] = "apoio_insuficiente"
        return p, alerta, estado, np.nan, limite
    exced = n - np.searchsorted(cal, esc[finitos], side="left")
    corrigir = int(regra == "mais_um")
    p[finitos] = (exced + corrigir) / (n + corrigir)
    if limite < 0:
        estado[finitos] = "resolucao_insuficiente"
        return p, alerta, estado, np.nan, limite
    corte = float(cal[n - limite - 1])
    alerta[finitos] = exced <= limite
    estado[finitos] = "disponivel"
    return p, alerta, estado, corte, limite


def _subreserva(ancoras, fim_previsto, duracao, treino_max, teste_min):
    fim = pd.Timestamp(fim_previsto)
    inicio = fim - pd.Timedelta(days=duracao - 1)
    datas = pd.to_datetime(ancoras.data_utc)
    if pd.Timestamp(treino_max) >= inicio or fim >= pd.Timestamp(teste_min):
        raise ValueError("A subreserva cruza o treino ou o primeiro dia de avaliação.")
    return ancoras.loc[datas.between(inicio, fim)]


def _carregar_v01(origem, nome, colunas):
    registrado = json_ler(origem / "pre_registro.json")
    paineis, fontes = [], {}
    for lote in LOTES:
        pasta = origem / lote
        manifesto = json_ler(pasta / "manifesto.json")
        if manifesto["identidade"] != registrado["identidade"]:
            raise ValueError(f"Pré-registro divergente no lote {lote}.")
        arq = pasta / nome
        digest = manifesto["sha256"][nome]
        aferir_arquivo(arq, digest)
        fontes[arq.relative_to(RAIZ).as_posix()] = digest
        with pd.read_csv(arq, usecols=colunas, chunksize=90000, float_precision="round_trip") as reader:
            for pedaço in reader:
                q = pedaço.loc[pedaço.escopo.eq("TOTAL") & pedaço.configuracao_id.isin([*PAIS, REGIONAL_V01])]
                if not q.empty:
                    paineis.append(q)
    return pd.concat(paineis, ignore_index=True), fontes


def _quantis(serie):
    if not len(serie):
        return dict(mediana=np.nan, q95=np.nan, maximo=np.nan)
    return dict(zip(("mediana", "q95", "maximo"), np.quantile(serie, [.5, .95, 1]), strict=True))


def _preparar(naturais, sinteticos, insumos):
    auditoria = insumos.auditoria.set_index("modelo_id")
    painel = insumos.painel.loc[insumos.painel.escopo.eq("TOTAL")].copy()
    painel["data_utc"] = painel.data_utc.dt.strftime("%Y-%m-%d")
    suporte_min = insumos.cfg["min_datas_calibracao"]
    janelas, saida_natural, saida_sint = [], [], []
    assinaturas_modelos = {}
    for id_pai, natural_f in naturais.loc[naturais.configuracao_id.isin(PAIS)].groupby("modelo_id", sort=True):
        configuracao = natural_f.configuracao_id.iloc[0]
        if id_pai not in insumos.indice.index:
            raise ValueError(f"Floresta congelada ausente: {id_pai}")
        insumo_modelo = insumos.indice.loc[id_pai]
        caminho = insumos.f22 / insumo_modelo.arquivo
        assinaturas_modelos[caminho.relative_to(RAIZ).as_posix()] = insumo_modelo.sha256
        modelo = insumos.modelo_historico(id_pai)
        ajuste = auditoria.loc[id_pai]
        periodos = natural_f.periodo.unique()
        if len(periodos) != 1 or not ajuste.corte_temporal_ok:
            raise ValueError(f"Corte temporal histórico inválido: {id_pai}")
        treino = set(modelo["coorte_treino"])
        ancora = set(modelo["coorte_calibracao"])
        if treino & ancora:
            raise ValueError(f"Treino e reserva se cruzam: {id_pai}")
        treino_max = max(key[2] for key in treino)
        teste_min = natural_f.data_utc.min()
        if treino_max != ajuste.data_max_treino_utc or max(key[2] for key in ancora) >= teste_min:
            raise ValueError(f"Datas inconsistentes no bundle: {id_pai}")
        ancoras = _ancoras_calibracao(modelo, painel)
        sint_f = sinteticos.loc[sinteticos.modelo_id.eq(id_pai)]
        inicio_bloco = ajuste.inicio_bloco_utc
        for duracao in PAIS[configuracao]:
            reserva_bloco = _subreserva(ancoras, ajuste.fim_calibracao_utc, duracao, treino_max, teste_min)
            for regiao, nat in natural_f.groupby("regiao", sort=True):
                sint = sint_f.loc[sint_f.regiao.eq(regiao)]
                for fonte, base in (
                    ("compartilhada", reserva_bloco), ("regional", reserva_bloco.loc[reserva_bloco.regiao.eq(regiao)]),
                ):
                    serie = np.sort(base.escore.to_numpy())
                    apoio = base.data_utc.nunique() >= suporte_min
                    metadados = {
                        "floresta_pai": configuracao, "modelo_id_pai": id_pai, "regiao": regiao,
                        "periodo": periodos[0], "inicio_bloco_utc": inicio_bloco,
                        "fim_bloco_utc": ajuste.fim_bloco_utc, "reserva": fonte,
                        "janela_dias": duracao, "n_datas_reserva": int(base.data_utc.nunique()),
                        "n_reserva": len(serie), "n_empates_reserva": len(serie) - np.unique(serie).size,
                        "maior_multiplicidade_empate": int(base.escore.value_counts().max()) if len(serie) else 0,
                    }
                    for regra in ("empirica", "mais_um"):
                        for alfa in ALFAS:
                            pn, an, en, corte, max_exced = calibrar_escores(
                                serie, nat.escore_anomalia.to_numpy(), alfa_pct=alfa, regra=regra, suporte=apoio,
                            )
                            variavel = dict(regra=regra, alfa_pct=alfa, corte_estrito=corte, max_excedencias=max_exced)
                            info = {
                                **metadados, **variavel,
                                "n_regioes_reserva": int(base.regiao.nunique()),
                                "inicio_real_reserva_utc": base.data_utc.min(),
                                "fim_real_reserva_utc": base.data_utc.max(),
                                "fim_treino_utc": treino_max,
                                "primeiro_dia_teste_utc": teste_min,
                                "min_cauda_teorica": 1/(len(serie) + 1) if regra == "mais_um" and len(serie) else
                                (0.0 if len(serie) else np.nan),
                                "n_escores_naturais": int(np.isfinite(nat.escore_anomalia).sum()),
                                "n_decisoes_naturais": int(pd.notna(an).sum()),
                                "n_alertas_naturais": int(an.sum()),
                                **{f"escore_reserva_{k}": v for k, v in _quantis(serie).items()},
                                **{f"escore_natural_{k}": v for k, v in _quantis(nat.escore_anomalia.dropna()).items()},
                                **{f"escore_treino_{k}": v for k, v in _quantis(modelo["escores_treino"]).items()},
                            }
                            janelas.append(info)
                            saida_natural.append(
                                nat[[*CHAVE, "cobertura", "sensores", "pacotes", "escore_anomalia"]]
                                .assign(**metadados, **variavel, cauda=pn, alerta=an, estado_decisao=en),
                            )
                            if sint.empty:
                                continue
                            sinais = {}
                            valida = sint.mudou_primitiva.to_numpy(dtype=bool)
                            for lado in ("original", "injetado"):
                                p, a, estado, _, _ = calibrar_escores(
                                    serie, sint[f"escore_{lado}"], alfa_pct=alfa, regra=regra, suporte=apoio,
                                )
                                a[~valida] = pd.NA
                                sinais.update({f"cauda_{lado}": p, f"alerta_{lado}": a, f"estado_{lado}": estado})
                            saida_sint.append(
                                sint[[*GRUPOS_CASOS, "data_utc", "escore_original", "escore_injetado",
                                      "mudou_primitiva"]].assign(**metadados, **variavel, **sinais),
                            )
    return pd.DataFrame(janelas), pd.concat(saida_natural, ignore_index=True), pd.concat(saida_sint, ignore_index=True), assinaturas_modelos


def _auditar_congelados(naturais_v01, sint_v01, naturais, sinteticos):
    """Reproduz decisões anteriores e a invariância bruta sob troca de reserva."""
    discrepancia = []
    for original, novo, chave, campos_escore, campos_cauda in (
        (naturais_v01, naturais, CHAVE, ["escore_anomalia"], ["cauda"]),
        (sint_v01, sinteticos, ["regiao", "data_utc", "caso_id"], ["escore_original", "escore_injetado"],
         ["cauda_original", "cauda_injetado"]),
    ):
        for pai, duracao, fonte, conf in (
            ("referencia", 14, "compartilhada", "referencia"),
            ("referencia", 14, "regional", REGIONAL_V01),
            ("calibracao_28d", 28, "compartilhada", "calibracao_28d"),
        ):
            hist = original.loc[original.configuracao_id.eq(conf)]
            via = novo.loc[
                novo.floresta_pai.eq(pai) & novo.reserva.eq(fonte) & novo.janela_dias.eq(duracao)
                & novo.regra.eq("empirica") & novo.alfa_pct.eq(5)
            ]
            pares = hist.merge(via, on=[*chave, "inicio_bloco_utc"], suffixes=("_v01", "_v02"),
                               validate="one_to_one", how="outer", indicator=True)
            if not pares._merge.eq("both").all():
                raise ValueError(f"Datas ou casos divergem da v01: {conf}")
            avaliadas = pares[campos_escore[0] + "_v01"].notna()
            for campo in campos_escore:
                np.testing.assert_allclose(
                    pares.loc[avaliadas, campo + "_v01"], pares.loc[avaliadas, campo + "_v02"],
                    atol=1e-12, rtol=0,
                )
            historicas = {"cauda": "probabilidade_cauda", "alerta": "sinalizado_p05"}
            for campo in campos_cauda:
                if campo == "cauda":
                    anterior, atual = historicas[campo], campo
                else:
                    anterior, atual = campo + "_v01", campo + "_v02"
                # A v01 armazena cauda mesmo para original sem alteração sintética.
                np.testing.assert_allclose(
                    pares.loc[avaliadas, anterior], pares.loc[avaliadas, atual], atol=1e-12, rtol=0,
                )
            for campo in ("alerta_original", "alerta_injetado") if len(campos_escore) > 1 else ("alerta",):
                anterior = campo + "_p05" if len(campos_escore) > 1 else historicas[campo]
                pd.testing.assert_series_equal(pares[anterior].astype("boolean"), pares[campo].astype("boolean"),
                                               check_names=False)
            discrepancia.append({"configuracao_v01": conf, "produto": "sintetico" if len(campos_escore) > 1 else "natural",
                                 "n_chaves": len(pares), "n_escores_v01_presentes": int(avaliadas.sum())})
    return discrepancia


VARIANTE = ["floresta_pai", "reserva", "janela_dias", "regra", "alfa_pct"]


def _por_caso(dias):
    variantes = [*VARIANTE, *GRUPOS_CASOS]
    elegivel = dias[["alerta_original", "alerta_injetado"]].notna().all(axis=1)
    resumo = dias.assign(_elegivel=elegivel).groupby(variantes, as_index=False, sort=True).agg(
        n_dias_pareados=("_elegivel", "sum"), alerta_original=("alerta_original", "any"),
        alerta_injetado=("alerta_injetado", "any"),
    )
    resumo["completo"] = resumo.n_dias_pareados.eq(resumo.duracao_dias)
    for lado in ("original", "injetado"):
        resumo[f"alerta_{lado}"] = resumo[f"alerta_{lado}"].astype("boolean").where(resumo.completo)
    return resumo


def _sintetico_sumaria(casos, recortes, *, intervalos=False):
    dados = []
    for keys, g in casos.groupby([*VARIANTE, *recortes], sort=True):
        comp = g.loc[g.completo]
        delta = (comp.alerta_injetado.astype(float) - comp.alerta_original.astype(float))
        dias = delta.groupby(comp.inicio_utc).mean()
        info = {
            **dict(zip([*VARIANTE, *recortes], keys, strict=True)),
            "n_casos_previstos": len(g), "n_pares_completos": len(comp),
            "n_datas_inicio": int(dias.size),
            "n_alertas_originais": int(comp.alerta_original.sum()),
            "n_recuperados": int(comp.alerta_injetado.sum()),
            "n_ganhos_pareados": int((delta > 0).sum()), "n_perdas_pareadas": int((delta < 0).sum()),
            "taxa_originais": comp.alerta_original.mean(), "taxa_injetados": comp.alerta_injetado.mean(),
            "ganho_por_caso": delta.mean(), "ganho_por_data": dias.mean(),
        }
        if intervalos:
            inf, sup, blocos = intervalo_media_blocos(comp.inicio_utc, delta, 7, 999, 42)
            info.update(ic95_inf=inf, ic95_sup=sup, n_blocos=blocos)
        dados.append(info)
    return pd.DataFrame(dados)


def _naturais_sumaria(naturais):
    colunas = ["regiao", "periodo", *VARIANTE]
    out = naturais.assign(
        n_escores=naturais.escore_anomalia.notna(), n_decisoes=naturais.alerta.notna(),
        n_sem_resolucao=naturais.estado_decisao.eq("resolucao_insuficiente"),
        n_sem_apoio=naturais.estado_decisao.eq("apoio_insuficiente"),
    ).groupby(colunas, as_index=False).agg(
        n_esperados=("data_utc", "size"), n_escores=("n_escores", "sum"),
        n_decisoes=("n_decisoes", "sum"), n_alertas=("alerta", "sum"),
        n_sem_resolucao=("n_sem_resolucao", "sum"), n_sem_apoio=("n_sem_apoio", "sum"),
        cauda_minima=("cauda", "min"), escore_mediano=("escore_anomalia", "median"),
    )
    out["taxa_alertas"] = out.n_alertas.div(out.n_decisoes.where(out.n_decisoes.gt(0)))
    return out


def _contrastes(casos, piloto):
    """Mantém somente casos completos nos dois lados de cada comparação."""
    enquadramento = {
        (conf, alfa, dur, reserva, regra): g
        for (conf, alfa, dur, reserva, regra), g in casos.groupby(
            ["floresta_pai", "alfa_pct", "janela_dias", "reserva", "regra"], sort=True,
        )
    }
    pares = []
    for chave, a in enquadramento.items():
        conf, alfa, dur, reserva, regra = chave
        destinos = []
        if reserva == "compartilhada":
            destinos.append((conf, alfa, dur, "regional", regra))
        if regra == "empirica":
            destinos.append((conf, alfa, dur, reserva, "mais_um"))
        if conf == "calibracao_28d" and dur == 14:
            destinos.append((conf, alfa, 28, reserva, regra))
        for outra in destinos:
            b = enquadramento[outra]
            conta = ["alerta_original", "alerta_injetado", "completo"]
            comum = a[[*GRUPOS_CASOS, *conta]].merge(
                b[[*GRUPOS_CASOS, *conta]], on=GRUPOS_CASOS, suffixes=("_a", "_b"), validate="one_to_one",
            )
            for coorte, dados in (
                ("piloto", comum.loc[comum.regiao.eq(piloto)]),
                ("rede", comum),
                ("fora_piloto", comum.loc[comum.regiao.ne(piloto)]),
            ):
                for periodo, g in dados.groupby("periodo", sort=True):
                    z = g.loc[g.completo_a & g.completo_b]
                    ia, ib = z.alerta_injetado_a.astype(bool), z.alerta_injetado_b.astype(bool)
                    oa, ob = z.alerta_original_a.astype(bool), z.alerta_original_b.astype(bool)
                    delta = ib.astype(int) - ob.astype(int) - ia.astype(int) + oa.astype(int)
                    d = delta.groupby(z.inicio_utc).mean()
                    inf, sup, n_blocos = intervalo_media_blocos(z.inicio_utc, delta, 7, 999, 42)
                    pares.append({
                        "floresta_pai": conf, "alfa_pct": alfa, "periodo": periodo, "coorte": coorte,
                        "a": f"{reserva}_{dur}_{regra}", "b": f"{outra[3]}_{outra[2]}_{outra[4]}",
                        "n_casos_previstos": len(g), "n_pares_completos": len(z), "n_datas_inicio": int(d.size),
                        "n_originais_a": int(oa.sum()), "n_originais_b": int(ob.sum()),
                        "n_recuperados_a": int(ia.sum()), "n_recuperados_b": int(ib.sum()),
                        "n_apenas_b_recupera": int((ib & ~ia).sum()),
                        "n_apenas_a_recupera": int((ia & ~ib).sum()),
                        "diferenca_ganho_por_data_b_menos_a": d.mean(), "ic95_inf": inf, "ic95_sup": sup,
                        "n_blocos": n_blocos,
                    })
    return pd.DataFrame(pares)


def _json(arquivo, valor):
    arquivo.write_text(json.dumps(valor, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")


def _movimento_escores(retro):
    """Descreve deltas numéricos com a mesma tolerância da auditoria."""
    tolerancia = 1e-12
    delta = retro.escore_injetado - retro.escore_original
    return {
        "dias_escore_subiu": int(delta.gt(tolerancia).sum()),
        "dias_escore_igual": int(delta.abs().le(tolerancia).sum()),
        "dias_escore_caiu": int(delta.lt(-tolerancia).sum()),
        "tolerancia_absoluta_movimento": tolerancia,
        "contagem_estrita_sem_tolerancia": {
            "subiu": int(delta.gt(0).sum()),
            "igual": int(delta.eq(0).sum()),
            "caiu": int(delta.lt(0).sum()),
        },
    }


def _alterados_piloto(pares_dia, piloto):
    return pares_dia.loc[
        pares_dia.floresta_pai.eq("referencia") & pares_dia.reserva.eq("compartilhada")
        & pares_dia.regra.eq("empirica") & pares_dia.alfa_pct.eq(5) & pares_dia.regiao.eq(piloto)
        & pares_dia.periodo.eq("retrospectivo") & pares_dia.mudou_primitiva,
    ].dropna(subset=["escore_original", "escore_injetado"])


def atualizar_diagnostico(destino):
    """Atualiza apenas a classificação de deltas do CSV auditado, sem repontuar."""
    manifesto_path = destino / "manifesto.json"
    diagnostico_path = destino / "diagnostico.json"
    manifesto = json_ler(manifesto_path)
    for nome, esperado in manifesto["saidas_sha256"].items():
        aferir_arquivo(destino / nome, esperado)
    diagnostico = json_ler(diagnostico_path)
    pares_dia = pd.read_csv(destino / "pares_dia_piloto.csv", float_precision="round_trip")
    retro = _alterados_piloto(pares_dia, diagnostico["regiao"])
    if len(retro) != diagnostico["dias_alterados_pareados"]:
        raise ValueError("Alteração indevida do denominador durante revisão do diagnóstico.")
    diagnostico.update(_movimento_escores(retro))
    codigo = Path(__file__).relative_to(RAIZ).as_posix()
    manifesto.setdefault("revisao_diagnostico", {
        "comando": "python -B -m experiments.investigacao_if_v02.calibracao --atualizar-diagnostico",
        "tabelas_preservadas": True,
        "codigo_anterior_sha256": manifesto["codigo_sha256"][codigo],
        "diagnostico_anterior_sha256": manifesto["saidas_sha256"]["diagnostico.json"],
    })
    manifesto["codigo_sha256"][codigo] = assinatura(__file__)
    with TemporaryDirectory(prefix="ct_delta_", dir=destino) as tmp:
        novo_diag = Path(tmp) / "diagnostico.json"
        novo_manifesto = Path(tmp) / "manifesto.json"
        _json(novo_diag, diagnostico)
        manifesto["saidas_sha256"]["diagnostico.json"] = assinatura(novo_diag)
        _json(novo_manifesto, manifesto)
        novo_diag.replace(diagnostico_path)
        novo_manifesto.replace(manifesto_path)
    return diagnostico


def executar(origem, destino):
    nat_cols = [
        *CHAVE, "configuracao_id", "inicio_bloco_utc", "periodo", "modelo_id",
        "escore_anomalia", "probabilidade_cauda", "sinalizado_p05", "cobertura", "sensores", "pacotes",
    ]
    sint_cols = [
        *CHAVE_SINTETICA, "configuracao_id", "inicio_bloco_utc", "periodo", "modelo_id",
        "escore_original", "escore_injetado", "cauda_original", "cauda_injetado",
        "alerta_original_p05", "alerta_injetado_p05", "estado_original", "estado_injetado",
        "mudou_primitiva", "alvo_direto", "tipo", "quantil_magnitude", "duracao_dias", "inicio_utc",
    ]
    nat, fontes_n = _carregar_v01(origem, "pontuacoes.csv", nat_cols)
    sint, fontes_s = _carregar_v01(origem, "sinteticos_dias.csv", sint_cols)
    sint = sint.loc[sint.alvo_direto].copy()
    for q, chave in ((nat, CHAVE), (sint, CHAVE_SINTETICA)):
        if q.duplicated(["configuracao_id", *chave]).any():
            raise ValueError("Chaves duplicadas por configuração.")
    insumos = Insumos(json_ler(PASTA / "config.json"))
    insumos.carregar_pontuacoes()
    janelas, naturais, sinteticos, modelos = _preparar(nat, sint, insumos)
    reproducoes = _auditar_congelados(nat, sint, naturais, sinteticos)
    pares = _por_caso(sinteticos)
    piloto = json_ler(origem / "pre_registro.json")["piloto"]
    retro = _alterados_piloto(sinteticos, piloto)
    referencia = pares.loc[
        pares.periodo.eq("retrospectivo") & pares.regiao.eq(piloto) & pares.floresta_pai.eq("referencia")
        & pares.regra.eq("empirica") & pares.alfa_pct.eq(5),
    ]
    dados_causa = {
        "regiao": piloto, "dias_alterados_pareados": len(retro),
        **_movimento_escores(retro),
        "menor_cauda_conjunta": float(retro.cauda_injetado.min()),
        "casos": {
            reserva: {"n_pares": int(g.completo.sum()), "n_recuperados": int(g.alerta_injetado.sum()),
                      "n_originais": int(g.alerta_original.sum())}
            for reserva, g in referencia.groupby("reserva", sort=True)
        },
        "n_regioes": int(naturais.regiao.nunique()), "florestas_congeladas": len(modelos),
        "reproducoes_v01": reproducoes,
        "estatuto": "Calibração retrospectiva. Sem garantia de nível nominal sob dependência ou mudança temporal.",
    }
    plat = pd.concat([
        pares.assign(coorte="rede"),
        pares.loc[pares.regiao.eq(piloto)].assign(coorte="piloto"),
        pares.loc[pares.regiao.ne(piloto)].assign(coorte="fora_piloto"),
    ], ignore_index=True)
    resumo_regional = _sintetico_sumaria(pares, ["regiao", "periodo"])
    resumo_sintetico = _sintetico_sumaria(plat, ["coorte", "periodo"], intervalos=True)
    resumo_tipo = _sintetico_sumaria(plat, ["coorte", "periodo", "tipo"], intervalos=True)
    saidas = {
        "janelas.csv": janelas, "escores_naturais.csv": naturais,
        "pares_dia_piloto.csv": sinteticos.loc[sinteticos.regiao.eq(piloto)],
        "pares_caso.csv": pares, "resumo_sintetico_regional.csv": resumo_regional,
        "resumo_sintetico.csv": resumo_sintetico, "resumo_sintetico_tipo.csv": resumo_tipo,
        "resumo_natural.csv": _naturais_sumaria(naturais), "contrastes_mesma_floresta.csv": _contrastes(pares, piloto),
    }
    destino = destino.resolve()
    destino.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix="ct_calibracao_", dir=destino.parent) as temp:
        lote = Path(temp) / "calibracao"
        lote.mkdir()
        for nome, quadro in saidas.items():
            quadro.to_csv(lote / nome, index=False, encoding="utf-8", lineterminator="\n")
        _json(lote / "diagnostico.json", dados_causa)
        _json(lote / "manifesto.json", {
            "comando": "python -B -m experiments.investigacao_if_v02.calibracao",
            "insumos_sha256": {**fontes_n, **fontes_s, **insumos.assinaturas, **modelos,
                              origem.joinpath("pre_registro.json").relative_to(RAIZ).as_posix():
                                  assinatura(origem / "pre_registro.json")},
            "codigo_sha256": {Path(__file__).relative_to(RAIZ).as_posix(): assinatura(__file__)},
            "saidas_sha256": {arq.name: assinatura(arq) for arq in sorted(lote.iterdir())},
            "reajustes": 0,
            "politicas_percentuais": ALFAS,
            "intervalos": {"dias_bloco": 7, "replicas": 999, "semente": 42, "unidade": "datas UTC"},
        })
        lote.rename(destino)
    return dados_causa


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--origem", type=Path, default=ORIGEM)
    parser.add_argument("--saida", type=Path, default=SAIDA)
    parser.add_argument("--atualizar-diagnostico", action="store_true")
    args = parser.parse_args()
    if not args.saida.resolve().is_relative_to(SAIDA.parent) or args.saida.resolve() == SAIDA.parent:
        raise ValueError("Use uma subpasta nova de outputs/investigacao_if_v02.")
    if args.atualizar_diagnostico:
        print(json.dumps(atualizar_diagnostico(args.saida), ensure_ascii=False, indent=2))
        return
    if args.saida.exists():
        raise FileExistsError(args.saida)
    print(json.dumps(executar(args.origem.resolve(), args.saida), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()

