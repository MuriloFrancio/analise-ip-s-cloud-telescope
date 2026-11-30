# Cloud Telescope Dataset 3 — auditoria e protocolo experimental

Auditoria local de 19/11/2026. A pergunta principal é se o contexto externo reduz o erro fora da amostra ao acrescentar informação ao histórico de tráfego e aos escores do Isolation Forest. O cruzamento retrospectivo responde a outra pergunta, sobre a magnitude das mudanças ao redor de datas catalogadas. Até este ponto, a medição disponível é de cobertura e suporte dos controles.

## 1. Estrutura e fluxo em uso

| Etapa | Entradas e implementações | Saídas locais |
| --- | --- | --- |
| Auditoria do ZIP | [extrair_metricas_pcaps.py](../scripts/extrair_metricas_pcaps.py) usa capturas, métricas, processamento, banco, exportação e [schema.sql](../sql/schema.sql) | `outputs/completo/auditoria/`, com SQLite, metadados dos PCAPs, contagens temporais e relatório |
| População e agregação regional | [extrair_comportamento_populacao.py](../scripts/extrair_comportamento_populacao.py) e [extrair_metricas_regionais.py](../scripts/extrair_metricas_regionais.py) leem o ZIP. O segundo consulta a população para classificar os IPs por intensidade global | `populacao.sqlite` e `regional.sqlite`. O regional contém `diario`, `portas_diarias`, `sensor_dia`, `ip_regiao_dia` e `ip_regiao` |
| Modelo 1 regional legado | [preparar_series_temporais.py](../scripts/preparar_series_temporais.py) e [treinar_isolation_forest.py](../scripts/treinar_isolation_forest.py) | `outputs/ml_regional/`, com séries, atributos e escores de outubro a março |
| Modelo 1 multiescala | [preparar_atributos_multiescala.py](../scripts/preparar_atributos_multiescala.py), [treinar_modelos_multiescala.py](../scripts/treinar_modelos_multiescala.py), [consolidar_episodios.py](../scripts/consolidar_episodios.py) e [orquestrador PowerShell](../executar_experimento4.ps1) | `outputs/experimento_04/piloto/`, com séries, escores contínuos, alertas e catálogo até 30/11/2023 |
| Eventos e integração | CSVs de eventos, fontes, vínculos, indicadores e hipótese regional em `dados_externos/dataset_b_v02/`, [validador](../scripts/validar_dataset_b.py) e [avaliador regional](../scripts/avaliar_eventos_regionais.py) | `outputs/integracao_eventos/regional_02/`, com efeitos antes/depois, placebo, escores regionais opcionais e gráficos. O novo diagnóstico tem uma saída própria, documentada abaixo |
| Investigação de episódios | [inspeção seletiva](../scripts/inspecionar_pcaps_recorte.py), [relatório regional](../scripts/gerar_relatorio_regional.py) e [investigação de blocos](../scripts/investigar_blocos_regionais.py) | Origem, prefixo, sensor, horário e recortes por serviço em análises específicas |

A pasta inspecionada tem 46 scripts Python em `scripts/`, oito arquivos de teste incluindo o smoke na raiz e 458 arquivos originalmente inventariados em `outputs/` (11,15 GiB). A camada reutilizável está em `scripts/`, e a configuração atual fica nos argumentos dos scripts e do orquestrador. O README principal cobre extração e K-Means. O README de integração descreve a v0.1, com outro conjunto de controles. [README principal](../README.md) · [README de execução](../README_EXECUCAO.md) · [README de integração](../README_INTEGRACAO_EVENTOS.md)

A pasta local carece de metadados Git próprios. A descoberta automática encontrou o checkout ancestral em `C:\Users\Murilo`, cuja configuração local não define um remoto. Buscas pelo nome da pasta e variantes no GitHub não identificaram um remoto correspondente. A vinculação do histórico, da branch e do remoto do projeto depende de um checkout ou URL confirmados.

### Conferência dos dados

