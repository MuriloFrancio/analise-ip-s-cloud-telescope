"""Avalia contribuição preditiva do Dataset B em previsões regionais a um dia."""

from __future__ import annotations

import argparse
import hashlib
import json
import platform
from pathlib import Path

import numpy as np
import pandas as pd
import matplotlib
import scipy
import sklearn
import threadpoolctl
from sklearn.compose import ColumnTransformer
from sklearn.linear_model import Ridge
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder, StandardScaler
from threadpoolctl import threadpool_limits

from experimento05_atributos import ATRIBUTOS_IF, ATRIBUTOS_TRAFEGO, preparar_atributos
from experimento05_eventos import ATRIBUTOS_EVENTOS, preparar_eventos
from experimento05_metricas import avaliar_previsoes
from experimento05_relatorio import escrever_relatorio, gerar_graficos

RAIZ = Path(__file__).resolve().parent.parent
UM_DIA = pd.Timedelta(days=1)
PERIODOS = (
    ('desenvolvimento', '2023-11-16', '2024-01-31'),
    ('fevereiro', '2024-02-01', '2024-02-29'),
)
CORTE_DISTRIBUICAO_INICIAL = pd.Timestamp('2023-11-15')
TAMANHO_BLOCO_AVALIACAO = 7
MIN_DATAS_TREINO = 21
DATAS_VALIDACAO_INTERNA = 7
LAMBDAS = (0.001, 0.01, 0.1)
CENARIOS = {'expansivo': None, 'janela_56d': 56}
MODELOS = {
    'M0': ATRIBUTOS_TRAFEGO,
    'M1': (*ATRIBUTOS_TRAFEGO, *ATRIBUTOS_IF),
    'M2': (*ATRIBUTOS_TRAFEGO, *ATRIBUTOS_EVENTOS),
    'M3': (*ATRIBUTOS_TRAFEGO, *ATRIBUTOS_IF, *ATRIBUTOS_EVENTOS),
}
PROVENIENCIA = [
    'data_max_trafego_atributos', 'data_escore_if', 'data_max_treino_if',
    'data_max_documental_eventos', 'ids_eventos_ativos',
]
CONTEXTO = [
    *ATRIBUTOS_EVENTOS, 'dia_com_contexto_eventos', 'categorias_eventos_ativos',
    'ids_eventos_por_categoria_json',
]


def ler_csv(path):
    return pd.read_csv(path, encoding='utf-8-sig', float_precision='round_trip')


def assinatura(path):
    path = path.resolve()
    with path.open('rb') as arquivo:
        sha256 = hashlib.file_digest(arquivo, 'sha256').hexdigest()
    caminho = path.relative_to(RAIZ) if path.is_relative_to(RAIZ) else path
    return {'arquivo': caminho.as_posix(), 'bytes': path.stat().st_size, 'sha256': sha256}


def auditar_base(base):
    """Valida a ordem temporal e marca aptidão para previsão e para avaliação."""
    base = base.copy()
    if base[['regiao', 'data_alvo']].isna().any().any() or base.duplicated(['regiao', 'data_alvo']).any():
        raise ValueError('A chave região × data alvo deve estar preenchida e ser única.')
    if not base.data_origem.eq(base.data_alvo - UM_DIA).all():
        raise ValueError('A origem da previsão deve ser o dia UTC imediatamente anterior ao alvo.')
    base['apto_atributos_trafego'] = np.isfinite(base[list(ATRIBUTOS_TRAFEGO)]).all(axis=1)
    base['apto_atributos_if'] = np.isfinite(base[list(ATRIBUTOS_IF)]).all(axis=1)
    base['apto_atributos_eventos'] = np.isfinite(base[list(ATRIBUTOS_EVENTOS)]).all(axis=1)
    contagens = base[list(ATRIBUTOS_EVENTOS)]
    if not (contagens.ge(0) & contagens.eq(np.floor(contagens))).all().all():
        raise ValueError('As contagens de eventos devem ser inteiras e não negativas.')
    if not base.dia_com_contexto_eventos.eq(contagens.sum(axis=1).gt(0)).all():
        raise ValueError('A presença de contexto deve corresponder às contagens de eventos.')
    base['tem_alvo_observado'] = np.isfinite(base.alvo_log) & np.isfinite(base.taxa_observada)
    base['historico_no_corte'] = (
        base.data_max_trafego_atributos.le(base.data_origem)
        | (~base.apto_atributos_trafego & base.data_max_trafego_atributos.isna())
    )
    base['escore_if_no_corte'] = (
        (base.data_escore_if.eq(base.data_origem) & base.data_max_treino_if.lt(base.data_escore_if))
        | (~base.apto_atributos_if & base.data_escore_if.isna() & base.data_max_treino_if.isna())
    )
    base['eventos_no_corte'] = (
        (base.data_max_documental_eventos.le(base.data_origem) & base.dia_com_contexto_eventos)
        | (base.data_max_documental_eventos.isna() & ~base.dia_com_contexto_eventos)
    )
    verificacoes = ['historico_no_corte', 'escore_if_no_corte', 'eventos_no_corte']
    if not base[verificacoes].all().all():
        falhas = base.loc[~base[verificacoes].all(axis=1), ['regiao', 'data_alvo', *verificacoes]]
        raise ValueError(f'Falha na ordem temporal:\n{falhas.head().to_string(index=False)}')
    base['apto_prever'] = (
        base.apto_atributos_trafego & base.apto_atributos_if & base.apto_atributos_eventos
        & np.isfinite(base.mediana_movel_taxa)
    )
    return base.sort_values(['data_alvo', 'regiao']).reset_index(drop=True)


