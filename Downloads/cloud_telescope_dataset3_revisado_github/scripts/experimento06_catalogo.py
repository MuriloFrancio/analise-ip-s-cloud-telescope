"""Audita o Dataset B e descreve quadros documentais independentes do tráfego."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pandas as pd

from experimento05_eventos import TIPOS_CONFIRMATORIOS_PRIMARIOS


CATEGORIAS_V02 = (
    'alerta_seguranca', 'contexto_geopolitico', 'divulgacao_tecnica',
    'falha_infraestrutura', 'incidente_cibernetico', 'interrupcao_conectividade', 'operacao_contra_botnet',
    'operacao_policial', 'vulnerabilidade',
)
DATAS_EVENTO = ('data_referencia', 'data_ocorrencia', 'data_divulgacao', 'data_disponibilidade_publica')
CAMPOS_EVENTO = ('escopo_contexto', 'pais_contexto', 'alvo_ou_produto', 'cve_principal')

QUADROS = (
    (
        'cisa_kev', 'vulnerabilidade', 'CISA', 'https://github.com/cisagov/kev-data',
        'JSON de todos os CVEs KEV com dateAdded no intervalo UTC fechado',
        'Inclusão no catálogo CISA, por dateAdded', 'CVEs distintos que satisfazem o filtro no snapshot',
        'CVE normalizado como entidade e KEV como marco documental próprio',
        'Fixar commit, hash do JSON, catalogVersion e dateReleased; preferir snapshots contemporâneos',
        'Cobertura seletiva do KEV; dateAdded não é ocorrência, divulgação inicial nem início comprovado de exploração',
    ),
    (
        'cisa_advisories', 'alerta_seguranca;divulgacao_tecnica', 'CISA',
        'https://www.cisa.gov/news-events/cybersecurity-advisories',
        'Paginar o índice oficial de alertas e avisos, com tipos e período congelados',
        'Primeira publicação do aviso com evidência datada', 'IDs de avisos enumerados nos tipos congelados',
        'ID estável do aviso; atualizações mantidas como versões; unificar republicação conjunta comprovada',
        'Guardar páginas brutas, filtros, contagem de paginação, publicação original e atualização',
        'Cobertura editorial. Entidade e marco diferentes quando um aviso agrupa vários assuntos',
    ),
    (
        'sec_edgar_105', 'incidente_cibernetico', 'SEC EDGAR',
        'https://www.sec.gov/search-filings/edgar-search-assistance/accessing-edgar-data',
        'Enumerar índices de formulários 8-K e variantes listadas na edição EDGAR 23.4 com item 1.05',
        'Aceite público no EDGAR, com o fuso de origem convertido para UTC',
        'Formulários aceitos com item 1.05 e incidentes únicos após revisar aditivos',
        'Accession number e cadeia de aditivos; entidade CIK e marco de incidente confirmados separadamente',
        'Arquivar índices, accession numbers, formulário, hora de aceite e release EDGAR',
        'Item disponível a partir de 2023-12-18; antes disso, quadro indisponível. Incidentes materiais de registrantes',
    ),
    (
        'doj_ccips', 'operacao_contra_botnet;operacao_policial', 'Departamento de Justiça dos EUA',
        'https://www.justice.gov/criminal/computer-crime-and-intellectual-property-section-ccips-news',
        'Enumerar comunicados no arquivo oficial CCIPS. Dois revisores aplicam critérios explícitos de operação',
        'Primeira publicação do comunicado; ocorrência registrada à parte',
        'Comunicados oficiais triados e operações únicas segundo a regra congelada',
        'ID/URL do comunicado e vínculo confirmado a processo ou operação; republicações ficam como fontes',
        'Arquivar páginas e comunicados, consulta, arquivos de auditoria e decisões por revisor',
        'Cobertura editorial e jurisdicional. Comunicado não garante data da ação operacional',
    ),
    (
        'cloudflare_radar_outages', 'falha_infraestrutura;interrupcao_conectividade', 'Cloudflare Radar',
        'https://developers.cloudflare.com/api/resources/radar/subresources/annotations/subresources/outages/methods/get/',
        'Exportar anotações públicas para datas e escopos congelados; registrar limites e ausência de resposta',
        'startDate/endDate como ocorrência; primeira evidência pública datada em campo separado',
        'IDs de anotações retornados nas datas, escopos e filtros fixados',
        'ID do provedor e vínculo verificado à mesma interrupção quando houver múltiplas anotações',
        'Guardar filtros, paginação, JSON por consulta, versão e data de publicação verificável quando disponível',
        'Visibilidade do provedor e histórico acessível; consulta requer autorização do serviço',
    ),
    (
        'ripe_atlas', 'falha_infraestrutura', 'RIPE NCC',
        'https://atlas.ripe.net/docs/apis/rest-api-manual/measurements/results-and-latest/',
        'Congelar medições e cobertura de sondas antes de coletar resultados; usar como corroborador',
        'Timestamp da medição, separado da disponibilidade pública do episódio',
        'Medições e sondas no desenho aprovado, com perdas e cobertura registradas',
        'IDs de medição, sonda e timestamp; grade de horários para comparar observações',
        'Guardar IDs, metadados, resultados e regras de cobertura do período',
        'Telemetria mede conectividade das sondas e não fornece censo de incidentes',
    ),
    (
        'reliefweb_ocha', 'contexto_geopolitico', 'OCHA ReliefWeb',
        'https://apidoc.reliefweb.int/read/resources/reports/',
        'Enumerar relatórios publicados com IDs de publicadores, países, temas e formatos congelados',
        'date.original é publicação original; date.created é a entrada na plataforma',
        'IDs de relatórios retornados e episódios que passam triagem temática',
        'ID ReliefWeb e documento original; vários relatos podem confirmar um único episódio',
        'Guardar consulta, totalCount, páginas, IDs, data original e data de modificação',
        'Conteúdo curado com viés de cobertura; API exige appname aprovado; disponibilidade pública pode ser posterior',
    ),
)

COLUNAS_QUADROS = (
    'quadro_id', 'categorias_alvo', 'publicador', 'documentacao', 'regra_elegibilidade',
    'eixo_temporal', 'denominador_proposto', 'deduplicacao', 'fixacao_snapshot', 'limitacao',
)


def ler_tabela(pasta, nome, colunas):
    caminho = pasta / f'{nome}.csv'
    dados = pd.read_csv(caminho, encoding='utf-8-sig', dtype=str, keep_default_na=False)
    faltam = set(colunas) - set(dados)
    if faltam:
        raise ValueError(f'Campos ausentes em {caminho.name}: {sorted(faltam)}')
    return dados[list(colunas)].apply(lambda coluna: coluna.str.strip())


def validar_chave(dados, chave, nome):
    if dados[chave].isna().any().any() or dados[chave].eq('').any().any() or dados.duplicated(chave).any():
        raise ValueError(f'Chave vazia ou duplicada em {nome}: {chave}')


def data_documental(serie):
    sintaxe = serie.str.fullmatch(r'\d{4}-\d{2}-\d{2}')
    return pd.to_datetime(serie.where(sintaxe), format='%Y-%m-%d', errors='coerce')


def contagem_campo(tabela, campo, informado, valido=None):
    valido = informado if valido is None else valido
    return {
        'tabela': tabela, 'campo': campo, 'n_registros': len(informado),
        'n_validos_ou_presentes': int(valido.sum()), 'n_ausentes': int((~informado).sum()),
        'n_invalidos': int((informado & ~valido).sum()),
    }


def calcular_qualidade(eventos, fontes, vinculos, indicadores, inicio, fim):
    qualidade = eventos.copy()
    resumo = []
    for campo in DATAS_EVENTO:
        informado = eventos[campo].ne('')
        convertido = data_documental(eventos[campo])
        qualidade[f'{campo}_estado'] = 'ausente'
        qualidade.loc[informado, f'{campo}_estado'] = 'invalida'
        qualidade.loc[convertido.notna(), f'{campo}_estado'] = 'valida'
        qualidade[campo] = convertido
        resumo.append(contagem_campo('eventos', campo, informado, convertido.notna()))
    for campo in CAMPOS_EVENTO:
        resumo.append(contagem_campo('eventos', campo, eventos[campo].ne('')))

    fontes['publicacao'] = data_documental(fontes.data_publicacao_fonte)
    resumo.append(contagem_campo('fontes', 'data_publicacao_fonte', fontes.data_publicacao_fonte.ne(''),
                                fontes.publicacao.notna()))
    ref = qualidade.data_referencia
    publica = qualidade.data_disponibilidade_publica
    qualidade['mes_referencia'] = ref.dt.strftime('%Y-%m')
    qualidade['referencia_no_periodo'] = ref.between(inicio, fim)
    qualidade['dias_divulgacao_menos_ocorrencia'] = (qualidade.data_divulgacao - qualidade.data_ocorrencia).dt.days
    qualidade['dias_disponibilidade_menos_referencia'] = (publica - ref).dt.days

    documentos = vinculos.merge(fontes, on='fonte_id', validate='many_to_one')
    confirmacoes = documentos.loc[
        documentos.tipo_fonte.str.lower().isin(TIPOS_CONFIRMATORIOS_PRIMARIOS)
        & documentos.papel.eq('confirmacao_do_evento')
    ]
    primeiras_fontes = confirmacoes.groupby('evento_id').publicacao.min()
    qualidade['primeira_confirmacao_primaria_datada'] = qualidade.evento_id.map(primeiras_fontes)
    qualidade['dias_fonte_primaria_menos_disponibilidade'] = (
        qualidade.primeira_confirmacao_primaria_datada - publica
    ).dt.days
    qualidade['fonte_primaria_posterior_publica'] = qualidade.dias_fonte_primaria_menos_disponibilidade.gt(0)
    qualidade['disponibilidade_posterior_referencia'] = qualidade.dias_disponibilidade_menos_referencia.gt(0)
    qualidade['contexto_preditivo_datado'] = publica.notna() & qualidade.primeira_confirmacao_primaria_datada.notna()
    qualidade['n_fontes'] = qualidade.evento_id.map(documentos.groupby('evento_id').fonte_id.nunique()).fillna(0).astype(int)
    qualidade['n_indicadores'] = qualidade.evento_id.map(indicadores.groupby('evento_id').size()).fillna(0).astype(int)
    disposicao_indicadores = indicadores.merge(fontes[['fonte_id', 'publicacao']], on='fonte_id', validate='many_to_one')
    transportes = disposicao_indicadores.protocolo.str.upper()
    portas = pd.to_numeric(disposicao_indicadores.porta, errors='coerce')
    valida = disposicao_indicadores.porta.str.fullmatch(r'\d{1,5}') & portas.between(0, 65535)
    tipo_porta = disposicao_indicadores.tipo_indicador.eq('porta_servico')
    par_valido = tipo_porta & valida & transportes.isin(['TCP', 'UDP'])
    sinais = {
        'tem_indicador': qualidade.n_indicadores.gt(0),
        'tem_fonte_primaria_datada': qualidade.primeira_confirmacao_primaria_datada.notna(),
        'tem_protocolo_transporte': qualidade.evento_id.isin(disposicao_indicadores.loc[transportes.isin(['TCP', 'UDP']), 'evento_id']),
        'tem_protocolo_aplicacao': qualidade.evento_id.isin(disposicao_indicadores.loc[
            disposicao_indicadores.tipo_indicador.eq('protocolo_aplicacao') & disposicao_indicadores.valor.ne(''), 'evento_id'
        ]),
        'tem_porta_documentada': qualidade.evento_id.isin(disposicao_indicadores.loc[par_valido, 'evento_id']),
        'tem_porta_com_fonte_datada': qualidade.evento_id.isin(disposicao_indicadores.loc[par_valido & disposicao_indicadores.publicacao.notna(), 'evento_id']),
    }
    for coluna, sinal in sinais.items():
        qualidade[coluna] = sinal
        resumo.append(contagem_campo('eventos', coluna, sinal))
    resumo.extend([
        contagem_campo('indicadores', 'valor', disposicao_indicadores.valor.ne('')),
        contagem_campo('indicadores', 'protocolo', disposicao_indicadores.protocolo.ne('')),
        contagem_campo('indicadores', 'porta', disposicao_indicadores.porta.ne(''), valida),
    ])
    return qualidade, documentos, pd.DataFrame(resumo)


def grade_cobertura(qualidade, documentos, tipos, inicio, fim):
    dias_mes = pd.Series(1, index=pd.date_range(inicio, fim)).groupby(lambda data: data.strftime('%Y-%m')).sum()
    categorias = sorted(set(CATEGORIAS_V02) | set(qualidade.categoria))
    grade = pd.MultiIndex.from_product([dias_mes.index, categorias], names=['mes_referencia', 'categoria']).to_frame(index=False)
    grade['n_dias_no_recorte'] = grade.mes_referencia.map(dias_mes)
    incluidos = qualidade.loc[qualidade.referencia_no_periodo].copy()
    chaves = ['mes_referencia', 'categoria']
    contagens = incluidos.groupby(chaves).agg(
        n_eventos=('evento_id', 'size'), n_datas_distintas=('data_referencia', 'nunique'),
        n_ocorrencias_datadas=('data_ocorrencia', 'count'), n_divulgacoes_datadas=('data_divulgacao', 'count'),
        n_disponibilidades_datadas=('data_disponibilidade_publica', 'count'),
        n_confirmacoes_primarias_datadas=('tem_fonte_primaria_datada', 'sum'),
        n_escopos_preenchidos=('escopo_contexto', lambda valores: valores.ne('').sum()),
        n_eventos_com_indicador=('tem_indicador', 'sum'), n_eventos_com_porta=('tem_porta_documentada', 'sum'),
    )
    cobertura = grade.join(contagens, on=chaves)
    cobertura[contagens.columns] = cobertura[contagens.columns].fillna(0).astype(int)

    pares = documentos.merge(incluidos[['evento_id', *chaves]], on='evento_id', validate='many_to_one')
    por_tipo = cobertura[[*chaves, 'n_dias_no_recorte', 'n_eventos']].merge(
        pd.DataFrame({'tipo_fonte': tipos}), how='cross'
    )
    chave_tipo = [*chaves, 'tipo_fonte']
    contagem_fontes = pares.groupby(chave_tipo).agg(
        n_eventos_com_tipo_fonte=('evento_id', 'nunique'), n_vinculos=('fonte_id', 'size'),
        n_fontes_distintas=('fonte_id', 'nunique'),
    )
    contagem_fontes['n_fontes_distintas_datadas'] = pares.loc[pares.publicacao.notna()].groupby(chave_tipo).fonte_id.nunique()
    por_tipo = por_tipo.join(contagem_fontes, on=chave_tipo)
    por_tipo[contagem_fontes.columns] = por_tipo[contagem_fontes.columns].fillna(0).astype(int)
    return cobertura, por_tipo


def auditar_piloto_kev(caminho, qualidade, inicio, fim):
    """Resume o recorte KEV fixado, sem usar o dia de inclusão como ocorrência."""
    conteudo = caminho.read_bytes()
    meta = json.loads(conteudo)
    registros = meta.pop('registros')
    piloto = pd.DataFrame(registros, columns=['cve_id', 'date_added'])
    piloto['data_inclusao_kev'] = data_documental(piloto.pop('date_added'))
    validar_chave(piloto, ['cve_id'], 'piloto KEV')
    inicio_quadro = pd.Timestamp(meta['inicio_quadro_utc'])
    fim_quadro = pd.Timestamp(meta['fim_quadro_utc'])
    if (len(piloto) != meta['n_registros_ledger'] or len(piloto) > meta['n_registros_snapshot_fonte']
            or not piloto.cve_id.str.fullmatch(r'CVE-\d{4}-\d{4,}').all()
            or not piloto.data_inclusao_kev.between(inicio_quadro, fim_quadro).all()):
        raise ValueError('O recorte local do piloto KEV não corresponde aos metadados congelados.')
    piloto = piloto.loc[piloto.data_inclusao_kev.between(inicio, fim)].copy()
    piloto['mes_inclusao'] = piloto.data_inclusao_kev.dt.strftime('%Y-%m')
    ids_v02 = qualidade.evento_id.str.upper()
    piloto['cve_como_id_v02'] = piloto.cve_id.isin(ids_v02)
    piloto['cve_principal_v02'] = piloto.cve_id.isin(qualidade.cve_principal.str.upper())
    piloto['cve_referenciada_na_v02'] = piloto.cve_como_id_v02 | piloto.cve_principal_v02

    calendario = pd.date_range(inicio, fim)
    meses = pd.DataFrame({
        'mes_inclusao': calendario.strftime('%Y-%m'),
        'coberto': (calendario >= inicio_quadro) & (calendario <= fim_quadro),
    }).groupby('mes_inclusao', as_index=False).coberto.sum().rename(columns={'coberto': 'n_dias_quadro_kev'})
    contagens = piloto.groupby('mes_inclusao').agg(
        n_cves_kev=('cve_id', 'size'), n_datas_inclusao_distintas=('data_inclusao_kev', 'nunique'),
        n_cves_referenciadas_na_v02=('cve_referenciada_na_v02', 'sum'),
    )
    meses = meses.join(contagens, on='mes_inclusao')
    for coluna in contagens:
        meses[coluna] = meses[coluna].fillna(0).astype('Int64').where(meses.n_dias_quadro_kev.gt(0))
    meta.update({
        'arquivo_ledger': caminho.name,
        'sha256_ledger': hashlib.sha256(conteudo).hexdigest(),
        'periodo_solicitado_inteiro_no_quadro': inicio >= inicio_quadro and fim <= fim_quadro,
        'n_cves_no_recorte': len(piloto),
        'n_datas_inclusao_distintas': piloto.data_inclusao_kev.nunique(),
        'n_cves_como_id_v02': int(piloto.cve_como_id_v02.sum()),
        'n_cves_como_principal_v02': int(piloto.cve_principal_v02.sum()),
        'n_cves_referenciadas_na_v02': int(piloto.cve_referenciada_na_v02.sum()),
        'n_cves_sem_referencia_na_v02': int((~piloto.cve_referenciada_na_v02).sum()),
        'regra_sobreposicao_v02': 'Igualdade de CVE com evento_id ou cve_principal; relação de entidade sem igualar marcos ou datas.',
        'limitacao': 'Recorte retrospectivo da versão congelada. Data de inclusão documenta o marco KEV. O piloto fica fora das características e da validação preditiva congeladas.',
    })
    return piloto.sort_values(['data_inclusao_kev', 'cve_id']), meses, meta


def auditar_catalogo(raiz: Path, inicio: pd.Timestamp, fim: pd.Timestamp) -> tuple[dict[str, pd.DataFrame], dict]:
    """Conta cobertura documental sem consultar a Internet ou os dados do telescópio."""
    raiz = Path(raiz)
    pasta_projeto = raiz / 'dados_externos' / 'dataset_b_v02'
    pasta = pasta_projeto if pasta_projeto.is_dir() else raiz
    inicio, fim = (pd.to_datetime(data, utc=True).tz_convert(None).normalize() for data in (inicio, fim))
    if pd.isna(inicio) or pd.isna(fim) or inicio > fim:
        raise ValueError('Intervalo documental inválido.')

    eventos = ler_tabela(pasta, 'eventos', ('evento_id', 'categoria', 'tipo_data_referencia', *DATAS_EVENTO, *CAMPOS_EVENTO))
    fontes = ler_tabela(pasta, 'fontes', ('fonte_id', 'tipo_fonte', 'data_publicacao_fonte', 'url'))
    vinculos = ler_tabela(pasta, 'eventos_fontes', ('evento_id', 'fonte_id', 'papel'))
    indicadores = ler_tabela(pasta, 'eventos_indicadores', (
        'indicador_id', 'evento_id', 'tipo_indicador', 'valor', 'protocolo', 'porta', 'fonte_id',
    ))
    validar_chave(eventos, ['evento_id'], 'eventos')
    validar_chave(fontes, ['fonte_id'], 'fontes')
    validar_chave(vinculos, ['evento_id', 'fonte_id', 'papel'], 'eventos_fontes')
    validar_chave(indicadores, ['indicador_id'], 'eventos_indicadores')
    for tabela in (vinculos, indicadores):
        if not tabela.evento_id.isin(eventos.evento_id).all() or not tabela.fonte_id.isin(fontes.fonte_id).all():
            raise ValueError('O catálogo contém vínculo ou indicador sem evento/fonte correspondente.')

    qualidade, documentos, resumo = calcular_qualidade(eventos, fontes, vinculos, indicadores, inicio, fim)
    cobertura, por_tipo = grade_cobertura(qualidade, documentos, sorted(fontes.tipo_fonte.unique()), inicio, fim)
    fontes['publicacao_no_periodo'] = fontes.publicacao.between(inicio, fim)
    fontes_por_tipo = fontes.groupby('tipo_fonte', as_index=False).agg(
        n_fontes=('fonte_id', 'size'), n_fontes_com_publicacao_datada=('publicacao', 'count'),
        n_fontes_publicadas_no_periodo=('publicacao_no_periodo', 'sum'),
    )
    grade = pd.DataFrame(QUADROS, columns=COLUNAS_QUADROS).assign(
        inicio_utc=inicio.date().isoformat(), fim_utc=fim.date().isoformat(),
        estado='quadro_planejado_ainda_sem_snapshot',
    )
    nomes = ('eventos', 'fontes', 'eventos_fontes', 'eventos_indicadores')
    metadados = {
        'inicio_utc': inicio.date().isoformat(), 'fim_utc': fim.date().isoformat(),
        'dias_no_periodo': (fim - inicio).days + 1,
        'n_eventos': len(eventos), 'n_eventos_referencia_no_periodo': int(qualidade.referencia_no_periodo.sum()),
        'n_datas_referencia_distintas_no_periodo': int(qualidade.loc[qualidade.referencia_no_periodo, 'data_referencia'].nunique()),
        'n_fontes': len(fontes), 'n_vinculos': len(vinculos), 'n_indicadores': len(indicadores),
        'n_eventos_com_porta_documentada': int(qualidade.tem_porta_documentada.sum()),
        'n_eventos_com_porta_e_fonte_datada': int(qualidade.tem_porta_com_fonte_datada.sum()),
        'n_eventos_com_confirmacao_primaria_datada': int(qualidade.tem_fonte_primaria_datada.sum()),
        'n_eventos_com_contexto_preditivo_datado': int(qualidade.contexto_preditivo_datado.sum()),
        'n_quadros_planejados': len(grade),
        'criterio_qualidade': 'Dimensões separadas: preenchimento, validade de sintaxe, vínculos e precedência documental. Conteúdo e cronologia exigem confirmação na fonte.',
        'congelamento_expansao': 'Fixar antes da análise os filtros, categorias, escopos, normas de elegibilidade, unidade, deduplicação e versão da fonte. Enumerar todos os elegíveis ou congelar tamanho e semente de amostra aleatória por mês e quadro antes de consultar tráfego.',
        'ordem_amostragem_proposta': 'Se não for censo do quadro, ordenar elegíveis por SHA-256 de semente, quadro, mês UTC e ID nativo em JSON canônico; selecionar os primeiros n no estrato e publicar n e N.',
        'distincao_temporal': 'Separar ocorrência, anúncio, publicação da fonte, primeira disponibilidade documentada e coleta da versão. Usar somente valores e versões comprovadamente públicos no corte preditivo.',
        'proveniencia_expansao': 'Registrar URL e consulta, snapshot/versão e hash, hora da coleta, quarentena de falhas de acesso, contagens elegíveis, excluídas e duplicadas e decisão de cada revisão documental.',
        'hashes_catalogo_sha256': {f'{nome}.csv': hashlib.sha256((pasta / f'{nome}.csv').read_bytes()).hexdigest() for nome in nomes},
    }
    tabelas = {
        'catalogo_por_mes_categoria': cobertura,
        'catalogo_fontes_por_mes_tipo': por_tipo,
        'catalogo_fontes_por_tipo': fontes_por_tipo,
        'catalogo_qualidade_evento': qualidade,
        'catalogo_qualidade_resumo': resumo,
        'catalogo_grade_expansao': grade,
    }
    caminho_piloto = pasta.parent / 'piloto_expansao_kev.json'
    if caminho_piloto.is_file():
        piloto, por_mes, meta_piloto = auditar_piloto_kev(caminho_piloto, qualidade, inicio, fim)
        tabelas['catalogo_piloto_kev_registros'] = piloto
        tabelas['catalogo_piloto_kev_por_mes'] = por_mes
        metadados['piloto_kev'] = meta_piloto
        grade.loc[grade.quadro_id.eq('cisa_kev'), 'estado'] = 'piloto_retrospectivo_com_snapshot'
    return tabelas, metadados
