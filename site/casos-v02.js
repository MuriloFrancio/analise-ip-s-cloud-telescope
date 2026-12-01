"use strict";

(() => {
  const painel = document.getElementById("ficha-caso");
  const dados = window.CLOUD_TELESCOPE;
  if (!painel || !dados) return;

  const rotulos = {
    taxa_por_sensor: "Taxa por sensor",
    mediana_taxa_15: "Mediana móvel da taxa",
    log_taxa: "Log da taxa (log1p)",
    delta_log_dia: "Variação diária",
    dispersao_log_7: "Dispersão em 7 dias",
    desvio_log15: "Desvio da mediana",
    prop_tcp: "TCP",
    prop_udp: "UDP",
    prop_icmp: "ICMP",
    hhi_tcp: "HHI TCP",
    hhi_udp: "HHI UDP",
  };
  const familias = [
    {
      chave: "intensidade", nome: "A · Intensidade", unidade: "Pacotes por sensor",
      series: ["taxa_por_sensor", "mediana_taxa_15"],
      atributos: ["taxa_por_sensor", "log_taxa"],
    },
    {
      chave: "dinamica", nome: "B · Dinâmica", unidade: "Escala log",
      series: ["delta_log_dia", "dispersao_log_7", "desvio_log15"],
      atributos: ["delta_log_dia", "dispersao_log_7", "desvio_log15"],
    },
    {
      chave: "composicao_protocolos", nome: "C · Protocolos", unidade: "% de pacotes",
      series: ["prop_tcp", "prop_udp", "prop_icmp"],
      atributos: ["prop_tcp", "prop_udp", "prop_icmp"],
    },
    {
      chave: "concentracao_portas", nome: "C · Portas", unidade: "Concentração por porta (HHI)",
      series: ["hhi_tcp", "hhi_udp"],
      atributos: ["hhi_tcp", "hhi_udp"],
    },
  ];
  const limites = {
    V01: "Limite da leitura · O escore de Osaka está próximo do corte experimental. A concentração em UDP/5100 descreve os pacotes observados. Atribuir a mudança a um incidente exige evidência independente.",
    V02: "Limite da leitura · O ICMP caracteriza a mudança na composição regional. As contagens diárias deixam em aberto a origem e a causa do tráfego.",
    V09: "Limite da leitura · V09 é um controle comparativo de decisões e a condição real do tráfego é desconhecida. O estudo de substituição foi aplicado aos casos com alerta.",
  };
  const cores = ["#117b69", "#2d69aa", "#944a1c"];
  const porInteiro = new Intl.NumberFormat("pt-BR");
  const porDecimal = new Intl.NumberFormat("pt-BR", { maximumFractionDigits: 2 });
  const porIndice = new Intl.NumberFormat("pt-BR", { minimumFractionDigits: 3, maximumFractionDigits: 4 });
  const porProporcao = new Intl.NumberFormat("pt-BR", { style: "percent", maximumFractionDigits: 2 });
  let observador;

  function elemento(tag, texto, classe) {
    const el = document.createElement(tag);
    if (texto !== undefined) el.textContent = texto;
    if (classe) el.className = classe;
    return el;
  }

  function dataCurta(iso) {
    return iso.slice(5).split("-").reverse().join("/");
  }

  function formatar(chave, valor) {
    if (!Number.isFinite(valor)) return "—";
    if (chave.startsWith("prop_")) return porProporcao.format(valor);
    if (chave === "taxa_por_sensor") return porDecimal.format(valor);
    return porIndice.format(valor);
  }

  function faixa(chave, valores) {
    if (chave.startsWith("prop_") || chave.startsWith("hhi_")) return [0, 1];
    const minimo = Math.min(0, ...valores);
    const maximo = Math.max(0, ...valores);
    const estimativa = Math.max(1e-6, (maximo - minimo) / 4);
    const escala = 10 ** Math.floor(Math.log10(estimativa));
    const passo = Math.ceil(estimativa / escala) * escala;
    return [Math.floor(minimo / passo) * passo, Math.ceil(maximo / passo) * passo || passo];
  }

  function legendaEixo(chave, valor) {
    if (chave === "taxa_por_sensor" && Math.abs(valor) >= 1000) return porDecimal.format(valor / 1000) + " mil";
    if (chave.startsWith("prop_")) return porProporcao.format(valor);
    return porDecimal.format(valor);
  }

  function desenhar(canvas, familia, contexto, dataCaso) {
    const { width, height } = canvas.getBoundingClientRect();
    if (!width || !height) return;
    const escala = window.devicePixelRatio || 1;
    canvas.width = Math.round(width * escala);
    canvas.height = Math.round(height * escala);
    const ctx = canvas.getContext("2d");
    ctx.scale(escala, escala);
    const valores = familia.series.flatMap((chave) => contexto.map((linha) => linha[chave])).filter(Number.isFinite);
    const [minimo, maximo] = faixa(familia.series[0], valores);
    const inicio = 56;
    const fim = width - 14;
    const topo = 16;
    const base = height - 26;
    const x = (i) => inicio + (fim - inicio) * i / (contexto.length - 1);
    const y = (valor) => base - (base - topo) * (valor - minimo) / (maximo - minimo);
    const alvo = contexto.findIndex((linha) => linha.data_utc === dataCaso);
    ctx.font = "14px Segoe UI, sans-serif";
    ctx.textAlign = "right";
    for (let i = 0; i <= 4; i += 1) {
      const valor = minimo + (maximo - minimo) * i / 4;
      const altura = y(valor);
      ctx.fillStyle = "#46616a";
      ctx.fillText(legendaEixo(familia.series[0], valor), inicio - 7, altura + 4);
      ctx.strokeStyle = "#d6e4df";
      ctx.lineWidth = 1;
      ctx.beginPath();
      ctx.moveTo(inicio, altura);
      ctx.lineTo(fim, altura);
      ctx.stroke();
    }

    ctx.lineWidth = 1.5;
    ctx.strokeStyle = "#96491d";
    ctx.setLineDash([4, 4]);
    ctx.beginPath();
    ctx.moveTo(x(alvo), topo);
    ctx.lineTo(x(alvo), base);
    ctx.stroke();
    ctx.setLineDash([]);

    familia.series.forEach((chave, i) => {
      ctx.strokeStyle = cores[i];
      ctx.lineWidth = 2.5;
      ctx.lineJoin = "round";
      ctx.setLineDash(chave === "mediana_taxa_15" ? [6, 4] : []);
      ctx.beginPath();
      let continuo = false;
      contexto.forEach((linha, indice) => {
        const valor = linha[chave];
        if (Number.isFinite(valor)) {
          if (continuo) ctx.lineTo(x(indice), y(valor));
          else ctx.moveTo(x(indice), y(valor));
        }
        continuo = Number.isFinite(valor);
      });
      ctx.stroke();
      ctx.setLineDash([]);
      const atual = contexto[alvo][chave];
      if (Number.isFinite(atual)) {
        ctx.beginPath();
        ctx.arc(x(alvo), y(atual), 4.5, 0, 2 * Math.PI);
        ctx.fillStyle = cores[i];
        ctx.fill();
      }
    });

    ctx.fillStyle = "#46616a";
    ctx.textAlign = "left";
    ctx.fillText(dataCurta(contexto[0].data_utc), inicio, height - 5);
    ctx.textAlign = "right";
    ctx.fillText(dataCurta(contexto.at(-1).data_utc), fim, height - 5);
    ctx.textAlign = "center";
    ctx.fillStyle = "#843b16";
    ctx.fillText(dataCurta(dataCaso), x(alvo), height - 5);
  }

  function tabelaDaFamilia(caso, familia) {
    const tabela = elemento("table", undefined, "case-focus-table");
    const thead = elemento("thead");
    const cabecalho = elemento("tr");
    for (const rotulo of ["Indicador", "No dia", "Mediana prévia"]) {
      const th = elemento("th", rotulo);
      th.scope = "col";
      cabecalho.append(th);
    }
    thead.append(cabecalho);
    const corpo = elemento("tbody");
    for (const chave of familia.atributos) {
      const linha = caso.atributos.find((linha) => linha.atributo === chave);
      if (!linha) continue;
      const tr = elemento("tr");
      const th = elemento("th", rotulos[chave]);
      th.scope = "row";
      tr.append(th, elemento("td", formatar(chave, linha.valor)), elemento("td", formatar(chave, linha.mediana_pre15)));
      corpo.append(tr);
    }
    tabela.append(elemento("caption", "Referência · janela dos 15 dias anteriores"), thead, corpo);
    return tabela;
  }

  function sensibilidade(caso, familia) {
    const ensaio = caso.sensibilidade.find((linha) => linha.familia_substituida === familia.chave);
    if (!ensaio) return "V09 tem comparação histórica dos atributos. A ficha do controle não inclui ensaios de substituição.";
    const taxa = `${porInteiro.format(ensaio.alertas_suprimidos)} de ${porInteiro.format(ensaio.decisoes)}`;
    return `Alerta suprimido em ${taxa} substituições por valores de dias anteriores. Cada teste trocou uma família por vez, com árvores e reserva fixas. O resultado mede a sensibilidade da decisão do modelo.`;
  }

  function montar(caso) {
    if (!caso.contexto?.length || !caso.atributos?.length) return;
    observador?.disconnect();
    const figuraOriginal = painel.querySelector("figure");
    const coluna = elemento("div", undefined, "case-graphs");
    const foco = elemento("section", undefined, "case-focus");
    const titulo = elemento("h4", "Explore as famílias de atributos");
    titulo.id = "case-focus-title";
    foco.setAttribute("aria-labelledby", titulo.id);
    const controles = elemento("div", undefined, "case-focus-controls");
    controles.setAttribute("role", "group");
    controles.setAttribute("aria-label", "Família de atributos");
    const unidade = elemento("p", undefined, "case-focus-unit");
    const canvas = elemento("canvas");
    canvas.setAttribute("role", "img");
    const legenda = elemento("ul", undefined, "case-focus-legend");
    legenda.setAttribute("aria-label", "Legenda da série");
    const referencia = elemento("div");
    referencia.setAttribute("aria-live", "polite");
    const ensaio = elemento("p", undefined, "case-focus-sensitivity");
    referencia.append(ensaio);
    foco.append(titulo, controles, unidade, canvas, legenda, referencia);
    figuraOriginal.replaceWith(coluna);
    coluna.append(foco, figuraOriginal);
    const interpretacao = painel.querySelector(".case-interpretation");
    interpretacao.after(elemento("p", limites[caso.caso_id], "case-limite"));

    let ativa = familias[0];
    const botoes = familias.map((familia) => {
      const botao = elemento("button", familia.nome);
      botao.type = "button";
      botao.dataset.familia = familia.chave;
      botao.addEventListener("click", () => mostrar(familia));
      controles.append(botao);
      return botao;
    });
    const redesenhar = () => desenhar(canvas, ativa, caso.contexto, caso.data_utc);

    function mostrar(familia) {
      ativa = familia;
      for (const botao of botoes) {
        botao.setAttribute("aria-pressed", String(botao.dataset.familia === familia.chave));
      }
      unidade.textContent = familia.unidade;
      canvas.setAttribute("aria-label", `Série diária de ${familia.unidade}, no caso ${caso.caso_id}. Linha vertical no dia ${dataCurta(caso.data_utc)}.`);
      const chaves = familia.series.map((chave, i) => {
        const item = elemento("li", rotulos[chave]);
        item.style.setProperty("--cor-serie", cores[i]);
        if (chave === "mediana_taxa_15") item.classList.add("dashed");
        return item;
      });
      const dia = elemento("li", "Dia do caso", "dashed");
      dia.style.setProperty("--cor-serie", "#96491d");
      legenda.replaceChildren(...chaves, dia);
      ensaio.textContent = sensibilidade(caso, familia);
      referencia.replaceChildren(tabelaDaFamilia(caso, familia), ensaio);
      redesenhar();
    }

    mostrar(ativa);
    observador = new ResizeObserver(redesenhar);
    observador.observe(canvas);
  }

  montar(dados.casos[0]);
  painel.addEventListener("caso:selecionado", (evento) => montar(evento.detail));
})();
