# Marco 1 — inventário e arquitetura

## Inventário conferido

| Componente | Código já disponível | Artefato efetivamente produzido |
| --- | --- | --- |
| Extração e auditoria | `extrair_metricas_pcaps.py`, `extrair_comportamento_populacao.py`, `extrair_metricas_regionais.py` | `outputs/completo/auditoria/auditoria.sqlite`, `outputs/populacao_completa/populacao.sqlite`, `outputs/analise_regional/regional.sqlite` |
| Séries | `preparar_series_temporais.py`, `preparar_series_portas.py`, `preparar_atributos_multiescala.py` | Painel regional e histórico em `outputs/ml_regional/`, séries de serviços nos experimentos 02–04 |
| Isolation Forest | `treinar_isolation_forest.py`, `treinar_isolation_forest_portas.py`, `treinar_modelos_multiescala.py`, `experimento05_atributos.py` | Exp. 01 regional e Exp. 03 por portas com CSV e JSON. Exp. 04 tem piloto global, regional e serviços, com CSV e joblib. Exp. 05 fez IF cronológico para previsão, com outra parametrização |
| Referência NB2 | `experimento06_referencias.py` | `outputs/experimento_06/painel_diario_referencias.csv` e tabela dos ajustes por semana e escopo. Cada dia contém o resíduo de Pearson, média e intervalos nominais, quando calculados |
| Episódios | `consolidar_episodios.py` | Catálogo piloto Exp. 04 com 339 IDs, 27 regionais e 312 de serviço, e 547 linhas de dias sinalizados com vínculo nativo |
| Eventos externos | `validar_dataset_b.py`, `validacao_contexto_eventos.py` | Dataset B v0.2 com 26 eventos, fontes, vínculos, indicadores e hipóteses regionais |
| Avaliações | `avaliar_eventos_regionais.py`, `validar_metodologia_regional.py`, `experimento06_estudo.py` | Tabelas de efeito e controles. Exp. 06 tem 11.466 linhas evento–âncora–escopo–região–janela no CSV de efeitos. O `episodio_id` está ausente nos artefatos de associação |

O banco regional tem 7.753.891.840 bytes. Foram conferidos 26 regiões, 156 dias UTC de 01/10/2023 a 04/03/2024, 4.056 posições região–dia, 3.972 com registro de sensor e 84 sem registro. São 15.884 linhas em `diario` e 22.731 em `sensor_dia`. Os 541.251.661 pacotes IPv4 se dividem em 433.913.530 TCP, 19.183.825 UDP, 87.920.601 ICMP e 233.705 outros. A diferença de 243 pacotes em relação à auditoria é IPv6.

| Tabela do SQLite regional | Chave primária | Granularidade e uso |
| --- | --- | --- |
| `diario` | `(regiao, dia, classe)` | Contagem total e por protocolo. Somar classes |
| `sensor_dia` | `(regiao, dia, sensor)` | Sensor distinto identificado no dia |
| `portas_diarias` | `(regiao, dia, classe, protocolo, porta)` | Pacotes por porta de destino. O sentinela `-1` fica fora dos escopos de serviço |
| `ip_regiao_dia`, `ip_regiao` | Consultáveis no manifesto de auditoria | Tabelas auxiliares de IP e prefixo. Há índices com prefixos de região ou de /24 |
| `arquivos`, `meta` | Consultáveis no manifesto de auditoria | Proveniência e processamento dos PCAPs |

As três primeiras tabelas são `WITHOUT ROWID`. Consultas por `regiao` e intervalo em `dia` aproveitam a chave primária. Um filtro só por data em `portas_diarias` varre a tabela. `sensor_dia` depende de pacotes IPv4 classificados. Ele indica presença observada e deixa o funcionamento efetivo de sensores silenciosos indeterminado. `duracao_s` no CSV de auditoria é tempo de processamento. Os SQLite de perfis, distribuição B1, investigação seletiva e auditoria de PCAP usam outras granularidades.

Python 3.12.5 e SQLite 3.45.3 foram verificados no ambiente. Os ensaios antigos usam NumPy, pandas, Matplotlib e scikit-learn, com SciPy e statsmodels nos ajustes NB2. O piloto Exp. 04 serializou os modelos com scikit-learn 1.9.1. O manifesto legado fixa 1.8.0. A integração lê escores exportados, sem deserializar estimadores. O inventário anterior documenta manifests idênticos de eventos e cópias de entrega, que continuam como histórico. [Auditoria anterior](auditoria_e_protocolo_experimental.md)

### Sobreposições e diferenças entre caminhos legados

