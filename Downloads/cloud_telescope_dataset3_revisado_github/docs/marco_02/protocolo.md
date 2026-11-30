# Marco 2 — protocolo de execução

O Marco 1 fornece o leitor e os contratos. O detector usa agregados de tráfego no calendário UTC. Os experimentos novos têm diretórios próprios e identificadores versionados.

| Fase | Pergunta | Gate |
| --- | --- | --- |
| 2.1 | Há observações, exposição e atributos com granularidade adequada? | Conferir esquema, contagens, lacunas, custos e distribuições nas 26 regiões |
| 2.2 | A detecção é estável e sensível a intervenções controladas? | Cortes auditados, escores reproduzíveis, comparação de estratégias e referências, casos reais prontos para revisão |
| 2.3 | Como recuperar episódios interpretáveis a partir dos dias sinalizados? | Contratos validados, vínculos de dias auditados, comparação das regras de agrupamento e reprodução |

## Candidatos congelados para a fase 2.2

A grade em [configuração versionada](../../config/marco_02/fase_22.json) mantém blocos de até 14 dias UTC, reserva de 14 dias e mínimos operacionais de 14 datas de treino e 10 datas de reserva. Março parcial fica fora da comparação. Fevereiro já foi examinado. A análise é retrospectiva.

As alternativas mudam um fator por vez em relação à configuração de referência de cada estratégia. A medição de sensibilidade usa a mesma grade de datas, marca insuficiência de suporte e mostra o subconjunto de chaves em comum entre opções. Três sementes quantificam a variação algorítmica. As políticas de 2%, 5% e 10% usam os níveis nominais da fração empírica de cauda. Com 10–14 linhas, 2% e 5% exigem estritamente exceder o máximo observado, e 10% admite uma excedência na grade nominal. Antes dos ajustes reais, foi registrada a sensibilidade de 28 dias para as estratégias compartilhada e local, só no escopo TOTAL. A alternativa desloca o corte de treino e a composição da reserva, por isso o contraste também incorpora essas mudanças. A janela original de 14 dias permanece como referência operacional exploratória.

A referência operacional é pré-especificada para permitir produzir o catálogo sem escolher um detector pelo número de alertas ou pelo resultado retrospectivo. Volume e composição são alterados em cópias. As magnitudes das injeções usam quantis do período de escala anterior à avaliação. Os cenários artificiais de desenvolvimento e fevereiro usam sementes distintas. As métricas naturais dependem de revisão independente.

Os modelos por serviço são ajustados com a contagem e participação do próprio serviço. A fase 2.1 seleciona as duas maiores portas TCP e as duas maiores UDP por contagem acumulada no treino inicial. Esse recorte dá um piloto de serviço rastreável e deixa aberta a generalização a portas raras.

## Fontes metodológicas

- O artigo original explica a lógica de isolamento por partições aleatórias e amostragem. [Liu, Ting e Zhou](https://cs.nju.edu.cn/zhouzh/zhouzh.files/publication/icdm08b.pdf)
- A API define os parâmetros de árvores, a orientação de escores e o `offset_`. [IsolationForest](https://scikit-learn.org/stable/modules/generated/sklearn.ensemble.IsolationForest.html)
- A validação cronológica ordena treino e avaliação. O projeto define blocos por dia UTC para tratar sincronismo entre regiões. [TimeSeriesSplit](https://scikit-learn.org/stable/modules/generated/sklearn.model_selection.TimeSeriesSplit.html)
- A avaliação de detecção temporal depende de rótulos confiáveis e métricas alinhadas à granularidade. [TSB-AD](https://proceedings.neurips.cc/paper_files/paper/2024/hash/c3f3c690b7a99fba16d0efd35cb83b2c-Abstract-Datasets_and_Benchmarks_Track.html)
- A reamostragem em blocos conserva dependência local. Com poucos blocos, os limites são exploratórios. [Künsch](https://doi.org/10.1214/aos/1176347265)
