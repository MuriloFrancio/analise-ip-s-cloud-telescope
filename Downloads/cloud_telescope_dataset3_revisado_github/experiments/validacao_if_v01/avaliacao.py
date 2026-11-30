"""Injeções pareadas sobre dias reais, com o detector e a calibração congelados."""
from __future__ import annotations

import hashlib
import json

import numpy as np
import pandas as pd

from cloud_telescope.deteccao.atributos import CHAVE, ESCOPOS_AGREGADOS, montar_primitivas, preparar_atributos
from cloud_telescope.deteccao.modelagem import pontuar_modelo
from cloud_telescope.deteccao.validacao import alterar_serie, escala_empirica, intervalo_media_blocos

VOLUME = {"aumento", "reducao", "persistencia", "rampa"}
AGREGADOS = {e: f"pacotes_{e.lower()}" for e in ESCOPOS_AGREGADOS}
CONTAGENS = list(AGREGADOS.values())
SERVICO = "UDP/53"
CHAVE_ORIGINAL = [*CHAVE, "periodo", "inicio_bloco_utc"]
CHAVE_CASO = [
    "regiao", "escopo", "configuracao_id", "semente_modelo", "periodo", "tipo",
    "quantil_magnitude", "duracao_dias",
]


def _id_semente(*partes):
    dados = json.dumps(partes, ensure_ascii=True, separators=(",", ":")).encode()
    return hashlib.sha256(dados).hexdigest()


def _escolher_inicios(total, bloco, tipo, duracao):
    janela = total.loc[total.data_utc.between(bloco["inicio_utc"], bloco["fim_utc"])]
    elegivel = janela.cobertura.eq("observada") & janela.pacotes_total.gt(0)
    if tipo == "composicao":
        elegivel &= janela.pacotes_tcp.gt(0)
    if tipo == "concentracao":
        elegivel &= janela.hhi_tcp.notna() & janela.participacao_top_porta_tcp.lt(1)
    if tipo == "participacao_servico":
        elegivel &= janela.hhi_udp.notna() & janela.pacotes_udp53.ge(0)
        elegivel &= janela.pacotes_porta_udp.gt(janela.pacotes_udp53)
        elegivel &= janela.pacotes_porta_udp.le(janela.pacotes_udp)
    consecutivos = elegivel.fillna(False).astype(int).rolling(duracao).sum().eq(duracao)
    deslocadas = janela.data_utc.shift(duracao - 1)
    return deslocadas.loc[consecutivos].tolist()


def _redistribuir_udp(diario, magnitude):
    """Aumenta UDP/53 e reduz proporcionalmente a massa das demais portas válidas."""
    mod = diario.copy()
    total = diario.pacotes_porta_udp.astype(float)
    atual = diario.pacotes_udp53.astype(float)
    proposto = (atual + np.rint(magnitude * total)).clip(upper=total)
    fracao = (proposto - atual) / (total - atual)
    share = atual / total
    mod["pacotes_udp53"] = proposto.astype("int64")
    mod["hhi_udp"] = ((1 - fracao) ** 2 * diario.hhi_udp + 2 * fracao * (1 - fracao) * share + fracao ** 2)
    mod["participacao_top_porta_udp"] = np.maximum(proposto / total, (1 - fracao) * diario.participacao_top_porta_udp)
    return mod, (1 - fracao).to_numpy()


