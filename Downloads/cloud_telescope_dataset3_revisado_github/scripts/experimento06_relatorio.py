"""Visualizações e relatório reproduzível do Experimento 6."""

from pathlib import Path

import matplotlib

matplotlib.use('Agg')
import matplotlib.pyplot as plt
from matplotlib.colors import TwoSlopeNorm
import numpy as np
import pandas as pd


def num(valor, casas=0):
    if pd.isna(valor):
        return '—'
    return f'{valor:,.{casas}f}'.replace(',', '_').replace('.', ',').replace('_', '.')


def linha(*valores):
    return '| ' + ' | '.join(str(v) for v in valores) + ' |'


def criar_graficos(saida, matriz, comparacao):
    pasta = saida / 'graficos'
    pasta.mkdir(exist_ok=True)
    def salvar(fig, nome):
        fig.savefig(pasta/f'{nome}.png', dpi=115, bbox_inches='tight')
        plt.close(fig)
        return f'graficos/{nome}.png'

    fevereiro = comparacao.loc[comparacao.periodo.eq('fevereiro')].sort_values('escopo')
    fig, axes = plt.subplots(1, 2, figsize=(12, 4.8), sharey=True)
    y = np.arange(len(fevereiro))
    for modelo, desloc, cor, rotulo in [
        ('poisson', -.17, '#396783', 'Poisson'), ('nb', .17, '#a75941', 'Binomial negativa'),
    ]:
        axes[0].barh(y+desloc, fevereiro[f'neg_log_score_{modelo}'], height=.3, color=cor, label=rotulo)
        axes[1].barh(y+desloc, 100*fevereiro[f'cobertura_pi90_{modelo}'], height=.3, color=cor)
    axes[0].set(xscale='log', xlabel='Perda logarítmica média (eixo log)', yticks=y,
                yticklabels=fevereiro.escopo, title='Qualidade da distribuição')
    axes[1].set(xlabel='Cobertura observada (%)', xlim=(0, 105), title='Intervalo preditivo nominal de 90%')
    axes[1].axvline(90, color='.4', linestyle='--', lw=.8)
    axes[0].legend(frameon=False)
    fig.suptitle('Contagens fora do treino · fevereiro de 2024')
    salvar(fig, 'comparacao_contagens')

    principais = matriz.loc[
        matriz.ancora_referencia & (matriz.escopo.eq('TOTAL') | matriz.escopo.str.contains('/', regex=False))
    ]
    linhas = []
    for i, ((evento, escopo), grupo) in enumerate(principais.groupby(['evento_id', 'escopo'], sort=True), 1):
        taxa = grupo.pivot(index='regiao', columns='dia_relativo', values='log_taxa')
        antes = taxa.loc[:, -7:-1]
        centro = antes.median(axis=1).where(antes.count(axis=1).eq(7))
        bruto = taxa.sub(centro, axis=0)
        nb = grupo.pivot(index='regiao', columns='dia_relativo', values='residuo_log_nb').reindex_like(taxa)
        fig, axes = plt.subplots(2, 1, figsize=(11, 9.3), sharex=True, constrained_layout=True)
        mapa = plt.get_cmap('RdBu_r').copy()
        mapa.set_bad('#d5d5d5')
        norm = TwoSlopeNorm(vmin=-1.25, vcenter=0, vmax=1.25)
        for ax, dado, titulo in [
            (axes[0], bruto, 'Taxa logarítmica menos a mediana dos sete dias anteriores'),
            (axes[1], nb, 'Resíduo da binomial negativa em relação ao esperado fora do treino'),
        ]:
            img = ax.imshow(dado.to_numpy(dtype=float), interpolation='nearest', cmap=mapa,
                            norm=norm, aspect='auto', extent=(-14.5, 14.5, len(taxa)-.5, -.5))
            ax.axvline(0, color='.15', lw=1)
            ancora = grupo.data_ancora.iloc[0]
            for campo, cor in [('data_ocorrencia', '#236b83'), ('data_divulgacao', '#824835')]:
                valor = grupo[campo].iloc[0]
                if pd.notna(valor) and 0 < abs((valor-ancora).days) <= 14:
                    ax.axvline((valor-ancora).days, color=cor, lw=.9, linestyle='--')
            ax.set(yticks=np.arange(len(taxa)), yticklabels=taxa.index, title=titulo)
            ax.tick_params(axis='y', labelsize=7)
        axes[1].set(xlabel='Dias UTC relativos à âncora de referência', xticks=[-14, -7, -3, 0, 3, 7, 14])
        fig.colorbar(img, ax=axes, label='Diferença em log(1 + pacotes/sensor)', extend='both', fraction=.03)
        fig.suptitle(f'{evento} · {escopo} · {grupo.data_ancora.iloc[0].date().isoformat()}', fontsize=13)
        caminho = salvar(fig, f'evento_{i:02d}')
        linhas.append({'evento_id': evento, 'escopo': escopo, 'data_ancora': grupo.data_ancora.iloc[0],
                       'regioes': len(taxa), 'arquivo': caminho})
    return pd.DataFrame(linhas)


