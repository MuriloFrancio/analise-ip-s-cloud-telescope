# Marco 1 — validação e encerramento

## Execuções verificadas

A configuração usa os dias 16 a 26/11/2023 UTC e os escopos \`TOTAL\` e \`TCP/80\`. O piloto cobre \`me-south-1\` e a segunda execução usa as 26 regiões encontradas no SQLite. Cada execução tem manifesto com dados de ambiente, configuração efetiva, layout, versões, hashes das fontes publicadas e hash do esquema consultado.

| Medida | Piloto | 26 regiões |
| --- | ---: | ---: |
| Linhas de série UTC | 22 | 572 |
| Linhas com registro de sensor | 22 | 528 |
| Linhas sem registro de sensor | 0 | 44 |
| Pontuações IF/NB2 disponíveis | 33 | 792 |
| Episódios publicados carregados | 3 | 12 |
| Dias de episódio com escore IF da versão de origem | 10 | 26 |
| Eventos no recorte | 1 | 1 |
| Avaliações publicadas carregadas | 3 | 78 |
| Vínculos explícitos entre evento e episódio na origem | 0 | 0 |

A execução das 26 regiões cobre 286 posições região–dia por escopo. As 44 linhas sem registro correspondem a 22 posições em cada escopo. As 286 linhas do TOTAL foram conferidas contra o painel regional publicado, com igualdade de pacotes, exposição e lacunas. O teste sintético inclui um serviço com zero observado e dias sem registro de sensor.

No piloto, \`exp04_piloto:E00021\` conserva 18 a 25/11 e oito dias de vínculo nativo com o IF regional. Os episódios \`E00269\` e \`E00270\` documentam dias de TCP/80. O evento \`BH-AL-TOUFAN-2023-11-21\` tem uma referência na mesma janela e lista vazia de serviços documentados. A avaliação do TOTAL foi importada para ±3, ±7 e ±14 dias. Apenas ±3 dias cabem inteiramente no recorte. O estado \`sem_vinculo_original\` ocorre nas três avaliações.

Foram comparados numericamente os 22 escores IF, os 11 resíduos NB2, os valores das três avaliações e o escopo total regional com as respectivas fontes. Nos dez dias nativos, a diferença máxima entre o escore do modelo original e sua cópia no detalhe dos episódios foi de cerca de \(8,3\times10^{-17}\). As duas execuções reais foram repetidas em novos diretórios e os nove arquivos de cada execução tiveram SHA-256 idêntico. Os hashes dos CSVs e JSONs históricos usados na conferência e o tamanho e horário de modificação do SQLite foram verificados antes e depois.

[Piloto e manifesto](../outputs/marco_01/execucao_piloto/relatorio_execucao.md) · [Validação nas 26 regiões](../outputs/marco_01/cobertura_26_regioes/relatorio_execucao.md)

## Testes e reprodução

A suíte padrão passou com 61 testes, incluindo 15 novos do Marco 1. Os novos casos cobrem esquema SQLite, consulta por escopo, ausência versus zero, fronteiras UTC e rejeição de instante sem offset, chaves e fontes, cortes de treino, integridade dos catálogos, preservação das janelas, etapas opcionais, repetição byte a byte e proteção de destinos já existentes.

O núcleo usa Python 3.12, biblioteca padrão e pandas 2.3.3 na execução conferida. Os testes usam pytest 9.0.2. A suíte histórica também utiliza as dependências dos experimentos que ela exercita.

Execute na raiz, escolhendo diretórios de saída inéditos.

```powershell
python -B -m cloud_telescope --saida outputs/marco_01/reproducao_piloto
python -B -m cloud_telescope --todas-regioes --saida outputs/marco_01/reproducao_26_regioes
python -B -m pytest -q -p no:cacheprovider
```

Os manifestos incluem SHA-256 de cada CSV e do relatório. Para conferir também o manifesto, aplique `Get-FileHash -Algorithm SHA256` aos arquivos homônimos de duas execuções.

## Critérios de encerramento

| Critério | Estado | Evidência |
| --- | --- | --- |
| 1. Inventário da arquitetura existente | Concluído | [Inventário](marco_01_arquitetura.md) e esquema no manifesto |
| 2. Fluxograma completo | Concluído | [Fluxograma](marco_01_arquitetura.md#fluxograma) com componentes atuais e pontos de extensão |
| 3. Contratos | Concluído | [Especificação v1.0.0](marco_01_contratos.md) e validação em código |
| 4. Integração mínima modular | Concluído | [Configuração](../config/marco_01.json) e [orquestrador](../cloud_telescope/pipeline.py) |
| 5. Testes automatizados | Concluído | 61 aprovados e repetição verificada em dados reais |
| 6. Relatório com dados reais | Concluído | [Piloto](../outputs/marco_01/execucao_piloto/relatorio_execucao.md) e [execução nas 26 regiões](../outputs/marco_01/cobertura_26_regioes/relatorio_execucao.md) |
| 7. Decisões e pendências metodológicas | Concluído | [Decisões de arquitetura](marco_01_arquitetura.md#estrutura-e-decisões) e limites abaixo |
| 8. Lista explícita de estados | Concluído | Esta tabela. Nenhum critério técnico do Marco 1 ficou em aberto |

## Pendências metodológicas registradas

- Estimar exposição efetiva para distinguir funcionamento silencioso de ausência real de captura. O denominador atual conta sensores identificados pela observação do tráfego.
- Definir e validar a geração de episódios após a camada de pontuações. O Marco 1 usa o catálogo e os dias nativos publicados.
- Adjudicar correspondências evento–episódio com controles e evidência técnica independente. As avaliações legadas têm chaves de evento, região, âncora, escopo e janela. Os casos sem vínculo continuam indeterminados.
- Ampliar o catálogo e congelar amostras e critérios temporais antes de estudar uma generalização. A disponibilidade de rótulos avaliados condiciona o segundo modelo.
- Reproduzir a cadeia científica do Exp. 06 exige recuperar o código correspondente ao manifesto histórico. O Marco 1 é reproduzível a partir dos artefatos exportados e de seus hashes.
