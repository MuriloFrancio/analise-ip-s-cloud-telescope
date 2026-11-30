# Marco 3 — continuidade

O detector e os episódios experimentais do Marco 2 são entradas congeladas. Os contratos do Marco 1 continuam vigentes. O plano de avaliação documenta as janelas e os critérios de cobertura, controles e incerteza.

## Execuções publicadas

Os cinco comandos foram executados na raiz do projeto, em ordem de dependência. Os destinos canônicos são protegidos contra sobrescrita. A Fase 3.3 teve uma tentativa de engenharia interrompida antes de publicar arquivos. O vínculo dos valores no dia da âncora foi corrigido para usar apenas região, escopo e data, sem alterar o desenho estatístico.

```powershell
python -B -m cloud_telescope.associacoes.auditoria
python -B -m cloud_telescope.associacoes.candidatos
python -B -m cloud_telescope.associacoes.execucao_avaliacao
python -B -m cloud_telescope.associacoes.qualidade_catalogo
python -B -m cloud_telescope.associacoes.catalogo
```

O verificador confere os manifestos, repete cada fase isolada com as mesmas fontes publicadas e compara os arquivos byte a byte. Os logs de teste foram executados com `--basetemp` dedicado para evitar o diretório temporário legado do pytest no Windows.

```powershell
python -B -m pytest -q -p no:cacheprovider --basetemp outputs/marco_03/pytest_replica_nova tests
python -B -m cloud_telescope.associacoes.verificar --saida outputs/marco_03/verificacao_replica_nova.json
python -B -m cloud_telescope.associacoes.revisao
```

[Relatório final](../../outputs/marco_03/relatorio_final_marco_03.md) · [Teste](../../outputs/marco_03/relatorio_testes.txt) · [Verificação](../../outputs/marco_03/verificacao_reproducao.json)

O resultado científico é exploratório. A comparação de ganho investigativo requer maior cobertura na interseção entre serviços e detector e exemplos avaliados de modo independente.
