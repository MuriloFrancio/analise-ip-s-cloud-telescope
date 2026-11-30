"""Integra janelas históricas e estima efeitos temporais descritivos."""

import numpy as np
import pandas as pd

JANELAS = (3, 7, 14)
DIA = pd.Timedelta(days=1)
MIN_CONTROLES = 10
BLOCO_TEMPORAL = 3
MEDIDAS = {
    'taxa': 'log_taxa',
    'poisson': 'residuo_log_poisson',
    'nb': 'residuo_log_nb',
}
CHAVE_CASO = ['evento_id', 'data_ancora', 'escopo']


def criar_ancoras(eventos):
    datas = {
        'data_referencia': 'referencia', 'data_ocorrencia': 'ocorrencia',
        'data_divulgacao': 'divulgacao', 'data_disponibilidade_publica': 'publica_catalogo',
    }
    partes = [
        eventos[['evento_id', coluna]].rename(columns={coluna: 'data_ancora'}).assign(tipo_ancora=tipo)
        for coluna, tipo in datas.items() if coluna in eventos
    ]
    ancoras = pd.concat(partes, ignore_index=True).dropna(subset=['data_ancora'])
    ancoras = ancoras.groupby(['evento_id', 'data_ancora'], as_index=False).tipo_ancora.agg('|'.join)
    ancoras['ancora_referencia'] = ancoras.tipo_ancora.str.split('|').map(lambda tipos: 'referencia' in tipos)
    return ancoras


def enriquecer_diario(diario):
    diario = diario.sort_values(['escopo', 'regiao', 'data_utc']).copy()
    diario['taxa_por_sensor'] = diario.pacotes / diario.sensores.where(diario.sensores.gt(0))
    diario['log_taxa'] = np.log1p(diario.taxa_por_sensor)
    por_regiao = diario.groupby(['escopo', 'regiao'], sort=False).taxa_por_sensor
    for dias, minimo in ((7, 5), (15, 10)):
        diario[f'mediana_historica_taxa_{dias}d'] = por_regiao.transform(
            lambda s: s.shift(1).rolling(dias, min_periods=minimo).median()
        )
    valido_nb = diario.pacotes.notna() & diario.pi90_nb_lo.notna() & diario.pi90_nb_hi.notna()
    fora = diario.pacotes.lt(diario.pi90_nb_lo) | diario.pacotes.gt(diario.pi90_nb_hi)
    diario['anomalia_nb_nominal'] = fora.astype('boolean').where(valido_nb)
    return diario


def criar_matriz(eventos, mapeamento, diario):
    colunas = [c for c in eventos if c not in {'descricao', 'observacoes'}]
    chaves = criar_ancoras(eventos).merge(eventos[colunas], on='evento_id', validate='many_to_one')
    chaves = chaves.merge(mapeamento, on='evento_id', validate='many_to_many')
    regioes = pd.DataFrame({'regiao': sorted(diario.regiao.unique())})
    dias = pd.DataFrame({'dia_relativo': range(-max(JANELAS), max(JANELAS)+1)})
    matriz = chaves.merge(regioes, how='cross').merge(dias, how='cross')
    matriz['data_utc'] = matriz.data_ancora + pd.to_timedelta(matriz.dia_relativo, unit='D')
    matriz = matriz.merge(diario, on=['regiao', 'escopo', 'data_utc'], how='left', validate='many_to_one')
    matriz['dia_dentro_captura'] = matriz.data_utc.between(diario.data_utc.min(), diario.data_utc.max())
    matriz['dia_com_trafego_coberto'] = matriz.taxa_por_sensor.notna()
    matriz['hipotese_geografica_utilizada'] = False
    return matriz


def diferencial_quadro(valores, w):
    antes = valores.shift(1).rolling(w, min_periods=w).median()
    depois = valores.iloc[::-1].shift(1).rolling(w, min_periods=w).median().iloc[::-1]
    return antes, depois, depois - antes