def historico(treino_comum, corte_exclusivo, limite_dias):
    anterior = treino_comum.data_alvo.lt(corte_exclusivo)
    if limite_dias is not None:
        anterior &= treino_comum.data_alvo.ge(corte_exclusivo - pd.Timedelta(days=limite_dias))
    return treino_comum.loc[anterior]


def ajustar_ridge(treino, atributos, penalidade):
    transformacao = ColumnTransformer([
        ('numericos', StandardScaler(), list(atributos)),
        ('regiao', OneHotEncoder(handle_unknown='ignore', sparse_output=False), ['regiao']),
    ])
    ajuste = Pipeline([
        ('atributos', transformacao),
        ('ridge', Ridge(alpha=len(treino) * penalidade, solver='cholesky')),
    ])
    return ajuste.fit(treino, treino.alvo_log)


def prever_log(ajuste, observacoes):
    return np.maximum(ajuste.predict(observacoes), 0.)


def selecionar_penalidade(treino):
    datas = treino.data_alvo.drop_duplicates().sort_values()
    inicio_validacao = datas.iloc[-DATAS_VALIDACAO_INTERNA]
    antes = treino.loc[treino.data_alvo.lt(inicio_validacao)]
    depois = treino.loc[treino.data_alvo.ge(inicio_validacao)]
    resultados = []
    for penalidade in LAMBDAS:
        ajuste = ajustar_ridge(antes, MODELOS['M0'], penalidade)
        erro = np.abs(depois.alvo_log.to_numpy() - prever_log(ajuste, depois))
        mae = pd.Series(erro, index=depois.data_alvo).groupby(level=0).mean().mean()
        resultados.append((float(mae), penalidade))
    escolha = min(resultados)[1]
    return escolha, inicio_validacao, depois.data_alvo.max(), resultados


