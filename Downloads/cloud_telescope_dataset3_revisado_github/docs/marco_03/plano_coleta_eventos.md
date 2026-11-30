# Plano de coleta independente para o Dataset B

## Unidade, elegibilidade e congelamento

O quadro histórico de coleta vai de 01/10/2023 a 04/03/2024, conforme a captura regional. Uma linha representa um acontecimento identificado e suas âncoras documentais. A disponibilidade do detector é aferida depois da coleta, com a versão publicada no Marco 2.

Cada quadro tem uma fonte, um campo temporal, limites inclusivos e uma regra de elegibilidade. Fixar esses valores, as categorias e o denominador antes da extração. Enumerar todos os elegíveis no quadro congelado. Quando o volume impedir revisão documental integral, congelar antes da extração a quantidade por mês e quadro, a semente e o procedimento de seleção aleatória. Preservar a contagem original de elegíveis, os não selecionados e os motivos de exclusão. Volume de tráfego, escores, episódios, portas selecionadas pelo detector e proximidade com picos ficam fora dos critérios de coleta.

O cadastro conserva o identificador da entidade, os seus marcos documentais e as fontes vinculadas. Repetições de um mesmo comunicado, atualizações, aliases e versões do registro pertencem à entidade original. Publicações agrupadas ou CVEs co-datados podem compartilhar um aviso ou campanha e devem receber vínculo explícito quando a documentação justificar. Dias distintos, eventos distintos e publicações distintas são quantidades diferentes no relatório. Revisores adjudicam identidade ou relação sem consultar as séries.

## Quadros documentais

| Quadro | Universo elegível e âncora | Fonte primária e limite |
| --- | --- | --- |
| Admissões no CISA KEV | CVE normalizado e `dateAdded` no período do snapshot congelado. Um registro por CVE com sua admissão documental | Data civil de inclusão no catálogo. A CISA inclui vulnerabilidades conhecidas como exploradas. O campo de inclusão preserva esse reconhecimento, sem identificar quando a exploração começou ou ocorreu em determinada rede |
| Publicação NVD | CVEs com `published` no período, coletados na API compatível, em parcelas mensais e com paginação reconciliada | Data de publicação registrada na NVD. A consulta preserva os filtros, a versão da resposta e o total esperado de linhas. `lastModified` registra revisões posteriores |
| Publicação CVE | Registros oficiais publicados com `cveMetadata.datePublished` no período | A primeira publicação na lista CVE é uma âncora própria. `containers.cna.datePublic` dá a divulgação documentada quando disponível. Reservas e atualizações são dados de ciclo do registro |
| Avisos e campanhas | Índices oficiais de fabricante, CNA ou equipe de resposta, com organizações, tipos de comunicado e período congelados | Primeira versão pública rastreável. A cronologia da campanha permanece em campos separados e exige trecho documental identificável |
| Operações e incidentes | Arquivos oficiais de agências, comunicados dos afetados ou registradores com critérios e enumerabilidade fixados | Data comunicada da ocorrência e data da publicação, cada qual com fonte própria. Confirmações de terceiros conservam o tipo e a independência da fonte |
| Infraestrutura e contexto político | Provedores documentados de observação, e comunicados ou arquivos oficiais com países, temas e período delimitados | Início e fim observados e primeira evidência pública, quando determinada. Cobertura territorial, editorial e de visibilidade pertence ao quadro |

