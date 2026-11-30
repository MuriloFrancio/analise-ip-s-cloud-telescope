import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from experimento06_catalogo import auditar_catalogo


@pytest.fixture
def pasta_temporaria():
    with TemporaryDirectory() as caminho:
        yield Path(caminho)


def criar_catalogo(pasta):
    tabelas = {}
    tabelas['eventos'] = pd.DataFrame([
        ('A', 'vulnerabilidade', 'divulgacao', '2024-01-31', '2024-02-30', '2024-01-31', '2024-01-31', '', '', 'Produto A', 'CVE-2024-1111'),
        ('B', 'incidente_cibernetico', 'ocorrencia', '2024-02-01', '2024-02-01', '', '', 'regional', 'BR', 'Entidade B', ''),
        ('C', 'operacao_policial', 'anuncio_operacao', '2024-02-03', '', '', '', '', '', '', ''),
    ], columns=['evento_id', 'categoria', 'tipo_data_referencia', 'data_referencia', 'data_ocorrencia',
                'data_divulgacao', 'data_disponibilidade_publica', 'escopo_contexto', 'pais_contexto', 'alvo_ou_produto', 'cve_principal'])
    tabelas['fontes'] = pd.DataFrame([
        ('F1', 'comunicado do fabricante', '2024-02-02', 'https://example.org/1'),
        ('F2', 'secundaria', '2024-01-31', 'https://example.org/2'),
        ('F3', 'primaria_documentacao', '', 'https://example.org/3'),
    ], columns=['fonte_id', 'tipo_fonte', 'data_publicacao_fonte', 'url'])
    tabelas['eventos_fontes'] = pd.DataFrame([
        ('A', 'F1', 'confirmacao_do_evento'), ('A', 'F2', 'confirmacao_do_evento'),
        ('B', 'F2', 'confirmacao_do_evento'),
    ], columns=['evento_id', 'fonte_id', 'papel'])
    tabelas['eventos_indicadores'] = pd.DataFrame([
        ('I1', 'A', 'porta_servico', 'Porta A', 'TCP', '8080', 'F3'),
        ('I2', 'B', 'protocolo_aplicacao', 'HTTP/2', '', '', 'F2'),
        ('I3', 'B', 'porta_servico', 'Porta B', 'TCP', '65536', 'F2'),
    ], columns=['indicador_id', 'evento_id', 'tipo_indicador', 'valor', 'protocolo', 'porta', 'fonte_id'])
    for nome, tabela in tabelas.items():
        tabela.to_csv(pasta / f'{nome}.csv', index=False, encoding='utf-8-sig')
    return tabelas


def test_cobertura_mensal_zeros_e_documentos_nao_sao_eventos(pasta_temporaria):
    criar_catalogo(pasta_temporaria)
    tabelas, meta = auditar_catalogo(pasta_temporaria, pd.Timestamp('2024-01-31'), pd.Timestamp('2024-02-02'))
    assert meta['n_eventos'] == 3 and meta['n_eventos_referencia_no_periodo'] == 2
    assert meta['n_datas_referencia_distintas_no_periodo'] == 2
    meses = tabelas['catalogo_por_mes_categoria'].groupby('mes_referencia')
    assert meses.n_dias_no_recorte.first().to_dict() == {'2024-01': 1, '2024-02': 2}
    assert meses.n_eventos.sum().to_dict() == {'2024-01': 1, '2024-02': 1}
    assert (meses.n_eventos.min() == 0).all()
    fontes = tabelas['catalogo_fontes_por_mes_tipo'].query('mes_referencia == "2024-01" and categoria == "vulnerabilidade"')
    assert fontes.n_eventos.eq(1).all()
    assert fontes.n_vinculos.sum() == 2
    assert tabelas['catalogo_grade_expansao'].estado.eq('quadro_planejado_ainda_sem_snapshot').all()


