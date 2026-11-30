from pathlib import Path

import pandas as pd

from cloud_telescope.evidencias.catalogo import ARQUIVOS_BASE, ler_csv, montar_catalogo


RAIZ = Path(__file__).resolve().parents[2]


def test_snapshot_amplia_metadados_preservando_v02_e_sem_inventar_datas():
    base = {n:ler_csv(RAIZ/'dados_externos/dataset_b_v02',n) for n in ARQUIVOS_BASE}
    kev = pd.DataFrame([
        ('CVE-2023-22515','2023-11-01','principal','Fornecedor','Produto A','https://example.org/kev'),
        ('CVE-2024-99999','2024-02-02','principal','Fornecedor','Produto B','https://example.org/kev'),
    ],columns=['cve_id','data_inclusao_kev','periodo_documental','fornecedor','produto','fonte_url'])
    biblio = pd.DataFrame([{'cve_id':'CVE-2024-99999','cve_publicado_utc':'2024-02-01T12:00:00Z',
                            'cna_data_publica_utc':'2024-01-31','url':'https://example.org/cve','status':'publicado'}])
    d = montar_catalogo(base,kev,{'publicacao_snapshot_utc':'2026-11-18T19:00:00Z'},bibliografia=biblio)
    pd.testing.assert_frame_equal(d['eventos'].iloc[:len(base['eventos'])],base['eventos'])
    assert len(d['eventos'])==len(base['eventos'])+1
    e=d['eventos'].iloc[-1]
    assert e.evento_id=='KEV-CVE-2024-99999'
    assert e.data_referencia=='2024-02-02'
    assert e.tipo_data_referencia=='admissao_catalogo_kev'
    assert not e.data_ocorrencia and not e.data_divulgacao and not e.data_disponibilidade_publica
    marcos=d['marcos_documentais'].set_index('cve_id')
    assert marcos.loc['CVE-2023-22515','evento_id']=='CVE-2023-22515'
    assert marcos.loc['CVE-2024-99999','cve_publicado_utc']=='2024-02-01T12:00:00Z'
    assert marcos.inicio_exploracao_utc.eq('').all()
    assert len(d['eventos_indicadores'].loc[d['eventos_indicadores'].tipo_indicador.eq('porta_servico')])==2


def test_aviso_com_duas_cves_preserva_dois_marcos_e_um_vinculo_de_fonte():
    base = {n:ler_csv(RAIZ/'dados_externos/dataset_b_v02',n) for n in ARQUIVOS_BASE}
    ids = ['CVE-2023-46805','CVE-2024-21887']
    kev = pd.DataFrame({'cve_id':ids,'data_inclusao_kev':'2024-01-11','periodo_documental':'principal',
                         'fornecedor':'X','produto':'Y','fonte_url':'https://example.org/kev'})
    d = montar_catalogo(base,kev,{'publicacao_snapshot_utc':'2026-11-18T19:00:00Z'})
    assert len(d['eventos'])==len(base['eventos'])
    assert len(d['marcos_documentais'])==2
    assert d['marcos_documentais'].evento_id.nunique()==1
    assert d['eventos_fontes'].papel.eq('admissao_catalogo_kev').sum()==1
