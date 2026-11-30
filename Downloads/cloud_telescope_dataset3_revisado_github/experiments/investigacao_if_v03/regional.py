"""Characterize daily traffic and published TOTAL alerts across the 26 AWS regions."""
from __future__ import annotations

import json
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
import pandas as pd
from matplotlib.backends.backend_agg import FigureCanvasAgg
from matplotlib.figure import Figure

from cloud_telescope.deteccao.treinar import assinatura
from experiments.validacao_if_v01.dados import aferir_arquivo, json_ler

from .dados import CHAVE, CODIGO, PRINCIPAL, SAIDA, carregar


PERSISTENCIA_DIAS = 3
REF_DIAS = 28
REF_MIN = 19
QUANTIL = .95
METRICAS = {
    "intensidade": "desvio_log15",
    "dinamica": "delta_log_dia",
    "composicao": "distancia_composicao",
    "hhi_tcp": "delta_hhi_tcp",
    "hhi_udp": "delta_hhi_udp",
}
NOMES = ["aumento_intensidade","reducao_intensidade","salto_dinamico","mudanca_composicao",
         "mudanca_hhi_tcp","mudanca_hhi_udp"]


def mediana(s):
    s = s.dropna()
    return s.median() if not s.empty else np.nan


def sequencia(s):
    """Run length up to this day. A false or missing day breaks the run."""
    presente = s.fillna(False).astype(bool)
    n = presente.astype(int).groupby((~presente).cumsum()).cumsum()
    return n.where(s.notna()).astype("Int64")


def _janelas(g):
    t = g.copy()
    for h in ["hhi_tcp","hhi_udp"]:
        t[h+"_mediana_15"] = t[h].shift(1).rolling(15,min_periods=10).median()
        t["delta_"+h] = t[h] - t[h+"_mediana_15"]
    for k,v in METRICAS.items():
        magnitude = t[v].abs()
        anterior = magnitude.shift(1).rolling(REF_DIAS,min_periods=REF_MIN)
        t["q95_"+k] = anterior.quantile(QUANTIL)
        t["n_ref_"+k] = magnitude.shift(1).rolling(REF_DIAS,min_periods=1).count().fillna(0).astype(int)
        t["flag_"+k] = magnitude.gt(t["q95_"+k]).astype("boolean").where(t["q95_"+k].notna() & magnitude.notna())
    t["aumento_intensidade"] = (t.flag_intensidade & t.desvio_log15.gt(0)).where(t.flag_intensidade.notna())
    t["reducao_intensidade"] = (t.flag_intensidade & t.desvio_log15.lt(0)).where(t.flag_intensidade.notna())
    t["salto_dinamico"] = t.flag_dinamica
    t["mudanca_composicao"] = t.flag_composicao
    t["mudanca_hhi_tcp"] = t.flag_hhi_tcp
    t["mudanca_hhi_udp"] = t.flag_hhi_udp
    for n in NOMES:
        t["sequencia_"+n] = sequencia(t[n])
    t["sequencia_alertas"] = sequencia(t.alerta)
    t["sequencia_max_comportamento"] = t[["sequencia_"+n for n in NOMES]].max(axis=1)
    t["persistencia_descritiva"] = t.sequencia_max_comportamento.ge(PERSISTENCIA_DIAS).astype("boolean").where(
        t.sequencia_max_comportamento.notna()
    )
    apoio = t[NOMES].notna().sum(axis=1)
    t["descritores_disponiveis"] = apoio
    t["categorias"] = [
        "|".join(n for n,sinal in zip(NOMES, r, strict=True) if sinal)
        for r in t[NOMES].fillna(False).itertuples(index=False,name=None)
    ]
    t["situacao_caracterizacao"] = np.select(
        [t.cobertura.eq("sem_registro"), apoio.eq(0), t.categorias.ne("")],
        ["sem_captura","contexto_temporal_insuficiente","extremos_descritivos"], default="sem_extremo_univariado",
    )
    return t


