"""Presentation of the frozen regional validation after the pilot and network gates."""
from __future__ import annotations

import argparse
from pathlib import Path

import pandas as pd
from PIL import Image
from pptx import Presentation
from pptx.util import Inches

from entrega_final_ia_2026_2.gerar_apresentacao import (
    ALTURA, AZUL_CLARO, BORDA, BRANCO, CINZA, LARGURA, MARINHO, VERDE, VERDE_CLARO,
    base, caixa, ficha, notas, rgb, texto,
)

from .dados import PASTA, RAIZ, aferir_arquivo, json_ler
from .execucao import verificar_lote


SAIDA = "Apresentacao_Validacao_IF_IA_2026_2.pptx"
MODELOS = (
    ("referencia", "ABC compartilhado"),
    ("local", "ABC regional"),
    ("intensidade_dinamica", "AB compartilhado"),
)
PERFIS = {
    "menor_cobertura_integral": "Menor cobertura de captura",
    "maior_sensor_dias_treino": "Maior exposição no treino",
    "menor_entropia_entre_cobertas": "Menor diversidade com cobertura integral",
}
CLASSES = {
    "somente_IF": "Só Isolation Forest",
    "somente_referencia": "Só referência",
    "ambos": "Ambos",
    "IF_sem_referencia_disponivel": "IF, referência indisponível",
}
ESCOPOS = ("TOTAL", "TCP", "UDP", "ICMP")


def inteiro(n):
    return f"{int(n):,}".replace(",", ".")


def decimal(n, casas=2):
    return f"{n:.{casas}f}".replace(".", ",") if pd.notna(n) else "—"


def pct(n, casas=1):
    return f"{decimal(100 * n, casas)}%" if pd.notna(n) else "—"


def dia(valor):
    return pd.Timestamp(valor).strftime("%d/%m/%Y") if pd.notna(valor) else "—"


def retro_05(q):
    return q.loc[q.periodo.eq("retrospectivo") & q.limiar.eq(.05)]


def exatamente_um(q, descricao):
    if len(q) != 1:
        raise ValueError(f"Esperava uma única linha para {descricao}; encontrei {len(q)}.")
    return q.iloc[0]


class Evidencias:
    def __init__(self, run):
        self.run = Path(run).resolve()
        self.pre = json_ler(self.run / "pre_registro.json")
        identidade = self.pre["identidade"]
        aferir_arquivo(self.run / "selecao_regioes.csv", self.pre["selecao_sha256"])
        aferir_arquivo(PASTA / "config.json", identidade["configuracao_sha256"])
        aferir_arquivo(PASTA / "PROTOCOLO.md", identidade["protocolo_sha256"])
        self.config = json_ler(PASTA / "config.json")
        origem_cfg = RAIZ / self.config["config_historica"]
        aferir_arquivo(origem_cfg, identidade["historica_sha256"])
        self.historico = json_ler(origem_cfg)
        self.lotes = {
            pasta: verificar_lote(self.run / pasta, identidade) for pasta in ("piloto", "sentinelas", "replicacao", "rede")
        }
        self.piloto = self.pre["piloto"]
        self.sentinelas = self.pre["sentinelas"]
        self.decisao = self.lotes["piloto"]["decisao"]
        self.revisao = self.lotes["piloto"]["casos_naturais_e_figuras"]
        self.n_regioes = self.lotes["rede"]["n_regioes"]
        if (
            self.decisao["classificacao"] == "Necessita correção"
            or self.decisao["regiao"] != self.piloto
            or self.n_regioes != 26
            or self.lotes["sentinelas"]["cortes_temporais_violados"] != 0
        ):
            raise ValueError("A decisão do piloto e a replicação da rede precisam estar conferidas antes da apresentação.")
        self.selecao = self.csv("", "selecao_regioes.csv").set_index("regiao", verify_integrity=True)
        self.perfil = self.selecao.loc[self.piloto]
        self.regioes = retro_05(self.csv("rede", "comparacao_regioes.csv"))
        if set(self.regioes.regiao) != set(self.selecao.index) or len(self.selecao) != self.n_regioes:
            raise ValueError("Os resultados de rede e a trilha de seleção divergem.")

    def csv(self, pasta, nome):
        return pd.read_csv(self.run / pasta / nome, low_memory=False)

    def fontes(self, *nomes):
        return [self.run.joinpath(nome).relative_to(RAIZ).as_posix()
                if self.run.is_relative_to(RAIZ) else str(self.run / nome) for nome in nomes]

    def figura(self, nome):
        rel = f"graficos/{nome}.png"
        if rel not in self.revisao["graficos"]:
            raise ValueError(f"Falta o gráfico publicado do piloto {rel}.")
        return self.run / "piloto" / rel


