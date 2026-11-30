"""Reconstrói casos naturais e explica as decisões de modelos já publicados."""
from __future__ import annotations

import argparse
import json
import sqlite3
from contextlib import closing
from pathlib import Path

import joblib
import matplotlib.dates as mdates
import numpy as np
import pandas as pd
import sklearn
from matplotlib.backends.backend_agg import FigureCanvasAgg
from matplotlib.figure import Figure

from cloud_telescope.deteccao.atributos import CHAVE
from cloud_telescope.deteccao.modelagem import pontuar_modelo
from cloud_telescope.deteccao.treinar import assinatura
from experiments.validacao_if_v01.dados import Insumos, PASTA, RAIZ, aferir_arquivo, json_ler
from experiments.validacao_if_v01.recalibracao import _ancoras_calibracao

V01 = RAIZ / "outputs/validacao_if/v01"
SAIDA = RAIZ / "outputs/investigacao_if_v02/casos"
LOTES = ("piloto", "sentinelas", "replicacao")
MODOS = ("referencia", "local", "intensidade_dinamica", "compartilhado_calibracao_regional")
LIMITES = (.02, .05, .10)
ROTULOS = ("ABC compartilhado", "ABC regional", "AB compartilhado", "Mesmo ABC, reserva regional")
CORES = ("#183f5e", "#089187", "#8f5036", "#5f5baf")
ANCORA_REGIAO = "ap-northeast-3"
ATRIBUTOS_ABC = ("log_taxa", "delta_log_dia", "dispersao_log_7", "desvio_log15",
                 "prop_udp", "prop_icmp", "hhi_tcp", "hhi_udp", "participacao_escopo")
ATRIBUTOS_CONTEXTO = (
    "taxa_por_sensor", "mediana_taxa_15", "prop_tcp", "distancia_composicao", "ips_distintos",
    "pacotes_tcp", "pacotes_udp", "pacotes_icmp", "pacotes_total",
    "participacao_top_porta_tcp", "participacao_top_porta_udp", "pacotes_porta_udp",
)
ATRIBUTOS = (*ATRIBUTOS_ABC, *ATRIBUTOS_CONTEXTO)


def _bit(serie, desejado):
    return serie.eq(desejado).fillna(False)


def _estado_exclusivo(quadro, modo, modos):
    selecao = _bit(quadro[modo], True)
    for alternativa in modos:
        if alternativa != modo:
            selecao &= _bit(quadro[alternativa], False)
    return selecao


def selecionar(scores, painel):
    """Primeira data por estrato fixo, sem ordenar candidatos pelo escore."""
    avaliados = scores.loc[scores.periodo.eq("retrospectivo")]
    sinais = avaliados.pivot(index=CHAVE, columns="configuracao_id", values="sinalizado_p05").reset_index()
    principal = avaliados.loc[avaliados.configuracao_id.eq("referencia"),
                              [*CHAVE, "sensores", "anomalia_nb2", "cobertura"]]
    atributos = painel[[*CHAVE, "taxa_por_sensor", "mediana_taxa_15"]]
    quadro = sinais.merge(principal, on=CHAVE, validate="one_to_one").merge(
        atributos, on=CHAVE, validate="one_to_one")
    janela = quadro.cobertura.eq("observada")
    q = quadro.loc[janela].sort_values(["data_utc", "regiao", "escopo"]).copy()
    ref, local, ab, recal = MODOS
    exclusivo = _estado_exclusivo(q, ref, MODOS)
    variacao = q.taxa_por_sensor.div(q.mediana_taxa_15).sub(1)
    regras = [
        (ANCORA_REGIAO, "TOTAL", "exclusivo_compartilhado", exclusivo),
        (ANCORA_REGIAO, "TOTAL", "exclusivo_compartilhado_com_taxa_proxima_ao_historico",
         exclusivo & variacao.abs().le(.2) & _bit(q.anomalia_nb2, False)),
        (ANCORA_REGIAO, "TCP", "compartilhado_e_regional", _bit(q[ref], True) & _bit(q[local], True)),
        ("ap-southeast-1", "ICMP", "compartilhado_em_icmp", _bit(q[ref], True)),
        ("ap-northeast-2", "TOTAL", "exclusivo_regional", _estado_exclusivo(q, local, MODOS)),
        ("ap-northeast-1", "TOTAL", "compartilhado_e_regional", _bit(q[ref], True) & _bit(q[local], True)),
        ("ap-southeast-1", "UDP", "exclusivo_regional_em_udp", _estado_exclusivo(q, local, (ref, local, ab))),
    ]
    escolhidas = []
    usados = set()
    for regiao, escopo, estrato, condicao in regras:
        candidatos = q.loc[q.regiao.eq(regiao) & q.escopo.eq(escopo) & condicao]
        for dia in candidatos.data_utc:
            chave = regiao, escopo, dia
            if chave not in usados:
                usados.add(chave)
                escolhidas.append((*chave, estrato, ""))
                break
        else:
            raise ValueError(f"Estrato sem observação elegível: {regiao}/{escopo}/{estrato}.")
    for idx in (0, 4):
        regiao, escopo, dia, _, _ = escolhidas[idx]
        caso = q.loc[q.regiao.eq(regiao) & q.escopo.eq(escopo) & q.data_utc.eq(dia)].iloc[0]
        candidatos = q.loc[q.regiao.eq(regiao) & q.escopo.eq(escopo) & _bit(q.anomalia_nb2, False)].copy()
        for modo in MODOS:
            candidatos = candidatos.loc[_bit(candidatos[modo], False)]
        candidatos["futuro"] = candidatos.data_utc.ge(dia)
        candidatos["weekday_distinto"] = candidatos.data_utc.dt.dayofweek.ne(dia.dayofweek)
        candidatos["diferenca_sensores"] = candidatos.sensores.sub(caso.sensores).abs()
        candidatos["distancia"] = candidatos.data_utc.sub(dia).abs()
        candidatos = candidatos.sort_values(["futuro", "weekday_distinto", "diferenca_sensores", "distancia", "data_utc"])
        controle = next((d for d in candidatos.data_utc if (regiao, escopo, d) not in usados), None)
        if controle is None:
            raise ValueError(f"Sem comparação negativa do caso {idx+1}.")
        usados.add((regiao, escopo, controle))
        escolhidas.append((regiao, escopo, controle, "comparacao_descritiva_sem_alertas", f"C{idx+1:02d}"))
    result = pd.DataFrame(escolhidas, columns=[*CHAVE, "estrato", "caso_referencia"])
    result.insert(0, "caso_id", [f"C{i:02d}" for i in range(1, len(result)+1)])
    return result


