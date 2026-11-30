"""Compare o dashboard v03 às fontes e verifique a interface local no Edge."""
from __future__ import annotations

import argparse
import html
import json
import math
import os
import re
import shutil
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory

import pandas as pd

from cloud_telescope.deteccao.treinar import assinatura
from experiments.investigacao_if_v03.dados import PRINCIPAL, RAIZ, carregar


PAINEL = RAIZ / "outputs/investigacao_if_v03/dashboard"
RESULTADO = RAIZ / "outputs/fechamento_ia_2026_2/verificacao_dashboard.json"
SCRIPT = Path(__file__).with_name("auditoria_dashboard.js")
PERIODOS = {
    "historico": ("2023-10-01", "2023-11-30", 61),
    "desenvolvimento": ("2023-12-01", "2024-01-31", 62),
    "retrospectivo": ("2024-02-01", "2024-02-29", 29),
    "marco_parcial": ("2024-03-01", "2024-03-04", 4),
    "integral": ("2023-10-01", "2024-03-04", 156),
}
KEYS = ("regiao", "escopo", "data_utc")


def exigir(condicao: bool, mensagem: str) -> None:
    if not condicao:
        raise ValueError(mensagem)


def carregar_payload(pasta: Path) -> dict:
    dados_js = (pasta / "dados.js").read_text(encoding="utf-8").strip()
    exigir(dados_js.startswith("window.CT = ") and dados_js.endswith(";"), "Dados do painel ilegíveis.")
    return json.loads(dados_js.removeprefix("window.CT = ").removesuffix(";"))


def escalar(x):
    if pd.isna(x):
        return None
    return x.item() if hasattr(x, "item") else x


def conferir_valor(a, b, rotulo: str) -> None:
    b = escalar(b)
    if a is None or b is None or isinstance(a, bool) or isinstance(b, bool):
        igual = a is b
    elif isinstance(a, (float, int)) and isinstance(b, (float, int)):
        igual = math.isclose(a, b, rel_tol=2e-13, abs_tol=2e-14)
    else:
        igual = a == b
    exigir(igual, f"{rotulo}: painel={a!r}, fonte={b!r}.")


def conferir_tabela(payload: dict, quadro: pd.DataFrame, chaves: list[str]) -> int:
    colunas = payload["colunas"]
    grupos = payload["grupos"]
    grupos_fonte = quadro.groupby(chaves, sort=True)
    exigir(len(colunas) == len(set(colunas)), "Colunas duplicadas no payload.")
    exigir(set(grupos) == {"|".join(k) for k in grupos_fonte.groups}, "Chaves do painel divergiram da fonte.")
    n = 0
    for ch, g in grupos_fonte:
        chave = "|".join(ch)
        publicado = grupos[chave]
        fonte = g.sort_values("data_utc")[colunas]
        exigir(len(publicado) == len(fonte), f"Número de dias divergente em {chave}.")
        for linha, valores in zip(publicado, fonte.itertuples(index=False, name=None), strict=True):
            for col, atual, esperado in zip(colunas, linha, valores, strict=True):
                conferir_valor(atual, esperado, f"{chave}/{linha[0]}/{col}")
            n += 1
    return n


def fonte_candidata() -> pd.DataFrame:
    caminho = RAIZ / "outputs/investigacao_if_v02/candidato/pontuacoes_testes_sementes.csv"
    bruto = pd.read_csv(caminho, low_memory=False, float_precision="round_trip")
    s = bruto.loc[bruto.semente.eq(42) & bruto.escopo.eq("TOTAL")].copy()
    exigir(len(s) == 2366 and not s.duplicated(list(KEYS)).any(), "Grade assinada do candidato fora da definição.")
    return s


