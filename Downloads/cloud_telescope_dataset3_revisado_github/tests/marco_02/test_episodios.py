"""Regressões do agrupamento, caracterização e exportação da Fase 2.3."""

from hashlib import sha256
import json
from pathlib import Path

import pandas as pd
import pytest

from cloud_telescope.contratos import COLUNAS
from cloud_telescope.episodios import executar_fase23
from cloud_telescope.episodios.agrupamento import consolidar, preparar_painel
from cloud_telescope.episodios.catalogo import analisar_politicas, montar_catalogo
from cloud_telescope.episodios.execucao import exemplos_sinteticos


@pytest.fixture
def cfg():
    raiz = Path(__file__).resolve().parents[2]
    return json.loads((raiz / 'config/marco_02/fase_23.json').read_text(encoding='utf-8'))


def linha(dia, alerta, *, escopo='TOTAL', cobertura=True, bloco='semana1', periodo='desenvolvimento', modelo='if.a'):
    escore = .65 if alerta else .44
    pontuado = pd.notna(alerta) and cobertura
    refer = 100 if alerta else 40
    return {
        'regiao': 'us-east-1', 'escopo': escopo, 'data_utc': f'2023-11-{dia:02}', 'periodo': periodo,
        'cobertura': 'observada' if cobertura else 'sem_registro', 'estado': 'sem_cobertura' if not cobertura else (
            'disponivel' if pontuado else 'sem_pontuacao'
        ),
        'bloco_id': bloco, 'modelo_id': modelo, 'versao_modelo': modelo, 'configuracao_id': 'config.a',
        'score_samples': -escore if pontuado else None, 'escore_anomalia': escore if pontuado else None,
        'probabilidade_cauda': (.04 if alerta else .3) if pontuado else None,
        'sinalizado_p02': False if pontuado else None, 'sinalizado_p05': alerta if pontuado else None,
        'sinalizado_p10': alerta if pontuado else None, 'anomalia_nb2': False if cobertura else None,
        'residuo_pearson_nb2': .2 if cobertura else None, 'pacotes': 250 if cobertura else None,
        'sensores': 5 if cobertura else None, 'taxa_por_sensor': 50 if cobertura else None,
        'mediana_taxa_15': refer if cobertura else None, 'desvio_log15': (-.7 if alerta else .2) if cobertura else None,
        'prop_tcp': .75 if cobertura and escopo == 'TOTAL' else None,
        'prop_udp': .15 if cobertura and escopo == 'TOTAL' else None,
        'prop_icmp': .10 if cobertura and escopo == 'TOTAL' else None,
        'distancia_composicao': .25 if cobertura and escopo == 'TOTAL' else None,
    }


def cases_basicos(cfg):
    linhas = [linha(1, True), linha(2, False), linha(3, False), linha(4, True),
             linha(5, None, cobertura=False), linha(6, True), linha(7, None), linha(8, True),
             linha(10, True), linha(11, True, bloco='semana2'),
             linha(12, True, bloco='semana2', periodo='retrospectivo'),
             linha(13, True, bloco='semana2', periodo='retrospectivo', modelo='if.b'),
             linha(1, True, escopo='TCP/80')]
    return preparar_painel(pd.DataFrame(linhas), cfg['fonte_id'])


def test_integridade_do_hiato_e_das_fronteiras(cfg):
    painel, _ = cases_basicos(cfg)
    estrito = consolidar(painel, 'sinalizado_p05', 0)
    um = consolidar(painel, 'sinalizado_p05', 1)
    dois = consolidar(painel, 'sinalizado_p05', 2)
    assert len(estrito) == len(um) == 9
    assert len(dois) == 8
    ponte = [s for s in dois if len(s.intervalo) > len(s.alertas)]
    assert len(ponte) == 1
    assert painel.loc[list(ponte[0].intervalo)].data_utc.tolist() == [f'2023-11-0{x}' for x in (1, 2, 3, 4)]
    assert painel.loc[list(ponte[0].alertas)].data_utc.tolist() == ['2023-11-01', '2023-11-04']
    cenarios = exemplos_sinteticos(cfg)
    assert len(cenarios) == 18
    assert cenarios.episodios_esperados.eq(cenarios.episodios_obtidos).all()


