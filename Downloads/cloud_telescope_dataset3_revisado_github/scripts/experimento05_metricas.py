"""Perdas pareadas e incerteza temporal do Experimento 5."""

from __future__ import annotations

import json

import numpy as np
import pandas as pd


CHAVE = ['cenario', 'data_alvo', 'regiao']
MODELOS_BASE = ('M0', 'M1', 'M2', 'M3')
MODELOS = MODELOS_BASE + ('Mediana',)
COLUNA_CATEGORIA = 'categorias_eventos_ativos'
COLUNA_IDS = 'ids_eventos_por_categoria_json'
CONTRASTES = (
    ('eventos_com_if', 'M1', 'M3'),
    ('eventos_sem_if', 'M0', 'M2'),
    ('if_sem_eventos', 'M0', 'M1'),
    ('if_com_eventos', 'M2', 'M3'),
)
COMPRIMENTOS = (3, 7, 14)
MIN_DATAS_CATEGORIA = 7
MIN_EVENTOS_CATEGORIA = 2


def preparar_perdas(previsoes):
    metadados = ['periodo', 'bloco', 'taxa_observada', 'alvo_log', COLUNA_CATEGORIA]
    if COLUNA_IDS in previsoes:
        metadados.append(COLUNA_IDS)
    colunas = CHAVE + ['modelo', 'previsao_log', 'previsao_taxa'] + metadados
    faltantes = set(colunas) - set(previsoes)
    if faltantes:
        raise ValueError(f'Colunas de previsão ausentes: {sorted(faltantes)}')
    dados = previsoes[colunas].copy()
    dados['data_alvo'] = pd.to_datetime(dados.data_alvo, utc=True).dt.tz_convert(None).dt.normalize()
    essenciais = CHAVE + ['modelo', 'periodo', 'bloco']
    if dados.empty or dados[essenciais].isna().any().any():
        raise ValueError('As previsões devem conter chaves completas e ao menos uma observação.')
    if dados.duplicated(CHAVE + ['modelo']).any():
        raise ValueError('Chaves de previsão duplicadas no mesmo cenário e modelo.')
    if dados.periodo.eq('geral').any():
        raise ValueError('O rótulo geral está reservado para o resumo combinado.')

    presentes = set(dados.modelo)
    if not set(MODELOS_BASE).issubset(presentes) or presentes - set(MODELOS):
        raise ValueError('As previsões precisam conter M0, M1, M2 e M3, com Mediana opcional.')
    numericas = ['taxa_observada', 'alvo_log', 'previsao_log', 'previsao_taxa']
    dados[numericas] = dados[numericas].apply(pd.to_numeric, errors='raise').astype(float)
    if not np.isfinite(dados[numericas].to_numpy()).all():
        raise ValueError('Observações e previsões devem ser finitas nas duas escalas.')
    dados[COLUNA_CATEGORIA] = dados[COLUNA_CATEGORIA].fillna('')
    if COLUNA_IDS in dados:
        dados[COLUNA_IDS] = dados[COLUNA_IDS].fillna('')

    por_modelo = {modelo: grupo.set_index(CHAVE).sort_index() for modelo, grupo in dados.groupby('modelo')}
    referencia = por_modelo['M0'][metadados]
    painel = referencia.copy()
    for modelo, grupo in por_modelo.items():
        if not grupo.index.equals(referencia.index):
            raise ValueError(f'As previsões de {modelo} e M0 não têm as mesmas chaves cenário, data e região.')
        if not grupo[metadados].equals(referencia):
            raise ValueError(f'Alvos, categorias ou metadados divergentes entre {modelo} e M0.')
        painel[f'{modelo}_log'] = (grupo.previsao_log - grupo.alvo_log).abs()
        painel[f'{modelo}_taxa'] = (grupo.previsao_taxa - grupo.taxa_observada).abs()
    painel = painel.reset_index()
    if painel.groupby(['cenario', 'data_alvo'])[['periodo', 'bloco']].nunique().gt(1).any().any():
        raise ValueError('Cada data deve pertencer a um único período e bloco de avaliação por cenário.')
    return painel, [modelo for modelo in MODELOS if modelo in presentes]


def contagens(grupo):
    return {
        'n_datas': grupo.data_alvo.nunique(),
        'n_regioes': grupo.regiao.nunique(),
        'n_regiao_dias': len(grupo),
        'n_blocos_refit': grupo.bloco.nunique(),
        'primeira_data': grupo.data_alvo.min(),
        'ultima_data': grupo.data_alvo.max(),
    }


def percentual(ganho, mae_referencia):
    return 100 * ganho / mae_referencia if mae_referencia > 0 else np.nan


def perdas_diarias_pareadas(grupo, referencia, comparado):
    perdas = grupo[['data_alvo', 'periodo']].copy()
    for escala in ('log', 'taxa'):
        base = grupo[f'{referencia}_{escala}']
        perdas[f'mae_referencia_{escala}'] = base
        perdas[f'delta_mae_{escala}'] = base - grupo[f'{comparado}_{escala}']
    return perdas.groupby(['data_alvo', 'periodo'], as_index=False, sort=True).mean()