class Arquivo:
    """Lê somente os componentes necessários dos resultados assinados."""
    def __init__(self):
        self.ins = Insumos(json_ler(PASTA / "config.json"))
        self.fontes = dict(self.ins.assinaturas)
        pre = V01 / "pre_registro.json"
        identidade = json_ler(pre)["identidade"]
        self.fontes[pre.relative_to(RAIZ).as_posix()] = assinatura(pre)
        scores, indices, cortes = [], [], []
        for lote in LOTES:
            origem = V01 / lote
            manifesto = origem / "manifesto.json"
            m = json_ler(manifesto)
            if m["identidade"] != identidade:
                raise ValueError("Identidade experimental divergente da v01.")
            self.fontes[manifesto.relative_to(RAIZ).as_posix()] = assinatura(manifesto)
            s = self.conferir(origem / "pontuacoes.csv", m["sha256"]["pontuacoes.csv"])
            c = self.conferir(origem / "cortes_temporais.csv", m["sha256"]["cortes_temporais.csv"])
            i = self.conferir(origem / "modelos_novos_manifesto.csv", m["sha256"]["modelos_novos_manifesto.csv"])
            scores.append(pd.read_csv(s, low_memory=False))
            cortes.append(pd.read_csv(c, usecols=[
                "modelo_id", "data_max_treino_utc", "data_min_calibracao_utc", "data_max_calibracao_utc",
                "n_calibracao", "corte_temporal_ok", "atributos",
            ], low_memory=False))
            indices.append(pd.read_csv(i).assign(base=origem))
        i = self.ins.f22 / "modelos_manifesto.csv"
        self.conferir(i, self.ins.manifesto["resultados"][i.name])
        self.ins.indice = pd.read_csv(i).set_index("modelo_id", verify_integrity=True)
        self.indice_novos = pd.concat(indices, ignore_index=True).drop_duplicates("modelo_id").set_index("modelo_id")
        self.cortes = pd.concat(cortes, ignore_index=True).drop_duplicates().set_index("modelo_id", verify_integrity=True)
        self.cache, self.reservas = {}, {}
        s = pd.concat(scores, ignore_index=True)
        self.scores = s.loc[s.configuracao_id.isin(MODOS)].copy()
        self.scores["data_utc"] = pd.to_datetime(self.scores.data_utc)
        if self.scores.duplicated([*CHAVE, "configuracao_id"]).any():
            raise ValueError("Chaves duplicadas no arquivo de pontuações.")
        for c in ("sinalizado_p05", "anomalia_nb2", "anomalia_simples"):
            self.scores[c] = self.scores[c].astype("boolean")
        self.painel = self.ins.painel
        self.base_utc = self.painel.assign(data_utc=self.painel.data_utc.dt.strftime("%Y-%m-%d"))

    def conferir(self, arquivo, esperado):
        aferir_arquivo(arquivo, esperado)
        self.fontes[arquivo.relative_to(RAIZ).as_posix()] = esperado
        return arquivo

    def obter(self, id_, pai=None, regiao=None):
        if id_ in self.cache:
            return self.cache[id_]
        if pd.notna(pai):
            modelo_pai = self.obter(pai)
            if pai not in self.reservas:
                self.reservas[pai] = _ancoras_calibracao(modelo_pai, self.base_utc)
            a = self.reservas[pai]
            regional = np.sort(a.loc[a.regiao.eq(regiao), "escore"].to_numpy(dtype=float))
            m = {**modelo_pai, "modelo_id": id_, "escores_calibracao": regional}
        elif id_ in self.ins.indice.index:
            linha = self.ins.indice.loc[id_]
            m = self.ins.modelo_historico(id_)
            self.fontes[(self.ins.f22 / linha.arquivo).relative_to(RAIZ).as_posix()] = linha.sha256
        else:
            linha = self.indice_novos.loc[id_]
            if linha.scikit_learn != sklearn.__version__:
                raise RuntimeError(f"Versão divergente para {id_}.")
            p = self.conferir(linha.base / linha.arquivo, linha.sha256)
            m = joblib.load(p)
        if m["modelo_id"] != id_:
            raise ValueError(f"Identificador carregado divergente: {id_}.")
        self.cache[id_] = m
        return m