def gerar_previsoes(base, *, periodos=PERIODOS):
    """Separa blocos por datas inteiras e ajusta todos os modelos nas mesmas linhas."""
    comum = base.loc[base.apto_prever & base.tem_alvo_observado]
    previsoes, auditorias, ajustes = [], [], []
    colunas_auditoria = [
        'regiao', 'data_alvo', 'data_origem', *PROVENIENCIA, *CONTEXTO,
        'apto_atributos_trafego', 'apto_atributos_if', 'apto_atributos_eventos',
        'historico_no_corte', 'escore_if_no_corte', 'eventos_no_corte',
        'apto_prever', 'tem_alvo_observado',
    ]
    colunas_previsao = [
        'regiao', 'data_alvo', 'data_origem', 'taxa_observada', 'alvo_log',
        'log_taxa_lag_1', *PROVENIENCIA, *CONTEXTO,
    ]
    with threadpool_limits(limits=1):
        for periodo, inicio, fim in periodos:
            inicio, fim = pd.Timestamp(inicio), pd.Timestamp(fim)
            if fim < inicio:
                raise ValueError('Período cronológico inválido.')
            penalidades_fevereiro = {}
            if periodo == 'fevereiro':
                candidatos_fevereiro = {
                    cenario: historico(comum, inicio, dias) for cenario, dias in CENARIOS.items()
                }
                if all(tr.data_alvo.nunique() >= MIN_DATAS_TREINO for tr in candidatos_fevereiro.values()):
                    penalidades_fevereiro = {
                        cenario: selecionar_penalidade(treino)
                        for cenario, treino in candidatos_fevereiro.items()
                    }
            for data_bloco in pd.date_range(inicio, fim, freq=f'{TAMANHO_BLOCO_AVALIACAO}D'):
                fim_bloco = min(data_bloco + pd.Timedelta(days=TAMANHO_BLOCO_AVALIACAO-1), fim)
                prova = base.loc[base.data_alvo.between(data_bloco, fim_bloco)]
                if prova.empty:
                    continue
                todos_treinos = {
                    cenario: historico(comum, data_bloco, dias) for cenario, dias in CENARIOS.items()
                }
                bloco_disponivel = all(
                    tr.data_alvo.nunique() >= MIN_DATAS_TREINO for tr in todos_treinos.values()
                ) and (periodo != 'fevereiro' or bool(penalidades_fevereiro))
                para_prever = prova.loc[prova.apto_prever]
                for cenario, treino in todos_treinos.items():
                    selecao = None
                    if bloco_disponivel:
                        if periodo == 'fevereiro':
                            selecao = penalidades_fevereiro[cenario]
                        else:
                            selecao = selecionar_penalidade(treino)
                    inicio_treino, fim_treino = treino.data_alvo.min(), treino.data_alvo.max()
                    if pd.notna(fim_treino) and fim_treino >= data_bloco:
                        raise RuntimeError('O treino deve terminar antes do bloco avaliado.')
                    if selecao is None:
                        penalidade, inicio_interno, fim_interno, perdas = np.nan, pd.NaT, pd.NaT, []
                    else:
                        penalidade, inicio_interno, fim_interno, perdas = selecao
                    bloco = data_bloco.date().isoformat()
                    audit = prova[colunas_auditoria].assign(
                        cenario=cenario, periodo=periodo, bloco=bloco,
                        bloco_treino_disponivel=selecao is not None,
                        n_datas_treino=treino.data_alvo.nunique(),
                        n_regiao_dias_treino=len(treino),
                        data_inicio_treino_ridge=inicio_treino,
                        data_max_alvo_treino_ridge=fim_treino,
                        data_max_alvo_validacao_interna=fim_interno,
                        penalidade_l2=penalidade,
                        prevista=prova.apto_prever & (selecao is not None),
                    )
                    audit['avaliada'] = audit.prevista & audit.tem_alvo_observado
                    audit['treino_ridge_no_corte'] = fim_treino <= audit.data_origem if pd.notna(fim_treino) else True
                    audit['validacao_interna_no_corte'] = fim_interno <= audit.data_origem if pd.notna(fim_interno) else True
                    if not audit[['treino_ridge_no_corte', 'validacao_interna_no_corte']].all().all():
                        raise RuntimeError('Ajuste ou validação interna usa data posterior à origem.')
                    auditorias.append(audit)
                    if selecao is None or para_prever.empty:
                        continue
                    ajustes.extend(
                        {
                            'cenario': cenario, 'periodo': periodo, 'bloco': bloco,
                            'data_inicio_bloco': data_bloco, 'data_fim_bloco': fim_bloco,
                            'data_inicio_treino': inicio_treino, 'data_fim_treino': fim_treino,
                            'n_datas_treino': treino.data_alvo.nunique(),
                            'n_regiao_dias_treino': len(treino), 'n_regioes_treino': treino.regiao.nunique(),
                            'data_inicio_validacao_interna': inicio_interno,
                            'data_fim_validacao_interna': fim_interno,
                            'penalidade_candidata': candidata,
                            'mae_log_validacao_interna_m0': mae,
                            'selecionada': candidata == penalidade,
                        }
                        for mae, candidata in perdas
                    )
                    base_pred = para_prever[colunas_previsao].assign(
                        cenario=cenario, periodo=periodo, bloco=bloco,
                    )
                    for modelo, atributos in MODELOS.items():
                        ajuste = ajustar_ridge(treino, atributos, penalidade)
                        estimativa = prever_log(ajuste, para_prever)
                        previsoes.append(base_pred.assign(
                            modelo=modelo, previsao_log=estimativa, previsao_taxa=np.expm1(estimativa)
                        ))
                    mediana = para_prever.mediana_movel_taxa.to_numpy()
                    previsoes.append(base_pred.assign(
                        modelo='Mediana', previsao_log=np.log1p(mediana), previsao_taxa=mediana
                    ))
    if not previsoes:
        raise ValueError('Histórico cronológico insuficiente para gerar previsões comuns.')
    previsoes = pd.concat(previsoes, ignore_index=True).sort_values(
        ['cenario', 'data_alvo', 'regiao', 'modelo']
    ).reset_index(drop=True)
    if not np.isfinite(previsoes[['previsao_log', 'previsao_taxa']]).all().all():
        raise ValueError('O ajuste produziu uma previsão não finita.')
    return previsoes, pd.concat(auditorias, ignore_index=True), pd.DataFrame(ajustes)


