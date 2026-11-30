"""Regressões dos vínculos documentais e do painel regional do Experimento 6."""

import json
from pathlib import Path
import sys
import tempfile
import unittest

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from experimento06_integracao import carregar_integracao


class IntegracaoExperimento06(unittest.TestCase):
    def setUp(self):
        temporario = tempfile.TemporaryDirectory()
        self.addCleanup(temporario.cleanup)
        self.raiz = Path(temporario.name)
        dados = 'dados_externos/dataset_b_v02'
        self._gravar(f'{dados}/eventos.csv', [
            ['A', 'vulnerabilidade', '2024-01-01', 'divulgacao', None, '2024-01-01', '2024-01-02', None, 'dia', None, None],
            ['B', 'falha_infraestrutura', '2024-01-03', 'ocorrencia', '2024-01-03', None, None, '2024-01-03T08:10:00Z', 'minuto', None, 'BR'],
        ], ['evento_id', 'categoria', 'data_referencia', 'tipo_data_referencia', 'data_ocorrencia', 'data_divulgacao',
            'data_disponibilidade_publica', 'instante_inicio_utc', 'precisao_temporal', 'data_fim_ocorrencia', 'pais_contexto'])
        self._gravar(f'{dados}/fontes.csv', [
            ['F1', 'Empresa A', 'primaria', None, 'https://example.com/doc1'],
            ['F2', 'Empresa B', 'primaria', '2024-01-04', 'https://example.com/doc2'],
        ], ['fonte_id', 'publicador', 'tipo_fonte', 'data_publicacao_fonte', 'url'])
        self._gravar(f'{dados}/eventos_fontes.csv', [
            ['A', 'F1', 'confirmacao_do_evento'], ['B', 'F2', 'confirmacao_do_evento'],
        ], ['evento_id', 'fonte_id', 'papel'])
        self._gravar(f'{dados}/eventos_indicadores.csv', [
            ['I1', 'A', 'porta_servico', 'TCP', '80', 'F1', 'porta_configuravel'],
            ['I2', 'B', 'protocolo_aplicacao', 'TCP', None, 'F2', 'servico_documentado'],
        ], ['indicador_id', 'evento_id', 'tipo_indicador', 'protocolo', 'porta', 'fonte_id', 'forca_associacao'])
        self._gravar('outputs/ml_regional/cobertura_e_series_regiao_dia.csv', [
            ['a', '2024-01-01', 2, True, 100, 80, 0, 15, 5],
            ['a', '2024-01-03', 2, True, 300, 260, 30, 10, 0],
            ['b', '2024-01-01', 0, False, 0, 0, 0, 0, 0],
        ], ['regiao', 'dia_utc', 'sensores_observados', 'cobertura', 'pacotes', 'tcp', 'udp', 'icmp', 'outros'])
        self.caminho_servico = self._gravar('outputs/experimento_03/portas/series_portas_com_cobertura.csv', [
            ['a', '2024-01-01', 'TCP', 80, 2, True, 0],
            ['a', '2024-01-03', 'TCP', 80, 2, True, 20],
            ['a', '2024-01-03', 'TCP', 443, 2, True, 90],
        ], ['regiao', 'dia_utc', 'protocolo', 'porta', 'sensores', 'cobertura', 'pacotes_porta'])
        self._gravar('outputs/ml_regional/experimento_01/pontuacoes_regiao_dia.csv', [
            ['a', '2024-01-01', 1.0, True, True, 'treino'],
            ['a', '2024-01-02', 0.8, True, True, 'validacao'],
            ['a', '2024-01-03', 0.0, False, False, 'validacao'],
        ], ['regiao', 'dia_utc', 'score_anomalia', 'sinalizado_iforest', 'sinalizado_pico_iforest', 'particao'])
        self._gravar('outputs/experimento_03/modelo_portas/pontuacoes_portas.csv', [
            ['a', '2024-01-01', 'TCP', 80, 1.2, True, True, 'treino'],
            ['a', '2024-01-03', 'TCP', 80, 0.25, True, False, 'teste'],
            ['a', '2024-01-03', 'TCP', 443, 0.6, True, True, 'teste'],
        ], ['regiao', 'dia_utc', 'protocolo', 'porta', 'score_anomalia', 'anomalia_geral', 'pico_iforest', 'particao'])

    def _gravar(self, nome, linhas, colunas):
        caminho = self.raiz / nome
        caminho.parent.mkdir(parents=True, exist_ok=True)
        pd.DataFrame(linhas, columns=colunas).to_csv(caminho, index=False)
        return caminho

    def test_catalogo_chaves_escopo_e_pontuacao_fora_do_ajuste(self):
        eventos, escopos, painel, metadados = carregar_integracao(self.raiz)
        catalogo = eventos.set_index('evento_id')
        self.assertEqual(catalogo.at['A', 'data_divulgacao'], pd.Timestamp('2024-01-01'))
        self.assertTrue(pd.isna(catalogo.at['A', 'data_ocorrencia']))
        self.assertEqual(catalogo.at['B', 'data_ocorrencia'], pd.Timestamp('2024-01-03'))
        self.assertEqual(catalogo.at['B', 'instante_inicio_utc'], pd.Timestamp('2024-01-03T08:10:00Z'))
        self.assertEqual(catalogo.at['B', 'pais_contexto'], 'BR')
        self.assertNotIn('regiao', eventos.columns)
        detalhes_fonte = json.loads(catalogo.at['A', 'fontes_vinculadas_json'])
        self.assertIsNone(detalhes_fonte[0]['data_publicacao_fonte'])
        porta = escopos.loc[escopos.tipo_associacao.eq('porta_documentada')].iloc[0]
        self.assertEqual((porta.evento_id, porta.escopo, porta.porta), ('A', 'TCP/80', 80))
        self.assertEqual(len(escopos), 11)
        self.assertEqual(len(painel), 2 * 3 * 6)
        self.assertNotIn('TCP/443', painel.escopo)

        painel = painel.set_index(['regiao', 'data_utc', 'escopo'])
        dia1, dia2, dia3 = pd.date_range('2024-01-01', periods=3)
        treino = painel.loc[('a', dia1, 'TOTAL')]
        self.assertFalse(treino.if_fora_ajuste)
        self.assertEqual(treino.escore_if_historico, 1.0)
        self.assertTrue(pd.isna(treino.escore_if))
        ausente = painel.loc[('a', dia2, 'TOTAL')]
        self.assertFalse(ausente.cobertura)
        self.assertTrue(pd.isna(ausente.pacotes))
        self.assertTrue(pd.isna(ausente.escore_if_historico))
        self.assertEqual(painel.loc[('a', dia1, 'UDP'), 'pacotes'], 0)
        self.assertEqual(painel.loc[('a', dia1, 'TCP/80'), 'pacotes'], 0)
        self.assertEqual(painel.loc[('a', dia3, 'TOTAL'), 'escore_if'], 0.0)
        self.assertTrue(pd.isna(painel.loc[('a', dia3, 'TCP'), 'escore_if']))
        self.assertTrue(painel.loc[('a', dia3, 'TCP/80'), 'anomalia_if'])
        self.assertFalse(painel.loc[('a', dia3, 'TCP/80'), 'pico_if'])
        self.assertEqual(metadados['linhas_if_fora_ajuste_por_escopo']['TOTAL'], 1)
        self.assertTrue(metadados['entradas']['eventos']['sha256'])
        json.dumps(metadados, allow_nan=False)

    def test_servico_documentado_com_serie_ausente_permanece_ausente(self):
        self.caminho_servico.unlink()
        _, escopos, painel, metadados = carregar_integracao(self.raiz)
        self.assertIn('TCP/80', escopos.escopo.unique())
        porta = painel.loc[painel.escopo.eq('TCP/80')]
        self.assertEqual(len(porta), 6)
        self.assertFalse(porta.cobertura.any())
        self.assertTrue(porta[['pacotes', 'sensores', 'escore_if']].isna().all().all())
        self.assertFalse(metadados['entradas']['painel_servicos']['existe'])


if __name__ == '__main__':
    unittest.main()
