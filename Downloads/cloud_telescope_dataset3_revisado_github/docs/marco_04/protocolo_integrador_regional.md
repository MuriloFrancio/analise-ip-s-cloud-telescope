# Integrador regional · protocolo experimental v1

O módulo reutiliza as séries do contrato, as publicações IF/NB2, o catálogo de episódios e as operações matemáticas da Fase 4.2. O piloto de desenvolvimento usa Osaka como destino AWS. Os 15 acontecimentos e 19 fontes do planejamento regional formam o universo documental do piloto. O viés retrospectivo e a sobreposição com análises anteriores limitam os resultados a desenvolvimento. O caso IPv4 anterior serve apenas como verificação técnica negativa no seu próprio escopo.

```mermaid
flowchart LR
  R[Região AWS e configuração] --> A[Séries, exposição, IF, NB2 e episódios]
  R --> B[Acontecimentos, fontes e datas documentadas]
  A --> C[Interseção de janelas com episódios]
  B --> C
  A --> D[Efeitos e controles]
  B --> D
  C --> E[Tabelas e relatório]
  D --> E
```

## Contratos

| Entidade e chave | Campos, tipos e unidade | Proveniência e ausências |
| --- | --- | --- |
| Série, região × dia × escopo | Dia civil UTC, escopo canônico, inteiros de pacotes e sensores identificados, taxa diária em pacotes/sensor, valores reais de escores e referências | SQLite e publicações congeladas. Dia sem sensor ou medida indisponível é nulo. Zero observado requer exposição. |
| Episódio, episodio_id | Datas civis UTC fechadas, escopo, duração em dias, direção, escores e versão | Catálogo experimental do Marco 2. Dias efetivamente sinalizados vêm da grade IF de origem. |
| Evento documental, evento_id | Fonte, categoria, relação com país, data principal e datas documentadas alternativas, qualidade, indicadores e respectivos papéis | Planejamento regional e v03, sem merge por semelhança textual. Data de relato e de ocorrência têm papéis distintos. Intervalo vago sem dia confirmado permanece no inventário. |
| Avaliação, evento × âncora × região × escopo × horizonte | Campos de cobertura, contagens pré/pós, Δ, medidas IF/NB2 e evidências | Um vínculo ou contraste pode ser conhecido mesmo com alguma outra dimensão indisponível. Tipos de data iguais no mesmo dia compartilham a avaliação. |
| Vínculo, avaliação × episodio_id | Interseção fechada, distância assinada ao início, distância mínima até dia IF, situação antes/durante/depois | Intervalo e dia efetivamente sinalizado são medidas distintas. |
| Controle, avaliação × data de referência | Cobertura e estados, efeito, decisão IF/NB2, recorrência documental e pertença a alternativas | Mesma região e mesmo escopo. Datas e seus intervalos podem se repetir entre avaliações. |

Os escopos usados são TOTAL, TCP, UDP, ICMP e todos os serviços já publicados para a região, sem seleção por intensidade de tráfego. A data principal é determinada por natureza e precisão documental. Disponibilidade de IF e de série é avaliada depois de fixar a seleção documental, sem usar alertas. Eventos de contexto nacional recebem elegibilidade sem exigência de IP ou porta. As dimensões temporal, estatística e técnica têm resultados independentes. Porta de configuração e protocolo explicitado são compatibilidades parciais, e origem ou aplicação exigem granularidade própria.

## Matemática e calendário

Horizontes ±3, ±7 e ±14 dias. ±7 é a referência herdada. O contraste usa w dias antes e depois. O dia zero fica separado. A operação é a mediana de log(1 + pacotes/sensor) depois menos a mediana antes. A série descritiva registra pacotes e sensores-dia dos lados, zeros e ausências. IF e NB2 mantêm suas próprias coberturas. O escore IF expressa intensidade no detector, e a NB2 expressa expectativa condicional do agregado.

Placebos usam mesmo dia da semana, mesma região e escopo, até 42 dias e janelas fechadas sem interseção com a janela principal ou outra âncora válida do próprio evento. Outras referências documentais entram em diagnósticos de concorrência. O protocolo preserva sensibilidades por mês, mesma carga de eventos, ausência de concorrentes e mesma exposição, quando houver suporte. Exposição registra sensor identificado, sem medição de horário ligado.

Frequência descritiva requer pelo menos dois centros com janela IF completa. A faixa q10–q90 exige quatro contrastes válidos e descreve as referências observadas. Destaque além da faixa só recebe suporte estável com pelo menos uma janela alternativa de mesmo sinal e sem inversão em janelas avaliáveis. O suporte do contraste inclui controles de ambos os lados e pelo menos duas janelas disjuntas. O efeito condicional usa 499 reamostragens de blocos móveis de três dias em cada lado quando cabem no mínimo dois blocos. Janelas disjuntas podem compartilhar tendência e autocorrelação. Valores-p e interpretações causais ficam fora desse desenho.

O contraste de frequências G emparelha cada acontecimento ou data com sua própria referência de calendários. Os pesos por evento e por dia UTC são relatados separadamente. Dentro de uma data, eventos compartilham a observação e usam a média das respectivas referências. Os escopos permanecem em tabelas separadas. A massa de TOTAL e seus protocolos pode compartilhar episódios, alertas e pacotes.

## Estudos de caso e transferência

Exemplos são escolhidos automaticamente por estados de evidência, com ordem estável por data, evento e escopo, incluindo coincidência sem destaque, ausência e documentação técnica quando houver. A regra não avalia magnitude para escolher a ilustração. Os CSVs mantêm todos os casos.

A transferência requer catálogo documental próprio do destino, preparado com as mesmas regras antes de abrir resultados da região. A ordem de regiões já registrada pelo piloto contextual dá uma fila reproduzível para o próximo protocolo, com justificativas de eventual inelegibilidade. A execução em Osaka valida operação e reprodução. Uma nova execução passará por validação independente de resultados, com as mesmas definições e sem reajuste retrospectivo.
