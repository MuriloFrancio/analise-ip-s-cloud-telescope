# Piloto independente 01 · protocolo de seleção

A seleção usa apenas o calendário e a cobertura de sensores nas 26 regiões, a existência de uma série para o escopo documentado e os campos documentais do Dataset B v03. As únicas colunas de séries admitidas são `regiao,data_utc,escopo,cobertura`. Quantidades de pacotes, escores, alertas, episódios, efeitos e correspondências anteriores ficam fora dessa leitura.

1. A lista de 26 regiões vem da grade TOTAL publicada e assinada. Exclui-se `me-south-1` do piloto principal. O contexto do país do destino identifica uma localização documental, sem atribuição da origem do tráfego.
2. Registrem-se separadamente eventos com contexto territorial explícito, eventos com país de papel indeterminado e divulgações globais. A classificação territorial requer país registrado, rótulo territorial explícito ou hipótese regional original e ficha documental verificada com vínculo a uma fonte. Uma hipótese regional já publicada permanece contextual.
3. A primeira via requer evento com contexto local, protocolo/porta TCP ou UDP explicitamente documentados, fonte vinculada e mecanismo técnico descrito pelo nome de um serviço ou produto. As forças documentais admissíveis estão na configuração. A coincidência entre país e região AWS não verifica observabilidade.
4. Se nenhuma região satisfizer a via local com cobertura, declare-se a limitação e usem-se divulgações técnicas de alcance geral com porta documentada, sem filtro por país do destino. Admissão KEV, anúncio e data de exploração conservam sentidos próprios.
5. A janela principal é ±7 dias UTC, com todos os 15 dias da série do serviço cobertos, incluindo o centro. Os centros alternativos de disponibilidade têm o mesmo dia da semana, ficam entre ±42 dias e não permitem sobreposição das duas janelas fechadas. Esta triagem de calendário mede suporte de observação e ainda não é um teste placebo. Se houver candidatos com ao menos quatro centros, apenas esses pares região–evento–escopo habilitam regiões. Caso contrário, registra-se a deficiência e mantém-se a exigência da janela completa.
6. Cada região habilitada tem exatamente uma entrada, com ordem lexicográfica pelo código AWS. A semente decimal 7430 vem dos primeiros quatro caracteres do identificador do briefing e é fixada antes da auditoria. O índice é gerado por `random.Random(7430).randrange(n)`. A versão de Python, a lista e a posição sorteada ficam registradas.
7. Na região sorteada, a escolha do caso segue ordem crescente de `fora_do_calendario_IF_±7`, data de referência, ID de evento e escopo canônico. Essa prioridade usa somente as datas do calendário IF. Cobertura de um IF para o serviço exato será conferida separadamente antes de qualquer inferência.
8. Se ambas as vias ficarem sem região elegível, o resultado é a ausência de um caso elegível. Uma nova regra exigiria outra configuração registrada antes de novo sorteio.

O congelamento publica os hashes deste protocolo, da configuração, do código de seleção e das fontes assinadas antes de auditar ou sortear. A hipótese científica completa é registrada em artefato próprio antes da leitura de magnitudes.

[Geografia das regiões AWS](https://docs.aws.amazon.com/global-infrastructure/latest/regions/aws-regions.html)

