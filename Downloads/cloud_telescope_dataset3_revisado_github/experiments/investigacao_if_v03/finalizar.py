"""Verify source and outcome hashes, then write the v03 technical record."""
from __future__ import annotations

import json
import platform

import pandas as pd

from cloud_telescope.deteccao.treinar import assinatura
from experiments.validacao_if_v01.dados import aferir_arquivo, json_ler
from .dados import CHAVE, CODIGO, PRINCIPAL, RAIZ, SAIDA, V02
from .gate import PRIORITARIAS, ler_regressao


def fmt(x, n=0):
    return "—" if pd.isna(x) else f"{x:,.{n}f}".translate(str.maketrans(",.", ".,"))


def pct(x, n=1):
    return fmt(100*x,n)+"%"


def csv(rel):
    return pd.read_csv(SAIDA/rel, low_memory=False, float_precision="round_trip")


def verificar():
    etapas=[("casos","resumo.json"),("estabilidade","resumo.json"),("estabilidade_reproducao","resumo.json"),
            ("dashboard_validacao","manifesto.json"),("regional","manifesto.json"),("dashboard","manifesto.json")]
    fontes, arqs = {}, {}
    for dir_, nome in etapas:
        pasta=SAIDA/dir_
        m=json_ler(pasta/nome)
        arqs[f"{dir_}/{nome}"]=assinatura(pasta/nome)
        for rel,h in m["saidas_sha256"].items():
            aferir_arquivo(pasta/rel,h)
            arqs[f"{dir_}/{rel}"]=h
        for rel,h in m["fontes_sha256"].items():
            if rel in fontes and fontes[rel]!=h:
                raise ValueError(f"Assinaturas conflitantes: {rel}")
            if rel not in fontes:
                aferir_arquivo(RAIZ/rel,h)
                fontes[rel]=h
    for dir_ in ["dashboard_validacao","dashboard"]:
        log=SAIDA/dir_/"verificacao_navegador.json"
        nav=json_ler(log)
        assert nav["status"]=="aprovada" and nav["n_regioes"]>=3
        arqs[f"{dir_}/verificacao_navegador.json"]=assinatura(log)
    for f,nome in [("dashboard_app.js","app.js"),("dashboard_index.html","index.html")]:
        aferir_arquivo(CODIGO/f,assinatura(SAIDA/"dashboard"/nome))
    replay=json_ler(SAIDA/"estabilidade_reproducao/resumo.json")
    aferir_arquivo(CODIGO/"estabilidade.py",replay["codigo_sha256"])
    n_csv=iguais=0
    for f in sorted((SAIDA/"estabilidade").glob("*.csv")):
        igual=SAIDA/"estabilidade_reproducao"/f.name
        iguais+=assinatura(f)==assinatura(igual)
        pd.testing.assert_frame_equal(csv(f"estabilidade/{f.name}"),csv(f"estabilidade_reproducao/{f.name}"),
                                      check_dtype=False,rtol=1e-12,atol=1e-12)
        n_csv+=1
    gate=SAIDA/"gate_fase_a.json"
    manifesto=json_ler(SAIDA/"regional/manifesto.json")
    aferir_arquivo(gate,manifesto["gate_fase_a_sha256"])
    aferir_arquivo(CODIGO/"regional.py",manifesto["codigo_sha256"])
    for rel,h in json_ler(gate)["evidencias_sha256"].items():
        aferir_arquivo(SAIDA/rel,h)
    for rel in (gate.name,"regressao_fase_a.txt","regressao_final_validada.txt"):
        arqs[rel]=assinatura(SAIDA/rel)
    fonte_v02=V02/"manifesto.json"
    fontes[fonte_v02.relative_to(RAIZ).as_posix()]=assinatura(fonte_v02)
    return fontes,arqs,n_csv,iguais,ler_regressao(SAIDA/"regressao_final_validada.txt")


