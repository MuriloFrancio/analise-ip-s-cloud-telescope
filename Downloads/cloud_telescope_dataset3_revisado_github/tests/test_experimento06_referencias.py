"""Regressões de cronologia, exposição e convergência das referências de contagem."""

from pathlib import Path
import sys
import unittest
from unittest.mock import patch

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from experimento06_referencias import ajustar_referencias


def painel_sintetico():
    indice = pd.MultiIndex.from_product(
        [['regiao-a', 'regiao-b'], pd.date_range('2024-01-01', periods=35)],
        names=['regiao', 'data_utc'],
    )
    painel = indice.to_frame(index=False).assign(escopo='TOTAL')
    dia = painel.data_utc.dt.day
    regiao = painel.regiao.eq('regiao-b').astype(int)
    painel['sensores'] = 2 + (dia + regiao) % 5
    media = painel.sensores * (100 + painel.data_utc.dt.dayofweek * 20 + 30 * regiao)
    alfa = .45
    painel['pacotes'] = np.random.default_rng(71).negative_binomial(1 / alfa, 1 / (1 + alfa * media))
    return painel


class TestReferenciasContagem(unittest.TestCase):
    def test_semana_alvo_fora_do_ajuste_e_exposicao_como_offset(self):
        p = painel_sintetico()
        segunda = pd.Timestamp('2024-01-22')
        semana = p.data_utc.between(segunda, segunda + pd.Timedelta(days=6))
        dados_a, _, _ = ajustar_referencias(p)
        alterado = p.copy()
        alterado.loc[semana, 'sensores'] *= 2
        alterado.loc[semana, 'pacotes'] = 0
        dados_b, _, diag = ajustar_referencias(alterado)
        a = dados_a.loc[dados_a.bloco_contagem.eq(segunda)]
        b = dados_b.loc[dados_b.bloco_contagem.eq(segunda)]

        self.assertEqual(len(a), 14)
        self.assertTrue(b.data_max_treino_contagem.eq(segunda - pd.Timedelta(days=1)).all())
        self.assertTrue(diag.loc[diag.n_regiao_dias_mu_nb.gt(0), 'n_datas_treino'].ge(21).all())
        np.testing.assert_allclose(b.alpha_nb, a.alpha_nb)
        for modelo in ('poisson', 'nb'):
            np.testing.assert_allclose(b[f'mu_{modelo}'], 2 * a[f'mu_{modelo}'])
            np.testing.assert_allclose(b[f'residuo_log_{modelo}'], -np.log1p(a[f'mu_{modelo}'] / a.sensores))
            self.assertTrue(np.isfinite(b[f'neg_log_score_{modelo}']).all())
            self.assertTrue(b[f'pi90_{modelo}_lo'].le(b[f'pi90_{modelo}_hi']).all())

    def test_alvo_ausente_e_exposicao_ausente_tem_coberturas_distintas(self):
        painel = painel_sintetico()
        hoje = pd.Timestamp('2024-01-22')
        painel.loc[painel.regiao.eq('regiao-a') & painel.data_utc.eq(hoje), 'sensores'] = 0
        painel.loc[painel.regiao.eq('regiao-b') & painel.data_utc.eq(hoje), 'pacotes'] = np.nan
        dados, comparacao, _ = ajustar_referencias(painel)
        corte = dados.loc[dados.data_utc.eq(hoje)].set_index('regiao')

        self.assertTrue(pd.isna(corte.at['regiao-a', 'mu_nb']))
        self.assertEqual(corte.at['regiao-a', 'estado_nb'], 'sem_exposicao')
        self.assertTrue(np.isfinite(corte.at['regiao-b', 'mu_nb']))
        self.assertTrue(pd.isna(corte.at['regiao-b', 'neg_log_score_nb']))
        self.assertTrue(pd.isna(corte.at['regiao-b', 'residuo_pearson_nb']))
        self.assertTrue(np.isfinite(corte.at['regiao-b', 'pi90_nb_hi']))
        geral = comparacao.loc[comparacao.periodo.eq('geral')].iloc[0]
        self.assertEqual(geral.n_regiao_dias, 26)
        self.assertEqual(geral.n_datas, 13)

    def test_falha_ml_usa_alpha_de_treino_e_registra_metodo(self):
        with patch('experimento06_referencias._discreta_nb', side_effect=FloatingPointError):
            dados, comparacao, ajustes = ajustar_referencias(painel_sintetico())
        fits = ajustes.loc[ajustes.n_regiao_dias_mu_nb.gt(0)]
        self.assertEqual(len(fits), 2)
        self.assertTrue(fits.estado_nb.eq('ajustado_glm_alpha_momentos').all())
        self.assertTrue(fits.erro_nb_ml.eq('FloatingPointError').all())
        self.assertTrue(fits.alpha_nb.eq(fits.alpha_nb_inicial_momentos).all())
        self.assertTrue(dados.loc[dados.mu_nb.notna(), 'estado_nb'].eq('ajustado_glm_alpha_momentos').all())
        geral = comparacao.loc[comparacao.periodo.eq('geral')].iloc[0]
        self.assertEqual(geral.n_regiao_dias_nb_alpha_momentos, geral.n_regiao_dias)

    def test_escopo_sem_contagens_positivas_fica_sem_previsao(self):
        painel = painel_sintetico().assign(escopo='UDP/9999', pacotes=0)
        dados, comparacao, ajustes = ajustar_referencias(painel)
        self.assertTrue(dados.mu_nb.isna().all())
        self.assertTrue(dados.pi90_poisson_hi.isna().all())
        self.assertTrue(comparacao.n_regiao_dias.eq(0).all())
        self.assertTrue(comparacao.neg_log_score_nb.isna().all())
        self.assertIn('historico_sem_contagem_positiva', set(ajustes.estado_nb))


if __name__ == '__main__':
    unittest.main()
