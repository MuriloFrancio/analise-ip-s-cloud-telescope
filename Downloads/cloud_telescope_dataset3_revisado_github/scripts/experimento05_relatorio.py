"""Relatório e gráficos do Experimento 5."""

import json
from pathlib import Path

import matplotlib

matplotlib.use('Agg')
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

ORDEM = ['Mediana', 'M0', 'M1', 'M2', 'M3']
CORES = ['#88949e', '#45758c', '#2c5068', '#bd8d49', '#a65340']
NOMES_CONTRASTES = {
    'eventos_com_if': 'Dataset B com IF (erro de M1 − M3)',
    'eventos_sem_if': 'Dataset B sem IF (erro de M0 − M2)',
    'if_sem_eventos': 'IF sem Dataset B (erro de M0 − M1)',
    'if_com_eventos': 'IF com Dataset B (erro de M2 − M3)',
}
MINIMO_INTERESSE_RELATIVO = 1.0
BLOCO_PRINCIPAL_DIAS = 7


def num(valor, casas=0):
    if pd.isna(valor):
        return '—'
    return f'{valor:,.{casas}f}'.replace(',', '_').replace('.', ',').replace('_', '.')


def linha(*valores):
    return '| ' + ' | '.join(str(x) for x in valores) + ' |'


def intervalo(row, escala='log', casas=5):
    inferior, superior = (getattr(row, f'ic95_{escala}_{lado}') for lado in ('inf', 'sup'))
    if pd.isna(inferior) or pd.isna(superior):
        return '—'
    return f'[{num(inferior, casas)} a {num(superior, casas)}]'


def decidir(ablacoes):
    principal = ablacoes.loc[
        ablacoes.periodo.eq('fevereiro') & ablacoes.contraste.eq('eventos_com_if')
        & ablacoes.comprimento_bloco_dias.eq(BLOCO_PRINCIPAL_DIAS)
    ].copy()
    quadro = principal.set_index('cenario').reindex(['expansivo', 'janela_56d'])
    suporte = (
        quadro.ic95_log_inf.notna() & quadro.ic95_log_sup.notna()
        & quadro.n_blocos_disjuntos.ge(4)
    ).all()
    margem = quadro.mae_referencia_log * MINIMO_INTERESSE_RELATIVO / 100
    if suporte and quadro.ic95_log_inf.gt(margem).all():
        situacao = 'positivo'
        motivo = 'O limite inferior sustenta ganho acima de 1% nos dois históricos.'
    elif suporte and quadro.ic95_log_sup.lt(-margem).all():
        situacao = 'negativo'
        motivo = 'O limite superior indica piora acima de 1% nos dois históricos.'
    elif suporte and (quadro.ic95_log_inf.ge(-margem) & quadro.ic95_log_sup.le(margem)).all():
        situacao = 'sem ganho prático'
        motivo = 'Os dois intervalos ficam dentro da margem operacional de ±1%.'
    else:
        situacao = 'inconclusivo'
        motivo = 'Os intervalos e a sensibilidade ao histórico deixam em aberto um ganho preditivo estável.'
    principal = principal.loc[principal.cenario.eq('expansivo')]
    return {
        'situacao': situacao, 'motivo': motivo, 'escopo': 'avaliação histórica de fevereiro',
        'contraste': 'MAE_log(M1) - MAE_log(M3)',
        'comprimento_bloco_principal_dias': BLOCO_PRINCIPAL_DIAS,
        'margem_operacional_pct': MINIMO_INTERESSE_RELATIVO,
        'resultado_expansivo': json_linhas(principal),
    }


def json_linhas(tabela):
    return json.loads(tabela.to_json(orient='records', double_precision=15, date_format='iso'))


