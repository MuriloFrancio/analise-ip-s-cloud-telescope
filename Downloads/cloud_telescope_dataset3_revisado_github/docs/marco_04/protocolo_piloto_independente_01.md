# Protocolo do piloto independente 01

## Unidade e ordem

O estudo usa um evento, um dia civil de referência, uma região AWS de destino e um escopo técnico primário. A auditoria e o sorteio podem ler metadados das 26 regiões. A medição consulta a região sorteada. O registro de seleção deve verificar o universo, as exclusões e a semente. A hipótese, seus documentos e a regra quantitativa são congelados antes da primeira leitura do tráfego, pontuações ou episódios deste caso. As Fases 4.1 e 4.2 e os Marcos 1–3 são publicados de entrada.

A independência aqui se refere à seleção sem uso da intensidade, de anomalias ou de resultados de associação. A coleta histórica já foi usada nos marcos anteriores. O sorteio e a escolha documental reduzem a seleção por resultado e preservam a necessidade de validação prospectiva ou em período reservado.

## Medição

Para cada dia UTC d, calcula-se T(d) = pacotes / sensores identificados. A exposição registra presença do sensor no dado agregado. Tempo ligado, intervalos de observação dentro do dia e mudanças na composição do conjunto de sensores podem afetar a série. Dia sem sensor permanece ausente. Zero observado é válido.

Para uma janela w e uma data âncora a, Δ(w) é a mediana de log(1 + T) nos dias a+1 a a+w menos a mediana nos dias a−w a a−1. O dia a fica separado. A janela principal de 7 dias é herdada do Marco 3. As janelas de 3 e 14 dias medem sensibilidade. A análise descritiva da diferença transformada e da taxa em escala original é publicada junto com os números de dias válidos e as medianas de exposição. Um intervalo descritivo por reamostragem de blocos de três dias requer pelo menos dois blocos em cada lado. Cada lado é reamostrado em separado, sem atravessar a âncora. A largura não representa incerteza causal nem cobre deriva fora da janela.

## Referências temporais

Controles usam a região e o escopo primários, o mesmo dia da semana, distância de até 42 dias e janelas fechadas que não se sobrepõem à janela de interesse nem às demais referências documentais do próprio evento. A exposição e o tráfego são observáveis durante toda a janela de cada controle válido. O balanceamento temporal é avaliado por lado da âncora. As tabelas registram exposição, eventos concorrentes em cada janela, controles com carga documental semelhante, controles com exposição igual e controles de mesmo mês, quando existentes. As comparações secundárias não substituem a análise principal.

Com quatro ou mais datas alternativas completas, calculam-se os quantis empíricos q10, mediana e q90 dos efeitos placebo. São referências descritivas. Publicamos o total de datas únicas, o número máximo de janelas de controle disjuntas e a distribuição por lado. Janelas sobrepostas reutilizam dias de tráfego. Mesmo janelas disjuntas podem compartilhar tendência ou dependência serial. A seleção por dia da semana e proximidade segue lógica de comparabilidade temporal, com as limitações de uma única âncora retrospectiva. [Janes, Sheppard e Lumley](https://pubmed.ncbi.nlm.nih.gov/15546133/)

## Interpretação

Um efeito na direção registrada e além da cauda relevante pode sustentar compatibilidade técnica, condicionada à documentação, à observabilidade do escopo e à estabilidade. Suporte específico ou evidência contrária exigem ao menos um horizonte secundário com o mesmo sinal da janela principal, ausência de inversão nos horizontes avaliáveis, controles em ambos os lados e no mínimo duas janelas de controle disjuntas. A comparação fica indeterminada quando falta cobertura ou o mínimo de controles. Um efeito dentro da faixa de controles expressa falta de excesso específico com os dados do recorte. Proximidade de um episódio em escopo mais amplo permanece descritiva. 

As pontuações do Isolation Forest são lidas da versão operacional congelada, com escopo e calendário explícitos. Um episódio no agregado do protocolo não identifica a porta. A NB2 vem das referências publicadas e a origem operacional ou histórica é preservada. Detector e NB2 compartilham o tráfego. A evidência documental externa estabelece o acontecimento e seu escopo técnico publicamente descrito. Para ligar o tráfego ao acontecimento por outra fonte seriam necessários indicadores temporalmente validados e observáveis no dado analisado. IPs aparentes e prefixos IPv4 /24, quando disponíveis, são reportados no agregado regional.

## Entrega

O caso reúne o sorteio, a hipótese, a série de uma região, as referências, a lista de episódios, as tabelas de efeitos e controles, o relatório e os gráficos. O manifesto registra versões e hashes das entradas, do código e das saídas. A reprodução repete o caso congelado em um destino temporário. A execução encerra após o estudo desta região.
