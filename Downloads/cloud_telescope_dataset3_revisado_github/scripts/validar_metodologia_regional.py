"""Consolida evidência retrospectiva regional a partir dos agregados exportados."""

from __future__ import annotations

import argparse
import hashlib
import json
import platform
from itertools import combinations
from pathlib import Path

import matplotlib
import numpy as np
import pandas as pd

from relatorio_validacao_metodologica import gerar_graficos, escrever_relatorio
from validacao_contexto_eventos import avaliar_disponibilidade, integrar_contexto
from validacao_controles_temporais import diagnosticar_controles
from validacao_series_regionais import diagnosticar_series, estimar_efeitos_sazonais

RAIZ = Path(__file__).resolve().parent.parent
CHAVES = ['evento_id', 'regiao_aws', 'escopo_trafego', 'janela_dias']
JANELAS = (3, 7, 14)


def ler_csv(path):
    return pd.read_csv(path, encoding='utf-8-sig', low_memory=False, float_precision='round_trip')


def registrar_arquivo(path):
    with path.open('rb') as arquivo:
        sha256 = hashlib.file_digest(arquivo, 'sha256').hexdigest()
    return {'arquivo': str(path), 'bytes': path.stat().st_size, 'sha256': sha256}


def efeitos_por_data_regiao(comparacoes):
    regional = comparacoes.loc[
        comparacoes.escopo_trafego.eq('REGIONAL_TOTAL') & comparacoes.status.eq('completo')
    ].dropna(subset=['efeito_log'])
    # Colapsa IDs na mesma data. Todas as regiões continuam presentes em cada data.
    return regional.groupby(
        ['janela_dias', 'data_evento', 'regiao_aws'], as_index=False
    ).efeito_log.median()


def resumir_efeitos(comparacoes):
    efeitos = efeitos_por_data_regiao(comparacoes)
    por_data = efeitos.groupby(['janela_dias', 'data_evento']).efeito_log.median()
    resumo = por_data.groupby('janela_dias').agg(
        datas_com_efeito_regional='count',
        mediana_efeito_por_data='median',
        q25_efeito_por_data=lambda s: s.quantile(.25),
        q75_efeito_por_data=lambda s: s.quantile(.75),
        fracao_datas_efeito_positivo=lambda s: s.gt(0).mean(),
    ).reset_index()
    resumo = resumo.merge(
        efeitos.groupby('janela_dias').size().rename('pares_data_regiao_com_efeito'),
        on='janela_dias',
    )
    sensibilidade = []
    for w1, w2 in combinations(JANELAS, 2):
        pares = efeitos.loc[efeitos.janela_dias.isin((w1, w2))].pivot(
            index=['data_evento', 'regiao_aws'], columns='janela_dias', values='efeito_log'
        ).reindex(columns=[w1, w2]).dropna()
        datas = pares.groupby(level='data_evento').median()
        sensibilidade.append({
            'janela_a': w1,
            'janela_b': w2,
            'pares_data_regiao_comuns': len(pares),
            'datas_comuns': len(datas),
            'fracao_mesmo_sinal_data_regiao': np.sign(pares[w1]).eq(np.sign(pares[w2])).mean(),
            'fracao_mesmo_sinal_por_data': np.sign(datas[w1]).eq(np.sign(datas[w2])).mean(),
            'mediana_diferenca_absoluta_data_regiao': (pares[w2] - pares[w1]).abs().median(),
            'mediana_efeito_a_por_data_comum': datas[w1].median(),
            'mediana_efeito_b_por_data_comum': datas[w2].median(),
        })
    return resumo, pd.DataFrame(sensibilidade)