def extremos(tabelas):
    efeitos = tabelas['efeitos_temporais_por_evento']
    r = efeitos.loc[efeitos.ancora_referencia & efeitos.janela_dias.eq(7)].copy()
    total = r.loc[r.escopo.eq('TOTAL') & r.mediana_efeito_taxa.notna()]
    total = total.sort_values('mediana_efeito_taxa', key=lambda s: s.abs(), ascending=False).head(5)
    protocolos = r.loc[r.escopo.isin(['TCP', 'UDP', 'ICMP', 'OUTROS']) & r.mediana_efeito_taxa.notna()]
    protocolos = protocolos.sort_values('mediana_efeito_taxa', key=lambda s: s.abs(), ascending=False)
    protocolos = protocolos.drop_duplicates('escopo').sort_values('escopo')
    portas = r.loc[r.escopo.str.contains('/', regex=False)].sort_values('escopo')
    return pd.concat([total, protocolos, portas])


def escrever_relatorio(saida: Path, resumo, tabelas):
    comp = tabelas['comparacao_referencias_estatisticas']
    fev = comp.loc[comp.periodo.eq('fevereiro')].sort_values('escopo')
    efeitos = tabelas['efeitos_por_evento_regiao']
    sens = tabelas['sensibilidade_por_evento']
    unicos = tabelas['concordancia_if_nb_dias_unicos']
    graficos = tabelas['indice_graficos']
    dist = tabelas['distribuicao_contagens'].set_index('escopo').loc['TOTAL']
    limites = tabelas['incerteza_referencias_estatisticas']
    limites = limites.loc[limites.escopo.eq('TOTAL') & limites.periodo.eq('fevereiro')
                          & limites.comprimento_bloco_dias.eq(7)]
    texto = [
        '# Experimento 6 — associação entre eventos e anomalias',
        '',
        'A pergunta é se as alterações regionais de tráfego se destacam em torno de acontecimentos externos documentados, '
        'considerando o comportamento esperado, o calendário de outros eventos e o sinal do Isolation Forest. '
        'A unidade de observação do sensor é região de destino × dia UTC. Um caso é identificado por evento, âncora e escopo.',
        '',
        '## Entradas e cobertura',
        '',
        f'Foram integrados {resumo["eventos"]} eventos em {resumo["datas_referencia"]} datas de referência, '
        f'{resumo["regioes"]} regiões e {num(resumo["regiao_dias_com_sensor_total"])} região-dias observados no total regional. '
        f'A matriz contém {num(resumo["linhas_matriz"])} linhas e {resumo["ancoras_evento_distintas"]} combinações evento–data. '
        'Datas de referência, ocorrência, divulgação e de disponibilidade registrada foram mantidas. Quando coincidem, a linha guarda os tipos da mesma âncora.',
        '',
        'O painel regional fornece total e contagens de TCP, UDP, ICMP e outros. Os dois serviços documentados usam séries completas exportadas no Experimento 3, '
        'inclusive dias cobertos com contagem zero. Ausências permanecem vazias e cada linha distingue cobertura, fronteira da captura e histórico de ajuste do IF. '
        'Outras portas exigem agregar a tabela portas_diarias ou exportar séries equivalentes. Sensor-horas, horário intradiário, origens e payload exigem evidência adicional. '
        'A localização de um acontecimento descreve seu contexto e nenhum sensor foi vinculado por proximidade geográfica.',
        'O alcance normalizado usa somente descrições explícitas do evento. Contextos ambíguos e o alcance de uma organização ficam como não determinado.',
        '',
        'A cobertura mede sensores identificados no dia. O registro depende da presença de pacotes classificados e não identifica horas efetivas de coleta. '
        'Todos os modelos respondem à exposição observada com esse limite.',
        '',
        '[Matriz diária compactada](matriz_evento_regiao_servico_dia.csv.gz) · [Painel de referências](painel_diario_referencias.csv) · [Evento e escopo](mapeamento_evento_escopo.csv)',
        '',
        '## Referências estatísticas fora do treino',
        '',
        f'No total regional, a mediana diária é {num(dist.mediana_pacotes)} pacotes e o P95 é {num(dist.p95_pacotes)}. '
        f'A razão variância/média bruta é {num(dist.variancia_dividida_media, 1)}. Essa dispersão mistura variação regional, temporal e de exposição.',
        '',
        'Para contagem $Y$ e exposição $S>0$, ajustamos $\\log(\\mu)=\\log(S)+\\beta_0+\\gamma_{região}+\\delta_{dia\\ da\\ semana}$. '
        'O ajuste é expansivo, semanal e separado para cada escopo. Cada segunda-feira abre um bloco e usa observações anteriores, com mínimo operacional de 21 datas elegíveis. '
        'As previsões condicionam na exposição do próprio dia para reconstruir a referência retrospectiva. '
        'Uma referência que se atualiza semanalmente pode incorporar os primeiros dias de um episódio ao calcular expectativas posteriores. '
        'Poisson usa $\\operatorname{Var}(Y\\mid X)=\\mu$. NB2 estima $\\alpha$ com $\\operatorname{Var}(Y\\mid X)=\\mu+\\alpha\\mu^2$. '
        'A perda de distribuição é $-\\log p(Y)$, e menor é melhor. O erro pontual usa MAE em pacotes por sensor. '
        'A dispersão de Pearson fora do ajuste resume $\\operatorname{mean}[(Y-\\mu)^2/\\operatorname{Var}(Y\\mid X)]$. '
        'Os resultados dão peso igual às datas, nas mesmas observações para ambas as famílias. '
        '[Cameron e Trivedi](https://faculty.econ.ucdavis.edu/faculty/cameron/research/je90.html) · [Statsmodels NB2](https://www.statsmodels.org/stable/generated/statsmodels.discrete.discrete_model.NegativeBinomial.html)',
        '',
        '| Fevereiro | Datas | Perda log P / NB2 | MAE taxa P / NB2 | Cobertura PI90 P / NB2 | Blocos com menor perda NB2 |',
        '| --- | ---: | --- | --- | --- | ---: |',
    ]
    for r in fev.itertuples(index=False):
        texto.append(linha(r.escopo, r.n_datas,
                           f'{num(r.neg_log_score_poisson, 1)} / {num(r.neg_log_score_nb, 2)}',
                           f'{num(r.mae_taxa_poisson, 1)} / {num(r.mae_taxa_nb, 1)}',
                           f'{num(100*r.cobertura_pi90_poisson, 1)}% / {num(100*r.cobertura_pi90_nb, 1)}%',
                           f'{r.n_blocos_favorecem_nb}/{r.n_blocos}'))
    texto += [
        '',
    ]
    if len(limites):
        r = limites.iloc[0]
        texto += [
            f'No total em fevereiro, a redução média na perda logarítmica foi {num(r.ganho_perda_log_nb, 1)}. '
            f'O intervalo exploratório de 95% por blocos de sete dias foi [{num(r.ic95_log_inf, 1)} a {num(r.ic95_log_sup, 1)}]. '
            'A reamostragem usa diferenças pareadas por data, preserva as regiões contemporâneas e é condicional aos ajustes. '
            f'Esse recorte comporta {r.n_blocos_disjuntos} blocos disjuntos de sete dias.',
            '',
        ]
    texto += [
        'NB2 é a referência distribucional para comparar caudas quando a avaliação fora do treino sustenta essa leitura. A estimativa pontual e a calibração por escopo continuam visíveis separadamente. '
        'Os limites são intervalos preditivos nominais. Sua cobertura observada deve ser conferida antes de interpretar um excesso como evidência incomum. '
        'A tabela de ajustes registra falhas, estimativas de $\\alpha$ e fronteiras de treino; a tabela de comparação traz erro, dispersão e variação entre blocos para os demais períodos.',
        '',
        '[Comparação das referências](comparacao_referencias_estatisticas.csv) · [Incerteza das diferenças](incerteza_referencias_estatisticas.csv) · [Distribuição](distribuicao_contagens.csv) · [Ajustes cronológicos](ajustes_referencias_estatisticas.csv) · [Gráfico de comparação](graficos/comparacao_contagens.png)',
        '',
        '## Desenho temporal, concorrência e incerteza',
        '',
        'A série de taxa é $z=\\log(1+Y/S)$. O resíduo de cada família é $u=z-\\log(1+\\mu/S)$. Para $w\\in\\{3,7,14\\}$, '
        'o efeito é $D_w=\\mathrm{mediana}(u_{1:w})-\\mathrm{mediana}(u_{-w:-1})$, também calculado sobre $z$ para efeito bruto. '
        'Cada lado exige os $w$ dias observados da medida. O dia zero fica fora do efeito. Em log, $\\exp(D)-1$ traduz uma variação relativa na escala deslocada da taxa. '
        'As medianas entre regiões descrevem um acontecimento no painel. As regiões compartilham o mesmo calendário.',
        '',
        'A mudança abrupta compara o primeiro dia posterior à mediana anterior. Persistência é a fração de dias posteriores acima dessa mediana. '
        'Registramos o dia de maior resíduo absoluto pós-âncora e repetimos as janelas nas datas alternativas documentadas, para investigar defasagem e sensibilidade ao relógio do acontecimento. '
        'A autocorrelação usa Pearson com pares de dias UTC efetivamente separados pelo lag. [Estudos de eventos](https://www.bu.edu/econ/files/2011/01/MacKinlay-1996-Event-Studies-in-Economics-and-Finance.pdf) · [Séries interrompidas](https://pmc.ncbi.nlm.nih.gov/articles/PMC5407170/)',
        '',
        'Placebos básicos compartilham o dia da semana, com distância maior que $2w$ da âncora analisada e da referência do próprio acontecimento. '
        'O controle estrito exige distância maior que $2w$ de todas as referências do catálogo. O pareamento por carga conserva candidatos com a mesma contagem de eventos concorrentes de janela sobreposta. '
        'As comparações agregadas exigem a mesma coorte de regiões que forneceu o efeito focal da medida. '
        f'As faixas empíricas centrais de 80% exigem pelo menos {resumo["minimo_placebos_para_quantis"]} datas candidatas distintas. Elas descrevem variação histórica sob cada escolha de controle.',
        '',
        'Os intervalos amostrais condicionais de 95% usam bootstrap de 499 réplicas, com blocos móveis de três datas reamostrados separadamente antes e depois, mantendo todas as regiões da coorte juntas. '
        'A saída omite os limites quando um lado comporta menos de dois blocos disjuntos. Com somente dois ou quatro blocos por lado, eles medem sensibilidade exploratória a datas e dependem de estabilidade local. '
        'Incerteza dos parâmetros das referências, seleção do catálogo, eventos concorrentes e multiplicidade seguem como limitações. [Bootstrap em blocos](https://doi.org/10.1214/aos/1176347265)',
        '',
        '| Janela | Pares evento–escopo com taxa | Com resíduo NB2 completo | Com ≥10 placebos NB2 | Com controle estrito de taxa | Com controle estrito NB2 |',
        '| --- | ---: | ---: | ---: | ---: | ---: |',
    ]
    for r in resumo['efeitos_e_placebos_por_janela']:
        texto.append(linha(r['janela_dias'], r['com_coorte_taxa'], r['com_coorte_nb'],
                           r['com_minimo_placebos_nb'], r['com_placebo_estrito_taxa'], r['com_placebo_estrito_nb']))
    texto += [
        '',
        '## Alterações destacadas e estabilidade',
        '',
        'A tabela apresenta as cinco maiores magnitudes da mediana regional de taxa do escopo total em ±7 dias, o maior caso de cada protocolo contextual e todos os serviços documentados. '
        'A coluna região aponta o maior efeito absoluto dentro do caso. Essa seleção descreve extremos da amostra. Todos os efeitos, incluindo pequenas mudanças, estão nas tabelas exportadas.',
        '',
        '| Evento | Escopo | Mediana regional do efeito bruto | Mediana do efeito residual NB2 | Região de maior módulo e efeito bruto | Datas placebo NB2 |',
        '| --- | --- | ---: | ---: | --- | ---: |',
    ]
    for r in extremos(tabelas).itertuples(index=False):
        reg = efeitos.loc[
            efeitos.evento_id.eq(r.evento_id) & efeitos.escopo.eq(r.escopo)
            & efeitos.data_ancora.eq(r.data_ancora) & efeitos.janela_dias.eq(7) & efeitos.efeito_taxa.notna()
        ]
        destaque = reg.loc[reg.efeito_taxa.abs().idxmax()] if len(reg) else None
        local = f'{destaque.regiao} ({num(destaque.efeito_taxa, 3)})' if destaque is not None else '—'
        texto.append(linha(r.evento_id, r.escopo, num(r.mediana_efeito_taxa, 3),
                           num(r.mediana_efeito_nb, 3), local, r.n_placebo_nb_calendario))
    texto += [
        '',
        'A tabela de sensibilidade fixa a mesma coorte de regiões para os três horizontes. Consistência de sinal é uma propriedade descritiva, especialmente quando as janelas se contêm.',
        '',
        '| Evento e escopo | Regiões comuns | Sinal bruto consistente | Efeito bruto mediano ±3 / ±7 / ±14 | Regiões com resíduos NB2 nos três horizontes |',
        '| --- | ---: | ---: | --- | ---: |',
    ]
    destaques = extremos(tabelas)[['evento_id', 'escopo', 'data_ancora']]
    sens_destaques = destaques.merge(sens, on=['evento_id', 'escopo', 'data_ancora'], validate='one_to_one')
    for r in sens_destaques.itertuples(index=False):
        texto.append(linha(f'{r.evento_id} · {r.escopo}', r.n_regioes_comuns_taxa, r.n_regioes_sinal_estavel_taxa,
                           ' / '.join(num(getattr(r, f'mediana_efeito_taxa_{w}d'), 3) for w in (3, 7, 14)),
                           r.n_regioes_comuns_nb))
    estados = resumo['estados_candidatos_ancora_principal']
    texto += [
        '',
        f'Na âncora principal, a tabela conserva {estados.get("favoravel_exploratoria", 0)} candidatos favoráveis exploratórios, '
        f'{estados.get("desfavoravel_pelo_criterio", 0)} desfavoráveis pelo critério e {estados.get("inconclusiva", 0)} inconclusivos. '
        'Favorável exige sinal bruto consistente nas três janelas, concordância direcional entre taxa e os dois resíduos em ±7, e resíduo NB2 além da cauda correspondente dos placebos. '
        'Desfavorável significa que o resíduo cai na faixa empírica disponível. O restante fica inconclusivo. O IF não entra no critério e cada linha preserva suas métricas individuais.',
        '',
        '[Efeitos por evento e região](efeitos_por_evento_regiao.csv) · [Efeitos agregados](efeitos_temporais_por_evento.csv) · [Sensibilidade](sensibilidade_por_evento.csv) · [Placebos](diagnostico_controles.csv) · [Autocorrelação](autocorrelacao_residuos.csv) · [Candidatos completos](candidatos_associacao.csv)',
        '',
        '## Informação adicional do Isolation Forest',
        '',
        'Comparamos o sinal geral legado de IF após o fim do próprio ajuste com pontos fora do intervalo nominal NB2 de 90%. '
        'Para a tabela abaixo, deduplicamos região, escopo e dia na união dos dias 1 a 7 pós-referência. Isso evita recontar o mesmo dia por eventos sobrepostos. '
        'Cobertura das duas referências é exigida em cada comparação. Sinais exclusivos do IF identificam dias adicionais para investigação, e sinais exclusivos da NB2 mostram a diferença em sentido inverso.',
        '',
        '| Escopo | Região-dias com ambos disponíveis | Ambos sinalizam | Só IF | Só NB2 | Nenhum |',
        '| --- | ---: | ---: | ---: | ---: | ---: |',
    ]
    for r in unicos.itertuples(index=False):
        texto.append(linha(r.escopo, r.com_par_if_nb, r.ambos, r.so_if, r.so_nb, r.nenhum))
    cands = tabelas['candidatos_associacao']
    exemplos_if = cands.loc[cands.ancora_referencia & cands.escopo.eq('TOTAL') & cands.dias_so_if.gt(0)]
    exemplos_if = exemplos_if.sort_values(['dias_so_if', 'evento_id', 'regiao'], ascending=[False, True, True]).head(3)
    if len(exemplos_if):
        texto += ['', '| Evento · região | Dias só IF em +1 a +7 | Dias só NB2 | Concorrentes na janela |',
                  '| --- | ---: | ---: | ---: |']
        for r in exemplos_if.itertuples(index=False):
            texto.append(linha(f'{r.evento_id} · {r.regiao}', r.dias_so_if, r.dias_so_nb, r.n_eventos_concorrentes))
    texto += [
        '',
        'O IF regional e o IF compartilhado pelos serviços selecionados têm corte de ajuste em 15/11/2023. O serviço TCP/61616, associado a um acontecimento de outubro, '
        'fica sem comparação pós-ajuste dentro de ±14 dias. Os escores de treino seguem identificados na matriz. Os protocolos contextuais carecem de modelos IF próprios. '
        'O modelo regional e o compartilhado por serviços usam escalas de pontuação próprias.',
        '',
        '[Concordância por caso](comparacao_isolation_forest.csv) · [Dias únicos](concordancia_if_nb_dias_unicos.csv)',
        '',
        '## Gráficos por acontecimento e região',
        '',
        'Cada gráfico mostra as 26 regiões e os dias relativos à âncora. Cinza indica ausência da medida. A cor é fixada em ±1,25 unidades logarítmicas para comparabilidade visual. '
        'A linha contínua marca a referência. Linhas tracejadas azuis e vermelhas indicam ocorrência e divulgação, quando distintas e dentro do recorte.',
        '',
    ]
    for r in graficos.itertuples(index=False):
        texto.append(f'- [{r.evento_id} · {r.escopo}]({r.arquivo})')
    texto += [
        '',
        '## Expansão do catálogo e avaliação do andamento',
        '',
        'O estudo já integra os dados, calcula referências fora do treino, produz medidas e expõe discordâncias entre métodos. Essa é uma base funcional para detectar e investigar associações. '
        'A interpretação científica ainda depende de informação independente sobre o acontecimento e de controles plausíveis, especialmente para eventos concorrentes. '
        'O número de região-dias não supre a quantidade de datas ou acontecimentos independentes.',
        '',
        f'O catálogo tem {resumo["auditoria_catalogo"]["n_eventos_com_porta_documentada"]} acontecimentos com porta documentada e '
        f'{resumo["auditoria_catalogo"]["n_eventos_com_porta_e_fonte_datada"]} com a data da fonte da porta apurada. '
        'Porta documentada delimita o serviço que merece avaliação. A atribuição de uma mudança depende de uma cadeia de evidências independente.',
        '',
    ]
    piloto = resumo['auditoria_catalogo'].get('piloto_kev')
    if piloto is not None:
        texto += [
            'O piloto CISA KEV oferece uma primeira fila de triagem congelada sem consultar o tráfego. O dia de inclusão no KEV fica separado de ocorrência, divulgação e disponibilidade original do CVE. '
            'A lista documenta adições no período e permanece fora da matriz de associações nesta rodada.',
            '',
            '[Triagem KEV por mês](catalogo_piloto_kev_por_mes.csv) · [Registros do piloto](catalogo_piloto_kev_registros.csv) · [Fonte oficial](https://github.com/cisagov/kev-data)',
            '',
        ]
    texto += [
        'Para acelerar, a próxima entrega de maior valor é congelar uma versão ampliada do catálogo sem consultar os picos, com cobertura por fonte e data, '
        'e registrar previamente um conjunto de casos com indicador técnico, serviços comparáveis e períodos de avaliação. Em paralelo, estimar exposição por sensor-horas ou obter dados independentes de funcionamento. '
        'Uma amostra independente deve ser adjudicada por evidência externa e, quando possível, pelos sinais de origem, horário ou comportamento do protocolo. '
        'Esse conjunto pode conter casos positivos, contrários e indeterminados. Até lá, o pipeline já serve para priorizar investigação e documentar por que um caso não pode ser concluído.',
        '',
        'Um classificador de associação só será informativo com rótulos definidos fora dos picos do IF e dos mesmos resíduos que entrariam no modelo, '
        'e com tamanho que permita validação por evento, família e período. A busca de referências e a evidência documental têm mais valor imediato que um algoritmo mais complexo.',
        '',
        '[Cobertura mensal e categorias](catalogo_por_mes_categoria.csv) · [Qualidade das datas](catalogo_qualidade_resumo.csv) · [Plano sistemático de fontes](catalogo_grade_expansao.csv)',
        '',
        '## Reprodução e revisão',
        '',
        'Execute na raiz do projeto. O experimento lê os agregados locais, os escores existentes e o catálogo v0.2. O JSON registra versões, hashes de entrada e de código.',
        '',
        '```powershell',
        'python -m pip install statsmodels==0.14.6',
        'python -B .\\scripts\\executar_experimento06.py',
        'python -B -m pytest -q -p no:cacheprovider',
        '```',
        '',
        '[Resumo e manifesto](resumo_experimento.json) · [Índice dos gráficos](indice_graficos.csv) · [Eventos normalizados](eventos_normalizados.csv)',
    ]
    (saida/'relatorio_experimento.md').write_text('\n'.join(texto)+'\n', encoding='utf-8')
