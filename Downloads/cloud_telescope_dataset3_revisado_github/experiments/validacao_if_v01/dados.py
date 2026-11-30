"""Inputs, pre-score regional selection, and reuse of signed historical fits."""
from __future__ import annotations

import json
import math
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
import sklearn

from cloud_telescope.deteccao.atributos import (
    CHAVE, carregar_dados, montar_primitivas, preparar_atributos, selecionar_colunas,
)
from cloud_telescope.deteccao.modelagem import pontuar_configuracao, pontuar_modelo
from cloud_telescope.deteccao.treinar import assinatura, conferir_cortes, conferir_fase_21


RAIZ = Path(__file__).resolve().parents[2]
HIST = RAIZ / "outputs/marco_02"
PASTA = Path(__file__).resolve().parent


def json_ler(arquivo):
    return json.loads(Path(arquivo).read_text(encoding="utf-8"))


def aferir_arquivo(path, sha256):
    if assinatura(path) != sha256:
        raise ValueError(f"Conteúdo diferente do manifesto: {path}")


def seleciona_regioes(painel, regra):
    total = painel.loc[painel.escopo.eq("TOTAL")].copy()
    coberto = total.cobertura.eq("observada")
    colunas = ["dia_obs", "sensor_obs"]
    total[colunas] = pd.DataFrame({
        "dia_obs": coberto.astype(int),
        "sensor_obs": total.sensores.where(coberto, 0),
    }, index=total.index)
    integral = total.groupby("regiao", sort=True).agg(
        dias_observados=("dia_obs", "sum"), dias_esperados=("data_utc", "size"),
        sensor_dias_integral=("sensor_obs", "sum"),
    )
    inicio, fim = regra["inicio_treino_escala"], regra["fim_treino_escala"]
    inicial = total.loc[coberto & total.data_utc.between(inicio, fim)].copy()
    fracoes = inicial[["prop_tcp", "prop_udp", "prop_icmp", "prop_outros"]].to_numpy(dtype=float)
    with np.errstate(divide="ignore", invalid="ignore"):
        h = -np.where(fracoes > 0, fracoes * np.log(fracoes), 0).sum(axis=1) / math.log(4)
    inicial["diversidade"] = h
    inicial["quatro_positivos"] = (
        inicial[["pacotes_total", "pacotes_tcp", "pacotes_udp", "pacotes_icmp"]].gt(0).all(axis=1)
    )
    treino = inicial.groupby("regiao", sort=True).agg(
        dias_observados_treino=("data_utc", "size"),
        sensor_dias_treino=("sensores", "sum"),
        sensores_min_treino=("sensores", "min"),
        sensores_mediana_treino=("sensores", "median"),
        dias_com_quatro_escopos_positivos=("quatro_positivos", "sum"),
        diversidade_mediana=("diversidade", "median"),
    )
    tab = integral.join(treino).reset_index()
    completo = tab.dias_observados.eq(regra["duracao_integral_dias"])
    med = tab.loc[completo, "diversidade_mediana"].median()
    tab["diversidade_minima_piloto"] = med
    tab["elegivel_piloto"] = (
        completo & tab.sensores_min_treino.ge(regra["min_sensores_treino"])
        & tab.diversidade_mediana.ge(med)
    )
    chaves = ["dias_com_quatro_escopos_positivos", "sensor_dias_treino", "diversidade_mediana", "regiao"]
    rank = tab.loc[tab.elegivel_piloto].sort_values(chaves, ascending=[False, False, False, True])
    if rank.empty:
        raise ValueError("Nenhuma região satisfaz o critério congelado do piloto.")
    tab["ordem_piloto"] = pd.Series(range(1, len(rank) + 1), index=rank.index, dtype="Int64")
    piloto = rank.iloc[0].regiao
    disponiveis = tab.loc[tab.regiao.ne(piloto)]
    sentinelas = {}
    cenarios = [
        ("menor_cobertura_integral", "dias_observados", True),
        ("maior_sensor_dias_treino", "sensor_dias_treino", False),
        ("menor_entropia_entre_cobertas", "diversidade_mediana", True),
    ]
    for perfil, coluna, crescente in cenarios:
        quadro = disponiveis
        if perfil == "menor_entropia_entre_cobertas":
            quadro = quadro.loc[quadro.dias_observados.eq(regra["duracao_integral_dias"])]
        regiao = quadro.sort_values([coluna, "regiao"], ascending=[crescente, True]).iloc[0].regiao
        sentinelas[perfil] = regiao
        disponiveis = disponiveis.loc[disponiveis.regiao.ne(regiao)]
    tab["papel"] = tab.regiao.map({v: k for k, v in sentinelas.items()} | {piloto: "piloto"}).fillna("replicacao")
    return piloto, sentinelas, tab