def caracterizar(series, decisoes, sementes):
    p = series.loc[series.escopo.eq("TOTAL")].copy()
    d = decisoes.loc[decisoes.configuracao_id.eq(PRINCIPAL)]
    p = p.merge(d,on=CHAVE,how="left",validate="one_to_one")
    p["estado_decisao"] = p.estado_decisao.fillna("fora_da_avaliacao")
    p["situacao_observacao"] = np.select(
        [p.cobertura.eq("sem_registro"), p.configuracao_id.isna(),p.alerta.isna(),p.alerta.fillna(False).to_numpy(bool)],
        ["sem_captura","fora_da_avaliacao","decisao_indisponivel","alerta"],default="sem_alerta",
    )
    s = sementes.groupby(CHAVE,as_index=False).agg(
        n_sementes_com_decisao=("alerta","count"), n_sementes_com_alerta=("alerta",lambda x:x.sum(min_count=1)),
    )
    p = p.merge(s,on=CHAVE,how="left",validate="one_to_one").sort_values(CHAVE)
    for nome in ["n_sementes_com_decisao","n_sementes_com_alerta"]:
        p[nome] = p[nome].astype("Int64")
    return pd.concat([_janelas(g) for _,g in p.groupby("regiao",sort=True)],ignore_index=True)


def indicadores(t):
    cap = t.loc[t.cobertura.eq("observada")]
    dias = t.data_utc
    a = t.loc[t.alerta.eq(True)]
    num = int(t.alerta.count())
    total = cap.pacotes.sum(min_count=1)
    r = {
        "primeiro_dia_grade_utc":dias.min(),"ultimo_dia_grade_utc":dias.max(),
        "primeira_captura_utc":cap.data_utc.min(),"ultima_captura_utc":cap.data_utc.max(),
        "n_dias_grade":len(t),"n_captura":len(cap),"n_sem_captura":len(t)-len(cap),
        "fracao_captura":len(cap)/len(t),"sensores_mediana":mediana(cap.sensores),
        "sensores_min":cap.sensores.min(),"sensores_max":cap.sensores.max(),
        "sensor_dias":cap.sensores.sum(min_count=1), "pacotes":total,
        "pacotes_por_sensor_mediana":mediana(cap.taxa_por_sensor),"taxa_q10":cap.taxa_por_sensor.quantile(.1),
        "taxa_q90":cap.taxa_por_sensor.quantile(.9),"hhi_tcp_mediana":mediana(cap.hhi_tcp),
        "hhi_udp_mediana":mediana(cap.hhi_udp),"abs_delta_log_mediana":mediana(cap.delta_log_dia.abs()),
        "n_previstas_avaliacao":int(t.configuracao_id.notna().sum()),"n_escores":int(t.escore_anomalia.count()),
        "n_decisoes":num,"n_alertas":len(a), "n_indisponiveis":int(t.configuracao_id.notna().sum())-num,
        "n_escore_sem_decisao":int((t.escore_anomalia.notna()&t.alerta.isna()).sum()),
        "fracao_alertas":len(a)/num if num else np.nan,
        "n_sem_captura_em_avaliacao":int((t.cobertura.ne("observada") & t.configuracao_id.notna()).sum()),
        "n_fora_da_avaliacao":int(t.configuracao_id.isna().sum()),
        "escore_q10":t.escore_anomalia.quantile(.1),"escore_mediano":mediana(t.escore_anomalia),
        "escore_q90":t.escore_anomalia.quantile(.9), 
        "n_dias_persistencia_observavel":int(t.persistencia_descritiva.count()),
        "n_dias_persistencia_descritiva":int(t.persistencia_descritiva.sum()),
        "maior_sequencia_alertas_ate_o_dia":t.sequencia_alertas.max(),
        "maior_sequencia_comportamento_ate_o_dia":t.sequencia_max_comportamento.max(),
        "n_alertas_sem_extremo_univariado":int(a.situacao_caracterizacao.eq("sem_extremo_univariado").sum()),
        "n_alertas_contexto_insuficiente":int(a.situacao_caracterizacao.eq("contexto_temporal_insuficiente").sum()),
    }
    for proto in ["tcp","udp","icmp","outros"]:
        r["fracao_"+proto+"_pacotes"] = cap["pacotes_"+proto].sum()/total if pd.notna(total) and total>0 else np.nan
    for nome in NOMES:
        r["n_alertas_"+nome]=int(a[nome].sum())
    return r


def tabelas(p, estabilidade):
    rows=[]
    counts=[]
    for reg, g in p.groupby("regiao",sort=True):
        for fase, c in [("integral",g), *list(g.groupby("periodo_historico",sort=True))]:
            rows.append(dict(indicadores(c),regiao=reg,periodo=fase))
        for (fase,estado), z in g.groupby(["periodo_historico","estado_decisao"],sort=True):
            counts.append(dict(regiao=reg,periodo=fase,estado_decisao=estado,dias=len(z)))
    resumo=pd.DataFrame(rows).merge(
        estabilidade[["regiao","periodo","spearman_mediana","spearman_mediana_em_blocos","jaccard_mediana",
                      "n_alertas_unanimes","n_alertas_divergentes"]],on=["regiao","periodo"],how="left",validate="one_to_one",
    )
    return resumo, pd.DataFrame(counts)


