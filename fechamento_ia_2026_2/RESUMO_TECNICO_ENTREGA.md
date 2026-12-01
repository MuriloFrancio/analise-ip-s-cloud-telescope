# Cloud Telescope Dataset 3 — fechamento técnico v03.1

**Pronto com ressalvas documentadas.** A versão experimental da entrega sinaliza e caracteriza comportamentos incomuns no tráfego agregado de 26 regiões AWS. O Isolation Forest compartilhado, calibrado com histórico de cada região, produziu 35 alertas em 754 decisões de fevereiro de 2024. A principal evidência comparativa vem de intervenções sintéticas pareadas. Fevereiro participou do refinamento da configuração e permanece uma avaliação retrospectiva. [Auditoria](auditoria/resultados.json) · [Configuração congelada](configuracao_congelada.json)

## Objetivo e base observacional

O objetivo executado foi investigar como volume por sensor, dinâmica, composição por protocolo e concentração por porta ajudam a sinalizar dias incomuns no tráfego de fundo da Internet. O Marco 1 estabeleceu contratos de leitura e integração. O Marco 2 implementou o Isolation Forest, a referência de contagens NB2 e o catálogo experimental de episódios. Os Marcos 3 e 4 investigaram correspondências com eventos externos. As versões v01–v03 do Isolation Forest compararam atributos, referências temporais, estabilidade e casos regionais. A v03.1 encerra a auditoria técnica dessas evidências. [Marco 2, Fase 2.2](../marco_02/fase_22/relatorio_fase_22.md) · [Investigação v02](../investigacao_if_v02/ANDAMENTO_TECNICO.md) · [Investigação v03](../investigacao_if_v03/ANDAMENTO_TECNICO.md) · [Integrador exploratório](../marco_04/integrador_regional_osaka/relatorio_integrador_regional.md)

| Unidade e período | Cobertura verificada |
| --- | --- |
| Dia civil UTC × região AWS, escopo TOTAL IPv4 | 26 regiões, 01/10/2023 a 04/03/2024 |
| Grade histórica | 4.056 dias–região, 3.972 com captura e 84 lacunas |
| Exposição agregada | 22.731 sensor-dias identificados e 541.251.661 pacotes na série TOTAL do contrato local |
| Desenvolvimento | 01/12/2023 a 31/01/2024 |
| Avaliação retrospectiva | 01 a 29/02/2024 |
| Cobertura posterior | Quatro datas de março, com 15 das 26 regiões observadas no último dia |

A exposição é a contagem de sensores identificados no dia. A taxa é pacotes divididos por essa exposição quando disponível. A cobertura de captura e a contagem de pacotes têm campos distintos. O nível diário permite investigar composição e intensidade agregadas. A exposição ainda pode variar entre dias com o mesmo número de sensores, pois essa medida não registra tempo efetivo de captura nem a composição integral da infraestrutura. Os recortes TCP, UDP e ICMP do dashboard preservam seus resultados históricos. O candidato congelado e os resultados principais abaixo se referem ao escopo TOTAL. [Contratos de séries](../marco_02/fase_21/series_contrato.csv) · [Cobertura por região e período](../investigacao_if_v03/regional/comparativo_regional.csv) · [Gráfico de cobertura](../investigacao_if_v03/regional/cobertura_integral.png)

## Atributos, treinamento e regra de decisão

| Família | Atributos da floresta ABC |
| --- | --- |
| A · intensidade | `log_taxa` = log1p(pacotes por sensor) |
| B · dinâmica | `delta_log_dia`, diferença em relação ao dia civil anterior. `dispersao_log_7`, desvio-padrão amostral dos sete dias anteriores, mínimo de cinco valores. `desvio_log15`, diferença em relação à mediana dos 15 dias anteriores, mínimo de dez valores. |
| C · composição e concentração | `prop_udp`, `prop_icmp`, como frações do TOTAL. `hhi_tcp` e `hhi_udp`, soma dos quadrados das frações de pacotes por porta de destino válida dentro do protocolo. |

