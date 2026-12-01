"use strict";

(() => {
  const dados = window.CLOUD_TELESCOPE;
  const porId = (id) => document.getElementById(id);
  if (!dados) {
    porId("erro-dados").hidden = false;
    return;
  }

  const inteiro = new Intl.NumberFormat("pt-BR");
  const decimal = (valor, casas = 2) => new Intl.NumberFormat("pt-BR", {
    minimumFractionDigits: casas,
    maximumFractionDigits: casas,
  }).format(valor);
  const dataBR = (data) => data.split("-").reverse().join("/");
  const diaMes = (data) => dataBR(data).slice(0, 5);
  const percentual = (valor) => decimal(100 * valor) + "%";
  const sinal = (valor) => valor < 0 ? "−" : "+";
  const pontos = (valor) => decimal(100 * valor);
  const texto = (id, valor) => { porId(id).textContent = valor; };

  function elemento(tag, conteudo, classe) {
    const item = document.createElement(tag);
    if (conteudo !== undefined) item.textContent = conteudo;
    if (classe) item.className = classe;
    return item;
  }

  function descricao(itens, classe) {
    const lista = elemento("dl", undefined, classe);
    for (const [rotulo, valor] of itens) {
      const grupo = elemento("div");
      grupo.append(elemento("dt", rotulo), elemento("dd", valor));
      lista.append(grupo);
    }
    return lista;
  }

  const cobertura = dados.trafego_e_denominadores;
  const fevereiro = cobertura.periodos.retrospectivo;
  const principal = dados.configuracao.principal;
  const floresta = principal.floresta_historica;
  texto("kpi-regioes", inteiro.format(cobertura.regioes));
  texto("kpi-decisoes", inteiro.format(fevereiro.decisoes));
  texto("kpi-alertas", inteiro.format(fevereiro.alertas));
  texto("kpi-regioes-alertas", inteiro.format(cobertura.regioes_com_alertas_fev));
  texto("hero-modelo", `${floresta.grupo} compartilhado · reserva regional de ${floresta.calibracao_dias} dias · +1/P${100 * principal.limiar} · semente ${floresta.semente}`);
  texto("dados-pacotes", inteiro.format(cobertura.pacotes_total_ipv4_local));
  texto("dados-captura", inteiro.format(cobertura.dias_regiao_com_captura));
  texto("dados-sensores", inteiro.format(cobertura.sensor_dias));
  texto("dados-periodo", `${dataBR(cobertura.primeiro_dia_utc)} a ${dataBR(cobertura.ultimo_dia_utc)}. A grade inclui ${inteiro.format(cobertura.dias_regiao_previstos)} dias–região, com ${inteiro.format(cobertura.lacunas)} lacunas de captura.`);
  porId("configuracao").replaceChildren(...descricao([
    ["Escopo", dados.configuracao.escopo],
    ["Floresta", `${floresta.grupo} compartilhado`],
    ["Árvores", floresta.n_estimators],
    ["Semente", floresta.semente],
    ["Reserva por região", `${floresta.calibracao_dias} dias civis`],
    ["Regra de decisão", `+1 / P${100 * principal.limiar}`],
    ["Mínimo na reserva", `${principal.minimo_para_decisao} escores`],
    ["Bloco de avaliação", `Até ${dados.configuracao.bloco_avaliacao_max_dias} dias`],
  ]).children);

  const serie = dados.serie_osaka;
  const tela = porId("serie-osaka");
  const referencia = serie.find((ponto) => ponto.deslocamento_dias === 0);
  texto("hero-contexto", `${diaMes(serie[0].data_utc)}–${diaMes(serie.at(-1).data_utc)} UTC · ${diaMes(referencia.data_utc)} · ${decimal(referencia.taxa_por_sensor, 1)} pacotes/sensor`);

  function desenharSerie() {
    const { width, height } = tela.getBoundingClientRect();
    if (!width || !height) return;
    const escala = window.devicePixelRatio || 1;
    tela.width = Math.round(width * escala);
    tela.height = Math.round(height * escala);
    const ctx = tela.getContext("2d");
    ctx.scale(escala, escala);

    const esquerda = 47;
    const direita = width - 12;
    const topo = 13;
    const base = height - 28;
    const maximo = Math.max(...serie.map(({ taxa_por_sensor }) => taxa_por_sensor ?? 0));
    const passo = Math.ceil(maximo / 40000) * 10000;
    const x = (indice) => esquerda + (direita - esquerda) * indice / (serie.length - 1);
    const y = (taxa) => base - (base - topo) * taxa / (passo * 4);
    const regional = serie.indexOf(referencia);
    ctx.font = "12px Segoe UI, sans-serif";
    ctx.fillStyle = "#abc7c5";
    ctx.textAlign = "right";
    for (let faixa = 0; faixa <= 4; faixa += 1) {
      const nivel = faixa * passo;
      ctx.strokeStyle = "#31515a";
      ctx.lineWidth = 1;
      ctx.beginPath();
      ctx.moveTo(esquerda, y(nivel));
      ctx.lineTo(direita, y(nivel));
      ctx.stroke();
      ctx.fillText(nivel ? inteiro.format(nivel / 1000) + " mil" : "0", esquerda - 7, y(nivel) + 4);
    }
    ctx.strokeStyle = "#7de3c7";
    ctx.lineWidth = 2.5;
    ctx.lineJoin = "round";
    ctx.lineCap = "round";
    ctx.beginPath();
    let continuidade = false;
    serie.forEach((linha, indice) => {
      const taxa = linha.taxa_por_sensor;
      if (taxa === null) {
        continuidade = false;
        return;
      }
      if (continuidade) ctx.lineTo(x(indice), y(taxa));
      else ctx.moveTo(x(indice), y(taxa));
      continuidade = true;
    });
    ctx.stroke();

    ctx.strokeStyle = "#ffc586";
    ctx.lineWidth = 1;
    ctx.setLineDash([4, 5]);
    ctx.beginPath();
    ctx.moveTo(x(regional), topo);
    ctx.lineTo(x(regional), base);
    ctx.stroke();
    ctx.setLineDash([]);
    ctx.fillStyle = "#ffc586";
    ctx.beginPath();
    ctx.arc(x(regional), y(referencia.taxa_por_sensor), 5, 0, Math.PI * 2);
    ctx.fill();
    ctx.textAlign = "center";
    ctx.fillText(diaMes(referencia.data_utc), x(regional), height - 7);
    ctx.fillStyle = "#abc7c5";
    ctx.textAlign = "left";
    ctx.fillText(diaMes(serie[0].data_utc), esquerda, height - 7);
    ctx.textAlign = "right";
    ctx.fillText(diaMes(serie.at(-1).data_utc), direita, height - 7);
  }

  desenharSerie();
  new ResizeObserver(desenharSerie).observe(tela);

  const escolhaRegiao = porId("regiao");
  const ranking = porId("ranking-regioes");
  const regioes = new Map(dados.regioes.map((r) => [r.regiao, r]));
  const sinalizadas = dados.regioes.filter((r) => r.n_alertas);
  sinalizadas.sort((a, b) => b.n_alertas - a.n_alertas || a.regiao.localeCompare(b.regiao));
  const maxAlertas = sinalizadas[0].n_alertas;
  for (const r of sinalizadas) {
    const item = elemento("li");
    const botao = elemento("button");
    botao.type = "button";
    botao.dataset.regiao = r.regiao;
    botao.setAttribute("aria-label", `${r.regiao}, ${r.n_alertas} ${r.n_alertas === 1 ? "alerta" : "alertas"}`);
    const barra = elemento("span", undefined, "bar-track");
    barra.setAttribute("aria-hidden", "true");
    const progresso = elemento("span", undefined, "bar-fill");
    progresso.style.width = `${100 * r.n_alertas / maxAlertas}%`;
    barra.append(progresso);
    botao.append(elemento("span", r.regiao), barra, elemento("span", r.n_alertas, "bar-count"));
    botao.addEventListener("click", () => mostrarRegiao(r.regiao));
    item.append(botao);
    ranking.append(item);
  }
  for (const nome of [...regioes.keys()].sort()) escolhaRegiao.add(new Option(nome, nome));

  function mostrarRegiao(nome) {
    escolhaRegiao.value = nome;
    const r = regioes.get(nome);
    for (const botao of ranking.querySelectorAll("button")) {
      botao.setAttribute("aria-pressed", String(botao.dataset.regiao === nome));
    }
    const pilha = descricao([
      ["Alertas (semente 42)", r.n_alertas],
      ["Decisões", r.n_decisoes],
      ["Taxa de alertas", percentual(r.n_alertas / r.n_decisoes)],
      ["Capturas do período", r.n_captura],
    ], "region-metrics");
    const sementes = elemento("p", `Alertas por semente (42 / 711 / 2027) · ${r.n_alertas_s42} / ${r.n_alertas_s711} / ${r.n_alertas_s2027}.`, "region-detail");
    const consenso = elemento("p", `Dias com alerta nas três sementes: ${r.n_alertas_unanimes}. Dias com decisões divergentes: ${r.n_alertas_divergentes}.`, "region-detail");
    porId("resumo-regiao").replaceChildren(pilha, sementes, consenso);
    porId("resumo-regiao").dispatchEvent(new CustomEvent("regiao:selecionada", { detail: r }));
  }
  escolhaRegiao.addEventListener("change", () => mostrarRegiao(escolhaRegiao.value));
  mostrarRegiao("ap-northeast-3");

  const comparacoes = dados.comparacoes_publicadas;
  const contraste = comparacoes.contrastes_mesma_floresta.find((r) => r.periodo === "retrospectivo" && r.coorte === "rede");
  const ganho = contraste.diferenca_ganho_por_data_b_menos_a;
  texto("ganho-calibracao", `${sinal(ganho)}${pontos(Math.abs(ganho))} p.p.`);
  texto("calibracao-ic", `IC95% de ${pontos(contraste.ic95_inf)} a ${pontos(contraste.ic95_sup)} p.p.`);
  texto("calibracao-resumo", "Ganho líquido médio por data no contraste pareado de fevereiro de 2024.");
  const rotulos = {
    referencia: "ABC compartilhado · conjunta de 14 dias",
    intensidade_dinamica: "AB compartilhado · conjunta de 14 dias",
    local: "ABC por região · local de 14 dias",
    compartilhado_calibracao_regional: "ABC compartilhado · local de 14 dias",
    abc28_regional_mais_um: "ABC compartilhado · regional de 28 dias, +1",
  };
  for (const [id, rotulo] of Object.entries(rotulos)) {
    const linha = comparacoes.coorte_sintetica_fevereiro[id];
    const tr = elemento("tr");
    const th = elemento("th", rotulo);
    th.scope = "row";
    const total = inteiro.format(linha.n_casos);
    tr.append(th, elemento("td", `${inteiro.format(linha.n_injetados)} / ${total}`), elemento("td", `${inteiro.format(linha.n_originais)} / ${total}`));
    porId("tabela-modelos").append(tr);
  }
  const nb2 = comparacoes.if_nb2_historico_fase_22;
  texto("contraste-nb2", `Na Fase 2.2, o IF histórico e a NB2 marcaram ${nb2.ambos} dias–região em comum entre ${nb2.n_comum} decisões. Houve ${nb2.so_if} alertas só do IF e ${nb2.so_referencia} só da NB2. Essa comparação antecede a calibração v03.1.`);
  const estabilidade = dados.estabilidade;
  porId("sementes").replaceChildren(...descricao(Object.entries(estabilidade.n_alertas_por_semente).map(
    ([semente, total]) => [`Semente ${semente}`, total],
  )).children);
  texto("estabilidade-resumo", `Nas ${inteiro.format(fevereiro.decisoes)} chaves, ${estabilidade.n_alertas_unanimes} tiveram alerta nas três sementes e ${estabilidade.n_alertas_divergentes} tiveram decisões divergentes. A mediana regional dos coeficientes de Spearman foi ${decimal(estabilidade.spearman_mediana_regioes, 3)}.`);
  texto("extremos", `${cobertura.alertas_fev_com_extremos_descritivos} dos ${fevereiro.alertas} alertas tiveram pelo menos um extremo descritivo diante do histórico local. A caracterização usa parte dos mesmos dados do detector.`);

  const titulosFiguras = {
    cobertura: "Cobertura histórica da coleta",
    comparativo: "Comparação regional · Fevereiro de 2024",
    estabilidade: "Estabilidade do Isolation Forest nas 26 regiões",
  };
  const rotulosCasos = {
    V01: { aba: "Osaka", local: "Osaka", leitura: "A taxa caiu e a composição mudou. O alerta combina dimensões e ficou próximo ao corte." },
    V02: { aba: "Seul", local: "Seul", leitura: "O aumento da taxa veio acompanhado de uma mudança forte na composição. O caso integra uma sequência de alertas." },
    V09: { aba: "Controle V09", local: "Controle", leitura: "O AB sinalizou a data e o ABC28 regional devolveu decisão sem alerta nas três sementes, apesar do aumento marcado na taxa." },
  };
  const seletorCasos = porId("seletor-casos");
  const painel = porId("ficha-caso");
  const abas = dados.casos.map((caso) => {
    const aba = elemento("button", rotulosCasos[caso.caso_id].aba);
    aba.type = "button";
    aba.id = `aba-${caso.caso_id}`;
    aba.setAttribute("role", "tab");
    aba.setAttribute("aria-controls", painel.id);
    aba.addEventListener("click", () => mostrarCaso(caso));
    seletorCasos.append(aba);
    return aba;
  });

  function itensDeCaso(caso) {
    const maiorSensibilidade = caso.sensibilidade.find((linha) => linha.familia_substituida === caso.maior_sensibilidade_observada);
    if (caso.caso_id === "V01") {
      return [
        `UDP ${percentual(caso.proporcao_udp)}, mediana anterior de ${percentual(caso.mediana_proporcao_udp_pre15)}. ICMP ${percentual(caso.proporcao_icmp)}, mediana anterior de ${percentual(caso.mediana_proporcao_icmp_pre15)}.`,
        `Porta UDP/${caso.porta_udp_lider} com ${percentual(caso.fracao_udp_lider_portas_validas)} dos UDP com porta válida.`,
        `O alerta deixou de ocorrer nas ${maiorSensibilidade.alertas_suprimidos} de ${maiorSensibilidade.doadores} substituições da dinâmica por valores de dias anteriores.`,
      ];
    }
    if (caso.caso_id === "V02") {
      return [
        `ICMP ${percentual(caso.proporcao_icmp)}, mediana anterior de ${percentual(caso.mediana_proporcao_icmp_pre15)}.`,
        `HHI UDP de ${decimal(caso.hhi_udp, 4)}, mediana anterior de ${decimal(caso.mediana_hhi_udp_pre15, 4)}.`,
        `${caso.dias_contiguos_alerta_janela} dias seguidos com alerta na janela observada.`,
      ];
    }
    return [
      `UDP e ICMP representaram ${percentual(caso.proporcao_udp)} e ${percentual(caso.proporcao_icmp)} do tráfego TOTAL, respectivamente.`,
      `O escore ficou ${decimal(Math.abs(caso.margem_escore_corte), 6)} abaixo do corte.`,
    ];
  }

  function mostrarCaso(caso) {
    const id = `aba-${caso.caso_id}`;
    const nome = rotulosCasos[caso.caso_id];
    for (const aba of abas) {
      const ativa = aba.id === id;
      aba.tabIndex = ativa ? 0 : -1;
      aba.setAttribute("aria-selected", String(ativa));
    }
    painel.setAttribute("aria-labelledby", id);
    const resumo = elemento("article");
    const estado = elemento("p", caso.alerta_candidato ? "Alerta na semente 42" : "Controle · decisão sem alerta", caso.alerta_candidato ? "case-state" : "case-state control");
    const titulo = elemento("h3", `${nome.local} · ${caso.regiao}`);
    const dia = elemento("time", dataBR(caso.data_utc));
    dia.dateTime = caso.data_utc;
    const data = elemento("p", undefined, "case-date");
    data.append(dia, ` · UTC · ${caso.caso_id}`);
    const variacao = elemento("p", `${sinal(caso.desvio_percentual_taxa)}${decimal(Math.abs(caso.desvio_percentual_taxa))}%`, "case-change");
    const referenciaTaxa = elemento("p", `${decimal(caso.taxa_por_sensor, 1)} pacotes/sensor ante ${decimal(caso.mediana_taxa_pre15, 1)} na mediana dos 15 dias anteriores.`, "case-intro");
    const detalhes = descricao([
      ["Escore", decimal(caso.escore, 6)],
      ["Corte", decimal(caso.corte_estrito, 6)],
      ["Cauda", percentual(caso.cauda)],
    ], "case-values");
    const atributos = elemento("ul", undefined, "case-attributes");
    atributos.append(...itensDeCaso(caso).map((item) => elemento("li", item)));
    const conclusao = elemento("p", nome.leitura, "case-interpretation");
    const tecnica = elemento("details");
    tecnica.append(
      elemento("summary", "Detalhes da decisão"),
      elemento("p", `${inteiro.format(caso.pacotes)} pacotes e ${caso.sensores} sensores identificados. Reserva com ${caso.n_reserva} escores. ${caso.sementes_com_alerta}/${caso.sementes_com_decisao} sementes sinalizaram a data. Comparador AB ${caso.ab_alerta ? "com alerta" : "sem alerta"}.`),
    );
    resumo.append(estado, titulo, data, variacao, referenciaTaxa, detalhes, atributos, conclusao, tecnica);

    const grafico = elemento("figure", undefined, "figure-card");
    const mostrar = elemento("button", undefined, "figure-open");
    mostrar.type = "button";
    mostrar.dataset.figure = caso.caso_id;
    mostrar.setAttribute("aria-label", `Ampliar gráfico do caso ${caso.caso_id}`);
    const imagem = elemento("img");
    imagem.alt = `Séries de taxa, proporções por protocolo, concentração e escores de ${caso.regiao} no entorno de ${dataBR(caso.data_utc)}.`;
    imagem.src = caso.grafico;
    mostrar.append(imagem);
    const legenda = elemento("figcaption");
    const ampliar = elemento("button", "Ampliar", "text-button");
    ampliar.type = "button";
    ampliar.dataset.figure = caso.caso_id;
    legenda.append(elemento("span", `Série e escores · ${caso.caso_id}`), ampliar);
    grafico.append(mostrar, legenda);
    painel.replaceChildren(resumo, grafico);
    painel.dispatchEvent(new CustomEvent("caso:selecionado", { detail: caso }));
  }

  seletorCasos.addEventListener("keydown", (evento) => {
    const indice = abas.indexOf(evento.target);
    if (indice === -1) return;
    const destino = {
      ArrowLeft: (indice - 1 + abas.length) % abas.length,
      ArrowRight: (indice + 1) % abas.length,
      Home: 0,
      End: abas.length - 1,
    }[evento.key];
    if (destino === undefined) return;
    evento.preventDefault();
    mostrarCaso(dados.casos[destino]);
    abas[destino].focus();
  });
  mostrarCaso(dados.casos[0]);

  const modal = porId("grafico-modal");
  const imagemModal = porId("grafico-ampliado");
  const linkModal = porId("grafico-arquivo");
  const figuras = new Map(Object.entries(dados.graficos).map(([id, caminho]) => [id, [titulosFiguras[id], caminho]]));
  for (const caso of dados.casos) {
    figuras.set(caso.caso_id, [`${rotulosCasos[caso.caso_id].local} · ${caso.caso_id} · ${dataBR(caso.data_utc)}`, caso.grafico]);
  }
  document.addEventListener("click", (evento) => {
    const botao = evento.target.closest("[data-figure]");
    if (!botao || modal.open) return;
    const [titulo, caminho] = figuras.get(botao.dataset.figure);
    texto("grafico-titulo", titulo);
    imagemModal.alt = titulo;
    imagemModal.src = caminho;
    linkModal.href = caminho;
    modal.showModal();
  });
  porId("grafico-fechar").addEventListener("click", () => modal.close());
})();
