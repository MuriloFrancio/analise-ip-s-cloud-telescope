"""Relatórios que leem os resultados da validação regional v01."""
from __future__ import annotations

import argparse
from pathlib import Path

import pandas as pd

from .dados import PASTA, RAIZ, json_ler
from .metricas import por_tipo, sinteticos_em_comum

MODOS = {
    "referencia": "ABC compartilhado",
    "local": "ABC regional",
    "intensidade_dinamica": "AB compartilhado",
}
PRINCIPAIS = ["TOTAL", "TCP", "UDP", "ICMP"]
DESENHOS = {
    **MODOS,
    "calibracao_28d": "ABC compartilhado, 28 dias",
    "local_calibracao_28d": "ABC regional, 28 dias",
    "compartilhado_calibracao_regional": "ABC compartilhado, calibração regional",
    "normalizacao_regional": "ABC compartilhado, nível ajustado pela mediana regional",
    "arvores_50": "ABC compartilhado, 50 árvores",
    "arvores_200": "ABC compartilhado, 200 árvores",
}
TIPOS = {
    "aumento": "Aumento", "reducao": "Redução", "persistencia": "Patamar", "rampa": "Rampa",
    "composicao": "Composição", "concentracao": "Concentração de portas",
    "participacao_servico": "Participação UDP/53",
}


def n(x):
    return "—" if pd.isna(x) else f"{int(x):,}".replace(",", ".")


def d(x, decimais=3):
    return "—" if pd.isna(x) else f"{x:.{decimais}f}".replace(".", ",")


def pct(x):
    return "—" if pd.isna(x) else f"{d(100 * x, 1)}%"


def pp(x):
    return "—" if pd.isna(x) else f"{100*x:+.1f}".replace(".", ",")


def intervalo(r):
    if pd.isna(r.ic95_inf) or pd.isna(r.ic95_sup):
        return "—"
    return f"[{pp(r.ic95_inf)}, {pp(r.ic95_sup)}]"


def tabela(cabecalhos, linhas):
    def linha(vals):
        return "| " + " | ".join(str(x) for x in vals) + " |"

    return "\n".join([linha(cabecalhos), linha(["---"] * len(cabecalhos)), *(linha(r) for r in linhas)])


def ler(pasta, nome):
    return pd.read_csv(pasta / f"{nome}.csv", low_memory=False)


def le_casos(pasta):
    casos = ler(pasta, "casos_pareados")
    chaves = ["alvo_direto", "caso_completo", "alerta_original", "alerta_injetado"]
    casos[chaves] = casos[chaves].astype("boolean")
    return casos


def capacidade(f):
    return f"{n(f.n_pontuadas)}/{n(f.n_datas_previstas)} ({pct(f.cobertura_escore)})"


def janela_primaria(quadro):
    return quadro.loc[quadro.periodo.eq("retrospectivo") & quadro.limiar.eq(.05)]


def detalhes_sinteticos(quadro, grupo):
    col = "escopo" if grupo == "escopos" else "tipo"
    linhas = []
    for r in quadro.itertuples(index=False):
        alvo = getattr(r, col)
        linhas.append((
            TIPOS.get(alvo, alvo), MODOS.get(r.configuracao_id, r.configuracao_id),
            n(r.n_casos_completos), n(r.n_datas_inicio),
            f"{n(r.n_injetados)} ({pct(r.recuperacao_injecao)})",
            f"{n(r.n_originais)} ({pct(r.taxa_original)})",
            pp(r.ganho_pareado), pp(r.ganho_medio_datas), intervalo(r),
        ))
    if not linhas:
        return "O recorte ficou sem suporte para esta comparação."
    return tabela(
        ("Escopo" if grupo == "escopos" else "Cenário", "Ajuste", "Pares", "Datas",
         "Com injeção", "Original", "Ganho por caso (p.p.)", "Ganho por data (p.p.)", "IC95% por data (p.p.)"),
        linhas,
    )


