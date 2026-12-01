"""Cria uma pasta portátil, preservando os caminhos relativos do site."""

import argparse
from html.parser import HTMLParser
import json
from pathlib import Path
import re
from shutil import copy2
from urllib.parse import unquote, urlsplit

from gerar_dados import SITE, V03, conferir, projecao


RAIZ = SITE.parents[1]


class Links(HTMLParser):
    def __init__(self):
        super().__init__()
        self.caminhos = []

    def handle_starttag(self, tag, attrs):
        self.caminhos.extend(v for k, v in attrs if k in {"href", "src"} and v)


def resolver(arquivo, caminho):
    url = urlsplit(caminho)
    if url.scheme or url.netloc or not url.path:
        return None
    local = (arquivo.parent / unquote(url.path)).resolve()
    if not local.is_relative_to(RAIZ) or not local.is_file():
        raise ValueError(f"Recurso relativo inválido em {arquivo.name}: {caminho}")
    return local


def arquivos_da_copia():
    dados = projecao()
    html = SITE / "index.html"
    leitor = Links()
    leitor.feed(html.read_text(encoding="utf-8"))
    caminhos = [
        *leitor.caminhos,
        *dados["graficos"].values(),
        *(c["grafico"] for c in dados["casos"]),
        *(f["caminho"] for f in dados["fontes"]),
    ]
    arquivos = {p for caminho in caminhos if (p := resolver(html, caminho))}
    arquivos.update(p for p in SITE.iterdir() if p.is_file() and p.suffix in {".js", ".css", ".py", ".md", ".html"})

    # As instruções e o resumo técnico também são navegáveis na cópia.
    for markdown in tuple(p for p in arquivos if p.suffix == ".md"):
        for caminho in re.findall(r"\]\(([^)]+)\)", markdown.read_text(encoding="utf-8")):
            if (local := resolver(markdown, caminho)):
                arquivos.add(local)

    painel = V03 / "dashboard"
    manifesto_painel = painel / "manifesto.json"
    arquivos.add(manifesto_painel)
    for nome, assinatura in json.loads(manifesto_painel.read_bytes())["saidas_sha256"].items():
        recurso = painel / nome
        conferir(recurso, assinatura)
        arquivos.add(recurso)
    arquivos.add(V03 / "manifesto.json")
    return sorted(arquivos)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("destino", type=Path, help="Caminho de uma pasta nova para a cópia.")
    destino = parser.parse_args().destino.resolve()
    if destino.exists() or destino.is_relative_to(SITE):
        parser.error("Escolha uma pasta nova fora da pasta do site.")
    arquivos = arquivos_da_copia()
    destino.mkdir(parents=True)
    for origem in arquivos:
        copia = destino / origem.relative_to(RAIZ)
        copia.parent.mkdir(parents=True, exist_ok=True)
        copy2(origem, copia)
    print(f"Copiados {len(arquivos)} arquivos. Abra {destino / (SITE / 'index.html').relative_to(RAIZ)}")


if __name__ == "__main__":
    main()