def tabela(s, x, y, larguras, cabecalho, linhas, *, altura=.62, tam=14):
    for i, linha in enumerate([cabecalho, *linhas]):
        esquerda = x
        for w, celula in zip(larguras, linha, strict=True):
            cor = VERDE if i == 0 else (AZUL_CLARO if i % 2 else BRANCO)
            caixa(s, esquerda, y + i * altura, w, altura, cor, BORDA)
            texto(s, esquerda + .13, y + i * altura + .07, w - .26, altura - .14,
                  str(celula), tam, BRANCO if i == 0 else MARINHO, peso=i == 0, meio=True)
            esquerda += w


def imagem(s, arquivo, x, y, w, h):
    with Image.open(arquivo) as medida:
        fator = min(w / medida.width, h / medida.height)
        wi, hi = medida.width * fator, medida.height * fator
    s.shapes.add_picture(str(arquivo), Inches(x + (w - wi) / 2), Inches(y + (h - hi) / 2),
                         width=Inches(wi), height=Inches(hi))


def abertura(pres, e):
    s = pres.slides.add_slide(pres.slide_layouts[6])
    s.background.fill.solid()
    s.background.fill.fore_color.rgb = rgb(MARINHO)
    caixa(s, .68, .73, 1.04, .075, "49B7A6")
    texto(s, .70, 1.10, 11.8, .36, "INTELIGÊNCIA ARTIFICIAL I · 2026/2", 17, "B2DBD8", peso=True)
    texto(s, .67, 1.74, 11.8, 1.80, "Validação experimental\ndo Isolation Forest", 47, BRANCO, peso=True)
    texto(s, .70, 3.95, 11.6, 1.03, "Como detectar e caracterizar mudanças incomuns\nem séries de tráfego passivo?", 24, "DDEFEA")
    texto(s, .72, 5.55, 10.5, .42, "Murilo Francio", 22, BRANCO, peso=True)
    caixa(s, .72, 6.64, 11.92, .024, "527082")
    texto(s, .73, 6.81, 11.2, .30, "Cloud Telescope Dataset 3 · Piloto e replicação regional · v01", 12, "C6D8E2")
    notas(s, "O detector sinaliza observações para revisão no tráfego não solicitado recebido por sensores. "
          "O foco é desempenho experimental não supervisionado e repetição de um procedimento entre regiões.",
          ["experiments/validacao_if_v01/PROTOCOLO.md", *e.fontes("pre_registro.json", "rede/manifesto.json")])


def dados(pres, e):
    s = base(pres, "Cobertura e exposição dos sensores",
             "A unidade de análise é região AWS do sensor × escopo × dia UTC.",
             "Fontes · seleção prévia de regiões e agregados assinados da Fase 2.1")
    observadas = e.selecao.dias_observados.sum()
    esperadas = e.selecao.dias_esperados.sum()
    ficha(s, .65, 2.15, 3.75, 1.5, inteiro(e.n_regioes), "Regiões AWS")
    ficha(s, 4.78, 2.15, 3.75, 1.5, inteiro(observadas), f"Dias-região observados de {inteiro(esperadas)} na grade",
          MARINHO, AZUL_CLARO)
    ficha(s, 8.91, 2.15, 3.75, 1.5, inteiro(e.selecao.sensor_dias_integral.sum()), "Sensor-dias identificados")
    texto(s, .69, 4.12, 11.9, .57, "TOTAL, TCP, UDP e ICMP · UDP/53 como análise complementar", 23, peso=True)
    texto(s, .69, 4.96, 11.9, 1.20,
          "Taxa diária = pacotes ÷ sensores identificados.\n"
          "Zero observado requer exposição. A ausência de captura interrompe a série.", 19, CINZA)
    notas(s, "Sensor-dia indica um sensor identificado naquele dia, sem medir horas de atividade. "
          "Agregações regionais e escopos foram herdados da caracterização e conferidos por hash.",
          ["https://doi.org/10.21227/zkyy-gk56", *e.fontes("selecao_regioes.csv", "pre_registro.json")])


