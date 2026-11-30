from collections import Counter
from datetime import date, datetime, time, timezone
from io import StringIO
import csv
import json
from urllib.parse import parse_qs, urlsplit

import pytest

from cloud_telescope.evidencias import fontes_contexto as fontes


UUID = '0dbde9d7-b37b-46c2-a755-7631a7cbb30b'


def test_doj_variantes_do_mesmo_uuid_e_duplicidade_real():
    data = date(2024, 2, 29)
    epoch = int(datetime.combine(data, time(12), timezone.utc).timestamp())
    em_ingles = {'date': epoch, 'uuid': UUID, 'title': 'Court Sentences Botnet Operator',
                 'url': 'https://www.justice.gov/archives/opa/pr/comunicado'}
    em_espanhol = {**em_ingles, 'url': 'https://www.justice.gov/es/opa/pr/comunicado'}

    def ler(registros):
        def capturar(url):
            consulta = parse_qs(urlsplit(url).query)
            assert consulta['parameters[date]'] == ['2024-02-29']
            assert consulta['fields'] == ['date,title,url,uuid']
            return json.dumps({'metadata': {'responseInfo': {'status': 200}, 'resultset': {
                'count': '2', 'pagesize': '50', 'page': 0}}, 'results': registros})
        return capturar

    janela = fontes._coletar_dia_doj(data, ler([em_ingles, em_espanhol]))
    assert len(janela['registros']) == janela['total'] == 2
    resultados = [fontes._contexto_doj(janela['data'], r, '2026-11-25') for r in janela['registros']]
    assert resultados[0][0]['papel_fonte'] == 'ato_processual_publicado'
    assert resultados[0][0]['data_disponibilidade_publica'] == '2024-02-29'
    assert resultados[0][0]['data_ocorrencia'] == ''
    assert resultados[1] == (None, 'fora_opa')
    with pytest.raises(ValueError, match='duplicadas'):
        fontes._coletar_dia_doj(data, ler([em_ingles, em_ingles]))


def test_paginacao_completa_com_zero_falha_se_controle_ausente():
    doj = {'url': fontes.DOJ_URL, 'filtro_data': 'YYYY-MM-DD', 'janelas': [
        {'data': dia.isoformat(), 'total': 0, 'paginas': [0], 'registros': []} for dia in fontes._dias()
    ]}
    with pytest.raises(ValueError, match='2023-12-13 faltante'):
        fontes._validar_snapshots(doj, {})


def test_stop_referencia_ocorrencia_e_quadra_marco_separado():
    padrao = {'start_date_type': 'Actual', 'start_date': '3/4/2024', 'country': 'País Exemplo',
              'actual_cause': 'Conflict', 'election': 'No', 'shutdown_status': 'Ended', 'end_date': '3/5/2024'}
    scr = StringIO()
    writer = csv.DictWriter(scr, sorted(fontes.STOP_CAMPOS))
    writer.writeheader()
    for alteracoes in ({}, {'election': 'Yes'}, {'start_date_type': 'Estimated'}, {'start_date': '3/5/2024'},
                       {'actual_cause': 'Protests'}, {'shutdown_status': 'Ongoing'}):
        writer.writerow(padrao | alteracoes)
    snap = fontes._projetar_stop(scr.getvalue().encode('utf-8'))
    assert snap['n_registros'] == 6
    selecao = [fontes._contexto_stop(bruto, '2026-11-25') for bruto in snap['registros']]
    assert Counter(motivo for _, motivo in selecao) == {
        '': 2, 'exclusao_eleitoral': 1, 'inicio_sem_data_efetiva': 1, 'fora_janela_documental': 1,
        'fora_causa_conflito': 1,
    }
    eventos = [evento for evento, _ in selecao if evento]
    assert {evento['data_fim_ocorrencia'] for evento in eventos} == {'', '2024-03-05'}
    assert all(e['data_ocorrencia'] == '2024-03-04' and e['periodo_documental'] == 'marco_parcial' for e in eventos)
    assert all(e['data_divulgacao'] == e['data_disponibilidade_publica'] == '' for e in eventos)


def test_deduplicacao_preserva_url_documentada_e_quarentena_de_nome():
    v02 = {'evento_id': 'V02', 'titulo': 'Operação Chronos contra SampleBot', 'data_referencia': '2024-02-01',
           'data_ocorrencia': '', 'data_divulgacao': '', 'data_disponibilidade_publica': '',
           'categoria': 'operacao_policial'}
    url = 'https://justice.gov/opa/pr/comunicado'
    candidato = {'evento_id': 'novo', 'quadro_id': 'DOJ', 'data_referencia': '2024-02-11',
                 'titulo': 'Participante de SampleBot condenado',
                 'url': 'http://WWW.JUSTICE.GOV/archives/opa/pr/comunicado/?utm_source=x#secao'}
    assert fontes.classificar_v02(candidato, [v02], {url: ['V02']}, {}) == ('duplicado_v02', ['V02'])
    assert fontes.classificar_v02(candidato, [v02], {}, {}) == ('quarentena_identidade_v02', ['V02'])
    assert fontes.classificar_v02(candidato | {'titulo': 'Terceiro caso'}, [v02], {}, {}) == (
        'novo_evento_documental', ['novo'],
    )
