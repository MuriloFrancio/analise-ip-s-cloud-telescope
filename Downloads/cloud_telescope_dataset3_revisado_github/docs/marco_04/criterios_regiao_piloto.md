# Seleção prévia da região piloto e da transferência

O quadro é formado pelas 26 regiões AWS de destino da captura. A aplicação usa o calendário IF congelado de 01/12/2023 a 29/02/2024 e as referências documentais da v03. A avaliação de elegibilidade antecede a leitura de coincidências, intensidades, escores e resultados por região. A configuração versionada da seleção tem os horizontes e os limiares de suporte.

## Elegibilidade

Um dia conjunto válido tem cobertura observada e sensor identificado em cada uma das quatro séries de base, TOTAL, TCP, UDP e ICMP. O valor das contagens fica fora da seleção. Uma data de referência documental tem janela completa de horizonte `w` quando todos os `2w+1` dias de calendário, inclusive a âncora, são conjuntos válidos e pertencem ao intervalo IF. A comparação principal usa `w=3`. Os horizontes de 7 e 14 dias dão apenas sensibilidade de calendário.

Para uma referência no dia `d`, são centros placebo possíveis os dias `c` do mesmo dia da semana, no mesmo calendário regional, com `2w < |c−d| ≤ 42` e janela completa. O limite inferior impede sobreposição à janela da própria referência. O procedimento conta datas distintas. Outras referências documentais no centro são permitidas no critério principal e serão tratadas como concorrência na avaliação. A contagem estrita que remove centros com qualquer referência v03 é diagnóstico complementar. Duas datas alternativas indicam suporte mínimo para escolher a região. Quatro dão o limiar de suporte usado na avaliação principal para descrever quantis. Essa checagem de calendário antecede a avaliação de efeito, estabilidade e suficiência dos controles.

Uma região é elegível se existirem episódios IF publicados em pelo menos um escopo de base ou de serviço e ao menos uma data de referência com janela principal completa e duas datas alternativas. A disponibilidade dos episódios é convertida em booleano por região antes da decisão. Quantidade de episódios, frequência de alertas, picos, janelas coincidentes de episódios e escores ficam fora da decisão. A tabela conserva motivos explícitos de inelegibilidade. As referências fora do calendário IF ficam identificadas à parte.

## Critérios de ordenação

Primeiro consideramos `me-south-1` e `sa-east-1` como candidatas de interesse científico e avaliamos as 26 pelo mesmo procedimento. Entre as elegíveis, a ordem decrescente usa dias conjuntos válidos, datas distintas de referência com ao menos dois controles, eventos com escopo técnico explícito e janela completa nesse escopo, e disponibilidade estrutural de origem aparente. O último critério usa, em ordem, país ou ASN histórico, vínculo origem × serviço, presença de IP e presença de prefixo. A igualdade remanescente favorece `me-south-1`, depois `sa-east-1` e por fim o código AWS em ordem lexicográfica.

O escopo técnico exige protocolo de transporte explicitamente documentado sem porta ou a combinação exata de protocolo e porta. Um nome de produto, serviço textual, CVE ou hipótese regional permanece como informação documental. Tratamos janela de porta com dados como suporte de série para investigação, com disponibilidade do detector tratada separadamente. País do acontecimento e alcance contextual são registrados como metadados compartilhados entre regiões. A hipótese documentada para Bahrein em novembro permanece exploratória, fora do catálogo IF, e eventos brasileiros não mapeiam automaticamente para `sa-east-1`. As marginais de IP e prefixo de origem aparente são agregados por destino. Evidência geográfica histórica ou ligação origem × serviço só existe quando a auditoria geográfica encontrar sua fonte e granularidade apropriadas.

## Transferência

Escolher até duas elegíveis fora da região piloto para a transferência inicial, preferindo candidatas em prefixos de código AWS de destino ainda não representados e resolvendo com a mesma ordem já congelada. Os códigos permitem descrever diversidade de destinos AWS. A escolha mantém a semântica de cada hipótese documental. A lista classificada restante pode receber o mesmo procedimento depois de verificar a estabilidade técnica da transferência inicial. As regiões de transferência ficam fora do desenvolvimento do procedimento. A comparação permite avaliar a transferência da execução e dos controles.

Se nenhuma região for elegível, publicar a matriz e o motivo de falta de suporte. Essa amostra constitui um estudo de viabilidade e as etapas dependentes de piloto ficam sem cobertura.