def diagnosticar_dados(base):
    inicial = base.loc[base.data_alvo.le(CORTE_DISTRIBUICAO_INICIAL)]
    comum = inicial.loc[inicial.apto_prever & inicial.tem_alvo_observado]
    linhas = []
    conjuntos = [
        ('taxa_inicial_observada', inicial, ['taxa_observada', 'alvo_log']),
        ('coorte_inicial_comum', comum, ['taxa_observada', 'alvo_log', *MODELOS['M3']]),
    ]
    for amostra, dados, atributos in conjuntos:
        for atributo in atributos:
            serie = dados[atributo].dropna()
            q = serie.quantile([.01, .05, .5, .95, .99])
            linhas.append({
                'amostra': amostra, 'atributo': atributo, 'n_valores': len(serie),
                'n_datas': dados.loc[serie.index, 'data_alvo'].nunique(), 'missing': len(dados)-len(serie),
                'assimetria_fisher': serie.skew(), 'min': serie.min(), 'p01': q[.01], 'p05': q[.05],
                'mediana': q[.5], 'p95': q[.95], 'p99': q[.99], 'max': serie.max(),
            })
    autocorrelacao = []
    for nome, dados in [('inicial', inicial), ('painel_completo', base)]:
        for regiao, grupo in dados.groupby('regiao'):
            z = grupo.set_index('data_alvo').alvo_log.asfreq('D')
            for lag in (1, 3, 7, 14):
                antes = z.shift(lag)
                n_pares = int((z.notna() & antes.notna()).sum())
                r = z.corr(antes) if n_pares >= 3 else np.nan
                autocorrelacao.append({
                    'amostra': nome, 'regiao': regiao, 'defasagem_dias': lag,
                    'n_pares': n_pares, 'correlacao': r,
                })
    return pd.DataFrame(linhas), pd.DataFrame(autocorrelacao)


def resumir_escores_legados(path):
    escores = ler_csv(path)
    if escores.duplicated(['regiao', 'dia_utc']).any():
        raise ValueError('O arquivo legado tem chaves região-dia repetidas.')
    return {
        'linhas': len(escores),
        'regioes': escores.regiao.nunique(),
        'pontuacoes_finitas': int(np.isfinite(escores.score_anomalia).sum()),
        'por_particao': {
            etapa: {'n': len(grupo), 'inicio_utc': grupo.dia_utc.min(), 'fim_utc': grupo.dia_utc.max()}
            for etapa, grupo in escores.groupby('particao')
        },
        'utilizado_como_atributo': False,
    }


def contar_cobertura(auditoria):
    colunas = ['apto_atributos_trafego', 'apto_atributos_if', 'apto_prever',
               'tem_alvo_observado', 'prevista', 'avaliada']
    saida = []
    for (cenario, periodo), dados in auditoria.groupby(['cenario', 'periodo']):
        dias_avaliados = dados.loc[dados.avaliada, 'data_alvo']
        linha = {
            'cenario': cenario, 'periodo': periodo, 'linhas_calendario': len(dados),
            'datas_calendario': dados.data_alvo.nunique(),
            'datas_avaliadas': dias_avaliados.nunique(),
            'primeira_data_avaliada': dias_avaliados.min().date().isoformat() if len(dias_avaliados) else None,
            'ultima_data_avaliada': dias_avaliados.max().date().isoformat() if len(dias_avaliados) else None,
            'linhas_sem_treino_suficiente': int((~dados.bloco_treino_disponivel).sum()),
        }
        linha.update({coluna: int(dados[coluna].sum()) for coluna in colunas})
        saida.append(linha)
    return saida


def argumentos():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--painel', type=Path, default=RAIZ/'outputs/ml_regional/cobertura_e_series_regiao_dia.csv')
    p.add_argument('--eventos', type=Path, default=RAIZ/'dados_externos/dataset_b_v02')
    p.add_argument('--escores-legados', type=Path,
                   default=RAIZ/'outputs/ml_regional/experimento_01/pontuacoes_regiao_dia.csv')
    p.add_argument('--saida', type=Path, default=RAIZ/'outputs/experimento_05')
    p.add_argument('--semente', type=int, default=42)
    p.add_argument('--n-bootstrap', type=int, default=4000)
    return p.parse_args()


