# Reprodução e transferência do integrador regional

A entrega de Osaka contém [relatório](relatorio_integrador_regional.md), [protocolo](protocolo_congelado.md), [contratos de saída](contratos_saida.json), [manifesto](manifesto_execucao.json) e [gate documental](gate_documental.json). As tabelas incluem os acontecimentos excluídos, dias sem cobertura e evidências indeterminadas.

Na raiz do repositório, execute em uma nova pasta para reproduzir o desenvolvimento.

```powershell
$saidaIntegrador = 'outputs/marco_04/integrador_regional_osaka_replica'
python -B -m cloud_telescope.estudo_regional.integrador executar --saida $saidaIntegrador --regiao ap-northeast-3
python -B -m cloud_telescope.estudo_regional.integrador verificar --saida $saidaIntegrador
$testeIntegrador = Join-Path ([System.IO.Path]::GetTempPath()) ('pytest_integrador_' + [guid]::NewGuid().ToString('N'))
python -B -m pytest -q -p no:cacheprovider --basetemp $testeIntegrador tests
```

A reprodução integral depende das fontes congeladas no repositório, listadas no manifesto, e lê as séries do SQLite em modo somente leitura. A publicação canônica registra a [verificação](verificacao_reproducao.json), o [relatório de testes](relatorio_testes.txt) e o [congelamento para transferência](congelamento_transferencia.json). O comando `python -B -m scripts.revisar_integrador_regional` monta o pacote compacto após essas verificações.

Uma futura transferência usa os mesmos argumentos de execução com `--regiao`, `--catalogo` e uma pasta nova em `--saida`. O catálogo do destino exige manifesto documental próprio e vínculo geográfico verificável. Ele deve ser preparado antes de consultar alertas da região. A ordem do sorteio registrado no piloto contextual fornece a sequência predefinida para escolha da região, com registro de possíveis exclusões. A publicação atual cobre somente Osaka.
