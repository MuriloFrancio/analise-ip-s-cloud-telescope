# Dataset B v03 — fontes e datas

O catálogo em `dados_externos/dataset_b_v03/` conserva as cinco tabelas documentais do Dataset B v02 e os identificadores originais. O esquema normalizado do Marco 1 continua sendo a interface de leitura. A versão v03 acrescenta duas tabelas auxiliares.

| Artefato | Chave e propósito |
| --- | --- |
| `marcos_documentais.csv` | Uma linha por evento e CVE com admissão KEV. Preserva a data de admissão, a versão do snapshot, o fornecedor, o produto e a eventual publicação do CVE |
| `decisoes_coleta.csv` | Registro da inclusão ou vínculo documental e das decisões dos quadros complementares, quando disponíveis |
| `manifesto_congelamento.json` | Versão e hashes do catálogo e dos insumos documentais, antes da consulta do SQLite |

Em um novo registro KEV, `data_referencia` representa `dateAdded`. Na tabela de marcos, `cve_publicado_utc` identifica a publicação da lista CVE e `cna_data_publica_utc` a divulgação registrada pela autoridade CNA. Um valor UTC com hora preserva a precisão do documento. Datas civis são registradas como dias. `data_publicacao_catalogo_snapshot` se refere à edição do KEV consultada. Datas desconhecidas de início de exploração e primeira evidência pública de exploração permanecem vazias.

`estado_revisao` descreve a ficha e sua documentação. Categorias, datas, portas, disponibilidade de série e estados de cobertura são insumos documentais. A revisão de relevância de uma correspondência exige outro protocolo.

Os documentos, os critérios de coleta e a comparação com a v02 estão em [protocolo](protocolo_coleta_fase_41.md) e no [relatório da fase](../../outputs/marco_04/fase_41/relatorio_fase_41.md).
