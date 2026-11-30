# Marco 2 — continuidade da execução

## Estado recuperado

- A Fase 2.1 está aprovada como caracterização exploratória, com os CSVs e gráficos integrais já publicados. A verificação dos insumos existentes fechou 26 regiões, 156 dias UTC, 3.972 região-dias observados, 84 sem registro e 541.251.661 pacotes IPv4. A consulta somente leitura a `arquivos` confirmou 21.326 PCAPs com status `ok` e 541.251.904 pacotes lidos. Nenhuma extração foi repetida.
- Na primeira retomada ainda não havia resultados das Fases 2.2 e 2.3. O código e a configuração preexistentes foram aproveitados. O Marco 1 permanece congelado.
- A linha de base executou `python -B -m pytest -q -p no:cacheprovider tests/marco_02/test_modelagem.py tests/marco_02/test_atributos_e_validacao.py` e passou 10 testes. Dois avisos apontaram escrita incompatível de valor ausente em coluna booleana da auditoria. A correção é de engenharia e preserva os cortes.
- A assinatura dos insumos existentes está em [gate da Fase 2.1](../../outputs/marco_02/fase_21/gate_verificacao_fase21.json).

## Ponto de retomada

- A [harmonização](../../outputs/marco_02/fase_21_complemento/relatorio_harmonizacao.md) e a [pré-auditoria de calibração](../../outputs/marco_02/diagnostico_calibracao_14d/diagnostico_calibracao.md) foram publicadas a partir dos agregados existentes.
- O piloto `python -B -m cloud_telescope.deteccao.treinar --piloto --saida outputs/marco_02/fase_22_piloto` produziu 280 pontuações de referência em cinco escopos, com duas regiões e dois blocos de calendário. A suíte focada após os ajustes passou 19 testes.
- A avaliação integral da Fase 2.2 publicou 21 configurações, 1.113 ajustes e 576 intervenções sintéticas. O comando `python -B -m cloud_telescope.deteccao.verificar 22` reproduziu 18.928 chaves operacionais e conferiu 36 hashes. A verificação adicional confirmou os 1.113 binários sem desserialização. A [avaliação](../../outputs/marco_02/fase_22/relatorio_fase_22.md) é retrospectiva e dispõe de 60 casos cegos sem rótulos.
- A última execução científica foi `python -B -m cloud_telescope.episodios --origem22 outputs/marco_02/fase_22 --saida outputs/marco_02/fase_23`. Gerou 660 episódios para 1.175 chaves de alerta em 26 regiões. Os três testes focados, o recorte real de 224 chaves e a auditoria independente do catálogo completo passaram. A retomada reutilizou a execução publicada.
- A última regressão foi `python -B -m pytest -q -p no:cacheprovider --basetemp <diretorio novo dedicado> tests`. [83 testes passaram](../../outputs/marco_02/reexecucao_testes.txt).
- Os resultados, a decisão operacional e a validação pendente estão no [relatório final](../../outputs/marco_02/relatorio_final_marco_02.md). A pendência científica é revisar os casos reais de modo independente e testar prospectivamente as alternativas, com período definido de antemão.
