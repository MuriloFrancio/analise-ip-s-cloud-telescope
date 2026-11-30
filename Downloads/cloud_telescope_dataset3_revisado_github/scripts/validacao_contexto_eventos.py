"""Audita a disponibilidade documental e integra séries observadas por evento."""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd


CHAVES_COMPARACAO = ['evento_id', 'regiao_aws', 'escopo_trafego', 'janela_dias']
PROTOCOLOS = ['tcp', 'udp', 'icmp', 'outros']
ESCOPO_REGIONAL = 'REGIONAL_TOTAL'
UM_DIA = pd.Timedelta(days=1)


def _dias_utc(valores: pd.Series) -> pd.Series:
    return pd.to_datetime(valores, format='ISO8601', utc=True).dt.tz_convert(None).dt.normalize()


def _requerer_colunas(df, colunas, origem):
    ausentes = sorted(set(colunas) - set(df.columns))
    if ausentes:
        raise ValueError(f'{origem} sem colunas obrigatórias: {", ".join(ausentes)}')


def _valor_data(data):
    return data.date().isoformat() if pd.notna(data) else None


def avaliar_disponibilidade(pasta_eventos: Path) -> pd.DataFrame:
    """Exige data pública declarada e fonte confirmatória datada para uso preditivo.

    Datas documentais têm resolução diária. Um registro publicado durante um dia
    UTC fica elegível no início do dia UTC seguinte. O campo técnico exige ainda
    a data da fonte específica, vinculada ao mesmo evento.
    """
    pasta_eventos = Path(pasta_eventos)
    arquivos = {}
    for nome in ('eventos', 'fontes', 'eventos_fontes', 'eventos_indicadores'):
        arquivos[nome] = pd.read_csv(pasta_eventos / f'{nome}.csv', dtype='string', encoding='utf-8-sig')

    eventos = arquivos['eventos']
    fontes = arquivos['fontes']
    vinculos = arquivos['eventos_fontes']
    indicadores = arquivos['eventos_indicadores']
    eventos['data_referencia'] = _dias_utc(eventos['data_referencia'])
    eventos['data_disponibilidade_publica'] = _dias_utc(eventos['data_disponibilidade_publica'])
    fontes['data_publicacao_fonte'] = _dias_utc(fontes['data_publicacao_fonte'])
    if eventos['data_referencia'].isna().any():
        raise ValueError('Dataset B contém evento sem data de referência')
    if eventos['evento_id'].isna().any() or eventos['evento_id'].duplicated().any():
        raise ValueError('Dataset B contém ID de evento ausente ou duplicado')

    vinculos = vinculos.merge(fontes[['fonte_id', 'data_publicacao_fonte']], on='fonte_id',
                             how='inner', validate='many_to_one')
    indicadores = indicadores.merge(
        vinculos[['evento_id', 'fonte_id', 'data_publicacao_fonte']].drop_duplicates(),
        on=['evento_id', 'fonte_id'], how='left', validate='many_to_one', indicator='vinculo_documental',
    )
    vinculadas = {evento: grupo for evento, grupo in vinculos.groupby('evento_id')}
    tecnicos = {evento: grupo for evento, grupo in indicadores.groupby('evento_id')}

    linhas = []
    for evento in eventos.itertuples(index=False):
        fontes_evento = vinculadas.get(evento.evento_id, vinculos.iloc[:0])
        confirmacao = fontes_evento.loc[fontes_evento['papel'] == 'confirmacao_do_evento']
        fonte_mais_antiga = confirmacao['data_publicacao_fonte'].min()
        primeira_data_uso = pd.NaT
        if pd.notna(evento.data_disponibilidade_publica) and pd.notna(fonte_mais_antiga):
            primeira_data_uso = max(evento.data_disponibilidade_publica, fonte_mais_antiga) + UM_DIA

        tecnicos_evento = tecnicos.get(evento.evento_id, indicadores.iloc[:0])
        detalhes = []
        primeiro_tecnico = pd.NaT
        for indicador in tecnicos_evento.itertuples(index=False):
            data_uso = pd.NaT
            if pd.notna(primeira_data_uso) and pd.notna(indicador.data_publicacao_fonte):
                data_uso = max(primeira_data_uso, indicador.data_publicacao_fonte + UM_DIA)
                if pd.isna(primeiro_tecnico) or data_uso < primeiro_tecnico:
                    primeiro_tecnico = data_uso
            porta = int(indicador.porta) if pd.notna(indicador.porta) else None
            protocolo = indicador.protocolo.strip().upper() if pd.notna(indicador.protocolo) else None
            escopo = None
            if (indicador.vinculo_documental == 'both' and indicador.tipo_indicador == 'porta_servico'
                    and protocolo in {'TCP', 'UDP'} and porta is not None and 0 <= porta <= 65535):
                escopo = f'{protocolo}/{porta}'
            detalhes.append({
                'indicador_id': indicador.indicador_id,
                'tipo': indicador.tipo_indicador,
                'valor': str(indicador.valor) if pd.notna(indicador.valor) else None,
                'escopo': escopo,
                'fonte_id': str(indicador.fonte_id) if pd.notna(indicador.fonte_id) else None,
                'fonte_vinculada': indicador.vinculo_documental == 'both',
                'data_publicacao_fonte_utc': _valor_data(indicador.data_publicacao_fonte),
                'data_primeiro_dia_utilizavel_utc': _valor_data(data_uso),
            })

        situacao = 'documentado'
        if pd.isna(evento.data_disponibilidade_publica):
            situacao = 'sem_data_publica_declarada'
        elif pd.isna(fonte_mais_antiga):
            situacao = 'sem_fonte_confirmatoria_datada'
        linhas.append({
            'evento_id': evento.evento_id,
            'data_referencia': evento.data_referencia,
            'data_disponibilidade_publica': evento.data_disponibilidade_publica,
            'data_primeira_fonte_evento_utc': fonte_mais_antiga,
            'fontes_vinculadas': '|'.join(sorted(set(fontes_evento['fonte_id'].dropna()))),
            'fontes_confirmatorias_primeira_data': '|'.join(sorted(set(confirmacao.loc[
                confirmacao['data_publicacao_fonte'] == fonte_mais_antiga, 'fonte_id'
            ].dropna()))),
            'data_primeiro_dia_utilizavel_utc': primeira_data_uso,
            'elegivel_contexto_preditivo': pd.notna(primeira_data_uso),
            'disponivel_inicio_data_referencia': pd.notna(primeira_data_uso) and primeira_data_uso <= evento.data_referencia,
            'situacao_disponibilidade_evento': situacao,
            'data_primeiro_dia_tecnico_utilizavel_utc': primeiro_tecnico,
            'elegivel_contexto_tecnico_preditivo': pd.notna(primeiro_tecnico),
            'indicadores_tecnicos': json.dumps(detalhes, ensure_ascii=False),
        })
    return pd.DataFrame(linhas)


