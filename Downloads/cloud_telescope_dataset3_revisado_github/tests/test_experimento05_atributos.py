"""Regressões de calendário e de corte temporal nos atributos do Experimento 5."""

from pathlib import Path
import sys
import unittest

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from experimento05_atributos import ATRIBUTOS_IF, ATRIBUTOS_TRAFEGO, preparar_atributos


def painel_sintetico():
    datas = pd.date_range('2023-10-01', '2023-11-28')
    indice = pd.MultiIndex.from_product(
        [['regiao-a', 'regiao-b'], datas], names=['regiao', 'dia_utc'],
    )
    painel = indice.to_frame(index=False)
    dia = (painel.dia_utc - datas[0]).dt.days
    regiao = painel.regiao.eq('regiao-b').astype(int)
    painel['sensores_observados'] = 1 + (dia + regiao) % 4
    taxa = 100 + dia + 13 * ((dia + regiao) % 5) + 2 * dia.pow(2) % 11
    painel['pacotes'] = painel.sensores_observados * taxa
    painel['cobertura'] = True
    return painel


class TestAtributosExperimento05(unittest.TestCase):
    def test_alvo_e_futuro_ficam_fora_dos_atributos(self):
        painel = painel_sintetico()
        corte = pd.Timestamp('2023-11-07')
        original, _ = preparar_atributos(painel)
        alterado = painel.copy()
        alterado.loc[alterado.dia_utc.ge(corte), 'pacotes'] *= 10
        alterado.loc[alterado.dia_utc.ge(corte), 'sensores_observados'] *= 2
        alterado['score_anomalia'] = 1_000_000
        alterado['pacotes_por_sensor'] = 1_000_000
        observado, _ = preparar_atributos(alterado)

        colunas = [
            'regiao', 'data_alvo', 'data_origem', 'data_max_trafego_atributos',
            'data_escore_if', 'data_max_treino_if', 'mediana_movel_taxa',
            *ATRIBUTOS_TRAFEGO, *ATRIBUTOS_IF,
        ]
        pd.testing.assert_frame_equal(
            original.loc[original.data_alvo.le(corte), colunas],
            observado.loc[observado.data_alvo.le(corte), colunas],
        )
        np.testing.assert_allclose(
            observado.loc[observado.data_alvo.eq(corte), 'taxa_observada'],
            5 * original.loc[original.data_alvo.eq(corte), 'taxa_observada'],
        )

    def test_reajuste_semanal_nao_aprende_com_a_data_pontuada(self):
        painel = painel_sintetico()
        segunda = pd.Timestamp('2023-11-06')
        alvo = segunda + pd.Timedelta(days=1)
        original, metadados = preparar_atributos(painel)
        alterado = painel.copy()
        indice = alterado.regiao.eq('regiao-a') & alterado.dia_utc.eq(segunda)
        alterado.loc[indice, 'pacotes'] *= 100
        observado, _ = preparar_atributos(alterado)

        outra_regiao = original.regiao.eq('regiao-b') & original.data_alvo.eq(alvo)
        linha = original.loc[outra_regiao].iloc[0]
        self.assertTrue(np.isfinite(linha.escore_if_lag_1))
        self.assertEqual(linha.data_escore_if, segunda)
        self.assertEqual(linha.data_max_treino_if, segunda - pd.Timedelta(days=1))
        self.assertEqual(linha.escore_if_lag_1, observado.loc[outra_regiao, 'escore_if_lag_1'].item())
        validos = original.dropna(subset=list(ATRIBUTOS_IF))
        self.assertTrue(validos.data_max_treino_if.lt(validos.data_escore_if).all())
        self.assertTrue(validos.data_escore_if.eq(validos.data_origem).all())
        self.assertTrue(all(
            t['data_max_treino'] < t['inicio_semana_utc'] and t['dias_treino'] >= 14
            for t in metadados['if']['treinos']
        ))

    def test_lacunas_sao_datas_ausentes_e_nao_comprimem_defasagens(self):
        painel = painel_sintetico()
        lacuna = pd.Timestamp('2023-11-12')
        alvo = lacuna + pd.Timedelta(days=1)
        regional = painel.regiao.eq('regiao-a')
        painel.loc[regional & painel.dia_utc.eq(alvo), 'cobertura'] = False
        painel = painel.loc[~(regional & painel.dia_utc.eq(lacuna))]
        resultado, _ = preparar_atributos(painel)

        self.assertEqual(len(resultado), len(painel) + 1)
        regioes = resultado.loc[resultado.regiao.eq('regiao-a')].set_index('data_alvo')
        atual = regioes.loc[alvo]
        self.assertTrue(pd.isna(regioes.at[lacuna, 'taxa_observada']))
        self.assertTrue(pd.isna(atual.alvo_log))
        self.assertTrue(pd.isna(atual.log_taxa_lag_1))
        self.assertTrue(pd.isna(atual.escore_if_lag_1))
        self.assertTrue(pd.isna(atual.data_escore_if))
        self.assertTrue(pd.isna(atual.data_max_treino_if))
        self.assertEqual(atual.data_max_trafego_atributos, lacuna - pd.Timedelta(days=1))

        inicio = alvo - pd.Timedelta(days=7)
        observado = regioes.loc[inicio : lacuna, 'taxa_observada']
        self.assertAlmostEqual(atual.log_taxa_lag_7, np.log1p(observado.iloc[0]))
        self.assertAlmostEqual(atual.mediana_movel_taxa, observado.median())
        self.assertTrue(pd.isna(regioes.at[lacuna + pd.Timedelta(days=7), 'log_taxa_lag_7']))


if __name__ == '__main__':
    unittest.main()