def gerar_registro(n_csv, iguais, n_testes):
    tabela=csv("regional/comparativo_regional.csv")
    fev=tabela.loc[tabela.periodo.eq("retrospectivo")]
    integral=tabela.loc[tabela.periodo.eq("integral")]
    dev=tabela.loc[tabela.periodo.eq("desenvolvimento")]
    painel=csv("regional/painel_diario_total.csv")
    alertas=csv("regional/alertas_caracterizados.csv")
    hist=csv("regional/escopos_historicos.csv")
    est=csv("estabilidade/resumo_regional.csv").query("periodo == 'retrospectivo'")
    assert len(fev)==len(integral)==len(est)==26 and len(painel)==4056 and not painel.duplicated(CHAVE).any()
    assert len(alertas)==142 and alertas.observacao_id.is_unique and alertas.alerta.eq(True).all()
    assert fev.n_decisoes.sum()==754 and fev.n_alertas.sum()==35
    assert not painel.loc[painel.cobertura.eq("sem_registro"),["pacotes","sensores","alerta"]].notna().any().any()
    assert integral.n_captura.sum()+integral.n_sem_captura.sum()==len(painel)
    assert hist.loc[hist.configuracao_id.eq(PRINCIPAL),"escopo"].unique().tolist()==["TOTAL"]
    assert hist.loc[hist.escopo.ne("TOTAL"),"estado_validacao"].eq("exploratorio_por_protocolo").all()

    m=json_ler(SAIDA/"casos/resumo.json")
    st=json_ler(SAIDA/"estabilidade_reproducao/resumo.json")["retrospectivo"]
    fichas=csv("casos/casos.csv").set_index("caso_id")
    q,s,h,controle=[fichas.loc[x] for x in ("V01","V02","V08","V09")]
    troca=csv("casos/sensibilidade_resumo.csv").query("caso_id == 'V01'").set_index("familia_substituida")
    efeitos=", ".join(f"{rot} {troca.at[k,'alertas_suprimidos']}/{troca.at[k,'doadores']}" for k,rot in [
        ("dinamica","dinâmica"),("composicao_protocolos","composição"),
        ("concentracao_portas","HHI de portas"),("intensidade","nível"),
    ])
    af=alertas.loc[alertas.periodo_historico.eq("retrospectivo")]
    pri=est.loc[est.regiao.isin(PRIORITARIAS)].sort_values("spearman_mediana")
    ex=pri.set_index("regiao").loc["us-west-1"]
    top=fev.sort_values(["n_alertas","regiao"],ascending=[False,True]).head(6)
    modelos=hist.loc[hist.periodo.eq("retrospectivo")&hist.escopo.eq("TOTAL")].groupby("configuracao_id")[["alertas","decisoes"]].sum()
    linhas=[
        "# Andamento técnico · Cloud Telescope v03", "",
        "A Fase A passou na verificação técnica. A Fase B caracterizou o TOTAL nas 26 regiões. "
        "Mantivemos o ABC compartilhado de 100 árvores, configuração histórica de 28 dias, cauda regional com +1, "
        "P5 e semente 42 como referência provisória. O AB continua como comparador de volume e dinâmica. "
        "A rodada reutilizou árvores, escores e cortes assinados, com zero novos ajustes.", "",
        "## Fase A · alertas do candidato", "",
        f"As fichas registram {m['n_alertas']} alertas confirmados no CSV do candidato, em {m['n_regioes']} regiões, "
        f"e {m['n_controles']} controles sem alerta do candidato. Foram reproduzidas {m['n_decisoes_centrais_reproduzidas']} decisões "
        f"centrais e {m['n_chaves_contexto_reproduzidas']} chaves de contexto. A seleção usou região, margem à borda, intensidade, "
        "dinâmica, composição, concentração e persistência. As consultas ao SQLite local foram somente leitura. "
        "[Fichas](casos/casos.csv) · [Atributos](casos/atributos.csv) · [Decisões](casos/decisoes.csv)", "",
        f"- **Osaka, {q.data_utc} UTC.** {fmt(q.pacotes)} pacotes em {fmt(q.sensores)} sensores e "
        f"{fmt(q.taxa_por_sensor,1)} pacotes/sensor, {fmt(q.desvio_percentual_taxa,2)}% diante da mediana anterior. "
        f"UDP representou {pct(q.proporcao_udp,2)} do TOTAL. A porta UDP/{int(q.porta_udp_lider)} concentrou "
        f"{pct(q.fracao_udp_lider_portas_validas,2)} dos UDP com porta válida. O escore {fmt(q.escore,6)} superou "
        f"a borda {fmt(q.corte_estrito,6)} por {fmt(q.margem_escore_corte,6)}, com cauda de {pct(q.cauda,2)} e "
        f"{fmt(q.n_reserva)} linhas na reserva. Alertaram {fmt(q.sementes_com_alerta)}/{fmt(q.sementes_com_decisao)} "
        f"sementes e AB ficou sem alerta. Com árvores e reserva fixas, as supressões por família foram {efeitos}. "
        "[Série/atributos](casos/graficos/V01.png) · [Sensibilidade](casos/sensibilidade_resumo.csv)",
        f"- **Contrastes.** Em {s.regiao}, {s.data_utc}, a taxa cresceu {fmt(s.desvio_percentual_taxa,2)}%, "
        f"ICMP representou {pct(s.proporcao_icmp,2)} e a sequência no contexto chegou a {fmt(s.dias_contiguos_alerta_janela)} "
        f"alertas. Em {h.regiao}, {h.data_utc}, a taxa variou {fmt(h.desvio_percentual_taxa,2)}% e a substituição mais sensível "
        f"suprimiu {fmt(h.n_alertas_suprimidos_na_familia)}/{fmt(h.n_doadores_na_familia)} alertas. "
        f"O controle {controle.regiao}, {controle.data_utc}, teve aumento de {fmt(controle.desvio_percentual_taxa,2)}% e AB alertou, "
        "com decisão negativa do candidato. Variáveis correlacionadas podem mudar juntas. As substituições medem sensibilidade ao vetor.",
        "", "## Fase A · estabilidade", "",
        f"Fevereiro forneceu {st['n_datas_por_regiao']} decisões pareadas por região e semente. Foram "
        f"**{st['n_alertas_unanimes']} alertas unânimes e {st['n_alertas_divergentes']} chaves com alerta em uma ou duas sementes**. "
        f"Em {st['n_regioes_sem_alertas_tres_sementes']} regiões, Jaccard ficou indefinido pela união vazia. "
        f"Spearman mediano por região foi {fmt(st['spearman_mediana_regioes'],3)}. O último bloco de fevereiro tem um dia, "
        "insuficiente para correlação intrabloco.", "",
        "| Região | Spearman mensal | Spearman por bloco | Alertas 42 / 711 / 2027 | Unânimes | Divergentes |",
        "| --- | ---: | ---: | ---: | ---: | ---: |",
        *[f"| {r.regiao} | {fmt(r.spearman_mediana,3)} | {fmt(r.spearman_mediana_em_blocos,3)} | "
          f"{r.n_alertas_s42} / {r.n_alertas_s711} / {r.n_alertas_s2027} | {r.n_alertas_unanimes} | {r.n_alertas_divergentes} |"
          for r in pri.itertuples()], "",
        f"Em us-west-1, a amplitude mediana entre escores foi {fmt(ex.amplitude_escores_mediana,4)}, ante IQR temporal "
        f"de {fmt(ex.iqr_escore_mediano,4)}. Cruzar escores e bordas de sementes revelou "
        f"{int(est.n_pares_data_so_escore.sum())} divergências sensíveis só ao escore, "
        f"{int(est.n_pares_data_so_corte.sum())} só à borda e {int(est.n_pares_data_ambos.sum())} a ambos. "
        "As coortes por bloco foram iguais entre sementes e houve reserva completa em fevereiro nas cinco prioridades. "
        "[Resumo](estabilidade/resumo_regional.csv) · [Cruzamentos](estabilidade/cruzamento_escore_corte.csv) · [Gráfico](estabilidade/margens_regioes_prioritarias.png)",
        "", "## Fase B · caracterização regional", "",
        f"O histórico TOTAL contém {fmt(integral.n_captura.sum())}/{fmt(integral.n_dias_grade.sum())} dias-região com captura, "
        f"{fmt(integral.n_sem_captura.sum())} lacunas e {fmt(integral.sensor_dias.sum())} sensor-dias. "
        "Os perfis separam outubro–novembro, desenvolvimento, fevereiro retrospectivo e março parcial. "
        f"No desenvolvimento, foram {fmt(dev.n_decisoes.sum())} decisões em {fmt(dev.n_previstas_avaliacao.sum())} chaves, "
        f"com {fmt(dev.n_alertas.sum())} alertas. Havia {fmt(dev.n_previstas_avaliacao.sum()-dev.n_escores.sum())} chaves sem escore "
        f"e {fmt(dev.n_escore_sem_decisao.sum())} com escore sem decisão. Fevereiro teve {fmt(fev.n_alertas.sum())}/{fmt(fev.n_decisoes.sum())} "
        f"alertas em {fmt(fev.n_alertas.gt(0).sum())} regiões e {fmt(fev.n_alertas.eq(0).sum())} regiões sem alerta na semente 42.", "",
        "| Maiores contagens em fevereiro, TOTAL | Alertas/decisões | Pacotes/sensor (mediana) | ICMP do volume |",
        "| --- | ---: | ---: | ---: |",
        *[f"| {r.regiao} | {r.n_alertas}/{r.n_decisoes} | {fmt(r.pacotes_por_sensor_mediana,1)} | {pct(r.fracao_icmp_pacotes)} |"
          for r in top.itertuples()], "",
        f"Em fevereiro, {int(af.situacao_caracterizacao.eq('extremos_descritivos').sum())}/{len(af)} alertas tiveram algum extremo "
        "univariado sob o q95 dos 28 dias anteriores, com mínimo de 19 valores válidos e superioridade estrita. "
        "Descritores separam intensidade, dinâmica, composição e HHI. Persistência descreve três ou mais dias contíguos de um mesmo extremo. "
        "A investigação também preserva os alertas sem extremo univariado, com contexto observável. "
        "[Perfis](regional/comparativo_regional.csv) · [Alertas caracterizados](regional/alertas_caracterizados.csv) · "
        "[Cortes](regional/cortes_regionais.csv) · [Composição](regional/comparativo_fevereiro.png) · [Cobertura](regional/cobertura_integral.png)",
        "",
        "| Comparações em fevereiro, TOTAL | Alertas/decisões |", "| --- | ---: |",
        *[f"| {nome} | {int(modelos.at[id_,'alertas'])}/{int(modelos.at[id_,'decisoes'])} |" for nome,id_ in [
            ("ABC28 regional (+1)",PRINCIPAL),("ABC28 conjunto (+1)","abc28_conjunto_p5"),
            ("AB compartilhado histórico","historico_ab"),("ABC compartilhado histórico","historico_abc"),
            ("ABC regional histórico","historico_regional")]], "",
        "Em TCP, UDP e ICMP, a comparação conserva as reservas próprias e as decisões históricas. ABC por protocolo usa a participação "
        "do escopo no TOTAL junto de intensidade e dinâmica. AB usa intensidade e dinâmica. O candidato ABC28 regional segue restrito a TOTAL. "
        "[Histórico por protocolo](regional/escopos_historicos.csv)", "",
        "## Dashboard e verificação", "",
        "Abra [o dashboard local](dashboard/index.html) diretamente no navegador. Região, período, escopo e configuração são filtros interativos. "
        "O painel distingue captura ausente, decisão indisponível e calendário sem avaliação. A inspeção exibe a origem do modelo e a comparação AB. "
        "O Edge conferiu quatro regiões e confrontou gráfico, contagens e ficha com a entrada. "
        "Comando de geração e verificação **python -B -m experiments.investigacao_if_v03.dashboard --verificar**. "
        "[Checagem no navegador](dashboard/verificacao_navegador.json)", "",
        f"A agregação dos atributos de estabilidade foi ajustada para preservar colunas ausentes sem alertas de mediana vazia. "
        f"A reexecução confrontou {n_csv} CSVs e {iguais} ficaram idênticos byte a byte. "
        f"A regressão final registrou **{n_testes} testes aprovados**, com verificações de precedência, borda estrita, "
        "cobertura, independência do histórico perante dias futuros e interrupção de sequências por lacunas. "
        "[Log](regressao_final_validada.txt) · [Manifesto e comandos](manifesto.json)", "",
        "A configuração permanece exploratória. Fevereiro é retrospectivo, sensores identificados aproximam exposição e a estabilidade "
        "varia entre regiões. Para validação natural ainda faltam uma janela temporal nova e revisão independente de alertas e controles. "
        "Uma política candidata para TCP, UDP ou ICMP exige validação específica por protocolo.",
    ]
    return "\n".join(linhas)+"\n"


