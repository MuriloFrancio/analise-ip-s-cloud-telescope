"""Build the daily v03 research view from signed v01, v02 and Fase 2.1 artifacts."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd

from cloud_telescope.deteccao.atributos import CHAVE, selecionar_colunas
from cloud_telescope.deteccao.treinar import assinatura
from experiments.investigacao_if_v02.rede import FASES, ler_assinados
from experiments.validacao_if_v01.dados import Insumos, RAIZ, aferir_arquivo, json_ler

CODIGO = Path(__file__).resolve().parent
SAIDA = RAIZ / "outputs/investigacao_if_v03"
V01 = RAIZ / "outputs/validacao_if/v01"
V02 = RAIZ / "outputs/investigacao_if_v02"
PRINCIPAL = "candidato_abc28_local_p5"
CONJUNTO = "abc28_conjunto_p5"
ESCOPOS = ("TOTAL", "TCP", "UDP", "ICMP")
HISTORICOS = {"referencia": "historico_abc", "intensidade_dinamica": "historico_ab", "local": "historico_regional"}
GRUPOS = dict.fromkeys([PRINCIPAL, CONJUNTO, "historico_abc", "historico_regional"], "ABC") | {"historico_ab":"AB"}
ROTULOS = {
    PRINCIPAL: "ABC28 · reserva regional (+1)", CONJUNTO: "ABC28 · reserva conjunta (+1)",
    "historico_ab": "AB compartilhado · histórico", "historico_abc": "ABC compartilhado · histórico",
    "historico_regional": "ABC regional · histórico",
}
ATRIBUTOS = [
    "cobertura", "pacotes", "sensores", "taxa_por_sensor", "mediana_taxa_15", "desvio_relativo_taxa",
    "log_taxa", "mediana_log15", "desvio_log15", "delta_log_dia", "dispersao_log_7",
    "prop_tcp", "prop_udp", "prop_icmp", "prop_outros", "participacao_escopo", "hhi_tcp", "hhi_udp",
    "distancia_composicao", "ips_distintos", "participacao_top_porta_tcp", "participacao_top_porta_udp",
]
CORTES = ["inicio_bloco_utc", "fim_bloco_utc", "fim_treino_utc", "inicio_reserva_utc", "fim_reserva_utc"]
CAMPOS_DECISAO = [
    *CHAVE, "configuracao_id", "versao_fonte", "modelo_id", "periodo", "escore_anomalia", "cauda",
    "alerta", "estado_decisao", "corte_estrito", "n_reserva", *CORTES, "atributos_modelo",
]


@dataclass
class Dados:
    series: pd.DataFrame
    decisoes: pd.DataFrame
    candidato_sementes: pd.DataFrame
    fontes: dict[str, str]
    configuracao: dict


def ler_v02(relativo, **kwargs):
    arquivo = V02 / relativo
    mf = json_ler(V02 / "manifesto.json")
    esperado = mf["saidas_sha256"][relativo]
    aferir_arquivo(arquivo, esperado)
    return pd.read_csv(arquivo, low_memory=False, float_precision="round_trip", **kwargs), esperado


def periodo_calendario(datas):
    return pd.Series(np.select(
        [datas.lt("2023-12-01"), datas.lt("2024-02-01"), datas.lt("2024-03-01")],
        ["historico", "desenvolvimento", "retrospectivo"], default="marco_parcial",
    ), index=datas.index)


def verificar_candidato(q):
    keys = [*CHAVE, "semente"]
    if q.duplicated(keys).any() or set(q.escopo) != {"TOTAL"} or set(q.semente) != {42, 711, 2027}:
        raise ValueError("Chaves, escopo ou sementes do candidato divergiram.")
    if len(q) != 26 * 91 * 3 or not q.groupby(CHAVE).semente.nunique().eq(3).all():
        raise ValueError("A grade do candidato deve ser idêntica nas três sementes.")
    disp = q.estado_decisao.eq("disponivel")
    if not q.alerta.notna().eq(disp).all() or not q.loc[disp, "n_reserva"].ge(19).all():
        raise ValueError("Decisão presente fora da resolução ou do estado disponível.")
    alvo = q.loc[disp]
    if not alvo.cauda.le(.05).eq(alvo.alerta.astype(bool)).all():
        raise ValueError("A decisão P5 diverge da cauda publicada.")
    if not alvo.escore_anomalia.gt(alvo.corte_estrito).eq(alvo.alerta.astype(bool)).all():
        raise ValueError("A decisão diverge da borda estrita da reserva.")
    pos = alvo.cauda * (alvo.n_reserva + 1)
    arredondada = pos.round()
    if not ((pos-arredondada).abs().le(1e-10) & arredondada.between(1, alvo.n_reserva+1)).all():
        raise ValueError("A cauda corrigida saiu da resolução amostral.")
    if not q.periodo.eq(periodo_calendario(q.data_utc)).all():
        raise ValueError("O período do candidato diverge do calendário UTC.")
    return q.assign(alerta=q.alerta.astype("boolean"))


def _validar_datas(q):
    b = q.loc[q.alerta.notna()]
    ordem = (b.fim_treino_utc.lt(b.inicio_reserva_utc) & b.inicio_reserva_utc.le(b.fim_reserva_utc)
             & b.fim_reserva_utc.lt(b.inicio_bloco_utc) & b.data_utc.ge(b.inicio_bloco_utc)
             & b.data_utc.le(b.fim_bloco_utc))
    if not ordem.all():
        raise ValueError("A janela de decisão contém sobreposição temporal ou desalinhamento do dia.")


def _candidato(fontes, manifesto):
    path = "candidato/pontuacoes_testes_sementes.csv"
    todas, digest = ler_v02(path)
    fontes[(V02/path).relative_to(RAIZ).as_posix()] = digest
    todas = verificar_candidato(todas)
    path = "calibracao/janelas.csv"
    cortes, digest = ler_v02(path)
    fontes[(V02/path).relative_to(RAIZ).as_posix()] = digest
    cortes = cortes.loc[cortes.floresta_pai.eq("calibracao_28d") & cortes.janela_dias.eq(28)
                        & cortes.regra.eq("mais_um") & cortes.alfa_pct.eq(5)]
    aliases = {"modelo_id_pai":"modelo_id", "inicio_real_reserva_utc":"inicio_reserva_utc",
               "fim_real_reserva_utc":"fim_reserva_utc"}
    cortes = cortes.rename(columns=aliases)
    base = todas.loc[todas.semente.eq(42)]
    dados = []
    for reserva, modo in [("regional", PRINCIPAL), ("compartilhada", CONJUNTO)]:
        c = cortes.loc[cortes.reserva.eq(reserva), ["regiao","modelo_id",*CORTES]]
        if reserva == "compartilhada":
            path = "calibracao/escores_naturais.csv"
            q, digest = ler_v02(path)
            fontes[(V02/path).relative_to(RAIZ).as_posix()] = digest
            q = q.loc[q.floresta_pai.eq("calibracao_28d") & q.janela_dias.eq(28) & q.regra.eq("mais_um")
                      & q.alfa_pct.eq(5) & q.reserva.eq(reserva)].rename(columns={"modelo_id_pai":"modelo_id"})
            q = q[[*CHAVE,"modelo_id","periodo","escore_anomalia","cauda","alerta","estado_decisao",
                   "corte_estrito","n_reserva"]]
            pares = base.merge(q, on=CHAVE+["modelo_id"], suffixes=("_regional","_conjunta"), validate="one_to_one")
            if len(pares) != len(base) or not np.allclose(pares.escore_anomalia_regional, pares.escore_anomalia_conjunta,
                                                          rtol=0, atol=1e-12, equal_nan=True):
                raise ValueError("O contraponto conjunto precisa das mesmas chaves e escores do ABC28.")
        else:
            q = base
            for periodo, g in q.groupby("periodo"):
                esperado = manifesto["metricas_naturais"][periodo]
                real = {"n_esperados":len(g), "n_escores":int(g.escore_anomalia.count()),
                        "n_decisoes":int(g.alerta.count()), "n_alertas":int(g.alerta.sum())}
                if real != esperado:
                    raise ValueError(f"Denominadores históricos do candidato divergiram em {periodo}.")
        q = q.merge(c, on=["regiao","modelo_id"], how="left", validate="many_to_one")
        dados.append(q.assign(configuracao_id=modo, versao_fonte="investigacao_if_v02",
                              atributos_modelo="|".join(selecionar_colunas("ABC","TOTAL"))))
    return todas, pd.concat(dados, ignore_index=True)


def _historicos(fontes):
    s, f = ler_assinados(V01, FASES, "pontuacoes.csv", [
        *CHAVE, "configuracao_id", "modelo_id", "periodo", "escore_anomalia", "probabilidade_cauda",
        "sinalizado_p05", "estado",
    ])
    fontes.update(f)
    s = s.loc[s.escopo.isin(ESCOPOS) & s.configuracao_id.isin(HISTORICOS)]
    c, f = ler_assinados(V01, FASES, "cortes_temporais.csv", [
        "modelo_id","n_calibracao","data_max_treino_utc","data_min_calibracao_utc","data_max_calibracao_utc",
        "inicio_bloco_utc","fim_bloco_utc","atributos",
    ])
    fontes.update(f)
    c = c.loc[c.modelo_id.isin(s.modelo_id)].drop_duplicates()
    q = s.merge(c, on="modelo_id", how="left", validate="many_to_one").rename(columns={
        "probabilidade_cauda":"cauda", "sinalizado_p05":"alerta", "estado":"estado_decisao",
        "n_calibracao":"n_reserva", "data_max_treino_utc":"fim_treino_utc",
        "data_min_calibracao_utc":"inicio_reserva_utc", "data_max_calibracao_utc":"fim_reserva_utc",
        "atributos":"atributos_modelo",
    })
    if not q.alerta.notna().eq(q.estado_decisao.eq("disponivel")).all():
        raise ValueError("Estado histórico e disponibilidade da decisão divergem.")
    q["corte_estrito"] = np.nan
    q["configuracao_id"] = q.configuracao_id.map(HISTORICOS)
    q["versao_fonte"] = "validacao_if_v01"
    return q


def carregar():
    """Return complete traffic series separately from actually evaluated keys."""
    op = V02/"decisao_configuracao.json"
    escolha = json_ler(op)
    sha = json_ler(V02/"manifesto.json")["saidas_sha256"][op.name]
    aferir_arquivo(op, sha)
    fontes = {op.relative_to(RAIZ).as_posix():sha}
    if (escolha["escopo_testado"] != "TOTAL" or escolha["principal"]["floresta_historica"]["id"] != "calibracao_28d"
            or escolha["principal"]["limiar"] != .05):
        raise ValueError("Configuração congelada da v02 divergente.")
    ins = Insumos({"config_historica":"config/marco_02/fase_22.json"})
    fontes.update(ins.assinaturas)
    p = ins.painel.loc[ins.painel.escopo.isin(ESCOPOS)].copy()
    p["data_utc"] = p.data_utc.dt.strftime("%Y-%m-%d")
    p["periodo_historico"] = periodo_calendario(p.data_utc)
    p["desvio_relativo_taxa"] = p.taxa_por_sensor / p.mediana_taxa_15.where(p.mediana_taxa_15.gt(0)) - 1
    f = [i for i in ("prop_tcp", "prop_udp", "prop_icmp", "prop_outros", "hhi_tcp", "hhi_udp", "distancia_composicao")]
    # As colunas de composição continuam sendo da região/dia quando o usuário muda o escopo.
    comuns = p.loc[p.escopo.eq("TOTAL"), ["regiao", "data_utc", *f]]
    p = p.drop(columns=f).merge(comuns, on=["regiao","data_utc"], validate="many_to_one")
    if len(p) != 26*4*156 or p.duplicated(CHAVE).any():
        raise ValueError("Grade de tráfego inesperada.")
    todas, q = _candidato(fontes, escolha)
    decisoes = pd.concat([q[CAMPOS_DECISAO], _historicos(fontes)[CAMPOS_DECISAO]], ignore_index=True)
    decisoes["alerta"] = decisoes.alerta.astype("boolean")
    if decisoes.duplicated([*CHAVE, "configuracao_id"]).any():
        raise ValueError("Chaves de decisão duplicadas.")
    _validar_datas(decisoes)
    testa = decisoes.merge(p[[*CHAVE,"cobertura"]], on=CHAVE, validate="many_to_one", indicator=True)
    if not testa._merge.eq("both").all() or testa.loc[testa.cobertura.eq("sem_registro"), "alerta"].notna().any():
        raise ValueError("Decisão em chave ausente ou sem captura.")
    series = p[[*CHAVE, "periodo_historico", *ATRIBUTOS, "pacotes_total", "pacotes_tcp", "pacotes_udp",
                "pacotes_icmp", "pacotes_outros"]].sort_values(CHAVE, ignore_index=True)
    return Dados(series, decisoes.sort_values([*CHAVE,"configuracao_id"], ignore_index=True), todas, fontes, escolha)

