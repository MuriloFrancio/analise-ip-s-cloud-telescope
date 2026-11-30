"""Investiga alertas reais da floresta ABC28 com reserva regional assinada."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
from tempfile import TemporaryDirectory

import matplotlib.dates as mdates
import numpy as np
import pandas as pd
from matplotlib.backends.backend_agg import FigureCanvasAgg
from matplotlib.figure import Figure

from cloud_telescope.deteccao.atributos import CHAVE
from cloud_telescope.deteccao.modelagem import pontuar_modelo
from cloud_telescope.deteccao.treinar import assinatura
from experiments.investigacao_if_v02.calibracao import calibrar_escores
from experiments.investigacao_if_v02.casos import ANCORA_REGIAO, _bancos, _contextos
from experiments.validacao_if_v01.dados import Insumos, RAIZ, aferir_arquivo, json_ler
from experiments.validacao_if_v01.recalibracao import _ancoras_calibracao


V02 = RAIZ / "outputs/investigacao_if_v02"
SAIDA = RAIZ / "outputs/fechamento_ia_2026_2/casos"
ID_CAND = "abc28_regional_mais_um"
ID_AB = "intensidade_dinamica"
FAMILIAS = {
    "intensidade": ("log_taxa",),
    "dinamica": ("delta_log_dia", "dispersao_log_7", "desvio_log15"),
    "composicao_protocolos": ("prop_udp", "prop_icmp"),
    "concentracao_portas": ("hhi_tcp", "hhi_udp"),
}
VARIAVEIS = (
    "sensores", "pacotes", "taxa_por_sensor", "prop_tcp",
    "distancia_composicao", "ips_distintos", "participacao_top_porta_tcp", "participacao_top_porta_udp",
    *[c for fs in FAMILIAS.values() for c in fs],
)


def _sequencias(sinais):
    """Duração observada da sequência contígua de verdadeiros em cada dia."""
    linha = sinais.fillna(False).astype(bool)
    grupos = (~linha).cumsum()
    return linha.groupby(grupos).transform("sum").where(linha, 0).astype(int)


def selecionar(painel, pontuacoes):
    """Amostra dirigida por oito estratos observáveis e dois contrastes."""
    janela = pontuacoes.loc[
        pontuacoes.semente.eq(42) & pontuacoes.escopo.eq("TOTAL")
        & pontuacoes.periodo.eq("retrospectivo")
        & pontuacoes.data_utc.between("2024-02-01", "2024-02-29")
    ].sort_values(["regiao", "data_utc"])
    if janela.duplicated(CHAVE).any() or janela.alerta.isna().any():
        raise ValueError("Candidato com decisão ausente ou chave repetida em fevereiro.")
    janela = janela.assign(
        dias_alerta_fevereiro=janela.groupby("regiao", sort=False).alerta.transform(_sequencias),
        margem=janela.escore_anomalia.sub(janela.corte_estrito),
    )
    total = painel.loc[painel.escopo.eq("TOTAL")].sort_values(["regiao", "data_utc"]).copy()
    for proto in ("tcp", "udp"):
        parte = f"hhi_{proto}"
        centro = total.groupby("regiao")[parte].transform(lambda s: s.shift().rolling(15, min_periods=10).median())
        total[f"desvio_{parte}"] = total[parte].sub(centro).abs()
    total["alteracao_hhi"] = total[["desvio_hhi_tcp", "desvio_hhi_udp"]].max(axis=1)
    total["desvio_relativo_taxa"] = total.taxa_por_sensor.div(total.mediana_taxa_15.where(total.mediana_taxa_15.gt(0))).sub(1)
    colunas = [*CHAVE, "sensores", "cobertura", "desvio_relativo_taxa", "distancia_composicao", "alteracao_hhi"]
    q = janela.merge(total[colunas], on=CHAVE, validate="one_to_one")
    if len(q) != len(janela) or not q.cobertura.eq("observada").all():
        raise ValueError("A coorte de fevereiro perdeu chaves ou cobertura.")
    alertas = q.loc[q.alerta.eq(True)]
    criterios = (
        ("ancora_osaka", alertas.regiao.eq(ANCORA_REGIAO), "data_utc", True),
        ("sequencia_alertada", alertas.dias_alerta_fevereiro.gt(1), "dias_alerta_fevereiro", False),
        ("menor_margem", alertas.margem.gt(0), "margem", True),
        ("maior_margem", alertas.margem.gt(0), "margem", False),
        ("aumento_taxa", alertas.desvio_relativo_taxa.gt(0), "desvio_relativo_taxa", False),
        ("reducao_taxa", alertas.desvio_relativo_taxa.lt(0), "desvio_relativo_taxa", True),
        ("distancia_composicao", alertas.distancia_composicao.notna(), "distancia_composicao", False),
        ("mudanca_hhi", alertas.alteracao_hhi.notna(), "alteracao_hhi", False),
    )
    vistos, regioes, datas, escolhidos = set(), set(), set(), []
    for nome, condicao, criterio, cresce in criterios:
        pool = alertas.loc[condicao & ~alertas.index.isin(vistos)].copy()
        if pool.empty:
            continue
        pool["regiao_repetida"] = pool.regiao.isin(regioes)
        pool["data_repetida"] = pool.data_utc.isin(datas)
        ordem = ["regiao_repetida", "data_repetida", criterio, *[c for c in ("data_utc", "regiao") if c != criterio]]
        r = pool.sort_values(ordem, ascending=[True, True, cresce, *[True]*(len(ordem)-3)]).iloc[0]
        vistos.add(r.name)
        regioes.add(r.regiao)
        datas.add(r.data_utc)
        escolhidos.append({
            **r[CHAVE].to_dict(), "caso_id": f"V{len(escolhidos)+1:02d}", "estrato": nome,
            "caso_referencia": "", "alerta_candidato": True,
            "n_elegiveis_estrato": len(pool), "medida_selecao": criterio,
            "valor_selecao": r[criterio].date().isoformat() if criterio == "data_utc" else str(r[criterio]),
        })
    if not 6 <= len(escolhidos) <= 10:
        raise ValueError("A seleção produziu menos de seis alertas confirmados.")
    for alvo, medida, nome in (
        ("aumento_taxa", "desvio_abs", "contraste_taxa_sem_alerta"),
        ("distancia_composicao", "distancia_composicao", "contraste_composicao_sem_alerta"),
    ):
        foco = next((c for c in escolhidos if c["estrato"] == alvo), None)
        if foco is None:
            continue
        s = q.loc[q.alerta.eq(False) & ~q.index.isin(vistos)].copy()
        s["desvio_abs"] = s.desvio_relativo_taxa.abs()
        s = s.loc[s[medida].notna()]
        if s.empty:
            continue
        exp = q.loc[q.regiao.eq(foco["regiao"]) & q.data_utc.eq(foco["data_utc"]), "sensores"].iloc[0]
        s["regiao_diferente"] = s.regiao.ne(foco["regiao"])
        s["diferenca_exposicao"] = s.sensores.sub(exp).abs()
        s["distancia_dia"] = s.data_utc.sub(foco["data_utc"]).abs()
        r = s.sort_values(
            ["regiao_diferente", "diferenca_exposicao", medida, "distancia_dia", "data_utc", "regiao"],
            ascending=[True, True, False, True, True, True],
        ).iloc[0]
        vistos.add(r.name)
        escolhidos.append({
            **r[CHAVE].to_dict(), "caso_id": f"V{len(escolhidos)+1:02d}", "estrato": nome,
            "caso_referencia": foco["caso_id"], "alerta_candidato": False, "n_elegiveis_estrato": len(s),
            "medida_selecao": medida, "valor_selecao": str(r[medida]),
        })
    return pd.DataFrame(escolhidos)


def _ler():
    artefato = V02 / "manifesto.json"
    manifesto = json_ler(artefato)
    fontes = {artefato.relative_to(RAIZ).as_posix(): assinatura(artefato)}

    def verificar(p, hash_):
        aferir_arquivo(p, hash_)
        fontes[p.relative_to(RAIZ).as_posix()] = hash_

    for rel in ("decisao_configuracao.json", "candidato/pontuacoes_testes_sementes.csv"):
        verificar(V02 / rel, manifesto["saidas_sha256"][rel])
    decisao = json_ler(V02 / "decisao_configuracao.json")
    if (decisao["escopo_testado"], decisao["principal"]["id"], decisao["principal"]["limiar"],
            decisao["principal"]["floresta_historica"]["semente"]) != ("TOTAL", ID_CAND, .05, 42):
        raise ValueError("Configuração candidata difere da investigação congelada.")
    ins = Insumos({"config_historica": "config/marco_02/fase_22.json"})
    ins.carregar_pontuacoes()
    fontes.update(ins.assinaturas)
    pont = pd.read_csv(
        V02 / "candidato/pontuacoes_testes_sementes.csv", dtype={"alerta": "boolean"},
        parse_dates=["data_utc"], float_precision="round_trip",
    )
    if pont.duplicated([*CHAVE, "semente"]).any() or set(pont.semente) != {42, 711, 2027}:
        raise ValueError("Pontuações candidatas com chaves ou sementes inesperadas.")
    for nome in ("calibracao.py", "casos.py"):
        rel = f"experiments/investigacao_if_v02/{nome}"
        verificar(RAIZ / rel, manifesto["codigo_sha256"][rel])
    return ins, pont, decisao, fontes


def _decisoes(ins, pont, contexto, fontes):
    pts = contexto[CHAVE].drop_duplicates()
    cand = pont.loc[pont.semente.eq(42)].merge(pts, on=CHAVE, validate="one_to_one")
    cand = cand.assign(configuracao_id=ID_CAND)
    ab = ins.escores.loc[
        ins.escores.configuracao_id.eq(ID_AB) & ins.escores.escopo.eq("TOTAL"),
        [*CHAVE, "modelo_id", "periodo", "escore_anomalia", "probabilidade_cauda", "sinalizado_p05", "estado"],
    ].rename(columns={"probabilidade_cauda": "cauda", "sinalizado_p05": "alerta", "estado": "estado_decisao"})
    ab["data_utc"] = pd.to_datetime(ab.data_utc, format="ISO8601")
    ab = ab.merge(pts, on=CHAVE, validate="one_to_one").assign(configuracao_id=ID_AB)
    ab["alerta"] = ab.alerta.astype("boolean")
    aud = ins.auditoria.loc[ins.auditoria.configuracao_id.isin(["calibracao_28d", ID_AB])].set_index("modelo_id")
    iso = ins.painel.assign(data_utc=ins.painel.data_utc.dt.strftime("%Y-%m-%d"))
    quadro = pd.concat([cand, ab], ignore_index=True)
    modelos, doadores, decisoes = {}, {}, []
    for id_, grupo in quadro.groupby("modelo_id", sort=True):
        modelo = ins.modelo_historico(id_)
        modelos[id_] = modelo
        linha = ins.indice.loc[id_]
        fontes[(ins.f22 / linha.arquivo).relative_to(RAIZ).as_posix()] = linha.sha256
        a = aud.loc[id_]
        if not a.corte_temporal_ok or not (
            a.data_max_treino_utc < a.data_min_calibracao_utc <= a.data_max_calibracao_utc < a.inicio_bloco_utc
        ):
            raise ValueError(f"Falha na auditoria cronológica de {id_}.")
        treino, reserva_pai = set(modelo["coorte_treino"]), set(modelo["coorte_calibracao"])
        if treino & reserva_pai or max(k[2] for k in treino) != a.data_max_treino_utc:
            raise ValueError(f"Separação de treino e reserva divergente para {id_}.")
        ancoras = _ancoras_calibracao(modelo, iso)
        for regiao, g in grupo.groupby("regiao", sort=True):
            if not g.data_utc.between(a.inicio_bloco_utc, a.fim_bloco_utc).all():
                raise ValueError("Caso fora do bloco atribuído.")
            regional = g.configuracao_id.eq(ID_CAND).all()
            amostra = ancoras.loc[ancoras.regiao.eq(regiao)] if regional else ancoras
            doadores[id_, regiao] = amostra
            if len(amostra) and (amostra.data_utc.min() <= a.data_max_treino_utc
                                  or amostra.data_utc.max() >= a.inicio_bloco_utc):
                raise ValueError("A reserva observada invade treino ou avaliação.")
            prova = g[CHAVE].merge(ins.painel, on=CHAVE, validate="one_to_one")
            if len(prova) != len(g):
                raise ValueError(f"Sem atributos observados para uma chave de {id_}.")
            escore = pontuar_modelo(modelo, prova).escore_anomalia.to_numpy(dtype=float)
            regra = "mais_um" if regional else "empirica"
            n = len(amostra)
            cauda, alerta, estado, borda, _ = calibrar_escores(
                np.sort(amostra.escore.to_numpy()), escore, alfa_pct=5, regra=regra,
                suporte=amostra.data_utc.nunique() >= 10,
            )
            np.testing.assert_allclose(escore, g.escore_anomalia, rtol=0, atol=1e-12, equal_nan=True)
            np.testing.assert_allclose(cauda, g.cauda, rtol=0, atol=1e-12, equal_nan=True)
            pd.testing.assert_extension_array_equal(alerta, g.alerta.astype("boolean").array)
            if regional:
                np.testing.assert_allclose(borda, g.corte_estrito, rtol=0, atol=1e-12, equal_nan=True)
                np.testing.assert_array_equal(estado, g.estado_decisao)
                np.testing.assert_array_equal(g.n_reserva.to_numpy(), n)
            decisoes.append(g.assign(
                regra=regra, n_reserva=n, corte_estrito=borda, estado_decisao=estado,
                modelo_id=id_, fim_treino_utc=a.data_max_treino_utc,
                reserva_de=amostra.data_utc.min(), reserva_ate=amostra.data_utc.max(),
                tipo_reserva="regional" if regional else "conjunta",
                alfa_pct=5, semente=42, verificacao_escore=True,
                atributos_modelo="|".join(modelo["atributos"]),
            ))
    return pd.concat(decisoes, ignore_index=True), modelos, doadores


def _caracterizar_atributos(contexto):
    if not contexto.columns.is_unique:
        raise ValueError("As colunas do contexto precisam ser únicas.")
    rows = []
    for id_, q in contexto.sort_values("data_utc").groupby("caso_id"):
        h = q.loc[q.deslocamento_dias.lt(0) & q.cobertura.eq("observada")]
        focal = q.loc[q.deslocamento_dias.eq(0)].iloc[0]
        for k in VARIAVEIS:
            anterior = h[k].dropna()
            v = focal[k]
            med = anterior.median() if len(anterior) else np.nan
            lo = anterior.quantile(.25) if len(anterior) else np.nan
            hi = anterior.quantile(.75) if len(anterior) else np.nan
            estado = "indisponivel"
            persist = None
            truncada = None
            if pd.notna(v) and len(anterior) >= 10:
                estado = "acima_IQR" if v > hi else "abaixo_IQR" if v < lo else "dentro_IQR"
                fora = q[k].gt(hi) if estado == "acima_IQR" else q[k].lt(lo)
                sig = fora & q.cobertura.eq("observada")
                if estado != "dentro_IQR":
                    persist = int(_sequencias(sig).loc[q.deslocamento_dias.eq(0)].iloc[0])
                    pos = q.deslocamento_dias.tolist().index(0)
                    contigua = sig.fillna(False).tolist()
                    a = b = pos
                    while a > 0 and contigua[a-1]:
                        a -= 1
                    while b < len(q)-1 and contigua[b+1]:
                        b += 1
                    truncada = a == 0 or b == len(q)-1
                else:
                    persist = 0
                    truncada = False
            rows.append({
                "caso_id": id_, "atributo": k, "valor": v, "n_dias_referencia": len(anterior),
                "mediana_pre15": med, "q25_pre15": lo, "q75_pre15": hi,
                "desvio_absoluto": v-med if pd.notna(v) else np.nan,
                "desvio_relativo": v/med-1 if pd.notna(v) and pd.notna(med) and med != 0 else np.nan,
                "estado_vs_iqr": estado, "dias_contiguos_mesmo_lado_iqr": persist, "duracao_truncada_na_janela": truncada,
                "usado_candidato": any(k in campos for campos in FAMILIAS.values()),
            })
    return pd.DataFrame(rows)


def _sensibilidade(casos, decisoes, ins, modelos, doadores):
    linhas = []
    for c in casos.loc[casos.alerta_candidato].itertuples(index=False):
        a = decisoes.loc[
            decisoes.configuracao_id.eq(ID_CAND) & decisoes.regiao.eq(c.regiao)
            & decisoes.data_utc.eq(c.data_utc)
        ].iloc[0]
        anc = doadores[a.modelo_id, c.regiao]
        geo = ins.painel.loc[ins.painel.regiao.eq(c.regiao) & ins.painel.escopo.eq("TOTAL")]
        hist = geo.loc[geo.data_utc.isin(pd.to_datetime(anc.data_utc))].sort_values("data_utc")
        alvo = geo.loc[geo.data_utc.eq(c.data_utc)]
        if len(hist) != a.n_reserva or hist.data_utc.max() >= c.data_utc:
            raise ValueError(f"Doadores fora da janela anterior do caso {c.caso_id}.")
        modelo = modelos[a.modelo_id]
        reserva = np.sort(anc.escore.to_numpy())
        for nome, campos in {"observado": (), **FAMILIAS}.items():
            q = pd.concat([alvo] * len(hist), ignore_index=True)
            for col in campos:
                q[col] = hist[col].to_numpy()
            esc = pontuar_modelo(modelo, q).escore_anomalia.to_numpy(dtype=float)
            cauda, alerta, estado, _, _ = calibrar_escores(reserva, esc, alfa_pct=5, regra="mais_um")
            if nome == "observado":
                np.testing.assert_allclose(esc, a.escore_anomalia, rtol=0, atol=1e-12)
                assert alerta.all()
            linhas.append(pd.DataFrame({
                "caso_id": c.caso_id, "regiao": c.regiao, "data_utc": c.data_utc,
                "data_doador_utc": hist.data_utc.to_numpy(), "modelo_id": a.modelo_id,
                "familia_substituida": nome, "atributos_trocados": "|".join(campos),
                "escore": esc, "delta_escore_vs_observado": esc-a.escore_anomalia,
                "cauda": cauda, "alerta": alerta, "estado_decisao": estado, "n_reserva": len(reserva),
            }))
    cal = pd.concat(linhas, ignore_index=True)
    resumo = cal.groupby(["caso_id", "familia_substituida"], as_index=False).agg(
        doadores=("data_doador_utc", "size"), decisoes=("alerta", "count"),
        alertas_preservados=("alerta", "sum"), delta_escore_mediano=("delta_escore_vs_observado", "median"),
    )
    resumo["alertas_suprimidos"] = resumo.decisoes - resumo.alertas_preservados
    return cal, resumo


def _fichas(casos, contexto, atributos, decisoes, pontuacoes, portas, flags, sens):
    por_caso = atributos.set_index(["caso_id", "atributo"], verify_integrity=True)
    linhas = []
    for c in casos.itertuples(index=False):
        q = contexto.loc[contexto.caso_id.eq(c.caso_id)].sort_values("data_utc")
        v = q.loc[q.deslocamento_dias.eq(0)].iloc[0]
        a = por_caso.loc[c.caso_id]
        d = decisoes.loc[decisoes.regiao.eq(c.regiao) & decisoes.data_utc.eq(c.data_utc)].set_index("configuracao_id")
        t, ab = d.loc[ID_CAND], d.loc[ID_AB]
        if pd.isna(t.alerta) or bool(t.alerta) != c.alerta_candidato:
            raise ValueError(f"Classe planejada diverge da decisão candidata em {c.caso_id}.")
        aval = pontuacoes.loc[pontuacoes.regiao.eq(c.regiao) & pontuacoes.data_utc.eq(c.data_utc), "alerta"]
        dq = decisoes.loc[decisoes.configuracao_id.eq(ID_CAND) & decisoes.regiao.eq(c.regiao)
                          & decisoes.data_utc.isin(q.data_utc)].sort_values("data_utc")
        seq = _sequencias(dq.alerta)
        dias_alerta = int(seq.loc[dq.data_utc.eq(c.data_utc)].iloc[0])
        linhas_case = sens.loc[sens.caso_id.eq(c.caso_id) & sens.familia_substituida.ne("observado")]
        top = linhas_case.sort_values(["alertas_suprimidos", "familia_substituida"], ascending=[False, True])
        sup = top.iloc[0] if len(top) and top.iloc[0].alertas_suprimidos > 0 else None
        taxa = 100*a.at["taxa_por_sensor", "desvio_relativo"]
        p = portas.loc[portas.caso_id.eq(c.caso_id) & portas.protocolo.eq("UDP") & portas.posicao.eq(1)]
        udp = p.iloc[0] if len(p) else None
        f = flags.loc[flags.caso_id.eq(c.caso_id)].iloc[0]
        info = [f"{v.taxa_por_sensor:,.1f} pacotes por sensor com {int(v.sensores)} sensores "
                f"({taxa:+.1f}% frente à mediana pré-15).",
                f"TCP {100*v.prop_tcp:.1f}%, UDP {100*v.prop_udp:.1f}% e ICMP {100*v.prop_icmp:.1f}% do TOTAL.",
                f"HHI UDP {v.hhi_udp:.4f} ante mediana {a.at['hhi_udp','mediana_pre15']:.4f}.",
                f"Cauda regional corrigida {100*t.cauda:.2f}% ({int(t.n_reserva)} dias na reserva)."]
        if udp is not None:
            info.append(f"UDP/{int(udp.porta_destino)} concentra {100*udp.fracao_entre_portas_validas:.1f}% dos UDP com porta válida.")
        if pd.notna(ab.alerta):
            info.append("O AB também sinaliza." if ab.alerta else "O AB tem decisão sem alerta.")
        if sup is not None:
            info.append(f"Trocar {sup.familia_substituida} suprimiu a decisão em {sup.alertas_suprimidos}/{sup.decisoes} doadores anteriores.")
        elif c.alerta_candidato:
            info.append("Nenhuma troca isolada de família suprimiu o alerta nos doadores avaliados.")
        if dias_alerta > 1:
            info.append(f"O caso pertence a uma sequência observada de {dias_alerta} dias sinalizados.")
        if c.regiao == ANCORA_REGIAO and c.alerta_candidato:
            info.append("A diferença entre escore e corte é pequena. A concordância entre sementes está registrada na ficha.")
        hist_sensores = a.at["sensores","mediana_pre15"]
        if pd.notna(hist_sensores) and v.sensores != hist_sensores:
            info.append(f"A quantidade de sensores difere da mediana anterior de {hist_sensores:.1f}.")
        info.append("A exposição utiliza sensores identificados. A interpretação descreve tráfego agregado.")
        linhas.append({
            **c._asdict(), "pacotes": v.pacotes, "sensores": v.sensores, "taxa_por_sensor": v.taxa_por_sensor,
            "mediana_taxa_pre15": a.at["taxa_por_sensor","mediana_pre15"], "desvio_percentual_taxa": taxa,
            "proporcao_tcp": v.prop_tcp, "proporcao_udp": v.prop_udp, "proporcao_icmp": v.prop_icmp,
            "mediana_proporcao_udp_pre15": a.at["prop_udp","mediana_pre15"],
            "mediana_proporcao_icmp_pre15": a.at["prop_icmp","mediana_pre15"],
            "hhi_tcp": v.hhi_tcp, "hhi_udp": v.hhi_udp, "mediana_hhi_udp_pre15": a.at["hhi_udp","mediana_pre15"],
            "distancia_composicao": v.distancia_composicao, "ips_distintos_regiao": v.ips_distintos,
            "modelo_id": t.modelo_id, "escore": t.escore_anomalia, "corte_estrito": t.corte_estrito,
            "margem_escore_corte": t.escore_anomalia-t.corte_estrito, "cauda": t.cauda, "n_reserva": t.n_reserva,
            "reserva_de": t.reserva_de, "reserva_ate": t.reserva_ate, "fim_treino_utc": t.fim_treino_utc,
            "ab_alerta": ab.alerta, "ab_escore": ab.escore_anomalia, "ab_cauda": ab.cauda,
            "ab_corte_estrito": ab.corte_estrito, "ab_n_reserva": ab.n_reserva, "ab_modelo_id": ab.modelo_id,
            "sementes_com_decisao": int(aval.count()), "sementes_com_alerta": int(aval.sum()),
            "dias_contiguos_alerta_janela": dias_alerta,
            "dias_contiguos_taxa_fora_iqr": a.at["taxa_por_sensor","dias_contiguos_mesmo_lado_iqr"],
            "dias_contiguos_hhi_udp_fora_iqr": a.at["hhi_udp","dias_contiguos_mesmo_lado_iqr"],
            "porta_udp_lider": udp.porta_destino if udp is not None else None,
            "fracao_udp_lider_portas_validas": udp.fracao_entre_portas_validas if udp is not None else None,
            "tcp_flags_denominador_verificado": f.denominador_conferido,
            "tcp_syn_sem_ack_fracao": f.fracao_syn_sem_ack_tcp if f.denominador_conferido else None,
            "tcp_rst_fracao": f.fracao_rst_tcp if f.denominador_conferido else None,
            "maior_sensibilidade_observada": sup.familia_substituida if sup is not None else None,
            "n_alertas_suprimidos_na_familia": sup.alertas_suprimidos if sup is not None else None,
            "n_doadores_na_familia": sup.doadores if sup is not None else None,
            "grafico": f"graficos/{c.caso_id}.png", "interpretacao": " ".join(info),
        })
    return pd.DataFrame(linhas)


def _figuras(pasta, casos, contexto, decisoes, portas_dia):
    destino = pasta / "graficos"
    destino.mkdir()
    for c in casos.itertuples(index=False):
        q = contexto.loc[contexto.caso_id.eq(c.caso_id)].sort_values("data_utc")
        d = decisoes.loc[decisoes.regiao.eq(c.regiao) & decisoes.data_utc.isin(q.data_utc)]
        cand = d.loc[d.configuracao_id.eq(ID_CAND)].sort_values("data_utc")
        ab = d.loc[d.configuracao_id.eq(ID_AB)].sort_values("data_utc")
        os = portas_dia.loc[portas_dia.caso_id.eq(c.caso_id)]
        fig = Figure(figsize=(10.5, 8.6), layout="constrained")
        FigureCanvasAgg(fig)
        tx, cp, hhi, score, tail = fig.subplots(5, 1, sharex=True)
        tx.plot(q.data_utc, q.taxa_por_sensor, color="#194f66", label="Taxa observada")
        tx.plot(q.data_utc, q.mediana_taxa_15, "--", color="#65757b", label="Mediana dos 15 dias anteriores")
        alerta = cand.loc[cand.alerta.eq(True)].merge(q[["data_utc","taxa_por_sensor"]], on="data_utc")
        tx.scatter(alerta.data_utc, alerta.taxa_por_sensor, color="#aa3a23", marker="^", s=34, label="Alerta candidato")
        tx.set_ylabel("Pacotes/sensor")
        for chave, cor in (("TCP","#194f66"),("UDP","#098374"),("ICMP","#b65829")):
            cp.plot(q.data_utc, 100*q[f"prop_{chave.lower()}"], label=chave, color=cor)
        cp.set_ylabel("Proporção (%)")
        hhi.plot(q.data_utc, q.hhi_tcp, label="HHI TCP", color="#194f66")
        hhi.plot(q.data_utc, q.hhi_udp, label="HHI UDP", color="#098374")
        if len(os):
            hhi.plot(pd.to_datetime(os.data_utc), os.fracao_entre_portas_validas, color="#b65829", ls="--",
                     label=f"Fração UDP/{int(os.porta_destino.iloc[0])} entre UDP com porta")
        hhi.set_ylabel("HHI ou fração")
        score.plot(cand.data_utc, cand.escore_anomalia, color="#194f66", label="Escore ABC28")
        score.step(cand.data_utc, cand.corte_estrito, where="post", color="#aa3a23", label="Corte estrito regional")
        score.set_ylabel("Escore IF")
        tail.plot(cand.data_utc, 100*cand.cauda, label="ABC28 regional +1", color="#194f66")
        tail.plot(ab.data_utc, 100*ab.cauda, label="AB compartilhado", color="#098374")
        tail.axhline(5, color="#aa3a23", ls="--", lw=.85, label="P5")
        tail.set_ylabel("Cauda (%)")
        for ax in (tx, cp, hhi, score, tail):
            ax.axvline(c.data_utc, color="#64747b", ls=":", lw=1)
            ax.grid(axis="y", alpha=.22)
            ax.spines[["top","right"]].set_visible(False)
            ax.legend(loc="upper left", fontsize=7.4, frameon=False, ncol=3)
        tail.xaxis.set_major_locator(mdates.DayLocator(interval=5))
        tail.xaxis.set_major_formatter(mdates.DateFormatter("%d/%m"))
        tail.set_xlabel("Data UTC · contexto descritivo; lacunas preservadas")
        fig.suptitle(f"{c.caso_id} · {c.regiao} · TOTAL · {c.data_utc:%d/%m/%Y}", fontsize=14)
        fig.savefig(destino / f"{c.caso_id}.png", dpi=152, facecolor="white")


def executar(saida):
    ins, pont, decisao, fontes = _ler()
    casos = selecionar(ins.painel, pont)
    contexto = _contextos(casos, ins.painel)
    d, m, ancoras = _decisoes(ins, pont, contexto, fontes)
    atributos = _caracterizar_atributos(contexto)
    portas, flags, porta_serie, bancos = _bancos(casos, contexto)
    dias_sens, resumo_sens = _sensibilidade(casos, d, ins, m, ancoras)
    fichas = _fichas(casos, contexto, atributos, d, pont, portas, flags, resumo_sens)
    atributos_centrais = casos[[*CHAVE, "caso_id"]]
    centrais = d.merge(atributos_centrais, on=CHAVE, validate="many_to_one")
    na_janela = contexto[["caso_id", *CHAVE]].merge(d, on=CHAVE, validate="many_to_many")
    if len(centrais) != 2*len(casos) or not centrais.verificacao_escore.all():
        raise ValueError("Alguma ficha ficou sem os dois modelos reconstituídos.")
    fontes[Path(__file__).relative_to(RAIZ).as_posix()] = assinatura(__file__)
    saida.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix="ct_casos_", dir=saida.parent) as temp:
        pasta = Path(temp) / "casos"
        pasta.mkdir()
        tabelas = {
            "casos": fichas, "contexto": contexto, "decisoes": centrais, "decisoes_contexto": na_janela,
            "atributos": atributos, "portas": portas, "flags_tcp": flags, "porta_lider_osaka": porta_serie,
            "sensibilidade": dias_sens, "sensibilidade_resumo": resumo_sens,
        }
        for nome, q in tabelas.items():
            q.to_csv(pasta / (nome + ".csv"), index=False, lineterminator="\n", date_format="%Y-%m-%d")
        _figuras(pasta, casos, contexto, d, porta_serie)
        resumo = {
            "versao": "investigacao_if.v03.1.casos.v1", "principal": decisao["principal"],
            "n_alertas": int(casos.alerta_candidato.sum()), "n_controles": int((~casos.alerta_candidato).sum()),
            "n_regioes": int(casos.regiao.nunique()), "n_decisoes_centrais_reproduzidas": len(centrais),
            "n_chaves_contexto_reproduzidas": len(d), "n_denominadores_tcp_conferidos": int(flags.denominador_conferido.sum()),
            "n_familias_sensibilidade": len(FAMILIAS), "n_reajustes": 0,
            "selecao": "Estratos do código em ordem fixa, com prioridade a regiões e datas ainda não representadas. Cobertura 29 dias em fevereiro. Dois contrastes negativos do mesmo período, priorizando região e exposição próximas e maior desvio observável.",
            "persistencia": "Dias seguidos incluídos na janela ±14 ou ±15. Fora do IQR exige pelo menos dez valores válidos nos 15 dias anteriores; o IQR é uma referência descritiva e permanece fixo para cada caso.",
            "sensibilidade": "Somente uma família substituída por vez, com valores de cada dia da reserva regional anterior. Árvores, reserva e cauda congeladas. Os vetores mistos podem quebrar dependências, portanto a sensibilidade se refere à decisão do modelo.",
            "comparacao_ab": "AB compartilhado assinado da Fase 2.2, no TOTAL e nas mesmas chaves, com sua reserva conjunta e regra empírica históricas.",
            "rotulo_natural": "sem_revisao_independente",
            "comando": "python -B -m experiments.investigacao_if_v03.casos",
            "fontes_sha256": fontes,
            "sqlite_somente_leitura": bancos,
            "saidas_sha256": {p.relative_to(pasta).as_posix(): assinatura(p) for p in sorted(pasta.rglob("*")) if p.is_file()},
        }
        (pasta / "resumo.json").write_text(json.dumps(resumo, ensure_ascii=False, indent=2)+"\n", encoding="utf-8")
        pasta.rename(saida)
    print(json.dumps({k:v for k,v in resumo.items() if k.startswith("n_")}, ensure_ascii=False))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--saida", default=SAIDA, type=Path)
    destino = parser.parse_args().saida.resolve()
    if destino == SAIDA.parent or not destino.is_relative_to(SAIDA.parent):
        raise ValueError("Escolha um subdiretório novo dentro de outputs/fechamento_ia_2026_2.")
    if destino.exists():
        raise FileExistsError(f"Saída já existe: {destino}")
    executar(destino)


if __name__ == "__main__":
    main()

