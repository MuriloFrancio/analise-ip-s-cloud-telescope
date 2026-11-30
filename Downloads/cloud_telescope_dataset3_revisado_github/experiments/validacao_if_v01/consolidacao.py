"""Publish an academic revision from the signed pilot and regional results."""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

import pandas as pd
from docx import Document
from docx.shared import Cm
from matplotlib.backends.backend_agg import FigureCanvasAgg
from matplotlib.figure import Figure

from .dados import PASTA, RAIZ, aferir_arquivo, json_ler
from .execucao import FASES, verificar_lote
from .metricas import por_tipo, sinteticos_em_comum


BASE = RAIZ / "entrega_final_ia_2026_2"
DESTINO = BASE / "revisao_validacao_if_v01"
RELATORIO = "Relatorio_Validacao_IF_Cloud_Telescope_IA_2026_2"
PACOTE = "Reproducao_Validacao_IF_v01.zip"
ARQ_PREVIO = BASE / "Relatorio_Final_Cloud_Telescope_IA_2026_2.docx"
MODOS = {
    "referencia": "ABC compartilhado",
    "local": "ABC regional",
    "intensidade_dinamica": "AB compartilhado",
    "compartilhado_calibracao_regional": "ABC compartilhado, reserva regional",
}
ESCOPOS = ("TOTAL", "TCP", "UDP", "ICMP")
TIPOS = {
    "aumento": "Aumento", "reducao": "Redução", "persistencia": "Patamar", "rampa": "Rampa",
    "composicao": "Composição", "concentracao": "Concentração", "participacao_servico": "Participação UDP/53",
}


def fmt(x, casas=0):
    if pd.isna(x):
        return "indisponível"
    return f"{x:,.{casas}f}".translate(str.maketrans(",.", ".,"))


def percent(x):
    return fmt(100*x, 1) + "%" if pd.notna(x) else "indisponível"


def ganho(x):
    return f"{x*100:+.1f}".replace(".", ",") + " p.p." if pd.notna(x) else "indisponível"


def intervalo(row):
    return (f"{ganho(row.ic95_inf)} a {ganho(row.ic95_sup)}" if pd.notna(row.ic95_inf)
            else "controle temporal insuficiente")


def ler(run, name):
    return pd.read_csv(run / (name + ".csv"), low_memory=False)


def consolidados(run):
    pre = json_ler(run / "pre_registro.json")
    aferir_arquivo(run / "selecao_regioes.csv", pre["selecao_sha256"])
    identidade = pre["identidade"]
    res = {f: verificar_lote(run / f, identidade) for f in (*FASES, "rede")}
    if res["rede"]["n_regioes"] != 26 or res["piloto"]["decisao"]["classificacao"] == "Necessita correção":
        raise ValueError("A revisão acadêmica exige a replicação conferida nas 26 regiões.")
    return pre, res


