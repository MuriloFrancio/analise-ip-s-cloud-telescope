"""Regressões do relógio documental e dos atributos cronológicos do Dataset B."""

import json
from pathlib import Path
import sys
import tempfile
import unittest

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from experimento05_eventos import ATRIBUTOS_EVENTOS, preparar_eventos


class Experimento05Eventos(unittest.TestCase):
    def setUp(self):
        temporario = tempfile.TemporaryDirectory()
        self.addCleanup(temporario.cleanup)
        self.pasta = Path(temporario.name)
        self._gravar('eventos', [
            ['A', '2024-01-01', '2024-01-01', 'vulnerabilidade'],
            ['B', '2024-01-05', '2024-01-05', 'incidente_cibernetico'],
            ['SEM-DATA', '2024-01-01', None, 'alerta_seguranca'],
            ['SEM-DATA-PRIMARIA', '2024-01-01', '2024-01-01', 'vulnerabilidade'],
            ['SECUNDARIA', '2024-01-01', '2024-01-01', 'vulnerabilidade'],
            ['PAPEL-ERRADO', '2024-01-01', '2024-01-01', 'vulnerabilidade'],
        ], ['evento_id', 'data_referencia', 'data_disponibilidade_publica', 'categoria'])
        self._gravar('fontes', [
            ['FA', 'primaria_governamental', '2024-01-02T23:30:00-03:00'],
            ['FB', 'comunicado do fabricante', '2024-01-04'],
            ['FSEC', 'secundaria', '2024-01-01'],
            ['FSEM-DATA', 'primaria', None],
            ['FEVIDENCIA-POSTERIOR', 'registro regulatorio oficial', '2024-01-20'],
            ['FCONTEXTO', 'primaria', '2024-01-01'],
        ], ['fonte_id', 'tipo_fonte', 'data_publicacao_fonte'])
        self._gravar('eventos_fontes', [
            ['A', 'FA', 'confirmacao_do_evento'], ['A', 'FSEC', 'confirmacao_do_evento'],
            ['A', 'FEVIDENCIA-POSTERIOR', 'confirmacao_do_evento'],
            ['A', 'FCONTEXTO', 'contexto'], ['B', 'FB', 'confirmacao_do_evento'],
            ['SEM-DATA', 'FA', 'confirmacao_do_evento'],
            ['SEM-DATA-PRIMARIA', 'FSEM-DATA', 'confirmacao_do_evento'],
            ['SEM-DATA-PRIMARIA', 'FSEC', 'confirmacao_do_evento'],
            ['SECUNDARIA', 'FSEC', 'confirmacao_do_evento'], ['PAPEL-ERRADO', 'FCONTEXTO', 'contexto'],
        ], ['evento_id', 'fonte_id', 'papel'])
        self._gravar('eventos_indicadores', [], ['indicador_id', 'evento_id', 'tipo_indicador', 'valor', 'protocolo', 'porta', 'fonte_id'])

    def _gravar(self, nome, linhas, colunas):
        pd.DataFrame(linhas, columns=colunas).to_csv(self.pasta / f'{nome}.csv', index=False)

    def test_janelas_por_idade_calendario_e_fonte_primaria(self):
        datas = pd.Series([
            '2024-01-13', '2024-01-10', '2024-01-07', '2024-01-06', '2024-01-04',
            '2024-01-03T21:10:00-03:00', '2024-01-03',
        ])
        contexto, auditoria, resumo = preparar_eventos(self.pasta, datas)
        painel = contexto.set_index('data_alvo')
        self.assertTrue(painel.index.is_unique and painel.index.is_monotonic_increasing)
        self.assertListEqual(painel[list(ATRIBUTOS_EVENTOS)].values.tolist(), [[0, 0], [1, 0], [2, 0], [1, 1], [0, 2], [0, 0]])
        self.assertFalse(painel.at[pd.Timestamp('2024-01-03'), 'dia_com_contexto_eventos'])
        self.assertTrue(pd.isna(painel.at[pd.Timestamp('2024-01-13'), 'data_max_documental_eventos']))
        self.assertEqual(painel.at[pd.Timestamp('2024-01-03'), 'ids_eventos_por_categoria_json'], '{}')

        simultaneos = painel.loc[pd.Timestamp('2024-01-07')]
        self.assertEqual(simultaneos['ids_eventos_0a2d'], 'B')
        self.assertEqual(simultaneos['ids_eventos_3a6d'], 'A')
        self.assertEqual(simultaneos['data_max_documental_eventos'], pd.Timestamp('2024-01-05'))
        self.assertEqual(json.loads(simultaneos['ids_eventos_por_categoria_json']), {
            'incidente_cibernetico': ['B'], 'vulnerabilidade': ['A'],
        })
        ativos = contexto.loc[contexto.dia_com_contexto_eventos]
        self.assertTrue(ativos.data_max_documental_eventos.lt(ativos.data_alvo).all())

        eventos = auditoria.set_index('evento_id')
        self.assertEqual(eventos.at['A', 'data_primeira_fonte_primaria_utc'], pd.Timestamp('2024-01-03'))
        self.assertEqual(eventos.at['A', 'data_primeiro_dia_utilizavel_utc'], pd.Timestamp('2024-01-04'))
        self.assertEqual(eventos.at['B', 'data_primeiro_dia_utilizavel_utc'], pd.Timestamp('2024-01-06'))
        self.assertEqual(eventos.at['A', 'ids_fontes_primarias_primeira_data'], 'FA')
        self.assertEqual(eventos.at['A', 'dias_ativos_0a2d'], 2)
        self.assertEqual(eventos.at['A', 'dias_ativos_3a6d'], 2)
        self.assertTrue(eventos.at['SECUNDARIA', 'elegivel_contexto_qualquer_fonte'])
        self.assertFalse(eventos.loc[['SEM-DATA', 'SEM-DATA-PRIMARIA', 'SECUNDARIA', 'PAPEL-ERRADO'], 'elegivel_contexto_preditivo'].any())
        self.assertEqual(resumo['eventos_elegiveis'], 2)
        self.assertEqual(resumo['dias_alvo_com_contexto'], 4)
        json.dumps(resumo, allow_nan=False)

    def test_calendario_sem_eventos_e_data_ausente(self):
        contexto, auditoria, resumo = preparar_eventos(self.pasta, pd.date_range('2023-12-01', periods=2))
        self.assertFalse(contexto.dia_com_contexto_eventos.any())
        self.assertFalse(auditoria.usado_no_painel.any())
        self.assertEqual(resumo['eventos_usados_nos_dias_alvo'], 0)
        with self.assertRaisesRegex(ValueError, 'datas-alvo'):
            preparar_eventos(self.pasta, pd.DatetimeIndex([pd.NaT]))


if __name__ == '__main__':
    unittest.main()