def pares_sobrepostos(ancora, refs, evento_id, w):
    """Dias fechados. IDs co-datados contam como concorrentes distintos."""
    return refs.loc[
        refs.evento_id.ne(evento_id) & refs.data_referencia.sub(ancora).dt.days.abs().le(2*w),
        'evento_id',
    ].sort_values().to_list()


def controles_calendario(dias, ancora, w, refs, evento_id):
    concorrentes = pares_sobrepostos(ancora, refs, evento_id, w)
    centros = dias[(dias.dayofweek == ancora.dayofweek) & (abs((dias-ancora).days) > 2*w)]
    proprias = refs.loc[refs.evento_id.eq(evento_id), 'data_referencia']
    for referencia_propria in proprias:
        centros = centros[abs((centros-referencia_propria).days) > 2*w]
    referencias = refs.data_referencia.to_numpy(dtype='datetime64[D]')
    distancias = abs((centros.to_numpy(dtype='datetime64[D]')[:, None] - referencias).astype(int))
    n_sobrepostos = np.sum(distancias <= 2*w, axis=1)
    return pd.DataFrame({
        'data_utc': centros,
        'n_eventos_concorrentes': n_sobrepostos,
        'estrito': n_sobrepostos == 0,
        'mesma_carga': n_sobrepostos == len(concorrentes),
    }).set_index('data_utc'), concorrentes


def referencia_empirica(valores):
    validos = np.asarray(valores, dtype=float)
    validos = validos[np.isfinite(validos)]
    if len(validos) < MIN_CONTROLES:
        return len(validos), np.nan, np.nan, np.nan
    q10, mediana, q90 = np.quantile(validos, [.1, .5, .9])
    return len(validos), q10, mediana, q90


def intervalo_blocos(antes, depois, rng, n_boot=499):
    """Variação amostral condicional, reamostrando datas conjuntas nos dois lados."""
    w = antes.shape[0]
    if w // BLOCO_TEMPORAL < 2 or not antes.shape[1]:
        return np.nan, np.nan
    n_sorteios = (w+BLOCO_TEMPORAL-1)//BLOCO_TEMPORAL
    indices = []
    for _ in range(2):
        inicios = rng.integers(w-BLOCO_TEMPORAL+1, size=(n_boot, n_sorteios))
        bloco = inicios[..., None] + np.arange(BLOCO_TEMPORAL)
        indices.append(bloco.reshape(n_boot, -1)[:, :w])
    deltas = np.median(depois[indices[1]], axis=1) - np.median(antes[indices[0]], axis=1)
    return tuple(np.quantile(np.median(deltas, axis=1), [.025, .975]))


def resumo_regional_efeito(regioes, data, w, precomputado, posicoes, controles, series):
    dd = pd.DataFrame(index=regioes)
    for nome, (antes, depois, efeito) in precomputado.items():
        dd[f'antes_{nome}'] = antes.reindex([data]).iloc[0]
        dd[f'depois_{nome}'] = depois.reindex([data]).iloc[0]
        dd[f'efeito_{nome}'] = efeito.reindex([data]).iloc[0]
    for lado, dias in posicoes.items():
        dia_pre = series['log_taxa'].reindex(dias)
        dd[f'dias_observados_{lado}'] = dia_pre.count()
        dd[f'dias_nb_{lado}'] = series['residuo_log_nb'].reindex(dias).count()
        escore = series['escore_if'].reindex(dias)
        dd[f'dias_if_{lado}'] = escore.count()
        dd[f'mediana_if_{lado}'] = escore.median()
    depois = series['log_taxa'].reindex(posicoes['depois'])
    dd['mudanca_primeiro_dia_taxa'] = depois.iloc[0] - dd.antes_taxa
    dd['fracao_pos_acima_mediana_pre'] = depois.gt(dd.antes_taxa).sum() / w
    dd.loc[dd.efeito_taxa.isna(), 'fracao_pos_acima_mediana_pre'] = np.nan
    maior = series['residuo_log_nb'].reindex(posicoes['depois']).abs()
    dd['dia_rel_pico_abs_nb'] = (maior.fillna(-np.inf).idxmax() - data).dt.days.where(maior.notna().any())
    dd['pico_nb_abs'] = maior.max()
    for estrategia, indice in [
        ('calendario', controles.index),
        ('estrito', controles.index[controles.estrito]),
        ('mesma_carga', controles.index[controles.mesma_carga]),
    ]:
        v = precomputado['nb'][2].reindex(indice)
        n = v.count()
        dd[f'n_placebo_nb_{estrategia}'] = n
        if estrategia == 'calendario':
            for q, nome in ((.1, 'q10'), (.5, 'mediana'), (.9, 'q90')):
                dd[f'{nome}_placebo_nb'] = v.quantile(q).where(n.ge(MIN_CONTROLES))
    return dd.reset_index(names='regiao')


