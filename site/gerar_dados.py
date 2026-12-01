"""Projeta os resultados congelados para abertura local do site, via file:."""

import argparse
import csv
import json
from hashlib import sha256
from io import StringIO
from pathlib import Path


SITE = Path(__file__).resolve().parent
OUTPUTS = SITE.parent
FECHAMENTO = OUTPUTS / "fechamento_ia_2026_2"
V03 = OUTPUTS / "investigacao_if_v03"
ARQUIVO_SITE = SITE / "dados.js"
CASOS_EXIBIDOS = ("V01", "V02", "V09")
SEMENTES = ("42", "711", "2027")


def conferir(path, digest):
    bruto = path.read_bytes()
    if sha256(bruto).hexdigest() != digest:
        raise ValueError(f"SHA-256 divergente: {path.relative_to(OUTPUTS.parent)}")
    return bruto


def relativo(pasta, arquivo):
    return f"../{pasta.name}/{arquivo}"


def converter(valor):
    if valor == "":
        return None
    if valor in ("True", "False"):
        return valor == "True"
    try:
        return int(valor)
    except ValueError:
        return float(valor)


def ler_csv(bruto, texto=()):
    return [
        {campo: (valor or None) if campo in texto else converter(valor)
         for campo, valor in linha.items()}
        for linha in csv.DictReader(StringIO(bruto.decode("utf-8"), newline=""))
    ]


def regioes_fevereiro(ler_v03, trafego, estabilidade):
    perfil = ler_csv(ler_v03("regional/comparativo_regional.csv"), (
        "regiao", "periodo", "primeiro_dia_grade_utc", "ultimo_dia_grade_utc",
        "primeira_captura_utc", "ultima_captura_utc",
    ))
    sementes = ler_csv(ler_v03("estabilidade/resumo_regional.csv"), ("regiao", "periodo", "escopo"))
    contagens = {r["regiao"]: r for r in sementes if r["periodo"] == "retrospectivo"}
    regioes = sorted((r for r in perfil if r["periodo"] == "retrospectivo"), key=lambda r: r["regiao"])
    if len(regioes) != len(contagens) or len(regioes) != trafego["regioes"]:
        raise ValueError("A cobertura regional diverge entre as fontes congeladas.")

    for linha in regioes:
        linha.update({f"n_alertas_s{s}": contagens[linha["regiao"]][f"n_alertas_s{s}"] for s in SEMENTES})
    esperados = trafego["periodos"]["retrospectivo"]
    por_regiao = {r["regiao"]: r["n_alertas"] for r in regioes}
    if (por_regiao != trafego["alertas_fev_por_regiao"]
            or sum(r["n_decisoes"] for r in regioes) != esperados["decisoes"]
            or sum(r["n_alertas"] for r in regioes) != esperados["alertas"]
            or sum(r["n_alertas"] > 0 for r in regioes) != trafego["regioes_com_alertas_fev"]):
        raise ValueError("Os números regionais divergem da auditoria v03.1.")

    for s in SEMENTES:
        chave = f"n_alertas_s{s}"
        if sum(r[chave] for r in regioes) != estabilidade["n_alertas_por_semente"][s]:
            raise ValueError(f"A contagem regional de alertas diverge para a semente {s}.")
    return regioes


def casos_reais(ler_fechamento):
    texto = (
        "regiao", "escopo", "data_utc", "caso_id", "estrato", "caso_referencia", "medida_selecao",
        "valor_selecao", "modelo_id", "reserva_de", "reserva_ate", "fim_treino_utc",
        "ab_modelo_id", "maior_sensibilidade_observada", "grafico", "interpretacao",
    )
    todos = ler_csv(ler_fechamento("casos/casos.csv"), texto)
    sensibilidade = ler_csv(ler_fechamento("casos/sensibilidade_resumo.csv"), ("caso_id", "familia_substituida"))
    atributos = ler_csv(ler_fechamento("casos/atributos.csv"), ("caso_id", "atributo", "estado_vs_iqr"))
    contexto = ler_csv(ler_fechamento("casos/contexto.csv"), ("caso_id", "regiao", "escopo", "data_utc", "cobertura"))
    serie_campos = (
        "data_utc", "deslocamento_dias", "cobertura", "taxa_por_sensor", "mediana_taxa_15",
        "log_taxa", "delta_log_dia", "dispersao_log_7", "desvio_log15",
        "prop_tcp", "prop_udp", "prop_icmp", "hhi_tcp", "hhi_udp",
    )
    selecionados = [r for r in todos if r["caso_id"] in CASOS_EXIBIDOS]
    if {r["caso_id"] for r in selecionados} != set(CASOS_EXIBIDOS) or len(selecionados) != len(CASOS_EXIBIDOS):
        raise ValueError("As fichas v03.1 precisam conter os três casos exibidos uma única vez.")

    for caso in selecionados:
        png = f"casos/{caso['grafico']}"
        ler_fechamento(png)
        caso["grafico"] = relativo(FECHAMENTO, png)
        caso["sensibilidade"] = [r for r in sensibilidade if r["caso_id"] == caso["caso_id"]]
        caso["atributos"] = [r for r in atributos if r["caso_id"] == caso["caso_id"]]
        pontos = sorted((r for r in contexto if r["caso_id"] == caso["caso_id"]), key=lambda r: r["deslocamento_dias"])
        atuais = [r for r in pontos if r["deslocamento_dias"] == 0]
        if (len(atuais) != 1 or any(atuais[0][k] != caso[k] for k in ("data_utc", "taxa_por_sensor", "pacotes", "sensores"))):
            raise ValueError(f"O contexto diverge da ficha {caso['caso_id']}.")
        if len({r["atributo"] for r in caso["atributos"]}) != len(caso["atributos"]):
            raise ValueError(f"Atributos duplicados na ficha {caso['caso_id']}.")
        caso["contexto"] = [{k: r[k] for k in serie_campos} for r in pontos]

    return sorted(selecionados, key=lambda r: r["caso_id"])


