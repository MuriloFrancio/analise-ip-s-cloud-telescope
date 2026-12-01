"use strict";

(() => {
  const raiz = document.getElementById("metodo-demonstra");
  const dados = window.CLOUD_TELESCOPE;
  if (!raiz || !dados) return;

  const osaka = dados.casos.find((caso) => caso.caso_id === "V01");
  const controle = dados.casos.find((caso) => caso.caso_id === "V09");
  const cfg = dados.configuracao.principal;
  const floresta = cfg.floresta_historica;
  const numero = (valor, casas = 0) => new Intl.NumberFormat("pt-BR", {
    minimumFractionDigits: casas,
    maximumFractionDigits: casas,
  }).format(valor);
  const dataBR = (data) => data.split("-").reverse().join("/");
  const percentual = (valor, casas = 2) => numero(100 * valor, casas) + "%";

  const textos = [
    ["Agregar", "Agregação por região e dia"],
    ["Calcular atributos", "Oito atributos, três famílias"],
    ["Isolar", "Árvores e escore de anomalia"],
    ["Calibrar e decidir", "Raridade na reserva regional"],
  ];

  function criar(tag, texto, classe) {
    const elemento = document.createElement(tag);
    if (texto !== undefined) elemento.textContent = texto;
    if (classe) elemento.className = classe;
    return elemento;
  }

  const intro = criar("div", undefined, "method-v02-intro");
  intro.append(
    criar("h3", "Explore uma decisão real"),
    criar("p", "Percorra as etapas que levaram ao alerta de Osaka em 5 de fevereiro de 2024."),
  );
  const etapaTabs = criar("div", undefined, "method-v02-tabs");
  etapaTabs.setAttribute("role", "tablist");
  etapaTabs.setAttribute("aria-label", "Etapas da demonstração");
  const painel = criar("div", undefined, "method-v02-panel");
  painel.id = "metodo-painel";
  painel.setAttribute("role", "tabpanel");
  painel.tabIndex = 0;
  raiz.classList.add("method-v02");
  raiz.append(intro, etapaTabs, painel);

  function medida(rotulo, valor) {
    const item = criar("div", undefined, "method-v02-metric");
    item.append(criar("span", rotulo), criar("strong", valor));
    return item;
  }

  function agregar(fragmento) {
    fragmento.append(criar("p", `A chave de cada observação é região AWS × dia UTC. No escopo ${osaka.escopo}, o total reúne os protocolos observados nos sensores da região.`));
    const linha = criar("p", undefined, "method-v02-reference");
    linha.append(criar("strong", "V01 · Osaka"), ` · ${osaka.regiao} · ${dataBR(osaka.data_utc)} UTC`);
    fragmento.append(linha);
    const operacao = criar("div", undefined, "method-v02-equation");
    const etapas = [
      medida("Pacotes no dia", numero(osaka.pacotes)),
      criar("span", "÷", "method-v02-operator"),
      medida("Sensores identificados", numero(osaka.sensores)),
      criar("span", "=", "method-v02-operator"),
      medida("Pacotes por sensor", numero(osaka.taxa_por_sensor, 1)),
    ];
    operacao.append(...etapas);
    fragmento.append(
      operacao,
      criar("p", "A divisão ajusta a intensidade pela exposição observada. Dias sem captura ficam como lacunas.", "method-v02-muted"),
    );
  }

  const grupos = [
    ["A", "Intensidade", [
      ["log_taxa", "L(t) = ln(1 + pacotes por sensor no dia)"],
    ]],
    ["B", "Dinâmica", [
      ["delta_log_dia", "L(t) − L(t−1)"],
      ["dispersao_log_7", "Desvio-padrão amostral de L nos 7 dias anteriores, com pelo menos 5 valores"],
      ["desvio_log15", "L(t) − mediana de L nos 15 dias anteriores, com pelo menos 10 valores"],
    ]],
    ["C", "Composição", [
      ["prop_udp", "Pacotes UDP ÷ pacotes TOTAL"],
      ["prop_icmp", "Pacotes ICMP ÷ pacotes TOTAL"],
      ["hhi_tcp", "Soma dos quadrados das frações de tráfego TCP por porta válida"],
      ["hhi_udp", "Soma dos quadrados das frações de tráfego UDP por porta válida"],
    ]],
  ];

  function atributos(fragmento) {
    const valores = Object.fromEntries(osaka.atributos.map((a) => [a.atributo, a.valor]));
    fragmento.append(criar("p", "Valores observados no V01. L representa o logaritmo natural da taxa ajustada pela exposição."));
    const familias = criar("div", undefined, "method-v02-families");
    for (const [letra, familia, linhas] of grupos) {
      const card = criar("article", undefined, "method-v02-family");
      const lista = criar("dl");
      card.append(criar("h5", `${letra} · ${familia}`), lista);
      for (const [campo, formula] of linhas) {
        const item = criar("div");
        const termo = criar("dt");
        termo.append(criar("code", campo), criar("strong", numero(valores[campo], 4)));
        item.append(termo, criar("dd", formula));
        lista.append(item);
      }
      familias.append(card);
    }
    fragmento.append(familias);
  }

  function isolar(fragmento) {
    const colunas = criar("div", undefined, "method-v02-columns");
    const figura = criar("div", undefined, "method-v02-tree");
    const legenda = criar("p", "Árvore ilustrativa", "method-v02-reference");
    const escolhas = criar("div", undefined, "method-v02-options");
    const arvore = criar("div", undefined, "method-v02-tree-grid");
    const nos = [
      ["root", "Corte em um atributo"],
      ["leaf-short", "Folha · 1 corte"],
      ["child", "Novo corte"],
      ["leaf-long", "Folha · 2 cortes"],
      ["leaf-other", "Outra folha"],
    ];
    for (const [posicao, rotulo] of nos) arvore.append(criar("span", rotulo, `method-v02-node ${posicao}`));
    const frase = criar("p", undefined, "method-v02-muted");
    frase.setAttribute("role", "status");
    const caminhos = [
      "O caminho curto isolou a observação em um corte.",
      "O caminho longo precisou de dois cortes para chegar à folha.",
    ];
    const botoes = caminhos.map((_, i) => {
      const botao = criar("button", i === 0 ? "Caminho curto" : "Caminho longo");
      botao.type = "button";
      botao.addEventListener("click", () => ativar(i));
      escolhas.append(botao);
      return botao;
    });
    function ativar(i) {
      arvore.dataset.caminho = i === 0 ? "curto" : "longo";
      frase.textContent = caminhos[i];
      botoes.forEach((botao, j) => botao.setAttribute("aria-pressed", String(j === i)));
    }
    ativar(0);
    figura.append(legenda, escolhas, arvore, frase);

    const real = criar("div", undefined, "method-v02-explain");
    const formula = criar("p", undefined, "method-v02-formula");
    formula.append("s(x) = 2", criar("sup", "−E[h(x)] / c(ψ)"));
    real.append(
      criar("h5", "O que o escore mede"),
      criar("p", `A floresta ABC reúne ${floresta.n_estimators} árvores treinadas sem rótulos de ataques. Caminhos de isolamento mais curtos em média produzem escores maiores.`),
      formula,
      criar("p", "E[h(x)] é o comprimento médio do caminho, ajustado nas folhas com várias observações. c(ψ) normaliza pela quantidade de amostras por árvore.", "method-v02-muted"),
      medida("Escore real do V01 · −score_samples", numero(osaka.escore, 6)),
    );
    colunas.append(figura, real);
    fragmento.append(colunas);
  }

  function calibrar(fragmento) {
    const colunas = criar("div", undefined, "method-v02-columns");
    const real = criar("div", undefined, "method-v02-explain");
    const formula = criar("p", undefined, "method-v02-formula");
    formula.append(
      "p(s) = ",
      criar("span", "(1 + # {rᵢ ≥ s}) / (n + 1)"),
    );
    real.append(
      formula,
      criar("p", `Os rᵢ são escores da mesma região nos ${floresta.calibracao_dias} dias anteriores ao bloco avaliado. Empates entram na contagem. O alerta requer p ≤ ${percentual(cfg.limiar, 0)}.`),
    );
    const escolhas = criar("div", undefined, "method-v02-options");
    const exemplo = criar("div", undefined, "method-v02-calibracao");
    exemplo.setAttribute("aria-live", "polite");
    const casos = [osaka, controle];
    const botoes = ["V01 · Osaka", "V09 · controle"].map((titulo, i) => {
      const botao = criar("button", titulo);
      botao.type = "button";
      botao.addEventListener("click", () => mostrarCaso(i));
      escolhas.append(botao);
      return botao;
    });
    function mostrarCaso(i) {
      const caso = casos[i];
      const n = caso.n_reserva;
      const maiores = Math.round(caso.cauda * (n + 1) - 1);
      botoes.forEach((botao, j) => botao.setAttribute("aria-pressed", String(j === i)));
      const medidaCauda = medida(
        caso.alerta_candidato ? "Decisão real · alerta" : "Decisão real · sem alerta",
        `(1 + ${maiores}) / ${n + 1} = ${percentual(caso.cauda)}`,
      );
      exemplo.replaceChildren(
        medidaCauda,
        criar("p", `${caso.regiao} · ${dataBR(caso.data_utc)} UTC. Escore ${numero(caso.escore, 6)} · corte ${numero(caso.corte_estrito, 6)}.`),
        criar("p", `Reserva de ${dataBR(caso.reserva_de)} a ${dataBR(caso.reserva_ate)}, com ${n} escores. Escores iguais ou maiores que o observado · ${maiores}.`, "method-v02-muted"),
      );
    }
    mostrarCaso(0);
    real.append(escolhas, exemplo);

    const resolucao = criar("div", undefined, "method-v02-explain");
    resolucao.append(
      criar("h5", "O tamanho da reserva muda a resolução"),
      criar("p", "O menor p possível é 1/(n + 1). Para decidir no P5 são necessários pelo menos 19 escores válidos."),
    );
    const lista = criar("dl", undefined, "method-v02-support");
    const tamanhos = [14, cfg.minimo_para_decisao, floresta.calibracao_dias];
    for (const n of tamanhos) {
      const linha = criar("div");
      const menor = 1 / (n + 1);
      linha.append(criar("dt", `${n} escores`), criar("dd", percentual(menor)), criar("dd", menor <= cfg.limiar ? "P5 atingível" : "P5 fora de alcance"));
      lista.append(linha);
    }
    resolucao.append(lista, criar("p", "A janela de 28 dias oferece maior resolução que 14 dias com a mesma regra. Com menos de 19 escores válidos, o pipeline conserva o escore observado e deixa a decisão indisponível.", "method-v02-muted"));
    colunas.append(real, resolucao);
    fragmento.append(colunas);
  }

  const etapas = [agregar, atributos, isolar, calibrar];
  const abas = textos.map(([titulo], i) => {
    const botao = criar("button", titulo);
    botao.type = "button";
    botao.id = `metodo-aba-${i}`;
    botao.setAttribute("role", "tab");
    botao.setAttribute("aria-controls", painel.id);
    botao.addEventListener("click", () => mostrar(i));
    etapaTabs.append(botao);
    return botao;
  });

  function mostrar(i) {
    abas.forEach((aba, j) => {
      aba.setAttribute("aria-selected", String(j === i));
      aba.tabIndex = i === j ? 0 : -1;
    });
    painel.setAttribute("aria-labelledby", abas[i].id);
    const conteudo = document.createDocumentFragment();
    conteudo.append(criar("h4", textos[i][1]));
    etapas[i](conteudo);
    painel.replaceChildren(conteudo);
    if (!window.matchMedia("(prefers-reduced-motion: reduce)").matches) {
      painel.animate([{ opacity: 0.78 }, { opacity: 1 }], { duration: 140 });
    }
  }

  etapaTabs.addEventListener("keydown", (evento) => {
    const i = abas.indexOf(evento.target);
    if (i === -1) return;
    let destino;
    if (evento.key === "ArrowLeft") destino = (i - 1 + abas.length) % abas.length;
    else if (evento.key === "ArrowRight") destino = (i + 1) % abas.length;
    else if (evento.key === "Home") destino = 0;
    else if (evento.key === "End") destino = abas.length - 1;
    else return;
    evento.preventDefault();
    mostrar(destino);
    abas[destino].focus();
  });
  mostrar(0);
})();