def cruzamento_calibracao(escore, reserva, alpha):
    """A regra v01 conta escores maiores ou iguais. O limite é estrito."""
    n = len(reserva)
    if n == 0:
        raise ValueError("Reserva sem escores.")
    k = int(np.floor(n * alpha))
    borda = float(reserva[n - k - 1])
    p = float((n - np.searchsorted(reserva, escore, side="left")) / n)
    return borda, p, bool(escore > borda)


def _decisoes(conta, pontos):
    colunas = [
        *CHAVE, "configuracao_id", "modelo_id", "modelo_id_pai", "periodo", "inicio_bloco_utc", "estado",
        "escore_anomalia", "probabilidade_cauda", "sinalizado_p05", "anomalia_nb2", "anomalia_simples",
        "pi90_nb_lo", "pi90_nb_hi",
    ]
    decisoes = conta.scores[colunas].merge(pontos[[*CHAVE]].drop_duplicates(), on=CHAVE, validate="many_to_one")
    for coluna in ("limiar_bruto_p02", "limiar_bruto_p05", "limiar_bruto_p10", "n_calibracao",
                   "empates_no_ponto", "escore_reproduzido"):
        decisoes[coluna] = np.nan
    for c in ("alerta_p02", "alerta_p10", "cronologia_verificada"):
        decisoes[c] = pd.array([pd.NA] * len(decisoes), dtype="boolean")
    for c in ("atributos_modelo", "fim_treino_utc", "inicio_reserva_utc", "fim_reserva_utc"):
        decisoes[c] = ""
    for (modelo_id, regiao), fatia in decisoes.loc[decisoes.estado.eq("disponivel")].groupby(["modelo_id", "regiao"]):
        m = conta.obter(modelo_id, fatia.iloc[0].modelo_id_pai, regiao)
        reserva = m["escores_calibracao"]
        corte = conta.cortes.loc[modelo_id]
        if len(reserva) != corte.n_calibracao or not (
            corte.corte_temporal_ok and corte.data_max_treino_utc < corte.data_min_calibracao_utc
            <= corte.data_max_calibracao_utc < fatia.inicio_bloco_utc.min()
        ):
            raise ValueError(f"Reserva, suporte ou cronologia divergente para {modelo_id}.")
        prova = fatia[CHAVE].merge(conta.painel, on=CHAVE, validate="one_to_one")
        recriados = pontuar_modelo(m, prova)
        np.testing.assert_allclose(recriados.escore_anomalia, fatia.escore_anomalia, atol=1e-12, rtol=0)
        np.testing.assert_allclose(recriados.probabilidade_cauda, fatia.probabilidade_cauda, atol=1e-12, rtol=0)
        decisoes.loc[fatia.index, "escore_reproduzido"] = recriados.escore_anomalia.to_numpy()
        decidido = {}
        for alpha, suf in zip(LIMITES, ("p02", "p05", "p10"), strict=True):
            medidas = [cruzamento_calibracao(x, reserva, alpha) for x in recriados.escore_anomalia]
            decisoes.loc[fatia.index, "limiar_bruto_" + suf] = [x[0] for x in medidas]
            decidido[suf] = [x[2] for x in medidas]
            if suf != "p05":
                decisoes.loc[fatia.index, "alerta_" + suf] = decidido[suf]
        np.testing.assert_array_equal(decidido["p05"], fatia.sinalizado_p05.astype(bool))
        decisoes.loc[fatia.index, "n_calibracao"] = len(reserva)
        decisoes.loc[fatia.index, "empates_no_ponto"] = [
            int(np.count_nonzero(reserva == v)) for v in recriados.escore_anomalia
        ]
        decisoes.loc[fatia.index, "cronologia_verificada"] = True
        decisoes.loc[fatia.index, "atributos_modelo"] = "|".join(m["atributos"])
        decisoes.loc[fatia.index, "fim_treino_utc"] = corte.data_max_treino_utc
        decisoes.loc[fatia.index, "inicio_reserva_utc"] = corte.data_min_calibracao_utc
        decisoes.loc[fatia.index, "fim_reserva_utc"] = corte.data_max_calibracao_utc
    return decisoes.sort_values([*CHAVE, "configuracao_id"])


