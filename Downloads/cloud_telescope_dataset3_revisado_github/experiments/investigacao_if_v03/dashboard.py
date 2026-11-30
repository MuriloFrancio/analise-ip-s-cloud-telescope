"""Generate the v03 dashboard for direct opening in a local browser."""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory

import pandas as pd
from plotly.offline import get_plotlyjs

from cloud_telescope.deteccao.treinar import assinatura
from .dados import ATRIBUTOS, CAMPOS_DECISAO, CHAVE, CODIGO, PRINCIPAL, RAIZ, ROTULOS, SAIDA, carregar, ler_v02


def compactar(q, chaves, colunas):
    grupos = {}
    for chave, g in q.groupby(chaves, sort=True):
        matriz = g.sort_values("data_utc")[colunas].to_json(orient="values", double_precision=15)
        grupos["|".join(chave)] = json.loads(matriz)
    return {"colunas":colunas, "grupos":grupos}


def provas(ds):
    grupos = [("ap-northeast-3", "TOTAL", PRINCIPAL), ("me-central-1", "TOTAL", PRINCIPAL),
              ("us-west-1", "TOTAL", PRINCIPAL), ("ap-southeast-1", "UDP", "historico_abc")]
    resultado = []
    for reg, esc, modelo in grupos:
        series = ds.series.loc[ds.series.regiao.eq(reg) & ds.series.escopo.eq(esc)
                               & ds.series.periodo_historico.eq("retrospectivo")]
        scores = ds.decisoes.loc[ds.decisoes.regiao.eq(reg) & ds.decisoes.escopo.eq(esc)
                                & ds.decisoes.configuracao_id.eq(modelo) & ds.decisoes.periodo.eq("retrospectivo")]
        s = scores.sort_values("data_utc").iloc[0]
        t = series.loc[series.data_utc.eq(s.data_utc)].iloc[0]
        resultado.append({
            "regiao":reg, "escopo":esc, "modelo":modelo, "capturas":int(series.cobertura.eq("observada").sum()),
            "previstas":len(series), "pontuadas":int(scores.escore_anomalia.count()),
            "disponiveis":int(scores.alerta.count()), "alertas":int(scores.alerta.sum()),
            "dia":s.data_utc, "pacotes":int(t.pacotes), "taxa":float(t.taxa_por_sensor),
            "cauda":float(s.cauda), "reserva":int(s.n_reserva),
        })
    return resultado


def gerar(destino, *, caracterizacao):
    d = carregar()
    est, sha = ler_v02("candidato/estabilidade_sementes.csv")
    d.fontes["outputs/investigacao_if_v02/candidato/estabilidade_sementes.csv"] = sha
    resumo = est.groupby(["regiao","periodo"], as_index=False).agg(
        spearman=("spearman_bruto","median"), jaccard=("jaccard","median"),
    )
    tags = {}
    if caracterizacao:
        caminho = SAIDA/"regional/alertas_caracterizados.csv"
        a = pd.read_csv(caminho, usecols=[*CHAVE, "categorias", "sequencia_alertas"])
        tags = dict(zip(a.regiao+"|"+a.data_utc, a.categorias.fillna(""), strict=True))
        d.fontes[caminho.relative_to(RAIZ).as_posix()] = assinatura(caminho)
    ds = {
        "series":compactar(d.series, ["regiao","escopo"], ["data_utc","periodo_historico",*ATRIBUTOS]),
        "scores":compactar(d.decisoes, ["regiao","escopo","configuracao_id"],
                          [c for c in CAMPOS_DECISAO if c not in {"regiao","escopo","configuracao_id"}]),
        "modelos":ROTULOS, "principal":PRINCIPAL,
        "estabilidade": json.loads(resumo.to_json(orient="records",double_precision=12)),
        "caracterizacao":tags, "provas":provas(d),
    }
    with TemporaryDirectory(prefix="dashboard_v03_", dir=destino.parent) as temp:
        p = Path(temp)/"dashboard"
        p.mkdir()
        (p/"dados.js").write_text("window.CT = "+json.dumps(ds,ensure_ascii=False,separators=(",",":"),allow_nan=False)+";\n",
                                 encoding="utf-8")
        (p/"plotly.min.js").write_text(get_plotlyjs(),encoding="utf-8")
        for fonte, nome in (("dashboard_index.html","index.html"),("dashboard_app.js","app.js")):
            shutil.copyfile(CODIGO/fonte,p/nome)
        info = {
            "tipo":"dashboard local, sem servidor obrigatório", "entrada":"index.html",
            "regioes":26, "n_linhas_trafego":len(d.series),"n_linhas_decisoes":len(d.decisoes),
            "caracterizacao_regional":caracterizacao,"fontes_sha256":d.fontes,
            "saidas_sha256":{arq.name:assinatura(arq) for arq in sorted(p.iterdir())},
        }
        (p/"manifesto.json").write_text(json.dumps(info,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
        p.rename(destino)
    return destino


def verificar_navegador(site: Path):
    edge = Path(os.environ.get("ProgramFiles(x86)", "C:/Program Files (x86)"))/"Microsoft/Edge/Application/msedge.exe"
    if not edge.is_file():
        raise FileNotFoundError("Microsoft Edge necessário para a checagem automatizada.")
    with TemporaryDirectory(prefix="painel_browser_v03_") as td:
        s = subprocess.run(
            [str(edge),"--headless=new","--no-first-run","--disable-gpu",f"--user-data-dir={td}",
             "--dump-dom","--virtual-time-budget=18000",(site/"index.html").as_uri()+"?validar=1"],
            capture_output=True, timeout=50, encoding="utf-8", errors="replace",
        )
        if 'data-validacao="ok:4"' not in s.stdout:
            excerto = s.stdout[s.stdout.find('data-validacao='):][:300] if 'data-validacao=' in s.stdout else s.stderr[-500:]
            raise RuntimeError("Checagem do painel falhou. "+excerto)
        return {"n_regioes":4, "motor":"Microsoft Edge headless",
                "checagens":"filtros, contagens por estado, valor Plotly da série, inspeção e calibração do dia",
                "status":"aprovada"}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--saida",type=Path,default=SAIDA/"dashboard")
    p.add_argument("--sem-caracterizacao",action="store_true")
    p.add_argument("--verificar",action="store_true")
    a = p.parse_args()
    destino=a.saida.resolve()
    if not destino.is_relative_to(SAIDA) or destino == SAIDA:
        raise ValueError("Use uma subpasta do resultado v03.")
    destino.parent.mkdir(parents=True,exist_ok=True)
    if not destino.exists():
        gerar(destino,caracterizacao=not a.sem_caracterizacao)
    if a.verificar:
        prova=verificar_navegador(destino)
        (destino/"verificacao_navegador.json").write_text(json.dumps(prova,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
        print(prova)
    print(destino/"index.html")


if __name__=="__main__":
    main()