def limites(quadro, escopo):
    dados = quadro.loc[quadro.escopo.eq(escopo) & quadro.periodo.eq("retrospectivo")]
    linhas = []
    for id_, titulo in DESENHOS.items():
        g = dados.loc[dados.configuracao_id.eq(id_)].sort_values("limiar")
        if g.empty:
            continue
        r = g.iloc[0]
        alertas = dict(zip(g.limiar, g.n_alertas, strict=True))
        linhas.append((titulo, capacidade(r), n(r.n_sem_captura), *(n(alertas.get(k, float("nan"))) for k in (.02, .05, .10))))
    return tabela(("Modelo", "Pontuadas / previstas", "Sem captura", "P2", "P5", "P10"), linhas)


def estabilidade_tabela(quadro):
    res = []
    for (escopo, estrategia), g in janela_primaria(quadro).groupby(["escopo", "estrategia"], sort=True):
        if estrategia == "regional" and escopo != "TOTAL":
            continue
        s = g.spearman_bruto.dropna()
        j = g.jaccard.dropna()
        res.append((escopo, estrategia, f"{len(s)}/{len(g)}", d(s.median()), d(j.median()), len(j)))
    return tabela(("Escopo", "Desenho", "Pares com Spearman", "Spearman mediano", "Jaccard mediano", "Pares com Jaccard"), res)


def referencias_tabela(quadro):
    linhas = [(r.escopo, r.referencia.replace("anomalia_nb2", "NB2").replace("anomalia_simples", "Histórica robusta"),
               n(r.n_comum), n(r.ambos_alerta), n(r.so_a), n(r.so_b), n(r.nenhum))
              for r in quadro.loc[quadro.periodo.eq("retrospectivo")].itertuples(index=False)]
    return tabela(("Escopo", "Referência", "Em comum", "Ambos", "Só IF", "Só ref.", "Nenhum"), linhas)


def casos_texto(casos):
    if casos.empty:
        return "Nenhum caso natural satisfez as condições de inspeção."
    grupos = ("somente_IF", "somente_referencia", "ambos", "IF_sem_referencia_disponivel")
    principais = casos.sort_values(["data_utc", "escopo"])
    vistos = []
    for grupo in grupos:
        candidatas = principais.loc[principais.grupo_decisao.eq(grupo)]
        if candidatas.empty:
            continue
        total = candidatas.loc[candidatas.escopo.eq("TOTAL")]
        vistos.append((total if not total.empty else candidatas).iloc[0])
    linhas = [
        (r.escopo, r.data_utc, r.grupo_decisao, r.referencia_comparada,
         d(r.desvio_log15), d(r.delta_log_dia), d(r.get("distancia_composicao", float("nan"))),
         d(r.get("hhi_udp", float("nan"))), str(r.data_controle_utc) if pd.notna(r.data_controle_utc) else "—")
        for r in vistos
    ]
    return tabela(
        ("Escopo", "Dia UTC", "Decisão", "Ref.", "Desvio log", "Mudança de um dia", "Distância composição",
         "HHI UDP", "Controle descritivo"), linhas,
    )


def destaque_composicao(casos):
    candidatos = casos.loc[casos.escopo.eq("TOTAL") & casos.distancia_composicao.notna()].sort_values("data_utc")
    if candidatos.empty:
        return ("Os casos naturais selecionados por concordância não contêm uma observação TOTAL com "
                "distância de composição disponível. O gráfico de taxa e composição mostra a coorte observável.")
    exclusivos = candidatos.loc[candidatos.grupo_decisao.eq("somente_IF")]
    r = (exclusivos if not exclusivos.empty else candidatos).iloc[0]
    return (
        f"Em {r.data_utc}, a decisão {r.grupo_decisao.replace('_', ' ')} do TOTAL registrou "
        f"distância de composição {d(r.distancia_composicao)}, desvio em log {d(r.desvio_log15)}, "
        f"frações UDP {pct(r.prop_udp)} e ICMP {pct(r.prop_icmp)} e HHI UDP {d(r.hhi_udp)}. "
        "Essas medidas descrevem a observação e ajudam a formular hipóteses para a revisão."
    )


