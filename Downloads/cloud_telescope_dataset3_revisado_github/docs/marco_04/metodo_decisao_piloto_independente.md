# Regra quantitativa do piloto independente

A hipótese congela a âncora documental, o destino AWS, o escopo observável e a direção antecipada se houver fundamento. A unidade primária é o recorte desse mesmo escopo, com janela de sete dias de cada lado. Os horizontes de três e catorze dias permanecem sensibilidades. Proximidade de episódio IF e sinalização NB2 são contextos separados e dependem da cobertura do respectivo método.

## Efeito e exposição

Para cada dia válido, a taxa é `T = pacotes / sensores identificados`, em pacotes por sensor identificado no dia. Zero com cobertura válida e exposição positiva constitui observação. Exigimos `w` dias válidos antes e `w` depois de `d`, sem comprimir lacunas. O dia `d` é mostrado separadamente. O contraste `Δ = mediana(log1p(T_pos)) − mediana(log1p(T_pre))` usa todos esses dias. `expm1(Δ)` descreve a razão menos um entre os níveis transformados de volta. As tabelas incluem os limites fechados da janela, a cobertura e o resumo dos sensores por lado.

Apresentamos os quantis 2,5% e 97,5% de 499 reamostragens em blocos móveis de três dias em cada lado, com semente fixa e pelo menos dois blocos completos por lado. É uma descrição condicional à janela e ao esquema de reamostragem, com poucos blocos. O desenho não estima incerteza causal.

## Calendário de referência

A mesma série fornece os centros placebo do mesmo dia da semana, com distância de até 42 dias do alvo. Excluímos centros cuja janela fechada `[c−w, c+w]` intersecte uma janela fechada de qualquer âncora registrada do próprio acontecimento. Calculamos os efeitos com a mesma exigência de cobertura. Cada centro válido entra uma vez. Os quantis 10, 50 e 90 usam interpolação linear e exigem pelo menos quatro centros válidos distintos.

Mostramos controles de ambos os lados cronológicos e a diferença de suas medianas dos efeitos placebo. As sensibilidades preservam mesmo mês, mesma carga de concorrentes, mesma carga no escopo exato, ausência de concorrentes documentados e igualdade das medianas de sensores em cada lado. Contamos concorrentes pelo identificador documental distinto, com referência a até `2w` dias do centro. Escopo de competição exige documentação explícita no mesmo escopo. A janela local e a estratificação ajudam a diagnosticar tendência e concorrência temporal. Mudanças rápidas ou controles escassos podem impedir comparabilidade.

Janelas placebo podem compartilhar observações. Com mesma largura, a seleção gulosa pelo fim mais cedo acha o conjunto máximo de intervalos fechados mutuamente disjuntos, com desempate cronológico. A cardinalidade mostra quanto o suporte pode cair após remover reutilização de dias. Autocorrelação ainda pode ligar blocos separados. Os quantis são referências descritivas do calendário, sem valor-p nem taxa nominal de falso positivo.

## Classificação

- **Indeterminado** se a janela primária ou a referência de quatro controles faltar, ou se a comparação não distinguir a hipótese. Um efeito dentro da faixa sem sinal adicional é registrado como sem excesso documentado.
- **Suporte específico** se a hipótese prévia tem fundamentação técnica específica e observável e o efeito passa estritamente a cauda na direção prevista, com o sinal correspondente. Exigimos controles em ambos os lados, pelo menos duas janelas placebo disjuntas e sinal igual em pelo menos um horizonte secundário válido, sem inversão observada.
- **Evidência contrária** com fundamento específico ou parcial se os mesmos guardas de calendário e estabilidade acompanham efeito que passa a cauda com sinal oposto ao registrado. Esse resultado se refere à hipótese de alteração do tráfego observado no escopo congelado.
- **Compatibilidade parcial** se o efeito concorda com a direção registrada e passa a cauda, mas a especificidade ou robustez fica aquém da regra acima. Um efeito dentro da faixa só entra aqui com evidência adicional independente no sentido registrado.
- **Somente temporal** se há alteração incomum ou alerta próximo observável, comparável em calendário, sem fundamento técnico aplicável à hipótese.

Um detector e uma segunda estatística derivados do mesmo tráfego não são evidência independente. O alcance documental do acontecimento não identifica a origem dos pacotes. A ausência de cobertura IF fica distinta da ausência de alerta.