O desenho principal reaproveita a floresta histórica `calibracao_28d`, com um ajuste compartilhado pelas regiões por bloco, 100 árvores, semente 42, `max_samples=auto` com teto de 256 e `max_features=1.0`. O treino é expansivo, com mínimo de 14 datas e sem intervalo adicional entre partições. O treino termina antes da reserva, e a reserva antecede o início do bloco avaliado. Em fevereiro, os blocos foram 1–14, 15–28 e 29. Em cada bloco, a decisão usa a distribuição dos escores da própria região nos 28 dias civis anteriores. Escores maiores são mais incomuns segundo a floresta. [Implementação dos atributos](../../cloud_telescope/deteccao/atributos.py) · [Configuração de origem](../investigacao_if_v02/decisao_configuracao.json) · [Cortes e suporte regional](../investigacao_if_v03/regional/cortes_regionais.csv)

Para um escore observado \(s\) e \(n\) escores regionais de reserva \(s_i\), a cauda empírica corrigida é \(p=(1+\sum_i\mathbf{1}[s_i\ge s])/(n+1)\). O alerta exige \(p\le 0{,}05\); empates são contados na cauda. Com 14 valores, a menor cauda corrigida é \(1/15=6{,}67\%\). Para que 5% seja atingível são necessários pelo menos 19 valores; abaixo disso, o escore disponível é preservado e a decisão fica ausente. P5 define a regra experimental e sua frequência nominal tem garantia limitada pela dependência temporal e pela mudança de distribuição. A reserva conjunta da mesma floresta oferece uma referência entre regiões, e AB fica como alternativa de intensidade e dinâmica. [Calibração e regras](../investigacao_if_v02/ANDAMENTO_TECNICO.md) · [Distribuições de cauda e disponibilidade](../investigacao_if_v02/calibracao/resumo_natural.csv)

## Comparações quantitativas

No piloto de `me-central-1`, o escore subiu em 323 de 372 dias alterados pareados, com tolerância de 1e−12. A menor cauda conjunta foi 12,91%. Com árvores e escores fixos, a troca da reserva empírica conjunta de 14 dias pela regional elevou as recuperações de 0/132 para 28/132, com 0/132 alertas nas janelas originais nas duas políticas. O contraste mostrou que a referência de cauda limitava a decisão naquele piloto. Sob a regra +1 e P5, a reserva regional de 14 dias carece de resolução. A comparação principal de fevereiro mantém as árvores ABC28 fixas. [Diagnóstico do piloto](../investigacao_if_v02/calibracao/diagnostico.json) · [Contrastes com as mesmas árvores](../investigacao_if_v02/calibracao/contrastes_mesma_floresta.csv)

Coorte comum TOTAL em fevereiro, P5. Cada desenho tem 3.432 intervenções pareadas em 29 datas de início. Recuperação significa pelo menos um alerta na janela modificada. A coluna de originais aplica a mesma regra às janelas correspondentes, cuja condição natural é desconhecida. O ganho líquido por data é a média, entre datas de início, da diferença de recuperação entre janelas modificadas e originais. Os intervalos usam blocos temporais de sete dias, com quatro blocos disjuntos observados. As 754 decisões naturais formam um denominador distinto.

| Isolation Forest e reserva | Recuperadas / 3.432 | Originais alertadas / 3.432 | Ganho líquido por data, IC95% | Alertas naturais / 754 |
| --- | ---: | ---: | ---: | ---: |
| ABC compartilhado, conjunta de 14 dias, empírica | 233 | 175 | 1,58 p.p. [0,91; 2,71] | 30 |
| AB compartilhado, conjunta de 14 dias, empírica | 571 | 263 | 8,73 p.p. [7,78; 9,76] | 33 |
| ABC por região, local de 14 dias, empírica | 1.310 | 961 | 10,64 p.p. [8,76; 12,91] | 127 |
| ABC compartilhado, local de 14 dias, empírica | 970 | 509 | 13,33 p.p. [12,40; 14,12] | 58 |
| **ABC compartilhado, regional de 28 dias, +1** | **605** | **331** | **8,23 p.p. [7,00; 9,42]** | **35** |

