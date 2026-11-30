"""Regressões dos adaptadores somente leitura do Marco 1."""

from pathlib import Path
import json
import tempfile
import unittest

import pandas as pd

from cloud_telescope.adaptadores import carregar_avaliacoes, carregar_episodios, carregar_eventos, carregar_pontuacoes
from cloud_telescope.contratos import COLUNAS


class AdaptadoresMarco01(unittest.TestCase):
    def setUp(self):
        pasta = tempfile.TemporaryDirectory()
        self.addCleanup(pasta.cleanup)
        self.raiz = Path(pasta.name)
        self.series = pd.DataFrame([
            {
                'regiao': 'me-south-1', 'data_utc': f'2023-11-{dia}', 'escopo': escopo,
                'cobertura': 'observada' if dia < 18 else 'sem_registro',
            }
            for dia in (16, 17, 18) for escopo in ('TOTAL', 'TCP/80')
        ])

    def gravar(self, arquivo, linhas, colunas):
        caminho = self.raiz / arquivo
        caminho.parent.mkdir(parents=True, exist_ok=True)
        pd.DataFrame(linhas, columns=colunas).to_csv(caminho, index=False)

    def test_pontuacoes_preservam_medida_flag_geral_e_disponibilidade(self):
        self.gravar('if.csv', [
            ['me-south-1', '2023-11-16', 'TCP', 80, '0.0', False, True],
            ['me-south-1', '2023-11-18', 'TCP', 80, '1.0', True, True],
            ['me-south-1', '2023-11-17', 'TCP', 443, '1.3', True, True],
        ], ['regiao', 'data_utc', 'protocolo', 'porta', 'pontuacao_anomalia', 'anomalia_iforest', 'pico_iforest'])
        self.gravar('nb2.csv', [
            ['me-south-1', '2023-11-16', 'TOTAL', '2.25', True, '2023-11-12'],
            ['me-south-1', '2023-11-17', 'ICMP', '8.0', True, '2023-11-12'],
        ], ['regiao', 'data_utc', 'escopo', 'residuo_pearson_nb', 'anomalia_nb_nominal', 'data_max_treino_contagem'])
        fontes = [
            {'fonte_id': 'F1', 'layout': 'if_exp04', 'arquivo': 'if.csv', 'escopos': ['TCP/80'],
             'versao_modelo': 'if.v1', 'fim_ajuste_utc': '2023-11-15'},
            {'fonte_id': 'F2', 'layout': 'nb2_exp06', 'arquivo': 'nb2.csv', 'escopos': ['TOTAL'],
             'versao_modelo': 'nb2.v1'},
        ]
        pontos = carregar_pontuacoes(self.raiz, fontes, self.series).set_index(['escopo', 'data_utc'])
        self.assertEqual(len(pontos), 6)
        if_dia = pontos.loc[('TCP/80', '2023-11-16')]
        self.assertEqual(if_dia.valor, 0.0)
        self.assertFalse(if_dia.sinalizado)
        self.assertTrue(if_dia.fora_ajuste)
        self.assertEqual(if_dia.medida, 'escore_anomalia_if')
        self.assertEqual(pontos.loc[('TCP/80', '2023-11-17'), 'estado'], 'sem_pontuacao')
        ausente = pontos.loc[('TCP/80', '2023-11-18')]
        self.assertEqual(ausente.estado, 'sem_cobertura')
        self.assertTrue(pd.isna(ausente.valor))
        self.assertTrue(pd.isna(ausente.sinalizado))
        self.assertEqual(pontos.loc[('TOTAL', '2023-11-16'), 'medida'], 'residuo_pearson_nb2')
        self.assertEqual(pontos.loc[('TOTAL', '2023-11-16'), 'fim_ajuste_utc'], '2023-11-12')

    def test_episodio_recorta_membros_nativos_e_preserva_intervalo_original(self):
        identidade = ['episodio_id', 'nivel', 'regiao', 'protocolo', 'porta', 'particao']
        reg = ['E1', 'regional', 'me-south-1', '-', -1, 'validacao']
        srv = ['E2', 'servicos', 'me-south-1', 'TCP', 443, 'validacao']
        self.gravar('episodios.csv', [
            [*reg, '2023-11-15', '2023-11-17', 2],
            [*srv, '2023-11-17', '2023-11-17', 1],
        ], identidade + ['inicio_utc', 'fim_utc', 'dias_sinalizados'])
        self.gravar('dias.csv', [
            [*reg, '2023-11-15'], [*reg, '2023-11-17'], [*srv, '2023-11-17'],
        ], identidade + ['dia_utc'])
        cfg = {'fonte_id': 'EP', 'arquivo': 'episodios.csv', 'fonte_id_dias': 'DIA', 'arquivo_dias': 'dias.csv',
               'namespace': 'piloto', 'versoes_detector': {'regional': 'if.r', 'servicos': 'if.s'}}
        episodios, dias = carregar_episodios(self.raiz, cfg, self.series)
        self.assertEqual(episodios.episodio_id.tolist(), ['piloto:E1'])
        self.assertEqual(episodios.inicio_utc.tolist(), ['2023-11-15'])
        self.assertEqual(episodios.dias_sinalizados.tolist(), [2])
        self.assertEqual(dias.data_utc.tolist(), ['2023-11-17'])
        self.assertEqual(dias.fonte_id.tolist(), ['DIA'])

    def test_eventos_e_avaliacoes_preservam_documentos_e_distinguem_recorte(self):
        self.gravar('b/eventos.csv', [
            ['A', 'incidente', 'Evento A', 'Contexto local', '2023-11-17', '2023-11-16', '', '', '2023-11-16T22:30:00-03:00'],
            ['B', 'incidente', 'Evento antes do recorte', '', '2023-11-15', '', '', '', ''],
        ], ['evento_id', 'categoria', 'titulo', 'escopo_contexto', 'data_referencia', 'data_ocorrencia',
            'data_divulgacao', 'data_disponibilidade_publica', 'instante_inicio_utc'])
        self.gravar('b/fontes.csv', [['B'], ['A']], ['fonte_id'])
        self.gravar('b/eventos_fontes.csv', [['A', 'B'], ['A', 'A'], ['B', 'B']], ['evento_id', 'fonte_id'])
        self.gravar('b/eventos_indicadores.csv', [
            ['A', 'B', 'porta_servico', 'TCP', '80'], ['A', 'A', 'servico', 'TCP', '443'],
        ], ['evento_id', 'fonte_id', 'tipo_indicador', 'protocolo', 'porta'])
        inicial, final = '2023-11-16', '2023-11-18'
        cfg_eventos = {'fonte_id': 'B', 'pasta': 'b', 'versao_dataset': 'b.v2'}
        eventos = carregar_eventos(self.raiz, cfg_eventos, inicial, final)
        self.assertEqual(eventos.evento_id.tolist(), ['A'])
        e = eventos.iloc[0]
        self.assertEqual(json.loads(e.fontes_ids), ['A', 'B'])
        self.assertEqual(json.loads(e.servicos_documentados), ['TCP/80'])
        self.assertEqual(e.instante_inicio_utc, '2023-11-17T01:30:00Z')
        self.assertTrue(pd.isna(e.primeira_publica_utc))

        self.gravar('avaliacoes.csv', [
            ['A', 'me-south-1', 'TOTAL', '2023-11-17', True, 1, '0.1', '', 0, 1],
            ['A', 'me-south-1', 'TOTAL', '2023-11-17', True, 3, '-0.2', '0.4', 2, 1],
            ['A', 'me-south-1', 'TOTAL', '2023-11-16', False, 1, '55.0', '1.0', 2, 1],
            ['A', 'me-south-1', 'TCP/443', '2023-11-17', True, 1, '1.0', '', 0, 1],
        ], ['evento_id', 'regiao', 'escopo', 'data_ancora', 'ancora_referencia', 'janela_dias', 'efeito_taxa',
            'efeito_nb', 'n_placebo_nb_calendario', 'n_eventos_concorrentes'])
        cfg = {'fonte_id': 'AV', 'arquivo': 'avaliacoes.csv', 'versao_avaliador': 'av.v1', 'janelas_dias': [1, 3]}
        avaliacao = carregar_avaliacoes(self.raiz, cfg, self.series, eventos, inicial, final)
        reaplicada = carregar_avaliacoes(self.raiz, cfg, self.series, eventos, inicial, final)
        self.assertEqual(avaliacao.avaliacao_id.tolist(), reaplicada.avaliacao_id.tolist())
        self.assertEqual(avaliacao.recorte_contem_janela.tolist(), [True, False])
        self.assertTrue(pd.isna(avaliacao.efeito_nb2_log.iloc[0]))
        self.assertEqual(avaliacao.n_placebos_nb2.tolist(), [0, 2])
        self.assertEqual(set(avaliacao.estado_vinculo), {'sem_vinculo_original'})
        self.assertTrue(avaliacao.episodio_id.isna().all())

        vazia = carregar_avaliacoes(self.raiz, None, self.series, eventos, inicial, final)
        self.assertEqual(tuple(vazia.columns), COLUNAS['avaliacoes'])
        for nome, tabela in zip(('episodios', 'dias_episodio'), carregar_episodios(self.raiz, None, self.series), strict=True):
            self.assertEqual(tuple(tabela.columns), COLUNAS[nome])


if __name__ == '__main__':
    unittest.main()
