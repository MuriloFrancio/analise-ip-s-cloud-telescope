"""Diagnostica a disponibilidade e reutilização de placebos regionais."""

from __future__ import annotations

import numpy as np
import pandas as pd


CHAVE_COMPARACAO = ['evento_id', 'regiao_aws', 'escopo_trafego', 'janela_dias']
CHAVE_CANDIDATO = ['regiao_aws', 'escopo_trafego', 'data_controle']
CHAVE_CONTROLE = CHAVE_COMPARACAO + ['data_controle']


def datas_utc(valores):
    return pd.to_datetime(valores, utc=True, errors='raise').dt.tz_convert(None).dt.normalize()


def janela_contida(datas, largura, inicio, fim):
    delta = pd.Timedelta(days=largura)
    return datas.between(inicio + delta, fim - delta)


def validar_chave(tabela, campos, nome):
    if tabela[campos].isna().any().any() or tabela.duplicated(campos).any():
        raise ValueError(f'{nome} contém chave ausente ou duplicada: {campos}')


def blocos_de_eventos(eventos, largura):
    """Marca componentes das janelas fechadas que se tocam ou se interceptam."""
    ordenados = eventos.sort_values(['data_evento', 'evento_id'])
    novos = ordenados.data_evento.diff().dt.days.gt(2 * largura)
    return (novos.cumsum() + 1).reindex(eventos.index)


def contagens_por_centro(centros, catalogo, largura):
    """Carrega o calendário em nível de ID, inclusive IDs com a mesma âncora."""
    datas = pd.DatetimeIndex(catalogo.data_evento).to_numpy(dtype='datetime64[D]')
    ids = catalogo.evento_id.to_numpy()
    contagens = []
    for centro in pd.DatetimeIndex(centros).unique().sort_values():
        distancias = np.abs((datas - centro.to_datetime64().astype('datetime64[D]')).astype(int))
        sobrepostos = distancias <= 2 * largura
        contagens.append({
            'centro': centro,
            'n_eventos_centro': int(np.count_nonzero(distancias == 0)),
            'n_eventos_na_janela': int(np.count_nonzero(distancias <= largura)),
            'n_eventos_sobrepostos': int(np.count_nonzero(sobrepostos)),
            'n_datas_sobrepostas': int(np.unique(datas[sobrepostos]).size),
            'ids_eventos_na_janela': tuple(sorted(ids[distancias <= largura])),
            'ids_eventos_sobrepostos': tuple(sorted(ids[sobrepostos])),
        })
    return pd.DataFrame(contagens).set_index('centro')


def resumir_suporte(comparacoes, controles):
    completas = comparacoes.loc[comparacoes.comparacao_completa]
    pareados = controles.loc[controles.comparacao_completa]
    teste = pareados.loc[pareados.par_contido_teste]
    centros = pd.DatetimeIndex(controles.data_controle.unique()).to_numpy(dtype='datetime64[D]')
    distancias = np.abs((centros[:, None] - centros[None, :]).astype(int))
    largura = comparacoes.janela_dias.iloc[0]
    pares = len(centros) * (len(centros) - 1) // 2
    resumo = {
        'comparacoes_completas': len(completas),
        'comparacoes_completas_contidas_teste': int(completas.janela_evento_contida_teste.sum()),
        'linhas_controle_originais': len(controles),
        'candidatos_controle_distintos': len(controles.drop_duplicates(CHAVE_CANDIDATO)),
        'datas_controle_distintas': controles.data_controle.nunique(),
        'vinculos_de_controle_alem_da_primeira_ocorrencia_da_data': len(controles) - len(centros),
        'pares_de_datas_controle_distintas': pares,
        'pares_de_datas_controle_distintas_com_janelas_sobrepostas': int(
            np.count_nonzero(np.triu(distancias <= 2 * largura, k=1))
        ),
        'linhas_controle_sem_evento_na_janela': int(controles.controle_sem_evento_na_janela.sum()),
        'linhas_controle_com_eventos_sobrepostos': int((~controles.controle_estrito).sum()),
        'linhas_controle_com_comparacao_completa': len(pareados),
        'comparacoes_completas_com_controle_original': len(pareados.drop_duplicates(CHAVE_COMPARACAO)),
        'linhas_controle_pareadas_teste': len(teste),
        'datas_controle_pareadas_teste_distintas': teste.data_controle.nunique(),
        'comparacoes_completas_com_controle_original_teste': len(teste.drop_duplicates(CHAVE_COMPARACAO)),
    }
    for criterio, coluna in [('estritas', 'controle_estrito'), ('mesma_carga', 'controle_mesma_carga')]:
        elegiveis = controles.loc[controles[coluna]]
        elegiveis_completos = elegiveis.loc[elegiveis.comparacao_completa]
        elegiveis_teste = elegiveis_completos.loc[elegiveis_completos.par_contido_teste]
        resumo.update({
            f'linhas_controle_{criterio}': len(elegiveis),
            f'candidatos_controle_{criterio}_distintos': len(elegiveis.drop_duplicates(CHAVE_CANDIDATO)),
            f'datas_controle_{criterio}_distintas': elegiveis.data_controle.nunique(),
            f'linhas_controle_{criterio}_com_comparacao_completa': len(elegiveis_completos),
            f'comparacoes_completas_com_controle_{criterio}': len(elegiveis_completos.drop_duplicates(CHAVE_COMPARACAO)),
            f'linhas_controle_{criterio}_pareadas_teste': len(elegiveis_teste),
            f'datas_controle_{criterio}_pareadas_teste_distintas': elegiveis_teste.data_controle.nunique(),
            f'comparacoes_completas_com_controle_{criterio}_teste': len(elegiveis_teste.drop_duplicates(CHAVE_COMPARACAO)),
        })
    return resumo


