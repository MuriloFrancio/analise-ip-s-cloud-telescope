"""Executa o estudo retrospectivo de eventos, contagens e Isolation Forest."""

from __future__ import annotations

import argparse
import hashlib
import json
import platform
from pathlib import Path

import matplotlib
import numpy as np
import pandas as pd
import scipy
import statsmodels

from experimento05_metricas import bootstrap_blocos
from experimento06_catalogo import auditar_catalogo
from experimento06_estudo import (
    CHAVE_CASO, JANELAS, MIN_CONTROLES, BLOCO_TEMPORAL,
    analisar_eventos, concordancia_dias_unicos, criar_matriz, enriquecer_diario,
)
from experimento06_integracao import carregar_integracao
from experimento06_referencias import ajustar_referencias
from experimento06_relatorio import criar_graficos, escrever_relatorio

RAIZ = Path(__file__).resolve().parent.parent


def serializar_tabela(tabela):
    return json.loads(tabela.to_json(orient='records', date_format='iso', double_precision=15))


def distribuir_contagens(diario):
    obs = diario.dropna(subset=['pacotes', 'sensores'])
    linhas = []
    for escopo, g in obs.groupby('escopo'):
        media = g.pacotes.mean()
        linhas.append({
            'escopo': escopo, 'n_regiao_dias': len(g), 'n_datas': g.data_utc.nunique(),
            'media_pacotes': media, 'variancia_pacotes': g.pacotes.var(),
            'variancia_dividida_media': g.pacotes.var()/media if media > 0 else np.nan,
            'fracao_zeros': g.pacotes.eq(0).mean(),
            'p05_pacotes': g.pacotes.quantile(.05), 'mediana_pacotes': g.pacotes.median(),
            'p95_pacotes': g.pacotes.quantile(.95),
            'mediana_sensores': g.sensores.median(),
            'p95_taxa_por_sensor': g.taxa_por_sensor.quantile(.95),
        })
    return pd.DataFrame(linhas)


def incerteza_referencias(diario, semente):
    """Compara as perdas na mesma data e reamostra dias com todas as regiões."""
    rng = np.random.default_rng(semente)
    pares = diario.loc[np.isfinite(diario[['neg_log_score_poisson', 'neg_log_score_nb']]).all(axis=1)].copy()
    pares['delta_mae_log'] = pares.neg_log_score_poisson - pares.neg_log_score_nb
    pares['delta_mae_taxa'] = ((pares.pacotes-pares.mu_poisson).abs() -
                              (pares.pacotes-pares.mu_nb).abs()) / pares.sensores
    linhas = []
    for escopo, g in pares.groupby('escopo'):
        for periodo, recorte in [*g.groupby('periodo_contagem'), ('geral', g)]:
            dias = recorte.rename(columns={'data_utc': 'data_alvo', 'periodo_contagem': 'periodo'})
            dias = dias.groupby(['data_alvo', 'periodo'], as_index=False)[['delta_mae_log', 'delta_mae_taxa']].mean()
            for comprimento in (3, 7, 14):
                limites = bootstrap_blocos(dias, comprimento, 2000, rng)
                linhas.append({
                    'escopo': escopo, 'periodo': periodo, 'n_datas': len(dias),
                    'ganho_perda_log_nb': dias.delta_mae_log.mean(),
                    'ganho_mae_taxa_nb': dias.delta_mae_taxa.mean(),
                    **limites,
                })
    return pd.DataFrame(linhas)


def resumo_estudo(eventos, diario, matriz, tabelas, auditoria, catalogo, referencias, semente):
    efeitos = tabelas['efeitos_temporais_por_evento']
    ref = efeitos.loc[efeitos.ancora_referencia]
    por_janela = ref.groupby('janela_dias', as_index=False).agg(
        combinacoes_evento_escopo=('evento_id', 'size'),
        com_coorte_taxa=('n_regioes_taxa', lambda s: s.gt(0).sum()),
        com_coorte_nb=('n_regioes_nb', lambda s: s.gt(0).sum()),
        com_minimo_placebos_nb=('n_placebo_nb_calendario', lambda s: s.ge(MIN_CONTROLES).sum()),
        com_placebo_estrito_taxa=('n_placebo_taxa_estrito', lambda s: s.gt(0).sum()),
        com_placebo_estrito_nb=('n_placebo_nb_estrito', lambda s: s.gt(0).sum()),
    )
    amb = tabelas['candidatos_associacao']
    canonical = amb.loc[amb.ancora_referencia]
    return {
        'inicio_captura': diario.data_utc.min().date().isoformat(),
        'fim_captura': diario.data_utc.max().date().isoformat(),
        'eventos': len(eventos), 'datas_referencia': eventos.data_referencia.nunique(),
        'regioes': diario.regiao.nunique(),
        'escopos': sorted(diario.escopo.unique()),
        'linhas_matriz': len(matriz),
        'ancoras_evento_distintas': len(matriz[['evento_id', 'data_ancora']].drop_duplicates()),
        'linhas_painel_diario': len(diario),
        'regiao_dias_com_sensor_total': int(
            (diario.escopo.eq('TOTAL') & diario.pacotes.notna() & diario.sensores.gt(0)).sum()
        ),
        'linhas_painel_com_ambas_referencias': int(diario[['mu_poisson', 'mu_nb']].notna().all(axis=1).sum()),
        'janelas': JANELAS, 'minimo_placebos_para_quantis': MIN_CONTROLES,
        'bloco_bootstrap_evento_dias': BLOCO_TEMPORAL, 'replicas_bootstrap_evento': 499,
        'semente': semente,
        'efeitos_e_placebos_por_janela': serializar_tabela(por_janela),
        'estados_candidatos_ancora_principal': {k: int(v) for k, v in canonical.status_associacao.value_counts().items()},
        'concordancia_if_nb_dias_unicos': serializar_tabela(tabelas['concordancia_if_nb_dias_unicos']),
        'auditoria_integracao': auditoria,
        'auditoria_catalogo': catalogo,
        'metodologia_contagens': referencias,
        'ambiente': {'python': platform.python_version(), 'pandas': pd.__version__, 'numpy': np.__version__,
                     'scipy': scipy.__version__, 'statsmodels': statsmodels.__version__, 'matplotlib': matplotlib.__version__},
        'codigo': {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(
            set((RAIZ/'scripts').glob('experimento06_*.py')) | {
                Path(__file__), *[RAIZ/'scripts'/nome for nome in (
                    'validacao_contexto_eventos.py', 'experimento05_eventos.py', 'experimento05_metricas.py',
                )]
            }
        )},
    }