def _alterar_primitivas(trecho, datas, tipo, magnitude):
    """Atualiza as primitivas de escopo junto com os denominadores da região."""
    alvo = trecho.data_utc.isin(datas)
    diario = trecho.loc[alvo & trecho.escopo.eq("TOTAL")].sort_values("data_utc")
    if len(diario) != len(datas):
        raise ValueError("Cada alteração precisa da série TOTAL em todos os dias.")
    fator_outras_udp = None
    if tipo == "rampa":
        mod = diario.copy()
        rampa = np.exp(np.linspace(magnitude / len(datas), magnitude, len(datas)))
        colunas = list(AGREGADOS.values())[1:]
        mod[colunas] = np.rint(diario[colunas].to_numpy(dtype=float) * rampa[:, None]).astype("int64")
        mod["pacotes_total"] = mod[colunas].sum(axis=1).astype("int64")
    elif tipo == "participacao_servico":
        mod, fator_outras_udp = _redistribuir_udp(diario, magnitude)
    else:
        mod = alterar_serie(diario, datas, tipo, magnitude)
    original = diario.set_index("data_utc")
    mod = mod.set_index("data_utc")
    saida = trecho.copy()
    atualizacao = saida.loc[alvo, "data_utc"]

    for coluna in CONTAGENS:
        saida.loc[alvo, coluna] = atualizacao.map(mod[coluna]).to_numpy()
    for escopo, coluna in AGREGADOS.items():
        selecionadas = alvo & saida.escopo.eq(escopo)
        saida.loc[selecionadas, "pacotes"] = saida.loc[selecionadas, coluna]

    # As hipóteses em serviços mantêm a participação ao mudar o volume do protocolo.
    # A concentração usa apenas o agregado de portas e não identifica uma porta de destino.
    if tipo == "participacao_servico":
        alvo_servico = alvo & saida.escopo.eq(SERVICO)
        saida.loc[alvo_servico, "pacotes"] = saida.loc[alvo_servico, "data_utc"].map(mod.pacotes_udp53).to_numpy()
        outras_udp = alvo & saida.escopo.str.startswith("UDP/") & ~alvo_servico
        if outras_udp.any():
            fator_diario = pd.Series(fator_outras_udp, index=mod.index)
            fator = saida.loc[outras_udp, "data_utc"].map(fator_diario)
            saida.loc[outras_udp, "pacotes"] = np.rint(saida.loc[outras_udp, "pacotes"].astype(float) * fator).astype("int64")
    elif tipo != "concentracao":
        for protocolo in ("TCP", "UDP"):
            servicos = alvo & saida.escopo.str.startswith(protocolo + "/")
            if servicos.any():
                coluna = AGREGADOS[protocolo]
                fator = (mod[coluna] / original[coluna].where(original[coluna].gt(0))).fillna(1)
                pacotes = saida.loc[servicos, "pacotes"].astype(float)
                saida.loc[servicos, "pacotes"] = np.rint(
                    pacotes * saida.loc[servicos, "data_utc"].map(fator)
                ).astype("int64")

    for coluna in ("hhi_tcp", "participacao_top_porta_tcp", "hhi_udp", "participacao_top_porta_udp"):
        saida.loc[alvo, coluna] = atualizacao.map(mod[coluna]).to_numpy()
    delta_servico = np.nan
    if tipo == "participacao_servico":
        delta_servico = float(mod.pacotes_udp53.sub(original.pacotes_udp53).div(original.pacotes_udp).max())
    medidas = {
        "mudou_primitiva": bool(mod[CONTAGENS].ne(original[CONTAGENS]).any().any() or (
            mod.hhi_tcp.sub(original.hhi_tcp).abs().fillna(0).gt(0).any()
        ) or (np.isfinite(delta_servico) and delta_servico > 0)),
        "delta_max_abs_log_taxa_total": float(
            np.log1p(mod.pacotes_total / mod.sensores)
            .sub(np.log1p(original.pacotes_total / original.sensores)).abs().max()
        ),
        "delta_max_hhi_tcp": mod.hhi_tcp.sub(original.hhi_tcp).max(),
        "delta_max_participacao_top_tcp": mod.participacao_top_porta_tcp.sub(original.participacao_top_porta_tcp).max(),
        "delta_max_hhi_udp": mod.hhi_udp.sub(original.hhi_udp).max(),
        "delta_max_participacao_udp53": delta_servico,
    }
    return saida, medidas