def detalhar_controles(controles, comparacoes, eventos, contagens, largura, inicio, fim):
    cols = CHAVE_COMPARACAO + ['comparacao_completa', 'janela_evento_contida_teste']
    detalhes = controles.merge(comparacoes[cols], on=CHAVE_COMPARACAO, validate='many_to_one')
    atributos = ['data_evento', 'n_eventos_concorrentes_sobrepostos_evento']
    detalhes = detalhes.join(eventos[atributos], on='evento_id', validate='many_to_one')
    distancia = (detalhes.data_controle - detalhes.data_evento).dt.days.abs()
    if distancia.le(2 * largura).any():
        raise ValueError('Um controle original se sobrepõe à janela do próprio evento.')

    detalhes['n_eventos_concorrentes_na_janela_controle'] = detalhes.data_controle.map(contagens.n_eventos_na_janela)
    detalhes['n_eventos_concorrentes_sobrepostos_controle'] = detalhes.data_controle.map(contagens.n_eventos_sobrepostos)
    detalhes['n_datas_concorrentes_sobrepostas_controle'] = detalhes.data_controle.map(contagens.n_datas_sobrepostas)
    detalhes['ids_eventos_sobrepostos_controle'] = detalhes.data_controle.map(
        contagens.ids_eventos_sobrepostos.map('|'.join)
    )
    detalhes['controle_sem_evento_na_janela'] = detalhes.n_eventos_concorrentes_na_janela_controle.eq(0)
    detalhes['controle_estrito'] = detalhes.n_eventos_concorrentes_sobrepostos_controle.eq(0)
    detalhes['controle_mesma_carga'] = detalhes.n_eventos_concorrentes_sobrepostos_controle.eq(
        detalhes.n_eventos_concorrentes_sobrepostos_evento
    )
    detalhes['janela_controle_contida_teste'] = janela_contida(detalhes.data_controle, largura, inicio, fim)
    detalhes['par_contido_teste'] = detalhes.janela_evento_contida_teste & detalhes.janela_controle_contida_teste

    por_data = detalhes.groupby('data_controle', sort=False)
    detalhes['usos_data_controle'] = por_data.evento_id.transform('size')
    detalhes['eventos_por_data_controle'] = por_data.evento_id.transform('nunique')
    detalhes['usos_candidato_controle'] = detalhes.groupby(CHAVE_CANDIDATO, sort=False).evento_id.transform('size')
    return detalhes


