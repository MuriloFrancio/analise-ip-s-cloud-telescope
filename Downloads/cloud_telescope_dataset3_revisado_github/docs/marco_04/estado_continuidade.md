# Marco 4 — continuidade

A sessão está restrita à Fase 4.1. Os artefatos publicados dos Marcos 1, 2 e 3 e o Dataset B v02 são as entradas congeladas. As regras documentais estão no protocolo da Fase 4.1 e no protocolo complementar.

O quadro KEV foi coletado no commit CISA fixado, com 78 admissões e reprodução de todos os pares CVE–data. O lote bibliográfico do CVE Program recuperou 78 datas de publicação e 32 datas públicas declaradas pelas CNAs. A auditoria v02 reconcilia 26 eventos e duas portas de tráfego com série agregada no SQLite.

A execução preliminar foi preservada em `outputs/marco_04/fase_41_preliminar_quarentena_doj` e `dados_externos/dataset_b_v03_preliminar_quarentena_doj`. A pesquisa de integridade documental encontrou uma publicação oficial em 09/02/2024, dia que o filtro por epoch da API retornou como vazio. A consulta em formato de dia civil recuperou registros na mesma data. A revisão recompõe o mesmo quadro e mantém os critérios de inclusão. [Comunicado oficial usado na conferência](https://www.justice.gov/archives/opa/pr/international-cybercrime-malware-service-dismantled-federal-authorities-key-malware-sales)

A consulta revisada confirmou três documentos de controle e recuperou registros em 21 dias antes reportados como vazios. A coleta complementar v1.1 foi publicada em `dados_externos/insumos_marco_04/fontes_complementares_verificadas`. O comando `python -B -m cloud_telescope.evidencias.fase_41` publicou o catálogo v03 com 146 eventos e a comparação de cobertura no diretório canônico. Há 82 referências no calendário IF e zero com porta no detector específico congelado.

Os comandos desta etapa são executados na raiz do repositório. Uma pasta nova preserva a execução publicada quando o pesquisador repetir a fase.

```powershell
python -B -m cloud_telescope.evidencias.fase_41 --saida outputs/marco_04/fase_41_replica_nova
python -B -m pytest -q -p no:cacheprovider --basetemp outputs/marco_04/pytest_replica_nova tests
```

A publicação dos comprovantes foi feita com `python -B -m cloud_telescope.evidencias.revisao verificar` e `python -B -m cloud_telescope.evidencias.revisao empacotar`. Esses comandos protegem os destinos existentes. A entrega fica na Fase 4.1 para revisão documental.

[Relatório da Fase 4.1](../../outputs/marco_04/fase_41/relatorio_fase_41.md) · [Dataset B v03](../../dados_externos/dataset_b_v03/manifesto_congelamento.json) · [Verificação](../../outputs/marco_04/verificacao_reproducao_fase_41.json)


## Fase 4.2 — estudo regional e revisão

A execução com dados reais fechou as etapas de auditoria, seleção, piloto, controles, transferência e preparação da revisão. A seleção registrada antes do estudo escolheu `me-south-1`. A primeira transferência usou `af-south-1` e `ap-east-1`, seguida pelas outras 23 regiões. O Dataset B v03 e as publicações anteriores foram usados como fontes congeladas.

O estudo produziu contrastes comparáveis nas 26 regiões. No piloto, em ±7 dias no tráfego TOTAL, a incidência de alerta IF foi 33,3% nas janelas dos eventos e 40,6% nos controles com ponderação por evento. O excesso muda de −7,29 p.p. para +1,33 p.p. ao ponderar pelas datas. As 71 fichas para revisão cega ainda têm zero rótulos humanos adjudicados. A avaliação independente da relevância e da viabilidade do segundo modelo continua pendente. A Fase 4.3 permanece por iniciar.

Na raiz do repositório, os comandos de publicação inicial foram:

```powershell
python -B -m cloud_telescope.estudo_regional.geografia
python -B -m cloud_telescope.estudo_regional.selecao
python -B -m cloud_telescope.estudo_regional.execucao
```

A reprodução usa os arquivos congelados, um destino isolado e a comparação por SHA-256. Uma execução adicional pode gravar os resultados em um novo diretório.

```powershell
python -B -m cloud_telescope.estudo_regional.execucao --saida outputs/marco_04/fase_42_replica_nova
python -B -m pytest -q -p no:cacheprovider --basetemp outputs/marco_04/pytest_fase_42_replica_nova tests
python -B -m cloud_telescope.estudo_regional.revisao verificar --saida outputs/marco_04/verificacao_replica_fase_42.json
```

O comando `python -B -m cloud_telescope.estudo_regional.revisao empacotar` prepara o pacote destinado à revisão e protege o arquivo existente. Na avaliação cega, entregue somente a pasta `material_cego` aos revisores. Após o registro separado das decisões, use o material em `contexto_pos_cego`.

[Relatório da Fase 4.2](../../outputs/marco_04/fase_42/relatorio_fase_42.md) · [Verificação](../../outputs/marco_04/verificacao_reproducao_fase_42.json) · [Pacote](../../outputs/marco_04/marco_04_fase_42_pacote_revisao.zip)
