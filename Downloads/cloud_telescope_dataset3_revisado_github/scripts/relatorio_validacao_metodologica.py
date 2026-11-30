"""Gráficos e relatório do diagnóstico regional, produzidos a partir das tabelas."""

from pathlib import Path

import matplotlib

matplotlib.use('Agg')
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

CORES = {'taxa': '#1a6479', 'residuo': '#ae572c'}
JANELAS = (3, 7, 14)


def gerar_graficos(saida, cobertura, acf, eventos, efeitos, sazonais):
    pasta = saida / 'graficos'
    pasta.mkdir(exist_ok=True)

    def salvar(fig, nome):
        fig.savefig(pasta / f'{nome}.png', dpi=150, bbox_inches='tight')
        plt.close(fig)

    fig, ax = plt.subplots(figsize=(9, 8))
    por_regiao = cobertura.sort_values(['fracao_cobertura', 'regiao'], ascending=[False, False])
    ax.barh(por_regiao.regiao, 100 * por_regiao.fracao_cobertura, color=CORES['taxa'])
    ax.set(xlim=(0, 101), xlabel='Dias com sensor identificado (%)', title='Cobertura diária por região de destino')
    ax.grid(axis='x', alpha=.25)
    salvar(fig, 'cobertura')

    fig, ax = plt.subplots(figsize=(8, 4))
    for serie, rotulo, cor in [
        ('log_taxa', 'Log da taxa observada', CORES['taxa']),
        ('residuo_ingenuo_7d', 'Diferença em relação a sete dias antes', CORES['residuo']),
    ]:
        por_lag = acf.loc[acf.serie.eq(serie)].groupby('defasagem_dias').autocorrelacao
        quantis = por_lag.quantile([.25, .5, .75]).unstack()
        ax.plot(quantis.index, quantis[.5], marker='o', label=rotulo, color=cor)
        ax.fill_between(quantis.index, quantis[.25], quantis[.75], color=cor, alpha=.15)
    ax.axhline(0, color='0.5', linewidth=.8)
    ax.set(xlabel='Defasagem de calendário (dias UTC)', ylabel='Correlação de Pearson',
           title='Autocorrelação regional · mediana e intervalo interquartil')
    ax.legend(frameon=False)
    salvar(fig, 'autocorrelacao')

    datas = pd.DatetimeIndex(pd.to_datetime(eventos.data_referencia).drop_duplicates().sort_values())
    distancia = np.abs((datas.to_numpy()[:, None] - datas.to_numpy()[None, :]) / np.timedelta64(1, 'D'))
    fig, eixos = plt.subplots(1, 3, figsize=(13, 4.6), sharex=True, sharey=True)
    pos = np.unique(np.linspace(0, len(datas)-1, min(5, len(datas)), dtype=int))
    etiquetas = datas[pos].strftime('%d/%m')
    for ax, w in zip(eixos, JANELAS, strict=True):
        ax.imshow(distancia <= 2*w, cmap='Blues', vmin=0, vmax=1, interpolation='nearest')
        ax.set(title=f'±{w} dias', xlabel='Data do evento', xticks=pos, yticks=pos)
        ax.set_xticklabels(etiquetas, rotation=40, ha='right')
        ax.set_yticklabels(etiquetas)
    eixos[0].set_ylabel('Data do evento')
    fig.suptitle('Janelas de eventos com pelo menos um dia em comum (azul)')
    salvar(fig, 'sobreposicao')

    bruto = efeitos.groupby(['janela_dias', 'data_evento']).efeito_log.median()
    comuns = sazonais.loc[sazonais.efeito_log_sazonal.notna()]
    colunas = ['efeito_log_bruto_mesma_amostra', 'efeito_log_sazonal']
    por_data = comuns.groupby(['janela_dias', 'data_evento', 'regiao_aws'])[colunas].median()
    por_data = por_data.groupby(level=['janela_dias', 'data_evento']).median()
    fig, eixos = plt.subplots(1, 2, figsize=(11, 4), sharey=True)
    niveis = bruto.index.get_level_values('janela_dias')
    eixos[0].boxplot([bruto.loc[niveis == w].to_numpy() for w in JANELAS])
    eixos[0].set(title='Efeito bruto · todas as datas', ylabel='Mudança em log(1 + pacotes/sensor)')
    niveis_comuns = por_data.index.get_level_values('janela_dias')
    for i, coluna in enumerate(colunas):
        posicoes = np.arange(1, 4) + (-.16 if i == 0 else .16)
        cor = [CORES['taxa'], CORES['residuo']][i]
        caixas = eixos[1].boxplot(
            [por_data.loc[niveis_comuns == w, coluna].to_numpy() for w in JANELAS],
            positions=posicoes, widths=.25, patch_artist=True, manage_ticks=False,
            boxprops={'facecolor': cor, 'alpha': .65}, medianprops={'color': 'black'},
        )
        caixas['boxes'][0].set_label(('Bruto no subconjunto', 'Ajustado por dia da semana')[i])
    eixos[1].set_title('Comparação na amostra comum')
    eixos[1].legend(frameon=False, fontsize=8)
    for ax in eixos:
        ax.axhline(0, color='0.5', linewidth=.8)
        ax.set(xticks=range(1, 4), xticklabels=[f'±{w} dias' for w in JANELAS])
    salvar(fig, 'distribuicao_efeitos')