def contraponto_composicao(contexto):
    candidatos = contexto.loc[
        contexto.escopo.eq("TOTAL") & contexto.distancia_composicao.notna() & contexto.sinalizado_p05.notna()
    ].drop_duplicates("data_utc")
    if candidatos.empty:
        return "As janelas registradas não oferecem um contraste natural adicional de composição no TOTAL."
    r = candidatos.sort_values(["distancia_composicao", "data_utc"], ascending=[False, True]).iloc[0]
    if_ = "teve" if r.sinalizado_p05 else "não teve"
    nb_ = ("com alerta NB2" if r.anomalia_nb2 else "sem alerta NB2") if pd.notna(r.anomalia_nb2) else "sem escore NB2"
    return (
        f"Nas janelas selecionadas das fichas, o maior afastamento de composição TOTAL foi "
        f"{d(r.distancia_composicao)} em {r.data_utc}, com desvio de volume em log de {d(r.desvio_log15)}. "
        f"O caso {if_} alerta IF e ficou {nb_}. A seleção pelo maior afastamento ilustra o atributo "
        "somente dentro dessas janelas. Não substitui revisão independente nem estima uma taxa."
    )


def contraste_caso(pareados):
    alvo = pareados.loc[pareados.escopo.eq("TOTAL")].sort_values(["inicio_utc", "caso_id", "configuracao_id"])
    if alvo.empty:
        return "Não houve caso completo em comum no TOTAL."
    wide = alvo.pivot(index="caso_id", columns="configuracao_id", values="alerta_injetado")
    ref = wide.reindex(columns=list(MODOS)).referencia
    outros = wide.reindex(columns=list(MODOS)).drop(columns="referencia")
    distintos = wide.index[(~ref & outros.any(axis=1)).fillna(False)]
    chave = alvo.loc[alvo.caso_id.isin(distintos), "caso_id"].iloc[0] if len(distintos) else alvo.caso_id.iloc[0]
    selecao = alvo.loc[alvo.caso_id.eq(chave)]
    r = selecao.iloc[0]
    sim = {True: "sim", False: "não"}
    decisoes = tabela(("Configuração", "Alerta original", "Alerta sob alteração"), [
        (MODOS[k.configuracao_id], sim[k.alerta_original], sim[k.alerta_injetado])
        for k in selecao.itertuples(index=False)
    ])
    return (
        f"O caso {chave} alterou o TOTAL em {r.inicio_utc}, com duração de {n(r.duracao_dias)} dia(s), "
        f"cenário {TIPOS.get(r.tipo, r.tipo).lower()} e magnitude no quantil {pct(r.quantil_magnitude)}. "
        "A seleção usa o primeiro caso em ordem temporal com omissão pela referência e recuperação por uma alternativa, "
        "quando disponível. Esse caso ilustra a decisão sobre um trecho conhecido.\n\n" + decisoes
    )


def gravar(path, paragrafos):
    path.write_text("\n\n".join(paragrafos) + "\n", encoding="utf-8")
    return path