def _contextos(casos, painel):
    blocos = []
    for r in casos.itertuples(index=False):
        q = painel.loc[painel.regiao.eq(r.regiao) & painel.escopo.eq(r.escopo) & painel.data_utc.between(
            r.data_utc - pd.Timedelta(days=15), r.data_utc + pd.Timedelta(days=14))].copy()
        q["deslocamento_dias"] = (q.data_utc - r.data_utc).dt.days
        q["caso_id"] = r.caso_id
        globais = painel.loc[painel.regiao.eq(r.regiao) & painel.escopo.eq("TOTAL") &
                             painel.data_utc.isin(q.data_utc), ["data_utc", "prop_udp", "prop_tcp", "prop_icmp"]]
        q = q.merge(globais.rename(columns={c: f"regional_{c}" for c in ("prop_tcp", "prop_udp", "prop_icmp")}),
                    on="data_utc", validate="one_to_one")
        col = ["caso_id", *CHAVE, "deslocamento_dias", "cobertura", "sensores", "pacotes", *ATRIBUTOS,
               "regional_prop_tcp", "regional_prop_udp", "regional_prop_icmp"]
        blocos.append(q[col])
    return pd.concat(blocos, ignore_index=True)


def _historico(contexto, decisoes):
    chaves_caso = contexto.loc[contexto.deslocamento_dias.eq(0), ["caso_id", *CHAVE]]
    pre = contexto.loc[contexto.deslocamento_dias.lt(0) & contexto.cobertura.eq("observada")]
    parte = contexto.loc[contexto.deslocamento_dias.eq(0)].set_index("caso_id")
    cols = ["sensores", "pacotes", *ATRIBUTOS, "regional_prop_tcp", "regional_prop_udp", "regional_prop_icmp"]
    vars_usadas = decisoes.merge(chaves_caso, on=CHAVE, validate="many_to_many").groupby("caso_id").atributos_modelo.agg(
        lambda values: {nome for valor in values for nome in valor.split("|") if nome})
    linhas = []
    for caso, valor in parte.iterrows():
        inicio = pre.loc[pre.caso_id.eq(caso)]
        for campo in cols:
            ant = inicio[campo].dropna().astype(float)
            atual = valor[campo]
            mediana = float(ant.median()) if len(ant) else np.nan
            dif = float(atual) - mediana if pd.notna(atual) else np.nan
            linhas.append({
                "caso_id": caso, "atributo": campo, "usado_em_algum_if": campo in vars_usadas.get(caso, set()),
                "valor": atual, "n_anteriores": len(ant), "mediana_anteriores": mediana,
                "q25_anteriores": float(ant.quantile(.25)) if len(ant) else np.nan,
                "q75_anteriores": float(ant.quantile(.75)) if len(ant) else np.nan, "diferenca": dif,
                "fracao_anteriores_menor_ou_igual": float(ant.le(atual).mean()) if len(ant) and pd.notna(atual) else np.nan,
            })
    return pd.DataFrame(linhas)


