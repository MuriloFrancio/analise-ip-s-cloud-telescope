"use strict";
const D = window.CT;
const $ = id => document.getElementById(id);
const cores = {taxa:"#177569",volume:"#2b6389",mediana:"#526874",alerta:"#b05231",escore:"#594584",cauda:"#1d7283"};
const periodos = {retrospectivo:"Fevereiro de 2024", desenvolvimento:"Dez/2023 a jan/2024", historico:"Outubro e novembro de 2023", marco_parcial:"01–04 de março de 2024", integral:"Acervo integral"};
const modelos = D.modelos;
const cache = new Map();
function linhas(tabela, chave) {
  if (!cache.has(tabela+":"+chave)) {
    const t = D[tabela];
    cache.set(tabela+":"+chave,(t.grupos[chave]||[]).map(r=>Object.fromEntries(t.colunas.map((c,i)=>[c,r[i]]))));
  }
  return cache.get(tabela+":"+chave);
}
const regioes = [...new Set(Object.keys(D.series.grupos).map(k=>k.split("|")[0]))].sort();
const fmt = (x,n=2) => x == null || !Number.isFinite(x) ? "—" : x.toLocaleString("pt-BR",{maximumFractionDigits:n});
const pct = (x,n=1) => x == null ? "—" : fmt(100*x,n)+"%";
const estado = s => s == null ? "Fora da avaliação" : s.alerta===true ? "Alerta P5" : s.alerta===false ? "Sem alerta" : ({
  sem_cobertura:"Sem captura", apoio_insuficiente:"Reserva insuficiente", resolucao_insuficiente:"Resolução insuficiente",
  atributos_ausentes:"Atributos ausentes", sem_escore:"Sem escore", calibracao_insuficiente:"Calibração insuficiente",
  historico_insuficiente:"Treino insuficiente"
}[s.estado_decisao] || "Decisão indisponível");
function opcoes(el, items, valor) {
  el.replaceChildren(...items.map(([v,rotulo])=>{ const o=document.createElement("option");o.value=v;o.textContent=rotulo;return o; }));
  if (items.some(([v])=>v===valor)) el.value=valor;
}
function filtros(){return {r:$("regiao").value,e:$("escopo").value,m:$("modelo").value,p:$("periodo").value};}
function modeloOpcoes(preferido) {
  const {r,e}=filtros();
  opcoes($("modelo"),Object.entries(modelos).filter(([id])=>D.scores.grupos[[r,e,id].join("|")]),preferido);
}
function recorte(r,e,m,p) {
  const a = linhas("series",[r,e].join("|")).filter(t=>p==="integral" || t.periodo_historico===p);
  const scores = new Map(linhas("scores",[r,e,m].join("|")).map(t=>[t.data_utc,t]));
  return a.map(t=>({t,s:scores.get(t.data_utc)}));
}
function contar(q) {
  const previstas = q.filter(x=>x.s);
  const disponiveis = previstas.filter(x=>x.s.alerta != null);
  return {dias:q.length,capturas:q.filter(x=>x.t.cobertura==="observada").length,
    escores:previstas.filter(x=>x.s.escore_anomalia!=null).length, alertas:disponiveis.filter(x=>x.s.alerta===true).length,
    indisponiveis:previstas.length-disponiveis.length,previstas:previstas.length,disponiveis:disponiveis.length};
}
function escritaContagem(id,n) {$(id).dataset.valor=String(n);$(id).textContent=fmt(n,0);}
function mediana(xs) {
  const ys=xs.filter(Number.isFinite).sort((a,b)=>a-b), k=Math.floor(ys.length/2);
  return !ys.length?null:ys.length%2?ys[k]:(ys[k-1]+ys[k])/2;
}
function adicionarDetalhe(lista,nome,valor) {
  const d=document.createElement("div"), dt=document.createElement("dt"), dd=document.createElement("dd");
  dt.textContent=nome;dd.textContent=valor;d.append(dt,dd);lista.append(d);
}
const plotConfig={responsive:true,displaylogo:false,modeBarButtonsToRemove:["lasso2d","select2d","autoScale2d"]};
const layoutBase={paper_bgcolor:"#ffffff",plot_bgcolor:"#ffffff",margin:{l:62,r:74,t:16,b:60},
  font:{family:"system-ui, Segoe UI, sans-serif",size:11,color:"#294451"},
  showlegend:true,legend:{orientation:"h",x:0,y:-.27},hovermode:"x unified",
  xaxis:{type:"date",gridcolor:"#edf1f3",tickformat:"%d/%m"},
  yaxis:{gridcolor:"#edf1f3",zerolinecolor:"#dae5e9"}};
