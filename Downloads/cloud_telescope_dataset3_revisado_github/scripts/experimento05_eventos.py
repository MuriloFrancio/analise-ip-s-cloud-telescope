"""Contexto público do Dataset B disponível no início de cada dia-alvo UTC."""

from __future__ import annotations

from collections import Counter
import json
from pathlib import Path

import pandas as pd

from validacao_contexto_eventos import avaliar_disponibilidade


ATRIBUTOS_EVENTOS = ('n_eventos_publicos_0a2d', 'n_eventos_publicos_3a6d')
TIPOS_CONFIRMATORIOS_PRIMARIOS = (
    'primaria',
    'primaria_divulgacao',
    'primaria_governamental',
    'primaria_governamental_retrospectiva',
    'primaria_retrospectiva',
    'autoridade reguladora',
    'comunicado do fabricante',
    'comunicado oficial retrospectivo',
    'registro regulatorio oficial',
)
UM_DIA = pd.Timedelta(days=1)


def _dias_utc(valores):
    return pd.to_datetime(valores, format='ISO8601', utc=True).dt.tz_convert(None).dt.normalize()


def _ler_catalogo(pasta, tabela, colunas):
    return pd.read_csv(pasta / f'{tabela}.csv', usecols=colunas, dtype='string', encoding='utf-8-sig')


def _confirmacoes_primarias(pasta):
    fontes = _ler_catalogo(pasta, 'fontes', ['fonte_id', 'tipo_fonte', 'data_publicacao_fonte'])
    fontes['tipo_fonte'] = fontes['tipo_fonte'].str.strip().str.lower()
    fontes['data_publicacao_fonte'] = _dias_utc(fontes['data_publicacao_fonte'])
    vinculos = _ler_catalogo(pasta, 'eventos_fontes', ['evento_id', 'fonte_id', 'papel'])
    confirmacoes = vinculos.loc[vinculos['papel'] == 'confirmacao_do_evento'].merge(
        fontes.loc[fontes['tipo_fonte'].isin(TIPOS_CONFIRMATORIOS_PRIMARIOS)],
        on='fonte_id', how='inner', validate='many_to_one',
    )
    confirmacoes = confirmacoes.drop_duplicates(['evento_id', 'fonte_id']).sort_values('fonte_id')
    linhas = []
    for evento_id, grupo in confirmacoes.groupby('evento_id', sort=False):
        primeira_data = grupo['data_publicacao_fonte'].min()
        primeiras = grupo.loc[grupo['data_publicacao_fonte'].eq(primeira_data)]
        detalhes = [
            {
                'fonte_id': fonte.fonte_id,
                'tipo_fonte': fonte.tipo_fonte,
                'data_publicacao_utc': fonte.data_publicacao_fonte.date().isoformat()
                if pd.notna(fonte.data_publicacao_fonte) else None,
            }
            for fonte in grupo.itertuples(index=False)
        ]
        linhas.append({
            'evento_id': evento_id,
            'data_primeira_fonte_primaria_utc': primeira_data,
            'ids_fontes_primarias_primeira_data': '|'.join(primeiras['fonte_id']),
            'fontes_primarias_confirmatorias': json.dumps(detalhes, ensure_ascii=False),
        })
    return pd.DataFrame(linhas, columns=[
        'evento_id', 'data_primeira_fonte_primaria_utc', 'ids_fontes_primarias_primeira_data',
        'fontes_primarias_confirmatorias',
    ])


def _disponibilidade_experimento(pasta):
    auditoria = avaliar_disponibilidade(pasta).rename(columns={
        'data_primeiro_dia_utilizavel_utc': 'data_primeiro_dia_utilizavel_qualquer_fonte_utc',
        'elegivel_contexto_preditivo': 'elegivel_contexto_qualquer_fonte',
        'disponivel_inicio_data_referencia': 'disponivel_inicio_data_referencia_qualquer_fonte',
    })
    categorias = _ler_catalogo(pasta, 'eventos', ['evento_id', 'categoria'])
    auditoria = auditoria.merge(categorias, on='evento_id', validate='one_to_one')
    auditoria = auditoria.merge(_confirmacoes_primarias(pasta), on='evento_id', how='left', validate='one_to_one')
    auditoria['data_primeira_fonte_primaria_utc'] = pd.to_datetime(auditoria['data_primeira_fonte_primaria_utc'])
    auditoria['fontes_primarias_confirmatorias'] = auditoria['fontes_primarias_confirmatorias'].fillna('[]')
    auditoria['ids_fontes_primarias_primeira_data'] = auditoria['ids_fontes_primarias_primeira_data'].fillna('')
    campos_data = ['data_disponibilidade_publica', 'data_primeira_fonte_primaria_utc']
    auditoria['data_documental_evento_utc'] = auditoria[campos_data].max(axis=1, skipna=False)
    auditoria['data_primeiro_dia_utilizavel_utc'] = auditoria['data_documental_evento_utc'] + UM_DIA
    auditoria['elegivel_contexto_preditivo'] = auditoria['data_documental_evento_utc'].notna()
    auditoria['situacao_experimento05'] = 'documentado_com_fonte_primaria'
    auditoria.loc[auditoria['data_primeira_fonte_primaria_utc'].isna(), 'situacao_experimento05'] = (
        'sem_fonte_primaria_confirmatoria_datada'
    )
    auditoria.loc[auditoria['data_disponibilidade_publica'].isna(), 'situacao_experimento05'] = 'sem_data_publica_declarada'
    return auditoria


