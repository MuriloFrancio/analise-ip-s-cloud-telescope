"""Casos sintéticos dos diagnósticos regionais."""

from pathlib import Path
import sys
import unittest

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from validacao_series_regionais import diagnosticar_series, estimar_efeitos_sazonais


def painel_sintetico(datas, pacotes, sensores=1, cobertura=True):
    return pd.DataFrame({
        "regiao": "sa-east-1",
        "dia_utc": datas,
        "pacotes": pacotes,
        "sensores_observados": sensores,
        "cobertura": cobertura,
    })


class TestValidacaoSeriesRegionais(unittest.TestCase):
    def test_autocorrelacao_mantem_lacunas_calendario(self):
        datas = pd.date_range("2024-02-01", periods=11).delete(6)
        painel = painel_sintetico(datas, [1, 2, 9999, 4, 5, 6, 8, 9, 10, 11])
        painel.loc[2, "cobertura"] = False
        cobertura, acf, _ = diagnosticar_series(painel)

        self.assertEqual(cobertura.iloc[0].n_dias_sem_cobertura, 2)
        self.assertEqual(cobertura.iloc[0].n_dias_observados, 9)
        acf = acf.set_index(["serie", "defasagem_dias"])
        log_taxa = acf.loc[("log_taxa", 1)]
        esperado = np.corrcoef(np.log1p([2, 5, 6, 9, 10, 11]), np.log1p([1, 4, 5, 8, 9, 10]))[0, 1]
        self.assertEqual(log_taxa.n_pares, 6)
        self.assertAlmostEqual(log_taxa.autocorrelacao, esperado)
        residuo = acf.loc[("residuo_ingenuo_7d", 1)]
        self.assertEqual(residuo.n_pares, 1)
        self.assertTrue(pd.isna(residuo.autocorrelacao))

    def test_dispersao_controla_exposicao_e_dia_semana(self):
        datas = pd.date_range("2024-02-01", periods=28)
        exposicao = 1 + np.arange(len(datas)) % 5
        # Uma taxa fixa por dia da semana gera variação bruta e ajuste exato.
        pacotes = (10 + 20 * datas.dayofweek) * exposicao
        painel = painel_sintetico(datas, pacotes, exposicao)
        resultado, _, _ = diagnosticar_series(painel)
        regiao = resultado.iloc[0]

        self.assertGreater(regiao.indice_dispersao_bruto, 1)
        self.assertEqual(regiao.n_sensores_dia_observados, exposicao.sum())
        self.assertEqual(regiao.n_dias_poisson, 28)
        self.assertEqual(regiao.gl_pearson_poisson, 21)
        self.assertAlmostEqual(regiao.dispersao_pearson_poisson, 0)

    def test_dispersao_registra_grupos_sem_contagem_e_rejeita_exposicao_nula(self):
        datas = pd.date_range("2024-02-01", periods=14)
        painel = painel_sintetico(datas, np.where(datas.dayofweek == 0, 0, 5))
        resultado, _, _ = diagnosticar_series(painel)
        regiao = resultado.iloc[0]
        self.assertEqual(regiao.n_dias_media_poisson_zero, 2)
        self.assertEqual(regiao.gl_pearson_poisson, 6)

        painel.loc[0, "sensores_observados"] = 0
        with self.assertRaisesRegex(ValueError, "exposição positiva"):
            diagnosticar_series(painel)

    def test_sazonal_usa_janela_comum_e_preserva_eventos_codatas(self):
        evento = pd.Timestamp("2024-02-17")
        datas = pd.date_range("2024-01-01", "2024-02-23")
        pulso = (datas > evento) & (datas <= evento + pd.Timedelta(days=3))
        pacotes = np.exp2(datas.dayofweek.to_numpy() + pulso) - 1
        painel = painel_sintetico(datas, pacotes)
        painel.loc[painel.dia_utc == evento, "cobertura"] = False

        comparacoes = pd.DataFrame({
            "evento_id": ["A", "B", "A", "C", "D"],
            "regiao_aws": "sa-east-1",
            "escopo_trafego": ["REGIONAL_TOTAL", "REGIONAL_TOTAL", "TCP", "REGIONAL_TOTAL", "REGIONAL_TOTAL"],
            "data_evento": [evento, evento, evento, "2024-01-06", "2024-02-16"],
            "janela_dias": 3,
            "status": "completo",
        })
        saida = estimar_efeitos_sazonais(painel, comparacoes)

        self.assertListEqual(saida.evento_id.tolist(), ["A", "B", "A", "C", "D"])
        self.assertListEqual(saida.status_sazonal.tolist(), [
            "completo", "completo", "escopo_sem_serie_regional",
            "historico_sazonal_insuficiente", "janela_painel_incompleta",
        ])
        np.testing.assert_allclose(saida.efeito_log_bruto_mesma_amostra.iloc[:2], -np.log(2))
        np.testing.assert_allclose(saida.efeito_log_sazonal.iloc[:2], np.log(2))
        self.assertTrue(saida.efeito_log_sazonal.iloc[2:].isna().all())
        self.assertTrue((~saida.mesmo_sinal.iloc[:2]).all())


if __name__ == "__main__":
    unittest.main()