def executar(raiz, saida, semente):
    eventos, mapeamento, painel, auditoria = carregar_integracao(raiz)
    print(f'Entradas conferidas: {len(eventos)} eventos e {len(painel):,} linhas de tráfego.', flush=True)
    diario, comparacao, ajustes = ajustar_referencias(painel)
    diario = enriquecer_diario(diario)
    print('Referências Poisson e NB2 ajustadas por data e escopo.', flush=True)
    matriz = criar_matriz(eventos, mapeamento, diario)
    tabelas = analisar_eventos(eventos, mapeamento, diario, semente=semente)
    print(f'Estudo temporal calculado: {len(matriz):,} linhas na matriz.', flush=True)
    tabelas_catalogo, meta_catalogo = auditar_catalogo(raiz, diario.data_utc.min(), diario.data_utc.max())
    rel_if = tabelas['comparacao_isolation_forest']
    if_depois = rel_if.loc[rel_if.janela_dias.eq(7) & rel_if.lado.eq('depois'), [
        *CHAVE_CASO, 'regiao', 'dias_com_par_if_nb', 'dias_ambos', 'dias_so_if', 'dias_so_nb', 'dias_nenhum',
    ]]
    tabelas['candidatos_associacao'] = tabelas['candidatos_associacao'].merge(
        if_depois, on=[*CHAVE_CASO, 'regiao'], validate='one_to_one'
    ).merge(mapeamento[['evento_id', 'escopo', 'protocolo', 'porta']],
            on=['evento_id', 'escopo'], validate='many_to_one').merge(
                eventos[['evento_id', 'categoria', 'titulo', 'alcance_evento']],
                on='evento_id', validate='many_to_one',
            )
    tabelas.update(tabelas_catalogo)
    tabelas.update({
        'comparacao_referencias_estatisticas': comparacao,
        'incerteza_referencias_estatisticas': incerteza_referencias(diario, semente),
        'distribuicao_contagens': distribuir_contagens(diario),
        'ajustes_referencias_estatisticas': ajustes,
        'concordancia_if_nb_dias_unicos': concordancia_dias_unicos(matriz),
        'painel_diario_referencias': diario,
        'eventos_normalizados': eventos,
        'mapeamento_evento_escopo': mapeamento,
    })
    resumo = resumo_estudo(eventos, diario, matriz, tabelas, auditoria, meta_catalogo,
                          comparacao.attrs.get('metodologia_contagens', {}), semente)
    saida.mkdir(parents=True, exist_ok=True)
    tabelas['indice_graficos'] = criar_graficos(saida, matriz, comparacao)
    for nome, tabela in tabelas.items():
        tabela.to_csv(saida/f'{nome}.csv', index=False, encoding='utf-8-sig', lineterminator='\n')
    matriz.to_csv(saida/'matriz_evento_regiao_servico_dia.csv.gz', index=False, encoding='utf-8-sig',
                  lineterminator='\n', compression={'method': 'gzip', 'mtime': 0})
    escrever_relatorio(saida, resumo, tabelas)
    (saida/'resumo_experimento.json').write_text(
        json.dumps(resumo, ensure_ascii=False, indent=2, allow_nan=False)+'\n', encoding='utf-8'
    )
    return resumo


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--raiz', type=Path, default=RAIZ)
    parser.add_argument('--saida', type=Path, default=RAIZ/'outputs/experimento_06')
    parser.add_argument('--semente', type=int, default=42)
    args = parser.parse_args()
    executar(args.raiz.resolve(), args.saida.resolve(), args.semente)
    print(f'Artefatos em {args.saida}', flush=True)


if __name__ == '__main__':
    main()