Na mesma floresta ABC28 com +1, a reserva conjunta recuperou 337/3.432 intervenções e sinalizou 262/3.432 originais, com 41/754 alertas naturais. A reserva regional recuperou 605/3.432 e sinalizou 331/3.432 originais, com 35/754 alertas naturais. A diferença pareada do ganho líquido por data foi **+6,22 p.p. [5,06; 7,61]**. Fora da região piloto, foram +6,15 p.p. [5,01; 7,60], em 3.300 pares. Em desenvolvimento, a diferença na rede obteve +0,93 p.p. [−0,75; 2,20]. Contra o AB, o candidato teve diferença de −0,49 p.p. [−1,91; 1,27] em fevereiro. A escolha preserva composição e concentração, resolve a limitação de cauda local de 14 dias e mantém uma floresta por bloco. O contraste com AB deixa em aberto qual desenho tem maior recuperação líquida geral. [Coorte comum](../investigacao_if_v02/candidato/comparacao_coorte_comum.csv) · [Contrastes entre configurações](../investigacao_if_v02/candidato/contrastes_coorte_comum.csv) · [Contrastes de reserva](../investigacao_if_v02/calibracao/contrastes_mesma_floresta.csv)

No ABC28 regional, o ganho sintético por data variou entre aumento (+18,99 p.p.), redução (+17,68), persistência (+15,17), composição (+4,55) e concentração (+3,46). A rampa teve +4,52 p.p. com IC95% [−0,61; 5,54]. A participação de serviço apresentou +0,11 p.p. [0,00; 0,34]. Esses resultados delimitam os comportamentos simulados que a configuração consegue recuperar e indicam pouca separação, no TOTAL, para mudanças específicas de serviço. [Coorte por tipo de intervenção](../investigacao_if_v02/candidato/comparacao_coorte_comum.csv)

Na Fase 2.2, o detector IF histórico da época e a NB2 concordaram em 9 alertas simultâneos e 662 dias–região sem alerta de nenhum método. Houve 21 alertas apenas do IF e 62 apenas da NB2 no TOTAL, em 754 chaves comuns de fevereiro. A NB2 usa contagens e exposição, com variância \(\mu+\alpha\mu^2\). Esse cruzamento pertence à configuração histórica da Fase 2.2. A configuração principal v03.1 tem uma política de decisão regional posterior. [IF × NB2 da Fase 2.2](../marco_02/fase_22/comparacao_if_nb2.csv) · [Ajustes NB2](../marco_02/fase_22/ajustes_nb2.csv)

## Resultados nas 26 regiões

| Período | Chaves esperadas | Escores | Decisões | Alertas |
| --- | ---: | ---: | ---: | ---: |
| Dezembro e janeiro | 1.612 | 1.568 | 1.522 | 107 |
| Fevereiro | 754 | 754 | 754 | 35 |

Em desenvolvimento, faltaram 44 escores e outras 46 decisões por suporte regional insuficiente apesar do escore disponível. As duas janelas somaram 142 dias–região alertados e caracterizados. Em fevereiro, cada região teve 29 decisões.

| Alertas em fevereiro, semente 42 | Regiões AWS |
| ---: | --- |
| 7 | ap-northeast-2 |
| 5 | ap-south-1 |
| 4 | ap-southeast-2, eu-west-1, us-west-1 |
| 3 | ap-southeast-3, eu-south-2 |
| 1 | ap-east-1, ap-northeast-1, ap-northeast-3, us-east-2, us-west-2 |
| 0 | af-south-1, ap-south-2, ap-southeast-1, ca-central-1, eu-central-1, eu-central-2, eu-north-1, eu-south-1, eu-west-2, eu-west-3, me-central-1, me-south-1, sa-east-1, us-east-1 |

Em **32 dos 35 alertas** de fevereiro, pelo menos um descritor excedeu estritamente o percentil 95 das magnitudes anteriores da própria região, em janela de 28 dias com mínimo de 19 valores. Os descritores cobrem intensidade, dinâmica, composição e concentração por protocolo. A coorte inteira teve 222 dias–região com algum extremo descritivo. As medidas compartilham parte dos dados usados pelo Isolation Forest, de modo que o cruzamento descreve os alertas. [Caracterizações e margens](../investigacao_if_v03/regional/alertas_caracterizados.csv) · [Perfil das 26 regiões](../investigacao_if_v03/regional/comparativo_regional.csv) · [Gráfico regional](../investigacao_if_v03/regional/comparativo_fevereiro.png)

