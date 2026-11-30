# Reprodução da investigação de Osaka

O [relatório da investigação](relatorio_investigacao.md) é o ponto de entrada. As saídas são versionadas junto ao [manifesto](manifesto_reproducao.json) e ao [registro de reprodução](verificacao_reproducao.json). O [planejamento congelado](hipoteses_pre_registradas.json) precede a auditoria. O [recibo](auditoria_indice.json) identifica e caracteriza o universo auditado antes de executar a [consulta focal](consulta_regional_focal.json).

O pacote permite revisar a série diária, todos os contrastes, os controles individuais, as sensibilidades, as figuras e a auditoria. A reprodução integral depende dos bancos e publicações já existentes no repositório, identificados por caminho e assinatura no manifesto. A consulta abre os bancos apenas para leitura. A identificação criptográfica cobre os artefatos compactos e o esquema. Para os bancos, a rotina registra tamanho e data de modificação e reproduz os resultados das consultas.

Na raiz do repositório, use um novo destino de saída para reproduzir a execução e os testes.

```powershell
$saidaOsaka = 'outputs/marco_04/osaka_investigacao_ipv4_replica'
python -B -m cloud_telescope.osaka_ipv4.execucao executar --saida $saidaOsaka
python -B -m cloud_telescope.osaka_ipv4.execucao verificar --saida $saidaOsaka
$testeOsaka = Join-Path ([System.IO.Path]::GetTempPath()) ('pytest_osaka_' + [guid]::NewGuid().ToString('N'))
python -B -m pytest -q -p no:cacheprovider --basetemp $testeOsaka tests/marco_04 -k osaka_ipv4
```

`python -B -m scripts.empacotar_osaka_ipv4` monta o pacote a partir da publicação canônica com seu comprovante de reprodução e [relatório de testes](relatorio_testes.txt). A leitura futura do PCAP é uma decisão separada, com universo e custo descritos no [diagnóstico de atributos](diagnostico_extracao_osaka_ipv4.md).