| Medida | Resultado e origem |
| --- | --- |
| Capturas e pacotes | 21.326 PCAPs com status OK e 541.251.904 pacotes lidos, confirmados em `arquivos` do SQLite regional |
| Pacotes agregados | 541.251.661 pacotes em `diario`. A diferença de 243 coincide com os pacotes IPv6 excluídos na conferência regional |
| Origens | 1.865.111 endereços confirmados em `origens` no SQLite populacional. Dois IPv6 somam 243 pacotes. Os 1.865.109 IPv4 compõem a população de origens do banco regional |
| Cobertura regional | 26 regiões de destino, 156 dias UTC de 01/10/2023 a 04/03/2024. Dos 4.056 região-dias, 3.972 têm sensor identificado e 84 ficam ausentes. A tabela `sensor_dia` tem 22.731 registros |
| Capturas curtas | Nos metadados da auditoria, o intervalo entre primeiro e último pacote tem mediana de 23,999 h e percentil 5 de 2,293 h. Há 2.136 intervalos menores que 12 h e dois ausentes |
| Armazenamento | ZIP original presente em `D:\data\cloud_telescope_raw_dataset_3.zip` (18.068.780.503 bytes). Bancos regional e populacional têm 7.753.891.840 e 1.514.110.976 bytes |