**Estabilidade.** Nas mesmas 754 chaves, as sementes 42, 711 e 2027 sinalizaram 35, 44 e 41 alertas. Foram 694 sem alerta em qualquer semente e 24 alertas nas três sementes. As 36 divergências se dividem em 24 chaves alertadas por uma única semente e 12 por duas. A mediana entre regiões das medianas pareadas de Spearman dos escores foi 0,807, com mínimo regional de 0,236. O Jaccard mediano foi 0,667 nas 13 regiões com pelo menos uma união de alertas não vazia. A estabilidade do ordenamento dos escores e a repetição da decisão perto do corte são propriedades distintas. [Auditoria da estabilidade](../investigacao_if_v03/estabilidade/resumo.json) · [Comparações regionais](../investigacao_if_v03/estabilidade/resumo_regional.csv) · [Margens e cruzamentos](../investigacao_if_v03/estabilidade/cruzamento_escore_corte.csv)

## Casos para a apresentação

Os oito alertas e dois controles preservam os estratos da investigação v03. As medianas de referência usam os 15 dias anteriores. A sensibilidade substitui uma família de atributos por vetores de dias doadores anteriores, com árvores e reserva fixas. Ela mede a dependência da decisão em relação ao vetor substituído, sob correlação entre atributos.

- **V01, Osaka, `ap-northeast-3`, 05/02/2024.** Foram 153.578 pacotes e cinco sensores, ou 30.715,6 pacotes por sensor, 39,46% abaixo da mediana de 50.736,6. O UDP passou de uma mediana de 14,13% para 25,79% e o ICMP de 6,55% para 12,87%. A porta UDP/5100 concentrou 93,76% dos UDP com porta válida. O HHI UDP foi 0,8791, ante mediana de 0,8484. Escore de 0,681174, borda de 0,680864, cauda de 1/29, alerta em duas sementes e ausência de alerta AB. A substituição suprimiu a decisão em 28/28 doadores na dinâmica, 27/28 na composição, 21/28 no HHI e 6/28 no nível. [Gráfico V01](casos/graficos/V01.png) · [Sensibilidade](casos/sensibilidade_resumo.csv) · [Participação UDP/5100](casos/porta_lider_osaka.csv)
- **V02, Seul, `ap-northeast-2`, 16/02/2024.** Foram 327.191 pacotes e oito sensores, ou 40.898,9 pacotes por sensor, 138,63% acima da mediana de 17.138,8. O ICMP representou 46,15%, ante mediana de 3,82%. O escore foi 0,611242, a borda 0,554316 e a cauda 1/29. A data integra uma sequência observada de seis alertas. As três sementes e o AB sinalizaram a data. A substituição da composição suprimiu a decisão em 25/28 doadores. [Gráfico V02](casos/graficos/V02.png) · [Fichas](casos/casos.csv)
- **V09, controle em `ap-east-1`, 26/02/2024.** Foram 304.185 pacotes e cinco sensores, ou 60.837 pacotes por sensor, 208,92% acima da mediana de 19.693,2. O escore 0,499594 ficou abaixo da borda 0,563142, com cauda 4/29. O AB sinalizou a data e as três sementes do ABC28 regional devolveram decisão sem alerta. O caso ilustra a diferença entre um aumento isolado da taxa e um alerta multivariado. [Gráfico V09](casos/graficos/V09.png) · [Descritores corrigidos](casos/atributos.csv)

A análise de acontecimentos realiza outra comparação, com datas documentadas, escopo observável e placebos. Em Osaka, um dos dois acontecimentos com janela primária completa em TOTAL coincidiu com um episódio do IF histórico. A auditoria do integrador registrou zero casos com episódio, janela completa e compatibilidade técnica de escopo reunidos. A alteração descrita em V01 caracteriza a série regional. Os controles do integrador e a disponibilidade de indicadores sustentam somente uma leitura exploratória da coincidência com acontecimentos. [Resumo do integrador](../marco_04/integrador_regional_osaka/resumo_integrador.json) · [Placebos de Osaka](../marco_04/integrador_regional_osaka/resultados_placebo.csv)

