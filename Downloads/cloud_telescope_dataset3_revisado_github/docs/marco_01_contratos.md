# Marco 1 — contratos de dados v1.0.0

Todos os campos listados são obrigatórios no esquema. O valor pode estar ausente apenas quando indicado. Os arquivos usam CSV UTF-8 com cabeçalho, vazios para ausentes e datas sem fuso textual no formato `YYYY-MM-DD`, representando dias UTC. Datas civis recebidas sem hora são dias registrados e conservam a precisão original. Instantes ISO 8601 exigem offset explícito e são convertidos para UTC com sufixo `Z`. As janelas têm limites inclusivos.

`regiao` identifica a região AWS do sensor de destino, consultada no banco. `escopo` é `TOTAL`, `TCP`, `UDP`, `ICMP`, `OUTROS` ou `TCP/n` e `UDP/n` com porta canônica de 0 a 65535. Regiões de acontecimentos externos são contexto documental. `fonte_id` referencia uma entrada do manifesto de execução com caminho, layout ou versão, tamanho e hash. Para SQLite, a impressão digital abrange o esquema e os resultados consultados.

## Séries de tráfego

Chave e granularidade `(regiao, data_utc, escopo)`, uma linha por dia civil UTC e escopo.

| Campos | Tipo ou unidade |
| --- | --- |
| `regiao, data_utc, escopo` | Strings canônicas de região, dia e escopo |
| `cobertura` | Enum `observada` ou `sem_registro` |
| `sensores` | Inteiro positivo, quantidade de sensores distintos identificados. Ausente sem registro |
| `pacotes` | Inteiro ≥0, soma entre classes. Ausente sem registro |
| `estado_trafego` | `observado_positivo`, `observado_zero` ou `ausente` |
| `fonte_id` | ID da fonte do SQLite |

Sensor identificado mais ausência de contagem para determinado escopo equivale a zero pacotes desse escopo. Ausência de sensor identificado equivale a ausência de observação. O contrato atual não identifica uptime real ou exposição em horas.

## Pontuações de detectores

Chave `(regiao, data_utc, escopo, detector, versao_modelo)`, uma linha por detector configurado naquela série.

| Campos | Tipo ou unidade |
| --- | --- |
| `regiao, data_utc, escopo` | Chave da série |
| `detector, versao_modelo` | ID do detector e ID estável da sua versão |
| `medida` | Nome da escala. Piloto `escore_anomalia_if` ou `residuo_pearson_nb2` |
| `valor` | Real finito quando disponível. IF segue escala do artefato. NB2 é resíduo adimensional |
| `sinalizado` | Booleano opcional. IF usa sinal geral. NB2 usa saída nominal do Exp. 06 |
| `estado` | `disponivel`, `sem_pontuacao` ou `sem_cobertura` |
| `fim_ajuste_utc, fora_ajuste` | Dia UTC final de treinamento e booleano, quando identificados |
| `fonte_id` | Versão exportada ou declaração da fonte esperada |

Escores indisponíveis mantêm valor e sinal ausentes. Sinal falso significa que o artefato avaliou a observação e não a sinalizou. Escalas distintas permanecem identificadas.

## Episódios

Chave `episodio_id` com namespace do catálogo, por exemplo `exp04_piloto:E00021`.

| Campos | Tipo ou unidade |
| --- | --- |
| `episodio_id, episodio_id_origem` | ID único e ID publicado |
| `regiao, escopo` | Série alvo |
| `inicio_utc, fim_utc` | Datas inclusivas preservadas |
| `dias_sinalizados` | Inteiro positivo em dias, limitado à duração original |
| `versao_detector` | Versão do IF correspondente à origem |
| `fonte_id` | Catálogo publicado |

O contrato auxiliar `dias_episodio` usa chave `(episodio_id,data_utc)` e campos `regiao,escopo,fonte_id`. A data pertence ao intervalo original, à série consultada e à lista nativa do catálogo. A seleção pode recortar os dias exportados, mantendo o intervalo e a contagem publicados.

## Eventos externos

Chave `evento_id` dentro de `versao_dataset`. O Marco 1 carrega uma versão por execução.

| Campos | Tipo ou unidade |
| --- | --- |
| `evento_id, versao_dataset, categoria, titulo` | Strings do catálogo e sua versão |
| `alcance_contextual` | String opcional da ficha documental |
| `referencia_utc` | Dia da âncora de referência do catálogo |
| `ocorrencia_utc, divulgacao_utc, primeira_publica_utc` | Dias opcionais, com significados distintos |
| `instante_inicio_utc` | Instante opcional convertido para UTC |
| `fontes_ids, servicos_documentados` | Listas de strings em JSON, com IDs documentais e escopos explícitos. Lista vazia indica ausência |
| `fonte_id` | Snapshot do Dataset B, com os vínculos e indicadores registrados no manifesto |

A primeira data pública é a informação registrada no catálogo. Qualquer corte preditivo requer regras adicionais de comprovação documental.

## Avaliações e correspondências

A avaliação usa uma chave natural por evento, região, escopo, âncora, janela e versão. `avaliacao_id` é um identificador determinístico derivado desses campos.

| Campos | Tipo ou unidade |
| --- | --- |
| `avaliacao_id, evento_id, regiao, escopo` | Identificadores e chaves |
| `data_ancora_utc, janela_dias, versao_avaliador` | Data, inteiro positivo de dias de cada lado e versão do artefato |
| `efeito_taxa_log, efeito_nb2_log` | Reais opcionais. Diferenças de medianas de log1p da taxa e do resíduo logarítmico |
| `n_placebos_nb2, n_concorrentes` | Contagens inteiras opcionais. Placebos descrevem suporte e não tamanho independente |
| `recorte_contem_janela` | Booleano que indica se a janela original cabe no recorte do Marco 1 |
| `episodio_id, estado_vinculo` | ID opcional. `sem_vinculo_original` indica que o arquivo fonte não registrou chave de episódio |
| `fonte_id` | Artefato publicado. Efeito e metodologia provêm da execução original |

O contrato `correspondencias` reserva `correspondencia_id, evento_id, episodio_id, tipo_evidencia, versao_metodo, fonte_id`. Os identificadores de evento e episódio precisam apontar para registros existentes. A tabela sai com cabeçalho e zero registros quando as fontes carecem desse vínculo. A arquitetura reserva a possibilidade de estudos posteriores de ligação.

## Validação e compatibilidade

A leitura verifica IDs, unicidade, integridade referencial, normalização temporal, valores finitos, invariantes de cobertura e compatibilidade do esquema SQLite. As tabelas vinculam as fontes por versão e a saída de cada execução traz hashes, configuração e ambiente. Mudanças incompatíveis de significado exigem nova versão do contrato ou adaptador explícito. O manifesto registra limites do recorte e o relatório mostra o suporte de cada etapa.