def comparar_referencias_controle(comparacoes, controles):
    """Centra o efeito regional na mediana dos placebos de cada estratégia."""
    observados = comparacoes.loc[
        comparacoes.escopo_trafego.eq('REGIONAL_TOTAL') & comparacoes.status.eq('completo'),
        CHAVES + ['data_evento', 'efeito_log'],
    ]
    candidatos = controles.loc[controles.escopo_trafego.eq('REGIONAL_TOTAL')]
    metodos = {
        'sem_exclusao_catalogo': candidatos,
        'sem_ancora_no_intervalo': candidatos.loc[candidatos.controle_sem_evento_na_janela],
        'janelas_inteiras_disjuntas': candidatos.loc[candidatos.controle_estrito],
        'mesma_carga_de_eventos': candidatos.loc[candidatos.controle_mesma_carga],
    }
    centros = observados.set_index(CHAVES)
    for metodo, linhas in metodos.items():
        mediana = linhas.groupby(CHAVES).efeito_log_controle.median()
        centros[metodo] = centros.efeito_log - mediana
    centros = centros.reset_index()
    saida = []
    for w in JANELAS:
        quadro = centros.loc[centros.janela_dias.eq(w)]
        for metodo in metodos:
            colunas = list(dict.fromkeys([metodo, 'sem_exclusao_catalogo']))
            elegiveis = quadro.dropna(subset=colunas)
            pares = elegiveis.groupby(['data_evento', 'regiao_aws'])[colunas].median()
            pares_dia = pares.groupby(level='data_evento').median()
            delta = pares_dia[metodo] - pares_dia['sem_exclusao_catalogo']
            saida.append({
                'janela_dias': w,
                'referencia': metodo,
                'pares_data_regiao': len(pares),
                'datas_evento': len(pares_dia),
                'mediana_efeito_centrado_por_data': pares_dia[metodo].median(),
                'q25_efeito_centrado_por_data': pares_dia[metodo].quantile(.25),
                'q75_efeito_centrado_por_data': pares_dia[metodo].quantile(.75),
                'mediana_sem_exclusao_mesmas_linhas': pares_dia['sem_exclusao_catalogo'].median(),
                'mediana_diferenca_pareada_por_data': delta.median(),
            })
    return pd.DataFrame(saida)


def resumir_ajuste_sazonal(sazonais):
    validos = sazonais.loc[
        sazonais.efeito_log_sazonal.notna() & sazonais.efeito_log_bruto_mesma_amostra.notna()
    ]
    colunas = ['efeito_log_bruto_mesma_amostra', 'efeito_log_sazonal']
    pares = validos.groupby(['janela_dias', 'data_evento', 'regiao_aws'])[colunas].median()
    por_data = pares.groupby(level=['janela_dias', 'data_evento']).median()
    saida = []
    for w in JANELAS:
        datas = por_data.loc[por_data.index.get_level_values('janela_dias') == w]
        a, b = (datas[coluna] for coluna in colunas)
        saida.append({
            'janela_dias': w,
            'pares_data_regiao_com_ajuste_sazonal': int(
                (pares.index.get_level_values('janela_dias') == w).sum()
            ),
            'datas_com_ajuste_sazonal': len(datas),
            'mediana_bruto_amostra_sazonal_por_data': a.median(),
            'mediana_ajustado_amostra_sazonal_por_data': b.median(),
            'mediana_diferenca_ajuste_sazonal_por_data': (b-a).median(),
            'fracao_mesmo_sinal_com_ajuste_sazonal': np.sign(a).eq(np.sign(b)).mean(),
        })
    return pd.DataFrame(saida)


def acrescentar_cobertura_eventos(cobertura, comparacoes):
    regional = comparacoes.loc[comparacoes.escopo_trafego.eq('REGIONAL_TOTAL')]
    for w, grupo in regional.groupby('janela_dias'):
        por_regiao = grupo.assign(completo=grupo.status.eq('completo')).groupby('regiao_aws')
        cobertura[f'comparacoes_possiveis_{w}d'] = cobertura.regiao.map(por_regiao.size())
        cobertura[f'comparacoes_completas_{w}d'] = cobertura.regiao.map(por_regiao.completo.sum())
    return cobertura