def projecao():
    fechado = json.loads((FECHAMENTO / "manifesto.json").read_bytes())

    def ler_fechamento(arquivo):
        return conferir(FECHAMENTO / arquivo, fechado["saidas_sha256"][arquivo])

    caminho_v03 = "outputs/investigacao_if_v03/manifesto.json"
    v03 = json.loads(conferir(V03 / "manifesto.json", fechado["fontes_sha256"][caminho_v03]))

    def ler_v03(arquivo):
        return conferir(V03 / arquivo, v03["saidas_sha256"][arquivo])

    auditoria = json.loads(ler_fechamento("auditoria/resultados.json"))
    config = json.loads(ler_fechamento("configuracao_congelada.json"))
    estabilidade = json.loads(ler_v03("estabilidade/resumo.json"))["retrospectivo"]
    trafego = auditoria["trafego_e_denominadores"]
    regioes = regioes_fevereiro(ler_v03, trafego, estabilidade)
    casos = casos_reais(ler_fechamento)
    graficos = {
        "cobertura": "regional/cobertura_integral.png",
        "comparativo": "regional/comparativo_fevereiro.png",
        "estabilidade": "estabilidade/estabilidade_26_regioes.png",
    }
    for arquivo in graficos.values():
        ler_v03(arquivo)

    ler_v03("dashboard/index.html")
    ler_fechamento("RESUMO_TECNICO_ENTREGA.md")
    fontes = [
        ("Resumo técnico v03.1", FECHAMENTO, "RESUMO_TECNICO_ENTREGA.md"),
        ("Manifesto v03.1", FECHAMENTO, "manifesto.json"),
        ("Auditoria dos números", FECHAMENTO, "auditoria/resultados.json"),
        ("Configuração congelada", FECHAMENTO, "configuracao_congelada.json"),
        ("Resultados regionais (CSV)", V03, "regional/comparativo_regional.csv"),
        ("Estabilidade entre sementes", V03, "estabilidade/resumo.json"),
        ("Fichas dos casos (CSV)", FECHAMENTO, "casos/casos.csv"),
        ("Dashboard técnico v03", V03, "dashboard/index.html"),
    ]
    return {
        "trafego_e_denominadores": {k: v for k, v in trafego.items() if k != "fontes_sha256"},
        "comparacoes_publicadas": auditoria["comparacoes_publicadas"],
        "testes_aprovados": auditoria["testes_aprovados"],
        "configuracao": config,
        "regioes": regioes,
        "estabilidade": estabilidade,
        "casos": casos,
        "serie_osaka": casos[0]["contexto"],
        "graficos": {k: relativo(V03, v) for k, v in graficos.items()},
        "fontes": [{"rotulo": nome, "caminho": relativo(pasta, arquivo)} for nome, pasta, arquivo in fontes],
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--verificar", action="store_true", help="Confere a projeção sem gravar arquivos.")
    args = parser.parse_args()
    dados = json.dumps(projecao(), ensure_ascii=False, allow_nan=False, indent=2)
    bruto = f"// Gerado por gerar_dados.py a partir dos resultados congelados.\nwindow.CLOUD_TELESCOPE = {dados};\n".encode("utf-8")
    if args.verificar:
        if ARQUIVO_SITE.read_bytes() != bruto:
            raise SystemExit("dados.js difere da projeção atual. Execute gerar_dados.py para regenerar.")
        print("Fontes e projeção verificadas. dados.js é reproduzível byte a byte.")
    else:
        ARQUIVO_SITE.write_bytes(bruto)
        print(f"{ARQUIVO_SITE.name} gerado com fontes verificadas.")


if __name__ == "__main__":
    main()