O esquema da CISA separa `dateAdded`, `dateReleased` e `dueDate`. A primeira é a admissão individual, a segunda é a publicação da versão do catálogo e a terceira é o prazo da medida indicada. A presença no KEV informa o estado documental conhecido pela CISA. O catálogo fornece um estrato selecionado de vulnerabilidades e não disponibiliza datas nem o universo de explorações. [Esquema KEV da CISA](https://github.com/cisagov/kev-data/blob/develop/known_exploited_vulnerabilities_schema.json) · [Repositório oficial e histórico de versões](https://github.com/cisagov/kev-data)

As publicações na NVD e na lista CVE podem cair em calendários diferentes. O esquema NIST tem `published`, `lastModified` e o campo de admissão CISA separado. A publicação, a divulgação documentada e a exploração observada exigem campos e fontes próprios. O quadro nascido na NVD fica identificado como tal, inclusive quando for enriquecido pelo registro de uma CNA. [NIST, esquema da API de vulnerabilidades](https://csrc.nist.gov/schema/nvd/api/2.0/cve_api_json_2.0.schema) · [NIST, API 2.0 e cronologia de migração](https://nvd.nist.gov/general/news/change-timeline) · [CVE Program, esquema oficial](https://github.com/CVEProject/cve-schema/blob/main/schema/CVE_Record_Format.json)

## Evidência, precisão e disponibilidade

- Guardar URL estável, publicador, versão, papel documental, natureza primária ou secundária e data pública atestada. Registrar data e fuso de coleta, hash dos documentos e versões, precisão temporal, decisões de revisão e conflitos de fontes.
- A fonte é primária em relação ao fato que documenta. O KEV documenta a admissão no KEV, o registro de uma CNA documenta a publicação do CVE, e um operador pode documentar a interrupção do próprio serviço. Várias republicações da mesma origem contam como uma cadeia documental, mesmo quando há diversos URLs.
- Guardar ocorrência, divulgação, publicação do documento, disponibilidade pública comprovada e data de coleta em campos distintos. Datas civis conservam sua precisão. Instantes com fuso explícito convertem para UTC. Quando houver somente versões posteriores, a informação fica admissível em estudo retrospectivo e fica sem disponibilidade contemporânea comprovada.
- Exigir associação técnica explícita na própria fonte para protocolo, serviço ou porta, preservando seu papel e a natureza configurável da porta quando aplicável. País, produto, gravidade e presença em catálogo não geram portas, IPs nem regiões AWS. Conservar escopos fora da cobertura como ausência de suporte no cruzamento.
- Registrar falhas HTTP, documentos retirados, valores ausentes, exclusões e possíveis duplicatas. Manter em quarentena as entradas cuja integridade ou relação documental permanece incerta. A cobertura observada é descritiva do quadro e da revisão, com denominadores informados.

## Condição para publicar uma expansão

O Dataset B v02 permanece congelado e fornece a coorte do Marco 3. Uma futura v03 caberá em trilha exploratória separada, com protocolo, snapshot e histórico de decisões identificados. Cada novo quadro deve demonstrar cobertura documental, datas distintas e possibilidade de comparar o mesmo escopo e versão do detector antes de ser integrado.

O quadro KEV é tecnicamente enumerável em um snapshot datado. Seu uso aumenta datas de reconhecimento documental de CVEs e concentra o catálogo em vulnerabilidades conhecidas. Um snapshot posterior exige controle das revisões para reconstruir o que já era público em 2023–2024. Adicionar CVEs, por si só, deixa em aberto cobertura de porta, datas de ocorrência e independência entre acontecimentos. Uma ampliação pode ser executada como estudo separado após validação desses requisitos, sem alterar a inferência exploratória congelada do Marco 3.

Um levantamento retrospectivo já arquivado em `dados_externos/piloto_expansao_kev.json` reportou 78 admissões no intervalo da captura em um snapshot CISA de 18/11/2026, com 1.786 entradas na versão inteira. As contagens indicam a viabilidade de enumerar um quadro de admissões. Este marco utiliza somente esse total preexistente, sem selecionar novas entradas e sem integrar o levantamento à v02. A versão arquivada é posterior ao período da captura. [Snapshot oficial do levantamento](https://github.com/cisagov/kev-data/blob/a705bb0fa3ba6fc554cf8694c9c321364a4a094e/known_exploited_vulnerabilities.csv)

Em uma comparação futura, executar v02 e v03 separadamente com a mesma cobertura, detector, janelas e regras de controle. Publicar o acréscimo de eventos e de datas, categorias, elegíveis e excluídos, disponibilidade por tipo de âncora, suporte técnico e mudanças nas taxas ou contrastes estatísticos. Conservar os marcos vinculados para evitar aumento aparente de observações independentes.