def test_catalogo_conserva_alertas_e_caracteriza_dias_ponte(cfg):
    cfg['hiato_catalogo_dias'] = 2
    painel, series = cases_basicos(cfg)
    segmentos, sensibilidade, duracoes = analisar_politicas(painel, cfg)
    produto = montar_catalogo(painel, series, segmentos, cfg)
    repetido = montar_catalogo(painel, series, segmentos, cfg)
    catalogo = produto['catalogo_episodios']
    dias = produto['dias_episodios']
    contexto = produto['contexto_diario_episodios']
    assert tuple(catalogo.columns) == COLUNAS['episodios']
    assert tuple(dias.columns) == COLUNAS['dias_episodio']
    pd.testing.assert_frame_equal(catalogo, repetido['catalogo_episodios'])
    assert len(dias) == 9
    assert int((~contexto.dia_sinalizado).sum()) == 2
    caracterizacao = produto['caracterizacao_episodios']
    mesclado = caracterizacao.loc[caracterizacao.dias_ponte.eq(2)].iloc[0]
    assert mesclado.duracao_calendario_dias == 4 and mesclado.dias_sinalizados == 2
    assert mesclado.maior_serie_dias_sinalizados == 1
    assert mesclado.direcao_taxa == 'reducao' and mesclado.distancia_composicao_mediana == .25
    servico = caracterizacao.loc[caracterizacao.escopo.eq('TCP/80')].iloc[0]
    assert servico.porta == 80 and pd.isna(servico.distancia_composicao_mediana)
    global_ = sensibilidade.loc[sensibilidade.regiao.eq('todas') & sensibilidade.escopo.eq('todos')]
    p05 = global_.loc[global_.orcamento_pct.eq(5)].set_index('hiato_maximo_dias')
    assert p05.n_fusoes.tolist() == [0, 0, 1]
    assert p05.n_dias_sinalizados.tolist() == [9, 9, 9]
    assert int(duracoes.loc[duracoes.orcamento_pct.eq(5)].n_episodios.sum()) == 26


def test_exportacao_fresh_checksums_e_insumo_inalterado(tmp_path, cfg):
    origem = tmp_path / 'fase_22'
    origem.mkdir()
    csv = origem / 'pontuacoes_operacionais.csv'
    pd.DataFrame([linha(1, True), linha(2, False), linha(3, True), linha(3, True, escopo='TCP/80')]).to_csv(csv, index=False)
    (origem / 'resumo_treinamento.json').write_text(json.dumps({'fase': '2.2', 'status': 'validado_no_teste'}), encoding='utf-8')
    antigo_hash = sha256(csv.read_bytes()).hexdigest()
    gate = origem / 'gate_verificacao_fase22.json'
    gate.write_text(json.dumps({'status': 'verificada', 'sha256_pontuacoes_operacionais': antigo_hash}), encoding='utf-8')
    saida = tmp_path / 'fase_23'
    primeiro = executar_fase23(tmp_path, origem, saida, cfg)
    segundo = executar_fase23(tmp_path, origem, tmp_path / 'repeticao', cfg)
    assert primeiro['episodios'] == 3 and primeiro['dias_sinalizados'] == 3
    assert primeiro['entradas']['pontuacoes_operacionais']['sha256'] == antigo_hash == sha256(csv.read_bytes()).hexdigest()
    assert primeiro['resultados'] == segundo['resultados']
    assert (saida / 'relatorio_fase_23.md').is_file()
    assert (saida / 'graficos' / 'caso_total.png').is_file()
    with pytest.raises(FileExistsError):
        executar_fase23(tmp_path, origem, saida, cfg)
    gate.write_text(json.dumps({'status': 'verificada', 'sha256_pontuacoes_operacionais': 'invalido'}), encoding='utf-8')
    destino_invalido = tmp_path / 'invalido'
    with pytest.raises(ValueError, match='verificação da Fase 2.2'):
        executar_fase23(tmp_path, origem, destino_invalido, cfg)
    assert not destino_invalido.exists()
