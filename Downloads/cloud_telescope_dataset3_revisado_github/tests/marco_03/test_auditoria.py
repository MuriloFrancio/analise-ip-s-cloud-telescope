from pathlib import Path
from tempfile import TemporaryDirectory
import json

import pandas as pd
import pytest

from cloud_telescope.associacoes.auditoria import auditar_cobertura, auditar_documentacao, classificar_cobertura
from cloud_telescope.contratos import COLUNAS


def test_documentacao_preserva_fontes_multiplas_e_instante_utc():
    e = {
        'evento_id': 'a', 'categoria': 'falha', 'titulo': 'Interrupção', 'descricao': 'Serviço indisponível',
        'data_referencia': '2024-02-03', 'tipo_data_referencia': 'ocorrencia', 'data_ocorrencia': '2024-02-03',
        'data_divulgacao': '2024-02-04', 'data_disponibilidade_publica': '2024-02-04',
        'instante_inicio_utc': '2024-02-02T22:01:00-03:00', 'precisao_temporal': 'minuto',
        'data_fim_ocorrencia': '', 'pais_contexto': 'BR', 'alvo_ou_produto': '', 'cve_principal': '',
        'escopo_contexto': '', 'estado_revisao': 'documentado', 'observacoes': '',
    }
    fontes = [
        {'fonte_id': 'f1', 'publicador': 'Fabricante', 'tipo_fonte': 'primaria',
         'data_publicacao_fonte': '2024-02-04', 'url': 'https://example.org/1', 'consultada_em': '2024-03-01', 'observacoes': ''},
        {'fonte_id': 'f2', 'publicador': 'Autoridade', 'tipo_fonte': 'primaria_retrospectiva',
         'data_publicacao_fonte': '', 'url': 'https://example.org/2', 'consultada_em': '2024-03-01', 'observacoes': ''},
    ]
    ind = [
        {'indicador_id': 'i1', 'evento_id': 'a', 'tipo_indicador': 'protocolo_aplicacao', 'valor': 'HTTP/2',
         'protocolo': '', 'porta': '', 'forca_associacao': 'documentado', 'fonte_id': 'f1', 'observacoes': ''},
        {'indicador_id': 'i2', 'evento_id': 'a', 'tipo_indicador': 'porta_servico', 'valor': 'Serviço',
         'protocolo': 'TCP', 'porta': '8443', 'forca_associacao': 'configuravel', 'fonte_id': 'f2', 'observacoes': ''},
    ]
    with TemporaryDirectory() as pasta:
        raiz = Path(pasta)
        pd.DataFrame([e]).to_csv(raiz / 'eventos.csv', index=False)
        pd.DataFrame(fontes).to_csv(raiz / 'fontes.csv', index=False)
        pd.DataFrame([('a', 'f1', 'confirmacao_do_evento'), ('a', 'f2', 'confirmacao_do_evento')],
                     columns=['evento_id','fonte_id','papel']).to_csv(raiz / 'eventos_fontes.csv', index=False)
        pd.DataFrame(ind).to_csv(raiz / 'eventos_indicadores.csv', index=False)
        pd.DataFrame(columns=['evento_id','regiao_aws','fundamento','fonte_id','nivel','nota']).to_csv(
            raiz / 'hipoteses_regionais.csv', index=False,
        )
        audit, qualidade = auditar_documentacao(raiz, {'pasta': '.', 'versao_dataset': 'teste', 'fonte_id': 'teste'}, {})
    assert len(audit) == 1
    assert tuple(audit.columns[:len(COLUNAS['eventos'])]) == COLUNAS['eventos']
    a = audit.iloc[0]
    assert a.n_fontes == 2
    assert json.loads(a.fontes_ids) == ['f1','f2']
    assert [d['data_publicacao_fonte'] for d in json.loads(a.fontes_documentais_json)] == ['2024-02-04','']
    assert a.fonte_indicador_data_desconhecida
    assert a.estado_disponibilidade_na_referencia == 'posterior'
    assert a.instante_inicio_utc == '2024-02-03T01:01:00Z'
    assert a.ocorrencia_utc == '2024-02-03'
    assert a.divulgacao_utc == a.primeira_publica_utc == '2024-02-04'
    assert json.loads(a.protocolos_aplicacao_documentados_json) == ['HTTP/2']
    assert json.loads(a.protocolos_transporte_documentados_json) == ['TCP']
    assert json.loads(a.protocolos_transporte_sem_porta_json) == []
    assert json.loads(a.servicos_documentados) == ['TCP/8443']
    assert json.loads(a.hipoteses_regionais_json) == []
    assert qualidade.set_index('fonte_id').at['f2','estado_data_publicacao'] == 'desconhecida'