def _booleanos(valores: pd.Series) -> pd.Series:
    mapa = {'true': True, 'false': False, '1': True, '0': False, '1.0': True, '0.0': False}
    return valores.astype('string').str.strip().str.lower().map(mapa).astype('boolean')


def _indexar(df, chaves, origem):
    if df[chaves + ['data_utc']].isna().any().any() or df.duplicated(chaves + ['data_utc']).any():
        raise ValueError(f'{origem} contém chaves ausentes ou duplicadas')
    agrupador = chaves[0] if len(chaves) == 1 else chaves
    return {key: grupo.set_index('data_utc').drop(columns=chaves) for key, grupo in df.groupby(agrupador)}


def _preparar_painel(painel):
    colunas = ['regiao', 'dia_utc', 'cobertura', 'sensores_observados', 'pacotes', *PROTOCOLOS]
    _requerer_colunas(painel, colunas, 'Painel regional de tráfego')
    painel = painel[colunas].rename(columns={'dia_utc': 'data_utc'}).copy()
    painel['data_utc'] = _dias_utc(painel['data_utc'])
    painel['cobertura'] = _booleanos(painel['cobertura'])
    numericas = ['sensores_observados', 'pacotes', *PROTOCOLOS]
    painel[numericas] = painel[numericas].apply(pd.to_numeric, errors='raise')
    return _indexar(painel, ['regiao'], 'Painel regional de tráfego')