def relatorio_piloto(saida, cfg):
    pasta = saida / "piloto"
    stats = json_ler(pasta / "manifesto.json")["resumo"]
    selecao = ler(saida, "selecao_regioes").set_index("regiao")
    regiao = stats["regioes"][0]
    r = selecao.loc[regiao]
    gate = stats["decisao"]
    figura = stats["casos_naturais_e_figuras"]
    politicas = ler(pasta, "politicas")
    pares = le_casos(pasta)
    comuns = janela_primaria(sinteticos_em_comum(pares))
    principais = comuns.loc[comuns.escopo.isin(PRINCIPAIS)]
    avaliacao = por_tipo(principais, cfg, ["escopo", "configuracao_id"])
    tipos = por_tipo(principais.loc[principais.escopo.eq("TOTAL")], cfg, ["tipo", "configuracao_id"])
    gate_tipo = ler(pasta, "criterio_sintetico_por_tipo")
    naturais = ler(pasta, "casos_naturais")
    comparacao = janela_primaria(ler(pasta, "comparacao_variantes"))
    comp_total = comparacao.loc[comparacao.escopo.eq("TOTAL") & comparacao.configuracao_id.isin(DESENHOS)]
    sint = ler(pasta, "sinteticos_estratos")
    servico = janela_primaria(sint.loc[sint.escopo.eq("UDP/53") & sint.tipo.eq("participacao_servico")])
    alt = tabela(
        ("Comparação com ABC compartilhado, TOTAL", "Chaves em comum", "Spearman cauda", "Jaccard P5"),
        [(DESENHOS[g.configuracao_id], n(g.n_comum), d(g.spearman_cauda), d(g.jaccard))
         for g in comp_total.itertuples(index=False)],
    )
    partes = [
        f"# Piloto de validação do Isolation Forest · {regiao}",
        f"**{gate['classificacao']}.** A validação é retrospectiva e usa o calendário diário UTC do Cloud Telescope.",
        "## Seleção e protocolo",
        f"A região apresentou {n(r.dias_observados)}/{n(r.dias_esperados)} dias de cobertura e "
        f"{n(r.sensor_dias_integral)} sensor-dias. O treino de referência da seleção teve "
        f"{n(r.dias_observados_treino)} dias, {n(r.sensor_dias_treino)} sensor-dias, mínimo de "
        f"{n(r.sensores_min_treino)} sensores identificados e diversidade mediana normalizada "
        f"{d(r.diversidade_mediana)}, frente ao piso congelado de {d(r.diversidade_minima_piloto)}. "
        "A seleção anterior à leitura de escores usa cobertura, exposição e diversidade. [Trilha](selecao_regioes.csv)",
        "O piloto preserva a exposição observada para calcular log(1 + pacotes/sensor) e combina "
        "intensidade, dinâmica e composição no ABC. O AB omite a composição. As janelas de treino, reserva e "
        "avaliação são cronológicas e disjuntas dentro de cada bloco. O escopo UDP/53 complementa os quatro "
        "escopos centrais. [Cortes](piloto/cortes_temporais.csv) · [Pré-registro](pre_registro.json)",
        "## Cobertura, alertas e estabilidade",
        limites(politicas, "TOTAL"),
        "O limiar nominal mede a fração de escores de calibração iguais ou mais extremos. Reservas curtas e "
        "empates podem produzir o mesmo conjunto de alertas em mais de um limiar.",
        alt,
        estabilidade_tabela(ler(pasta, "estabilidade")),
        "Jaccard mede sobreposição de conjuntos no ponto de corte. Quando nenhum dos modelos alerta, a "
        "união é vazia e o índice fica ausente. Spearman descreve os postos dos escores entre sementes. "
        "Para o ajuste regional, a estabilidade entre três sementes foi avaliada apenas no TOTAL.",
        "## Resposta a intervenções",
        "Usamos os pares completos presentes nos três desenhos no mesmo escopo. A recuperação exige um "
        "alerta em qualquer dia alterado. A coluna *Trecho original* usa as mesmas chaves antes da alteração. "
        "O ganho por caso compara os dois indicadores. O ganho por data dá peso igual às datas. O IC95% "
        "desse segundo estimador usa reamostragem em blocos "
        "de sete dias. As magnitudes Q75/Q95 vêm de dados anteriores à avaliação.",
        detalhes_sinteticos(avaliacao, "escopos"),
        detalhes_sinteticos(tipos, "tipos"),
        "[Estratos com intensidade, duração e suporte](piloto/sinteticos_estratos.csv) · "
        "[Pares e decisões](piloto/casos_pareados.csv) · [Escalas por região](piloto/escalas_sinteticas.csv)",
        contraste_caso(principais),
    ]
    if not servico.empty:
        partes.append(
            f"Na intervenção de participação UDP/53, o IF de referência recuperou "
            f"{n(servico.n_alertas_injetado.sum())}/{n(servico.n_casos_completos.sum())} trechos alterados "
            f"e sinalizou {n(servico.n_alertas_original.sum())}/{n(servico.n_casos_completos.sum())} originais. "
            "Esse diagnóstico usa a alteração direta da porta, com os demais escopos preservados conforme a hipótese.",
        )
    modos = ["referencia", "compartilhado_calibracao_regional", "local", "local_calibracao_28d", "local_2027"]
    calibracao = janela_primaria(pares.loc[pares.escopo.eq("TOTAL") & pares.alvo_direto & pares.caso_completo
                                          & pares.configuracao_id.isin(modos)])
    comum = calibracao.groupby("caso_id").configuracao_id.transform("nunique").eq(len(modos))
    partes.append(tabela(("Sensibilidade sobre os mesmos casos TOTAL", "Alterados", "Originais"), [
        (DESENHOS.get(modo, "ABC regional, semente 2027"),
         f"{n(g.alerta_injetado.sum())}/{n(len(g))}", f"{n(g.alerta_original.sum())}/{n(len(g))}")
        for modo, g in calibracao.loc[comum].groupby("configuracao_id", sort=True)
    ]))
    escores = ler(pasta, "sinteticos_dias")
    diag = escores.loc[escores.escopo.eq("TOTAL") & escores.periodo.eq("retrospectivo")
                       & escores.configuracao_id.eq("referencia") & escores.alvo_direto
                       & escores.mudou_primitiva].dropna(subset=["escore_original", "escore_injetado", "cauda_injetado"])
    if len(diag):
        subiram = diag.escore_injetado.gt(diag.escore_original).sum()
        partes.append(
            f"O escore compartilhado subiu em {n(subiram)}/{n(len(diag))} dias pareados com alteração, "
            f"com menor cauda empírica de {pct(diag.cauda_injetado.min())} na reserva conjunta. "
            "A baixa recuperação nessa configuração coexistiu com aumentos de escore. A recalibração regional "
            "isolou o efeito da escolha de reserva, mantendo o ajuste das árvores."
        )
    partes.extend([
        "## Casos observados",
        referencias_tabela(ler(pasta, "comparacao_referencias")),
        casos_texto(naturais),
        destaque_composicao(naturais),
        contraponto_composicao(ler(pasta, "contexto_casos_naturais")),
        f"As fichas têm {n(figura['n_casos_naturais'])} observações selecionadas pela primeira data UTC "
        f"de cada classe de concordância no escopo e {n(figura['n_com_controle_descritivo'])} controles "
        "descritivos próximos por dia da semana, exposição e calendário. Desvio log usa a mediana dos 15 dias "
        "anteriores. Os atributos descrevem o contexto e as diferenças entre grupos de alertas. A revisão "
        "independente permanece sem registros. [Fichas](piloto/casos_naturais.csv) · [Séries](piloto/contexto_casos_naturais.csv)",
    ])
    for path in figura["graficos"]:
        partes.append(f"![{Path(path).stem.replace('_', ' ').capitalize()}](piloto/{path})")
    partes.extend([
        "## Decisão e limites",
        tabela(("Critério", "Resultado"), [
            ("Integridade e repetição", "Atendido" if gate["integridade_reproducao"] else "Pendente"),
            ("Cobertura mínima", pct(gate["cobertura_minima_observada"])),
            ("Estabilidade de escores", "Atendida" if gate["estabilidade"] else "Abaixo do critério definido"),
            ("Casos e controles interpretáveis", "Disponíveis" if gate["interpretacao_descritiva"] else "Insuficientes"),
            ("Ganho com IC95% inferior positivo e suporte em famílias distintas", n(gate["n_familias_favoraveis"])),
        ]),
        tabela(("Cenário no ABC de referência", "Pares", "Datas", "Blocos", "Ganho por data (p.p.)", "IC95% por data (p.p.)"),
               [(TIPOS.get(g.tipo, g.tipo), n(g.n_casos_completos), n(g.n_datas_inicio), n(g.blocos_disjuntos),
                 pp(g.ganho_medio_datas), intervalo(g)) for g in gate_tipo.itertuples(index=False)]),
        f"A execução verificou {n(stats['linhas_historicas_repontuadas'])} linhas com ajustes publicados e "
        f"{n(stats['linhas_ajuste_novo_repetidas'])} linhas na repetição de ajustes novos. Foram "
        f"{n(stats['n_ajustes_reusados'])} ajustes reutilizados, {n(stats['n_ajustes_novos'])} novos e "
        f"{n(stats['n_recalibracoes_regionais'])} registros de recalibração regional. O registro aponta "
        f"{n(stats['cortes_temporais_violados'])} violações de cronologia. [Manifesto](piloto/manifesto.json)",
        "Os trechos originais têm estado natural desconhecido. Taxa de alertas nesses trechos mede a "
        "referência pareada do ensaio. A precisão em campo permanece indeterminada. A exposição conta sensores "
        "identificados, com tempo ativo desconhecido. Fevereiro pertence ao acervo já examinado e os intervalos "
        "dos sintéticos dependem das poucas datas efetivas.",
    ])
    return gravar(saida / "relatorio_piloto.md", partes)


