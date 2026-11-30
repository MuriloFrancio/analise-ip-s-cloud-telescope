"""Verifica o recorte e a proveniência documental sem depender da rede."""

from hashlib import sha256
import json
from urllib.error import HTTPError

import pandas as pd
import pytest

from cloud_telescope.evidencias import kev


def _catalogo(*datas):
    return {
        "dateReleased": "2026-11-18T19:17:41.0354Z",
        "count": len(datas),
        "vulnerabilities": [
            {
                "cveID": f"CVE-2024-{i:04d}", "dateAdded": data,
                "product": " Produto ", "vendorProject": "Fornecedor",
                "dueDate": "2024-03-01", "shortDescription": "campo fora da projeção",
            }
            for i, data in enumerate(datas, start=1000)
        ],
    }


def test_recorte_usa_date_added_e_preserva29_fevereiro():
    dados = _catalogo(
        "2024-03-05", "2024-03-04", "2024-02-29", "2024-03-01", "2023-09-30", "2023-10-01",
    )
    tabela = kev._selecionar_admissoes(dados)
    assert tuple(tabela.columns) == kev.COLUNAS_KEV
    assert tabela.data_inclusao_kev.tolist() == ["2023-10-01", "2024-02-29", "2024-03-01", "2024-03-04"]
    assert tabela.periodo_documental.tolist() == ["principal", "principal", "marco_parcial", "marco_parcial"]
    assert tabela.produto.eq("Produto").all()


def test_snapshot_rejeita_duplicidade_mesmo_fora_do_periodo():
    dados = _catalogo("2024-01-01", "2024-03-05")
    dados["vulnerabilities"][1]["cveID"] = dados["vulnerabilities"][0]["cveID"]
    with pytest.raises(ValueError, match="CVE duplicado"):
        kev._selecionar_admissoes(dados)


def test_snapshot_rejeita_dia_inexistente():
    with pytest.raises(ValueError):
        kev._selecionar_admissoes(_catalogo("2023-02-29"))


def test_blob_snapshot_rejeita_mesmo_tamanho_diferente_conteudo(monkeypatch):
    bruto = b"test"
    monkeypatch.setattr(kev, "TAMANHO_KEV", len(bruto))
    monkeypatch.setattr(kev, "BLOB_KEV", kev._sha_git_blob(bruto))
    kev._validar_blob_kev(bruto)
    with pytest.raises(ValueError, match="Integridade"):
        kev._validar_blob_kev(b"tess")


def test_cve_projeta_campos_bibliograficos_e_registra_falhas(monkeypatch):
    ids = ["CVE-2024-12345", "CVE-2024-23456", "CVE-2024-3456"]
    registros = {
        ids[0]: {
            "cveMetadata": {
                "cveId": ids[0], "state": "PUBLISHED", "datePublished": "2024-02-29T23:59:59-03:00",
            },
            "containers": {"cna": {"datePublic": "2024-02-28", "references": ["campo fora da projeção"]}},
        },
        ids[1]: {
            "cveMetadata": {
                "cveId": ids[1], "state": "PUBLISHED", "datePublished": "2024-03-01T10:00:00Z",
            },
            "containers": {"cna": {"datePublic": "data inválida"}},
        },
    }
    respostas = {kev._url_cve(cve): json.dumps(reg).encode("utf-8") for cve, reg in registros.items()}

    def ler(url):
        if url not in respostas:
            raise HTTPError(url, 404, "Not found", None, None)
        return respostas[url]

    monkeypatch.setattr(kev, "_ler_remoto", ler)
    tabela, manifesto = kev.coletar_publicacao_cve(pd.DataFrame({"cve_id": ids[::-1]}))
    assert tuple(tabela.columns) == kev.COLUNAS_CVE
    assert tabela.cve_id.tolist() == ids
    assert tabela.status.tolist() == ["publicado", "publicado_cna_data_invalida", "http_404"]
    assert tabela.cve_publicado_utc.tolist() == ["2024-03-01T02:59:59Z", "2024-03-01T10:00:00Z", ""]
    assert tabela.cna_data_publica_utc.tolist() == ["2024-02-28", "", ""]
    assert tabela.url.iloc[0].endswith(f"/2024/12xxx/{ids[0]}.json")
    assert tabela.sha256_registro.iloc[0] == sha256(respostas[tabela.url.iloc[0]]).hexdigest()
    assert manifesto["n_solicitados"] == 3 and manifesto["n_com_data_publicacao_cve"] == 2

