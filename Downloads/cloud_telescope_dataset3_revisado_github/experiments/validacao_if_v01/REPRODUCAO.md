# Reprodução da validação IF v01

Execute da raiz do repositório com Python 3.12.5 e as dependências registradas em `dependencias_reproducao.txt`. A versão do detector precisa ser a registrada no manifesto dos modelos assinados. Use os dados e os modelos locais de origem confiável. Consulte `PROTOCOLO.md` para a regra de seleção e os critérios de decisão.

```powershell
python -B -m experiments.validacao_if_v01.execucao --ate piloto --saida outputs/validacao_if/v01_replica
python -B -m experiments.validacao_if_v01.execucao --ate sentinelas --saida outputs/validacao_if/v01_replica
python -B -m experiments.validacao_if_v01.execucao --ate replicacao --saida outputs/validacao_if/v01_replica
python -B -m experiments.validacao_if_v01.relatorios --saida outputs/validacao_if/v01_replica
python -B -m experiments.validacao_if_v01.perfil_rede --run outputs/validacao_if/v01_replica
```

O pré-registro vincula os arquivos de seleção, as versões e o código operacional. Cada estágio só publica seus arquivos depois da validação de chaves e cortes. A retomada confere os hashes do estágio publicado. Use um diretório novo para outra versão da configuração ou do código. O comando carrega os agregados assinados da Fase 2.1 e a publicação da Fase 2.2, sem abrir PCAPs nem editar bancos SQLite.

| Saída | Conteúdo |
| --- | --- |
| `pre_registro.json`, `selecao_regioes.csv` | Identidade do protocolo e escolha regional antes da avaliação. |
| `piloto/manifesto.json` | Classificação, hashes, contagens de chaves repontuadas e ajustes novos. |
| `{piloto,sentinelas,replicacao}/politicas.csv` | Grade esperada, lacunas, decisões, alertas e taxas por limiar. |
| `{piloto,sentinelas,replicacao}/cortes_temporais.csv` | Treino, calibração regional ou compartilhada, provas e versão de cada ajuste. |
| `{piloto,sentinelas,replicacao}/comparacao_variantes.csv` | Spearman e Jaccard na coorte em comum por região e escopo. |
| `{piloto,sentinelas,replicacao}/sinteticos_estratos.csv` | Injeções pareadas por tipo, intensidade, duração, escopo, configuração e limiar. |
| `{piloto,sentinelas,replicacao}/casos_pareados.csv` | Indicadores alterado e original com denominadores e disponibilidade explícitos. |
| `{piloto,sentinelas,replicacao}/modelos_novos_manifesto.csv` | Apenas ajustes adicionais persistidos por lote. Modelos históricos seguem na Fase 2.2. |
| `rede/comparacao_regioes.csv` | Cobertura, alertas, estabilidade, sensibilidade e limitações em fevereiro, por região. |
| `rede/sinteticos_coorte_comum.csv` | ABC compartilhado, ABC regional e AB compartilhado nos mesmos casos completos. |
| `rede/sinteticos_rede_por_tipo.csv` | Painel inteiro e painel sem região-piloto, com incerteza por data UTC. |
| `contexto_alertas_rede.csv` | Alertas de 5% dos desenhos principais, com data, versão, escopo, taxa, dinâmica, composição e referências. |

Os arquivos de escores contêm somente dados agregados e identificadores de modelo. O catálogo original de 660 episódios permanece com seu protocolo e versão.