- A preparação temporal aparece nos scripts regionais, de serviços e multiescala. As decisões científicas dessas versões pertencem aos experimentos que as produziram. O leitor do Marco 1 se limita à grade e aos agregados.
- Os escores IF usam `dia_utc/score_anomalia/sinalizado_iforest` em parte do legado e `data_utc/pontuacao_anomalia/anomalia_iforest` no Exp. 04. Picos positivos e sinal geral de anomalia são medidas diferentes.
- Há versões em `outputs/experimento_04/piloto` e cópias reduzidas em `arquivos_para_analise`. Os comandos antigos que procuram `completo` precisam de caminho explícito para este recorte.
- Catálogos global, regional e de serviço têm escalas e proveniências distintas. O sentinela de episódio regional usa `protocolo=-` e `porta=-1`. O adaptador transforma isso em `TOTAL` e mantém a versão.
- Alguns scripts antigos de relatório criam índices no SQLite. O Marco 1 usa um leitor dedicado com URI `mode=ro` e `PRAGMA query_only=ON`.
- O teste padrão usa `python -m pytest`. Os antigos arquivos `testar_*.py` podem exigir execução direta. O lançador `py` pode não resolver o mesmo Python que `python` neste ambiente.
- O checkout detectado pelo Git é o ancestral `C:/Users/Murilo`. A proveniência do Marco 1 usa hashes dos arquivos locais. O JSON publicado do Exp. 06 registra hashes de código diferentes de alguns scripts hoje presentes. A integração consome o CSV publicado e seu manifesto, que juntos definem a fonte dessa avaliação.

## Fluxograma

```mermaid
flowchart TD
    Conf["Configuração e manifesto de fontes"] --> SQLite["Leitor SQLite somente leitura"]
    Conf --> D["Adaptador de escores existentes"]
    Conf --> Ep["Adaptador do catálogo de episódios existente"]
    Conf --> Ev["Adaptador Dataset B versionado"]
    Conf --> Aval["Adaptador de avaliações existentes"]
    SQLite --> S["Contrato de séries UTC"]
    D --> P["Contrato de pontuações IF e NB2"]
    Ep --> E["Contratos de episódios e dias sinalizados"]
    Ev --> B["Contrato de eventos e fontes"]
    Aval --> A["Contrato de avaliação"]
    S --> P
    P --> E
    B --> A
    E -. "Chave de vínculo eventual" .-> C["Contrato de correspondências"]
    A -. "Chave de vínculo eventual" .-> C
    S --> R["Relatório e hashes de execução"]
    E --> R
    A --> R
    C -. "Extensão futura dependente de rótulos" .-> M["Segundo modelo de associação"]
    R -. "Consumidor futuro dos contratos" .-> L["Interface local"]
```

## Estrutura e decisões

- `cloud_telescope/contratos.py` define colunas, versões e validações.
- `cloud_telescope/repositorio_sqlite.py` é o leitor de séries com consultas parametrizadas.
- `cloud_telescope/adaptadores.py` lê artefatos legados e preserva IDs, granularidade e proveniência.
- `cloud_telescope/pipeline.py` conecta os contratos, valida as relações e exporta os resultados.
- `config/marco_01.json` congela limites, escopos e fontes. A entrada `python -m cloud_telescope` é o ponto de execução.
- Módulos futuros devem produzir os mesmos contratos. Uma interface pode ler os resultados e solicitar execuções por configuração. O núcleo mantém a responsabilidade pelas operações científicas.
- A etapa de episódios consome resultados já publicados do Exp. 04. As avaliações do Exp. 06 conservam a janela original, inclusive quando ultrapassa o recorte. A presença de episódio e evento na mesma região e em dias próximos permanece evidência de integração técnica.
- Um modelo de associação depende de adjudicação independente, exemplos favoráveis, contrários e indeterminados e validação por acontecimento e período. A extensão começa após o Marco 1.

## Recorte para a integração mínima

`me-south-1`, de 16 a 26/11/2023 UTC, com `TOTAL` e `TCP/80`. O agregado regional E00021 começa em 18/11 e o evento do Bahrein tem referência em 21/11. O catálogo do Exp. 04 dá a relação nativa entre dias sinalizados e episódio. O evento tem fontes F009 e F010 sem data de publicação apurada e carece de porta documentada. A hipótese regional prévia é exploratória. A avaliação existente usa chaves de evento, região, âncora, escopo e janela.

[Contratos versionados](marco_01_contratos.md) · [Validação e critérios de encerramento](marco_01_validacao.md)