def treino(pres, e):
    cfg = e.historico
    s = base(pres, "Ajuste, calibração e avaliação em ordem",
             "Cada bloco usa apenas árvores e limiares definidos em datas anteriores.",
             "Fontes · protocolo e configuração congelados · auditorias de corte temporal")
    blocos = (
        ("Treino", "Isolation Forest por escopo\nTaxa em log, dinâmica e composição"),
        ("Calibração", f"Reserva padrão de {cfg['calibracao_dias']} dias\nCauda de escores e sensibilidade"),
        ("Avaliação", f"Blocos de até {cfg['dias_bloco']} dias\nFevereiro de 2024 retrospectivo"),
    )
    for i, (titulo, msg) in enumerate(blocos):
        x = .65 + 4.06 * i
        caixa(s, x, 2.15, 3.92, 1.58, VERDE_CLARO if i == 1 else AZUL_CLARO, arredondada=True)
        texto(s, x + .18, 2.32, 3.55, .32, titulo, 21, VERDE, peso=True)
        texto(s, x + .18, 2.88, 3.55, .64, msg, 16, CINZA)
    tabela(s, .65, 4.02, [3.72, 4.05, 4.19], ["Configuração", "Árvores", "Reserva"], [
        ("ABC compartilhado", "Um ajuste por escopo e bloco", "Conjunta"),
        ("ABC regional", "Um ajuste por região e bloco", "Regional"),
        ("ABC com cauda regional", "Mesmas árvores compartilhadas", "Regional, sem novo ajuste"),
        ("AB compartilhado", "Intensidade e dinâmica", "Conjunta"),
    ], altura=.48, tam=13)
    notas(s, "ABC adiciona atributos de composição a AB. O escore quantifica facilidade de isolamento em árvores; "
          "o limiar nominal de 5% compara o escore com a reserva. Há também cortes de 2% e 10%. "
          "A recalibração regional preserva o fit compartilhado e pode perder cobertura por falta de reserva. "
          "As configurações assinadas foram reutilizadas quando disponíveis.",
          ["experiments/validacao_if_v01/PROTOCOLO.md", "https://doi.org/10.1109/ICDM.2008.17",
           *e.fontes("piloto/cortes_temporais.csv", "pre_registro.json")])


def piloto(pres, e):
    d, p = e.decisao, e.perfil
    s = base(pres, f"Piloto · {e.piloto}",
             "Escolha anterior à leitura dos alertas, pela cobertura, exposição e diversidade.",
             "Fontes · seleção regional, decisão do piloto e critérios pré-registrados")
    ficha(s, .65, 2.10, 3.78, 1.49, inteiro(p.dias_observados), "Dias observados")
    ficha(s, 4.75, 2.10, 3.78, 1.49, inteiro(p.sensor_dias_treino), "Sensor-dias no treino inicial",
          MARINHO, AZUL_CLARO)
    ficha(s, 8.85, 2.10, 3.78, 1.49, decimal(p.diversidade_mediana, 3), "Entropia mediana normalizada")
    texto(s, .70, 3.95, 11.9, .56, d["classificacao"], 26, VERDE, peso=True)
    texto(s, .70, 4.67, 11.95, 1.50,
          f"Cobertura mínima de escores nos quatro escopos · {pct(d['cobertura_minima_observada'])}\n"
          f"Famílias sintéticas no critério de ganho · {d['n_familias_favoraveis']}\n"
          f"Casos naturais com controle descritivo · {e.revisao['n_com_controle_descritivo']}",
          19, CINZA)
    notas(s, "Ranking prévio combina chaves aptas nos quatro escopos, sensor-dias e diversidade, com "
          "cobertura integral e exposição mínima. A decisão aplica integridade, suporte, interpretação, "
          "estabilidade e ganho pareado. Comparar critérios e medidas no manifesto antes de interpretar a decisão.",
          ["experiments/validacao_if_v01/PROTOCOLO.md",
           *e.fontes("pre_registro.json", "selecao_regioes.csv", "piloto/manifesto.json", "piloto/criterio_sintetico_por_tipo.csv")])