def escopos_publicados(dados):
    q=dados.decisoes.merge(dados.series[[*CHAVE,"cobertura"]],on=CHAVE,validate="many_to_one")
    comparacoes=[]
    for (escopo,periodo), g in q.groupby(["escopo","periodo"],sort=True):
        n = g.configuracao_id.nunique()
        at = g.loc[g.alerta.notna()]
        chaves=at.groupby(CHAVE).configuracao_id.nunique()
        comuns=chaves.eq(n).rename("comum")
        g=g.join(comuns,on=CHAVE)
        for (reg,m), z in g.groupby(["regiao","configuracao_id"],sort=True):
            inter=z.loc[z.comum.eq(True)]
            comparacoes.append({
                "regiao":reg,"escopo":escopo,"periodo":periodo,"configuracao_id":m,
                "n_previstas":len(z),"n_captura":int(z.cobertura.eq("observada").sum()),
                "escores":int(z.escore_anomalia.count()),"decisoes":int(z.alerta.count()),
                "alertas":int(z.alerta.sum()),"n_comum":len(inter),"alertas_em_comum":int(inter.alerta.sum()),
                "n_reserva_min_decisoes":z.loc[z.alerta.notna(),"n_reserva"].min(),
                "n_reserva_max_decisoes":z.loc[z.alerta.notna(),"n_reserva"].max(),
                "regra":"mais_um_P5" if m in {PRINCIPAL,"abc28_conjunto_p5"} else "empirica_P5_historica",
                "estado_validacao":"referencia_provisoria_TOTAL" if m==PRINCIPAL else
                     ("exploratorio_por_protocolo" if escopo!="TOTAL" else "comparador_TOTAL"),
                "atributos_modelo":z.atributos_modelo.dropna().iloc[0] if z.atributos_modelo.notna().any() else "",
            })
    return pd.DataFrame(comparacoes)


def graficos(pasta, perf):
    fev=perf.loc[perf.periodo.eq("retrospectivo")].sort_values(["n_alertas","regiao"])
    y=np.arange(len(fev))
    fig=Figure(figsize=(11,8),layout="constrained")
    FigureCanvasAgg(fig)
    axes=fig.subplots(1,2,sharey=True,gridspec_kw={"width_ratios":[1,1.2]})
    ax,b=axes
    ax.barh(y,fev.n_alertas,color="#177569")
    ax.set_yticks(y,fev.regiao,fontsize=8)
    ax.set_xlabel("Alertas / 29 decisões por região")
    ax.set_title("ABC28 regional · P5 corrigido")
    b.barh(y,fev.fracao_tcp_pacotes,label="TCP",color="#2b6389")
    b.barh(y,fev.fracao_udp_pacotes,left=fev.fracao_tcp_pacotes,label="UDP",color="#408478")
    b.barh(y,fev.fracao_icmp_pacotes,left=fev.fracao_tcp_pacotes+fev.fracao_udp_pacotes,label="ICMP",color="#826ba2")
    b.set_xlim(0,1)
    b.set_xticks([0,.25,.5,.75,1],["0%","25%","50%","75%","100%"])
    b.set_title("Composição dos pacotes recebidos")
    b.legend(frameon=False,loc="lower right")
    for a in axes:
        a.spines[["top","right"]].set_visible(False); a.grid(axis="x",alpha=.18)
    fig.suptitle("26 regiões · TOTAL · fevereiro de 2024 (retrospectivo)",fontweight="bold")
    fig.savefig(pasta/"comparativo_fevereiro.png",dpi=160,facecolor="white")

    i=perf.loc[perf.periodo.eq("integral")].sort_values("fracao_captura")
    fig=Figure(figsize=(11,8),layout="constrained")
    FigureCanvasAgg(fig)
    ax=fig.subplots()
    ax.barh(y,i.n_captura,label="Captura disponível",color="#227888")
    ax.barh(y,i.n_sem_captura,left=i.n_captura,label="Sem captura",color="#d5e0e5")
    ax.set_yticks(y,i.regiao,fontsize=8)
    ax.set_xlabel("Dias UTC")
    ax.set_title("Cobertura física · 1º de outubro de 2023 a 4 de março de 2024")
    ax.legend(frameon=False)
    ax.spines[["top","right"]].set_visible(False)
    fig.savefig(pasta/"cobertura_integral.png",dpi=160,facecolor="white")