let atual=[];
function tline(q, fn, nome, cor, op={}) {
  return {type:"scatter",mode:"lines",name:nome,x:q.map(x=>x.t.data_utc),y:q.map(fn),connectgaps:false,
    line:{color:cor,width:1.8},...op};
}
function pontos(q, fn, yaxis) {
  const a=q.filter(x=>x.s?.alerta===true);
  return {type:"scatter",mode:"markers",name:"Alerta P5",x:a.map(x=>x.t.data_utc),y:a.map(fn),yaxis,
    marker:{color:cores.alerta,size:7,symbol:"diamond"}};
}
function linhaDia() {return {type:"line",xref:"x",yref:"paper",x0:$("dia").value,x1:$("dia").value,
  y0:0,y1:1,line:{color:"#91a3ad",dash:"dot",width:1}};}
function marcar() {for(const id of ["trafego","escore","composicao"]) if($(id).data) Plotly.relayout($(id),{shapes:[linhaDia()]});}
function mostrarDia(selecionado=true) {
  const x=atual.find(a=>a.t.data_utc===$("dia").value);
  const lista=$("detalhes");lista.replaceChildren();
  if(!x) return;
  const {t,s}=x, {r,e,m}=filtros();
  const ab=linhas("scores",[r,e,"historico_ab"].join("|")).find(a=>a.data_utc===t.data_utc);
  const tag=D.caracterizacao[r+"|"+t.data_utc];
  $("estado").textContent=t.cobertura==="sem_registro"?"Sem captura":estado(s);
  $("estado").dataset.kind=s?.alerta===true?"alerta":s?.alerta===false?"disponivel":"indisponivel";
  $("estado").dataset.dia=t.data_utc;
  $("estado").dataset.cauda=s?.cauda??"";
  $("estado").dataset.reserva=s?.n_reserva??"";
  $("estado").dataset.pacotes=t.pacotes??"";
  const valores = [
   ["Pacotes",fmt(t.pacotes,0)],["Sensores identificados",fmt(t.sensores,0)],["Pacotes/sensor",fmt(t.taxa_por_sensor,1)],
   ["Mediana anterior (15 dias)",fmt(t.mediana_taxa_15,1)],["Desvio relativo",pct(t.desvio_relativo_taxa)],
   ["Variação diária em log",fmt(t.delta_log_dia,3)],["Dispersão em log (7 dias)",fmt(t.dispersao_log_7,3)],
   ["TCP / UDP / ICMP",[t.prop_tcp,t.prop_udp,t.prop_icmp].map(v=>pct(v)).join(" / ")],
   ["HHI TCP / UDP",fmt(t.hhi_tcp,4)+" / "+fmt(t.hhi_udp,4)],["Escore IF",fmt(s?.escore_anomalia,5)],
   ["Cauda P5",pct(s?.cauda,3)],["Borda do escore",fmt(s?.corte_estrito,5)],["Linhas da reserva",fmt(s?.n_reserva,0)],
   ["Comparação AB",ab?estado(ab)+" · "+pct(ab.cauda):"—"],
  ];
  if(tag&&m===D.principal) valores.push(["Caracterização",tag.replaceAll("|",", ")]);
  if(s){
    valores.push(["Treino até",s.fim_treino_utc??"—"],["Reserva UTC",[s.inicio_reserva_utc,s.fim_reserva_utc].filter(Boolean).join(" a ")||"—"],
                ["Atributos",s.atributos_modelo?.replaceAll("|",", ")??"—"],["ID do modelo",s.modelo_id??"—"],["Origem",s.versao_fonte]);
  }
  valores.forEach(([k,v])=>adicionarDetalhe(lista,k,v));
  if(selecionado)marcar();
}
async function graficos(q) {
  const marks=[linhaDia()];
  await Promise.all([
    Plotly.react("trafego",[
      tline(q,x=>x.t.pacotes,"Pacotes",cores.volume),
      tline(q,x=>x.t.taxa_por_sensor,"Pacotes/sensor",cores.taxa,{yaxis:"y2"}),
      tline(q,x=>x.t.mediana_taxa_15,"Mediana anterior",cores.mediana,{yaxis:"y2",line:{dash:"dash",color:cores.mediana,width:1.5}}),
      pontos(q,x=>x.t.taxa_por_sensor,"y2"),
    ],{...layoutBase,shapes:marks,yaxis:{...layoutBase.yaxis,title:"Pacotes",rangemode:"tozero"},
      yaxis2:{title:"Pacotes/sensor",overlaying:"y",side:"right",showgrid:false,rangemode:"tozero"}},plotConfig),
    Plotly.react("escore",[
      tline(q,x=>x.s?.escore_anomalia??null,"Escore bruto",cores.escore),
      tline(q,x=>x.s?.corte_estrito??null,"Borda do escore",cores.taxa,{line:{shape:"hv",dash:"dash",color:cores.taxa,width:1.5}}),
      pontos(q,x=>x.s.escore_anomalia,"y"),
      tline(q,x=>x.s?.cauda==null?null:100*x.s.cauda,"Cauda (%)",cores.cauda,{yaxis:"y2"}),
      tline(q,x=>x.s?5:null,"P5 nominal",cores.alerta,{yaxis:"y2",line:{dash:"dot",color:cores.alerta,width:1.4}}),
    ],{...layoutBase,shapes:marks,yaxis:{...layoutBase.yaxis,title:"Escore",domain:[.53,1]},
      yaxis2:{title:"Cauda (%)",domain:[0,.39],gridcolor:"#edf1f3",range:[0,102]}},plotConfig),
    Plotly.react("composicao",[
      ...[["prop_tcp","TCP","#2b6389"],["prop_udp","UDP","#12755d"],["prop_icmp","ICMP","#8763a3"]].map(([k,n,c])=>
          tline(q,x=>x.t[k]==null?null:100*x.t[k],n,c)),
      tline(q,x=>x.t.hhi_tcp,"HHI TCP","#727c83",{yaxis:"y2",line:{dash:"dash",color:"#727c83",width:1.6}}),
      tline(q,x=>x.t.hhi_udp,"HHI UDP","#ac4b21",{yaxis:"y2",line:{dash:"dot",color:"#ac4b21",width:1.6}}),
    ],{...layoutBase,shapes:marks,yaxis:{...layoutBase.yaxis,title:"Pacotes (%)",range:[0,102]},
      yaxis2:{title:"HHI",overlaying:"y",side:"right",showgrid:false,range:[0,1.02]}},plotConfig)
  ]);
}
function tabelaRede(e,m,p) {
  const titulo=document.createElement("tr");
  const temEstabilidade=m===D.principal&&["desenvolvimento","retrospectivo"].includes(p);
  const temCategorias=D.caracterizacao&&Object.keys(D.caracterizacao).length>0&&m===D.principal;
  const colunas=["Região AWS","Capturas / dias","Escores","Disponíveis","Alertas","Proporção","Taxa mediana","Escore mediano"];
  if(temEstabilidade)colunas.push("Spearman","Jaccard");
  if(temCategorias)colunas.push("Caracterizações recorrentes");
  for(const c of colunas){const th=document.createElement("th");th.textContent=c;titulo.append(th);}
  $("headRede").replaceChildren(titulo);
  const regs=regioes.map(r=>{const q=recorte(r,e,m,p);return {r,q,k:contar(q)};})
    .sort((a,b)=>b.k.alertas-a.k.alertas||a.r.localeCompare(b.r));
  $("tabelaRede").replaceChildren(...regs.map(({r,q,k})=>{
    const tr=document.createElement("tr"), td=document.createElement("td"), b=document.createElement("button");
    tr.dataset.regiao=r;b.type="button";b.className="rowpick";b.textContent=r;
    b.addEventListener("click",()=>{$("regiao").value=r;aba(false);atualizar();});
    td.append(b);tr.append(td);
    const a=[k.capturas+"/"+k.dias,k.escores,k.disponiveis,k.alertas,pct(k.disponiveis?k.alertas/k.disponiveis:null),
      fmt(mediana(q.map(x=>x.t.taxa_por_sensor)),1),fmt(mediana(q.map(x=>x.s?.escore_anomalia)),4)];
    if(temEstabilidade){
      const s=D.estabilidade.find(x=>x.regiao===r&&x.periodo===p);
      a.push(fmt(s?.spearman,3),fmt(s?.jaccard,3));
    }
    if(temCategorias){
      const c={};
      q.filter(x=>x.s?.alerta).forEach(x=>(D.caracterizacao[r+"|"+x.t.data_utc]||"").split("|").filter(Boolean).forEach(v=>c[v]=(c[v]||0)+1));
      a.push(Object.entries(c).sort((a,b)=>b[1]-a[1]).slice(0,3).map(([t,n])=>t.replaceAll("_"," ")+" ("+n+")").join(", ")||"—");
    }
    for(const x of a){const cel=document.createElement("td");cel.textContent=x;tr.append(cel);}
    return tr;
  }));
}
async function atualizar(dia) {
  const {r,e,m,p}=filtros();atual=recorte(r,e,m,p);
  const k=contar(atual);
  for(const c of ["dias","capturas","escores","alertas","indisponiveis"])escritaContagem(c,k[c]);
  $("coorte").textContent=(modelos[m]||"")+" · "+fmt(k.disponiveis,0)+"/"+fmt(k.previstas,0)+" decisões disponíveis no calendário de avaliação.";
  const preferir=dia||atual.find(x=>x.s?.alerta)?.t.data_utc||atual.find(x=>x.s?.alerta===false)?.t.data_utc||atual[0]?.t.data_utc;
  opcoes($("dia"),atual.map(({t,s})=>[t.data_utc,t.data_utc+" · "+(t.cobertura==="sem_registro"?"Sem captura":estado(s))]),preferir);
  mostrarDia(false);tabelaRede(e,m,p);
  if(!$("vistaSerie").hidden)await graficos(atual);
}
function aba(rede){
  $("vistaRede").hidden=!rede;$("vistaSerie").hidden=rede;
  $("abaRede").setAttribute("aria-selected",String(rede));$("abaSerie").setAttribute("aria-selected",String(!rede));
}
function ligarGraficos(){
 for(const id of ["trafego","escore","composicao"])$(id).on("plotly_click",event=>{
   const x=String(event.points[0].x).slice(0,10);if(atual.some(a=>a.t.data_utc===x)){$("dia").value=x;mostrarDia();}
 });
}
async function validar(){
 let feitos=0;
 try{
  for(const q of D.provas){
   $("regiao").value=q.regiao;$("periodo").value="retrospectivo";$("escopo").value=q.escopo;modeloOpcoes(q.modelo);
   await atualizar(q.dia);
   for(const [id,ref] of [["dias",q.previstas],["capturas",q.capturas],["escores",q.pontuadas],
     ["alertas",q.alertas],["indisponiveis",q.previstas-q.disponiveis]]){
      if(Number($(id).dataset.valor)!==ref)throw new Error(q.regiao+" "+id);
   }
   const plot=$("trafego").data;
   const dia=plot[0].x.indexOf(q.dia);
   if(dia<0||plot[0].y[dia]!==q.pacotes||Math.abs(plot[1].y[dia]-q.taxa)>1e-9||
      Math.abs(Number($("estado").dataset.cauda)-q.cauda)>1e-12||Number($("estado").dataset.reserva)!==q.reserva||
      $("estado").dataset.dia!==q.dia)throw new Error(q.regiao+" gráfico ou ficha");
   if(!$("tabelaRede").querySelector('tr[data-regiao="'+q.regiao+'"]'))throw new Error(q.regiao+" tabela");
   feitos++;
  }
  document.documentElement.dataset.validacao="ok:"+feitos;
 }catch(e){document.documentElement.dataset.validacao="falha:"+e.message;}
}
async function iniciar(){
 opcoes($("regiao"),regioes.map(x=>[x,x]),"ap-northeast-3");
 opcoes($("escopo"),["TOTAL","TCP","UDP","ICMP"].map(x=>[x,x]),"TOTAL");
 opcoes($("periodo"),Object.entries(periodos),"retrospectivo");modeloOpcoes(D.principal);
 $("escopo").addEventListener("change",()=>{modeloOpcoes($("modelo").value);atualizar();});
 for(const id of ["regiao","periodo","modelo"])$(id).addEventListener("change",()=>atualizar());
 $("dia").addEventListener("change",()=>mostrarDia());
 $("abaSerie").addEventListener("click",()=>{aba(false);atualizar();});
 $("abaRede").addEventListener("click",()=>aba(true));
 await atualizar();ligarGraficos();
 if(new URLSearchParams(window.location.search).get("validar")==="1")await validar();
}
iniciar().catch(e=>{document.documentElement.dataset.validacao="falha:"+e.message;});