def _bancos(casos, contexto):
    regional = RAIZ / "outputs/analise_regional/regional.sqlite"
    arquivos = RAIZ / "outputs/completo/auditoria/auditoria.sqlite"
    sql_portas = """
    SELECT protocolo, porta, SUM(pacotes), SUM(tcp_syn)
      FROM portas_diarias
     WHERE regiao=? AND dia=? AND protocolo=?
       AND porta BETWEEN 0 AND 65535
     GROUP BY protocolo, porta
     ORDER BY SUM(pacotes) DESC, porta
    """
    sql_flags = """
    SELECT COUNT(*), SUM(tcp), SUM(syn), SUM(synack), SUM(rst), SUM(rstack), SUM(ipv6)
      FROM por_hora WHERE hora_epoch >= ? AND hora_epoch < ? AND regiao = ?
    """
    sql_porta_contexto = """
    SELECT dia, SUM(pacotes) FROM portas_diarias
     WHERE regiao=? AND dia BETWEEN ? AND ? AND protocolo=? AND porta=?
     GROUP BY dia ORDER BY dia
    """
    portas, flags, trilha_porta = [], [], []
    osaka_focais = casos.loc[casos.regiao.eq(ANCORA_REGIAO) & casos.escopo.eq("TOTAL")
                              & casos.caso_referencia.eq("")]
    with closing(sqlite3.connect(regional.resolve().as_uri() + "?mode=ro", uri=True)) as con, closing(
        sqlite3.connect(arquivos.resolve().as_uri() + "?mode=ro", uri=True)
    ) as audit:
        for db in (con, audit):
            db.execute("PRAGMA query_only = ON")
        for c in casos.itertuples(index=False):
            dia = c.data_utc.date().isoformat()
            q = contexto.loc[contexto.caso_id.eq(c.caso_id) & contexto.deslocamento_dias.eq(0)].iloc[0]
            for protocolo in ("TCP", "UDP"):
                rows = list(con.execute(sql_portas, (c.regiao, dia, protocolo)))
                denominador = sum(r[2] for r in rows)
                total = q[f"pacotes_{protocolo.lower()}"]
                for pos, (tipo, porta, n, syn) in enumerate(rows[:3], 1):
                    portas.append({
                        "caso_id": c.caso_id, "regiao": c.regiao, "data_utc": dia, "protocolo": tipo, "posicao": pos,
                        "porta_destino": porta, "pacotes": n, "pacotes_protocolo": int(total),
                        "pacotes_protocolo_porta_valida": denominador,
                        "fracao_entre_portas_validas": n / denominador,
                        "syn_sem_ack": syn if tipo == "TCP" else None,
                    })
                if rows and protocolo == "UDP" and c.caso_id in set(osaka_focais.caso_id):
                    # A porta líder do dia serve para descrever a série local, sem exame dos PCAPs.
                    id_porta = rows[0][1]
                    faixa = contexto.loc[contexto.caso_id.eq(c.caso_id)]
                    de, ate = faixa.data_utc.min().date().isoformat(), faixa.data_utc.max().date().isoformat()
                    valores = dict(con.execute(sql_porta_contexto, (c.regiao, de, ate, protocolo, id_porta)))
                    for t in faixa.itertuples(index=False):
                        nome_dia = t.data_utc.date().isoformat()
                        n = valores.get(nome_dia, 0) if t.cobertura == "observada" else None
                        den = t.pacotes_porta_udp
                        trilha_porta.append({
                            "caso_id": c.caso_id, "regiao": c.regiao, "data_utc": nome_dia,
                            "porta_destino": id_porta, "cobertura": t.cobertura, "pacotes_porta": n,
                            "pacotes_udp_porta_valida": den,
                            "fracao_entre_portas_validas": n / den if n is not None and pd.notna(den) and den > 0 else None,
                        })
            h = int(c.data_utc.tz_localize("UTC").timestamp()) // 3600
            n, tcp, syn, synack, rst, rstack, ipv6 = audit.execute(sql_flags, (h, h + 24, c.regiao)).fetchone()
            conferido = bool(n and ipv6 == 0 and tcp == q.pacotes_tcp)
            flags.append({
                "caso_id": c.caso_id, "regiao": c.regiao, "data_utc": dia, "horas_com_registro": n,
                "tcp_auditoria": tcp, "tcp_regional": int(q.pacotes_tcp), "ipv6_auditoria": ipv6,
                "denominador_conferido": conferido, "syn_sem_ack": syn, "syn_ack": synack,
                "rst_total": rst, "rst_ack_subset": rstack,
                "fracao_syn_sem_ack_tcp": syn / tcp if tcp else None,
                "fracao_syn_ack_tcp": synack / tcp if tcp else None,
                "fracao_rst_tcp": rst / tcp if tcp else None,
            })
    consultas = {
        "regional.sqlite": {
            "caminho": regional.relative_to(RAIZ).as_posix(), "bytes": regional.stat().st_size,
            "mtime_ns": regional.stat().st_mtime_ns, "sql": [" ".join(s.split()) for s in (sql_portas, sql_porta_contexto)],
        },
        "auditoria.sqlite": {
            "caminho": arquivos.relative_to(RAIZ).as_posix(), "bytes": arquivos.stat().st_size,
            "mtime_ns": arquivos.stat().st_mtime_ns, "sql": [" ".join(sql_flags.split())],
        },
    }
    return pd.DataFrame(portas), pd.DataFrame(flags), pd.DataFrame(trilha_porta), consultas


