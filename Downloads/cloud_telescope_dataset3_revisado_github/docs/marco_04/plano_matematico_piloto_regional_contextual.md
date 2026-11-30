# Plano matemático do piloto regional contextual

O piloto avalia a observabilidade de impactos externos no tráfego de fundo recebido pela região AWS sorteada. O sorteio, as fontes, as hipóteses, a fila dos casos e os parâmetros ficam registrados antes da leitura de contagens, taxas, escores, episódios ou efeitos. A preparação pode consultar o catálogo documental e a disponibilidade binária de cobertura por região, dia e escopo.

## Unidade de análise e elegibilidade documental

A unidade primária é um evento, uma âncora, um escopo e a região AWS sorteada. A chave é `regiao_aws, evento_id, data_ancora_utc, tipo_ancora, escopo_primario`. O registro conserva `classe_geografica, origem_fonte, classe_hipotese, direcao_prevista, marcador_documental, mecanismo, limite_de_observabilidade` e o identificador do grupo documental. A hora com fuso explícito é convertida para UTC. Uma data civil sem hora mantém a precisão declarada. Um intervalo multidiário sem marcador datado e pertinente fica no contexto.

Escolher a âncora compatível com o mecanismo, com preferência pela ocorrência ou pelo início do impacto atestado quando a hipótese diz respeito ao acontecimento físico. Uma hipótese sobre divulgação ou anúncio usa a publicação datada pertinente e explicita esse mecanismo. Descoberta posterior, primeira disponibilidade pública, ocorrência, divulgação e inclusão KEV conservam campos apartados. Documentação adicional pode confirmar ou qualificar o mesmo evento.