def test_cobertura_preserva_falta_sensor_e_dia_externo():
    e = {
        'categoria': 'falha', 'tipo_data_referencia': 'ocorrencia',
        'ocorrencia_utc': '2024-01-02', 'divulgacao_utc': None, 'primeira_publica_utc': None,
        'documentacao_temporal_insuficiente': False, 'hipoteses_regionais_json': '[]',
        'protocolos_transporte_documentados_json': '["TCP"]',
        'servicos_documentados': '["TCP/8443"]',
        'indicadores_json': '[{"tipo_indicador":"porta_servico","protocolo":"TCP","porta":"8443",'
                            '"forca_associacao":"configuravel","fonte_id":"f1","data_publicacao_fonte":""}]',
    }
    eventos = pd.DataFrame([
        dict(e, evento_id='a', referencia_utc='2024-01-02'),
        dict(e, evento_id='b', referencia_utc='2023-12-31'),
        dict(e, evento_id='c', referencia_utc='2024-01-02', servicos_documentados='[]'),
    ])
    pontos = pd.DataFrame([
        dict(regiao='us-east-1', escopo='TOTAL', data_utc='2024-01-02', cobertura='sem_registro',
             estado='sem_cobertura', sinalizado_p05=None, anomalia_nb2=None),
        dict(regiao='us-west-2', escopo='TOTAL', data_utc='2024-01-02', cobertura='observada',
             estado='disponivel', sinalizado_p05=False, anomalia_nb2=False),
    ])
    hist = pd.DataFrame([
        dict(regiao=regiao, escopo=escopo, data_utc=d, cobertura=True, tem_nb2_historico=True, estado_nb='ok')
        for regiao in ('us-east-1','us-west-2')
        for escopo in ('TOTAL','TCP/8443')
        for d in ('2023-12-31','2024-01-02')
    ])
    eventos_cob, temporal, servicos = auditar_cobertura(eventos, pontos, hist)
    assert eventos_cob.classe_cobertura_if.to_list() == [
        'cobertura_temporal_sem_serie_if_servico', 'fora_periodo_if', 'somente_regional_ou_protocolo',
    ]
    assert eventos_cob.n_regioes_total_com_decisao_if.to_list() == [1,0,1]
    assert eventos_cob.tem_if_no_servico_documentado.eq(False).all()
    assert servicos.n_regioes_exp06_nb2.eq(2).all()
    assert servicos.fonte_indicador_data_desconhecida.all()
    assert not temporal.duplicated(['evento_id','tipo_data_ancora','regiao','escopo']).any()
    falta = temporal.loc[temporal.evento_id.eq('a') & temporal.escopo.eq('TOTAL') & temporal.regiao.eq('us-east-1')]
    assert falta.estado_if.eq('sem_cobertura').all()
    assert falta.tem_decisao_if.eq(False).all()
    assert temporal.loc[~temporal.data_ancora_documentada].estado_if.eq('data_desconhecida').all()


@pytest.mark.parametrize(('insuficiente','no_periodo','servico','if_servico','if_agregado','classe'), [
    (True, True, False, False, True, 'informacao_documental_insuficiente'),
    (False, False, True, False, False, 'fora_periodo_if'),
    (False, True, True, True, True, 'cobertura_temporal_e_tecnica'),
    (False, True, False, False, False, 'sem_decisao_if_na_referencia'),
])
def test_classificacao_de_cobertura(insuficiente, no_periodo, servico, if_servico, if_agregado, classe):
    assert classificar_cobertura(
        insuficiente=insuficiente, no_periodo=no_periodo, servico_documentado=servico,
        tem_if_servico=if_servico, tem_if_agregado=if_agregado,
    ) == classe