def _preparar_escores(caminho, servico):
    if caminho is None:
        return {}, {'arquivo': None, 'linhas': 0, 'status': 'nao_informado'}

    origem = f'Escores do Isolation Forest ({caminho})'
    aliases = {
        'dia_utc': 'data_utc', 'score_anomalia': 'pontuacao_anomalia',
        'sinalizado_iforest': 'anomalia_iforest',
    }
    if servico:
        aliases['anomalia_geral'] = 'anomalia_iforest'
    campos = {'data_utc', 'pontuacao_anomalia', 'anomalia_iforest', 'particao', 'regiao', *aliases}
    if servico:
        campos.update({'protocolo', 'porta'})
    escores = pd.read_csv(caminho, encoding='utf-8-sig', usecols=lambda coluna: coluna in campos)
    campos_originais = set(escores.columns)
    escores = escores.rename(columns=aliases)
    if escores.columns.duplicated().any():
        raise ValueError(f'{origem} contém nomes alternativos duplicados para a mesma coluna')
    chaves = ['regiao']
    _requerer_colunas(escores, ['data_utc', 'pontuacao_anomalia', 'regiao'], origem)
    if servico:
        _requerer_colunas(escores, ['protocolo', 'porta'], origem)
        protocolo = escores['protocolo'].astype('string').str.strip().str.upper()
        porta = pd.to_numeric(escores['porta'], errors='raise').astype('Int64')
        if (~protocolo.isin({'TCP', 'UDP'})).any() or not porta.between(0, 65535).fillna(False).all():
            raise ValueError(f'{origem} contém protocolo ou porta inválida')
        escores['escopo'] = protocolo + '/' + porta.astype('string')
        chaves.append('escopo')

    escores['data_utc'] = _dias_utc(escores['data_utc'])
    escores['pontuacao_anomalia'] = pd.to_numeric(escores['pontuacao_anomalia'], errors='raise')
    escores['pontuacao_anomalia'] = escores['pontuacao_anomalia'].where(np.isfinite(escores['pontuacao_anomalia']))
    if 'anomalia_iforest' not in escores:
        escores['anomalia_iforest'] = pd.NA
    escores['anomalia_iforest'] = _booleanos(escores['anomalia_iforest']).where(escores['pontuacao_anomalia'].notna())
    if 'particao' not in escores:
        escores['particao'] = pd.NA
    colunas = ['data_utc', 'pontuacao_anomalia', 'anomalia_iforest', 'particao', *chaves]
    validos = escores['pontuacao_anomalia'].notna()
    dias_validos = escores.loc[validos, 'data_utc']
    dias_treino = escores.loc[validos & escores['particao'].eq('treino'), 'data_utc']
    flag_original = next((campo for campo in ('anomalia_iforest', 'sinalizado_iforest', 'anomalia_geral')
                          if campo in campos_originais), None)
    meta = {
        'arquivo': str(caminho), 'linhas': len(escores), 'status': 'carregado',
        'dias_distintos_com_escore': int(dias_validos.nunique()),
        'data_inicio_escores_utc': _valor_data(dias_validos.min()),
        'data_fim_escores_utc': _valor_data(dias_validos.max()),
        'ultima_data_com_escore_na_particao_treino_utc': _valor_data(dias_treino.max()),
        'coluna_original_sinalizacao_if': flag_original,
        'uso': 'retrospectivo',
        'particoes': sorted(str(p) for p in escores['particao'].dropna().unique()),
    }
    if 'anomalia_geral' in campos_originais:
        meta['recorte_servicos'] = 'Serviços selecionados na execução histórica. Cobertura restrita às portas do arquivo.'
    return _indexar(escores[colunas], chaves, origem), meta