def gerar_graficos(saida, base, tabelas):
    pasta = saida/'graficos'
    pasta.mkdir(exist_ok=True)

    def salvar(fig, nome):
        fig.tight_layout()
        fig.savefig(pasta/f'{nome}.png', dpi=150, bbox_inches='tight')
        plt.close(fig)

    metricas = tabelas['comparacao_modelos']
    principal = metricas.loc[(metricas.cenario == 'expansivo') & (metricas.periodo == 'fevereiro')]
    principal = principal.set_index('modelo').reindex(ORDEM)
    fig, eixos = plt.subplots(1, 2, figsize=(10, 3.9))
    for ax, campo, titulo in [
        (eixos[0], 'mae_log', 'MAE em log(1 + taxa)'),
        (eixos[1], 'mae_taxa', 'MAE em pacotes por sensor'),
    ]:
        ax.bar(principal.index, principal[campo], color=CORES)
        ax.set(ylabel=titulo, title='Treino expansivo · fevereiro')
        ax.grid(axis='y', alpha=.2)
    salvar(fig, 'erro_por_modelo')

    prev = tabelas['previsoes_fora_amostra']
    prev = prev.loc[(prev.cenario == 'expansivo') & prev.taxa_observada.notna()
                    & prev.modelo.isin(['M1', 'M3'])]
    observado = prev.loc[prev.modelo.eq('M1')].groupby('data_alvo').taxa_observada.median()
    fig, ax = plt.subplots(figsize=(11, 4))
    for modelo, grupo in prev.groupby('modelo'):
        estimado = grupo.groupby('data_alvo').previsao_taxa.median()
        ax.plot(estimado.index, estimado, color=CORES[ORDEM.index(modelo)],
                linewidth=1.2, label=modelo)
    ax.plot(observado.index, observado, color='#3a3a3a', linewidth=.9, alpha=.7, label='Observado')
    ax.axvline(pd.Timestamp('2024-02-01'), color='0.5', linewidth=.7, linestyle='--')
    ax.set(title='Previsão diária e observação na coorte comum',
           ylabel='Mediana regional (pacotes por sensor)', xlabel='Data alvo UTC')
    ax.legend(frameon=False, ncols=3)
    salvar(fig, 'previsao_observado')

    ab = tabelas['ablacoes']
    ab = ab.loc[(ab.cenario == 'expansivo') & (ab.periodo == 'fevereiro')
                & ab.comprimento_bloco_dias.eq(BLOCO_PRINCIPAL_DIAS)].set_index('contraste')
    ab = ab.reindex(NOMES_CONTRASTES)
    fig, ax = plt.subplots(figsize=(10, 4))
    posicoes = np.arange(len(ab))
    ax.scatter(ab.delta_mae_log, posicoes, color='#2c5068', zorder=3)
    ax.hlines(posicoes, ab.ic95_log_inf, ab.ic95_log_sup, color='#2c5068', linewidth=1.3)
    ax.axvline(0, color='0.45', linewidth=.8)
    ax.set(
        yticks=posicoes, yticklabels=list(NOMES_CONTRASTES.values()),
        xlabel='Redução de MAE log (positivo favorece o acréscimo)',
        title='Contribuição dos atributos · fevereiro, treino expansivo',
    )
    ax.invert_yaxis()
    ax.grid(axis='x', alpha=.2)
    salvar(fig, 'contribuicao_atributos')

    dados = base.loc[base.data_alvo.le(pd.Timestamp('2023-11-15'))]
    fig, eixos = plt.subplots(1, 2, figsize=(10, 3.8))
    for ax, campo, eixo in [
        (eixos[0], 'taxa_observada', 'Pacotes por sensor identificado'),
        (eixos[1], 'alvo_log', 'log(1 + pacotes por sensor)'),
    ]:
        ax.hist(dados[campo].dropna(), bins=35, color='#45758c', edgecolor='white')
        ax.set(xlabel=eixo, ylabel='Região-dias', title='Distribuição até 15/11/2023')
    salvar(fig, 'distribuicao_alvo')