def preparar_sinteticos(primitivas, atributos, blocos, cfg, regioes, escopos):
    """Retorna atributos alterados, inventário de casos e escalas pré-avaliação.

    Todos os modelos pontuam os mesmos trechos. A semente de cada estrato inclui
    a região para obter os mesmos casos em uma execução local ou em lote.
    """
    regioes = sorted(set(regioes))
    escopos = list(dict.fromkeys(["TOTAL", *escopos]))
    blocos = sorted(blocos, key=lambda b: b["inicio_utc"])
    corte = cfg["ate_escala_sintetica"]
    if not blocos or pd.Timestamp(corte) >= pd.Timestamp(blocos[0]["inicio_utc"]):
        raise ValueError("A escala sintética precisa anteceder o primeiro bloco de avaliação.")
    duracoes = {**cfg["duracoes_sinteticas"]}
    duracoes.setdefault("rampa", [3])
    base = montar_primitivas(primitivas)
    if SERVICO in escopos:
        if "pacotes_porta_udp" not in base:
            raise ValueError("UDP/53 exige o denominador diário de pacotes UDP com porta válida.")
        servico = base.loc[base.escopo.eq(SERVICO), ["regiao", "data_utc", "pacotes"]]
        servico = servico.rename(columns={"pacotes": "pacotes_udp53"})
        base = base.merge(servico, on=["regiao", "data_utc"], how="left", validate="many_to_one")
        duracoes.setdefault("participacao_servico", [1, 3])
    base = base.loc[base.regiao.isin(regioes) & base.escopo.isin(escopos)].sort_values(CHAVE)
    total = atributos.loc[atributos.escopo.eq("TOTAL") & atributos.regiao.isin(regioes)]
    partes, inventario, escalas = [], [], []
    for regiao in regioes:
        dados = base.loc[base.regiao.eq(regiao)]
        diarios = dados.loc[dados.escopo.eq("TOTAL")].sort_values("data_utc")
        aprendizados = escala_empirica(total.loc[total.regiao.eq(regiao)], corte, cfg["quantis_magnitude"])
        rampas = aprendizados.loc[aprendizados.tipo.eq("aumento")].assign(tipo="rampa")
        aprendizados = pd.concat([aprendizados, rampas], ignore_index=True)
        if SERVICO in escopos:
            treino = diarios.loc[diarios.data_utc.le(pd.Timestamp(corte))]
            shares = treino.pacotes_udp53.astype(float).div(treino.pacotes_porta_udp.where(treino.pacotes_porta_udp.gt(0)))
            saltos = shares.diff().abs()
            extra = pd.DataFrame([
                {"tipo": "participacao_servico", "quantil": q, "magnitude": saltos.quantile(q),
                 "n_treino": saltos.count(), "fim_calibracao_escala": corte}
                for q in cfg["quantis_magnitude"]
            ])
            aprendizados = pd.concat([aprendizados, extra], ignore_index=True)
        escalas.append(aprendizados.assign(regiao=regiao))
        for medida in aprendizados.itertuples(index=False):
            if not np.isfinite(medida.magnitude) or medida.magnitude <= 0:
                continue
            for duracao in duracoes[medida.tipo]:
                for periodo, semente in cfg["semente_sintetica"].items():
                    candidatos = [
                        (bloco["inicio_utc"], data)
                        for bloco in blocos if bloco["periodo"] == periodo
                        for data in _escolher_inicios(diarios, bloco, medida.tipo, duracao)
                    ]
                    n = min(len(candidatos), cfg["replicas_sinteticas_por_estrato"])
                    estrato = _id_semente(semente, regiao, periodo, medida.tipo, medida.quantil, duracao)
                    rng = np.random.default_rng(int(estrato[:16], 16))
                    for pos in sorted(rng.choice(len(candidatos), n, replace=False).tolist()):
                        bloco_inicio, inicio = candidatos[pos]
                        datas = pd.date_range(inicio, periods=duracao)
                        inicio_historico = inicio - pd.Timedelta(days=max(cfg["janelas"]["longa"], cfg["janelas"]["curta"], 1))
                        trecho = dados.loc[dados.data_utc.between(inicio_historico, datas[-1])]
                        alterada, medidas = _alterar_primitivas(trecho, datas, medida.tipo, medida.magnitude)
                        caso = f"sit-{_id_semente(estrato, inicio.date().isoformat())[:20]}"
                        partes.append(alterada.assign(regiao=caso))
                        inventario.append({
                            "caso_id": caso, "regiao": regiao, "periodo": periodo,
                            "inicio_bloco_utc": bloco_inicio, "inicio_utc": inicio.date().isoformat(),
                            "fim_utc": datas[-1].date().isoformat(), "duracao_dias": duracao,
                            "tipo": medida.tipo, "quantil_magnitude": medida.quantil,
                            "magnitude": medida.magnitude, "semente_sintetica": semente,
                            **medidas,
                        })
    casos = pd.DataFrame(inventario)
    escala = pd.concat(escalas, ignore_index=True) if escalas else pd.DataFrame()
    if casos.empty:
        return pd.DataFrame(), casos, escala

    quadros = []
    # Agrupar por caso evita recalcular janelas linha a linha e mantém as injeções isoladas.
    for i in range(0, len(partes), 256):
        quadro = preparar_atributos(pd.concat(partes[i:i + 256], ignore_index=True), cfg["janelas"])
        quadro.rename(columns={"regiao": "caso_id"}, inplace=True)
        quadro["data_utc"] = quadro.data_utc.dt.strftime("%Y-%m-%d")
        quadro = quadro.merge(casos, on="caso_id", validate="many_to_one")
        quadro = quadro.loc[quadro.data_utc.ge(quadro.inicio_utc) & quadro.data_utc.le(quadro.fim_utc)].copy()
        quadro["alvo_direto"] = (
            quadro.tipo.isin(VOLUME)
            | (quadro.tipo.eq("composicao") & quadro.escopo.isin(["TOTAL", "TCP", "UDP"]))
            | (quadro.tipo.eq("concentracao") & quadro.escopo.eq("TOTAL"))
            | (quadro.tipo.eq("participacao_servico") & quadro.escopo.isin(["TOTAL", SERVICO]))
        )
        quadros.append(quadro)
    return pd.concat(quadros, ignore_index=True), casos, escala


