"use strict";

/* Este script é carregado apenas na cópia temporária usada pela auditoria. */
window.addEventListener("load", async () => {
  const saida = document.getElementById("auditoria-v031");
  const dados = window.CT_AUDITORIA;
  const exigir = (condicao, rotulo) => { if (!condicao) throw new Error(rotulo); };
  const numerico = (a, b, rotulo) => {
    const valido = b == null ? a == null : typeof a === "number" && Math.abs(a - b) <= 2e-14 + Math.abs(b)*2e-13;
    exigir(valido, rotulo + " (" + a + " / " + b + ")");
  };
  const checar_contagem = (r, k) => {
    for (const c of ["dias", "capturas", "escores", "alertas", "indisponiveis"]) {
      exigir(Number($(c).dataset.valor) === k[c], r + " contagem " + c);
    }
  };
  const checar_gráfico = (id, série, dia, esperado) => {
    const traço = $(id).data[série];
    const i = traço.x.indexOf(dia);
    exigir(i >= 0, id + " data ausente " + dia);
    numerico(traço.y[i], esperado, id + " série " + série + " em " + dia);
  };
  const seleciona = (q, p) => {
    $("regiao").value = q;
    $("periodo").value = p;
    $("escopo").value = "TOTAL";
    modeloOpcoes(dados.principal);
    exigir($("modelo").value === dados.principal, q + " configuração");
  };
  const conferir_ficha = (q) => {
    const el = $("estado");
    const campos = Object.fromEntries([...$("detalhes").querySelectorAll("div")].map(
      d => [d.querySelector("dt").textContent, d.querySelector("dd").textContent]
    ));
    const m = q.medidas, r = q.referencia;
    exigir(el.textContent === q.estado, q.regiao + " " + q.dia + " estado " + el.textContent);
    exigir(el.dataset.dia === q.dia, q.regiao + " data da ficha");
    numerico(el.dataset.pacotes === "" ? null : Number(el.dataset.pacotes), m.pacotes, "pacotes");
    numerico(el.dataset.cauda === "" ? null : Number(el.dataset.cauda), m.cauda, "cauda");
    numerico(el.dataset.reserva === "" ? null : Number(el.dataset.reserva), m.n_reserva, "n da reserva");
    for (const [campo, esperado] of [
      ["Pacotes", fmt(m.pacotes, 0)], ["Sensores identificados", fmt(m.sensores, 0)],
      ["Pacotes/sensor", fmt(m.taxa_por_sensor, 1)], ["Mediana anterior (15 dias)", fmt(m.mediana_taxa_15, 1)],
      ["Desvio relativo", pct(m.desvio_relativo_taxa)], ["Variação diária em log", fmt(m.delta_log_dia, 3)],
      ["Dispersão em log (7 dias)", fmt(m.dispersao_log_7, 3)],
      ["TCP / UDP / ICMP", [m.prop_tcp, m.prop_udp, m.prop_icmp].map(v => pct(v)).join(" / ")],
      ["HHI TCP / UDP", fmt(m.hhi_tcp, 4) + " / " + fmt(m.hhi_udp, 4)],
      ["Escore IF", fmt(m.escore_anomalia, 5)], ["Cauda P5", pct(m.cauda, 3)],
      ["Borda do escore", fmt(m.corte_estrito, 5)], ["Linhas da reserva", fmt(m.n_reserva, 0)],
      ["Comparação AB", q.ab.estado_decisao ? estado(q.ab) + " · " + pct(q.ab.cauda) : "—"],
    ]) exigir(campos[campo] === esperado, q.regiao + " " + q.dia + " " + campo);
    if (q.modelo_id != null) {
      exigir(campos["ID do modelo"] === q.modelo_id, q.regiao + " modelo");
      exigir(campos["Atributos"] === (r.atributos_modelo?.replaceAll("|", ", ") ?? "—"), q.regiao + " atributos");
      exigir(campos["Treino até"] === (r.fim_treino_utc ?? "—"), q.regiao + " corte de treino");
      exigir(campos["Reserva UTC"] === ([r.inicio_reserva_utc, r.fim_reserva_utc].filter(Boolean).join(" a ") || "—"), q.regiao + " janela");
    }
    checar_gráfico("trafego", 0, q.dia, m.pacotes);
    checar_gráfico("trafego", 1, q.dia, m.taxa_por_sensor);
    checar_gráfico("trafego", 2, q.dia, m.mediana_taxa_15);
    checar_gráfico("escore", 0, q.dia, m.escore_anomalia);
    checar_gráfico("escore", 1, q.dia, m.corte_estrito);
    checar_gráfico("escore", 3, q.dia, m.cauda == null ? null : 100*m.cauda);
    checar_gráfico("composicao", 4, q.dia, m.hhi_udp);
  };
  try {
    for (let i = 0; i < 30 && !$("trafego")._fullLayout; i++) {
      await new Promise(r => setTimeout(r, 100));
    }
    exigir($("trafego")._fullLayout, "A página local não renderizou os gráficos.");
    exigir(!document.documentElement.dataset.validacao?.startsWith("falha"), "Falhou a abertura do painel.");
    const regioes = Object.keys(dados.periodos.retrospectivo).sort();
    const lista = Array.from($("regiao").options).map(o => o.value).sort();
    exigir(lista.join("|") === regioes.join("|") && lista.length === 26, "Opções do filtro regional.");
    const periodos = Object.keys(dados.periodos);
    exigir(Array.from($("periodo").options).map(o => o.value).sort().join("|") === periodos.sort().join("|"), "Períodos disponíveis.");
    $("abaRede").click();
    let contagens = 0;
    for (const p of periodos) {
      seleciona(regioes[0], p);
      await atualizar();
      const linhas = Array.from($("tabelaRede").rows);
      exigir(linhas.length === regioes.length && new Set(linhas.map(r => r.dataset.regiao)).size === regioes.length, p + " tabela regional");
      for (const row of linhas) {
        const r = row.dataset.regiao;
        const k = dados.periodos[p][r], c = Array.from(row.cells).map(e => e.textContent);
        exigir(c[1] === k.capturas + "/" + k.dias && Number(c[2]) === k.escores &&
               Number(c[3]) === k.disponiveis && Number(c[4]) === k.alertas, r + " " + p + " denominadores");
        seleciona(r, p);
        await atualizar();
        checar_contagem(r + " " + p, k);
        contagens++;
      }
    }
    $("abaSerie").click();
    let fichas = 0;
    const com_alerta = [...new Set(dados.alertas.map(a => a.regiao))];
    for (const r of com_alerta) {
      seleciona(r, "retrospectivo");
      const grupo = dados.alertas.filter(q => q.regiao === r);
      await atualizar(grupo[0].dia);
      const marcadores = $("escore").data[2].x;
      exigir(marcadores.join("|") === grupo.map(q => q.dia).join("|"), r + " marcadores de alertas");
      for (const q of grupo) {
        $("dia").value = q.dia;
        exigir($("dia").value === q.dia, r + " alerta selecionável em " + q.dia);
        mostrarDia(false);
        conferir_ficha(q);
        fichas++;
      }
    }
    const estados = [];
    for (const q of dados.estados) {
      seleciona(q.regiao, q.periodo);
      await atualizar(q.dia);
      $("dia").dispatchEvent(new Event("change"));
      conferir_ficha(q);
      estados.push({estado: q.estado, regiao: q.regiao, dia: q.dia});
    }
    const alertas_regiao = dados.periodos.retrospectivo;
    saida.textContent = JSON.stringify({
      status: "aprovada", regioes: regioes.length, periodos: periodos.length, combinacoes_regiao_periodo: contagens,
      regioes_com_alerta_fevereiro: com_alerta.length, alertas_abertos: fichas,
      decisoes_fevereiro: Object.values(alertas_regiao).reduce((n, k) => n + k.disponiveis, 0), estados
    });
  } catch (e) {
    saida.textContent = JSON.stringify({status: "falha", erro: e.message});
  }
});

