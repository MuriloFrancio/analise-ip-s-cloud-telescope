from copy import deepcopy
from hashlib import sha256
from pathlib import Path
import csv
import json

import pytest

from cloud_telescope.piloto_independente import hipotese


def _csv(arquivo, linhas):
    with arquivo.open('w', encoding='utf-8', newline='') as saida:
        escritor = csv.DictWriter(saida, linhas[0].keys())
        escritor.writeheader()
        escritor.writerows(linhas)


def _sintetico(tmp: Path):
    configuracao = json.loads((hipotese.RAIZ / hipotese.CATALOGO_HIPOTESES).read_text(encoding='utf-8'))
    referencia = '2024-01-10'
    ficha = deepcopy(configuracao['hipoteses'][0])
    ficha.update(evento_id='E-SINTETICO', primeira_publica_documentada_utc=referencia, divulgacao_utc=referencia)
    for fonte in ficha['fontes'][:2]:
        fonte.update(data_utc=referencia, instante_documentado_utc=f'{referencia}T10:00:00Z')
    configuracao['hipoteses'] = [ficha]
    arquivo = tmp / hipotese.CATALOGO_HIPOTESES
    arquivo.parent.mkdir(parents=True)
    arquivo.write_text(json.dumps(configuracao, ensure_ascii=False), encoding='utf-8')
    base = tmp / hipotese.CATALOGO_B
    base.mkdir(parents=True)
    _csv(base / 'eventos.csv', [{'evento_id': 'E-SINTETICO', 'categoria': 'vulnerabilidade', 'titulo': 'Evento de teste',
                                'data_divulgacao': referencia, 'pais_contexto': '', 'data_referencia': referencia,
                                'tipo_data_referencia': 'divulgacao'}])
    _csv(base / 'eventos_indicadores.csv', [{'evento_id': 'E-SINTETICO', 'tipo_indicador': 'porta_servico',
                                            'protocolo': 'TCP', 'porta': '61616'}])
    comprovantes = {p.name: sha256(p.read_bytes()).hexdigest() for p in base.glob('*.csv')}
    (base / 'manifesto_congelamento.json').write_text(json.dumps({'arquivos_sha256': comprovantes}), encoding='utf-8')
    selecao = {'regiao_sorteada': 'regiao-sintetica', 'evento_habilitado_prioritario': 'E-SINTETICO',
               'escopo_habilitado_prioritario': 'TCP/61616', 'modo_escopo_documental': 'divulgacao_global_tecnica',
               'data_referencia_evento': referencia, 'status': 'sorteada', 'universo_elegivel': ['regiao-sintetica'],
               'janela_dentro_calendario_if': True}
    arquivo = tmp / 'selecao_regiao.json'
    arquivo.write_text(json.dumps(selecao), encoding='utf-8')
    return arquivo


def test_publica_gate_reproduzivel_sem_ler_trafego(tmp_path):
    selecao = _sintetico(tmp_path)
    primeiro, segundo = tmp_path / 'saida_a', tmp_path / 'saida_b'
    dados = hipotese.congelar_hipotese(tmp_path, selecao, primeiro)
    assert dados == hipotese.congelar_hipotese(tmp_path, selecao, segundo)
    assert dados['data_referencia_utc'] == dados['primeira_publica_documentada_utc'] == '2024-01-10'
    assert dados['ocorrencia_utc'] is None and dados['primeira_exploracao_observada_utc'] is None
    assert dados['janela_primaria_dentro_calendario_if'] is True
    assert dados['contexto_geografico'] == 'global' and dados['pais_evento'] is None
    assert {p.name: p.read_bytes() for p in primeiro.iterdir()} == {p.name: p.read_bytes() for p in segundo.iterdir()}
    gate = json.loads((primeiro / hipotese.NOME_GATE).read_text(encoding='utf-8'))
    assert gate['hipotese_sha256'] == sha256((primeiro / hipotese.NOME_HIPOTESE).read_bytes()).hexdigest()
    assert gate['selecao_sha256'] == sha256(selecao.read_bytes()).hexdigest()
    with pytest.raises(FileExistsError, match='já está congelada'):
        hipotese.congelar_hipotese(tmp_path, selecao, primeiro)


def test_rejeita_alteracao_de_escopo_ou_regiao_excluida(tmp_path):
    arquivo = _sintetico(tmp_path)
    selecao = json.loads(arquivo.read_text(encoding='utf-8'))
    arquivo.write_text(json.dumps(selecao | {'escopo_habilitado_prioritario': 'TCP/443'}), encoding='utf-8')
    with pytest.raises(ValueError, match='ficha única'):
        hipotese.congelar_hipotese(tmp_path, arquivo, tmp_path / 'alterado')
    arquivo.write_text(json.dumps(selecao | {'regiao_sorteada': 'me-south-1'}), encoding='utf-8')
    with pytest.raises(ValueError, match='caso exploratório anterior'):
        hipotese.congelar_hipotese(tmp_path, arquivo, tmp_path / 'excluida')


def test_rejeita_data_divergente_e_manipulacao_do_catalogo(tmp_path):
    arquivo = _sintetico(tmp_path)
    selecao = json.loads(arquivo.read_text(encoding='utf-8'))
    arquivo.write_text(json.dumps(selecao | {'data_referencia_evento': '2024-01-09'}), encoding='utf-8')
    with pytest.raises(ValueError, match='diverge da data'):
        hipotese.congelar_hipotese(tmp_path, arquivo, tmp_path / 'divergente')
    arq_eventos = tmp_path / hipotese.CATALOGO_B / 'eventos.csv'
    arq_eventos.write_bytes(arq_eventos.read_bytes() + b'\n')
    with pytest.raises(ValueError, match='divergem do manifesto'):
        hipotese.congelar_hipotese(tmp_path, arquivo, tmp_path / 'adulterado')