def executar(pasta):
    gate_path=SAIDA/"gate_fase_a.json"
    g=json_ler(gate_path)
    if g["estado"]!="aprovada_para_caracterizacao_exploratoria":
        raise ValueError("A caracterização exige aprovação técnica da Fase A.")
    aferir_arquivo(CODIGO/"dados.py",g["codigo_dados_sha256"])
    for nome,sha in g["evidencias_sha256"].items():
        aferir_arquivo(SAIDA/nome,sha)
    est_path=SAIDA/"estabilidade/resumo_regional.csv"
    est_manifest=json_ler(SAIDA/"estabilidade/resumo.json")
    aferir_arquivo(est_path,est_manifest["saidas_sha256"][est_path.name])
    est=pd.read_csv(est_path)
    d=carregar()
    p=caracterizar(d.series,d.decisoes,d.candidato_sementes)
    alertas=p.loc[p.alerta.eq(True)].copy()
    alertas.insert(0,"observacao_id",alertas.regiao+"|TOTAL|"+alertas.data_utc+"|"+PRINCIPAL)
    resumo,estado=tabelas(p,est)
    n = resumo.loc[resumo.periodo.eq("retrospectivo")]
    if (len(n)!=26 or n.n_decisoes.sum()!=754 or n.n_alertas.sum()!=35 or len(alertas)!=142
            or len(p)!=4056 or not alertas.observacao_id.is_unique):
        raise ValueError("Os perfis regionais divergiram das decisões validadas.")
    cortes=d.decisoes.loc[d.decisoes.configuracao_id.eq(PRINCIPAL),[
        "regiao","periodo","modelo_id","inicio_bloco_utc","fim_bloco_utc","fim_treino_utc",
        "inicio_reserva_utc","fim_reserva_utc","n_reserva","corte_estrito",
    ]].drop_duplicates()
    for nome,q in {"painel_diario_total":p,"alertas_caracterizados":alertas,"comparativo_regional":resumo,
                   "disponibilidade_decisoes":estado,"escopos_historicos":escopos_publicados(d),
                   "cortes_regionais":cortes}.items():
        q.to_csv(pasta/(nome+".csv"),index=False,lineterminator="\n",encoding="utf-8")
    graficos(pasta,resumo)
    info={"escopo_principal":"TOTAL","configuracao":PRINCIPAL,"regioes":26,"dias_utc_acervo":156,
          "alertas_gerais":len(alertas),"alertas_fevereiro":35,"decisoes_fevereiro":754,
          "descritores":{
              "referencia":"q95 da magnitude no histórico estritamente anterior, janela civil de 28 dias com 19 válidos; superioridade estrita.",
              "intensidade":"desvio log da taxa comparada à mediana dos 15 dias anteriores.",
              "dinamica":"diferença log entre dias consecutivos.",
              "composicao":"distância de variação total ante a média dos 15 dias anteriores das frações TCP/UDP/ICMP/OUTROS.",
              "concentracao":"desvio de HHI ante a mediana anterior de 15 dias, mínimo 10 válidos.",
              "persistencia":"três dias consecutivos do mesmo extremo descritivo até o dia atual. Lacunas quebram sequências.",
              "natureza":"Contexto univariado de observação. Atribuição ao escore e rotulagem de ataque ficam fora dos descritores."
          },
          "protocolos":"Comparações históricas com reservas próprias v01; o candidato v02 permanece restrito a TOTAL.",
          "gate_fase_a_sha256":assinatura(gate_path),"fontes_sha256":d.fontes,
          "estabilidade_sha256":assinatura(est_path),
          "codigo_sha256":assinatura(Path(__file__)),
          "saidas_sha256":{a.name:assinatura(a) for a in sorted(pasta.iterdir()) if a.is_file()}}
    (pasta/"manifesto.json").write_text(json.dumps(info,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")


def main():
    destino=SAIDA/"regional"
    if destino.exists():
        m=json_ler(destino/"manifesto.json")
        aferir_arquivo(Path(__file__),m["codigo_sha256"])
        for n,h in m["saidas_sha256"].items():aferir_arquivo(destino/n,h)
    else:
        with TemporaryDirectory(prefix="regional_v03_",dir=SAIDA) as td:
            p=Path(td)/"regional";p.mkdir()
            executar(p);p.rename(destino)
    print(destino)


if __name__=="__main__":
    main()