def preparar_eventos(
    pasta: Path, datas_alvo: pd.Series | pd.DatetimeIndex,
) -> tuple[pd.DataFrame, pd.DataFrame, dict]:
    """Consolida anúncios elegíveis nas idades 0–2 e 3–6 em dias de calendário.

    Idade zero é o primeiro dia UTC após a maior data entre a disponibilidade
    pública declarada e a primeira confirmação primária datada. As categorias e
    os IDs são diagnósticos. O modelo usa apenas as duas contagens exportadas.
    """
    datas = _dias_utc(pd.Series(datas_alvo)).drop_duplicates().sort_values()
    if datas.isna().any():
        raise ValueError('As datas-alvo de contexto devem estar preenchidas')
    auditoria = _disponibilidade_experimento(Path(pasta))
    habilitados = auditoria.loc[auditoria['elegivel_contexto_preditivo']].sort_values('evento_id')
    por_dia = {data: [] for data in datas}
    dias_recentes, dias_anteriores = Counter(), Counter()
    for evento in habilitados.itertuples(index=False):
        for idade in range(7):
            data = evento.data_primeiro_dia_utilizavel_utc + idade * UM_DIA
            if data in por_dia:
                por_dia[data].append((idade, evento))
                frequencia = dias_recentes if idade < 3 else dias_anteriores
                frequencia[evento.evento_id] += 1

    registros = []
    for data, ativos in por_dia.items():
        ids_recentes = [evento.evento_id for idade, evento in ativos if idade < 3]
        ids_anteriores = [evento.evento_id for idade, evento in ativos if idade >= 3]
        ids_por_categoria = {}
        for _, evento in ativos:
            if pd.notna(evento.categoria):
                ids_por_categoria.setdefault(evento.categoria, []).append(evento.evento_id)
        registros.append({
            'data_alvo': data,
            ATRIBUTOS_EVENTOS[0]: len(ids_recentes),
            ATRIBUTOS_EVENTOS[1]: len(ids_anteriores),
            'dia_com_contexto_eventos': bool(ativos),
            'categorias_eventos_ativos': '|'.join(sorted(ids_por_categoria)),
            'ids_eventos_por_categoria_json': json.dumps(ids_por_categoria, ensure_ascii=False, sort_keys=True, separators=(',', ':')),
            'ids_eventos_ativos': '|'.join(evento.evento_id for _, evento in ativos),
            'ids_eventos_0a2d': '|'.join(ids_recentes),
            'ids_eventos_3a6d': '|'.join(ids_anteriores),
            'data_max_documental_eventos': max((evento.data_documental_evento_utc for _, evento in ativos), default=pd.NaT),
        })
    colunas = [
        'data_alvo', *ATRIBUTOS_EVENTOS, 'dia_com_contexto_eventos', 'categorias_eventos_ativos',
        'ids_eventos_por_categoria_json',
        'ids_eventos_ativos', 'ids_eventos_0a2d', 'ids_eventos_3a6d', 'data_max_documental_eventos',
    ]
    atributos = pd.DataFrame(registros, columns=colunas).astype({
        'data_alvo': 'datetime64[ns]', 'data_max_documental_eventos': 'datetime64[ns]',
        'dia_com_contexto_eventos': 'bool', **dict.fromkeys(ATRIBUTOS_EVENTOS, 'int64'),
    })
    auditoria['dias_ativos_0a2d'] = auditoria['evento_id'].map(dias_recentes).fillna(0).astype(int)
    auditoria['dias_ativos_3a6d'] = auditoria['evento_id'].map(dias_anteriores).fillna(0).astype(int)
    auditoria['usado_no_painel'] = (auditoria['dias_ativos_0a2d'] + auditoria['dias_ativos_3a6d']).gt(0)
    metadados = {
        'atributos_eventos': list(ATRIBUTOS_EVENTOS),
        'tipos_confirmatorios_primarios': list(TIPOS_CONFIRMATORIOS_PRIMARIOS),
        'total_eventos_catalogo': len(auditoria),
        'eventos_elegiveis': len(habilitados),
        'eventos_usados_nos_dias_alvo': int(auditoria['usado_no_painel'].sum()),
        'dias_alvo': len(atributos),
        'dias_alvo_com_contexto': int(atributos['dia_com_contexto_eventos'].sum()),
        'contagem_eventos_por_situacao': dict(Counter(auditoria['situacao_experimento05'])),
        'regra_data': 'Primeiro dia utilizável é um dia UTC após a maior data documental exigida.',
        'limite_documental': 'As datas são as registradas no catálogo retrospectivo. Edições posteriores, fuso de fontes sem horário e a seleção histórica de eventos limitam a simulação prospectiva.',
        'atributos_tecnicos': 'A auditoria preserva os indicadores técnicos. Os atributos de previsão usam somente contagens de eventos.',
    }
    return atributos, auditoria, metadados