A coluna `duracao_s` da auditoria mede tempo de processamento. A diferença `ultimo_ts - primeiro_ts` é uma aproximação da extensão dos pacotes observados em cada captura. O extrator insere um sensor-dia após registrar um pacote IPv4 classificado. Portanto, a exposição hoje depende do tráfego observado e não distingue uma captura silenciosa de uma ausência de sensor. A reconstrução de sensor-horas deve usar metadados independentes quando disponíveis. Se houver apenas timestamps de pacotes, unir intervalos por sensor e dia UTC e testar o efeito da aproximação. [Processamento da auditoria](../scripts/processamento.py) · [Registro regional de sensor-dia](../scripts/extrair_metricas_regionais.py#L239)

### Histórico e candidatos a arquivamento

| Grupo | Decisão proposta e evidência |
| --- | --- |
| Perfis e K-Means | Preservar `piloto_perfis_ips.py`, `perfis_*.py`, `clusterizar_perfis_ampliado.py`, gráficos, validações de cortes, amostragem e transições. A execução de 60 mil IPs usa amostragem estratificada |
| Experimentos 01–03 e integração v0.1 | Preservar comandos, CSVs e versões do Dataset B. O regional 01 fornece os escores de referência usados em `regional_02`. Os serviços de 02–03 foram selecionados sob regras próprias |
| Estudos B1/B2/M/A, ICMP e estudos de caso | Preservar como evidência exploratória. As pastas `estudo_cve_51467_completo` e `estudo_cve_51467_completo2` têm nomes de arquivos iguais, mas contagens de 332.885 e 1.990.528 pacotes nas amostras |
| Arquivos compactados | Os 30 membros de `experimento_04_detalhes.zip`, `integracao_dataset_b_resultados.zip`, `resultado_udp49715.zip` e `validacao_limites_populacao.zip` correspondem byte a byte a saídas existentes. Indexar os pacotes de entrega e a execução de origem antes de arquivá-los |
| Cópias e variantes | Os dois manifests de eventos são idênticos por SHA-256. Também há quatro CSVs de entrega duplicados no Experimento 4 e indicadores idênticos nos snapshots v0.1/v0.2. Preservar os snapshots e os nomes de compatibilidade nesta etapa. `investigar_cve.py` e `investigar_cve_cloud_telescope.py` têm cerca de 92% de similaridade por linhas e interfaces de data diferentes |
| Exemplos | `exemplo_resultados/` contém exemplos sintéticos para verificar estrutura e fórmulas |

Busquei nomes de arquivo e imports nos scripts, testes, READMEs, Markdown do Dataset B e orquestrador PowerShell, excluindo menções no próprio arquivo. Treze scripts ficaram sem referência nesse escopo.

- Pesquisa histórica — `analisar_blocos_b1.py`, `aprofundar_b1_portas_udp.py`, `caracterizar_b2_m_a.py`, `comparar_faixas_comportamento.py`, `enriquecer_b1_regioes.py`, `investigar_cve.py`, `investigar_icmp_pcaps_seletivos.py`, `justificar_amostragem_cloud_telescope.py`, `validar_cortes_intensidade.py` e `validar_transicoes_intensidade.py`.
- Utilitários autônomos — `gerar_relatorio_regional.py`, `inventariar_projeto.py` e `investigar_blocos_regionais.py`. A triagem precisa considerar uso manual e comandos históricos fora da pasta.

As cópias de entrega em `outputs/experimento_04/arquivos_para_analise/` têm origem documentável por igualdade SHA-256. `global_pontuacoes.csv` vem de `piloto/global/modelo/pontuacoes.csv`. `regional_picos.csv` e `servicos_picos.csv` vêm de `piloto/<escala>/modelo/picos.csv`. `top_50_episodios.csv` vem de `piloto/catalogo/`.

## 2. Riscos de software e do desenho científico

| Achado | Consequência |
| --- | --- |
| Ambiente e comandos | `python` executa a versão 3.12.5. `py -0p` não encontrou instalações. O orquestrador e dois READMEs usam `py`. As versões observadas de NumPy 2.2.0, pandas 2.3.3, scikit-learn 1.9.1 e Matplotlib 3.10.6 divergem do manifesto principal. `pip check` passou no ambiente disponível. O treinamento importa joblib 1.6.0 diretamente, hoje resolvido transitivamente |
| Suíte de testes | A execução direta dos oito arquivos teve três sucessos antes da mudança. Quatro arquivos falharam com `WinError 32` ao descartar SQLite temporário, compatível com conexões mantidas abertas. `testar_exploracao.py` depende de `entradas/picos_portas.csv` e outros fixtures ausentes. A descoberta padrão do pytest cobre apenas parte da suíte |
| Tempo e memória | `EXPLAIN QUERY PLAN` mostrou varredura de `portas_diarias` no inventário e no filtro por serviços. A chave primária começa por região, dia e classe. Reutilizar as séries exportadas por versão da entrada e medir consultas antes de criar cache ou índice separado |
| Histórico e falhas de execução | O MAD opcional usa `np.median` em janelas com valores ausentes. No recálculo de leitura sobre os dados regionais, 185 de 3.692 linhas elegíveis ficaram sem escore robusto (130 no treino, 55 na validação). O treinador multiescala captura `ValueError` por nível e pode retornar sucesso com nível ausente |
| Modelo 1 | Há um modelo compartilhado por escala. A janela de histórico usa `shift(1)`, e as portas do piloto foram escolhidas pelo treino. O piloto selecionou 30 de 130.875 pares protocolo/porta, representando 16,947% dos pacotes TCP/UDP do recorte. A comparação entre modelos compartilhados, regionais e por serviço ainda precisa de avaliação em datas comuns |
| Catálogo e integração | A consolidação agrupa alertas consecutivos por série e partição. Detalhes de origem, prefixo, sensor e horário exigem consultas ou recortes separados. A integração atual tem escores legados regionais, sem escores de serviços, e aceita cobertura parcial dos escores IF |
| Dataset B v0.2 | O validador aceitou 26 eventos, 29 fontes, 29 vínculos e 14 indicadores. Dois eventos têm porta documentada e as duas fontes desses indicadores carecem de data de publicação apurada. Sete fontes ao todo carecem dessa data. Três eventos têm disponibilidade pública vazia e três têm disponibilidade posterior à data de referência. A inclusão no catálogo foi retrospectiva e demonstrativa |
| Dependência e seleção | Os 26 eventos ocupam 25 datas. Os placebos reutilizam datas e regiões e podem cruzar janelas de outros eventos. A divisão treino/validação/teste/março contém 9/8/8/1 eventos, com 9/8/7/1 datas distintas. Classes de intensidade de IP foram construídas sobre o período inteiro e exigem reconstrução por ponto de corte se entrarem como atributo de previsão |

No teste histórico regional de fevereiro, 754 região-dias elegíveis produziram 17 picos positivos pelo IF e 30 pelo critério robusto, com 12 interseções. Esses números quantificam a divergência entre os alertas. O piloto global multiescala sinalizou 11 de 15 dias de validação via IF, com nenhum pico positivo pelo filtro operacional, após 36 dias de treino elegíveis. A taxa de alerta fora do treino é um diagnóstico de calibração. O Modelo 2 ainda está por desenvolver. [Critérios do Dataset B](../dados_externos/dataset_b_v02/CRITERIOS_AMOSTRAGEM.md) · [Treinador multiescala](../scripts/treinar_modelos_multiescala.py)

## 3. Primeira mudança — medir suporte dos controles

O efeito por janela é a mediana de $\log(1+Y/S)$ após a data de referência menos a mediana anterior, com $Y$ pacotes e $S$ sensores identificados no dia. Cada lado exige $w$ dias observados, excluindo o centro. O critério conservador de suporte usa o intervalo fechado $[d-w,d+w]$, de modo que um centro placebo $c$ precisa satisfazer $|c-d|>2w$ para **toda** data $d$ do catálogo. A igualdade compartilha um dia. O script ainda exige o mesmo dia da semana e cobertura nos dois lados do placebo. Entre os elegíveis, a ordem cronológica maximiza a quantidade de janelas disjuntas de mesma duração em cada combinação evento, região, escopo de tráfego e janela.

| Janela | Comparações completas | Linhas placebo originais | Linhas sem sobreposição com o catálogo | Datas distintas dessas linhas | Comparações completas com controle disjunto elegível |
| ---: | ---: | ---: | ---: | ---: | ---: |
| ±3 dias | 683 | 14.572 | 1.026 | 6 | 495 |
| ±7 dias | 630 | 11.035 | 0 | 0 | 0 |
| ±14 dias | 512 | 7.928 | 0 | 0 | 0 |

A contagem de 1.026 inclui 22 linhas associadas a comparações sem efeito completo. As seis datas são 28, 29 e 30/11/2023, 19/12/2023, 02 e 03/01/2024. O teste de fevereiro, com janelas inteiras dentro da partição, tem zero placebo elegível sob esse critério mesmo em ±3 dias. O filtro anterior verificava se o centro placebo estava a até $w$ dias da referência concorrente. A regra adicionada verifica as duas janelas inteiras. As datas disjuntas dentro de uma combinação ainda podem ter autocorrelação e são reutilizadas entre combinações. Os percentis históricos continuam descritivos e calculados sobre a regra anterior.

O comando usa pandas para séries e tabelas, NumPy para os efeitos robustos, SQLite em leitura e Matplotlib para os gráficos. Ajuste `--janelas`, `--janela-principal`, `--inicio` e `--fim` para sensibilidade. Os novos campos estão em `controles_regionais.csv`, `comparacoes_regionais.csv`, `comparacoes_janela_principal.csv`, `resumo_eventos_por_regiao.csv` e na chave `suporte_controles_por_janela` do JSON.

```powershell
python -B .\scripts\validar_dataset_b.py --pasta .\dados_externos\dataset_b_v02
python -B .\tests\test_regional_v02.py

python -B .\scripts\avaliar_eventos_regionais.py `
  --eventos .\dados_externos\dataset_b_v02 `
  --banco .\outputs\analise_regional\regional.sqlite `
  --scores-regional .\outputs\ml_regional\experimento_01\pontuacoes_regiao_dia.csv `
  --saida .\outputs\integracao_eventos\regional_03_suporte_controles
```

A execução sobre o SQLite regional concluiu as 2.184 comparações, 33.535 linhas de controle e seis gráficos. Comparei as quatro tabelas com as de `regional_02` e confirmei igualdade exata dos valores nas colunas anteriores, após leitura dos CSVs. Recalculei o critério de distância separadamente para todas as linhas. O teste focal passou por execução direta e via pytest. Na descoberta padrão do pytest houve dois sucessos e uma falha de limpeza de SQLite no teste legado da v0.1. A execução direta desse teste legado passou. [Avaliador regional](../scripts/avaliar_eventos_regionais.py) · [Teste focal](../tests/test_regional_v02.py) · [Resumo da execução local](../outputs/integracao_eventos/regional_03_suporte_controles/resumo_regional.json)

## 4. Experimentos prioritários e critério de decisão

1. **Qualificar cobertura e calendário antes de escolher o modelo.** Reproduzir quantis e ausências de pacotes, sensores e intervalos por região, partição e dia da semana. Medir a autocorrelação das séries e dos resíduos, alterações de cobertura e representatividade dos serviços selecionados. Comparar resultados com o denominador atual, com sensor-horas quando apuráveis e em subconjuntos de cobertura estável. Registrar número de dias, regiões, eventos, datas distintas e grupos de datas sobrepostas. Em paralelo, registrar a primeira data pública verificável de cada atributo do Dataset B e a regra de inclusão em uma fonte de coleta sistemática.

2. **Comparar o Modelo 1 a referências robustas.** Usar persistência semanal, mediana móvel com 7 e 15 dias, e desvios robustos calculados apenas no passado. Comparar $\mathrm{IQR}/1{,}349$ e $1{,}4826\,\mathrm{MAD}$, fatores de escala calibrados para a distribuição normal, junto com a estabilização perto de dispersão zero. Avaliar o IF compartilhado, por região quando houver histórico e por serviço em painéis com suporte. Comparar alertas abruptos, persistência e composição por protocolo ou serviço em métricas próprias. Igualar o orçamento de alertas cruzando o limiar na validação e medir estabilidade do ranking por semente, volume de alertas, dispersão regional e desempenho quando houver revisão independente ou perturbações sintéticas com intensidade conhecida. Para sensibilidade inicial, testar 100, 250 e 500 árvores, $\psi$ em $\{64,128,256\}$ limitado pelo treino, e taxas operacionais de 1%, 3% e 5%. O parâmetro `contamination` desloca o limiar no treino, e `--max-treino` limita o total de registros usados no ajuste. Avaliar os cortes mínimos de cobertura histórica, os limites de seleção de portas e o histórico por serviço pela combinação de cobertura, estabilidade e custo. Serviços raros ou novos merecem relatório de cobertura próprio. [Liu, Ting e Zhou](https://ieeexplore.ieee.org/abstract/document/4781136) · [Documentação do IsolationForest](https://scikit-learn.org/stable/modules/generated/sklearn.ensemble.IsolationForest.html)

3. **Medir valor incremental em uma previsão regional a um dia.** Definir $y_{r,t}=\log(1+Y_{r,t}/E_{r,t})$ para região $r$ com exposição observável $E_{r,t}$ e prever o dia $t$ ao fechar $t-1$ UTC. A exposição observada em $t$ entra apenas na construção do alvo. Para uma fonte com data pública verificada e sem horário, liberar o atributo a partir do dia UTC seguinte com a regra de fuso registrada. Começar com regressão regularizada, que estima a relação entre atributos e o alvo contínuo. Usar poucos atributos de evento, começando por contagem de divulgações elegíveis nos últimos dias. Os quatro ajustes devem usar as mesmas linhas, datas, família e protocolo de escolha de hiperparâmetros.

   | Ajuste | Atributos além de calendário, região e histórico de tráfego |
   | --- | --- |
   | Estatístico | Nenhum |
   | Estatístico + IF | Escore IF e seus resumos disponíveis até $t-1$ |
   | Estatístico + eventos | Contexto documentado com disponibilidade verificável até $t-1$ |
   | Estatístico + IF + eventos | Escores e contexto elegíveis |

   Comparar também os quatro ajustes com a mediana móvel e a persistência sazonal. Definir o contraste principal como $\Delta=\mathrm{MAE}(\text{estatístico + IF})-\mathrm{MAE}(\text{estatístico + IF + eventos})$. Para cada dia, tirar a média das diferenças de perda absoluta nas mesmas regiões válidas. A média desses dias dá peso igual a cada data. A hipótese de ganho é $\mathbb E[\Delta]>0$. Os demais contrastes separam o ganho do IF e o ganho do contexto sem IF. Reportar erro absoluto, ganho absoluto e relativo, cobertura e variação entre partições. Fixar antes do teste a diferença mínima de interesse na escala log e sua interpretação em tráfego. Examinar IC para a diferença pareada com blocos de calendário sobre o painel inteiro. Tratar 3, 7 e 14 dias como candidatos de sensibilidade ao comprimento do bloco e avaliar se a autocorrelação residual e o pequeno número de blocos tornam a incerteza instável. Agregar e reamostrar datas mantém a dependência contemporânea entre regiões. Exigir ganho acima da diferença mínima de interesse e incerteza compatível com a direção do ganho. Um intervalo que abrange ganhos e perdas substantivos implica evidência inconclusiva. Um intervalo inteiramente dentro da faixa de efeitos desprezíveis sustenta ausência de ganho prático para o protocolo avaliado. O desenho mede valor preditivo no catálogo e período avaliados. [Tashman, validação fora da amostra](https://www.sciencedirect.com/science/article/pii/S0169207000000650) · [Künsch, bootstrap em blocos](https://doi.org/10.1214/aos/1176347265)

4. **Validar temporalmente sem usar o teste para escolher critérios.** Usar as datas de 2023/10/01 a 2023/11/15 no treino inicial e origens sucessivas entre 2023/11/16 e 2024/01/31 para desenvolvimento. Congelar a especificação, ajustar em dados anteriores a fevereiro e avaliar 2024/02/01 a 2024/02/29 como recorte histórico. Março fica como diagnóstico complementar devido à cobertura parcial. Calcular histórico, imputação, seleção de portas, escala e qualquer escore usado na previsão com o ponto de corte correto em cada origem. Para o ajuste híbrido em treino, gerar escores IF temporais fora do próprio ajuste ou usar um bloco de treinamento anterior ao ajuste híbrido, evitando diferença sistemática entre escores de treino e teste. Manter todas as regiões de uma data na mesma partição e, para análises de janelas, manter a janela de desfecho inteira na partição e agrupar eventos sobrepostos. Fevereiro já foi examinado em estudos exploratórios anteriores. Para confirmação independente, congelar casos e protocolo antes de verificar um novo período ou conjunto de eventos.

5. **Estudar associações retrospectivas em paralelo.** Usar efeitos e pré-tendências com janelas de ±3, ±7 e ±14 dias e registrar a perda de suporte. Dada a escassez de placebos estritos, considerar modelos de séries temporais com sazonalidade, tendência, concorrência de eventos e dependência residual. Para contagens, comparar Poisson com $\log E$ como offset e binomial negativa quando houver sobredispersão mensurável. Simulações nulas devem preservar dependência temporal e coincidências entre regiões, explicitando as condições de permutabilidade. Quando houver inferência para mais de uma hipótese, definir a família antes dos cálculos e ajustar, por exemplo, com Holm para controlar erro familiar. Estimar efeitos e intervalos e tratar os dois casos de serviço como estudos de caso. Introduzir classificação supervisionada somente com alvo definido independentemente dos eventos, exemplos avaliados separadamente e diversidade suficiente. [MacKinlay, estudo de eventos](https://www.bu.edu/econ/files/2011/01/MacKinlay-1996-Event-Studies-in-Economics-and-Finance.pdf) · [Bernal, Cummins e Gasparrini, séries temporais interrompidas](https://pmc.ncbi.nlm.nih.gov/articles/PMC5407170/) · [Holm, correção sequencial](https://www.ime.usp.br/~abe/lista/pdf4R8xPVzCnX.pdf)

## 5. Reorganização incremental

1. Fixar um caminho de execução PowerShell compatível com o Python 3.12, explicitar a dependência de joblib e registrar versões, parâmetros, semente, divisão UTC e hashes dos insumos em cada execução. Dar aos testes temporários fechamento explícito de SQLite e tornar os fixtures sintéticos autossuficientes. Tornar falha de nível um erro observável do orquestrador.
2. Corrigir MAD com lacunas e validar a paridade da cobertura entre escalas. Descrever em README a cadeia atual e os comandos históricos. Gerar o Experimento 4 completo em nova saída e registrar a cobertura por serviço.
3. Versionar as especificações comparativas em `config/` junto com a documentação de métodos e as tabelas de resultados. Extrair para `src/` apenas a lógica reutilizada pelos experimentos, preservando a interface dos comandos de `scripts/` com testes de regressão.
4. Catalogar experimentos históricos com a origem das entradas, artefatos e parâmetros. Migrar por etapa para `experimentos/` somente após conferir referências e reprodução. Aprovar cada eventual exclusão separadamente. A política de publicação precisa abranger PCAPs, bancos, ZIPs e resultados grandes ou sensíveis. [Regras atuais de exclusão do Git](../.gitignore)