def _sensibilidade(casos, conta, decisoes):
    filas = []
    grupos = {
        "nivel_dinamica_AB": ("log_taxa", "delta_log_dia", "dispersao_log_7", "desvio_log15"),
        "partes_protocolos": ("prop_udp", "prop_icmp"),
        "concentracao_portas_HHI": ("hhi_tcp", "hhi_udp"),
        "estrutura_C": ("prop_udp", "prop_icmp", "hhi_tcp", "hhi_udp"),
    }
    focais = casos.loc[casos.regiao.eq(ANCORA_REGIAO) & casos.escopo.eq("TOTAL") & casos.caso_referencia.eq("")]
    for c in focais.itertuples(index=False):
        base = conta.painel.loc[conta.painel.regiao.eq(c.regiao) & conta.painel.escopo.eq(c.escopo)]
        observado = base.loc[base.data_utc.eq(c.data_utc)]
        fatia = decisoes.loc[decisoes.regiao.eq(c.regiao) & decisoes.escopo.eq(c.escopo) & decisoes.data_utc.eq(c.data_utc)]
        ref = fatia.loc[fatia.configuracao_id.eq("referencia")].iloc[0]
        recal = fatia.loc[fatia.configuracao_id.eq(MODOS[3])].iloc[0]
        modelo = conta.obter(ref.modelo_id)
        m_local = conta.obter(recal.modelo_id, recal.modelo_id_pai, c.regiao)
        datas = conta.reservas[ref.modelo_id].loc[conta.reservas[ref.modelo_id].regiao.eq(c.regiao), "data_utc"]
        doadores = base.loc[base.data_utc.isin(pd.to_datetime(datas))]
        if doadores.data_utc.max() >= c.data_utc or len(doadores) != len(m_local["escores_calibracao"]):
            raise ValueError("Doadores fora da reserva regional anterior.")
        for nome, campos in {"observado": (), **grupos}.items():
            substituicoes = pd.concat([observado] * len(doadores), ignore_index=True)
            for col in campos:
                substituicoes[col] = doadores[col].to_numpy()
            a = pontuar_modelo(modelo, substituicoes)
            b = pontuar_modelo(m_local, substituicoes)
            np.testing.assert_allclose(a.escore_anomalia, b.escore_anomalia, rtol=0, atol=1e-12)
            for i, d in enumerate(doadores.data_utc):
                filas.append({
                    "caso_id": c.caso_id, "regiao": c.regiao, "data_utc": c.data_utc,
                    "modelo_id": ref.modelo_id, "data_doador_utc": d, "familia_substituida": nome,
                    "atributos_substituidos": "|".join(campos),
                    "escore_anomalia": a.escore_anomalia.iloc[i],
                    "delta_escore_vs_observado": a.escore_anomalia.iloc[i] - ref.escore_reproduzido,
                    "cauda_conjunta": a.probabilidade_cauda.iloc[i], "cauda_regional": b.probabilidade_cauda.iloc[i],
                    "alerta_p05_conjunto": bool(a.sinalizado_p05.iloc[i]),
                    "alerta_p05_regional": bool(b.sinalizado_p05.iloc[i]),
                })
    return pd.DataFrame(filas)


def _interpreta(casos, contexto, historico, decisoes, portas, flags):
    linhas = []
    for c in casos.itertuples(index=False):
        q = contexto.loc[contexto.caso_id.eq(c.caso_id) & contexto.deslocamento_dias.eq(0)].iloc[0]
        h = historico.loc[historico.caso_id.eq(c.caso_id)].set_index("atributo")
        d = decisoes.loc[decisoes.regiao.eq(c.regiao) & decisoes.escopo.eq(c.escopo) & decisoes.data_utc.eq(c.data_utc)]
        p = portas.loc[portas.caso_id.eq(c.caso_id) & portas.posicao.eq(1)]
        f = flags.loc[flags.caso_id.eq(c.caso_id)].iloc[0]
        variacao = float(q.taxa_por_sensor / q.mediana_taxa_15 - 1)
        saida = {
            "caso_id": c.caso_id, "regiao": c.regiao, "escopo": c.escopo, "data_utc": c.data_utc,
            "estrato": c.estrato, "caso_referencia": c.caso_referencia,
            "pacotes": int(q.pacotes), "sensores": int(q.sensores), "taxa_por_sensor": q.taxa_por_sensor,
            "mediana_taxa_15": q.mediana_taxa_15, "desvio_percentual_taxa": 100*variacao,
            "participacao_udp": q.regional_prop_udp, "mediana_participacao_udp": h.at["regional_prop_udp", "mediana_anteriores"],
            "participacao_icmp": q.regional_prop_icmp, "mediana_participacao_icmp": h.at["regional_prop_icmp", "mediana_anteriores"],
            "hhi_udp": q.hhi_udp, "mediana_hhi_udp": h.at["hhi_udp", "mediana_anteriores"],
            "ips_distintos_regiao": int(q.ips_distintos), "mediana_ips_distintos": h.at["ips_distintos", "mediana_anteriores"],
            "modelos_com_alerta": "|".join(d.loc[_bit(d.sinalizado_p05, True), "configuracao_id"]),
            "nb2_alerta": bool(d.anomalia_nb2.dropna().iloc[0]) if d.anomalia_nb2.notna().any() else None,
            "limite_exposicao": "sensores identificados; horas efetivas por sensor não disponíveis nesta série",
            "rotulo_natural": "sem_revisao_independente",
        }
        taxa = (f"{q.taxa_por_sensor:.1f} pacotes/sensor em {int(q.sensores)} sensores, "
                f"mediana prévia {q.mediana_taxa_15:.1f} ({100*variacao:+.1f}%).")
        estrutura = (f"UDP {100*q.regional_prop_udp:.1f}% (mediana histórica "
                     f"{100*h.at['regional_prop_udp','mediana_anteriores']:.1f}%), "
                     f"ICMP {100*q.regional_prop_icmp:.1f}% (mediana histórica "
                     f"{100*h.at['regional_prop_icmp','mediana_anteriores']:.1f}%).")
        if c.escopo == "TOTAL":
            udp = p.loc[p.protocolo.eq("UDP")].iloc[0]
            estrutura += (f" HHI UDP {q.hhi_udp:.4f} (mediana {h.at['hhi_udp','mediana_anteriores']:.4f}); "
                          f"porta {udp.porta_destino} com {100*udp.fracao_entre_portas_validas:.1f}% dos UDP com porta válida.")
        elif c.escopo == "TCP" and f.denominador_conferido:
            estrutura += (f" TCP: {100*f.fracao_syn_sem_ack_tcp:.1f}% SYN sem ACK, "
                          f"{100*f.fracao_rst_tcp:.1f}% com RST.")
        elif c.escopo in {"ICMP", "UDP"}:
            mediana_escopo = h.at["participacao_escopo", "mediana_anteriores"]
            estrutura += (f" A fração do próprio escopo foi {100*q.participacao_escopo:.1f}% "
                          f"ante {100*mediana_escopo:.1f}% no histórico.")
        dtext = (f" Alertas P5: {saida['modelos_com_alerta'] or 'nenhum dos métodos disponíveis'}. "
                 "O contexto descreve tráfego agregado e deixa em aberto mudanças de cobertura por hora ou de composição de origens.")
        saida["interpretacao"] = taxa + " " + estrutura + dtext
        linhas.append(saida)
    return pd.DataFrame(linhas)


