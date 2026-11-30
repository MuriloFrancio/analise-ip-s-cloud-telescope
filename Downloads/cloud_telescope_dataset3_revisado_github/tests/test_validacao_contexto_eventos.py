"""Regressões da integração documental e de escores, sem bancos reais."""

import json
from pathlib import Path
import sys
import tempfile
import unittest

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from validacao_contexto_eventos import _preparar_escores, avaliar_disponibilidade, integrar_contexto


class ValidacaoContextoEventos(unittest.TestCase):
    def setUp(self):
        temporario = tempfile.TemporaryDirectory()
        self.addCleanup(temporario.cleanup)
        self.pasta = Path(temporario.name)
        self._gravar('eventos', [
            ['EV', '2024-01-06', '2024-01-06'], ['EV2', '2024-01-07', '2024-01-06'],
            ['SEM-DATA', '2024-01-06', None], ['SEM-FONTE', '2024-01-06', '2024-01-06'],
        ], ['evento_id', 'data_referencia', 'data_disponibilidade_publica'])
        self._gravar('fontes', [
            ['E1', '2024-01-06'], ['E2', '2024-01-07T23:30:00-03:00'], ['T1', '2024-01-08'],
            ['T2', None], ['CONTEXTO', '2024-01-03'],
        ], ['fonte_id', 'data_publicacao_fonte'])
        self._gravar('eventos_fontes', [
            ['EV', 'E1', 'confirmacao_do_evento'], ['EV', 'T1', 'detalhe_tecnico'],
            ['EV', 'T2', 'detalhe_tecnico'], ['EV2', 'E2', 'confirmacao_do_evento'],
            ['SEM-DATA', 'E1', 'confirmacao_do_evento'], ['SEM-FONTE', 'T2', 'confirmacao_do_evento'],
            ['SEM-FONTE', 'CONTEXTO', 'contexto'],
        ], ['evento_id', 'fonte_id', 'papel'])
        self._gravar('eventos_indicadores', [
            ['I1', 'EV', 'porta_servico', 'Protocolo 1', 'TCP', 1000, 'T1'],
            ['I2', 'EV', 'porta_servico', 'Protocolo 2', 'UDP', 1000, 'T2'],
            ['I3', 'EV2', 'porta_servico', 'Fonte de outro evento', 'TCP', 1000, 'T1'],
        ], ['indicador_id', 'evento_id', 'tipo_indicador', 'valor', 'protocolo', 'porta', 'fonte_id'])

    def _gravar(self, nome, linhas, colunas):
        arquivo = self.pasta / f'{nome}.csv'
        pd.DataFrame(linhas, columns=colunas).to_csv(arquivo, index=False)
        return arquivo

    def test_disponibilidade_exige_data_e_fonte_na_virada_utc(self):
        eventos = avaliar_disponibilidade(self.pasta).set_index('evento_id')
        evento = eventos.loc['EV']
        self.assertTrue(evento.elegivel_contexto_preditivo)
        self.assertFalse(evento.disponivel_inicio_data_referencia)
        self.assertEqual(evento.data_primeiro_dia_utilizavel_utc, pd.Timestamp('2024-01-07'))
        self.assertEqual(evento.data_primeiro_dia_tecnico_utilizavel_utc, pd.Timestamp('2024-01-09'))
        detalhe_tcp, detalhe_udp = json.loads(evento.indicadores_tecnicos)
        self.assertEqual(detalhe_tcp['data_primeiro_dia_utilizavel_utc'], '2024-01-09')
        self.assertIsNone(detalhe_udp['data_primeiro_dia_utilizavel_utc'])
        segundo = eventos.loc['EV2']
        self.assertEqual(segundo.data_primeira_fonte_evento_utc, pd.Timestamp('2024-01-08'))
        self.assertEqual(segundo.data_primeiro_dia_utilizavel_utc, pd.Timestamp('2024-01-09'))
        self.assertFalse(segundo.elegivel_contexto_tecnico_preditivo)
        for evento_id in ('SEM-DATA', 'SEM-FONTE'):
            self.assertFalse(eventos.loc[evento_id, 'elegivel_contexto_preditivo'])
            self.assertTrue(pd.isna(eventos.loc[evento_id, 'data_primeiro_dia_utilizavel_utc']))

    def test_integra_dias_cobertos_e_filtra_escores_pela_chave_documentada(self):
        regional = self._gravar('regional', [
            ['a', '2024-01-02', 0.0, True, 'treino'], ['a', '2024-01-03', 0.75, True, 'treino'],
            ['a', '2024-01-04', None, True, 'treino'], ['a', '2024-01-05', 0.5, True, 'treino'],
            ['a', '2024-01-06', 100.0, True, 'validacao'],
            *[['a', f'2024-01-{d:02}', -0.5, False, 'validacao'] for d in range(7, 11)],
        ], ['regiao', 'dia_utc', 'score_anomalia', 'sinalizado_iforest', 'particao'])
        servicos = self._gravar('servicos', [
            ['a', '2024-01-07', 'TCP', 1000, 0.6, True, 'teste'],
            ['a', '2024-01-07', 'UDP', 1000, 4.0, True, 'teste'],
            ['a', '2024-01-07', 'TCP', 2000, 9.0, True, 'teste'],
            ['b', '2024-01-07', 'TCP', 1000, 11.0, True, 'teste'],
        ], ['regiao', 'data_utc', 'protocolo', 'porta', 'pontuacao_anomalia', 'anomalia_iforest', 'particao'])
        painel = pd.DataFrame([
            ['a', '2024-01-02', True, 3, 100, 40, 40, 10, 10],
            ['a', '2024-01-03', True, 4, 300, 280, 20, 0, 0],
            ['a', '2024-01-04', False, 0, 99999, 0, 99999, 0, 0],
        ], columns=['regiao', 'dia_utc', 'cobertura', 'sensores_observados', 'pacotes', 'tcp', 'udp', 'icmp', 'outros'])
        comparacoes = pd.DataFrame([
            ['EV', 'a', escopo, 4, '2024-01-06'] for escopo in ('REGIONAL_TOTAL', 'TCP/1000', 'UDP/1000', 'TCP/2000')
        ], columns=['evento_id', 'regiao_aws', 'escopo_trafego', 'janela_dias', 'data_evento'])
        comparacoes['if_n_antes'] = 42
        evidencias, meta = integrar_contexto(comparacoes, painel, avaliar_disponibilidade(self.pasta), regional, servicos)
        linhas = evidencias.set_index('escopo_trafego')
        total = linhas.loc['REGIONAL_TOTAL']
        self.assertListEqual(linhas.index.tolist(), comparacoes.escopo_trafego.tolist())
        self.assertEqual(total.if_n_antes, 42)
        self.assertEqual(total.if_integrado_n_escores_antes, 3)
        self.assertEqual(total.if_integrado_cobertura_antes, 'parcial')
        self.assertEqual(total.if_integrado_escore_mediano_antes, 0.5)
        self.assertEqual(total.if_integrado_n_episodios_observados_antes, 2)
        self.assertEqual(total.if_integrado_maior_sequencia_observada_dias_antes, 2)
        self.assertEqual(total.if_integrado_n_recorrencias_observadas_antes, 1)
        self.assertEqual(total.if_integrado_n_dias_anomalos_depois, 0)
        self.assertEqual(total.if_integrado_particoes_depois, 'validacao')
        self.assertTrue(pd.isna(total.if_integrado_delta_escore_mediano))
        self.assertEqual(total.trafego_regional_n_dias_cobertos_antes, 2)
        self.assertAlmostEqual(total.trafego_regional_fracao_tcp_antes, 0.8)
        self.assertTrue(pd.isna(total.trafego_regional_fracao_tcp_depois))
        self.assertEqual(linhas.loc['TCP/1000', 'if_integrado_escore_mediano_depois'], 0.6)
        self.assertEqual(linhas.loc['UDP/1000', 'if_integrado_escore_mediano_depois'], 4.0)
        self.assertTrue(pd.isna(linhas.loc['UDP/1000', 'data_primeiro_dia_servico_utilizavel_utc']))
        self.assertTrue(pd.isna(linhas.loc['TCP/1000', 'if_integrado_n_dias_anomalos_antes']))
        self.assertEqual(linhas.loc['TCP/2000', 'if_integrado_cobertura_depois'], 'ausente')
        self.assertTrue(pd.isna(linhas.loc['TCP/2000', 'if_integrado_escore_mediano_depois']))
        self.assertEqual(meta['origens_escores']['servicos']['data_fim_escores_utc'], '2024-01-07')

    def test_le_sinalizacao_geral_do_experimento_legado_de_servicos(self):
        legado = self._gravar('servicos_legado', [
            ['a', '2024-01-05', 'TCP', 1000, 0.8, True, False, 'treino'],
            ['a', '2024-01-07', 'TCP', 1000, -0.1, False, False, 'teste'],
        ], ['regiao', 'dia_utc', 'protocolo', 'porta', 'score_anomalia', 'anomalia_geral', 'pico_iforest', 'particao'])
        series, meta = _preparar_escores(legado, servico=True)
        historico = series['a', 'TCP/1000']
        self.assertTrue(historico.loc[pd.Timestamp('2024-01-05'), 'anomalia_iforest'])
        self.assertFalse(historico.loc[pd.Timestamp('2024-01-07'), 'anomalia_iforest'])
        self.assertEqual(historico.loc[pd.Timestamp('2024-01-05'), 'pontuacao_anomalia'], 0.8)
        self.assertEqual(meta['coluna_original_sinalizacao_if'], 'anomalia_geral')
        self.assertEqual(meta['ultima_data_com_escore_na_particao_treino_utc'], '2024-01-05')


if __name__ == '__main__':
    unittest.main()
