# Marco 4 · Fase 4.1 — protocolo documental

O registro de inclusão é documental. A lista e as regras são fixadas antes da junção de cobertura. Esta fase usa datas de 01/10/2023 a 29/02/2024 como coorte documental principal e 01/03/2024 a 04/03/2024 como recorte parcial. A cobertura IF congelada é 01/12/2023 a 29/02/2024. São três denominadores distintos.

## Quadros e critérios

- Preservar os 26 eventos da v02, inclusive contextos, incidentes, operações e campanhas. O valor e o sentido de cada âncora original permanecem. Adicionar novos marcos documentais em tabela de vínculo.
- Enumerar todas as admissões KEV elegíveis dos dois recortes por `dateAdded`. Usar o commit oficial identificado no plano do Marco 3 e reconciliar a seleção com o levantamento arquivado. A seleção usa metadados bibliográficos e exclui descrição operacional. A unidade de coleta é o registro CVE normalizado. A admissão documenta que a vulnerabilidade estava no catálogo conhecido da CISA. A data de ocorrência e a primeira exploração continuam desconhecidas. A data do snapshot retrospectivo é registrada à parte. A referência de CVEs novas na v03 usa o marco documental de admissão.
- A publicação bibliográfica em registro oficial CVE ou NVD é enriquecimento da mesma entidade e não motiva nova linha. Um lote explorável usa todo o universo de CVEs KEV selecionados, com falhas explícitas. Registrar primeira publicação na lista CVE, divulgação CNA quando identificada e a captura da versão como campos separados. A existência de uma publicação anterior não antecipa a disponibilidade da evidência de exploração.
- Uma fonte complementar de incidentes, operações ou campanhas precisa de universo delimitado, regra reprodutível e manifesto próprio congelado antes da coleta. Entradas com apenas título parcial, data ambígua ou duplicidade não resolvida ficam em registro de decisão. Contextos geopolíticos e de infraestrutura da v02 são preservados. A fase informa as categorias sem quadro complementar enumerável.
- Deduplicar CVEs já relacionadas a eventos v02 por ID canônico em `cve_principal` e indicadores CVE explícitos. Vínculos adicionais a uma mesma entidade não aumentam o número de eventos. Avisos com várias CVEs mantêm seus vínculos. Protocolo, porta, IP e alcance só entram com documentação específica e papel declarado. Nomes de fornecedores, CVEs e serviços não implicam portas. Sem evidência contemporânea verificável, os campos correspondentes permanecem vazios.

## Verificação de cobertura

A fonte congelada de episódios informa quais escopos por porta tiveram episódios. O SQLite é lido em modo somente leitura para as portas explicitamente documentadas. A categoria B requer uma janela UTC completa de ±3 dias na referência para ao menos uma série regional. A tabela conserva também os suportes de ±7 e ±14 dias, a cobertura por região e os estados de calendário. A ausência de cobertura permanece um estado de disponibilidade. A estatística já publicada do Experimento 6 pode fornecer contexto histórico separado para as duas séries de porta existentes. A Fase 4.1 mede cobertura, sem associar os novos acontecimentos a episódios por data.

## Fontes primárias de método

- A CISA mantém um espelho com esquema e histórico versionado. [Repositório CISA KEV](https://github.com/cisagov/kev-data) · [Snapshot congelado](https://github.com/cisagov/kev-data/tree/a705bb0fa3ba6fc554cf8694c9c321364a4a094e)
- O esquema do CVE Program distingue publicação e data pública registrada pela CNA. [Esquema CVE](https://github.com/CVEProject/cve-schema/blob/main/schema/CVE_Record_Format.json)
- Publicação no NVD e atualização são marcos distintos. [Esquema NIST](https://csrc.nist.gov/schema/nvd/api/2.0/cve_api_json_2.0.schema)