def _graficos(saida, casos, contexto, decisoes, portas_contexto):
    pasta = saida / "graficos"
    pasta.mkdir(exist_ok=True)
    for c in casos.itertuples(index=False):
        q = contexto.loc[contexto.caso_id.eq(c.caso_id)].sort_values("data_utc")
        d = decisoes.loc[decisoes.regiao.eq(c.regiao) & decisoes.escopo.eq(c.escopo) & decisoes.data_utc.isin(q.data_utc)]
        trajetoria = portas_contexto.loc[portas_contexto.caso_id.eq(c.caso_id)]
        fig = Figure(figsize=(10.8, 8.1), layout="constrained")
        FigureCanvasAgg(fig)
        a, b, e, v = fig.subplots(4, 1, sharex=True)
        a.plot(q.data_utc, q.taxa_por_sensor, color=CORES[0], label="Taxa observada")
        a.plot(q.data_utc, q.mediana_taxa_15, color="#79888e", linestyle="--", label="Mediana móvel pré-15")
        r = d.loc[d.configuracao_id.eq("referencia") & _bit(d.sinalizado_p05, True)].merge(
            q[["data_utc", "taxa_por_sensor"]], on="data_utc")
        a.scatter(r.data_utc, r.taxa_por_sensor, color=CORES[2], marker="^", s=30, label="Alerta ABC compartilhado")
        a.set_ylabel("Pacotes/sensor")
        a.legend(loc="upper left", fontsize=8, ncol=3, frameon=False)
        for name, color in zip(("TCP", "UDP", "ICMP"), CORES[:3], strict=True):
            b.plot(q.data_utc, q[f"regional_prop_{name.lower()}"] * 100, label=name, color=color)
        if not trajetoria.empty:
            b.plot(pd.to_datetime(trajetoria.data_utc), trajetoria.fracao_entre_portas_validas * 100,
                   color=CORES[3], linestyle="--", label=f"UDP/{trajetoria.porta_destino.iloc[0]} (entre UDP com porta)")
        b.set_ylabel("Participação (%)")
        b.legend(loc="upper left", fontsize=8, ncol=4, frameon=False)
        comum = d.loc[d.configuracao_id.eq("referencia")].sort_values("data_utc")
        e.plot(comum.data_utc, comum.escore_anomalia, color=CORES[0], label="Escore ABC compartilhado")
        e.step(comum.data_utc, comum.limiar_bruto_p05, where="post", color=CORES[2], label="Limiar bruto, reserva conjunta")
        rec = d.loc[d.configuracao_id.eq(MODOS[3])].sort_values("data_utc")
        if not rec.empty:
            e.step(rec.data_utc, rec.limiar_bruto_p05, where="post", color=CORES[3], label="Limiar, mesma floresta com reserva regional")
        e.set_ylabel("Escore IF")
        e.legend(loc="upper left", fontsize=8, frameon=False)
        for modo, label, color in zip(MODOS, ROTULOS, CORES, strict=True):
            linha = d.loc[d.configuracao_id.eq(modo)].sort_values("data_utc")
            if not linha.empty:
                v.plot(linha.data_utc, linha.probabilidade_cauda*100, label=label, color=color)
        v.axhline(5, color="#b34d35", ls="--", lw=.9)
        v.set_ylabel("Cauda empírica (%)")
        v.legend(loc="upper left", fontsize=8, ncol=2, frameon=False)
        for ax in (a, b, e, v):
            ax.axvline(c.data_utc, color="#65747c", lw=1, alpha=.75, ls=":")
            ax.grid(axis="y", alpha=.25)
            ax.spines[["top", "right"]].set_visible(False)
        v.xaxis.set_major_locator(mdates.DayLocator(interval=5))
        v.xaxis.set_major_formatter(mdates.DateFormatter("%d/%m"))
        v.set_xlabel("Data UTC · valores ausentes preservados")
        fig.suptitle(f"{c.caso_id} · {c.regiao} · {c.escopo} · {c.data_utc:%d/%m/%Y}", fontsize=15)
        fig.savefig(pasta / f"{c.caso_id}.png", dpi=155, facecolor="white")


