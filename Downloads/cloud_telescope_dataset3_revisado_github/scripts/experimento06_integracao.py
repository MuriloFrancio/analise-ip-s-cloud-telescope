"""Entradas regionais e documentais para associações retrospectivas do Experimento 6."""

from __future__ import annotations

from hashlib import file_digest
import json
from pathlib import Path

import numpy as np
import pandas as pd

from validar_dataset_b import validar


ESCOPO_REGIONAL = 'TOTAL'
CONTAGENS_REGIONAIS = {
    ESCOPO_REGIONAL: 'pacotes', 'TCP': 'tcp', 'UDP': 'udp', 'ICMP': 'icmp', 'OUTROS': 'outros',
}
CHAVES_PAINEL = ['regiao', 'data_utc', 'escopo']


def _ler(arquivo, colunas=None, dtype=None):
    return pd.read_csv(arquivo, encoding='utf-8-sig', usecols=colunas, dtype=dtype)


def _dia_utc(valores):
    return pd.to_datetime(valores, format='ISO8601', utc=True).dt.tz_convert(None).dt.normalize()


def _verificar_chaves(df, chaves, nome):
    if df[chaves].isna().any().any() or df.duplicated(chaves).any():
        raise ValueError(f'{nome} contém chaves ausentes ou repetidas: {", ".join(chaves)}')


def _booleano(valores):
    representacoes = {'true': True, 'false': False, '1': True, '0': False, '1.0': True, '0.0': False}
    convertidos = valores.astype('string').str.strip().str.lower().map(representacoes).astype('boolean')
    if (valores.notna() & convertidos.isna()).any():
        raise ValueError('Sinalizador de cobertura ou de anomalia não reconhecido')
    return convertidos


def _validar_contagens(df, medidas, nome):
    observadas = df['cobertura'].fillna(False)
    valores = df.loc[observadas, ['sensores', *medidas]]
    if (valores.isna().any().any() or not np.isfinite(valores.to_numpy(dtype=float)).all()
            or valores.lt(0).any().any() or valores.mod(1).ne(0).any().any()
            or valores['sensores'].le(0).any()):
        raise ValueError(f'{nome} exige contagens inteiras e sensores positivos nos dias cobertos')