def graficos(run, saida, regional):
    pasta = saida / "figuras"
    pasta.mkdir()
    antigos = {
        "01_series_piloto.png": "serie_temporal_piloto.png",
        "02_taxa_e_composicao.png": "taxa_composicao_piloto.png",
    }
    for destino, origem in antigos.items():
        shutil.copyfile(run / "piloto/graficos" / origem, pasta / destino)
    pares_piloto = sinteticos_em_comum(ler(run, "piloto/casos_pareados"))
    pares_piloto = pares_piloto.loc[pares_piloto.escopo.eq("TOTAL") & pares_piloto.limiar.eq(.05)
                                  & pares_piloto.periodo.eq("retrospectivo")]
    por_cenario = pares_piloto.groupby(["configuracao_id", "tipo"], as_index=False).agg(
        alterado=("alerta_injetado", "mean"), original=("alerta_original", "mean"),
        n=("caso_id", "size"),
    )
    ordem_piloto = [k for k in TIPOS if k in set(por_cenario.tipo)]
    fig = Figure(figsize=(10, 6.1), layout="constrained")
    FigureCanvasAgg(fig)
    eixos = fig.subplots(3, 1, sharex=True, sharey=True)
    for i, (ax, modo) in enumerate(zip(eixos, tuple(MODOS)[:3], strict=True)):
        g = por_cenario.loc[por_cenario.configuracao_id.eq(modo)].set_index("tipo").loc[ordem_piloto]
        x = range(len(g))
        ax.bar(x, 100*g.alterado, .52, color="#1c5f79", label="Trecho alterado")
        ax.scatter(x, 100*g.original, color="#a04a28", marker="D", s=28, label="Trecho original", zorder=5)
        ax.set_ylim(-5, 100)
        ax.set_yticks([0, 50, 100], ["0%", "50%", "100%"])
        ax.set_title(MODOS[modo], loc="left", fontsize=11)
        ax.spines[["top", "right"]].set_visible(False)
        ax.grid(axis="y", alpha=.22)
        if i == 0:
            ax.legend(frameon=False, fontsize=9, loc="upper right")
        ax.set_xticks(range(len(g)), [f"{TIPOS[k]}\n(n={g.at[k,'n']})" for k in ordem_piloto], fontsize=9)
    fig.suptitle("Piloto · fevereiro TOTAL · casos pareados em comum, corte nominal de 5%", fontsize=14)
    fig.savefig(pasta / "03_sinteticos_piloto.png", dpi=165, facecolor="white")
    g = regional.loc[regional.configuracao_id.eq("referencia") & regional.escopo.isin(ESCOPOS)]
    q = g.pivot(index="regiao", columns="escopo", values="n_pontuadas").loc[:, list(ESCOPOS)]
    a = g.pivot(index="regiao", columns="escopo", values="n_alertas").loc[q.index, list(ESCOPOS)]
    fig = Figure(figsize=(11, 7.9), layout="constrained")
    FigureCanvasAgg(fig)
    left, right = fig.subplots(1, 2, sharey=True)
    for ax, frame, title, cmap in [
        (left, q, "Dias com escore de 29 em fevereiro", "Blues"),
        (right, a, "Alertas IF na cauda nominal de 5%", "YlGn"),
    ]:
        ax.imshow(frame, cmap=cmap, aspect="auto", interpolation="nearest")
        ax.set_xticks(range(4), frame.columns)
        ax.set_yticks(range(len(q)), q.index, fontsize=8)
        ax.set_title(title, fontsize=12)
        for y, row in enumerate(frame.to_numpy()):
            for x, n in enumerate(row):
                forte = n > .66 * frame.max().max()
                ax.text(x, y, str(n), ha="center", va="center", color="white" if forte else "#16324a", fontsize=8)
    fig.savefig(pasta / "04_cobertura_alertas_rede.png", dpi=165, facecolor="white")

    net = ler(run, "rede/sinteticos_rede_por_tipo")
    net = net.loc[net.escopo.eq("TOTAL") & net.limiar.eq(.05) & net.universo.eq("25_fora_piloto")]
    ordem = [x for x in TIPOS if x in set(net.tipo)]
    fig = Figure(figsize=(11, 5.5), layout="constrained")
    FigureCanvasAgg(fig)
    ax = fig.subplots()
    for i, (modo, cor) in enumerate(zip(tuple(MODOS)[:3], ("#154563", "#0d826f", "#a04a28"), strict=True)):
        y = net.loc[net.configuracao_id.eq(modo)].set_index("tipo").loc[ordem]
        pos = pd.Series(range(len(ordem)), dtype=float) + (i-1)*.17
        ax.scatter(pos, 100*y.ganho_medio_datas, label=MODOS[modo], color=cor, zorder=3)
        ax.vlines(pos, 100*y.ic95_inf, 100*y.ic95_sup, color=cor, lw=1.4)
    ax.set_xticks(range(len(ordem)), [TIPOS[x] for x in ordem], rotation=0)
    ax.axhline(0, color="#566b79", ls="--", lw=1)
    ax.set_ylabel("Ganho pareado da taxa de alerta (p.p.)")
    ax.set_title("TOTAL em fevereiro · casos em comum nas 25 regiões fora do piloto")
    ax.spines[["top", "right"]].set_visible(False)
    ax.grid(axis="y", alpha=.22)
    ax.legend(frameon=False, loc="upper left")
    fig.savefig(pasta / "05_ganho_sintetico_rede.png", dpi=165, facecolor="white")
    return sorted(pasta.glob("*.png"))