def test_qualidade_separa_data_invalida_ausente_e_documento_posterior(pasta_temporaria):
    criar_catalogo(pasta_temporaria)
    tabelas, meta = auditar_catalogo(pasta_temporaria, pd.Timestamp('2024-01-31'), pd.Timestamp('2024-02-02'))
    qualidade = tabelas['catalogo_qualidade_evento'].set_index('evento_id')
    assert qualidade.loc['A', 'data_ocorrencia_estado'] == 'invalida'
    assert qualidade.loc['C', 'data_ocorrencia_estado'] == 'ausente'
    assert qualidade.loc['A', 'dias_fonte_primaria_menos_disponibilidade'] == 2
    assert qualidade.loc['A', 'fonte_primaria_posterior_publica']
    assert qualidade.loc['A', 'tem_porta_documentada']
    assert not qualidade.loc['A', 'tem_porta_com_fonte_datada']
    assert qualidade.loc['B', 'tem_protocolo_aplicacao']
    assert not qualidade.loc['B', 'tem_porta_documentada']
    assert meta['n_eventos_com_contexto_preditivo_datado'] == 1
    portas = tabelas['catalogo_qualidade_resumo'].query('tabela == "indicadores" and campo == "porta"').iloc[0]
    assert (portas.n_registros, portas.n_validos_ou_presentes, portas.n_ausentes, portas.n_invalidos) == (3, 1, 1, 1)


def test_vinculo_orfao_rejeitado(pasta_temporaria):
    tabelas = criar_catalogo(pasta_temporaria)
    vinculos = tabelas['eventos_fontes'].copy()
    vinculos.loc[0, 'fonte_id'] = 'fonte-ausente'
    vinculos.to_csv(pasta_temporaria / 'eventos_fontes.csv', index=False, encoding='utf-8-sig')
    with pytest.raises(ValueError, match='sem evento/fonte'):
        auditar_catalogo(pasta_temporaria, pd.Timestamp('2024-01-31'), pd.Timestamp('2024-02-02'))


def test_piloto_aberto_cobre_so_o_recorte_e_reconcilia_entidades(pasta_temporaria):
    pasta = pasta_temporaria / 'dados_externos' / 'dataset_b_v02'
    pasta.mkdir(parents=True)
    criar_catalogo(pasta)
    snapshot = {
        'inicio_quadro_utc': '2024-01-31', 'fim_quadro_utc': '2024-02-02',
        'n_registros_ledger': 2, 'n_registros_snapshot_fonte': 30,
        'registros': [
            {'cve_id': 'CVE-2024-1111', 'date_added': '2024-02-01'},
            {'cve_id': 'CVE-2024-2222', 'date_added': '2024-02-02'},
        ],
    }
    (pasta.parent / 'piloto_expansao_kev.json').write_text(json.dumps(snapshot), encoding='utf-8')
    tabelas, meta = auditar_catalogo(pasta_temporaria, pd.Timestamp('2023-12-31'), pd.Timestamp('2024-02-02'))
    piloto = tabelas['catalogo_piloto_kev_registros'].set_index('cve_id')
    assert piloto.loc['CVE-2024-1111', 'cve_referenciada_na_v02']
    assert not piloto.loc['CVE-2024-1111', 'cve_como_id_v02']
    assert piloto.loc['CVE-2024-1111', 'data_inclusao_kev'] == pd.Timestamp('2024-02-01')
    meses = tabelas['catalogo_piloto_kev_por_mes'].set_index('mes_inclusao')
    assert pd.isna(meses.loc['2023-12', 'n_cves_kev'])
    assert meses.loc['2024-01', 'n_cves_kev'] == 0
    assert meses.loc['2024-02', 'n_cves_kev'] == 2
    assert meta['n_eventos'] == 3
    assert meta['piloto_kev']['n_cves_referenciadas_na_v02'] == 1
    assert not meta['piloto_kev']['periodo_solicitado_inteiro_no_quadro']