A classe `local_documentado` exige fonte verificável que situe a ocorrência, o alvo ou o impacto no país do destino AWS. A sede do fornecedor isoladamente é contexto. Registros `global_contextual` e geografia indeterminada ficam em estrato próprio. A coincidência geográfica ao nível nacional permite formular uma hipótese de observação, com o município ou a área afetada conservados na ficha. Identificar `ap-northeast-3` como Osaka, Japão, caracteriza o destino dos sensores. A origem aparente exige dimensão histórica própria e a ligação a um serviço exige a granularidade conjunta necessária. [Regiões oficiais da AWS](https://docs.aws.amazon.com/global-infrastructure/latest/regions/aws-regions.html)

## Fila prévia de hipóteses

1. **Direta.** A fonte identifica a entidade técnica ou o escopo exato observável e descreve um mecanismo que pode alterar a medida no destino escolhido. A documentação indica um marcador temporal verificável. Para uma hipótese por porta, protocolo e porta explícitos precisam coincidir com a série de destino. Evidência de IP ou bloco requer o grão de medição correspondente.
2. **Parcial.** Há mecanismo de rede, marcador datado e vínculo geográfico documentados. A evidência alcança um agregado como `TOTAL` ou um protocolo explicitamente mencionado, com cobertura apenas parcial da implicação técnica. Interrupção de conectividade confirmada em área do país do destino pode sustentar uma hipótese bilateral em `TOTAL` quando a direção líquida no telescópio permanece aberta. A ficha explicita o elo não observado entre a área afetada e o destino AWS.
3. **Contextual.** Há acontecimento verificável e data, com mecanismo de tráfego, escopo técnico ou vínculo geográfico insuficientes para uma hipótese específica. A descrição contextual pode usar `TOTAL` e fica em estrato separado.

A fila ordena primeiro pela classe acima, depois pela precisão da âncora pertinente em ordem de instante verificável, instante aproximado com dia confirmado, dia verificável e intervalo. Persistindo empate, vêm a fonte primária direta sobre o fato, o vínculo geográfico documentado mais específico, a data UTC ascendente e o identificador estável ascendente. A fila preserva as classes sem candidatos elegíveis e a justificativa de cada exclusão. Magnitude, quantidade de episódios, número de alertas e resultado preliminar ficam fora da ordem.

Uma hipótese direcional `alta` ou `queda` exige justificativa do sinal para a medida congelada no destino. Uma hipótese `bilateral` exige justificativa para a possibilidade de mudança e para a direção aberta, na mesma medida e no mesmo escopo. Registros sem mecanismo observável permanecem contextuais. Múltiplos escopos, referências alternativas e horizontes adicionais ficam como sensibilidades ou contexto, vinculados à mesma hipótese. O conjunto de casos e sua ordem ficam fixados antes da leitura do tráfego.

## Janela primária e suportes

O horizonte primário é ±7 dias. Os horizontes ±3 e ±14 são sensibilidades previamente definidas. Uma janela física é completa para o contraste quando cada um dos `w` dias de calendário antes e depois da âncora tem observação no escopo fixado e ao menos um sensor identificado. O dia zero fica em coluna própria. Na preparação, verificar somente as chaves, a cobertura e o indicador `sensores > 0`. Conservar calendário de captura, calendário IF, observabilidade da medida e disponibilidade da referência NB2 como dimensões próprias. Uma janela completa da série histórica pode continuar fora do período IF.

Os centros placebo primários são datas distintas no mesmo destino, escopo, dia da semana e raio de 42 dias, com observabilidade idêntica ao contraste observado. Para toda âncora própria registrada no grupo documental, a janela fechada do placebo `[c−w, c+w]` precisa ser disjunta de sua janela `[d−w, d+w]`. A comparação primária exige ao menos quatro controles válidos, com pelo menos um antes e um depois, e cardinalidade máxima de pelo menos duas janelas mutuamente disjuntas. Esses requisitos são mínimos operacionais para a descrição contextual.

Publicar `elegivel_primario`, `observavel_sem_controles_primarios`, `janela_insuficiente` ou a inelegibilidade documental correspondente. Falta de cobertura ou de controles recebe razão explícita. Se a fila ficar sem caso elegível, o piloto permanece como preparação e estudo de viabilidade. Uma data incompleta, uma série ausente ou um caso apenas contextual permanece no inventário conforme sua classe.

## Comparação registrada para execução futura

Para `S_t > 0`, a taxa diária é `T_t = Y_t / S_t`, com pacotes observados `Y_t` por sensor identificado `S_t`. Zero com observação válida é mantido. Calcular

\[
\Delta_w(d)=\operatorname{mediana}_{i=1,\ldots,w}\log(1+T_{d+i})-
             \operatorname{mediana}_{i=1,\ldots,w}\log(1+T_{d-i}).
\]

Publicar os dois níveis de mediana, `Δ`, `expm1(Δ)` como razão menos um dos níveis após desfazer o log, os dias válidos e a exposição de cada lado. A taxa descreve pacotes por sensor identificado. Horas de captura e mudanças na composição dos sensores têm interpretação própria.

Para um único IPv4 com papel público de origem aparente, a unidade observável pode ser `B_t`, presença diária 0/1 no índice IPv4 × destino × dia do SQLite. Apenas em dia exposto com integridade de indexação verificada, a ausência do endereço é zero. Índice sem comprovação para o recorte ou falta de exposição gera valor ausente. O contraste registrado é `Δ_B = média(B_pos) − média(B_pre)`, em fração de dias. O dia zero é observado em separado. Cada data placebo usa o mesmo endereço e destino, as mesmas janelas e a mesma função. A sensibilidade por exposição compara medianas de sensores antes e depois. Se todos os controles empatarem, reportar degenerescência da distribuição e dados brutos de presença, sem inferir significância. Para data nominal local sem hora, a data UTC anterior é uma sensibilidade fixada quando o fuso torna ambas possíveis. A referência da hora incerta não pode substituir a principal. IF, NB2 e outros escopos são contextuais para presença de IPv4. O IPv4 não tem vínculo conjunto a porta, volume, operador ou identidade, e pode ser compartilhado ou falsificado.

Calcular o mesmo contraste nos centros registrados. Com pelo menos quatro efeitos válidos, reportar q10, mediana e q90 por interpolação linear, valores individuais e tamanho da comparação. Informar as posições cronológicas dos placebos e mediana dos efeitos de cada lado para examinar tendência. Preservar as sensibilidades por mês, mesma carga de eventos concorrentes, ausência de concorrentes, concorrentes do mesmo escopo explícito quando aplicável e igualdade da mediana diária de sensores em ambos os lados. Essas sensibilidades ficam com seus denominadores e com estado de suporte. Feriados e mudanças de cobertura documentados entram como limitações de comparabilidade. A referência principal conserva a regra de calendário mesmo quando uma sensibilidade tiver melhor contraste.

Para uma hipótese bilateral, a posição abaixo de q10 ou acima de q90 descreve um efeito incomum no calendário de referência e conserva em separado o sinal observado. Para uma hipótese de alta, uma alteração concordante tem `Δ > max(0, q90)`. Para uma hipótese de queda, tem `Δ < min(0, q10)`. A cauda oposta, com sinal contrário, descreve oposição ao contraste previsto. Concordância ou oposição robusta requer pelo menos um horizonte secundário válido com o mesmo sinal observado e ausência de inversão nas outras sensibilidades de horizonte válidas. Um efeito dentro da faixa recebe `sem_excesso_documentado`. Um contraste sem suporte suficiente fica indeterminado. As classes de hipótese limitam a conclusão técnica que o contraste permite.

Preservar IF e NB2 nas versões congeladas, com cobertura, escopo, direção e partilha da fonte do tráfego. O IF indica sinal operacional ou episódio publicado. A NB2 dá referência de contagem condicional à exposição, onde disponível. Esses métodos e a medida pré–pós compartilham observações. A documentação independente fornece o elo externo.

## Dependência e interpretação dos casos

Janelas podem compartilhar dias, sensores e tráfego. Para cada caso, reportar o máximo de intervalos placebo fechados e mutuamente disjuntos por seleção gulosa cronológica com mesma largura. A cardinalidade é um diagnóstico de reutilização de dias. Autocorrelação permanece possível. Com 499 reamostragens de blocos móveis de três dias por lado e ao menos dois blocos completos por lado, descrever os limites condicionais 2,5% e 97,5% da reamostragem, com semente 42. Os limites não estimam incerteza causal.

O relatório publica a fila e todos os casos pré-fixados, com os inelegíveis, incompletos e resultados contrários. Contar separadamente eventos únicos, datas UTC distintas e grupos de dependência. Um grupo reúne duplicações e revisões do mesmo incidente, co-datas ou janelas primárias que compartilham observações na região, inclusive entre `TOTAL` e seus componentes. Sensibilidades do mesmo evento ficam no mesmo grupo. Relatar reaproveitamento de centros entre casos. Os quantis valem para os calendários observados. O piloto preserva o caráter descritivo, sem valores-p, testes de múltiplas descobertas, contagem de achados como observações independentes ou generalização automática.