def resumo_if(posicoes, regioes, series):
    resposta = []
    for lado, dias in posicoes.items():
        escore = series['escore_if'].reindex(dias)
        iflag = series['anomalia_if'].reindex(dias).astype('boolean')
        nb = series['anomalia_nb_nominal'].reindex(dias).astype('boolean')
        tem_par = iflag.notna() & nb.notna()
        i, n = iflag.fillna(False), nb.fillna(False)
        resumo = {
            'dias_com_par_if_nb': tem_par.sum(),
            'dias_ambos': (tem_par & i & n).sum(),
            'dias_so_if': (tem_par & i & ~n).sum(),
            'dias_so_nb': (tem_par & ~i & n).sum(),
            'dias_nenhum': (tem_par & ~i & ~n).sum(),
            'dias_com_if': escore.count(),
            'mediana_if': escore.median(),
            'dias_nb_sem_if': (iflag.isna() & nb.notna()).sum(),
            'dias_if_sem_nb': (iflag.notna() & nb.isna()).sum(),
        }
        resposta.append(pd.DataFrame(resumo, index=regioes).reset_index(names='regiao').assign(lado=lado))
    return pd.concat(resposta, ignore_index=True)


def resumir_escopo(row, w, reg, precomputado, posicoes, controles, series, rng):
    resultado = {}
    placebo_linhas = []
    for nome, (antes, depois, efeitos) in precomputado.items():
        validos = reg.loc[reg[f'efeito_{nome}'].notna(), 'regiao']
        e = reg[f'efeito_{nome}'].dropna()
        resultado.update({
            f'n_regioes_{nome}': len(e),
            f'mediana_efeito_{nome}': e.median(),
            f'q25_efeito_{nome}': e.quantile(.25),
            f'q75_efeito_{nome}': e.quantile(.75),
            f'fracao_regioes_efeito_positivo_{nome}': e.gt(0).mean(),
        })
        if nome not in {'taxa', 'nb'}:
            continue
        antes_v = series[MEDIDAS[nome]].reindex(posicoes['antes'])[validos].to_numpy()
        depois_v = series[MEDIDAS[nome]].reindex(posicoes['depois'])[validos].to_numpy()
        li, ls = intervalo_blocos(antes_v, depois_v, rng)
        resultado[f'ic95_bloco_inf_{nome}'] = li
        resultado[f'ic95_bloco_sup_{nome}'] = ls
        v = efeitos.reindex(controles.index)[validos]
        placebo = v.median(axis=1).where(v.count(axis=1).eq(len(validos))) if len(validos) else v.median(axis=1)
        for estrategia, mascara in [
            ('calendario', np.ones(len(controles), dtype=bool)),
            ('mesma_carga', controles.mesma_carga),
            ('estrito', controles.estrito),
        ]:
            n, q10, med, q90 = referencia_empirica(placebo.loc[mascara])
            resultado[f'n_placebo_{nome}_{estrategia}'] = n
            if estrategia == 'calendario':
                resultado[f'q10_placebo_{nome}'] = q10
                resultado[f'q90_placebo_{nome}'] = q90
                resultado[f'mediana_placebo_{nome}'] = med
        if len(controles):
            placebo_linhas.append(controles.assign(
                evento_id=row.evento_id, data_ancora=row.data_ancora, escopo=row.escopo,
                janela_dias=w, medida=nome, efeito_placebo=placebo, n_regioes_coorte_fixa=len(validos),
            ).reset_index())
    resultado['mudanca_primeiro_dia_taxa_mediana'] = reg.mudanca_primeiro_dia_taxa.dropna().median()
    resultado['fracao_pos_acima_mediana_pre_mediana'] = reg.fracao_pos_acima_mediana_pre.dropna().median()
    return resultado, placebo_linhas