def resumir_duracao_pcaps(path):
    metadados = pd.read_csv(path, usecols=['status', 'primeiro_ts', 'ultimo_ts'])
    ok = metadados.loc[metadados.status.eq('ok')]
    horas = ((ok.ultimo_ts - ok.primeiro_ts) / 3600).dropna()
    horas = horas.loc[horas.ge(0)]

    def quantil(q):
        return float(horas.quantile(q)) if len(horas) else None

    return {
        'pcaps_ok': len(ok),
        'sem_intervalo_valido': len(ok) - len(horas),
        'com_menos_de_12h_entre_primeiro_e_ultimo_pacote': int(horas.lt(12).sum()),
        'q05_intervalo_h': quantil(.05),
        'mediana_intervalo_h': quantil(.5),
    }


def argumentos():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--integracao', type=Path, default=RAIZ / 'outputs/integracao_eventos/regional_03_suporte_controles')
    p.add_argument('--painel', type=Path, default=RAIZ / 'outputs/ml_regional/cobertura_e_series_regiao_dia.csv')
    p.add_argument('--eventos', type=Path, default=RAIZ / 'dados_externos/dataset_b_v02')
    p.add_argument('--scores-regional', type=Path, default=RAIZ / 'outputs/ml_regional/experimento_01/pontuacoes_regiao_dia.csv')
    p.add_argument(
        '--scores-servicos', type=Path,
        help='CSV de pontuações de serviço. Por padrão busca os escores históricos do Experimento 3.',
    )
    p.add_argument('--resumo-pcaps', type=Path, default=RAIZ / 'outputs/completo/auditoria/resumo_por_arquivo.csv')
    p.add_argument('--saida', type=Path, default=RAIZ / 'outputs/validacao_metodologica/experimento_01')
    return p.parse_args()


