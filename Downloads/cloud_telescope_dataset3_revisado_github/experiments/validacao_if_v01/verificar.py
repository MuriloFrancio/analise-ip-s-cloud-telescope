"""Verify frozen regional results and consistency of the academic revision."""
from __future__ import annotations

import argparse
import json
import re
import unicodedata
from collections import Counter
from hashlib import sha256
from os.path import relpath
from pathlib import Path
from zipfile import ZipFile

import pandas as pd
import pymupdf
from docx import Document
from pptx import Presentation

from cloud_telescope.deteccao.treinar import assinatura
from .consolidacao import DESTINO, PACOTE, RELATORIO, consolidados, ler
from .dados import PASTA, RAIZ, aferir_arquivo
from .execucao import FASES
from .metricas import sinteticos_em_comum


SLIDES = "Apresentacao_Validacao_IF_IA_2026_2.pptx"
SECOES = (
    "1 Identificação", "2 Problema e objetivo", "3 Fontes e integração dos dados",
    "4 Entendimento e preparação dos dados", "5 Modelagem e avaliação",
    "6 Conclusão e condições de uso", "7 Reprodução e responsabilidade", "8 Referências e alterações",
)


def exigir(teste, msg):
    if not teste:
        raise ValueError(msg)


def compactar(texto):
    return re.sub(r"\s+", "", unicodedata.normalize("NFC", texto)).replace("\u00ad", "")


def validar_resultados(run):
    pre, res = consolidados(run)
    identidade = pre["identidade"]
    aferir_arquivo(PASTA / "config.json", identidade["configuracao_sha256"])
    aferir_arquivo(PASTA / "PROTOCOLO.md", identidade["protocolo_sha256"])
    for m, assinatura_m in identidade["codigo_sha256"].items():
        aferir_arquivo(PASTA / f"{m}.py", assinatura_m)
    for origem, digest in res["piloto"]["insumos_sha256"].items():
        aferir_arquivo(RAIZ / origem, digest)

    arquivos_sint = []
    for rodada in FASES:
        s = ler(run, rodada + "/pontuacoes")
        exigir(set(s.regiao.unique()) == set(res[rodada]["regioes"]), f"Cobertura por lote: {rodada}")
        exigir(not s.duplicated(["configuracao_id", "escopo", "regiao", "data_utc"]).any(),
               f"Duplicatas: {rodada}")
        lacunas = s.loc[s.cobertura.eq("sem_registro")]
        exigir(lacunas[["sensores", "pacotes", "escore_anomalia", "sinalizado_p05"]].isna().all().all(),
               f"Lacunas: {rodada}")
        cortes = ler(run, rodada + "/cortes_temporais")
        a = cortes.loc[cortes.estado_ajuste.eq("ajustado")]
        exigir(a.data_max_treino_utc.lt(a.data_min_calibracao_utc).all()
               and a.data_max_calibracao_utc.lt(a.inicio_bloco_utc).all()
               and a.corte_temporal_ok.astype(bool).all(), f"Cortes: {rodada}")
        arquivos_sint.append(ler(run, rodada + "/casos_pareados"))
    freq = Counter(r for fase in FASES for r in res[fase]["regioes"])
    exigir(len(freq) == 26 and set(freq.values()) == {1}, "Partição regional sem sobreposição")
    foco = sinteticos_em_comum(pd.concat(arquivos_sint, ignore_index=True))
    pares = ler(run, "rede/sinteticos_coorte_comum")
    for linha in pares.itertuples():
        g = foco.loc[foco.configuracao_id.eq(linha.configuracao_id) & foco.escopo.eq(linha.escopo)
                     & foco.periodo.eq(linha.periodo) & foco.limiar.eq(linha.limiar)]
        exigir(len(g) == linha.n_casos_completos and g.alerta_original.sum() == linha.n_originais
               and g.alerta_injetado.sum() == linha.n_injetados, f"Parelhas: {linha}")
    return pre, res