class Insumos:
    def __init__(self, config):
        self.historica = RAIZ / config["config_historica"]
        self.cfg = json_ler(self.historica)
        self.f21 = RAIZ / self.cfg["phase21"]
        self.f22 = HIST / "fase_22"
        self.manifesto = json_ler(self.f22 / "manifesto_execucao.json")
        aferir_arquivo(self.historica, self.manifesto["config_sha256"])
        self.assinaturas = {}
        for nome in self.manifesto["insumos_21"]:
            path = self.f21 / nome
            aferir_arquivo(path, self.manifesto["insumos_21"][nome])
            self.assinaturas[path.relative_to(RAIZ).as_posix()] = assinatura(path)
        for nome in ("atributos.py", "modelagem.py", "treinar.py", "validacao.py"):
            path = RAIZ / "cloud_telescope/deteccao" / nome
            aferir_arquivo(path, self.manifesto["codigo"][path.relative_to(RAIZ).as_posix()])
        base = carregar_dados(self.f21)
        contagem_portas = pd.read_csv(self.f21 / "metricas_portas_diarias.csv",
                                     usecols=["regiao", "data_utc", "pacotes_porta_udp"])
        self.primitivas = montar_primitivas(
            base.merge(contagem_portas, on=["regiao", "data_utc"], validate="many_to_one", how="left")
        )
        conferir_fase_21(self.f21, self.primitivas)
        self.painel = preparar_atributos(self.primitivas, self.cfg["janelas"])
        self.regioes = sorted(self.painel.regiao.unique())
        self._arquivo_carregado = False

    def carregar_pontuacoes(self):
        self._arquivo_carregado = True
        quadros = {}
        nomes = ("escores_origem.csv", "auditoria_vazamento_temporal.csv",
                 "modelos_manifesto.csv", "pontuacoes_operacionais.csv")
        for nome in nomes:
            path = self.f22 / nome
            aferir_arquivo(path, self.manifesto["resultados"][nome])
            self.assinaturas[path.relative_to(RAIZ).as_posix()] = assinatura(path)
            if nome == "pontuacoes_operacionais.csv":
                quadros[nome] = pd.read_csv(path, low_memory=False, usecols=[
                    *CHAVE, "anomalia_nb2", "anomalia_simples", "residuo_pearson_nb2",
                    "pi90_nb_lo", "pi90_nb_hi", "data_max_treino_contagem",
                ])
            else:
                quadros[nome] = pd.read_csv(path, low_memory=False)
        self.escores = quadros["escores_origem.csv"]
        self.auditoria = quadros["auditoria_vazamento_temporal.csv"]
        self.indice = quadros["modelos_manifesto.csv"].set_index("modelo_id", verify_integrity=True)
        self.referencias = quadros["pontuacoes_operacionais.csv"]
        if self.escores.duplicated(["configuracao_id", *CHAVE]).any():
            raise ValueError("A publicação histórica apresenta chaves de avaliação duplicadas.")
        if self.referencias.duplicated(CHAVE).any():
            raise ValueError("Referências de contagens com chaves duplicadas.")
        valido = self.referencias.anomalia_nb2.notna()
        dias_maximos = self.referencias.loc[valido, "data_max_treino_contagem"]
        if not dias_maximos.lt(self.referencias.loc[valido, "data_utc"]).all():
            raise ValueError("A publicação NB2 apresenta um corte incompatível com o dia pontuado.")

    def modelo_historico(self, id_modelo):
        linha = self.indice.loc[id_modelo]
        if linha.scikit_learn != sklearn.__version__:
            raise RuntimeError(f"Ajustes históricos exigem scikit-learn {linha.scikit_learn}; instalado {sklearn.__version__}.")
        arquivo = self.f22 / linha.arquivo
        aferir_arquivo(arquivo, linha.sha256)
        bundle = joblib.load(arquivo)
        if bundle["modelo_id"] != id_modelo:
            raise ValueError(f"Identificador de ajuste divergente: {id_modelo}")
        return bundle

    def obter(self, configuracao, escopo, regioes, blocos, conferir_novo=False):
        escopo_painel = self.painel.loc[self.painel.escopo.eq(escopo)]
        campos = selecionar_colunas(configuracao["grupo"], escopo)
        mesmo = self.escores.configuracao_id.eq(configuracao["id"]) & self.escores.escopo.eq(escopo)
        historico = self.escores.loc[mesmo & self.escores.regiao.isin(regioes)].copy()
        if historico.empty:
            return self._ajustar(configuracao, escopo, escopo_painel, campos, regioes, blocos, conferir_novo)

        quadros = escopo_painel.loc[escopo_painel.regiao.isin(regioes)].copy()
        quadros["data_utc"] = quadros.data_utc.dt.strftime("%Y-%m-%d")
        auditoria = self.auditoria.loc[self.auditoria.modelo_id.isin(historico.modelo_id)].copy()
        modelos = {}
        historico["estado_fonte"] = historico.pop("estado")
        historico["estado"] = historico.pop("estado_original")
        aptos = historico.loc[historico.modelo_id.isin(self.indice.index)]
        colunas = ["escore_anomalia", "probabilidade_cauda"]
        for id_modelo, esperado in aptos.groupby("modelo_id", sort=True):
            modelo = self.modelo_historico(id_modelo)
            if tuple(modelo["atributos"]) != campos:
                raise ValueError(f"Atributos históricos diferentes da configuração {configuracao['id']}.")
            prova = esperado[CHAVE].merge(quadros, on=CHAVE, validate="one_to_one")
            if len(prova) != len(esperado):
                raise ValueError(f"Chaves históricas incompletas para {id_modelo}.")
            novas = pontuar_modelo(modelo, prova)
            np.testing.assert_allclose(
                novas[colunas].to_numpy(dtype=float), esperado[colunas].to_numpy(dtype=float),
                rtol=0, atol=1e-12, equal_nan=True,
                err_msg=f"Reprodução de escores: {id_modelo}",
            )
            a = novas.sinalizado_p05.astype("boolean").reset_index(drop=True)
            b = esperado.sinalizado_p05.astype("boolean").reset_index(drop=True)
            pd.testing.assert_series_equal(a, b, check_names=False)
            if novas.estado.tolist() != esperado.estado.tolist():
                raise ValueError(f"Estados de pontuação históricos divergentes: {id_modelo}.")
            modelos[id_modelo] = modelo
        faltam = historico.estado.eq("disponivel") & ~historico.modelo_id.isin(modelos)
        if faltam.any():
            raise ValueError("Há observação pontuada sem floresta assinada correspondente.")
        conferidos = len(aptos)
        out = historico.drop(columns="estado_fonte").assign(fonte_ajuste="marco_02_assinado")
        return out, conferir_cortes(auditoria).assign(fonte_ajuste="marco_02_assinado"), modelos, conferidos, 0

    @staticmethod
    def _ajustar(configuracao, escopo, escopo_painel, campos, regioes, blocos, conferir_novo):
        regional = configuracao["estrategia"] == "regional"
        treino = escopo_painel.loc[escopo_painel.regiao.isin(regioes)] if regional else escopo_painel
        escores, auditoria, modelos = pontuar_configuracao(treino, campos, configuracao, blocos)
        repetidos = 0
        if conferir_novo:
            prova = escores.loc[escores.regiao.isin(regioes) & escores.inicio_bloco_utc.eq(blocos[0]["inicio_utc"])]
            repeticao, auditoria2, _ = pontuar_configuracao(treino, campos, configuracao, blocos[:1])
            repeticao = repeticao.loc[repeticao.regiao.isin(regioes)]
            pd.testing.assert_frame_equal(prova.reset_index(drop=True), repeticao.reset_index(drop=True))
            a = auditoria.loc[auditoria.inicio_bloco_utc.eq(blocos[0]["inicio_utc"])]
            deterministicas = ["modelo_id", "hash_treino", "hash_calibracao", "estado_ajuste"]
            pd.testing.assert_frame_equal(a[deterministicas].reset_index(drop=True), auditoria2[deterministicas])
            repetidos = len(prova)
        etiqueta = "ajuste_v01_regional" if regional else "ajuste_v01_compartilhado"
        out = escores.loc[escores.regiao.isin(regioes)].assign(fonte_ajuste=etiqueta)
        auditoria = conferir_cortes(auditoria).assign(atributos="|".join(campos), grupo_atributos=configuracao["grupo"],
                                                    fonte_ajuste=etiqueta)
        return out, auditoria, modelos, 0, repetidos