def main():
    args = argumentos()
    entradas = {
        'comparacoes': args.integracao / 'comparacoes_regionais.csv',
        'controles': args.integracao / 'controles_regionais.csv',
        'eventos': args.eventos / 'eventos.csv',
        'fontes': args.eventos / 'fontes.csv',
        'vinculos': args.eventos / 'eventos_fontes.csv',
        'indicadores': args.eventos / 'eventos_indicadores.csv',
        'painel': args.painel,
        'scores_regional': args.scores_regional,
        'metadados_pcaps': args.resumo_pcaps,
    }
    servicos = args.scores_servicos
    if servicos is None:
        legado = RAIZ / 'outputs/experimento_03/modelo_portas/pontuacoes_portas.csv'
        servicos = legado if legado.is_file() else None
    if servicos is not None:
        entradas['scores_servicos'] = servicos
    fontes = {nome: registrar_arquivo(path) for nome, path in entradas.items()}
    comparacoes = ler_csv(entradas['comparacoes'])
    if set(comparacoes.janela_dias) != set(JANELAS):
        raise ValueError('A integração de entrada deve incluir as janelas de 3, 7 e 14 dias.')
    try:
        controles = ler_csv(entradas['controles'])
    except pd.errors.EmptyDataError:
        controles = pd.DataFrame(columns=[*CHAVES, 'data_controle', 'efeito_log_controle'])
    efeitos_completos = comparacoes.loc[comparacoes.status.eq('completo'), 'efeito_log']
    if not np.isfinite(pd.to_numeric(efeitos_completos)).all():
        raise ValueError('As comparações completas devem ter efeito finito.')
    if not np.isfinite(pd.to_numeric(controles.efeito_log_controle)).all():
        raise ValueError('Cada linha de controle deve ter efeito finito.')
    eventos = ler_csv(entradas['eventos'])
    painel = ler_csv(args.painel)

    janelas, detalhe_controles, eventos_janelas = diagnosticar_controles(comparacoes, controles, eventos)
    janelas['comparacoes_possiveis'] = janelas.janela_dias.map(comparacoes.groupby('janela_dias').size())
    janelas['eventos_no_catalogo'] = len(eventos)
    janelas['datas_evento_no_catalogo'] = eventos.data_referencia.nunique()
    cobertura, acf, meta_series = diagnosticar_series(painel)
    cobertura = acrescentar_cobertura_eventos(cobertura, comparacoes)
    efeitos, sensibilidade = resumir_efeitos(comparacoes)
    alternativas = comparar_referencias_controle(comparacoes, detalhe_controles)
    sazonais = estimar_efeitos_sazonais(painel, comparacoes)
    janelas = janelas.merge(efeitos, on='janela_dias', how='left', validate='one_to_one').merge(
        resumir_ajuste_sazonal(sazonais), on='janela_dias', validate='one_to_one'
    )
    disponibilidade = avaliar_disponibilidade(args.eventos)
    contexto, meta_if = integrar_contexto(comparacoes, painel, disponibilidade, args.scores_regional, servicos)
    servicos_documentados = contexto.loc[contexto.servico_documentado].drop_duplicates(
        ['evento_id', 'escopo_trafego']
    )

    resumo = {
        'eventos': len(eventos),
        'datas_evento_distintas': int(eventos.data_referencia.nunique()),
        'regioes': len(cobertura),
        'regiao_dias_observados': int(cobertura.n_dias_observados.sum()),
        'linhas_controle': len(controles),
        'datas_controle_distintas': int(controles.data_controle.nunique()),
        'por_janela': json.loads(janelas.to_json(orient='records', double_precision=15)),
        'series': meta_series,
        'capturas': resumir_duracao_pcaps(args.resumo_pcaps),
        'isolamento': meta_if,
        'disponibilidade': {
            'eventos_com_prazo_publico_verificavel': int(disponibilidade.elegivel_contexto_preditivo.sum()),
            'eventos_disponiveis_no_inicio_da_referencia': int(disponibilidade.disponivel_inicio_data_referencia.sum()),
            'eventos_com_prazo_tecnico_verificavel': int(disponibilidade.data_primeiro_dia_tecnico_utilizavel_utc.notna().sum()),
            'servicos_documentados': len(servicos_documentados),
            'servicos_documentados_com_prazo_verificavel': int(
                servicos_documentados.data_primeiro_dia_servico_utilizavel_utc.notna().sum()
            ),
        },
        'ambiente': {
            'python': platform.python_version(),
            'pandas': pd.__version__,
            'numpy': np.__version__,
            'matplotlib': matplotlib.__version__,
        },
        'entradas': fontes,
        'codigo': {
            nome: registrar_arquivo(RAIZ / 'scripts' / f'{nome}.py')
            for nome in (
                'validar_metodologia_regional', 'validacao_controles_temporais',
                'validacao_contexto_eventos', 'validacao_series_regionais', 'relatorio_validacao_metodologica',
            )
        },
    }

    args.saida.mkdir(parents=True, exist_ok=True)
    tabelas = {
        'comparacao_janelas': janelas,
        'diagnostico_controles': detalhe_controles,
        'diagnostico_eventos_janelas': eventos_janelas,
        'cobertura_por_regiao': cobertura,
        'autocorrelacao': acf,
        'sensibilidade_efeitos': sensibilidade,
        'alternativas_controle': alternativas,
        'efeitos_sazonais': sazonais,
        'disponibilidade_eventos': disponibilidade,
        'contexto_evento_regiao': contexto,
    }
    for nome, tabela in tabelas.items():
        tabela.to_csv(args.saida / f'{nome}.csv', index=False, encoding='utf-8-sig', lineterminator='\n')
    gerar_graficos(args.saida, cobertura, acf, eventos, efeitos_por_data_regiao(comparacoes), sazonais)
    escrever_relatorio(args.saida, resumo, tabelas)
    (args.saida / 'resumo_validacao.json').write_text(
        json.dumps(resumo, ensure_ascii=False, indent=2, allow_nan=False) + '\n', encoding='utf-8'
    )
    print(f'{len(eventos)} eventos, {len(cobertura)} regiões e {len(controles):,} linhas de controles avaliadas.')
    print(f'Resultados em {args.saida}')


if __name__ == '__main__':
    main()