def executar(saida):
    conta = Arquivo()
    casos = selecionar(conta.scores, conta.painel)
    contexto = _contextos(casos, conta.painel)
    decisoes = _decisoes(conta, contexto)
    atributos = _historico(contexto, decisoes)
    portas, flags, serie_porta, sqlite = _bancos(casos, contexto)
    sensibilidade = _sensibilidade(casos, conta, decisoes)
    casos_interp = _interpreta(casos, contexto, atributos, decisoes, portas, flags)
    centrais = decisoes.merge(casos[[*CHAVE, "caso_id"]], on=CHAVE, validate="many_to_one")
    alt = sensibilidade.groupby(["caso_id", "familia_substituida"], as_index=False).agg(
        n_doadores=("data_doador_utc", "size"), mediana_delta_escore=("delta_escore_vs_observado", "median"),
        q25_delta_escore=("delta_escore_vs_observado", lambda s:s.quantile(.25)),
        q75_delta_escore=("delta_escore_vs_observado", lambda s:s.quantile(.75)),
        alertas_conjuntos=("alerta_p05_conjunto", "sum"), alertas_regionais=("alerta_p05_regional", "sum"),
    )
    saida.mkdir(parents=True, exist_ok=True)
    dados = {
        "casos": casos_interp, "decisoes": centrais, "contexto": contexto, "contexto_decisoes": decisoes,
        "atributos": atributos, "portas": portas, "flags_tcp": flags, "porta_lider_osaka": serie_porta,
        "sensibilidade_osaka": sensibilidade, "sensibilidade_osaka_resumo": alt,
    }
    for nome, tab in dados.items():
        tab.to_csv(saida / (nome + ".csv"), index=False, lineterminator="\n", date_format="%Y-%m-%d")
    _graficos(saida, casos, contexto, decisoes, serie_porta)
    registro = {
        "versao": "investigacao_if.v02.casos.v1", "n_casos": len(casos), "n_controles": int(casos.caso_referencia.ne("").sum()),
        "n_regioes": int(casos.regiao.nunique()), "escopos": sorted(casos.escopo.unique()),
        "n_decisoes_centrais_reproduzidas": int(centrais.escore_reproduzido.notna().sum()),
        "n_decisoes_contexto_reproduzidas": int(decisoes.escore_reproduzido.notna().sum()),
        "n_denominadores_tcp_conferidos": int(flags.denominador_conferido.sum()),
        "selecao": "Primeira data de cada estrato predefinido. Comparações negativas no mesmo escopo e região, preferindo dias anteriores, mesmo dia da semana, exposição semelhante e proximidade. Podem ocorrer controles posteriores no mesmo mês, apenas descritivos.",
        "sensibilidade": "Substituição de famílias no vetor do dia pelos valores reais de cada doador da reserva regional anterior. Mesmas árvores e limites. Pode misturar atributos que no tráfego seriam dependentes e não identifica causa.",
        "observaveis": "Flags de auditoria são agregadas pelo carimbo UTC. RST com ACK pertence à contagem RST. IPs distintos são totais regionais. Portas são destinos numéricos, sem inferência sobre aplicação ou intencionalidade.",
        "saidas_sha256": {p.relative_to(saida).as_posix(): assinatura(p) for p in sorted(saida.rglob("*")) if p.is_file() and p.name!="resumo.json"},
        "fontes_sha256": conta.fontes,
        "sqlite_somente_leitura": sqlite,
        "comando": "python -B -m experiments.investigacao_if_v02.casos",
    }
    (saida / "resumo.json").write_text(json.dumps(registro, ensure_ascii=False, indent=2)+"\n",encoding="utf-8")
    print(json.dumps({k:registro[k] for k in ("n_casos","n_controles","n_regioes","escopos",
                                             "n_decisoes_centrais_reproduzidas","n_decisoes_contexto_reproduzidas")},ensure_ascii=False))


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--saida", type=Path, default=SAIDA)
    executar(p.parse_args().saida.resolve())


if __name__ == "__main__":
    main()