def montar_word(run, saida, pre, res, figuras):
    from gerar_relatorio import legenda, tabela

    d = Document(ARQ_PREVIO)
    inicio = next(p._p for p in d.paragraphs if p.text == "5 Modelagem e avaliação")
    for el in [inicio, *inicio.itersiblings()]:
        if not el.tag.endswith("}sectPr"):
            el.getparent().remove(el)
    d.paragraphs[0].text = "Validação regional do Isolation Forest no Cloud Telescope Dataset 3"
    d.paragraphs[1].text = "Detecção não supervisionada em tráfego passivo · Inteligência Artificial I"
    for paragraph in d.paragraphs:
        if paragraph.text.startswith("Em que medida o Isolation Forest"):
            paragraph.text = (
                "Como avaliar uma metodologia não supervisionada de detecção de comportamentos incomuns em "
                "séries do tráfego passivo, usando Isolation Forest? O estudo valida a cadeia em uma região, "
                "aplica o protocolo a três perfis sentinela e compara o comportamento nas 26 regiões AWS. "
                "As referências de contagem auxiliam a interpretação. A investigação de eventos externos é complementar."
            )
        if paragraph.text.startswith("Em Osaka, 113"):
            paragraph.text = (
                "A disponibilidade integral varia entre regiões. A seleção do piloto e das sentinelas "
                "usa essa cobertura e atributos anteriores à avaliação, conforme a seção 5.1."
            )
    d.tables[0].cell(3, 1).text = "3.0 · validação IF v01 com piloto, sentinelas e replicação regional"
    d.tables[0].cell(4, 1).text = (
        "Repositório analise-ip-s-cloud-telescope [8]. Código em experiments/validacao_if_v01 e resultados "
        "em outputs/validacao_if/v01. Reprodução no pacote desta revisão."
    )
    d.core_properties.title = d.paragraphs[0].text
    d.core_properties.author = "Murilo Francio"

    h = d.add_heading
    p = d.add_paragraph
    def tab(t, headers, rows, widths):
        legenda(d, t)
        tabela(d, [headers, *rows], widths)

    def fig(i, title, path):
        para = d.add_paragraph()
        para.paragraph_format.keep_with_next = True
        para.add_run().add_picture(str(path), width=Cm(15.6))
        legenda(d, f"Figura {i}. {title}").paragraph_format.keep_with_next = False

    piloto = pre["piloto"]
    escolha = ler(run, "selecao_regioes")
    rpil = escolha.loc[escolha.regiao.eq(piloto)].iloc[0]
    decisao = res["piloto"]["decisao"]
    regional = ler(run, "rede/comparacao_regioes")
    politica = ler(run, "piloto/politicas")
    comparacao = ler(run, "rede/sinteticos_coorte_comum")
    casos = ler(run, "piloto/casos_pareados")
    cfg = json_ler(RAIZ / "config/marco_02/fase_22.json")
    base_piloto = sinteticos_em_comum(casos)
    base_piloto = base_piloto.loc[base_piloto.escopo.eq("TOTAL") & base_piloto.periodo.eq("retrospectivo")
                                 & base_piloto.limiar.eq(.05)]
    comparativo_piloto = por_tipo(base_piloto, cfg, ["configuracao_id"])
    tipos_piloto = ler(run, "piloto/criterio_sintetico_por_tipo")
    natural = ler(run, "piloto/casos_naturais")
    rede = comparacao.loc[comparacao.escopo.eq("TOTAL") & comparacao.periodo.eq("retrospectivo") & comparacao.limiar.eq(.05)]
    p05 = regional.loc[regional.escopo.isin(ESCOPOS) & regional.configuracao_id.eq("referencia")]
    n_p05 = int(p05.n_pontuadas.sum())
    n_grade = int(p05.n_datas_previstas.sum())
    alertas_p05 = int(p05.n_alertas.sum())

    h("5 Modelagem e avaliação", 1)
    h("5.1 Formulação e protocolo", 2)
    p("A experiência usa a chave região AWS do sensor × dia UTC × escopo. O treino não supervisionado pontua "
      "padrões de intensidade, dinâmica e composição no tráfego recebido. O estudo começa com TOTAL, TCP, UDP "
      "e ICMP. A análise complementar UDP/53 usa o serviço escolhido por volume inicial no Marco 2.")
    p(f"O piloto {piloto} tinha {rpil.dias_observados}/{rpil.dias_esperados} dias observados e "
      f"{fmt(rpil.sensor_dias_integral)} sensor-dias no acervo. Até 15/11, foram {rpil.dias_observados_treino} "
      f"dias, {rpil.sensor_dias_treino} sensor-dias e diversidade mediana de {fmt(rpil.diversidade_mediana,3)}, "
      f"acima do mínimo {fmt(rpil.diversidade_minima_piloto,3)}. A seleção combinou cobertura integral, "
      "exposição e diversidade de protocolos medida antes da avaliação. Os perfis sentinela foram congelados no mesmo registro.")
    p("Usamos oito blocos cronológicos de até 14 dias, com treino expansivo, reserva de calibração anterior "
      "à prova e calendário comum. Desenvolvimento cobre dezembro de 2023 e janeiro de 2024. Fevereiro de "
      "2024 é a avaliação retrospectiva que já fazia parte do acervo. A reprodução controlada testa "
      "transferência interna do procedimento. As regiões da rede já integram o ajuste compartilhado no passado.")
    h("5.2 Referência e modelo", 2)
    p("O IF atribui escores por facilidade de isolamento em partições aleatórias [3]. Usamos 100 árvores "
      "na referência, max_samples = min(256, n de treino), max_features = 1 e sementes 42, 711 e 2027 "
      "para estabilidade. A decisão compara o escore invertido com a fração de escores de reserva iguais "
      "ou maiores. 2%, 5% e 10% são orçamentos nominais de cauda. Em uma reserva local de 10 a 14 datas, "
      "o menor degrau positivo vai de 7,14% a 10%. Os cortes de 2% e 5% exigem superar todos os escores "
      "da reserva, por isso podem resultar nas mesmas decisões.")
    p("Comparamos ABC compartilhado, ABC regional e AB compartilhado. Em TOTAL, incluímos calibração de "
      "28 dias, sensibilidades de 50/200 árvores, normalização regional e cauda regional com a floresta "
      "compartilhada preservada. Esta última isola a mudança de população de calibração da mudança no ajuste das árvores.")
    p("A NB2 modela contagens com média condicionada à região, dia da semana e exposição. Sua variância é "
      "μ + αμ² [4]. A referência robusta usa a taxa por sensor e o desvio frente ao histórico. As decisões "
      "dessas referências foram reaproveitadas do Marco 2.")
    h("5.3 Transformações e tratamento de classes", 2)
    p("A usa log(1 + pacotes/sensor). B adiciona diferença diária, dispersão dos sete dias anteriores e "
      "desvio contra mediana dos 15 dias anteriores. C adiciona frações de protocolo e HHI de portas no "
      "TOTAL ou participação nos outros escopos. O HHI soma os quadrados das frações de cada porta. "
      "Lacunas ficam sem escore, ao passo que zero com exposição é "
      "uma observação válida. Não há rótulos independentes que justifiquem balanceamento supervisionado.")
    p("As injeções usam Q75 e Q95 estimados até 15/11 por região. Os ensaios alteram volume para cima ou "
      "para baixo, criam patamares e rampas, redistribuem composição entre protocolos ou concentração entre portas. "
      "UDP/53 testa aumento de participação com volume UDP constante. Árvores, reservas, datas e exposição "
      "permanecem as mesmas em cada par. Um caso completo tem escore em todos os dias da intervenção. "
      "A recuperação conta ao menos um alerta no trecho. O ganho é a diferença pareada em relação ao "
      "original, cuja condição de anomalia é desconhecida. O IC95% reamostra blocos de sete datas [9].")
    h("5.4 Análise de erros e limites", 2)
    h("5.4.1 Piloto e decisão congelada", 3)
    p(f"Classificação: {decisao['classificacao']}. A reconstrução repontuou "
      f"{fmt(res['piloto']['linhas_historicas_repontuadas'])} chaves com ajustes assinados e repetiu "
      f"{fmt(res['piloto']['linhas_ajuste_novo_repetidas'])} chaves de ajustes novos. "
      f"A menor fração pontuável por escopo e período foi {percent(decisao['cobertura_minima_observada'])}. "
      f"Os cenários com ganho compatível com o critério cobriram {decisao['n_familias_favoraveis']} famílias. "
      "O protocolo exige duas famílias distintas para aprovação plena.")
    tab("Piloto, fevereiro. Referência no corte de 5%, com três sementes para o ranking bruto.",
        ("Escopo", "Pontuadas/previstas", "Alertas", "Spearman mediano"), [
            (r.escopo, f"{r.n_pontuadas}/{r.n_datas_previstas}", r.n_alertas,
             fmt(decisao["spearman_mediano_por_escopo"].get(r.escopo, float("nan")), 3))
            for r in politica.loc[politica.escopo.isin(ESCOPOS) & politica.configuracao_id.eq("referencia")
                                 & politica.periodo.eq("retrospectivo") & politica.limiar.eq(.05)].itertuples()
        ], (2.65, 4.6, 3.2, 5.35))
    fig(2, "Séries diárias do piloto com alertas e exposição observada. Fonte: piloto/pontuacoes.csv.", figuras[0])
    tab("Fevereiro TOTAL no piloto, apenas casos sintéticos completos em comum entre os três métodos.",
        ("Configuração", "Injetado", "Original", "Ganho médio por data", "IC95% por blocos"), [
            (MODOS[r.configuracao_id], f"{r.n_injetados}/{r.n_casos_completos}",
             f"{r.n_originais}/{r.n_casos_completos}", ganho(r.ganho_medio_datas), intervalo(r))
            for r in comparativo_piloto.itertuples()
        ], (4.1, 2.05, 2.05, 3.0, 4.6))
    fig(3, "Respostas por tipo de intervenção no piloto, em casos comuns. Fonte: piloto/casos_pareados.csv.", figuras[2])
    alvo = casos.loc[casos.caso_completo & casos.alvo_direto & casos.escopo.eq("TOTAL")
                     & casos.periodo.eq("retrospectivo") & casos.limiar.eq(.05)]
    sens = alvo.loc[alvo.configuracao_id.isin([
        "referencia", "compartilhado_calibracao_regional", "local", "local_calibracao_28d", "local_2027",
    ])]
    mesmos = sens.groupby("caso_id").configuracao_id.transform("nunique")
    sens = sens.loc[mesmos.eq(5)]
    nomes_sens = {**MODOS, "local_calibracao_28d": "ABC regional, 28 dias", "local_2027": "ABC regional, semente 2027"}
    tab("Sensibilidade no piloto, TOTAL em fevereiro, nos mesmos casos completos a 5%.",
        ("Modelo e política", "Alertas com injeção", "Alertas no original"), [
            (nomes_sens[k], f"{int(g.alerta_injetado.sum())}/{len(g)}", f"{int(g.alerta_original.sum())}/{len(g)}")
            for k, g in sens.groupby("configuracao_id", sort=True)
        ], (7.6, 4.1, 4.1))
    dias = ler(run, "piloto/sinteticos_dias")
    pares_dias = dias.loc[
        dias.escopo.eq("TOTAL") & dias.periodo.eq("retrospectivo") & dias.alvo_direto & dias.mudou_primitiva
        & dias.configuracao_id.eq("referencia")
    ].dropna(subset=["escore_original", "escore_injetado", "cauda_injetado"])
    if len(pares_dias):
        sobe = int(pares_dias.escore_injetado.gt(pares_dias.escore_original).sum())
        min_cauda = percent(pares_dias.cauda_injetado.min())
        p(f"A floresta compartilhada aumentou o escore em {sobe}/{len(pares_dias)} dias de intervenção pareados, "
          f"mas a menor cauda na calibração conjunta foi {min_cauda}. "
          "A comparação que muda apenas a reserva mostra que a escala da cauda importa para converter "
          "um aumento do escore em alerta.")
    casos_exemplo = base_piloto.loc[base_piloto.configuracao_id.eq("intensidade_dinamica")
                                   & base_piloto.alerta_injetado.eq(True) & base_piloto.alerta_original.eq(False)]
    omissoes = base_piloto.loc[base_piloto.configuracao_id.eq("referencia") & base_piloto.alerta_injetado.eq(False)]
    exemplos = casos_exemplo.loc[casos_exemplo.caso_id.isin(omissoes.caso_id)].sort_values(["inicio_utc", "caso_id"])
    if not exemplos.empty:
        e = exemplos.iloc[0]
        p(f"No primeiro caso comparável em que AB reagiu e ABC compartilhado ficou sem alerta, "
          f"introduzimos {TIPOS[e.tipo].lower()} de {e.duracao_dias} dias a partir de {e.inicio_utc}, "
          f"com magnitude Q{int(100*e.quantil_magnitude)}. O trecho original ficou sem alerta em AB. "
          f"O identificador {e.caso_id} permite consultar os escores diários.")
    tab("Efeitos por tipo no piloto, TOTAL em fevereiro, ABC compartilhado a 5%.",
        ("Intervenção", "Casos", "Datas", "Recuperados", "Originais", "IC95% do ganho"), [
            (TIPOS[r.tipo], r.n_casos_completos, r.n_datas_inicio, r.n_injetados, r.n_originais, intervalo(r))
            for r in tipos_piloto.itertuples()
        ], (3.45, 1.4, 1.45, 2.25, 2.05, 5.2))
    servico = casos.loc[casos.escopo.eq("UDP/53") & casos.configuracao_id.eq("referencia")
                        & casos.periodo.eq("retrospectivo") & casos.limiar.eq(.05)
                        & casos.caso_completo & casos.tipo.eq("participacao_servico")]
    if not servico.empty:
        p(f"No contraste complementar UDP/53, a redistribuição de pacotes para a porta 53 com o mesmo "
          f"volume UDP produziu {int(servico.alerta_injetado.sum())}/{len(servico)} alertas nos alterados, "
          f"ante {int(servico.alerta_original.sum())}/{len(servico)} nos originais. "
          "O recorte privilegia um serviço com volume suficiente no treino e tem propósito exploratório.")
    if not natural.empty:
        exemplos = natural.loc[natural.escopo.eq("TOTAL")].head(3)
        tab("Dias naturais de TOTAL escolhidos por classe de decisão e ordem UTC. Revisão independente em aberto.",
            ("Dia UTC", "Classe", "Pacotes/sensor", "Desvio em log", "HHI UDP", "Dia comparável"), [
                (r.data_utc, r.grupo_decisao.replace("_", " "), fmt(r.taxa_por_sensor, 1),
                 fmt(r.desvio_log15,3), fmt(r.hhi_udp,3), r.data_controle_utc)
                for r in exemplos.itertuples()
            ], (2.55, 3.7, 2.8, 2.5, 1.6, 2.65))
    fig(4, "Taxa e composição nos dias do piloto. Fonte: piloto/contexto_casos_naturais.csv.", figuras[1])
    contexto = ler(run, "piloto/contexto_casos_naturais")
    contraste = contexto.loc[contexto.escopo.eq("TOTAL") & contexto.sinalizado_p05.eq(False)
                             & contexto.anomalia_nb2.eq(False)].sort_values(
        ["distancia_composicao", "data_utc"], ascending=[False, True]
    )
    if not contraste.empty:
        c = contraste.iloc[0]
        p(f"Entre as janelas de contexto, {c.data_utc} apresentou distância de composição de "
          f"{fmt(c.distancia_composicao,3)} e desvio de taxa em log de {fmt(c.desvio_log15,3)}, "
          "com ausência de alerta em IF e NB2. O exemplo mostra a diferença entre variação mensurada "
          "e decisão de cauda. Sua condição de anomalia natural permanece sem adjudicação.")
    p("Os exemplos com discordância foram preservados para revisão. Os dias comparáveis têm o mesmo "
      "escopo e período, com preferência pelo dia da semana, exposição semelhante e proximidade temporal. "
      "As decisões e os atributos descrevem o tráfego observado, com rótulos naturais ainda ausentes.")
    h("5.4.2 Sentinelas e replicação controlada", 3)
    rnames = {piloto, *pre["sentinelas"].values()}
    tab("Réplicas sentinela e piloto. TOTAL, referência compartilhada em fevereiro.", 
        ("Região", "Perfil congelado", "Dias no acervo", "Dias pontuados", "Alertas"), [
            (r.regiao, {"piloto":"Piloto", "menor_cobertura_integral":"Menor cobertura",
                        "maior_sensor_dias_treino":"Maior exposição inicial",
                        "menor_entropia_entre_cobertas":"Menor diversidade entre cobertas"}[r.papel],
             f"{r.dias_observados}/156", f"{r.n_pontuadas}/{r.n_datas_previstas}", r.n_alertas)
            for r in p05.loc[p05.regiao.isin(rnames) & p05.escopo.eq("TOTAL")].itertuples()
        ], (3.0, 4.8, 2.85, 2.85, 2.3))
    contraste_sent = regional.loc[regional.regiao.isin(pre["sentinelas"].values()) & regional.escopo.eq("TOTAL")
                                  & regional.configuracao_id.isin(MODOS)]
    sent_pares = contraste_sent.assign(
        decisao=contraste_sent.n_alertas.astype(str) + "/" + contraste_sent.n_pontuadas.astype(str)
    ).pivot(index="regiao", columns="configuracao_id", values="decisao")
    tab("Alertas/dias pontuados nas sentinelas. TOTAL de fevereiro, corte de 5%.",
        ("Região", "ABC conj.", "ABC regional", "AB conj.", "ABC conj. com reserva regional"), [
            (regiao, *(linha[m] for m in MODOS)) for regiao, linha in sent_pares.iterrows()
        ], (3.2, 2.75, 2.9, 2.55, 4.4))
    p(f"A replicação registrou {res['rede']['n_regioes']} regiões. Nos quatro escopos centrais em fevereiro, "
      f"o ABC compartilhado pontuou {fmt(n_p05)}/{fmt(n_grade)} posições e marcou {fmt(alertas_p05)}. "
      "A cobertura e a composição diferem entre regiões. Cada escopo é uma unidade analítica, "
      "com possibilidade de agregações sobre os mesmos pacotes. As tabelas de rede registram chaves ausentes.")
    fig(5, "Cobertura de escores e contagem de alertas por região. Fonte: rede/comparacao_regioes.csv.", figuras[3])
    tab("Rede, TOTAL em fevereiro. Recuperação nas mesmas intervenções observáveis nos três modelos.",
        ("Configuração", "Injetado", "Original", "Ganho médio por data", "IC95% por blocos"), [
            (MODOS[r.configuracao_id], f"{r.n_injetados}/{r.n_casos_completos}",
             f"{r.n_originais}/{r.n_casos_completos}", ganho(r.ganho_medio_datas), intervalo(r))
            for r in rede.itertuples()
        ], (4.1, 2.05, 2.05, 3.0, 4.6))
    fig(6, "Ganhos e intervalos por tipo fora do piloto. Fonte: rede/sinteticos_rede_por_tipo.csv.", figuras[4])
    por_cenario = ler(run, "rede/sinteticos_rede_por_tipo")
    fora = por_cenario.loc[por_cenario.universo.eq("25_fora_piloto") & por_cenario.escopo.eq("TOTAL")
                           & por_cenario.limiar.eq(.05)].set_index(["configuracao_id", "tipo"])
    ab_vol = fora.loc[("intensidade_dinamica", "aumento")]
    ab_pat = fora.loc[("intensidade_dinamica", "persistencia")]
    ab_comp = fora.loc[("intensidade_dinamica", "composicao")]
    p(f"Fora do piloto, AB no TOTAL apresentou ganho de {ganho(ab_vol.ganho_medio_datas)} para aumento "
      f"e {ganho(ab_pat.ganho_medio_datas)} para patamar. Na composição, o ganho foi "
      f"{ganho(ab_comp.ganho_medio_datas)}. O AB usa o volume TOTAL e sua dinâmica, portanto uma "
      "redistribuição que conserva o TOTAL deixa esses atributos iguais. A resposta deve ser interpretada "
      "por tipo e escopo.")
    rede_lim = ler(run, "rede/politicas_rede")
    rede_lim = rede_lim.loc[rede_lim.escopo.eq("TOTAL") & rede_lim.periodo.eq("retrospectivo")
                            & rede_lim.configuracao_id.isin(MODOS)]
    regra_lim = rede_lim.groupby(["configuracao_id", "limiar"], as_index=False)[["n_alertas", "n_pontuadas"]].sum()
    tab("Sensibilidade dos alertas naturais no TOTAL da rede. Os denominadores incluem as chaves pontuáveis de cada regra.",
        ("Configuração", "Limiar 2%", "Limiar 5%", "Limiar 10%"), [
            (MODOS[mode], *(f"{int(r.n_alertas)}/{int(r.n_pontuadas)}"
                           for r in regra_lim.loc[regra_lim.configuracao_id.eq(mode)].sort_values("limiar").itertuples()))
            for mode in MODOS
        ], (6.8, 3.0, 3.0, 3.0))
    ref_nb2 = ler(run, "rede/comparacao_referencias_rede")
    nb = ref_nb2.loc[ref_nb2.escopo.eq("TOTAL") & ref_nb2.periodo.eq("retrospectivo")
                     & ref_nb2.referencia.eq("anomalia_nb2")].iloc[0]
    p(f"No TOTAL em fevereiro, as {nb.n_comum} chaves com IF e NB2 permitiram observar "
      f"{nb.ambos_alerta} alertas em comum, {nb.so_a} exclusivos do IF, {nb.so_b} exclusivos da NB2 "
      f"e {nb.nenhum} sem alerta. A comparação descreve decisões sobre dimensões distintas do tráfego.")
    if (run / "contexto_alertas_rede.csv").is_file():
        alertas = ler(run, "contexto_alertas_rede")
        exemplos = alertas.loc[alertas.escopo.eq("TOTAL") & alertas.periodo.eq("retrospectivo")
                               & alertas.configuracao_id.eq("referencia") & alertas.regiao.ne(piloto)
                               & alertas.anomalia_nb2.eq(False)].sort_values(["data_utc", "regiao"])
        if not exemplos.empty:
            e = exemplos.iloc[0]
            p(f"O primeiro alerta exclusivo do IF fora do piloto em TOTAL, por data e região, foi "
              f"{e.regiao} em {e.data_utc}. Observamos {fmt(e.taxa_por_sensor,1)} pacotes/sensor frente "
              f"à mediana histórica de {fmt(e.mediana_taxa_15,1)}, distância de composição "
              f"{fmt(e.distancia_composicao,3)} e HHI UDP {fmt(e.hhi_udp,3)}. "
              "Esses valores descrevem a observação. As fichas por data, região, mecanismo de decisão "
              "e escopo constam em contexto_alertas_rede.csv.")
    p("A avaliação informa desacordos entre estratégias, variação do ranking e resolução de cauda por reserva. "
      "Alta estabilidade do ranking pode coexistir com trocas nos alertas ao fixar um limiar. "
      "O ganho é condicional a intervenções conhecidas, com dependência entre escopos e datas. "
      "Conforme o protocolo, um período posterior reservado e revisão de casos reais ainda são necessários.")
    h("6 Conclusão e condições de uso", 1)
    h("6.1 Resposta à pergunta", 2)
    p("O fluxo registrou de forma reproduzível alterações incomuns no tráfego passivo, com piloto e "
      "replicação operacional nas 26 regiões. O detector é útil para gerar candidatos, com características "
      "de intensidade, dinâmica e composição auditáveis. As medidas sintéticas mostram sensibilidade "
      "a cenários específicos e tornam transparentes as diferenças entre estratégias e calibrações.")
    p("A comparação com trechos originais mede ganho sob intervenção. A precisão em anomalias naturais "
      "permanece desconhecida. O catálogo original de episódios e as análises com eventos ficam vinculados "
      "às versões anteriores do projeto. Osaka é uma investigação exploratória de coincidência temporal.")
    h("6.2 Disponibilização e monitoramento", 2)
    p("A aplicação prevista é triagem de casos. Revisar cobertura e exposição, composição e desvios "
      "para cada escopo, com os parâmetros congelados. A interpretação depende de contexto e de adjudicação "
      "independente, especialmente onde há poucos dias de calibração ou baixa cobertura.")
    h("7 Reprodução e responsabilidade", 1)
    h("7.1 Execução e arquivos", 2)
    p("O pacote contém o pré-registro, os módulos novos, as tabelas de replicação, as figuras e o mapa "
      "dos artefatos completos. Execute a validação por etapas em diretório versionado. Os ajustes antigos "
      "continuam no Marco 2, e os ajustes adicionais ficam em seus lotes. Os manifestos registram cada "
      "origem, escore, versão e corte. As suítes focais verificam contratos, testes sintéticos e "
      "agrupamento de episódios. Seus resultados são evidência de engenharia.")
    log_focal = run / "testes_focais_com_recalibracao.txt"
    if not log_focal.is_file():
        log_focal = run / "testes_focais.txt"
    if log_focal.is_file():
        bruto = log_focal.read_bytes()
        log = bruto.decode("utf-16" if bruto.startswith((b"\xff\xfe", b"\xfe\xff")) else "utf-8-sig")
        n_testes = re.findall(r"(\d+) passed", log)
        if n_testes:
            p(f"A regressão focal desta rodada registrou {n_testes[-1]} testes aprovados. "
              "O log integra o pacote de reprodução.")
    h("7.2 Uso de inteligência artificial", 2)
    p("Murilo Francio é o autor identificado. ChatGPT/Codex apoiou implementação, testes e consolidação "
      "documental. Os resultados vêm dos artefatos versionados. A avaliação humana independente dos "
      "casos permanece uma etapa futura.")
    h("8 Referências e alterações", 1)
    previo = Document(ARQ_PREVIO)
    for paragraph in previo.paragraphs:
        if re.match(r"^\[\d+\]\s", paragraph.text):
            p(paragraph.text)
    p("A revisão 3.0 incorpora a validação experimental IF v01. A entrega 2.0 permanece arquivada como "
      "documentação preliminar. Protocolo, scripts, planilhas e manifestos documentam as alterações.")
    d.save(saida / (RELATORIO + ".docx"))