def sinteticos(pres, e):
    q = e.csv("piloto", "criterio_sintetico_por_tipo.csv")
    n = q.n_casos_completos.sum()
    s = base(pres, "Quanto a injeção muda a decisão?",
             "Piloto · ABC compartilhado · TOTAL em fevereiro · limiar nominal de 5%.",
             "Fontes · gráfico e tabela de intervenções pareadas do piloto")
    imagem(s, e.figura("sinteticos_pareados_piloto"), .61, 1.94, 8.13, 4.68)
    texto(s, 8.86, 2.06, 3.77, .62, f"{inteiro(n)} casos completos", 23, VERDE, peso=True)
    texto(s, 8.86, 2.87, 3.77, 1.25,
          f"Alterados alertados · {inteiro(q.n_injetados.sum())}\n"
          f"Originais alertados · {inteiro(q.n_originais.sum())}", 17, CINZA)
    texto(s, 8.86, 4.26, 3.77, 1.95,
          "Mesmo modelo e mesmo trecho. Magnitudes Q75/Q95 do histórico anterior.\n"
          "Os trechos originais têm estado natural desconhecido.", 16, CINZA)
    notas(s, "Há injeções de aumento, redução, patamar, rampa, composição e concentração. O caso completo "
          "exige escore em todos os seus dias. O controle original usa as mesmas datas. O gráfico mostra taxas "
          "brutas por tipo; a decisão do piloto usa ganho médio por data e intervalo de blocos. "
          "A participação UDP/53 integra o contraste complementar e não muda o critério central.",
          e.fontes("piloto/criterio_sintetico_por_tipo.csv", "piloto/casos_pareados.csv",
                   "piloto/graficos/sinteticos_pareados_piloto.png"))


def estabilidade(pres, e):
    s = base(pres, "Estabilidade e teste em outros perfis",
             "Mediana de Spearman dos escores brutos · 3 pares de sementes · fevereiro.",
             "Fontes · estabilidade do piloto e verificação de três regiões sentinelas")
    medianas = e.decisao["spearman_mediano_por_escopo"]
    for i, escopo in enumerate(ESCOPOS):
        ficha(s, .65 + i * 3.04, 2.01, 2.88, 1.23, decimal(medianas.get(escopo), 3), escopo,
              VERDE if i % 2 == 0 else MARINHO, VERDE_CLARO if i % 2 == 0 else AZUL_CLARO)
    q = e.regioes.loc[e.regioes.escopo.eq("TOTAL") & e.regioes.configuracao_id.eq("referencia")]
    linhas = []
    for perfil, regiao in e.sentinelas.items():
        r = exatamente_um(q.loc[q.regiao.eq(regiao)], regiao)
        linhas.append((regiao, PERFIS[perfil], r.dias_observados,
                       f"{r.n_pontuadas}/{r.n_datas_previstas}"))
    tabela(s, .65, 3.56, [2.30, 5.0, 2.24, 2.43],
           ["Sentinela", "Perfil congelado", "Dias capturados", "Escores TOTAL"],
           linhas, altura=.58, tam=14)
    texto(s, .71, 6.16, 11.82, .43,
          f"Cortes temporais violados nas sentinelas · {e.lotes['sentinelas']['cortes_temporais_violados']}",
          16, CINZA)
    notas(s, "Spearman avalia ordenação, enquanto Jaccard avalia concordância de alertas. As três sentinelas "
          "foram escolhidas pela cobertura, exposição e composição, antes de examinar escores. O denominador "
          "da última coluna é o calendário de fevereiro, diferente dos dias capturados no acervo total.",
          e.fontes("selecao_regioes.csv", "piloto/estabilidade.csv", "sentinelas/manifesto.json", "sentinelas/politicas.csv"))


