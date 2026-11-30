# Fase 4.2 — protocolo investigativo do piloto e da transferência

O procedimento é retrospectivo. Ele recebe o calendário, as séries observadas, as decisões IF ABC e NB2 já publicadas, o catálogo congelado de episódios e as fichas v03. Seleção de região, fontes e critérios ficam registrados antes da avaliação de coincidências. Regiões AWS identificam destinos dos sensores. O status documental se refere ao evento original e quando disponível distingue ocorrência, divulgação, primeira disponibilidade pública e admissão KEV.

## Unidade de estudo

A âncora principal é a referência registrada e seu tipo documental. Ocorrência, divulgação e primeira data pública registrada permanecem como âncoras de sensibilidade, com o tipo e o estado da confirmação explícitos. Datas coincidentes do mesmo evento são agrupadas preservando os tipos. Cada âncora tem avaliação por destino, escopo e horizonte. Os escopos de ligação são TOTAL, TCP, UDP, ICMP e portas explicitamente documentadas na ficha do evento. As demais portas presentes no IF ficam na série de contexto. A coorte inclui todos os 146 eventos com referências conhecidas, inclusive os que ficam fora da janela IF e as admissões KEV. Para a comparação principal, os resultados por referências são publicados com e sem o estrato documental KEV.

O vínculo a episódio exige interseção temporal com a janela, região, escopo e catálogo de origem. A distância do início e a distância ao intervalo são publicadas em dias UTC. O evento em um episódio já em curso é sinalizado separadamente. Os casos sem IF válido têm estado de indisponibilidade. A hipótese do Bahrein de novembro de 2023 conserva seu contexto documental e fica fora da coorte IF. Contexto geográfico explícito de evento é mantido com o papel da fonte. A localidade declarada no documento não identifica origem dos pacotes.

## Medidas e hipóteses

A taxa diária é (T=Y/S), com pacotes capturados (Y) e sensores distintos identificados (S). Zeros observados preservam exposição positiva. Para (w\in\{3,7,14\}), o dia zero é apresentado à parte. O contraste exige (w) dias válidos de cada lado e vale a mediana pós de log(1+T) menos a mediana pré. Exponenciar o efeito e subtrair um dá a mudança relativa em (1+T) na escala das medianas de log. O (w=7) serve somente à tabela sintética e à amostra, com os três horizontes sempre publicados. As saídas preservam alertas, exposições, desvio, direção, duração, máximo e posição do pico a partir das fontes congeladas.

| Hipótese exploratória | Evidência observável | Limite |
| --- | --- | --- |
| Intensidade ou alteração persistente | Efeito pré–pós, fração pós acima da referência, sinal nos horizontes, duração e sequência IF | Oscilação comum e alteração de exposição podem produzir efeitos semelhantes |
| Composição ou concentração de portas | Participações TCP/UDP/ICMP e HHI publicado da região–dia | Marginais não identificam a origem do tráfego de uma porta |
| Alteração dirigida a serviço | Protocolo e porta documental coincidem com o escopo, efeito condicional à série e contraste com datas alternativas | Porta de configuração é contexto técnico, a série estatística continua distinta de um episódio IF |
| Mudança de fontes aparentes | IPs e prefixos /24 distintos na série TOTAL da região, quando disponíveis | IP não identifica ator, e marginais sem geolocalização histórica não medem país nem ASN |
| Ausência de sinal detectável | Calendário e exposição completos com decisões IF ou NB2 disponíveis na janela | Ausência de alerta descreve apenas a janela, o escopo e a referência usadas |

## Datas alternativas e incerteza

O controle conserva destino, escopo e dia da semana, com raio de 42 dias. Centros a até (2w) dias da âncora, ou da referência principal do mesmo evento, são excluídos porque as janelas se sobrepõem. Contam-se referências concorrentes em (2w) dias. As sensibilidades publicadas são calendário, calendário no mesmo mês, mesma carga de concorrentes, exclusão estrita de concorrentes e mesma mediana de sensores na janela. Um contraste de IF ou NB2 exige decisão disponível em todos os dias do evento e de cada controle daquele detector. Uma série fora da vigência IF pode sustentar a estatística histórica separada.

Com dois centros ou mais, publicar frequência descritiva de alertas. Com quatro centros ou mais, publicar faixa interquantil q10–q90 dos efeitos e posição relativa observada. Limites condicionais do efeito usam 499 reamostragens móveis em blocos de três dias, separadas antes/depois, quando cabem pelo menos dois blocos de cada lado. Datas duplicadas ficam identificadas e regiões compartilham referências e calendário. Os contrastes permanecem exploratórios e a intercambialidade das datas não foi demonstrada, portanto não há valores-p ou afirmação confirmatória. [Seleção de datas de referência e viés](https://pubmed.ncbi.nlm.nih.gov/16222160/)

## Transferência

O piloto é publicado antes de abrir a saída das primeiras regiões externas ao desenvolvimento. O mesmo código, janelas, parâmetros e definição observacional são aplicados em sequência às regiões escolhidas no gate de seleção. Se o primeiro lote mantiver chaves, escalas, condições de suporte e artefatos válidos, o restante elegível recebe o mesmo procedimento. Comparabilidade de execução é relatada separadamente da força e estabilidade das evidências. Os efeitos partilham acontecimentos e datas, e o IF compartilhado foi treinado com regiões do estudo. Essa avaliação não equivale à transferência de um modelo supervisionado.