def _resumir_trafego(serie, dias):
    resumo = {'n_dias_cobertos': 0, 'mediana_sensores_observados': np.nan}
    resumo.update({f'fracao_{protocolo}': np.nan for protocolo in PROTOCOLOS})
    if serie is None:
        return resumo
    janela = serie.reindex(dias)
    cobertura = janela['cobertura'].fillna(False) & janela['sensores_observados'].gt(0)
    janela = janela.loc[cobertura]
    resumo['n_dias_cobertos'] = int(cobertura.sum())
    resumo['mediana_sensores_observados'] = janela['sensores_observados'].median() if len(janela) else np.nan
    # Cada fração usa os mesmos dias no numerador e no denominador.
    for protocolo in PROTOCOLOS:
        pares = janela[[protocolo, 'pacotes']].dropna()
        pacote_total = pares['pacotes'].sum()
        if pacote_total > 0:
            resumo[f'fracao_{protocolo}'] = pares[protocolo].sum() / pacote_total
    return resumo


def _resumir_escores(serie, dias):
    resumo = {
        'n_escores': 0, 'cobertura': 'ausente', 'escore_mediano': np.nan, 'particoes': '',
        'n_flags_observadas': 0, 'n_dias_anomalos': pd.NA, 'n_episodios_observados': pd.NA,
        'maior_sequencia_observada_dias': pd.NA, 'n_recorrencias_observadas': pd.NA,
    }
    if serie is None:
        return resumo

    janela = serie.reindex(dias)
    escores_validos = janela['pontuacao_anomalia'].notna()
    n_escores = int(escores_validos.sum())
    resumo['n_escores'] = n_escores
    if n_escores:
        resumo['cobertura'] = 'completa' if n_escores == len(dias) else 'parcial'
        resumo['escore_mediano'] = janela['pontuacao_anomalia'].median()
        resumo['particoes'] = '|'.join(sorted(str(x) for x in janela.loc[escores_validos, 'particao'].dropna().unique()))

    flags = janela['anomalia_iforest']
    resumo['n_flags_observadas'] = int(flags.notna().sum())
    if not resumo['n_flags_observadas']:
        return resumo

    # Dias desconhecidos interrompem a sequência de confirmações observadas.
    # Cada lado da janela é avaliado separadamente e exclui o dia central.
    duracoes = []
    atual = 0
    for sinalizado in flags.fillna(False):
        if sinalizado:
            atual += 1
        elif atual:
            duracoes.append(atual)
            atual = 0
    if atual:
        duracoes.append(atual)
    resumo.update({
        'n_dias_anomalos': sum(duracoes),
        'n_episodios_observados': len(duracoes),
        'maior_sequencia_observada_dias': max(duracoes, default=0),
        'n_recorrencias_observadas': max(len(duracoes) - 1, 0),
    })
    return resumo