## Correção, testes e reprodução

- A v03.1 eliminou 20 linhas duplicadas em `atributos.csv`, deixando 160 chaves únicas (10 casos × 16 descritores). As 20 medianas de UDP e ICMP voltaram a ser escalares numéricos e foram recalculadas do contexto. Os outros campos das fichas coincidiram exatamente, incluindo escores, cortes, caudas e decisões. A auditoria verificou os 10 CSVs. Entre os 20 produtos CSV e PNG, apenas `atributos.csv` e `casos.csv` mudaram. Uma geração em diretório temporário reproduziu os 20 produtos e o resumo byte a byte, pontuando os modelos existentes. [Fichas](casos/casos.csv) · [Reprodução assinada](auditoria/reproducao_casos.json) · [Código corrigido](../../experiments/investigacao_if_v03/casos.py)
- **218 testes automatizados aprovados.** A regressão inclui unicidade de chaves, tipos de medianas e rejeição de entradas ambíguas, além das verificações anteriores de contratos e operação. A reprodução v03 de oito CSVs de estabilidade foi preservada e conferida por hash. Os testes verificam integridade e comportamento do código. O desempenho científico é tratado pelos contrastes de intervenções e pela investigação das observações naturais. [Regressão](regressao.txt) · [Manifesto v03](../investigacao_if_v03/manifesto.json) · [Manifesto v03.1](manifesto.json)
- O dashboard abriu localmente no Microsoft Edge. A auditoria cobriu 130 combinações de 26 regiões por cinco períodos, 754 decisões e 35 alertas abertos em fevereiro. Conferiu séries, escores, cortes e contexto e distinguiu captura ausente, reserva insuficiente, escore ausente, data fora da avaliação e decisão sem alerta. O painel lê os agregados e escores assinados. Os CSVs corrigidos são fichas de investigação independentes dessa interface. [Dashboard local](../investigacao_if_v03/dashboard/index.html) · [Verificação no Edge](verificacao_dashboard.json)

Execute na raiz do projeto, usando os artefatos históricos e as versões registradas no manifesto. A verificação do dashboard requer Edge instalado. Os comandos reutilizam os modelos publicados.

```powershell
python -B -m experiments.fechamento_if_v03_1.verificar_dashboard
$tmpIF = Join-Path ([IO.Path]::GetTempPath()) ('ct_if031_' + [guid]::NewGuid().ToString('N'))
python -B -m pytest -q -p no:cacheprovider --basetemp $tmpIF tests experiments/validacao_if_v01 experiments/investigacao_if_v02 experiments/investigacao_if_v03 experiments/fechamento_if_v03_1 |
    Tee-Object -FilePath outputs/fechamento_ia_2026_2/regressao.txt
python -B -m experiments.fechamento_if_v03_1.auditoria --reproduzir-casos
```

## Limitações que acompanham o fechamento

Fevereiro esteve disponível durante o refinamento do desenho. A pequena janela de março e suas lacunas deixam em aberto a validação temporal independente. Os intervalos sintéticos têm poucos blocos disjuntos, e as regiões observadas na mesma data compartilham dependências. A reserva móvel pode incorporar mudanças persistentes. As três sementes preservaram parte dos alertas e divergiram em 36 chaves. Os casos foram escolhidos para representar estratos da investigação, o que limita extrapolações a partir deles.

A coleção carece de rótulos naturais independentes para estimar precisão, sensibilidade ou proporção de falsos alertas. Originais pareados podem conter tráfego incomum. A agregação regional diária e a cobertura de indicadores limitam a associação de alertas a incidentes. Para a disciplina, a conclusão é a viabilidade da triagem não supervisionada e da caracterização regional, com ganho de recuperação sintética documentado sob condições específicas e correspondências externas exploratórias. Os testes, as fontes assinadas e a reprodução sustentam o fechamento experimental desta entrega. [Resultados auditados](auditoria/resultados.json) · [Limites e configuração](configuracao_congelada.json)
