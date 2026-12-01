"use strict";

(() => {
  const dados = window.CLOUD_TELESCOPE;
  if (!dados) return;

  const inteiro = new Intl.NumberFormat("pt-BR");
  const decimal = new Intl.NumberFormat("pt-BR", { maximumFractionDigits: 1 });
  const percentual = new Intl.NumberFormat("pt-BR", { style: "percent", maximumFractionDigits: 2 });

  function elemento(tag, texto, classe) {
    const item = document.createElement(tag);
    if (texto !== undefined) item.textContent = texto;
    if (classe) item.className = classe;
    return item;
  }

  function faixa(valor, classe, tipo) {
    const barra = elemento("dd", undefined, classe);
    const segmento = elemento("span", undefined, tipo);
    segmento.style.width = `${valor * 100}%`;
    barra.setAttribute("aria-hidden", "true");
    barra.append(segmento);
    return barra;
  }

  const comparacao = document.getElementById("comparacao-calibracao");
  const contraste = dados.comparacoes_publicadas.contrastes_mesma_floresta.find(
    (linha) => linha.coorte === "rede" && linha.periodo === "retrospectivo"
      && linha.a === "compartilhada_28_mais_um" && linha.b === "regional_28_mais_um",
  );

  function tabelaCalibracao() {
    const total = contraste.n_pares_completos;
    const grupos = [
      ["Intervenções recuperadas", [contraste.n_recuperados_a, contraste.n_recuperados_b]],
      ["Janelas originais sinalizadas", [contraste.n_originais_a, contraste.n_originais_b]],
    ];
    const maximo = Math.ceil(Math.max(...grupos.flatMap(([, valores]) => valores)) / total * 20) / 20;
    const politicas = ["Conjunta", "Regional"];
    const figura = elemento("figure", undefined, "v02-calibracao");
    const descricao = elemento("figcaption", `${inteiro.format(total)} pares por política · ${contraste.n_datas_inicio} datas de início · Escala de 0 a ${percentual.format(maximo)}`);
    figura.append(descricao);
    for (const [titulo, valores] of grupos) {
      const grupo = elemento("div", undefined, "v02-calibracao-grupo");
      grupo.append(elemento("h4", titulo));
      const linhas = elemento("dl");
      for (const [indice, valor] of valores.entries()) {
        const proporcao = valor / total;
        const tipo = indice === 0 ? "v02-conjunta" : "v02-regional";
        const linha = elemento("div", undefined, "v02-calibracao-linha");
        const marcador = elemento("dd", undefined, "v02-calibracao-quantidade");
        marcador.append(elemento("strong", inteiro.format(valor)), ` · ${percentual.format(proporcao)}`);
        linha.append(elemento("dt", politicas[indice]), marcador, faixa(proporcao / maximo, "v02-faixa", tipo));
        linhas.append(linha);
      }
      grupo.append(linhas);
      figura.append(grupo);
    }
    return figura;
  }

  if (comparacao && contraste) {
    comparacao.append(
      tabelaCalibracao(),
      elemento("p", "As mesmas árvores ABC28 pontuaram os mesmos pares com a regra +1 e P5. A comparação troca a reserva conjunta de 28 dias pela reserva de 28 dias da região.", "v02-leitura"),
      elemento("p", "O ganho líquido desconta as sinalizações nas janelas originais e dá o mesmo peso a cada data. Essas janelas têm condição natural desconhecida.", "v02-leitura"),
      elemento("p", `O intervalo publicado usa ${contraste.n_blocos} blocos disjuntos. Fevereiro participou do refinamento. Recuperação sintética e precisão em anomalias naturais são medidas distintas.`, "v02-leitura"),
    );
  }

  const seletor = document.getElementById("regiao");
  const resumo = document.getElementById("resumo-regiao");
  if (!seletor || !resumo) return;

  const regioes = new Map(dados.regioes.map((linha) => [linha.regiao, linha]));
  const protocolos = [
    ["TCP", "fracao_tcp_pacotes", "v02-tcp"],
    ["UDP", "fracao_udp_pacotes", "v02-udp"],
    ["ICMP", "fracao_icmp_pacotes", "v02-icmp"],
    ["Outros", "fracao_outros_pacotes", "v02-outros"],
  ];
  const pacotesRede = dados.regioes.reduce((total, linha) => total + linha.pacotes, 0);
  const fracaoRede = protocolos.map(([, chave]) =>
    dados.regioes.reduce((total, linha) => total + linha[chave] * linha.pacotes, 0) / pacotesRede,
  );
  const perfil = elemento("div", undefined, "v02-perfil-regiao");
  resumo.after(perfil);

  function composicao(valores) {
    const faixa = elemento("div", undefined, "v02-composicao-faixa");
    faixa.setAttribute("aria-hidden", "true");
    valores.forEach((valor, indice) => {
      const segmento = elemento("span", undefined, protocolos[indice][2]);
      segmento.style.width = `${valor * 100}%`;
      faixa.append(segmento);
    });
    return faixa;
  }

  function percentualProtocolo(valor) {
    return valor > 0 && valor < 0.0001 ? "<0,01%" : percentual.format(valor);
  }

  function atualizarRegiao() {
    const regiao = regioes.get(seletor.value);
    if (!regiao) return;
    const fracoes = protocolos.map(([, chave]) => regiao[chave]);
    const titulo = elemento("h4", "Composição dos pacotes");
    const barras = elemento("div", undefined, "v02-composicao-barras");
    barras.append(
      elemento("span", "Região"), composicao(fracoes),
      elemento("span", "Rede"), composicao(fracaoRede),
    );
    const tabela = elemento("table", undefined, "v02-composicao-tabela");
    const cabecalho = tabela.createTHead().insertRow();
    for (const rotulo of ["Protocolo", "Região", "Rede"]) {
      const th = elemento("th", rotulo);
      th.scope = "col";
      cabecalho.append(th);
    }
    const corpo = tabela.createTBody();
    protocolos.forEach(([nome, , classe], indice) => {
      const linha = corpo.insertRow();
      const protocolo = elemento("th");
      protocolo.scope = "row";
      const ponto = elemento("span", undefined, `v02-protocolo-ponto ${classe}`);
      ponto.setAttribute("aria-hidden", "true");
      protocolo.append(ponto, nome);
      linha.append(protocolo, elemento("td", percentualProtocolo(fracoes[indice])), elemento("td", percentualProtocolo(fracaoRede[indice])));
    });
    perfil.replaceChildren(
      titulo,
      elemento("p", `${inteiro.format(regiao.pacotes)} pacotes em fevereiro · Mediana diária de ${decimal.format(regiao.pacotes_por_sensor_mediana)} por sensor.`, "v02-leitura"),
      barras,
      tabela,
      elemento("p", "Participações da rede ponderadas pelo total de pacotes das 26 regiões.", "v02-leitura"),
    );
  }

  resumo.addEventListener("regiao:selecionada", atualizarRegiao);
  atualizarRegiao();
})();