def avaliar_sinteticos(atributos_alterados, casos, escores_limpos, modelos, configuracao, limites=(.02, .05, .10)):
    """Aplica os ajustes temporais dos trechos limpos, sem retreinar."""
    if atributos_alterados.empty or escores_limpos.empty:
        return pd.DataFrame()
    limpos = escores_limpos[CHAVE_ORIGINAL + ["modelo_id", "estado", "escore_anomalia", "probabilidade_cauda"]]
    limpos = limpos.rename(columns={
        "estado": "estado_original", "escore_anomalia": "escore_original",
        "probabilidade_cauda": "cauda_original",
    })
    previstos = atributos_alterados.loc[atributos_alterados.escopo.isin(limpos.escopo.unique())]
    entrada = previstos.merge(limpos, on=CHAVE_ORIGINAL, how="left", validate="many_to_one")
    if len(entrada) != len(previstos) or not set(entrada.caso_id).issubset(casos.caso_id):
        raise ValueError("Injeções e inventário de casos divergentes.")
    entrada["estado_original"] = entrada.estado_original.fillna("sem_chave_avaliacao")
    entrada["estado_injetado"] = entrada.estado_original
    entrada["escore_injetado"] = np.nan
    entrada["cauda_injetado"] = np.nan
    for modelo, selecao in entrada.groupby("modelo_id", sort=True).groups.items():
        if modelo not in modelos:
            continue
        p = pontuar_modelo(modelos[modelo], entrada.loc[selecao])
        entrada.loc[selecao, "estado_injetado"] = p.estado
        entrada.loc[selecao, "escore_injetado"] = p.escore_anomalia
        entrada.loc[selecao, "cauda_injetado"] = p.probabilidade_cauda
    medidas = [
        *CHAVE_ORIGINAL, "caso_id", "inicio_utc", "fim_utc", "duracao_dias", "tipo", "quantil_magnitude",
        "magnitude", "semente_sintetica", "modelo_id", "estado_original", "estado_injetado",
        "escore_original", "escore_injetado", "cauda_original", "cauda_injetado", "mudou_primitiva", "alvo_direto",
    ]
    saida = entrada[medidas].copy()
    saida["configuracao_id"] = configuracao["id"]
    saida["semente_modelo"] = configuracao["semente"]
    observavel = saida.cauda_original.notna() & saida.cauda_injetado.notna() & saida.mudou_primitiva
    for limiar in limites:
        sufixo = f"p{round(limiar * 100):02d}"
        for lado in ("original", "injetado"):
            alertas = saida[f"cauda_{lado}"].le(limiar).astype("boolean")
            saida[f"alerta_{lado}_{sufixo}"] = alertas.where(observavel)
    return saida.sort_values(["regiao", "caso_id", "escopo", "data_utc"], ignore_index=True)