def integrar_contexto(
    comparacoes: pd.DataFrame, painel: pd.DataFrame, disponibilidade: pd.DataFrame,
    scores_regional: Path, scores_servicos: Path | None = None,
) -> tuple[pd.DataFrame, dict]:
    """Acrescenta evidência retrospectiva por evento, região, escopo e janela."""
    _requerer_colunas(comparacoes, [*CHAVES_COMPARACAO, 'data_evento'], 'Comparações regionais')
    if comparacoes[CHAVES_COMPARACAO].isna().any().any() or comparacoes.duplicated(CHAVES_COMPARACAO).any():
        raise ValueError('Comparações regionais contêm chaves ausentes ou duplicadas')
    resultado = comparacoes.merge(disponibilidade, on='evento_id', how='left', validate='many_to_one')
    dias_eventos = _dias_utc(resultado['data_evento'])
    if not dias_eventos.eq(resultado['data_referencia']).all():
        raise ValueError('Data de evento nas comparações não corresponde à data do catálogo')

    trafego = _preparar_painel(painel)
    regional, meta_regional = _preparar_escores(scores_regional, servico=False)
    servicos, meta_servicos = _preparar_escores(scores_servicos, servico=True)
    indicadores = {
        registro.evento_id: json.loads(registro.indicadores_tecnicos)
        for registro in disponibilidade.itertuples(index=False)
    }

    linhas = []
    for comparacao, data in zip(resultado.itertuples(index=False), dias_eventos, strict=True):
        w = int(comparacao.janela_dias)
        if w <= 0 or w != comparacao.janela_dias:
            raise ValueError('A janela da comparação deve ser um número inteiro positivo')
        escopo = comparacao.escopo_trafego
        regiao = comparacao.regiao_aws
        documentos = [i for i in indicadores[comparacao.evento_id] if i['escopo'] == escopo]
        datas_porta = [i['data_primeiro_dia_utilizavel_utc'] for i in documentos if i['data_primeiro_dia_utilizavel_utc']]
        item = {
            'servico_documentado': bool(documentos),
            'fontes_documentais_servico': '|'.join(sorted({i['fonte_id'] for i in documentos if i['fonte_id']})),
            'data_primeiro_dia_servico_utilizavel_utc': min(datas_porta, default=None),
        }
        if escopo == ESCOPO_REGIONAL:
            escores = regional.get(regiao)
            item['if_integrado_origem'] = 'regional'
        else:
            escores = servicos.get((regiao, escopo)) if documentos else None
            item['if_integrado_origem'] = 'servico'

        datas_por_lado = {
            'antes': pd.date_range(end=data - UM_DIA, periods=w),
            'depois': pd.date_range(start=data + UM_DIA, periods=w),
        }
        for lado, datas in datas_por_lado.items():
            resumo_trafego = _resumir_trafego(trafego.get(regiao), datas)
            resumo_escores = _resumir_escores(escores, datas)
            item.update({f'trafego_regional_{campo}_{lado}': valor for campo, valor in resumo_trafego.items()})
            item.update({f'if_integrado_{campo}_{lado}': valor for campo, valor in resumo_escores.items()})

        item['if_integrado_cobertura_bilateral_completa'] = all(
            item[f'if_integrado_cobertura_{lado}'] == 'completa' for lado in datas_por_lado
        )
        item['if_integrado_delta_escore_mediano'] = (
            item['if_integrado_escore_mediano_depois'] - item['if_integrado_escore_mediano_antes']
            if item['if_integrado_cobertura_bilateral_completa'] else np.nan
        )
        linhas.append(item)

    resultado = pd.concat([resultado.reset_index(drop=True), pd.DataFrame(linhas)], axis=1)
    metadados = {
        'comparacoes': len(resultado),
        'origens_escores': {'regional': meta_regional, 'servicos': meta_servicos},
        'disponibilidade': 'Primeiro dia UTC após a maior data documental aplicável. Data ausente permanece desconhecida.',
        'episodios': 'Sequências observadas de dias consecutivos sinalizados em um lado da janela. Dia ausente interrompe a sequência.',
        'recorrencias': 'Número de sequências observadas após a primeira, por lado. Lacunas limitam a interpretação de recorrência.',
        'fracoes_protocolos': 'Soma dos pacotes de cada protocolo dividida pela soma dos pacotes nos mesmos dias cobertos da região.',
        'delta_escore': 'Diferença das medianas depois e antes calculada somente com escores completos nos dois lados.',
    }
    if len(resultado):
        metadados['comparacoes_com_if_bilateral_completo'] = {
            escopo: int(grupo['if_integrado_cobertura_bilateral_completa'].sum())
            for escopo, grupo in resultado.groupby('escopo_trafego')
        }
    return resultado, metadados