def rede(pres, e):
    s = base(pres, f"Replicação nas {e.n_regioes} regiões AWS",
             "TOTAL em fevereiro · ABC/AB na mesma coorte sintética direta · 5% nominal.",
             "Fontes · comparativo regional e coorte sintética comum da rede")
    q = retro_05(e.csv("rede", "sinteticos_coorte_comum.csv"))
    q = q.loc[q.escopo.eq("TOTAL")]
    taxas = e.regioes.loc[e.regioes.escopo.eq("TOTAL")]
    linhas = []
    for modo, nome in MODELOS:
        r = exatamente_um(q.loc[q.configuracao_id.eq(modo)], modo)
        c = taxas.loc[taxas.configuracao_id.eq(modo)]
        alertas = f"{inteiro(c.n_alertas.sum())}/{inteiro(c.n_pontuadas.sum())}"
        linhas.append((nome, alertas, f"{inteiro(r.n_injetados)}/{inteiro(r.n_casos_completos)}",
                       f"{inteiro(r.n_originais)}/{inteiro(r.n_casos_completos)}",
                       f"{decimal(100 * r.ganho_medio_datas, 2)} p.p."))
    local = taxas.loc[taxas.configuracao_id.eq("compartilhado_calibracao_regional")]
    if not local.empty:
        linhas.append(("ABC com cauda regional",
                       f"{inteiro(local.n_alertas.sum())}/{inteiro(local.n_pontuadas.sum())}",
                       "—", "—", "—"))
    tabela(s, .65, 2.32, [3.30, 2.58, 2.10, 2.10, 1.89],
           ["Modelo", "Alertas naturais¹", "Intervenções²", "Originais²", "Ganho por data"], linhas, altura=.65, tam=14)
    texto(s, .68, 5.77, 11.92, .78, "¹ Alertas sobre chaves com escore. ² Trechos com alerta sobre casos completos.\n"
          "Ganho = diferença pareada, com médias primeiro dentro de cada data.", 15, CINZA)
    notas(s, "A comparação pareada considera os mesmos casos completos entre os três modelos. "
          "A variante de cauda regional tem resultado sintético na tabela por região, em coorte própria. "
          "No tráfego natural, o acesso às chaves aptas varia por variante; as taxas por chaves comuns "
          "podem ser consultadas em comparacao_variantes.csv de cada lote. A replicação é operacional interna: "
          "o treino compartilhado inclui passados das regiões avaliadas. Os intervalos de blocos estão na tabela de coorte.",
          e.fontes("rede/manifesto.json", "rede/comparacao_regioes.csv", "rede/sinteticos_coorte_comum.csv"))