def _intervalo(completos, delta, cfg):
    if completos.empty:
        return np.nan, np.nan, 0
    datas = completos.inicio_utc
    bloco = cfg["bloco_bootstrap_sintetico"]
    n_dias = (pd.Timestamp(datas.max()) - pd.Timestamp(datas.min())).days + 1
    n_blocos = n_dias // bloco
    if n_blocos < 2:
        return np.nan, np.nan, n_blocos
    if delta.nunique() == 1:
        valor = float(delta.iloc[0])
        return valor, valor, n_blocos
    return intervalo_media_blocos(datas, delta, bloco, cfg["bootstrap_replicas"], 42)


def resumir_sinteticos(dias, cfg):
    """Retorna casos pareados e agregações por região, escopo, cenário e limiar."""
    if dias.empty:
        return pd.DataFrame(), pd.DataFrame()
    if dias.duplicated(["configuracao_id", "semente_modelo", "escopo", "caso_id", "data_utc"]).any():
        raise ValueError("As chaves dos pares sintéticos devem ser únicas.")
    casos, linhas = [], []
    chaves = [*CHAVE_CASO, "caso_id", "inicio_utc", "fim_utc", "alvo_direto"]
    for limiar in cfg["sinais"]:
        sufixo = f"p{round(limiar * 100):02d}"
        original, injetado = f"alerta_original_{sufixo}", f"alerta_injetado_{sufixo}"
        faltam = dias[[original, injetado]].isna().any(axis=1)
        pareados = dias.assign(_pareavel=~faltam).groupby(chaves, as_index=False).agg(
            n_dias_pareados=("_pareavel", "sum"),
            alerta_original=(original, "any"), alerta_injetado=(injetado, "any"),
        )
        pareados["caso_completo"] = pareados.n_dias_pareados.eq(pareados.duracao_dias)
        for lado in ("alerta_original", "alerta_injetado"):
            pareados[lado] = pareados[lado].astype("boolean").where(pareados.caso_completo)
        pareados["delta_pareado"] = pareados.alerta_injetado.astype("Int8") - pareados.alerta_original.astype("Int8")
        pareados["limiar"] = limiar
        casos.append(pareados)
        for chave, grupo in pareados.groupby([*CHAVE_CASO, "alvo_direto"], sort=True):
            completos = grupo.loc[grupo.caso_completo]
            delta = completos.delta_pareado.astype(float)
            inf, sup, blocos = _intervalo(completos, delta, cfg)
            linhas.append({
                **dict(zip([*CHAVE_CASO, "alvo_direto"], chave, strict=True)), "limiar": limiar,
                "n_casos_planejados": len(grupo), "n_casos_completos": len(completos),
                "n_dias_pareados": int(grupo.n_dias_pareados.sum()), "n_datas_inicio": completos.inicio_utc.nunique(),
                "n_alertas_original": int(completos.alerta_original.sum()),
                "n_alertas_injetado": int(completos.alerta_injetado.sum()),
                "taxa_original": completos.alerta_original.mean(),
                "recuperacao_injecao": completos.alerta_injetado.mean(), "ganho_pareado": delta.mean(),
                "ganho_medio_datas": delta.groupby(completos.inicio_utc).mean().mean(),
                "ic95_blocos_inf": inf, "ic95_blocos_sup": sup, "blocos_disjuntos": blocos,
            })
    return pd.concat(casos, ignore_index=True), pd.DataFrame(linhas)