def validar_documentos(saida, pre, res):
    d = Document(saida / (RELATORIO + ".docx"))
    h = [p.text for p in d.paragraphs if p.style.name == "Heading 1"]
    exigir(h == list(SECOES) and len(d.inline_shapes) == 6, "Seções do DOCX e seis gráficos")
    textos = [p.text for p in d.paragraphs if p.text.strip()]
    textos += [c.text for t in d.tables for r in t.rows for c in r.cells if c.text.strip()]
    with pymupdf.open(saida / (RELATORIO + ".pdf")) as pdf:
        exigir(sum(len(p.get_images()) for p in pdf) == 6, "Imagens no PDF")
        pdf_txt = compactar(" ".join(
            l for p in pdf for l in p.get_text().splitlines()
            if l != "Cloud Telescope Dataset 3 · Inteligência Artificial I" and not re.fullmatch(r"\d+\s+/\s+\d+", l)
        ))
        for trecho in textos:
            exigir(compactar(trecho) in pdf_txt, f"Conteúdo do DOCX no PDF: {trecho[:80]}")
        pags = len(pdf)
    deck = Presentation(saida / SLIDES)
    exigir(len(deck.slides) == 9 and all(s.has_notes_slide for s in deck.slides), "Nove slides e notas de fala")
    slide_txt = "\n".join(form.text for slide in deck.slides for form in slide.shapes if form.has_text_frame)
    exigir(pre["piloto"] in slide_txt and "26" in slide_txt and
           res["piloto"]["decisao"]["classificacao"] in slide_txt, "Resultados no PPTX")
    for slide in deck.slides:
        exigir(all(min(f.left, f.top) >= 0 and f.left + f.width <= deck.slide_width + 10
                   and f.top + f.height <= deck.slide_height + 10 for f in slide.shapes), "Composição do slide")
    with ZipFile(saida / PACOTE) as arquivo:
        exigir(arquivo.testzip() is None, "CRC do pacote")
        manifestado = json.loads(arquivo.read("manifesto_pacote.json"))["arquivos"]
        for nome, esperado in manifestado.items():
            b = arquivo.read(nome)
            exigir(sha256(b).hexdigest() == esperado["sha256"] and len(b) == esperado["bytes"], nome)
    return {"secoes": len(h), "imagens": 6, "paginas_pdf": pags, "slides": 9, "arquivos_zip": len(manifestado)}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--run", type=Path, default=RAIZ / "outputs/validacao_if/v01")
    p.add_argument("--saida", type=Path, default=DESTINO)
    a = p.parse_args()
    pre, res = validar_resultados(a.run)
    info = {
        "status": "verificada",
        "regioes": res["rede"]["n_regioes"],
        "resultado_piloto": res["piloto"]["decisao"],
        "documentos": validar_documentos(a.saida, pre, res),
        "sha256_entrega": {f: assinatura(a.saida / f) for f in
                           (RELATORIO+".docx", RELATORIO+".pdf", SLIDES, PACOTE)},
    }
    (a.saida / "verificacao.json").write_text(json.dumps(info, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    caminho_run = Path(relpath(a.run, a.saida)).as_posix()
    indice = (
        "# Cloud Telescope Dataset 3 · validação IF v01\n\n"
        "Inteligência Artificial I · Murilo Francio\n\n"
        f"- [Relatório acadêmico editável]({RELATORIO}.docx) e [PDF]({RELATORIO}.pdf).\n"
        f"- [Apresentação de nove slides]({SLIDES}).\n"
        f"- [Pacote de reprodução]({PACOTE}) e [verificação dos artefatos](verificacao.json).\n"
        f"- [Relatório do piloto](<{caminho_run}/relatorio_piloto.md>).\n"
        f"- [Relatório de replicação](<{caminho_run}/relatorio_replicacao.md>).\n"
        f"- [Comparativo por região](<{caminho_run}/rede/comparacao_regioes.csv>).\n\n"
        f"O piloto em {pre['piloto']} foi classificado como {res['piloto']['decisao']['classificacao'].lower()}. "
        f"Foi executado o mesmo procedimento nas {res['rede']['n_regioes']} regiões. "
        "A avaliação de fevereiro é retrospectiva e os exemplos naturais seguem sem revisão independente.\n"
    )
    (a.saida / "LEIA-ME.md").write_text(indice, encoding="utf-8")
    print(json.dumps(info, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()