def candidatos_por_sensibilidade(efeitos):
    """Conserva todos os casos, com três estados exploratórios transparentes."""
    chaves = CHAVE_CASO + ['regiao']
    col = ['efeito_taxa', 'efeito_poisson', 'efeito_nb']
    pares = efeitos.pivot(index=chaves, columns='janela_dias', values=col)
    taxa = pares['efeito_taxa'].reindex(columns=list(JANELAS))
    estabilidade = np.sign(taxa).eq(np.sign(taxa[7]), axis=0).sum(axis=1).eq(len(JANELAS))
    estabilidade &= taxa.notna().all(axis=1) & taxa[7].ne(0)
    base = efeitos.loc[efeitos.janela_dias.eq(7)].copy().set_index(chaves)
    base['sinal_taxa_estavel_3_7_14'] = estabilidade
    for w in JANELAS:
        base[f'efeito_taxa_{w}d'] = taxa[w]
        base[f'efeito_nb_{w}d'] = pares['efeito_nb'].reindex(columns=list(JANELAS))[w]
    completo = base[col + ['q10_placebo_nb', 'q90_placebo_nb']].notna().all(axis=1)
    concorda = np.sign(base.efeito_nb).eq(np.sign(base.efeito_taxa)) & (
        np.sign(base.efeito_nb).eq(np.sign(base.efeito_poisson))
    ) & base.efeito_nb.ne(0)
    fora_mesma_direcao = (
        (base.efeito_nb.gt(0) & base.efeito_nb.gt(base.q90_placebo_nb))
        | (base.efeito_nb.lt(0) & base.efeito_nb.lt(base.q10_placebo_nb))
    )
    base['status_associacao'] = np.select(
        [
            completo & fora_mesma_direcao & concorda & base.sinal_taxa_estavel_3_7_14,
            completo & base.efeito_nb.between(base.q10_placebo_nb, base.q90_placebo_nb),
        ],
        ['favoravel_exploratoria', 'desfavoravel_pelo_criterio'],
        default='inconclusiva',
    )
    return base.reset_index()


def sensibilidade_coorte(efeitos):
    """Compara horizontes nas mesmas regiões com valores completos nos três."""
    linhas = []
    for chave, registros in efeitos.groupby(CHAVE_CASO, sort=True):
        item = dict(zip(CHAVE_CASO, chave, strict=True))
        item['ancora_referencia'] = bool(registros.ancora_referencia.iloc[0])
        for nome in MEDIDAS:
            pares = registros.pivot(index='regiao', columns='janela_dias', values=f'efeito_{nome}')
            comuns = pares.reindex(columns=list(JANELAS)).dropna()
            sinais = np.sign(comuns)
            estaveis = sinais.eq(sinais[7], axis=0).all(axis=1) & sinais[7].ne(0)
            item[f'n_regioes_comuns_{nome}'] = len(comuns)
            item[f'n_regioes_sinal_estavel_{nome}'] = int(estaveis.sum())
            for w in JANELAS:
                item[f'mediana_efeito_{nome}_{w}d'] = comuns[w].median()
        linhas.append(item)
    return pd.DataFrame(linhas)


def concordancia_dias_unicos(matriz):
    """Evita contar o mesmo sensor agregado dia e escopo a cada evento concorrente."""
    datas = matriz.loc[
        matriz.ancora_referencia & matriz.dia_relativo.between(1, 7),
        ['regiao', 'escopo', 'data_utc', 'anomalia_if', 'anomalia_nb_nominal'],
    ].drop_duplicates(['regiao', 'escopo', 'data_utc'])
    linhas = []
    for escopo, grupo in datas.groupby('escopo'):
        pares = grupo.dropna(subset=['anomalia_if', 'anomalia_nb_nominal'])
        i = pares.anomalia_if.astype(bool)
        n = pares.anomalia_nb_nominal.astype(bool)
        linhas.append({
            'escopo': escopo, 'regiao_dias_distintos_na_uniao': len(grupo), 'com_par_if_nb': len(pares),
            'dias_distintos_com_par': pares.data_utc.nunique(),
            'ambos': int((i & n).sum()), 'so_if': int((i & ~n).sum()),
            'so_nb': int((~i & n).sum()), 'nenhum': int((~i & ~n).sum()),
        })
    return pd.DataFrame(linhas)