def fixture_browser(series: pd.DataFrame, decisoes: pd.DataFrame, fontes: pd.DataFrame) -> dict:
    matriz = series.loc[series.escopo.eq("TOTAL")].merge(
        fontes, how="left", on=list(KEYS), validate="one_to_one", indicator="avaliacao"
    ).sort_values(["regiao", "data_utc"])
    alertas = matriz.loc[matriz.periodo_historico.eq("retrospectivo") & matriz.alerta.eq(True)]
    exigir(len(alertas) == 35 and alertas.regiao.nunique() == 12, "Denominador retrospectivo inesperado.")
    escore = decisoes.loc[decisoes.configuracao_id.eq(PRINCIPAL)].set_index(list(KEYS))
    comparador = decisoes.loc[decisoes.configuracao_id.eq("historico_ab")].set_index(list(KEYS))
    for row in fontes.itertuples(index=False):
        k = (row.regiao, row.escopo, row.data_utc)
        ref = escore.loc[k]
        for c in ("cauda", "n_reserva", "corte_estrito", "escore_anomalia", "alerta", "modelo_id", "periodo", "estado_decisao"):
            conferir_valor(escalar(ref[c]), getattr(row, c), f"candidato/{k}/{c}")
    medidas = (
        "pacotes", "sensores", "taxa_por_sensor", "mediana_taxa_15", "prop_tcp", "prop_udp", "prop_icmp",
        "hhi_tcp", "hhi_udp", "delta_log_dia", "dispersao_log_7", "desvio_relativo_taxa",
        "escore_anomalia", "corte_estrito", "n_reserva", "cauda",
    )

    def caso(r: pd.Series, esperado: str) -> dict:
        k = (r.regiao, r.escopo, r.data_utc)
        metadados = escore.loc[k] if k in escore.index else {}
        ab = comparador.loc[k] if k in comparador.index else {}
        return {
            "regiao": r.regiao,
            "dia": r.data_utc,
            "periodo": r.periodo_historico,
            "estado": esperado,
            "medidas": {c: escalar(r[c]) for c in medidas},
            "modelo_id": escalar(r.modelo_id),
            "referencia": {c: escalar(metadados.get(c)) for c in (
                "atributos_modelo", "fim_treino_utc", "inicio_reserva_utc", "fim_reserva_utc",
            )},
            "ab": {c: escalar(ab.get(c)) for c in ("alerta", "cauda", "estado_decisao")},
        }

    estados = {
        "Sem captura": matriz.cobertura.eq("sem_registro"),
        "Reserva insuficiente": matriz.cobertura.eq("observada") & matriz.estado_decisao.eq("apoio_insuficiente"),
        "Sem escore": matriz.cobertura.eq("observada") & matriz.estado_decisao.eq("sem_escore"),
        "Fora da avaliação": matriz.cobertura.eq("observada") & matriz.avaliacao.eq("left_only"),
        "Sem alerta": matriz.cobertura.eq("observada") & matriz.alerta.eq(False),
    }
    periods = {}
    for p, (inicio, fim, n) in PERIODOS.items():
        g = matriz.loc[matriz.data_utc.between(inicio, fim)]
        coorte = g if p == "integral" else matriz.loc[matriz.periodo_historico.eq(p)]
        exigir(coorte.index.equals(g.index), f"Datas classificadas no período errado: {p}.")
        med = {}
        for reg, t in coorte.groupby("regiao"):
            exigir(len(t) == n and t.data_utc.tolist() == pd.date_range(inicio, fim).strftime("%Y-%m-%d").tolist(),
                   f"Calendário incompleto {reg}/{p}.")
            med[reg] = {
                "dias": len(t),
                "capturas": int(t.cobertura.eq("observada").sum()),
                "escores": int(t.escore_anomalia.notna().sum()),
                "disponiveis": int(t.alerta.notna().sum()),
                "alertas": int(t.alerta.eq(True).sum()),
                "indisponiveis": int(t.avaliacao.eq("both").sum() - t.alerta.notna().sum()),
            }
        periods[p] = med
    return {
        "principal": PRINCIPAL,
        "periodos": periods,
        "alertas": [caso(r, "Alerta P5") for _, r in alertas.iterrows()],
        "estados": [caso(matriz.loc[cond].iloc[0], nome) for nome, cond in estados.items()],
    }


def verificar_edge(pasta: Path, fixture: dict) -> dict:
    edge = Path(os.environ.get("ProgramFiles(x86)", "C:/Program Files (x86)")) / "Microsoft/Edge/Application/msedge.exe"
    exigir(edge.is_file(), "Microsoft Edge local indisponível.")
    with TemporaryDirectory(prefix="ct_v031_painel_", ignore_cleanup_errors=True) as tmp:
        raiz = Path(tmp)
        copia = raiz / "dashboard"
        shutil.copytree(pasta, copia)
        html_original = (copia / "index.html").read_text(encoding="utf-8")
        exigir(html_original.count("</body>") == 1, "Não foi possível acoplar o teste ao HTML local.")
        complemento = (
            '<output id="auditoria-v031" hidden></output>\n'
            '<script src="fixture_v031.js"></script><script src="auditoria_dashboard.js"></script>\n'
        )
        (copia / "index.html").write_text(html_original.replace("</body>", complemento + "</body>"), encoding="utf-8")
        script_fixture = "window.CT_AUDITORIA = " + json.dumps(fixture, ensure_ascii=False, allow_nan=False) + ";"
        (copia / "fixture_v031.js").write_text(script_fixture, encoding="utf-8")
        shutil.copyfile(SCRIPT, copia / SCRIPT.name)
        try:
            processo = subprocess.run(
                [str(edge), "--headless=new", "--no-first-run", "--disable-gpu", "--disable-background-networking",
                 f"--user-data-dir={raiz / 'perfil'}", "--dump-dom", "--virtual-time-budget=40000",
                 (copia / "index.html").as_uri()],
                capture_output=True, timeout=65, encoding="utf-8", errors="replace",
            )
        except subprocess.TimeoutExpired as e:
            raise RuntimeError("A checagem local do Edge excedeu 65 segundos.") from e
        saida = re.search(r'<output id="auditoria-v031"[^>]*>(.*?)</output>', processo.stdout, flags=re.S)
        exigir(processo.returncode == 0 and saida is not None and bool(saida[1].strip()),
               f"O Edge não devolveu o resultado da auditoria. {processo.stderr[-500:]}")
        prova = json.loads(html.unescape(saida[1]))
        exigir(prova["status"] == "aprovada", f"Falha no dashboard no Edge: {prova}.")
        return {"motor": "Microsoft Edge headless", "protocolo": "file:", **prova}