def relatorio_replicacao(saida):
    pasta = saida / "rede"
    stats = json_ler(pasta / "manifesto.json")["resumo"]
    fontes = {fase: json_ler(saida / fase / "manifesto.json")["resumo"]
              for fase in ("piloto", "sentinelas", "replicacao")}
    tab = ler(pasta, "comparacao_regioes")
    total = tab.loc[tab.escopo.eq("TOTAL") & tab.configuracao_id.eq("referencia")].sort_values("regiao")
    pri = tab.loc[tab.escopo.isin(PRINCIPAIS) & tab.configuracao_id.eq("referencia")]
    grupos = pri.groupby("escopo", as_index=False)[
        ["n_datas_previstas", "n_pontuadas", "n_nao_pontuadas", "n_alertas", "n_sem_captura"]
    ].sum()
    comum = janela_primaria(ler(pasta, "sinteticos_coorte_comum"))
    comum = comum.loc[comum.escopo.isin(PRINCIPAIS)]
    tipos = janela_primaria(ler(pasta, "sinteticos_rede_por_tipo"))
    tipos = tipos.loc[tipos.universo.eq("25_fora_piloto") & tipos.escopo.eq("TOTAL")]
    desenhos = [*MODOS, "compartilhado_calibracao_regional"]
    etapa = janela_primaria(ler(saida / "sentinelas", "politicas"))
    etapa = etapa.loc[etapa.escopo.eq("TOTAL") & etapa.configuracao_id.isin(desenhos)]
    comparacoes_sentinela = []
    for regiao, g in etapa.groupby("regiao", sort=True):
        linhas = g.set_index("configuracao_id")
        comparacoes_sentinela.append((regiao, *[
            f"{n(linhas.at[nome, 'n_alertas'])}/{n(linhas.at[nome, 'n_pontuadas'])}"
            if nome in linhas.index else "—" for nome in desenhos
        ]))
    partes = [
        "# Replicação regional do Isolation Forest · v01",
        f"O procedimento alcançou {n(stats['n_regioes'])} regiões em {n(stats['n_fases'])} etapas. "
        f"O piloto foi classificado como **{fontes['piloto']['decisao']['classificacao']}**. "
        "O mesmo protocolo, atributos, parâmetros, calendário, sementes e critérios foram mantidos "
        "nas sentinelas e nas demais regiões. [Pré-registro](pre_registro.json)",
        tabela(("Etapa", "Regiões", "Ajustes reutilizados", "Ajustes novos", "Linhas repontuadas", "Casos sintéticos planejados"),
               [(f, ", ".join(r["regioes"]) if f != "replicacao" else n(len(r["regioes"])),
                 n(r["n_ajustes_reusados"]), n(r["n_ajustes_novos"]), n(r["linhas_historicas_repontuadas"]),
                 n(r["n_casos_planejados"])) for f, r in fontes.items()]),
        "### Verificação sentinela",
        f"O manifesto das três sentinelas registra {n(fontes['sentinelas']['cortes_temporais_violados'])} "
        "violações temporais. O quadro mostra alertas por data pontuada em fevereiro, no TOTAL e em 5% nominal, "
        "com os mesmos desenhos já testados no piloto.",
        tabela(("Região", *(DESENHOS[x] for x in desenhos)), comparacoes_sentinela),
        "[Perfis de seleção](selecao_regioes.csv) · [Manifesto sentinela](sentinelas/manifesto.json)",
        "## Disponibilidade e heterogeneidade regional",
        tabela(("Escopo", "Grade prevista", "Pontuadas", "Não pontuadas", "Sem captura", "Alertas", "Taxa sobre pontuadas"),
               [(r.escopo, n(r.n_datas_previstas), n(r.n_pontuadas), n(r.n_nao_pontuadas), n(r.n_sem_captura),
                 n(r.n_alertas), pct(r.n_alertas / r.n_pontuadas) if r.n_pontuadas else "—")
                for r in grupos.itertuples(index=False)]),
        "A tabela regional mostra o TOTAL de fevereiro no ABC compartilhado, sob limiar nominal de 5%. "
        "A tabela de rede preserva os escopos, todas as variantes e as exceções de cobertura.",
        tabela(("Região", "Papel", "Dias observados no acervo", "Pontuadas / previstas", "Alertas", "Spearman",
                "Jaccard", "Pares sintéticos", "Ganho (p.p.)", "Limitação"),
               [(r.regiao, r.papel.replace("_", " "), n(r.dias_observados), capacidade(r), n(r.n_alertas),
                 d(r.spearman_mediano), d(r.jaccard_mediano), n(r.n_casos_completos), pp(r.ganho_pareado),
                 r.limitacao.replace("_", " ")) for r in total.itertuples(index=False)]),
        "[Tabela regional completa](rede/comparacao_regioes.csv) · [Políticas e cobertura](rede/politicas_rede.csv) · "
        "[Estabilidade por região](rede/estabilidade_rede.csv)",
        "## Intervenções em coortes comuns",
        "Os números confrontam ABC compartilhado, ABC regional e AB compartilhado nas mesmas chaves de casos "
        "completos, sob o corte nominal de 5% em fevereiro. Os intervalos consideram datas, com todas as "
        "regiões do mesmo dia na mesma unidade de reamostragem.",
        detalhes_sinteticos(comum, "escopos"),
        "### Sensibilidade no TOTAL, fora da região de desenvolvimento",
        detalhes_sinteticos(tipos, "tipos"),
        "[Coorte comum](rede/sinteticos_coorte_comum.csv) · [Resultados por tipo com e sem piloto](rede/sinteticos_rede_por_tipo.csv)",
        "## Referências e interpretação",
        referencias_tabela(ler(pasta, "comparacao_referencias_rede")),
        "O ABC compartilhado usa o ajuste conjunto às 26 regiões a cada bloco. O ABC regional ajusta árvores "
        "e cauda dentro de cada série. Na calibração adaptada, preservam-se as árvores compartilhadas "
        "e altera-se apenas a reserva de cauda. A execução mede replicação do procedimento dentro da rede e "
        "mantém fevereiro como avaliação retrospectiva. NB2 e a referência histórica permitem comparar perfis de decisão.",
        "As intervenções sintetizam mudanças controladas de volume, dinâmica, composição e concentração. "
        "Desempenho em alterações naturais, qualidade causal e transferência a regiões fora da rede "
        "dependem de outras observações e de revisão independente. O catálogo histórico de episódios permanece "
        "publicado em sua versão original. [Manifesto de rede](rede/manifesto.json)",
    ]
    return gravar(saida / "relatorio_replicacao.md", partes)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--saida", type=Path, default=RAIZ / "outputs/validacao_if/v01")
    args = parser.parse_args()
    saida = args.saida.resolve()
    if not saida.is_relative_to((RAIZ / "outputs/validacao_if").resolve()):
        raise ValueError("Aponte para o diretório versionado abaixo de outputs/validacao_if.")
    config = json_ler(PASTA / "config.json")
    cfg = json_ler(RAIZ / config["config_historica"])
    print(relatorio_piloto(saida, cfg))
    if (saida / "rede" / "manifesto.json").is_file():
        print(relatorio_replicacao(saida))


if __name__ == "__main__":
    main()