def main():
    fontes,arqs,n_csv,iguais,n_testes=verificar()
    doc=SAIDA/"ANDAMENTO_TECNICO.md"
    doc.write_text(gerar_registro(n_csv,iguais,n_testes),encoding="utf-8")
    arqs[doc.name]=assinatura(doc)
    m={
        "versao":"investigacao_if.v03","estado":"concluida_tecnicamente_exploratoria","regioes_total":26,
        "configuracao_preservada":PRINCIPAL,"n_florestas_ajustadas":0,"n_testes_regressao":n_testes,
        "reproducao_estabilidade":{"csvs_equivalentes":n_csv,"csvs_identicos":iguais},
        "ambiente":{"python":platform.python_version(),"pandas":pd.__version__},
        "comandos":[
            "python -B -m experiments.investigacao_if_v03.casos",
            "python -B -m experiments.investigacao_if_v03.estabilidade",
            "python -B -m experiments.investigacao_if_v03.dashboard --saida outputs/investigacao_if_v03/dashboard_validacao --sem-caracterizacao --verificar",
            "python -B -m pytest -p no:cacheprovider -q --basetemp <temp novo> tests experiments/validacao_if_v01 experiments/investigacao_if_v02 experiments/investigacao_if_v03",
            "python -B -m experiments.investigacao_if_v03.gate",
            "python -B -m experiments.investigacao_if_v03.regional",
            "python -B -m experiments.investigacao_if_v03.dashboard --verificar",
            "python -B -m experiments.investigacao_if_v03.estabilidade --saida outputs/investigacao_if_v03/estabilidade_reproducao",
            "python -B -m experiments.investigacao_if_v03.finalizar",
        ],
        "logs":{"fase_a":"regressao_fase_a.txt","final":"regressao_final_validada.txt"},
        "codigo_sha256":{a.relative_to(RAIZ).as_posix():assinatura(a) for a in sorted(CODIGO.iterdir()) if a.is_file()},
        "fontes_sha256":fontes,"saidas_sha256":arqs,
    }
    (SAIDA/"manifesto.json").write_text(json.dumps(m,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    print(doc)
    print(json.dumps({"n_testes":n_testes,"n_fontes":len(fontes),"n_artefatos":len(arqs),"replay_csv":n_csv}))


if __name__=="__main__":
    main()