def casos_naturais(pres, e):
    s = base(pres, "Dias naturais para revisão de atributos",
             f"{e.piloto} · Série da taxa por sensor, mediana histórica e decisões de alerta.",
             "Fontes · gráfico, casos naturais e janelas contextuais do piloto")
    imagem(s, e.figura("serie_temporal_piloto"), .58, 1.95, 7.38, 4.80)
    q = e.csv("piloto", "casos_naturais.csv")
    exemplos = []
    for classe in ("somente_IF", "somente_referencia", "ambos"):
        g = q.loc[q.grupo_decisao.eq(classe)].assign(total=lambda x: x.escopo.eq("TOTAL"))
        if not g.empty:
            exemplos.append(g.sort_values(["total", "data_utc"], ascending=[False, True]).iloc[0])
    for i, r in enumerate(exemplos[:2]):
        y = 2.03 + i * 1.63
        texto(s, 8.06, y, 4.52, .35, f"{CLASSES[r.grupo_decisao]} · {r.escopo}", 18, VERDE, peso=True)
        atributo = (f"Distância de composição · {decimal(r.distancia_composicao, 3)}" if r.escopo == "TOTAL"
                    else f"Participação do escopo · {pct(r.participacao_escopo)}")
        texto(s, 8.06, y + .44, 4.52, 1.05,
              f"{dia(r.data_utc)} · {inteiro(r.taxa_por_sensor)} pacotes/sensor\n"
              f"{atributo}\nControle descritivo · {dia(r.data_controle_utc)}", 15, CINZA)
    texto(s, 8.06, 5.57, 4.52, .88,
          f"{e.revisao['n_rotulos_independentes']} rótulos independentes. A precisão em anomalias naturais permanece indeterminada.",
          16, MARINHO, peso=True)
    notas(s, "O gráfico registra valores e decisões, com dias ausentes separados. A referência NB2 é de "
          "contagem e fica como comparação secundária. Os casos foram selecionados pela primeira data em "
          "cada escopo e classe de decisão. O controle segue escopo e período, com prioridade a dia da semana, "
          "exposição e proximidade. Os controles servem à descrição.",
          e.fontes("piloto/casos_naturais.csv", "piloto/contexto_casos_naturais.csv", "piloto/graficos/serie_temporal_piloto.png"))


def conclusao(pres, e):
    d = e.decisao
    s = base(pres, "O que a validação sustenta",
             "Procedimento reproduzível de detecção e caracterização de observações incomuns.",
             "Reprodução · protocolo, trilha de seleção, manifestos e comparativos assinados")
    itens = (
        ("Viabilidade operacional",
         f"O mesmo procedimento foi executado nas {e.n_regioes} regiões. Captura ausente e reserva insuficiente ficam explícitas."),
        ("Validação experimental",
         f"Piloto · {d['classificacao'].lower()}. "
         "A avaliação combina cobertura, estabilidade, contexto e intervenções pareadas."),
        ("Limite científico",
         "Fevereiro é retrospectivo e o treino compartilhado usa o passado das regiões. "
         "Sem rótulos independentes, a precisão natural segue indeterminada."),
    )
    for i, (rotulo, msg) in enumerate(itens):
        y = 2.04 + 1.51 * i
        caixa(s, .66, y, 11.98, 1.30, VERDE_CLARO if i == 0 else AZUL_CLARO, arredondada=True)
        texto(s, .85, y + .16, 3.02, .70, rotulo, 21, VERDE, peso=True, meio=True)
        texto(s, 4.02, y + .14, 8.28, 1.0, msg, 18, MARINHO, meio=True)
    notas(s, "O pipeline permite fundamentar triagem e revisão de atributos. Alertas não identificam ataques "
          "confirmados; NB2 e controles descritivos ajudam a interpretar decisões. Correlações externas permanecem "
          "fora da avaliação central.",
          ["experiments/validacao_if_v01/PROTOCOLO.md", *e.fontes("piloto/manifesto.json", "rede/manifesto.json")])


def gerar(run, destino):
    """Build and save the editable deck only when all experimental stages are verified."""
    e = Evidencias(run)
    pres = Presentation()
    pres.slide_width = Inches(LARGURA)
    pres.slide_height = Inches(ALTURA)
    pres.core_properties.title = "Validação experimental do Isolation Forest"
    pres.core_properties.author = "Murilo Francio"
    for etapa in (abertura, dados, treino, piloto, sinteticos, estabilidade, rede, casos_naturais, conclusao):
        etapa(pres, e)
    destino = Path(destino)
    destino.mkdir(parents=True, exist_ok=True)
    arquivo = destino / SAIDA
    pres.save(arquivo)
    return arquivo


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run", type=Path, default=RAIZ / "outputs/validacao_if/v01")
    parser.add_argument("--destino", type=Path, required=True)
    args = parser.parse_args()
    print(gerar(args.run, args.destino))


if __name__ == "__main__":
    main()

