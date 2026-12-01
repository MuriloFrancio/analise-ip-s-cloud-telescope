"use strict";

(() => {
  const dados = window.CLOUD_TELESCOPE;
  if (!dados) return;
  const id = (nome) => document.getElementById(nome);
  const modal = id("apresentacao");
  const viewport = id("pitch-cena");
  const abrir = id("abrir-apresentacao");
  const anterior = id("pitch-anterior");
  const proximo = id("pitch-proximo");
  const inteiro = new Intl.NumberFormat("pt-BR");
  const numero = (valor, casas = 2) => valor.toLocaleString("pt-BR", {
    minimumFractionDigits: casas,
    maximumFractionDigits: casas,
  });
  const data = (iso) => iso.split("-").reverse().join("/");
  const criar = (tag, texto, classe) => {
    const no = document.createElement(tag);
    if (texto) no.textContent = texto;
    if (classe) no.className = classe;
    return no;
  };
  const grupo = (rotulo, valor) => {
    const no = criar("div", null, "pitch-dado");
    no.append(criar("dt", rotulo), criar("dd", valor));
    return no;
  };
  const cena = (rotulo, titulo, resumo) => {
    const secao = criar("section", null, "pitch-scene");
    const cabecalho = criar("div", null, "pitch-copy");
    const h = criar("h3", titulo);
    h.tabIndex = -1;
    cabecalho.append(criar("p", rotulo, "eyebrow"), h, criar("p", resumo, "pitch-lead"));
    secao.append(cabecalho);
    return secao;
  };

  const cobertura = dados.trafego_e_denominadores;
  const principal = dados.configuracao.principal;
  const contraste = dados.comparacoes_publicadas.contrastes_mesma_floresta.find(
    (linha) => linha.coorte === "rede" && linha.periodo === "retrospectivo",
  );

  function problema() {
    const no = cena("Problema", "Como reconhecer um dia incomum?",
      "O tráfego de fundo da Internet varia de um dia para outro. Sem rótulos independentes de incidentes, usamos o histórico regional para orientar a investigação.");
    no.classList.add("pitch-split");
    const kpis = criar("dl", null, "pitch-kpis");
    kpis.append(
      grupo("Regiões AWS", inteiro.format(cobertura.regioes)),
      grupo("Dias–região com captura", inteiro.format(cobertura.dias_regiao_com_captura)),
    );
    const visao = criar("div", null, "pitch-visual");
    visao.append(kpis, criar("p", `${data(cobertura.primeiro_dia_utc)} a ${data(cobertura.ultimo_dia_utc)} · Dia civil UTC`, "pitch-note"));
    no.append(visao);
    return no;
  }

  function metodo() {
    const no = cena("Método", "Do tráfego ao alerta",
      "Oito atributos resumem intensidade, dinâmica e composição. As árvores dão um escore a cada dia–região.");
    const passos = criar("ol", null, "pitch-method");
    for (const [titulo, detalhe] of [
      ["Atributos ABC", "Taxa por sensor, variação no tempo e composição por protocolo e porta."],
      ["Isolation Forest", "Perfis isolados em menos cortes tendem a receber escores maiores."],
      ["Calibração regional", `Compare o escore com a reserva local de ${principal.floresta_historica.calibracao_dias} dias.`],
    ]) {
      const passo = criar("li");
      passo.append(criar("strong", titulo), criar("p", detalhe));
      passos.append(passo);
    }
    const nota = criar("p", null, "pitch-formula");
    nota.append(criar("strong", "Cauda corrigida"), " · (1 + escores da reserva ≥ escore do dia) ÷ (n + 1). ",
      `Alerta até ${100 * principal.limiar}% com ao menos ${principal.minimo_para_decisao} escores.`);
    no.append(passos, nota);
    return no;
  }

  function resultados() {
    const no = cena("Resultados", `+${numero(100 * contraste.diferenca_ganho_por_data_b_menos_a)} p.p. de ganho líquido`,
      `Mesma floresta. A comparação pareada mudou apenas a referência de calibração, de conjunta para regional. IC95% de ${numero(100 * contraste.ic95_inf)} a ${numero(100 * contraste.ic95_sup)} p.p.`);
    const comparacao = criar("dl", null, "pitch-compare");
    comparacao.append(
      grupo("Intervenções recuperadas · conjunta → regional", `${contraste.n_recuperados_a} → ${contraste.n_recuperados_b}`),
      grupo("Originais sinalizados · conjunta → regional", `${contraste.n_originais_a} → ${contraste.n_originais_b}`),
    );
    const fev = cobertura.periodos.retrospectivo;
    no.append(comparacao, criar("p", `${inteiro.format(contraste.n_pares_completos)} intervenções sintéticas pareadas com janelas originais. Fevereiro teve ${fev.alertas} alertas em ${fev.decisoes} decisões naturais e participou do refinamento. A precisão em anomalias naturais permanece indeterminada.`, "pitch-note"));
    return no;
  }

  function casos() {
    const no = cena("Casos", "O que mudou naquele dia?",
      "A taxa por sensor e os escores ajudam a entender por que os dias receberam decisões diferentes.");
    const nomes = { V01: "Osaka", V02: "Seul", V09: "Controle V09" };
    const escolher = criar("select");
    escolher.setAttribute("aria-label", "Escolher caso na apresentação");
    for (const caso of dados.casos) escolher.add(new Option(nomes[caso.caso_id], caso.caso_id));
    const ficha = criar("div", null, "pitch-case-panel");
    ficha.setAttribute("aria-live", "polite");

    function atualizar() {
      const caso = dados.casos.find((linha) => linha.caso_id === escolher.value);
      const ref = caso.mediana_taxa_pre15;
      const observada = caso.taxa_por_sensor;
      const escopo = Math.max(ref, observada);
      const barras = criar("div", null, "pitch-case-bars");
      for (const [rotulo, valor] of [["Mediana dos 15 dias anteriores", ref], ["Taxa observada", observada]]) {
        const linha = criar("div", null, "pitch-rate");
        const trilho = criar("div", null, "pitch-rate-track");
        trilho.setAttribute("aria-hidden", "true");
        const barra = criar("span");
        barra.style.width = `${100 * valor / escopo}%`;
        trilho.append(barra);
        linha.append(criar("span", rotulo), criar("strong", `${numero(valor, 1)} pacotes/sensor`), trilho);
        barras.append(linha);
      }
      const mudanca = caso.desvio_percentual_taxa;
      const fatos = criar("dl", null, "pitch-case-kpis");
      fatos.append(
        grupo("Variação frente à mediana", `${mudanca < 0 ? "−" : "+"}${numero(Math.abs(mudanca))}%`),
        grupo("Escore / corte", `${numero(caso.escore, 6)} / ${numero(caso.corte_estrito, 6)}`),
        grupo("Decisão · semente 42", caso.alerta_candidato ? "Alerta" : "Sem alerta"),
      );
      const indicador = {
        V01: `A participação de UDP passou de uma mediana anterior de ${numero(100 * caso.mediana_proporcao_udp_pre15)}% para ${numero(100 * caso.proporcao_udp)}% no dia.`,
        V02: `ICMP chegou a ${numero(100 * caso.proporcao_icmp)}% do tráfego. As três sementes sinalizaram a data.`,
        V09: "O comparador AB sinalizou a data. O ABC regional manteve decisão sem alerta nas três sementes.",
      }[caso.caso_id];
      ficha.replaceChildren(criar("p", `${caso.regiao} · ${data(caso.data_utc)} UTC`, "pitch-case-date"), barras, fatos, criar("p", indicador, "pitch-note"));
    }

    escolher.addEventListener("change", atualizar);
    atualizar();
    no.append(escolher, ficha);
    return no;
  }

  const etapas = [["Problema", problema], ["Método", metodo], ["Resultados", resultados], ["Casos", casos]];
  const botoes = etapas.map(([rotulo], indice) => {
    const botao = criar("button", rotulo);
    botao.type = "button";
    botao.addEventListener("click", () => mostrar(indice));
    id("pitch-passos").append(botao);
    return botao;
  });
  let escolha = 0;

  function mostrar(indice) {
    const conteudo = etapas[indice][1]();
    escolha = indice;
    for (const [i, botao] of botoes.entries()) {
      if (i === indice) botao.setAttribute("aria-current", "step");
      else botao.removeAttribute("aria-current");
    }
    anterior.disabled = indice === 0;
    proximo.textContent = indice === etapas.length - 1 ? "Concluir" : "Próximo";
    viewport.replaceChildren(conteudo);
    viewport.scrollTop = 0;
    viewport.querySelector("h3").focus({ preventScroll: true });
  }

  abrir.hidden = false;
  abrir.addEventListener("click", () => {
    modal.showModal();
    mostrar(0);
  });
  id("sair-apresentacao").addEventListener("click", () => modal.close());
  anterior.addEventListener("click", () => mostrar(escolha - 1));
  proximo.addEventListener("click", () => {
    if (escolha === etapas.length - 1) modal.close();
    else mostrar(escolha + 1);
  });
  modal.addEventListener("keydown", (evento) => {
    if (evento.target.closest("select")) return;
    if (evento.key === "ArrowRight" && escolha < etapas.length - 1) {
      evento.preventDefault();
      mostrar(escolha + 1);
    } else if (evento.key === "ArrowLeft" && escolha > 0) {
      evento.preventDefault();
      mostrar(escolha - 1);
    }
  });
})();