def _carregar_catalogo(caminhos):
    pasta = caminhos['eventos'].parent
    auditoria = validar(pasta)
    if auditoria['erros']:
        raise ValueError('Dataset B inválido. ' + ' | '.join(auditoria['erros']))
    eventos = _ler(caminhos['eventos'], dtype='string')
    for coluna in ('data_referencia', 'data_ocorrencia', 'data_divulgacao',
                   'data_disponibilidade_publica', 'data_fim_ocorrencia'):
        eventos[coluna] = _dia_utc(eventos[coluna])
    eventos['instante_inicio_utc'] = pd.to_datetime(eventos['instante_inicio_utc'], format='ISO8601', utc=True)
    # Normaliza apenas descrições explícitas do alcance do evento no catálogo.
    # O país de contexto e a extensão da organização não determinam o alcance.
    alcance = eventos.get('escopo_contexto', pd.Series('', index=eventos.index)).str.strip().str.casefold()
    territoriais = {'oriente médio', 'bahrein', 'ucrânia', 'austrália', 'estados unidos', 'frança', 'paquistão'}
    eventos['alcance_evento'] = 'nao_determinado'
    eventos.loc[alcance.isin(territoriais), 'alcance_evento'] = 'regional'
    eventos.loc[alcance.isin({'global', 'infraestrutura global'}), 'alcance_evento'] = 'global'
    fontes = _ler(caminhos['fontes'], dtype='string')
    vinculos = _ler(caminhos['vinculos'], dtype='string').merge(fontes, on='fonte_id', validate='many_to_one')
    campos = ['fonte_id', 'publicador', 'tipo_fonte', 'data_publicacao_fonte', 'url', 'papel']
    fontes_por_evento = []
    for evento_id, grupo in vinculos.groupby('evento_id', sort=False):
        grupo = grupo.sort_values('fonte_id')
        detalhes = grupo[campos].astype(object).where(grupo[campos].notna(), None)
        fontes_por_evento.append({
            'evento_id': evento_id,
            'fontes_vinculadas': '|'.join(sorted(set(grupo['fonte_id']))),
            'tipos_fontes_vinculadas': '|'.join(sorted(set(grupo['tipo_fonte'].dropna()))),
            'data_fonte_vinculada_mais_antiga': _dia_utc(grupo['data_publicacao_fonte']).min(),
            'fontes_vinculadas_json': json.dumps(detalhes.to_dict(orient='records'), ensure_ascii=False, separators=(',', ':')),
        })
    eventos = eventos.merge(pd.DataFrame(fontes_por_evento), on='evento_id', how='left', validate='one_to_one')
    indicadores = _ler(caminhos['indicadores'], dtype='string')
    portas = indicadores.loc[indicadores['tipo_indicador'].eq('porta_servico') & indicadores['porta'].notna()].copy()
    portas['protocolo'] = portas['protocolo'].str.upper()
    portas['porta'] = portas['porta'].astype('Int64')
    linhas = []
    for evento_id in eventos['evento_id']:
        for escopo in CONTAGENS_REGIONAIS:
            linhas.append({
                'evento_id': evento_id, 'escopo': escopo, 'protocolo': None if escopo == ESCOPO_REGIONAL else escopo,
                'porta': None, 'tipo_associacao': 'temporal_contextual', 'fontes_indicadores': '', 'forca_associacao': '',
            })
    for (evento_id, protocolo, porta), grupo in portas.groupby(['evento_id', 'protocolo', 'porta']):
        linhas.append({
            'evento_id': evento_id, 'escopo': f'{protocolo}/{porta}', 'protocolo': protocolo, 'porta': porta,
            'tipo_associacao': 'porta_documentada', 'fontes_indicadores': '|'.join(sorted(set(grupo['fonte_id']))),
            'forca_associacao': '|'.join(sorted(set(grupo['forca_associacao'].dropna()))),
        })
    escopos = pd.DataFrame(linhas).astype({'porta': 'Int64', 'protocolo': 'string'})
    auditoria['escopos_evento_temporais'] = int(escopos['tipo_associacao'].eq('temporal_contextual').sum())
    auditoria['escopos_evento_com_porta_documentada'] = int(escopos['tipo_associacao'].eq('porta_documentada').sum())
    return eventos, escopos, auditoria


def _painel_regional(caminho):
    medidas = list(CONTAGENS_REGIONAIS.values())
    base = _ler(caminho, ['regiao', 'dia_utc', 'sensores_observados', 'cobertura', *medidas]).rename(columns={
        'dia_utc': 'data_utc', 'sensores_observados': 'sensores',
    })
    base['data_utc'] = _dia_utc(base['data_utc'])
    base['cobertura'] = _booleano(base['cobertura'])
    if base.empty or base['cobertura'].isna().any():
        raise ValueError('O painel regional precisa registrar cobertura para cada linha informada')
    _verificar_chaves(base, ['regiao', 'data_utc'], 'Painel regional')
    _validar_contagens(base, medidas, 'Painel regional')
    bruto = base.loc[base['cobertura']]
    if not bruto['pacotes'].eq(bruto[medidas[1:]].sum(axis=1)).all():
        raise ValueError('Contagens dos protocolos não somam a contagem total de pacotes')
    indice = pd.MultiIndex.from_product([
        sorted(base['regiao'].unique()), pd.date_range(base['data_utc'].min(), base['data_utc'].max()),
    ], names=['regiao', 'data_utc'])
    base = base.set_index(['regiao', 'data_utc']).reindex(indice).reset_index()
    base['cobertura'] = base['cobertura'].fillna(False).astype(bool)
    base.loc[~base['cobertura'], ['sensores', *medidas]] = np.nan
    nomes_escopos = {coluna: escopo for escopo, coluna in CONTAGENS_REGIONAIS.items()}
    regional = base.rename(columns=nomes_escopos).melt(
        id_vars=['regiao', 'data_utc', 'sensores', 'cobertura'], value_vars=CONTAGENS_REGIONAIS,
        var_name='escopo', value_name='pacotes',
    )
    return base, regional