def main():
    args = argumentos()
    painel = ler_csv(args.painel)
    atributos, meta_atributos = preparar_atributos(painel, semente=args.semente)
    eventos, disponiveis, meta_eventos = preparar_eventos(args.eventos, atributos.data_alvo)
    base = auditar_base(atributos.merge(eventos, on='data_alvo', how='left', validate='many_to_one'))
    distribuicoes, autocorrelacoes = diagnosticar_dados(base)
    previsoes, auditoria, ajustes = gerar_previsoes(base)
    avaliaveis = previsoes.loc[previsoes.alvo_log.notna() & previsoes.taxa_observada.notna()]
    metricas = avaliar_previsoes(avaliaveis, semente=args.semente, n_boot=args.n_bootstrap)

    tabelas = {
        **metricas,
        'previsoes_fora_amostra': previsoes,
        'auditoria_vazamento_temporal': auditoria,
        'ajustes_por_bloco': ajustes,
        'distribuicao_atributos': distribuicoes,
        'autocorrelacao_alvo': autocorrelacoes,
        'disponibilidade_eventos': disponiveis,
    }
    entradas = {
        'painel': args.painel, 'escores_legados': args.escores_legados,
        **{nome: args.eventos / f'{nome}.csv' for nome in (
            'eventos', 'fontes', 'eventos_fontes', 'eventos_indicadores',
        )},
    }
    resumo = {
        'alvo': 'log1p de pacotes por sensor identificado no dia alvo UTC',
        'previsao': 'um dia à frente, realizada ao final do dia UTC anterior',
        'semente': args.semente, 'n_bootstrap': args.n_bootstrap,
        'periodos': {nome: {'inicio': inicio, 'fim': fim} for nome, inicio, fim in PERIODOS},
        'dias_treino_por_cenario': CENARIOS, 'dias_por_bloco_avaliacao': TAMANHO_BLOCO_AVALIACAO,
        'min_datas_treino': MIN_DATAS_TREINO, 'datas_validacao_interna': DATAS_VALIDACAO_INTERNA,
        'lambdas': LAMBDAS, 'modelos': MODELOS, 'regiao_one_hot': True,
        'limite_justificativa_transformacao_utc': CORTE_DISTRIBUICAO_INICIAL.date().isoformat(),
        'painel': {
            'regioes': base.regiao.nunique(), 'dias': base.data_alvo.nunique(),
            'regiao_dias': len(base), 'regiao_dias_com_alvo': int(base.tem_alvo_observado.sum()),
            'regiao_dias_com_atributos_comuns': int(base.apto_prever.sum()),
        },
        'cobertura': contar_cobertura(auditoria),
        'escores_legados_inspecionados': resumir_escores_legados(args.escores_legados),
        'atributos_de_trafego_e_if': meta_atributos, 'publicacoes_dataset_b': meta_eventos,
        'comparacao_modelos': json.loads(metricas['comparacao_modelos'].to_json(
            orient='records', double_precision=15, date_format='iso'
        )),
        'ablacoes': json.loads(metricas['ablacoes'].to_json(
            orient='records', double_precision=15, date_format='iso'
        )),
        'ambiente': {
            'python': platform.python_version(), 'pandas': pd.__version__,
            'numpy': np.__version__, 'scikit_learn': sklearn.__version__,
            'scipy': scipy.__version__, 'matplotlib': matplotlib.__version__,
            'threadpoolctl': threadpoolctl.__version__,
        },
        'entradas': {nome: assinatura(path) for nome, path in entradas.items()},
        'codigo': {nome: assinatura(RAIZ/'scripts'/nome) for nome in (
            'executar_experimento05.py', 'experimento05_atributos.py', 'experimento05_eventos.py',
            'experimento05_metricas.py', 'experimento05_relatorio.py', 'preparar_series_temporais.py',
            'treinar_isolation_forest.py', 'validacao_contexto_eventos.py',
        )},
    }
    args.saida.mkdir(parents=True, exist_ok=True)
    for nome, tabela in tabelas.items():
        tabela.to_csv(args.saida/f'{nome}.csv', index=False, encoding='utf-8-sig', lineterminator='\n')
    gerar_graficos(args.saida, base, tabelas)
    resumo['decisao'] = escrever_relatorio(args.saida, resumo, tabelas)
    (args.saida/'resumo_experimento.json').write_text(
        json.dumps(resumo, ensure_ascii=False, indent=2, allow_nan=False) + '\n', encoding='utf-8'
    )
    print(f'{len(avaliaveis):,} previsões avaliáveis somadas entre modelos, referências e cenários.')
    print(f'Resultado histórico: {resumo["decisao"]["situacao"]}. Arquivos em {args.saida}')


if __name__ == '__main__':
    main()
