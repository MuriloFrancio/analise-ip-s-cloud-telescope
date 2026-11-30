"""Calibração por região com as árvores compartilhadas já congeladas."""
from __future__ import annotations

import hashlib
import json

import numpy as np
import pandas as pd

from cloud_telescope.deteccao.atributos import CHAVE
from cloud_telescope.deteccao.modelagem import COLUNAS_PONTUACAO, pontuar_modelo
from cloud_telescope.deteccao.treinar import conferir_cortes


FONTE = "v01_recalibracao_sem_refit"


def _ancoras_calibracao(modelo, painel):
    coorte = pd.DataFrame(modelo["coorte_calibracao"], columns=CHAVE)
    dados = coorte.merge(painel, on=CHAVE, how="left", validate="one_to_one", indicator=True)
    if not dados["_merge"].eq("both").all():
        raise ValueError("Faltam chaves da reserva original no painel reconstruído.")
    pontuadas = pontuar_modelo(modelo, dados)
    if not pontuadas.estado.eq("disponivel").all():
        raise ValueError("Uma data da reserva original perdeu cobertura ou atributos.")
    escores = pontuadas.escore_anomalia.to_numpy()
    np.testing.assert_allclose(np.sort(escores), modelo["escores_calibracao"], atol=1e-12, rtol=0)
    return dados[CHAVE].assign(escore=escores)


def _assinatura(coorte, escores):
    h = hashlib.sha256(json.dumps(coorte, separators=(",", ":"), ensure_ascii=False).encode("utf-8"))
    h.update(np.asarray(escores, dtype="<f8").tobytes())
    return h.hexdigest()


def recalibrar_regional(painel_escopo, scores_referencia, auditoria_ref, modelos_ref, configuracao):
    """Muda apenas a população da cauda empírica, preservando o IF e seu treino."""
    if scores_referencia.empty:
        return scores_referencia.copy(), auditoria_ref.iloc[:0].copy(), {}
    painel = painel_escopo.copy()
    painel["data_utc"] = pd.to_datetime(painel.data_utc, format="ISO8601").dt.strftime("%Y-%m-%d")
    if painel.duplicated(CHAVE).any() or scores_referencia.duplicated(CHAVE).any():
        raise ValueError("A recalibração exige uma única linha por região–escopo–dia.")
    if set(scores_referencia.escopo) != {"TOTAL"} or set(scores_referencia.configuracao_id) != {"referencia"}:
        raise ValueError("A recalibração usa a referência compartilhada no escopo TOTAL.")
    out = scores_referencia.reset_index(drop=True).copy()
    out["sinalizado_p05"] = out.sinalizado_p05.astype("boolean")
    out["modelo_id_pai"] = out.modelo_id
    out["configuracao_id"] = configuracao["id"]
    out["fonte_ajuste"] = FONTE
    out["regiao_calibracao"] = out.regiao
    auditoria = auditoria_ref.set_index("modelo_id", verify_integrity=True)
    registros, modelos = [], {}
    for id_pai, grupo in out.groupby("modelo_id_pai", sort=True):
        pai = modelos_ref.get(id_pai)
        original = auditoria.loc[id_pai].to_dict()
        if pai is not None:
            if pai["regiao_ajuste"] is not None or pai["escopo"] != "TOTAL":
                raise ValueError("A floresta de referência deve ser compartilhada e TOTAL.")
            ancora = _ancoras_calibracao(pai, painel)
        else:
            if grupo.estado.eq("disponivel").any():
                raise ValueError("Há linhas pontuadas sem a floresta compartilhada.")
            ancora = pd.DataFrame(columns=[*CHAVE, "escore"])
        minimo = configuracao.get("min_datas_calibracao", 10)
        for regiao, teste in grupo.groupby("regiao", sort=True):
            cal = ancora.loc[ancora.regiao.eq(regiao)]
            n_dias = cal.data_utc.nunique()
            coorte = tuple(cal[CHAVE].itertuples(index=False, name=None))
            escores = np.sort(cal.escore.to_numpy(dtype=float))
            hash_calibracao = _assinatura(coorte, escores)
            chave = json.dumps([id_pai, configuracao["id"], regiao, minimo, hash_calibracao])
            id_modelo = f"{configuracao['id']}:{hashlib.sha256(chave.encode('utf-8')).hexdigest()[:24]}"
            if pai is None:
                estado = original["estado_ajuste"]
            elif n_dias < minimo:
                estado = "calibracao_insuficiente"
            else:
                estado = "ajustado"

            n_referencia = int(teste.estado.eq("disponivel").sum())
            n_pontuadas = 0
            out.loc[teste.index, "modelo_id"] = id_modelo
            if estado == "ajustado":
                bundle = {
                    **pai, "modelo_id": id_modelo, "modelo_id_pai": id_pai, "regiao_calibracao": regiao,
                    "configuracao": {**pai["configuracao"], "id": configuracao["id"],
                                     "min_datas_calibracao": minimo},
                    "coorte_calibracao": coorte, "escores_calibracao": escores,
                    "hash_calibracao": hash_calibracao,
                }
                prova = teste[CHAVE].merge(painel, on=CHAVE, how="left", validate="one_to_one", indicator=True)
                if not prova["_merge"].eq("both").all():
                    raise ValueError("A grade pontuada diverge do painel.")
                prova.index = teste.index
                p = pontuar_modelo(bundle, prova)
                np.testing.assert_allclose(teste.escore_anomalia, p.escore_anomalia, atol=1e-12, rtol=0, equal_nan=True)
                if not teste.estado.eq(p.estado).all():
                    raise ValueError("A recalibração alterou a elegibilidade com reserva suficiente.")
                out.loc[teste.index, ["probabilidade_cauda", "sinalizado_p05"]] = (
                    p[["probabilidade_cauda", "sinalizado_p05"]]
                )
                n_pontuadas = int(p.estado.eq("disponivel").sum())
                modelos[id_modelo] = bundle
            elif pai is not None:
                antes_validos = teste.index[teste.estado.eq("disponivel")]
                out.loc[antes_validos, COLUNAS_PONTUACAO[:5]] = np.nan
                out.loc[antes_validos, "sinalizado_p05"] = pd.NA
                out.loc[antes_validos, "estado"] = estado

            registros.append({
                **original, "configuracao_id": configuracao["id"], "modelo_id": id_modelo,
                "modelo_id_pai": id_pai, "regiao_calibracao": regiao,
                "fonte_ajuste": FONTE, "estado_ajuste": estado, "segundos_ajuste": None,
                "data_min_calibracao_utc": cal.data_utc.min() if n_dias else None,
                "data_max_calibracao_utc": cal.data_utc.max() if n_dias else None,
                "n_calibracao": len(cal), "n_dias_calibracao": n_dias,
                "n_regioes_calibracao": int(bool(n_dias)),
                "n_escores_distintos_calibracao": np.unique(escores).size,
                "resolucao_probabilidade_cauda": 1 / len(cal) if len(cal) else np.nan,
                "hash_calibracao": hash_calibracao, "n_prova": len(teste),
                "n_prova_com_cobertura": int(teste.cobertura.eq("observada").sum()),
                "n_prova_elegivel": n_referencia,
                "n_pontuadas": n_pontuadas,
            })
    return out, conferir_cortes(pd.DataFrame(registros)), modelos