def escrever_relatorio(saida: Path, resumo, tabelas):
    metricas = tabelas['comparacao_modelos']
    ab = tabelas['ablacoes']
    decisao = decidir(ab)
    entradas = tabelas['distribuicao_atributos']
    taxas = entradas.loc[entradas.amostra.eq('taxa_inicial_observada')].set_index('atributo')
    categoria = tabelas['ganho_por_categoria']
    prev = tabelas['previsoes_fora_amostra']
    fevereiro = prev.loc[
        (prev.cenario == 'expansivo') & (prev.periodo == 'fevereiro') & (prev.modelo == 'M0')
        & prev.alvo_log.notna()
    ]
    ids_fevereiro = {
        identificador for lista in fevereiro.ids_eventos_ativos.unique()
        for identificador in lista.split('|') if identificador
    }
    painel = resumo['painel']
    contexto = resumo['publicacoes_dataset_b']
    meta_if = resumo['atributos_de_trafego_e_if']['if']
    acf = tabelas['autocorrelacao_alvo']
    texto = [
        '# Experimento 5 — contribuição preditiva do Dataset B',
        '',
        f'**Resultado histórico {decisao["situacao"]}.** {decisao["motivo"]} '
        'A associação retrospectiva é o objetivo científico principal. Este experimento mede o uso incremental do catálogo para prever a taxa regional de tráfego.',
        '',
        '## Alvo, distribuição e cobertura',
        '',
        'A unidade é região AWS de destino × dia UTC. Seja $R_{r,t}=Y_{r,t}/S_{r,t}$, com $Y$ pacotes e $S$ sensores identificados. '
        'O alvo é $z_{r,t}=\\log(1+R_{r,t})$. A decisão ocorre ao fechar $t-1$ UTC. A exposição realmente observada no dia alvo entra na construção do desfecho. '
        'As previsões em taxa usam $\\operatorname{expm1}(\\max(0,\\hat z))$. O denominador é um proxy e depende de sensores com pacotes classificados.',
        '',
        f'O painel tem {painel["regioes"]} regiões, {painel["dias"]} dias, {num(painel["regiao_dias_com_alvo"])} de '
        f'{num(painel["regiao_dias"])} região-dias com alvo e {num(painel["regiao_dias_com_atributos_comuns"])} região-dias com os atributos comuns.',
        '',
        'A decisão de usar log foi motivada pela distribuição até 15/11/2023. O log comprime a cauda direita e dá mais peso relativo aos erros no tráfego típico. '
        'A escala original é relatada para revelar sensibilidade aos dias de maior volume.',
        '',
        '| Escala até 15/11/2023 | n observado | Mediana | P99 | Assimetria |',
        '| --- | ---: | ---: | ---: | ---: |',
    ]
    for nome, rotulo in [('taxa_observada', 'Pacotes por sensor'), ('alvo_log', 'log(1 + taxa)')]:
        qt = taxas.loc[nome]
        texto.append(linha(rotulo, num(qt.n_valores), num(qt.mediana, 3), num(qt.p99, 3),
                           num(qt.assimetria_fisher, 3)))
    texto += [
        '',
        'O painel foi mantido em dias consecutivos. Lacunas ficam ausentes e a autocorrelação usa apenas pares observados na respectiva defasagem.',
        '',
        '| Defasagem (dias) | Correlação mediana inicial | Correlação mediana no painel completo |',
        '| ---: | ---: | ---: |',
    ]
    for lag in (1, 3, 7, 14):
        resumo_acf = acf.loc[acf.defasagem_dias.eq(lag)].groupby('amostra').correlacao.median()
        texto.append(linha(lag, num(resumo_acf['inicial'], 3), num(resumo_acf['painel_completo'], 3)))
    texto += [
        '',
        '[Distribuições de alvo e atributos](distribuicao_atributos.csv) · [Autocorrelação](autocorrelacao_alvo.csv) · [Histograma do alvo](graficos/distribuicao_alvo.png)',
        '',
        '## Comparação e cortes temporais',
        '',
        '| Modelo | Atributos |',
        '| --- | --- |',
        '| M0 | Região, dia da semana e histórico de taxas regionais |',
        '| M1 | M0 + escore de Isolation Forest da véspera |',
        '| M2 | M0 + contagem de publicações disponíveis do Dataset B |',
        '| M3 | M0 + escore IF + contagem do Dataset B |',
        '| Mediana | Mediana móvel dos últimos sete dias, com no mínimo cinco taxas observadas |',
        '',
        'O histórico usa taxas em $t-1$ e $t-7$, medianas em 7 e 15 dias, a variação em log da véspera e seu desvio robusto. '
        'A codificação senoidal e cossenoidal representa o ciclo semanal. O dia da semana do alvo é conhecido na origem. '
        'Os modelos usam regressão ridge, minimizando $\\sum_i(z_i-X_i\\beta)^2+n\\lambda\\|\\beta\\|_2^2$ com intercepto. '
        'A padronização numérica, a codificação regional e os coeficientes são ajustados dentro do treino. '
        'Cada ajuste testa $\\lambda$ em 0,001, 0,01 e 0,1 com validação interna nas últimas sete datas elegíveis do treino. '
        'A escolha pelo MAE logarítmico de M0 é compartilhada entre M0 a M3 para isolar o acréscimo dos atributos. '
        'Em fevereiro, a penalidade fica congelada na escolha anterior a 01/02/2024. [Regressão ridge](https://scikit-learn.org/stable/modules/generated/sklearn.linear_model.Ridge.html)',
        '',
        f'O escore IF é o oposto de `score_samples`. A floresta regional compartilhada usa {meta_if["arvores"]} árvores, semente fixa '
        f'e histórico de no mínimo {meta_if["min_dias_elegiveis_treino"]} datas elegíveis. Cada ajuste ocorre antes do primeiro dia da semana que ele pontua. '
        f'Foram registrados {len(meta_if["treinos"])} reajustes. Os escores históricos exportados do Experimento 1 incluem pontuações dentro do próprio treino e serviram à inspeção de cobertura. '
        'O IF aqui é uma transformação adicional do histórico de taxas. Seus resultados usam a mesma unidade e calendário das quatro referências. [Isolation Forest](https://scikit-learn.org/stable/modules/generated/sklearn.ensemble.IsolationForest.html)',
        '',
        f'O catálogo tem {contexto["total_eventos_catalogo"]} registros e {contexto["eventos_elegiveis"]} atendem ao corte documental primário. '
        'A primeira data de uso é o dia UTC seguinte à mais tardia entre a data pública declarada e a menor data registrada entre as confirmações primárias vinculadas. '
        'Há duas contagens, por idades de 0 a 2 e de 3 a 6 dias desde a primeira data de uso. Categorias, indicadores e chaves individuais servem à auditoria. '
        'O mesmo calendário de publicações vale para todas as regiões. O catálogo foi montado retrospectivamente, e datas sem horário, revisões de fontes e seleção de eventos limitam a interpretação prospectiva.',
        '',
        f'Em fevereiro, {fevereiro.loc[fevereiro.dia_com_contexto_eventos, "data_alvo"].nunique()} de {fevereiro.data_alvo.nunique()} '
        f'datas avaliadas têm publicações nos últimos sete dias segundo essa regra, oriundas de {len(ids_fevereiro)} eventos distintos. '
        'A informação testada no período vem da variação das duas contagens.',
        '',
        'A checagem documental amostral distinguiu a data de um incidente, de 21/02, da data do registro público, de 22/02. '
        'Também confirmou que a fonte governamental vinculada de 09/02 se refere a uma divulgação de fabricante de 08/02. '
        'O critério usa a data do documento vinculado para fixar um corte conservador. [Registro da SEC](https://www.sec.gov/Archives/edgar/data/731766/000073176624000045/0000731766-24-000045-index.htm) · [Aviso do Centro Canadense de Segurança Cibernética](https://www.cyber.gc.ca/en/alerts-advisories/fortinet-security-advisory-av24-074)',
        '',
        'A avaliação progride em blocos semanais de datas inteiras, com mínimo de 21 datas de treino. O ajuste supervisionado usa todos os dias anteriores elegíveis '
        'no cenário expansivo e os últimos 56 dias de calendário no cenário de sensibilidade. Os dois cenários usam o mesmo calendário de avaliação. '
        'O ajuste ridge fica fixo dentro de cada bloco, e os atributos são atualizados diariamente. Reajustes do IF só incorporam datas já observadas, inclusive dentro de um bloco de avaliação. '
        'As previsões usam atributos disponíveis na origem e as métricas exigem o alvo observado.',
        '',
        '| Cenário | Período | Datas avaliadas | Região-dias avaliados | Primeira data | Última data |',
        '| --- | --- | ---: | ---: | --- | --- |',
    ]
    for row in resumo['cobertura']:
        texto.append(linha(row['cenario'], row['periodo'], row['datas_avaliadas'], num(row['avaliada']),
                           row['primeira_data_avaliada'] or '—', row['ultima_data_avaliada'] or '—'))
    texto += [
        '',
        '[Auditoria de cortes](auditoria_vazamento_temporal.csv) · [Ajustes por bloco](ajustes_por_bloco.csv) · [Disponibilidade das fontes](disponibilidade_eventos.csv)',
        '',
        '## Erro fora da amostra e contribuição incremental',
        '',
        'Em cada data, o MAE é a média de $|z_{r,t}-\\hat z_{r,t}|$ nas regiões elegíveis. A média dos MAEs diários dá peso igual a cada data. '
        'O MAE na escala de taxa aplica a mesma fórmula a $R$ e $\\hat R$. O ganho percentual é 100 vezes a diferença pareada de MAE dividida pelo MAE de referência. '
        'A perda absoluta ao prever a variação a partir de $t-1$ coincide com a perda absoluta da taxa na mesma escala, pois subtrai-se a mesma taxa de origem nas duas parcelas.',
        '',
        '| Período | Cenário | Modelo | MAE log | MAE em pacotes/sensor | Redução de MAE log vs M0 |',
        '| --- | --- | --- | ---: | ---: | ---: |',
    ]
    for row in metricas.loc[metricas.periodo.ne('geral')].itertuples(index=False):
        texto.append(linha(row.periodo, row.cenario, row.modelo, num(row.mae_log, 5), num(row.mae_taxa, 1),
                           f'{num(row.ganho_relativo_vs_m0_log_pct, 2)}%'))
    texto += [
        '',
        'O contraste principal é $\\Delta=\\operatorname{MAE}_{log}(M1)-\\operatorname{MAE}_{log}(M3)$ em fevereiro. '
        'Ganho positivo significa menor erro com o Dataset B. As outras três ablações mostram o efeito marginal de cada acréscimo na presença e na ausência do outro. '
        'Os intervalos de 95% reamostram a diferença média diária pareada com blocos móveis de 3, 7 e 14 dias dentro de trechos contíguos do mesmo período. '
        'As regiões de uma data entram juntas. O bootstrap é não circular e os percentis são centrados pela média esperada da reamostragem, corrigindo o peso desigual das bordas. '
        'Os intervalos são exploratórios e condicionais aos ajustes já executados. [Origens cronológicas de previsão](https://www.sciencedirect.com/science/article/pii/S0169207000000650) · [Bootstrap em blocos](https://doi.org/10.1214/aos/1176347265)',
        '',
        '| Cenário em fevereiro | Acréscimo | Δ MAE log | Redução log | Δ MAE taxa | IC 95% log, bloco de 7 dias |',
        '| --- | --- | ---: | ---: | ---: | --- |',
    ]
    recorte = ab.loc[ab.periodo.eq('fevereiro') & ab.comprimento_bloco_dias.eq(BLOCO_PRINCIPAL_DIAS)]
    for row in recorte.itertuples(index=False):
        texto.append(linha(row.cenario, NOMES_CONTRASTES[row.contraste], num(row.delta_mae_log, 5),
                           f'{num(row.delta_relativo_log_pct, 2)}%', num(row.delta_mae_taxa, 1), intervalo(row)))
    texto += [
        '',
        '| Cenário em fevereiro | Bloco (dias) | Blocos disjuntos possíveis | IC 95% log de M1 − M3 | IC 95% taxa de M1 − M3 |',
        '| --- | ---: | ---: | --- | --- |',
    ]
    for row in ab.loc[ab.periodo.eq('fevereiro') & ab.contraste.eq('eventos_com_if')].itertuples(index=False):
        texto.append(linha(row.cenario, row.comprimento_bloco_dias, row.n_blocos_disjuntos,
                           intervalo(row), intervalo(row, 'taxa', 1)))
    texto += [
        '',
        f'A regra de leitura exigiu concordância entre cenários e margem operacional de {MINIMO_INTERESSE_RELATIVO:g}% do MAE log de M1 '
        'para classificar ganho ou piora, com pelo menos quatro blocos disjuntos possíveis de sete dias. '
        'A margem é um critério de leitura do experimento. A variação de comprimento de bloco mede sensibilidade da incerteza.',
        '',
        '[Comparação completa](comparacao_modelos.csv) · [Ablações e intervalos](ablacoes.csv) · [Erros](graficos/erro_por_modelo.png) · [Previsões](graficos/previsao_observado.png) · [Contribuição dos atributos](graficos/contribuicao_atributos.png)',
        '',
        '## Região, período e categoria',
        '',
    ]
    regioes = tabelas['ganho_por_regiao']
    blocos = tabelas['ganho_por_bloco']
    for cenario in resumo['dias_treino_por_cenario']:
        rr = regioes.loc[regioes.periodo.eq('fevereiro') & regioes.cenario.eq(cenario)]
        bb = blocos.loc[blocos.periodo.eq('fevereiro') & blocos.cenario.eq(cenario)]
        texto.append(
            f'- {cenario} em fevereiro registrou Δ MAE log positivo em {int(rr.delta_mae_log.gt(0).sum())} de {len(rr)} regiões '
            f'e em {int(bb.delta_mae_log.gt(0).sum())} de {len(bb)} blocos de avaliação.'
        )
    texto += [
        '',
        'Os estratos de categoria podem se sobrepor por data. São apresentados ganhos descritivos quando há pelo menos sete dias e, para uma categoria ativa, ao menos dois eventos distintos. '
        'Esse mínimo operacional ajuda a identificar estratos esparsos. As categorias não são atributos dos modelos.',
        '',
        '| Categoria em fevereiro, expansivo | Datas | Eventos distintos | Δ MAE log (M1 − M3) |',
        '| --- | ---: | ---: | ---: |',
    ]
    for row in categoria.loc[categoria.periodo.eq('fevereiro') & categoria.cenario.eq('expansivo')].itertuples(index=False):
        texto.append(linha(row.categoria, row.n_datas, num(row.n_eventos_liberados_distintos), num(row.delta_mae_log, 5)))
    texto += [
        '',
        '[Ganhos por região](ganho_por_regiao.csv) · [Ganhos por categoria](ganho_por_categoria.csv) · [Ganhos por bloco](ganho_por_bloco.csv)',
        '',
        '## Interpretação e reprodução',
        '',
        f'{decisao["motivo"]} O número de datas e de publicações, a dependência temporal, a exposição aproximada e a seleção retrospectiva do catálogo limitam a inferência. '
        'Fevereiro já foi inspecionado nas etapas anteriores e serve a uma avaliação histórica. '
        'Uma confirmação exige período adicional com coleta sistemática de disponibilidades e um protocolo congelado. Uma diferença preditiva não estabelece associação retrospectiva nem atribuição causal.',
        '',
        '```powershell',
        'python -B .\\scripts\\executar_experimento05.py',
        'python -B -m pytest -q -p no:cacheprovider',
        '```',
        '',
        'Para revisão independente, compartilhe este relatório, [resumo com assinaturas de insumos e código](resumo_experimento.json), '
        '[previsões fora da amostra](previsoes_fora_amostra.csv), [auditoria temporal](auditoria_vazamento_temporal.csv) e as tabelas de comparação e ablação.',
    ]
    (saida/'relatorio_experimento.md').write_text('\n'.join(texto) + '\n', encoding='utf-8')
    return decisao