def pdf_word(saida):
    from exportar_relatorio_pdf import preparar_html
    from gerar_relatorio import NOME as NOME_PREVIO
    fonte = saida / (RELATORIO + ".docx")
    edge = Path(os.environ["ProgramFiles(x86)"]) / "Microsoft/Edge/Application/msedge.exe"
    with TemporaryDirectory(prefix="ia_validacao_if_") as tmp:
        pasta = Path(tmp)
        html = pasta / (RELATORIO + ".html")
        html.write_text(preparar_html(fonte).replace(f"<title>{NOME_PREVIO}</title>", f"<title>{RELATORIO}</title>"),
                        encoding="utf-8")
        destino = pasta / (RELATORIO + ".pdf")
        proc = subprocess.run(
            [str(edge), "--headless=new", "--disable-gpu", "--no-first-run", "--no-pdf-header-footer",
             f"--user-data-dir={pasta / 'perfil'}", f"--print-to-pdf={destino}", html.as_uri()],
            capture_output=True, text=True, timeout=100,
        )
        if not destino.exists() or not destino.read_bytes().startswith(b"%PDF"):
            raise RuntimeError(proc.stderr)
        shutil.copyfile(destino, saida / destino.name)


def pacote(run, saida):
    from cloud_telescope.deteccao.treinar import assinatura

    entradas = {p.relative_to(RAIZ).as_posix(): p for p in PASTA.glob("*") if p.is_file()}
    for nome in ("pre_registro.json", "selecao_regioes.csv", "relatorio_piloto.md",
                 "relatorio_replicacao.md", "testes_focais.txt", "testes_focais_com_recalibracao.txt", "contexto_alertas_rede.csv",
                 "manifesto_contexto_rede.json"):
        p = run / nome
        if p.is_file():
            entradas[f"resultados/{nome}"] = p
    for fase in (*FASES, "rede"):
        for p in (run / fase).glob("*"):
            if p.is_file() and p.name not in {"sinteticos_dias.csv", "pontuacoes.csv"}:
                entradas[f"resultados/{fase}/{p.name}"] = p
    for p in (saida / "figuras").glob("*.png"):
        entradas[f"figuras/{p.name}"] = p
    entradas["config/marco_02/fase_22.json"] = RAIZ / "config/marco_02/fase_22.json"
    from hashlib import sha256
    textos = {
        "LEIA-ME.md": (
            "# Reprodução da validação IF v01\n\n"
            "O arquivo reúne os pares sintéticos, tabelas comparativas, manifestos e código da revisão acadêmica. "
            "As pontuações completas por dia e os modelos permanecem no repositório.\n\n"
            "Para conferir os itens deste ZIP extraído, execute python -B verificar_pacote.py. "
            "Para refazer o estudo com o repositório e os insumos históricos assinados, siga "
            "experiments/validacao_if_v01/REPRODUCAO.md. As tabelas acadêmicas são mapeadas para as saídas "
            "em resultados/.\n"
        ).encode("utf-8"),
    }
    with ZipFile(BASE / "Pacote_Reproducao_Cloud_Telescope_IA_2026_2.zip") as anterior:
        textos["verificar_pacote.py"] = anterior.read("verificar_pacote.py")
    dados = {
        "arquivos": {n: {"sha256": assinatura(p), "bytes": p.stat().st_size}
                     for n, p in sorted(entradas.items())},
        "execucao": "experiments/validacao_if_v01/REPRODUCAO.md",
        "insumos_externos": "O repositório completo fornece os agregados e modelos assinados do Marco 2.",
    }
    dados["arquivos"].update({nome: {"sha256": sha256(t).hexdigest(), "bytes": len(t)} for nome,t in textos.items()})
    with ZipFile(saida / PACOTE, "w") as z:
        for nome, p in entradas.items():
            z.writestr(ZipInfo(nome, (2026, 11, 28, 0, 0, 0)), p.read_bytes(), compress_type=ZIP_DEFLATED)
        for nome, texto in textos.items():
            z.writestr(ZipInfo(nome, (2026, 11, 28, 0, 0, 0)), texto, compress_type=ZIP_DEFLATED)
        z.writestr(ZipInfo("manifesto_pacote.json", (2026, 11, 28, 0, 0, 0)),
                   json.dumps(dados, ensure_ascii=False, indent=2) + "\n", compress_type=ZIP_DEFLATED)
    with ZipFile(saida / PACOTE) as z:
        if z.testzip() is not None:
            raise ValueError("Pacote de reprodução com falha de integridade.")


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--resultados", type=Path, default=RAIZ / "outputs/validacao_if/v01")
    ap.add_argument("--saida", type=Path, default=DESTINO)
    a = ap.parse_args()
    saida = a.saida.resolve()
    if saida.parent != BASE:
        raise ValueError("A revisão acadêmica deve ocupar uma nova subpasta da entrega.")
    pre, res = consolidados(a.resultados)
    sys.path.insert(0, str(BASE))
    from .apresentacao import gerar as gerar_apresentacao

    with TemporaryDirectory(prefix="revisao_if_", dir=BASE) as tmp:
        pasta = Path(tmp) / "entrega"
        pasta.mkdir()
        figs = graficos(a.resultados, pasta, ler(a.resultados, "rede/comparacao_regioes"))
        montar_word(a.resultados, pasta, pre, res, figs)
        pdf_word(pasta)
        gerar_apresentacao(a.resultados, pasta)
        pacote(a.resultados, pasta)
        pasta.rename(saida)


if __name__ == "__main__":
    main()