def executar(destino: Path) -> dict:
    manifesto_path = PAINEL / "manifesto.json"
    manifesto = json.loads(manifesto_path.read_text(encoding="utf-8"))
    for relativo, esperado in manifesto["fontes_sha256"].items():
        exigir(assinatura(RAIZ / relativo) == esperado, f"Fonte do painel divergente: {relativo}.")
    for relativo, esperado in manifesto["saidas_sha256"].items():
        exigir(assinatura(PAINEL / relativo) == esperado, f"Arquivo publicado do painel divergente: {relativo}.")
    exigir(not any("/casos/" in rel.replace("\\", "/") for rel in manifesto["fontes_sha256"]),
           "O painel declarou uma dependência das fichas.")
    payload = carregar_payload(PAINEL)
    exigir(payload["principal"] == PRINCIPAL, "Candidato incorreto no painel.")
    fonte = carregar()
    n_trafego = conferir_tabela(payload["series"], fonte.series, ["regiao", "escopo"])
    n_decisoes = conferir_tabela(payload["scores"], fonte.decisoes, ["regiao", "escopo", "configuracao_id"])
    exigir(n_trafego == manifesto["n_linhas_trafego"] and n_decisoes == manifesto["n_linhas_decisoes"],
           "Quantidades de registros divergem do manifesto.")
    regional = RAIZ / "outputs/investigacao_if_v03/regional/alertas_caracterizados.csv"
    a = pd.read_csv(regional, usecols=["regiao", "escopo", "data_utc", "categorias"])
    exigir(a.escopo.eq("TOTAL").all() and not a.duplicated(["regiao", "data_utc"]).any(), "Chaves de caracterização inválidas.")
    exigir(payload["caracterizacao"] == dict(zip(a.regiao + "|" + a.data_utc, a.categorias.fillna(""), strict=True)),
           "Caracterizações publicadas divergem da fonte regional.")
    fixture = fixture_browser(fonte.series, fonte.decisoes, fonte_candidata())
    prova = verificar_edge(PAINEL, fixture)
    dados = {
        "status": "aprovada",
        "dashboard": PAINEL.relative_to(RAIZ).as_posix(),
        "manifesto_dashboard_sha256": assinatura(manifesto_path),
        "verificador_sha256": assinatura(Path(__file__)),
        "script_edge_sha256": assinatura(SCRIPT),
        "fontes_sha256": manifesto["fontes_sha256"],
        "saidas_sha256": manifesto["saidas_sha256"],
        "trafego_linhas_conferidas": n_trafego,
        "decisoes_linhas_conferidas": n_decisoes,
        "caracterizacoes_regionais_conferidas": len(a),
        "depende_dos_csvs_de_casos": False,
        "checagem_estado_das_fontes": "Os CSVs corrigidos de fichas são independentes dos dados consumidos pelo painel.",
        "navegador": prova,
    }
    destino.parent.mkdir(parents=True, exist_ok=True)
    destino.write_text(json.dumps(dados, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return dados


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--saida", type=Path, default=RESULTADO)
    args = parser.parse_args()
    destino = args.saida.resolve()
    if not destino.is_relative_to(RESULTADO.parent) or destino.suffix.casefold() != ".json":
        parser.error("A saída deve ser um JSON em outputs/fechamento_ia_2026_2.")
    resultado = executar(destino)
    print(json.dumps(resultado["navegador"], ensure_ascii=False))
    print(destino)


if __name__ == "__main__":
    main()

