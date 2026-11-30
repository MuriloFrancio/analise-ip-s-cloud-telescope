# Fase 4.2 · Protocolo de revisão independente

Versão 1.0, fixada antes da amostragem. A etapa F começa após verificação do piloto e das transferências do procedimento regional. A unidade é evento × episódio IF, evento × janela histórica sem episódio ou episódio IF × janela sem evento elegível. Os três tipos de janela sem episódio distinguem ausência com cobertura IF, observação histórica sem cobertura IF e suporte insuficiente. O conjunto serve à revisão humana. As regras de amostragem permanecem fora dos rótulos.

## Universo investigativo

- Usar a âncora de referência v03 e a janela primária de ±7 dias. As janelas de ±3 e ±14 acompanham a avaliação de sensibilidade e não geram repetições da mesma unidade. Quando a ligação original existe, preservar cada episódio IF ligado à janela primária. Uma porta documentada com série histórica, sem episódio IF específico, mantém a unidade de janela histórica.
- Eventos sem ligação na janela primária permanecem elegíveis para revisão. A ausência de episódio só constitui observação de ausência com janela de tráfego e IF integralmente disponíveis. A cobertura incompleta e a falta de detector são estados distintos. A observação histórica com cobertura permite descrever o tráfego mesmo quando o IF está ausente.
- Para episódios sem evento, usar somente episódios `TOTAL` nas regiões caracterizadas. Exigir ausência de ligação em ±14 na matriz de referência e ausência de data de referência v03 dentro de `[início do episódio − 14, fim do episódio + 14]`. A ausência diz respeito ao catálogo e calendário avaliados. Uma categoria vazia informa falta de casos no quadro. A janela cega tem o ponto médio civil inteiro do intervalo do episódio como centro.
- Manter a direção do efeito e os estados de disponibilidade da etapa D. Para o estrato contrário à especificidade, admitir sinal observado comparável e frequência placebo de sinal em pelo menos metade de um mínimo de quatro datas de controle de calendário válidas para o mesmo detector. IF congelado e NB2 histórico são examinados separadamente. Datas selecionadas para controles podem se sobrepor entre si. Contagens são suporte descritivo e não tamanho amostral independente. Da mesma regra deriva o marcador de controles frequentes, inclusive quando o observado não apresentou sinal. [Protocolo do estudo piloto](protocolo_estudo_piloto.md)

## Seleção congelada

Cada caso pertence ao primeiro estrato aplicável nesta ordem. Os estados adicionais continuam no inventário para permitir auditoria de interseções.

1. Técnica exata em escopo de episódio IF documentado.
2. Técnica exata em janela histórica observável.
3. Evidência contrária à especificidade pelo contraste acima.
4. Episódio IF `TOTAL` sem evento elegível no quadro.
5. Evento sem episódio IF em janela coberta.
6. Evento e episódio de proximidade temporal sem correspondência técnica específica. Compatibilidade de protocolo documentado tem marca distinta quando disponível.
7. Janela histórica observável contextual, sem detector IF disponível na janela.
8. Indeterminado por lacuna de tráfego ou observabilidade.

A cota máxima por estrato é 12 fichas. O protocolo reserva até 3 ao piloto, 3 à transferência inicial e 6 às demais regiões caracterizadas. Essas cotas somam até 96 fichas e permitem distribuir uma carga de revisão dupla antes de conhecer os resultados por estrato. Cotas vazias não migram entre estratos ou papéis. Dentro de cada papel, ordenar regiões e casos por SHA-256 com semente `CT-M4-F42-F-v1`; selecionar por rodada, um caso por região até a cota. As chaves dos casos incorporam o tipo de unidade, o identificador da avaliação quando houver e o identificador do episódio quando houver. Tamanho do quadro, seleção, região, papel e estrato ficam no registro restrito. A seleção é determinística e dirigida à diversidade da revisão.

## Acesso do revisor

Distribuir somente `material_cego/` no primeiro estágio, com fichas documentais, dias de série e cobertura e formulário em branco. A ordem segue chaves opacas. Fichas podem identificar o evento documentado quando presente. Escores, sinais, limites de episódios, resultados dos controles, classificação usada para amostrar e identificação de papéis regionais ficam ausentes. Revisores registram avaliações independentes e justificativas antes de receber `contexto_pos_cego/`, que reúne estatísticas, controles e resultados congelados dos detectores. Registrar a revisão posterior separadamente. O inventário de seleção e o diagnóstico de viabilidade são materiais exclusivos da coordenação.

## Viabilidade supervisionada

Contabilizar universo, amostra, eventos documentais distintos, episódios únicos, regiões, escopos, serviços exatos, suporte dos controles, casos com lacuna e campos revisados. Eventos distintos podem pertencer à mesma campanha. A checagem conservadora de vazamento reúne casos que compartilham evento, episódio, identificadores documentais CVE ou intervalos UTC sobrepostos, independentemente da região. O horizonte considera a janela da ficha, limites do episódio e dias reutilizados nos placebos informados. O número de grupos temporais é um limite operacional para projetar separação. A ausência de revisão humana impede justificar treinamento supervisionado, mesmo com variedade de fichas. O diagnóstico conserva o que falta para uma avaliação futura agrupada, cronológica e fora de região, sujeita a suficiente diversidade e concordância dos rótulos.