def analisar_eventos(eventos, mapeamento, diario, *, semente=42):
    rng = np.random.default_rng(semente)
    referencias = eventos[['evento_id', 'data_referencia']].dropna()
    casos = criar_ancoras(eventos).merge(mapeamento, on='evento_id', validate='many_to_many')
    dias = pd.date_range(diario.data_utc.min(), diario.data_utc.max())
    regioes = pd.Index(sorted(diario.regiao.unique()), name='regiao')
    saidas, resumos, controles_todos, if_todos, tempo = [], [], [], [], []
    for escopo, painel in diario.groupby('escopo', sort=True):
        colunas = [*MEDIDAS.values(), 'escore_if', 'anomalia_if', 'anomalia_nb_nominal']
        series = {
            c: painel.pivot(index='data_utc', columns='regiao', values=c).reindex(index=dias, columns=regioes)
            for c in colunas
        }
        for nome in MEDIDAS.values():
            quadro = series[nome]
            for lag in (1, 3, 7, 14):
                anterior = quadro.shift(lag)
                correl = quadro.corrwith(anterior)
                for regiao in regioes:
                    tempo.append({
                        'escopo': escopo, 'regiao': regiao, 'serie': nome, 'lag_dias': lag,
                        'n_pares': int((quadro[regiao].notna() & anterior[regiao].notna()).sum()),
                        'correlacao': correl[regiao],
                    })
        for w in JANELAS:
            computadas = {nome: diferencial_quadro(series[coluna], w) for nome, coluna in MEDIDAS.items()}
            for row in casos.loc[casos.escopo.eq(escopo)].itertuples(index=False):
                data = row.data_ancora
                posicoes = {
                    'antes': pd.date_range(end=data-DIA, periods=w),
                    'depois': pd.date_range(start=data+DIA, periods=w),
                }
                controles, concorrentes = controles_calendario(dias, data, w, referencias, row.evento_id)
                comuns = {
                    'evento_id': row.evento_id, 'data_ancora': data,
                    'tipo_ancora': row.tipo_ancora, 'ancora_referencia': row.ancora_referencia,
                    'escopo': escopo, 'janela_dias': w, 'tipo_associacao': row.tipo_associacao,
                    'n_eventos_concorrentes': len(concorrentes),
                    'ids_eventos_concorrentes': '|'.join(concorrentes),
                }
                reg = resumo_regional_efeito(regioes, data, w, computadas, posicoes, controles, series)
                saidas.append(reg.assign(**comuns))
                resumo, placas = resumir_escopo(row, w, reg, computadas, posicoes, controles, series, rng)
                resumos.append({**comuns, **resumo, 'n_datas_controle_possiveis': len(controles)})
                controles_todos.extend(placas)
                if_todos.append(resumo_if(posicoes, regioes, series).assign(**comuns))
    efeitos = pd.concat(saidas, ignore_index=True)
    resumo = pd.DataFrame(resumos)
    candidatos = candidatos_por_sensibilidade(efeitos)
    return {
        'efeitos_por_evento_regiao': efeitos,
        'efeitos_temporais_por_evento': resumo,
        'candidatos_associacao': candidatos,
        'diagnostico_controles': pd.concat(controles_todos, ignore_index=True) if controles_todos else pd.DataFrame(),
        'comparacao_isolation_forest': pd.concat(if_todos, ignore_index=True),
        'autocorrelacao_residuos': pd.DataFrame(tempo),
        'sensibilidade_por_evento': sensibilidade_coorte(efeitos),
    }
