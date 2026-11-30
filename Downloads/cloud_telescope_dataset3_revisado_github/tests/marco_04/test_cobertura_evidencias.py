import hashlib
from pathlib import Path
from tempfile import TemporaryDirectory

import pandas as pd
import pytest

from cloud_telescope.evidencias.cobertura import (
    PERIODOS, _diagnosticar, _series_periodo, _servicos_declarados, diagnosticar_servicos,
)


def _eventos(linhas):
    return pd.DataFrame(linhas, columns=['evento_id','referencia_utc','servicos_documentados'])


def _series():
    return pd.DataFrame(
        (regiao, d, e, 'sem_registro' if d == '2024-02-16' and regiao == 'us-east-1' else 'observada', estado)
        for regiao in ('sa-east-1','us-east-1') for d in pd.date_range('2024-02-12','2024-03-04').strftime('%Y-%m-%d')
        for e in ('TCP/80','TCP/443')
        for estado in [('ausente' if d == '2024-02-16' and regiao == 'us-east-1' else
                        'observado_positivo' if regiao == 'sa-east-1' and d == '2024-02-17' and e == 'TCP/80' else 'observado_zero')]
    ).set_axis(['regiao','data_utc','escopo','cobertura','estado_trafego'], axis=1)


def test_servicos_exigem_escopo_explicito_e_deduplicam_evento_versao():
    dados = _eventos([
        ('a','2024-02-15','["TCP/80","TCP/80","UDP/53"]'),
        ('b','2024-03-03T23:00:00-03:00','[]'),
    ])
    d = _servicos_declarados({'v02':dados,'v03':dados})
    assert d.groupby('versao_dataset').size().to_dict() == {'v02':3,'v03':3}
    assert d.loc[d.evento_id.eq('b'),'referencia_utc'].eq('2024-03-04').all()
    assert d.duplicated(['versao_dataset','evento_id','escopo']).sum() == 0
    with pytest.raises(ValueError, match='duplicados'):
        _servicos_declarados({'v03':pd.concat([dados,dados])})
    with pytest.raises(ValueError, match='protocolo e porta'):
        _servicos_declarados({'v03':_eventos([('a','2024-02-15','["TCP"]')])})


def test_classifica_janelas_utc_observadas_ate_nos_zeros_e_isola_marco():
    dados = _eventos([
        ('a','2024-02-17','["TCP/80"]'),
        ('b','2024-02-17','["TCP/443"]'),
        ('c','2024-03-04','["TCP/443"]'),
        ('d','2024-02-17','[]'),
        ('e','2024-02-17','[]'),
    ])
    dados['nomes_servicos_documentados_json'] = ['[]', '[]', '[]', '[]', '["Web UI","Gateway SSL VPN"]']
    hist = pd.DataFrame(columns=['regiao','escopo','data_utc','estado_nb','nb2_publicada'])
    d = _diagnosticar(_servicos_declarados({'versao':dados}), _series(), ['TCP/80'], {'TCP/80':4},
                      hist, PERIODOS, (3,7,14), 2).set_index('evento_id')
    assert d.classe_cobertura.to_dict() == {'a':'A','b':'B','c':'C','d':'D','e':'C'}
    assert d.at['e','interpretacao'] == 'servico_documentado_sem_escopo_consultavel'
    assert d.at['e','nomes_servicos_documentados_json'] == '["Web UI","Gateway SSL VPN"]'
    assert d.at['e','tem_servico_documentado'] and not d.at['e','tem_servico_com_escopo_documentado']
    assert pd.isna(d.at['e','escopo']) and pd.isna(d.at['e','n_posicoes_observadas_3d'])
    assert not d.at['d','tem_servico_documentado']
    assert d.at['a','n_episodios_if_publicados_no_escopo'] == 4
    assert d.at['b','n_posicoes_esperadas_3d'] == 14
    assert d.at['b','n_posicoes_observadas_3d'] == 13
    assert d.at['b','n_regioes_janela_completa_3d'] == 1
    assert d.at['b','n_regioes_janela_completa_com_pacotes_3d'] == 0
    assert d.at['c','referencia_em_marco_parcial']
    assert d.at['c','n_posicoes_fora_periodo_sqlite_3d'] == 6
    assert not d.at['c','janela_3d_completa_no_periodo_if']
    assert pd.isna(d.at['d','n_posicoes_observadas_3d'])


def test_exposicao_separa_contagens_zero_e_ausencia():
    s = _series()
    t, reg = _series_periodo(s, PERIODOS)
    assert len(t) == 6 and len(reg) == 12
    assert (t.n_zeros_observados + t.n_posicoes_com_pacotes).eq(t.n_posicoes_observadas).all()
    assert (t.n_posicoes_observadas + t.n_posicoes_sem_registro).eq(t.n_posicoes_grade).all()
    assert t.loc[t.periodo.eq('marco_parcial'),'n_posicoes_grade'].eq(8).all()
    assert t.loc[t.periodo.eq('marco_parcial'),'n_datas_distintas_observadas'].eq(4).all()


def test_conferir_congelamento_antes_dos_dados():
    with TemporaryDirectory(prefix='marco_04_cobertura_') as pasta:
        raiz = Path(pasta)
        f = raiz/'protocolo.md'
        f.write_bytes(b'protocolo congelado')
        digest = hashlib.sha256(f.read_bytes()).hexdigest()
        f.write_bytes(b'mudanca posterior')
        with pytest.raises(ValueError, match='Arquivo divergente'):
            diagnosticar_servicos(raiz, {}, congelamento={'protocolo.md':digest})

