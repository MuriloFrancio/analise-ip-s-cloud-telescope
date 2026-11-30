from random import Random

import pandas as pd

from cloud_telescope.piloto_independente.selecao import (
    ARQUIVOS_DOCS, auditar_elegibilidade, documentar_eventos, suporte_data, _sortear,
)


def test_calendario_exclui_sobreposicao_inclusiva_e_preserva_lacuna():
    dias = set(pd.date_range('2024-01-01','2024-04-30'))
    data = '2024-02-15'
    ok, centros = suporte_data(dias,data,7,42)
    assert ok and centros == [
        '2024-01-11','2024-01-18','2024-01-25',
        '2024-03-07','2024-03-14','2024-03-21','2024-03-28',
    ]
    dias.remove(pd.Timestamp('2024-02-15'))
    assert suporte_data(dias,data,7,42) == (False,[])


def test_documentacao_separa_pais_contextual_de_habilitacao_tecnica():
    dados = {
        'eventos.csv': [
            ('regional','incidente','2024-02-15','ocorrencia','2024-02-15','FR','França','','verificado'),
            ('empresa','vulnerabilidade','2024-02-16','divulgacao','','FR','Empresa de alcance global','','verificado'),
            ('global','vulnerabilidade','2024-02-16','divulgacao','','','','','verificado'),
            ('kev','vulnerabilidade','2024-02-17','admissao_catalogo_kev','','','','','verificado'),
        ],
        'fontes.csv': [('f','https://example.org','2024-02-15')],
        'eventos_fontes.csv': [(eid,'f','confirmacao') for eid in ('regional','empresa','global','kev')],
        'eventos_indicadores.csv': [
            ('regional','servico','Interface Web','','','','f'),
            ('global','porta_servico','Produto de teste','TCP','8443','porta_verificada','f'),
            ('kev','porta_servico','Produto de teste','TCP','8443','porta_verificada','f'),
        ],
        'hipoteses_regionais.csv': [],
    }
    cfg = {
        'pais_por_regiao': {'eu-west-3':'FR'}, 'rotulos_geograficos_locais': {'FR':['França']},
        'rotulos_contexto_global':['Empresa de alcance global'],'forcas_servico_documental':['porta_verificada'],
        'categorias_divulgacao_tecnica':['vulnerabilidade'],'status_documentais':['verificado'],
    }
    doc = documentar_eventos({f:pd.DataFrame(dados[f],columns=cols) for f,cols in ARQUIVOS_DOCS.items()},cfg).set_index('evento_id')
    assert doc.loc['regional','classificacao_geografica'] == 'contexto_local_documentado'
    assert doc.loc['empresa','classificacao_geografica'] == 'alcance_global_ou_distribuido_declarado'
    assert not doc.via_local_tecnica.any()
    assert doc.index[doc.via_global_tecnica].to_list() == ['global']
    assert doc.at['global','escopos_documentados_json'] == '["TCP/8443"]'


def test_sorteio_conserva_universo_sem_excluida_e_prioriza_calendario_if():
    cfg = {
        'pais_por_regiao':{'us-east-1':'US','eu-west-3':'FR','me-south-1':'BH'},
        'regioes_excluidas':['me-south-1'],'periodo_captura_utc':['2023-10-01','2024-03-04'],
        'periodo_if_utc':['2023-12-01','2024-02-29'],
        'janela_dias':7,'raio_centros_dias':42,'minimo_centros_preferido':4,
    }
    cols = ['evento_id','data_referencia','via_local_tecnica','via_global_tecnica',
            'paises_locais_json','paises_contextuais_json','verificado_com_fonte','escopos_documentados_json']
    e = pd.DataFrame([
        ('ES','2023-10-27',False,True,'[]','[]',True,'["TCP/61616"]'),
        ('EN','2023-12-26',False,True,'[]','[]',True,'["TCP/8443"]'),
    ],columns=cols)
    p = pd.MultiIndex.from_product([
        cfg['pais_por_regiao'],pd.date_range(*cfg['periodo_captura_utc']).strftime('%Y-%m-%d'),
        ['TOTAL','TCP/8443','TCP/61616'],
    ],names=['regiao','data_utc','escopo']).to_frame(index=False).assign(cobertura='observada')
    c, r, s = auditar_elegibilidade(e,p,cfg)
    assert s['universo_elegivel'] == ['eu-west-3','us-east-1']
    assert not r.loc[r.regiao.eq('me-south-1'),'elegivel_sorteio'].any()
    n, regiao, evento = _sortear(c,s['universo_elegivel'],7430)
    assert n == Random(7430).randrange(2)
    assert regiao == s['universo_elegivel'][n] and evento.evento_id == 'EN'
    assert evento.janela_dentro_calendario_if