def _painel_servicos(caminho, base, escopos):
    chaves_dia = ['regiao', 'data_utc']
    grade = base[chaves_dia + ['sensores', 'cobertura']].rename(columns={
        'sensores': 'sensores_regiao', 'cobertura': 'cobertura_regiao',
    })
    grade = grade.merge(pd.DataFrame({'escopo': sorted(escopos)}), how='cross')
    if not caminho.is_file() or not escopos:
        grade = grade.assign(cobertura=False, sensores=np.nan, pacotes=np.nan)
        return grade[CHAVES_PAINEL + ['cobertura', 'sensores', 'pacotes']]

    servicos = _ler(caminho, ['regiao', 'dia_utc', 'protocolo', 'porta', 'sensores', 'cobertura', 'pacotes_porta'])
    servicos['escopo'] = servicos['protocolo'].str.upper() + '/' + servicos['porta'].astype('Int64').astype('string')
    servicos = servicos.loc[servicos['escopo'].isin(escopos)].rename(columns={'dia_utc': 'data_utc', 'pacotes_porta': 'pacotes'})
    servicos['data_utc'] = _dia_utc(servicos['data_utc'])
    servicos['cobertura'] = _booleano(servicos['cobertura'])
    if servicos['cobertura'].isna().any():
        raise ValueError('O painel de serviços precisa registrar cobertura para cada linha informada')
    _verificar_chaves(servicos, CHAVES_PAINEL, 'Painel de serviços')
    _validar_contagens(servicos, ['pacotes'], 'Painel de serviços')
    unido = grade.merge(servicos[CHAVES_PAINEL + ['sensores', 'cobertura', 'pacotes']],
                        on=CHAVES_PAINEL, how='left', validate='one_to_one')
    unido['cobertura'] = unido['cobertura'].fillna(False).astype(bool)
    observados = unido.loc[unido['cobertura']]
    if not observados['cobertura_regiao'].all() or not observados['sensores'].eq(observados['sensores_regiao']).all():
        raise ValueError('A exposição nos serviços precisa ser consistente com a cobertura regional')
    unido.loc[~unido['cobertura'], ['sensores', 'pacotes']] = np.nan
    return unido[CHAVES_PAINEL + ['cobertura', 'sensores', 'pacotes']]


def _ler_if(caminho, escopos=None):
    campos = CHAVES_PAINEL + ['escore_if_historico', 'anomalia_if_historica', 'pico_if_historico',
                              'if_particao', 'if_data_max_treino', 'if_fora_ajuste', 'if_fonte']
    meta = {'arquivo': str(caminho), 'status': 'ausente', 'linhas': 0}
    if not caminho.is_file():
        return pd.DataFrame(columns=campos).astype({'data_utc': 'datetime64[ns]', 'if_data_max_treino': 'datetime64[ns]'}), meta
    servico = escopos is not None
    mapeamento = {
        'dia_utc': 'data_utc', 'score_anomalia': 'escore_if_historico', 'particao': 'if_particao',
        ('anomalia_geral' if servico else 'sinalizado_iforest'): 'anomalia_if_historica',
        ('pico_iforest' if servico else 'sinalizado_pico_iforest'): 'pico_if_historico',
    }
    seletores = ['protocolo', 'porta'] if servico else []
    escores = _ler(caminho, ['regiao', *mapeamento, *seletores]).rename(columns=mapeamento)
    escores['data_utc'] = _dia_utc(escores['data_utc'])
    escores['escore_if_historico'] = pd.to_numeric(escores['escore_if_historico'], errors='raise')
    valido = np.isfinite(escores['escore_if_historico'])
    escores['escore_if_historico'] = escores['escore_if_historico'].where(valido)
    for coluna in ('anomalia_if_historica', 'pico_if_historico'):
        escores[coluna] = _booleano(escores[coluna]).where(valido)
    data_max_treino = escores.loc[escores['if_particao'].eq('treino'), 'data_utc'].max()
    if servico:
        escores['escopo'] = escores['protocolo'].str.upper() + '/' + escores['porta'].astype('Int64').astype('string')
        escores = escores.loc[escores['escopo'].isin(escopos)].copy()
    else:
        escores['escopo'] = ESCOPO_REGIONAL
    _verificar_chaves(escores, CHAVES_PAINEL, 'Pontuações do Isolation Forest')
    escores['if_data_max_treino'] = data_max_treino
    fora_ajuste = escores['data_utc'].gt(data_max_treino) & escores['if_particao'].isin(['validacao', 'teste', 'fora_divisao'])
    escores['if_fora_ajuste'] = fora_ajuste.astype('boolean').where(escores['escore_if_historico'].notna() & pd.notna(data_max_treino))
    escores['if_fonte'] = 'if_servicos_experimento03' if servico else 'if_regional_experimento01'
    meta.update({
        'status': 'carregado', 'linhas': len(escores),
        'ultima_data_particao_treino': data_max_treino.date().isoformat() if pd.notna(data_max_treino) else None,
        'linhas_fora_ajuste': int(escores['if_fora_ajuste'].sum()),
        'particoes': sorted(escores['if_particao'].dropna().unique().tolist()),
    })
    return escores[campos], meta