def diagnosticar_controles(
    comparacoes: pd.DataFrame,
    controles: pd.DataFrame,
    eventos: pd.DataFrame,
    *,
    inicio_teste: str = '2024-02-01',
    fim_teste: str = '2024-02-29',
) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    """Retorna resumo por janela, placebos anotados e resumo por evento/janela.

    O critério estrito rejeita a interseção entre [c−w, c+w] e [d−w, d+w],
    inclusive quando se tocam. A carga é a quantidade de outros IDs do catálogo
    com janela sobreposta. Controles de mesma carga são uma comparação descritiva.
    Candidatos representam região, escopo, centro de controle e largura. As linhas
    registram vínculos entre candidatos e eventos e podem reutilizar o candidato.
    """
    comparacoes = comparacoes[CHAVE_COMPARACAO + ['data_evento', 'status']].copy()
    controles = controles.copy()
    if controles.empty and not set(CHAVE_CONTROLE).issubset(controles):
        controles = controles.reindex(columns=list(dict.fromkeys([*controles, *CHAVE_CONTROLE])))
    catalogo = eventos[['evento_id', 'data_referencia']].rename(columns={'data_referencia': 'data_evento'}).copy()
    catalogo['data_evento'] = datas_utc(catalogo.data_evento)
    comparacoes['data_evento'] = datas_utc(comparacoes.data_evento)
    controles['data_controle'] = datas_utc(controles.data_controle)
    inicio, fim = datas_utc(pd.Series([inicio_teste, fim_teste]))
    if pd.isna(inicio) or pd.isna(fim) or inicio > fim:
        raise ValueError('Intervalo de teste inválido.')
    for tabela in (comparacoes, controles):
        larguras = pd.to_numeric(tabela.janela_dias, errors='raise')
        if (larguras.isna() | (larguras < 1) | (larguras % 1 != 0)).any():
            raise ValueError('As larguras das janelas devem ser inteiras e positivas.')
        tabela['janela_dias'] = larguras.astype(int)
    validar_chave(catalogo, ['evento_id'], 'Catálogo de eventos')
    validar_chave(comparacoes, CHAVE_COMPARACAO, 'Comparações')
    validar_chave(controles, CHAVE_CONTROLE, 'Controles')
    datas_catalogo = comparacoes.evento_id.map(catalogo.set_index('evento_id').data_evento)
    if catalogo.data_evento.isna().any() or comparacoes.data_evento.ne(datas_catalogo).any():
        raise ValueError('Data de referência ausente no catálogo ou divergente da comparação.')
    if not pd.MultiIndex.from_frame(controles[CHAVE_COMPARACAO]).isin(
        pd.MultiIndex.from_frame(comparacoes[CHAVE_COMPARACAO])
    ).all():
        raise ValueError('Há controle sem combinação de comparação correspondente.')

    resumos, listas_controles, listas_eventos = [], [], []
    for largura, grupo in comparacoes.groupby('janela_dias', sort=True):
        grupo = grupo.assign(
            comparacao_completa=grupo.status.eq('completo'),
            janela_evento_contida_teste=janela_contida(grupo.data_evento, largura, inicio, fim),
        )
        candidatos = controles.loc[controles.janela_dias.eq(largura)]
        centros = pd.concat([catalogo.data_evento, candidatos.data_controle], ignore_index=True)
        contagens = contagens_por_centro(centros, catalogo, largura)
        eventos_janela = catalogo.join(contagens, on='data_evento', validate='many_to_one')
        eventos_janela['bloco_eventos'] = blocos_de_eventos(eventos_janela, largura)
        eventos_janela['n_eventos_concorrentes_sobrepostos_evento'] = eventos_janela.pop('n_eventos_sobrepostos') - 1
        eventos_janela['n_eventos_concorrentes_na_janela_evento'] = eventos_janela.pop('n_eventos_na_janela') - 1
        for origem in ('ids_eventos_sobrepostos', 'ids_eventos_na_janela'):
            ids_vizinhos = eventos_janela.pop(origem)
            eventos_janela[f'{origem}_concorrentes_evento'] = [
                '|'.join(identificador for identificador in vizinhos if identificador != focal)
                for focal, vizinhos in zip(eventos_janela.evento_id, ids_vizinhos, strict=True)
            ]
        eventos_janela = eventos_janela.rename(columns={
            'n_eventos_centro': 'n_eventos_na_mesma_data',
            'n_datas_sobrepostas': 'n_datas_sobrepostas_evento_incluindo_ancora',
        }).set_index('evento_id')
        detalhes = detalhar_controles(candidatos, grupo, eventos_janela, contagens, largura, inicio, fim)
        listas_controles.append(detalhes)

        completas = grupo.loc[grupo.comparacao_completa]
        completos_distintos = completas[['evento_id', 'data_evento']].drop_duplicates()
        resumo = {
            'janela_dias': largura,
            'eventos_com_comparacao_completa': len(completos_distintos),
            'datas_evento_com_comparacao_completa_distintas': completos_distintos.data_evento.nunique(),
            'eventos_com_comparacao_completa_contida_teste': completas.loc[completas.janela_evento_contida_teste, 'evento_id'].nunique(),
            'blocos_eventos_catalogo': eventos_janela.bloco_eventos.nunique(),
            'blocos_eventos_com_comparacao_completa': blocos_de_eventos(completos_distintos, largura).nunique(),
            'datas_ancora_compartilhadas_catalogo': eventos_janela.loc[eventos_janela.n_eventos_na_mesma_data.gt(1), 'data_evento'].nunique(),
            'datas_controle_reutilizadas': detalhes.loc[detalhes.usos_data_controle.gt(1), 'data_controle'].nunique(),
            'datas_controle_compartilhadas_entre_eventos': detalhes.loc[detalhes.eventos_por_data_controle.gt(1), 'data_controle'].nunique(),
            'candidatos_controle_reutilizados': len(detalhes.loc[detalhes.usos_candidato_controle.gt(1)].drop_duplicates(CHAVE_CANDIDATO)),
            'max_usos_por_data_controle': int(detalhes.usos_data_controle.max()) if len(detalhes) else 0,
        }
        resumo.update(resumir_suporte(grupo, detalhes))
        resumos.append(resumo)

        por_evento = {evento_id: subconjunto for evento_id, subconjunto in detalhes.groupby('evento_id', sort=False)}
        for evento_id, comparacoes_evento in grupo.groupby('evento_id', sort=False):
            controles_evento = por_evento.get(evento_id, detalhes.iloc[:0])
            listas_eventos.append({
                'evento_id': evento_id,
                'janela_dias': largura,
                **eventos_janela.loc[evento_id].to_dict(),
                'janela_evento_contida_teste': bool(comparacoes_evento.janela_evento_contida_teste.iloc[0]),
                **resumir_suporte(comparacoes_evento, controles_evento),
            })

    return (
        pd.DataFrame(resumos),
        pd.concat(listas_controles, ignore_index=True) if listas_controles else controles,
        pd.DataFrame(listas_eventos),
    )