def resumir_contraste(perdas_diarias):
    resumo = {}
    for escala in ('log', 'taxa'):
        mae_referencia = perdas_diarias[f'mae_referencia_{escala}'].mean()
        ganho = perdas_diarias[f'delta_mae_{escala}'].mean()
        resumo[f'mae_referencia_{escala}'] = mae_referencia
        resumo[f'delta_mae_{escala}'] = ganho
        resumo[f'delta_relativo_{escala}_pct'] = percentual(ganho, mae_referencia)
    return resumo


def bootstrap_blocos(perdas_diarias, comprimento, n_boot, rng):
    """Reamostra perdas médias por dia em blocos móveis sem circularidade.

    Cada trecho diário contíguo e dentro de um período retém seu próprio tamanho.
    O último bloco sorteado pode ser truncado para alcançar esse tamanho. Os
    percentis são centrados pela esperança exata do bootstrap, pois as datas
    próximas às bordas aparecem em menos blocos móveis.
    """
    datas = perdas_diarias.data_alvo.to_numpy(dtype='datetime64[D]').astype(int)
    periodos = perdas_diarias.periodo.to_numpy()
    perdas = perdas_diarias[['delta_mae_log', 'delta_mae_taxa']].to_numpy()
    cortes = np.flatnonzero((np.diff(datas) != 1) | (periodos[1:] != periodos[:-1])) + 1
    trechos = np.split(perdas, cortes)
    tamanhos = [len(trecho) for trecho in trechos]
    disjuntos = sum(tamanho // comprimento for tamanho in tamanhos)
    candidatos = sum(max(tamanho - comprimento + 1, 0) for tamanho in tamanhos)
    suporte = sum(tamanho for tamanho in tamanhos if tamanho >= comprimento)
    resultado = {
        'comprimento_bloco_dias': comprimento,
        'n_trechos_contiguos': len(trechos),
        'n_blocos_candidatos': candidatos,
        'n_blocos_disjuntos': disjuntos,
        'n_datas_com_suporte_bootstrap': suporte,
        'poucos_blocos': disjuntos < 4,
        'estado_ic': 'suporte_exploratorio',
    }
    if suporte != len(perdas):
        estado_sem_ic = 'trecho_menor_que_bloco'
    elif disjuntos < 2:
        estado_sem_ic = 'menos_de_dois_blocos_disjuntos'
    elif candidatos == len(trechos):
        estado_sem_ic = 'sem_blocos_moveis_alternativos'
    else:
        estado_sem_ic = None
    if estado_sem_ic:
        resultado['estado_ic'] = estado_sem_ic
    elif resultado['poucos_blocos']:
        resultado['estado_ic'] = 'poucos_blocos_exploratorio'
    for escala in ('log', 'taxa'):
        resultado.update({
            f'ic95_{escala}_inf': np.nan,
            f'ic95_{escala}_sup': np.nan,
            f'deslocamento_centro_bootstrap_{escala}': np.nan,
        })
    if estado_sem_ic:
        return resultado

    somas = np.zeros((n_boot, perdas.shape[1]))
    soma_esperada = np.zeros(perdas.shape[1])
    deslocamentos = np.arange(comprimento)
    for trecho in trechos:
        tamanho = len(trecho)
        n_completos, resto = divmod(tamanho, comprimento)
        inicios_validos = np.arange(tamanho - comprimento + 1)
        blocos = trecho[inicios_validos[:, None] + deslocamentos]
        inicios_sorteados = rng.integers(len(blocos), size=(n_boot, n_completos + bool(resto)))
        somas += blocos[inicios_sorteados].reshape(n_boot, -1, perdas.shape[1])[:, :tamanho].sum(axis=1)
        medias_posicao = blocos.mean(axis=0)
        soma_esperada += n_completos * medias_posicao.sum(axis=0) + medias_posicao[:resto].sum(axis=0)
    deslocamento = soma_esperada / len(perdas) - perdas.mean(axis=0)
    limites = np.quantile(somas / len(perdas) - deslocamento, [0.025, 0.975], axis=0)
    for i, escala in enumerate(('log', 'taxa')):
        resultado[f'ic95_{escala}_inf'] = limites[0, i]
        resultado[f'ic95_{escala}_sup'] = limites[1, i]
        resultado[f'deslocamento_centro_bootstrap_{escala}'] = deslocamento[i]
    return resultado


def ids_por_texto(painel):
    if COLUNA_IDS not in painel:
        return None
    por_texto = {}
    for texto in painel[COLUNA_IDS].unique():
        if not texto:
            por_texto[texto] = None
            continue
        mapeamento = json.loads(texto)
        if not isinstance(mapeamento, dict) or any(
            not isinstance(valores, list) or any(not isinstance(valor, str) for valor in valores)
            for valores in mapeamento.values()
        ):
            raise ValueError('Os IDs ativos devem ser um objeto JSON de categorias para listas de IDs.')
        por_texto[texto] = mapeamento
    return por_texto


def grupos_categorias(grupo, por_texto):
    categorias = grupo[COLUNA_CATEGORIA].str.split('|').explode()
    categorias = categorias.str.strip().replace('', 'sem_evento_ativo')
    # Uma mesma linha pode aparecer em várias categorias simultâneas.
    categorias = categorias.reset_index(name='categoria').drop_duplicates()
    for categoria, linhas in categorias.groupby('categoria', sort=True):
        dados = grupo.loc[linhas['index']]
        dimensoes = contagens(dados)
        sem_evento = categoria == 'sem_evento_ativo'
        n_eventos = 0 if sem_evento else np.nan
        if por_texto is not None and not sem_evento:
            mapeamentos = [por_texto[texto] for texto in dados[COLUNA_IDS].unique()]
            if all(mapa is not None and categoria in mapa for mapa in mapeamentos):
                n_eventos = len({identificador for mapa in mapeamentos for identificador in mapa[categoria]})
        estado = 'estimativa_descritiva'
        if dimensoes['n_datas'] < MIN_DATAS_CATEGORIA:
            estado = 'esparsa_poucas_datas'
        elif not sem_evento and pd.isna(n_eventos):
            estado = 'esparsa_numero_de_eventos_indisponivel'
        elif not sem_evento and n_eventos < MIN_EVENTOS_CATEGORIA:
            estado = 'esparsa_poucos_eventos'
        contraste = resumir_contraste(perdas_diarias_pareadas(dados, 'M1', 'M3'))
        if estado != 'estimativa_descritiva':
            contraste = dict.fromkeys(contraste, np.nan)
        rendimento = {
            'categoria': categoria,
            'n_eventos_liberados_distintos': n_eventos,
            'intervalo_calendario_dias': (dimensoes['ultima_data'] - dimensoes['primeira_data']).days + 1,
            'estado_categoria': estado,
        }
        yield {**rendimento, **dimensoes, **contraste}


def avaliar_previsoes(previsoes, *, semente=42, n_boot=4000) -> dict[str, pd.DataFrame]:
    """Compara modelos nas mesmas chaves e dá peso igual a cada data UTC.

    Os ICs são descritivos e condicionais às previsões geradas. Ganho positivo
    indica redução de MAE do modelo de referência para o modelo comparado.
    """
    if not isinstance(n_boot, (int, np.integer)) or n_boot < 1:
        raise ValueError('n_boot deve ser um inteiro positivo.')
    painel, modelos = preparar_perdas(previsoes)
    por_texto = ids_por_texto(painel)
    rng = np.random.default_rng(semente)
    comparacao, ablacoes, regioes, categorias, blocos = [], [], [], [], []
    for cenario, dados in painel.groupby('cenario', sort=True):
        periodos = list(dados.groupby('periodo', sort=True)) + [('geral', dados)]
        for periodo, grupo in periodos:
            escopo = {'cenario': cenario, 'periodo': periodo}
            medidas = {**escopo, **contagens(grupo)}
            colunas_perda = [f'{modelo}_{escala}' for modelo in modelos for escala in ('log', 'taxa')]
            medias = grupo.groupby('data_alvo')[colunas_perda].mean().mean()
            for modelo in modelos:
                linha = {**medidas, 'modelo': modelo}
                for escala in ('log', 'taxa'):
                    mae = medias[f'{modelo}_{escala}']
                    mae_m0 = medias[f'M0_{escala}']
                    ganho = mae_m0 - mae
                    linha[f'mae_{escala}'] = mae
                    linha[f'ganho_vs_m0_{escala}'] = ganho
                    linha[f'ganho_relativo_vs_m0_{escala}_pct'] = percentual(ganho, mae_m0)
                comparacao.append(linha)

            for contraste, referencia, comparado in CONTRASTES:
                perdas = perdas_diarias_pareadas(grupo, referencia, comparado)
                linha = {
                    **medidas,
                    'contraste': contraste,
                    'modelo_referencia': referencia,
                    'modelo_comparado': comparado,
                    **resumir_contraste(perdas),
                }
                for comprimento in COMPRIMENTOS:
                    ablacoes.append({**linha, **bootstrap_blocos(perdas, comprimento, n_boot, rng)})

            for regiao, regional in grupo.groupby('regiao', sort=True):
                perdas = perdas_diarias_pareadas(regional, 'M1', 'M3')
                regioes.append({**escopo, 'regiao': regiao, **contagens(regional), **resumir_contraste(perdas)})
            for linha in grupos_categorias(grupo, por_texto):
                categorias.append({**escopo, **linha})
            if periodo != 'geral':
                for bloco, recorte in grupo.groupby('bloco', sort=True):
                    perdas = perdas_diarias_pareadas(recorte, 'M1', 'M3')
                    blocos.append({**escopo, 'bloco': bloco, **contagens(recorte), **resumir_contraste(perdas)})
    return {
        'comparacao_modelos': pd.DataFrame(comparacao),
        'ablacoes': pd.DataFrame(ablacoes),
        'ganho_por_regiao': pd.DataFrame(regioes),
        'ganho_por_categoria': pd.DataFrame(categorias),
        'ganho_por_bloco': pd.DataFrame(blocos),
    }