def carregar_integracao(raiz: Path) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame, dict]:
    """Lê agregados locais e vincula escores fora do ajuste por região, dia e escopo."""
    raiz = Path(raiz)
    dados = raiz / 'dados_externos/dataset_b_v02'
    saidas = raiz / 'outputs'
    caminhos = {
        'eventos': dados / 'eventos.csv', 'fontes': dados / 'fontes.csv',
        'vinculos': dados / 'eventos_fontes.csv', 'indicadores': dados / 'eventos_indicadores.csv',
        'painel_regional': saidas / 'ml_regional/cobertura_e_series_regiao_dia.csv',
        'painel_servicos': saidas / 'experimento_03/portas/series_portas_com_cobertura.csv',
        'if_regional': saidas / 'ml_regional/experimento_01/pontuacoes_regiao_dia.csv',
        'if_servicos': saidas / 'experimento_03/modelo_portas/pontuacoes_portas.csv',
    }
    eventos, escopos, doc = _carregar_catalogo(caminhos)
    portas = set(escopos.loc[escopos['tipo_associacao'].eq('porta_documentada'), 'escopo'])
    base, regional = _painel_regional(caminhos['painel_regional'])
    servicos = _painel_servicos(caminhos['painel_servicos'], base, portas)
    painel = pd.concat([regional, servicos], ignore_index=True)
    if_regional, meta_regional = _ler_if(caminhos['if_regional'])
    if_servicos, meta_servicos = _ler_if(caminhos['if_servicos'], portas)
    escores = pd.concat([df for df in (if_regional, if_servicos) if len(df)] or [if_regional], ignore_index=True)
    painel = painel.merge(escores, on=CHAVES_PAINEL, how='left', validate='one_to_one')
    for coluna in ('escore_if_historico', 'anomalia_if_historica', 'pico_if_historico', 'if_fora_ajuste'):
        painel[coluna] = painel[coluna].where(painel['cobertura'])
    elegiveis = painel['if_fora_ajuste'].astype('boolean').fillna(False)
    painel['escore_if'] = painel['escore_if_historico'].where(elegiveis).astype(float)
    painel['anomalia_if'] = painel['anomalia_if_historica'].where(elegiveis).astype('boolean')
    painel['pico_if'] = painel['pico_if_historico'].where(elegiveis).astype('boolean')

    entradas = {}
    for nome, caminho in caminhos.items():
        entrada = {'arquivo': str(caminho.relative_to(raiz)), 'existe': caminho.is_file()}
        if entrada['existe']:
            with caminho.open('rb') as arquivo:
                entrada['sha256'] = file_digest(arquivo, 'sha256').hexdigest()
            entrada['bytes'] = caminho.stat().st_size
        entradas[nome] = entrada
    metadados = {
        'entradas': entradas, 'dataset_b': doc,
        'if': {'regional': meta_regional, 'servicos': meta_servicos},
        'datas': int(painel['data_utc'].nunique()), 'regioes': int(painel['regiao'].nunique()),
        'linhas_painel': len(painel),
        'linhas_cobertas_por_escopo': {str(k): int(v) for k, v in painel.groupby('escopo')['cobertura'].sum().items()},
        'linhas_if_fora_ajuste_por_escopo': {
            str(k): int(v) for k, v in painel.groupby('escopo')['escore_if'].count().items()
        },
        'exposicao': 'Sensores identificados no dia UTC. A medida aproxima exposição e difere de sensor-horas.',
        'escopos': 'Total e protocolos são contextuais. Uma porta exige indicador documental ligado ao evento.',
        'if_limite': 'A associação usa somente escores posteriores à partição de treino. Protocolos gerais carecem de escore próprio e cada modelo histórico tem escala específica.',
    }
    return eventos, escopos, painel.sort_values(CHAVES_PAINEL).reset_index(drop=True), metadados
