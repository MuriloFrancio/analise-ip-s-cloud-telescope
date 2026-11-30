"""Testa a separação das âncoras e o pré-requisito da auditoria documental."""

from pathlib import Path
from tempfile import TemporaryDirectory

import pytest

from cloud_telescope.associacoes.qualidade_catalogo import _cronologia_confirmada, _situacao, executar


def test_documento_posterior_compativel_com_ocorrencia_e_nao_com_divulgacao():
    dia = "2024-02-01"
    fontes = {"2024-02-02"}
    assert _cronologia_confirmada(dia, fontes, True, pareamento_exato=False) == "compatibilidade_primaria"
    assert _cronologia_confirmada(dia, fontes, True, pareamento_exato=True) == "sem_compatibilidade_primaria"
    assert _cronologia_confirmada(dia, {dia}, True, pareamento_exato=True) == "compatibilidade_primaria"
    assert _cronologia_confirmada(dia, {dia}, False, pareamento_exato=True) == "cronologia_para_revisao"
    assert _cronologia_confirmada(None, {dia}, True, pareamento_exato=True) == "sem_data"


def test_cobertura_tem_limites_inclusivos_e_mantem_ausencia():
    inicio, fim = "2023-12-01", "2024-02-29"
    assert [_situacao(dia, inicio, fim) for dia in (
        "2023-11-30", inicio, fim, "2024-03-01", None,
    )] == ["antes", "durante", "durante", "depois", "sem_data"]


def test_sem_relatorio_fase33_nao_publica_etapa():
    with TemporaryDirectory() as temporario:
        raiz = Path(temporario)
        saida = raiz / "fase_34"
        with pytest.raises(ValueError, match="Conclua a Fase 3.3"):
            executar(raiz, raiz / "config.json", raiz / "fase_33.md", saida)
        assert not saida.exists()