def _num(valor, casas=0):
    if pd.isna(valor):
        return '—'
    return f'{valor:,.{casas}f}'.replace(',', '_').replace('.', ',').replace('_', '.')


def _linha(*valores):
    return '| ' + ' | '.join(str(x) for x in valores) + ' |'


def escrever_relatorio(saida: Path, resumo, tabelas):
    janelas = tabelas['comparacao_janelas']
    alternativas = tabelas['alternativas_controle']
    acf = tabelas['autocorrelacao']
    cobertura = tabelas['cobertura_por_regiao']
    eventos = tabelas['disponibilidade_eventos']
    contexto = tabelas['contexto_evento_regiao']
    capturas = resumo['capturas']
    ativos = resumo['regiao_dias_observados']
    possiveis = cobertura.n_dias_calendario.sum()
    meta_servico = resumo['isolamento']['origens_escores']['servicos']
    protocolo = resumo['series']['sazonal']
    texto = [
        '# Validação metodológica regional — experimento 01',
        '',
        '## A. Associação retrospectiva',
        '',
        f'Os insumos contêm {resumo["eventos"]} eventos em {resumo["datas_evento_distintas"]} datas UTC e {resumo["regioes"]} regiões AWS de destino. '
        f'O painel tem {_num(ativos)} de {_num(possiveis)} região-dias com sensor identificado ({_num(100*ativos/possiveis, 1)}%). '
        f'As {_num(resumo["linhas_controle"])} linhas de candidatos reutilizam {resumo["datas_controle_distintas"]} datas no conjunto das janelas.',
        '',
        'A hipótese retrospectiva é que a mudança ao redor de datas catalogadas difere do que seria esperado para uma região em datas comparáveis. '
        'Para pacotes $Y_{r,t}$ e sensores identificados $S_{r,t}>0$, usamos a taxa $Y_{r,t}/S_{r,t}$ em pacotes por sensor identificado no dia UTC e $z_{r,t}=\\log(1+Y_{r,t}/S_{r,t})$. '
        'O efeito $D_{r,d,w}$ é a mediana de $z$ nos $w$ dias depois de $d$ menos a mediana nos $w$ dias anteriores. Os dois lados exigem cobertura completa. O centro fica fora do efeito. '
        'A transformação $\\exp(D)-1$ expressa uma mudança relativa na escala deslocada da taxa. Os resumos regionais colapsam IDs com a mesma âncora em cada região e tomam a mediana entre regiões por data.',
        '',
        '### Suporte e concorrência',
        '',
        'Um candidato compartilha o dia da semana do evento, tem as duas metades observadas e fica a mais de $2w$ dias da âncora focal. '
        'O filtro estrito exige $|c-d|>2w$ para todo evento do catálogo, pois os intervalos fechados $[c-w,c+w]$ e $[d-w,d+w]$ se tocam na igualdade. '
        'O filtro por âncora exclui centros de eventos conhecidos situados em $[c-w,c+w]$. '
        'A alternativa de mesma carga exige igualdade no número de IDs concorrentes com janelas que intersectam o intervalo focal ou o placebo. '
        'IDs diferentes na mesma data entram como eventos concorrentes. Blocos de eventos são componentes conectados pela sobreposição entre intervalos.',
        '',
        '| Janela | Comparações completas/possíveis | Datas focais completas | Linhas candidatas | Datas candidatas | Linhas sem âncora concorrente no intervalo | Linhas estritas | Datas estritas | Linhas com mesma carga | Blocos de eventos com efeito completo |',
        '| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |',
    ]
    for row in janelas.itertuples(index=False):
        texto.append(_linha(
            f'±{row.janela_dias} dias', f'{_num(row.comparacoes_completas)}/{_num(row.comparacoes_possiveis)}',
            row.datas_evento_com_comparacao_completa_distintas,
            _num(row.linhas_controle_originais), row.datas_controle_distintas,
            _num(row.linhas_controle_sem_evento_na_janela), _num(row.linhas_controle_estritas),
            row.datas_controle_estritas_distintas, _num(row.linhas_controle_mesma_carga),
            row.blocos_eventos_com_comparacao_completa,
        ))
    texto += [
        '',
        '| Janela | Vínculos além do primeiro uso de uma data | Pares de datas placebo distintas com janelas sobrepostas |',
        '| --- | ---: | ---: |',
    ]
    for row in janelas.itertuples(index=False):
        texto.append(_linha(
            f'±{row.janela_dias} dias', _num(row.vinculos_de_controle_alem_da_primeira_ocorrencia_da_data),
            f'{_num(row.pares_de_datas_controle_distintas_com_janelas_sobrepostas)}/{_num(row.pares_de_datas_controle_distintas)}',
        ))
    texto += [
        '',
        'Para fevereiro de 2024, ambas as janelas inteiras devem estar na partição e o efeito observado deve estar completo.',
        '',
        '| Janela | Linhas pareadas candidatas | Datas candidatas | Datas estritas | Datas com mesma carga |',
        '| --- | ---: | ---: | ---: | ---: |',
    ]
    for row in janelas.itertuples(index=False):
        texto.append(_linha(
            f'±{row.janela_dias} dias', _num(row.linhas_controle_pareadas_teste),
            row.datas_controle_pareadas_teste_distintas, row.datas_controle_estritas_pareadas_teste_distintas,
            row.datas_controle_mesma_carga_pareadas_teste_distintas,
        ))
    texto += [
        '',
        'Os blocos e as datas distintas indicam o suporte temporal observado. A autocorrelação e os choques compartilhados entre regiões podem reduzir ainda mais a informação disponível. '
        'O tamanho efetivo de amostra para um efeito de evento fica indeterminado sem um modelo de dependência. A planilha de controles registra reutilização por data, por região e escopo, e concorrência por comparação.',
        '',
        '### Magnitude e sensibilidade',
        '',
        'Para cada estratégia de placebo, centralizamos o efeito observado na mediana dos efeitos dos controles por evento, região e janela. '
        'O contraste abaixo é a mediana entre datas. A coluna de referência comum usa exatamente as mesmas regiões e datas dentro de cada linha da tabela. '
        'Igualar a carga de concorrência recupera suporte, embora a identidade, o momento e a intensidade dos eventos possam diferir. '
        'Os placebos da coleta inteira também podem pertencer a regimes diferentes de tráfego ou cobertura.',
        '',
        '| Janela | Estratégia de controle | Datas focais com suporte | Mediana centrada | Mediana sem exclusão nas mesmas observações |',
        '| --- | --- | ---: | ---: | ---: |',
    ]
    rotulos = {
        'sem_exclusao_catalogo': 'Sem exclusão adicional',
        'sem_ancora_no_intervalo': 'Sem âncora concorrente dentro do intervalo',
        'janelas_inteiras_disjuntas': 'Janelas inteiras disjuntas',
        'mesma_carga_de_eventos': 'Mesma carga de eventos concorrentes',
    }
    for row in alternativas.itertuples(index=False):
        texto.append(_linha(
            f'±{row.janela_dias} dias', rotulos[row.referencia], row.datas_evento,
            _num(row.mediana_efeito_centrado_por_data, 4), _num(row.mediana_sem_exclusao_mesmas_linhas, 4),
        ))
    texto += [
        '',
        f'A referência sazonal subtrai de $z$ a mediana histórica do mesmo dia da semana e região. '
        f'Usa até {protocolo["dias_historico"]} dias de histórico anteriores à primeira data da janela pré-evento e exige {protocolo["minimo_por_dia_da_semana"]} observações por dia da semana utilizado. '
        'Os valores são candidatos operacionais. As medianas abaixo usam as mesmas observações antes e depois do ajuste.',
        '',
        '| Janela | Mediana bruta em todas as datas | Q25 a Q75 bruto | Datas com ajuste sazonal | Bruto na amostra comum | Ajustado na amostra comum | Concordância de sinal por data |',
        '| --- | ---: | --- | ---: | ---: | ---: | ---: |',
    ]
    for row in janelas.itertuples(index=False):
        texto.append(_linha(
            f'±{row.janela_dias} dias', _num(row.mediana_efeito_por_data, 4),
            f'{_num(row.q25_efeito_por_data, 4)} a {_num(row.q75_efeito_por_data, 4)}',
            row.datas_com_ajuste_sazonal, _num(row.mediana_bruto_amostra_sazonal_por_data, 4),
            _num(row.mediana_ajustado_amostra_sazonal_por_data, 4),
            _num(100*row.fracao_mesmo_sinal_com_ajuste_sazonal, 1) + '%' if row.datas_com_ajuste_sazonal else '—',
        ))
    texto += [
        '',
        '| Janelas | Datas comuns | Pares data–região comuns | Mesmo sinal por data | Mesmo sinal por par | Mediana da diferença absoluta por par |',
        '| --- | ---: | ---: | ---: | ---: | ---: |',
    ]
    for row in tabelas['sensibilidade_efeitos'].itertuples(index=False):
        texto.append(_linha(
            f'±{row.janela_a} / ±{row.janela_b}', row.datas_comuns, row.pares_data_regiao_comuns,
            f'{_num(100*row.fracao_mesmo_sinal_por_data, 1)}%' if row.datas_comuns else '—',
            f'{_num(100*row.fracao_mesmo_sinal_data_regiao, 1)}%' if row.pares_data_regiao_comuns else '—',
            _num(row.mediana_diferenca_absoluta_data_regiao, 4),
        ))
    texto += [
        '',
        '### Exposição, dispersão e dependência',
        '',
        f'Dos {_num(capturas["pcaps_ok"])} PCAPs concluídos, {_num(capturas["com_menos_de_12h_entre_primeiro_e_ultimo_pacote"])} têm menos de 12 h entre o primeiro e o último pacote. '
        f'O percentil 5 é {_num(capturas["q05_intervalo_h"], 2)} h e a mediana é {_num(capturas["mediana_intervalo_h"], 3)} h. '
        'A extensão entre pacotes é apenas um limite observável. O denominador tem presença inferida a partir de pacotes e carece de horas efetivas de exposição.',
        '',
        'A dispersão bruta é $s^2(Y)/\\bar Y$. No diagnóstico de Poisson, cada região tem uma taxa específica por dia da semana '
        '$\\hat\\lambda_g=\\sum_{t\\in g}Y_t/\\sum_{t\\in g}S_t$, média ajustada $\\hat\\mu_t=S_t\\hat\\lambda_g$ e dispersão de Pearson '
        '$\\sum_{t}(Y_t-\\hat\\mu_t)^2/\\hat\\mu_t\\,/(n-k)$, com $k$ níveis estimados de média positiva e $n$ dias usados. Equidispersão condicional ideal corresponde a um índice próximo de 1.',
        '',
        f'A mediana regional da dispersão bruta é {_num(cobertura.indice_dispersao_bruto.median(), 1)}. '
        f'Após o ajuste por sensor-dia e dia da semana, a mediana é {_num(cobertura.dispersao_pearson_poisson.median(), 1)}, '
        f'com intervalo regional de {_num(cobertura.dispersao_pearson_poisson.min(), 1)} a {_num(cobertura.dispersao_pearson_poisson.max(), 1)}. '
        'O ajuste simples deixa dispersão residual elevada. Uma referência binomial negativa pode usar $\\operatorname{Var}(Y\\mid X)=\\mu+\\alpha\\mu^2$, mas depende da exposição e da avaliação de tendência, dependência e desempenho temporal. [Cameron e Trivedi](https://www.sciencedirect.com/science/article/pii/030440769090014K)',
        '',
        'A ACF usa Pearson em pares UTC separados pela defasagem, com dias ausentes omitidos apenas no par afetado. O resíduo semanal é $z_{r,t}-z_{r,t-7}$. As faixas do gráfico são quantis entre regiões.',
        '',
        '| Defasagem | ACF mediana da taxa log | ACF mediana do resíduo semanal |',
        '| --- | ---: | ---: |',
    ]
    for k in (1, 3, 7, 14):
        valores = acf.loc[acf.defasagem_dias.eq(k)].groupby('serie').autocorrelacao.median()
        defasagem = '1 dia' if k == 1 else f'{k} dias'
        texto.append(_linha(defasagem, _num(valores['log_taxa'], 3), _num(valores['residuo_ingenuo_7d'], 3)))
    texto += [
        '',
        '[Cobertura](graficos/cobertura.png) · [Autocorrelação](graficos/autocorrelacao.png) · [Sobreposição](graficos/sobreposicao.png) · [Distribuição dos efeitos](graficos/distribuicao_efeitos.png)',
        '',
        '### Decisão para a associação',
        '',
        'O filtro estrito funciona como diagnóstico de suporte. A escolha de uma janela ou de um estimador de efeito de evento permanece inconclusiva. '
        'O pareamento por carga e o ajuste por dia da semana são referências de sensibilidade. Para uma análise confirmatória, a alternativa prioritária é um estudo de eventos em painel ou uma série temporal com tendência, sazonalidade e concorrência explícitas. '
        'Datas sobrepostas precisam ser agrupadas e a inferência deve preservar blocos de calendário comuns às regiões. '
        'A escassez de blocos, em particular nas janelas longas, limita o uso de bootstrap e permutação. Os resultados desta execução são descritivos. [MacKinlay](https://www.bu.edu/econ/files/2011/01/MacKinlay-1996-Event-Studies-in-Economics-and-Finance.pdf) · [Bernal, Cummins e Gasparrini](https://pmc.ncbi.nlm.nih.gov/articles/PMC5407170/) · [Künsch](https://doi.org/10.1214/aos/1176347265)',
        '',
        '### Isolation Forest e composição regional',
        '',
        'O cruzamento usa região e dia UTC e, no escopo de serviço, exige protocolo e porta documentados. '
        'Cada lado tem contagem, cobertura e mediana de escores válidos. O delta da mediana exige os dois lados completos. '
        'Duração é o maior segmento de dias consecutivos sinalizados por lado. Recorrência é a quantidade de segmentos observados depois do primeiro. '
        'Dias desconhecidos interrompem o segmento e a duração é limitada pela janela. As participações de TCP, UDP, ICMP e outros são frações dos pacotes totais nos mesmos dias cobertos.',
        '',
        '| Escopo | Comparações | Com escore em algum lado | Completas nos dois lados |',
        '| --- | ---: | ---: | ---: |',
    ]
    for escopo, grupo in contexto.groupby('escopo_trafego'):
        presente = grupo.if_integrado_n_escores_antes.gt(0) | grupo.if_integrado_n_escores_depois.gt(0)
        texto.append(_linha(
            escopo, len(grupo), int(presente.sum()), int(grupo.if_integrado_cobertura_bilateral_completa.sum())
        ))
    texto += [
        '',
        f'Fonte de escores de serviço usada nesta execução — {meta_servico.get("arquivo") or "sem arquivo disponível"}. '
        'A fonte padrão é o Experimento 3, que cobre os dois serviços documentados e foi ajustado sobre uma seleção dirigida de portas. '
        'Os escores seguem a escala dos respectivos modelos e as partições históricas ficam registradas.',
        '',
        '## B. Preparação do ganho preditivo',
        '',
        'O relógio de disponibilidade usa o primeiro dia UTC após a data mais tardia entre a data pública do catálogo e a primeira fonte vinculada elegível com data. '
        'Atributos técnicos exigem evidência datada própria. Se a data é desconhecida, o campo fica ausente. '
        'Para prever o dia $t$ com informações até o fim de $t-1$, o primeiro dia utilizável deve ser anterior ou igual a $t$. Essa regra é conservadora para metadados com precisão de dia.',
        '',
        f'Dos {len(eventos)} eventos, {resumo["disponibilidade"]["eventos_com_prazo_publico_verificavel"]} têm prazo documental calculável, '
        f'{resumo["disponibilidade"]["eventos_disponiveis_no_inicio_da_referencia"]} já atendem ao corte no início da própria data de referência '
        f'e {resumo["disponibilidade"]["eventos_com_prazo_tecnico_verificavel"]} têm pelo menos um atributo técnico com prazo calculável. '
        f'Dos {resumo["disponibilidade"]["servicos_documentados"]} serviços documentados por evento, '
        f'{resumo["disponibilidade"]["servicos_documentados_com_prazo_verificavel"]} têm prazo calculável para a evidência da porta. '
        'A data calculada verifica as evidências registradas no catálogo. A auditoria da primeira publicação e do procedimento de inclusão dos eventos permanece necessária para uma réplica prospectiva.',
        '',
        'O cruzamento antes/depois, os episódios e os escores posteriores descrevem resultados retrospectivos. '
        'Na previsão, usar divulgações pela data elegível e gerar escores do IF de forma que o ajuste de cada escore preceda a origem temporal correspondente.',
        '',
        'No próximo experimento, usar a mesma população região–dia, origens temporais, alvo de taxa futura e protocolo de ajuste. '
        'As quatro referências são estatística, estatística mais IF, estatística mais Dataset B e estatística mais IF e Dataset B. '
        'O contraste principal é a diferença pareada de erro absoluto entre as duas referências que contêm IF. Agregar perdas por data e avaliar a incerteza em blocos temporais. '
        'O resultado medirá ganho preditivo sobre o alvo do protocolo. Fevereiro é um recorte histórico já inspecionado, e uma avaliação confirmatória requer um novo período reservado. [Tashman](https://www.sciencedirect.com/science/article/pii/S0169207000000650)',
        '',
        '## Reproduzir e revisar',
        '',
        'Execute na raiz do projeto com Python 3.12.',
        '',
        '```powershell',
        'python -B -m pytest -q -p no:cacheprovider',
        'python -B .\\scripts\\validar_metodologia_regional.py',
        '```',
        '',
        'O [JSON de validação](resumo_validacao.json) registra versões do ambiente e SHA-256 dos insumos e do código da execução. '
        'Para revisão independente, compartilhar este relatório, [comparação de janelas](comparacao_janelas.csv), '
        '[diagnóstico dos controles](diagnostico_controles.csv), [diagnóstico dos eventos e janelas](diagnostico_eventos_janelas.csv), '
        '[cobertura](cobertura_por_regiao.csv), [ACF](autocorrelacao.csv), [alternativas de controle](alternativas_controle.csv), '
        '[sensibilidade de janela](sensibilidade_efeitos.csv), [efeitos sazonais](efeitos_sazonais.csv), [disponibilidade](disponibilidade_eventos.csv), '
        '[contexto regional](contexto_evento_regiao.csv) e os quatro gráficos.',
    ]
    (saida / 'relatorio_validacao.md').write_text('\n'.join(texto) + '\n', encoding='utf-8')
