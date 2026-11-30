# Cloud Telescope Dataset 3 — extração, clusterização e gráficos

Pipeline de pesquisa para analisar capturas PCAP do Cloud Telescope Dataset 3.
O projeto **não** faz consultas a RIPEstat nem classifica automaticamente IPs como maliciosos.

## O que é integral e o que é amostral?

- A **auditoria** percorre todos os PCAPs do ZIP quando não há `--max-arquivos` e pode agregar **todos os IPs observados** com `--perfil-origens`.
- O **histórico individual**, a **clusterização** e os gráficos de **G1–G7** são calculados para a **amostra configurável** selecionada no segundo script.
- **Não é uma clusterização de todos os ~1,86 milhão de IPs do estudo original.** Fazer isso exigiria outro planejamento de processamento e armazenamento. A amostragem é estratificada por volume e as proporções de cada grupo não representam necessariamente a população total.
- Os rótulos G1, G2, etc. são recalculados a cada clusterização e não representam grupos imutáveis. Reproduzir exatamente os grupos anteriores requer a mesma seleção, versão das dependências, parâmetros e arquivos.

## Estrutura

```text
scripts/
  extrair_metricas_pcaps.py        # Entrada para análise do ZIP
  processamento.py                 # Progresso e retomada
  capturas.py                     # Leitura binária dos pacotes
  metricas.py                     # Contadores de tráfego
  banco.py                        # Persistência SQLite da auditoria
  exportacao.py                   # CSVs da auditoria
  analisar_distribuicao_ips.py    # Distribuição de volume entre todas as origens (opcional)
  piloto_perfis_ips.py            # Entrada: selecionar/historico/exportar
  perfis_banco.py                 # SQLite de histórico e bitmaps
  perfis_amostragem.py            # Seleção estratificada
  perfis_historico.py             # Histórico por IP/dia
  perfis_exportacao.py            # Histórico CSV por dia e mês
  clusterizar_perfis_ampliado.py  # K-Means e gráficos PCA/perfis
  gerar_graficos_temporais_cloud.py # Gráficos por grupo e por IP
  investigar_cve_cloud_telescope.py # Porta TCP em janela de divulgação (opcional)
sql/schema.sql                    # Tabelas da auditoria; carregadas automaticamente
requirements.txt
```

**Somente os scripts de entrada precisam ser executados**. Os demais arquivos são importados automaticamente. O SQLite e as tabelas são criados automaticamente; não é necessário executar o `schema.sql` manualmente. Guarde o ZIP original no computador, fora do GitHub.

## Preparação (PowerShell na raiz do repositório)

Requer Python 3.11 ou 3.12 e dependências de `requirements.txt`:

```powershell
python -m pip install -r requirements.txt
$dataset = 'D:\caminho\para\cloud_telescope_raw_dataset_3.zip'
$env:CLOUD_TELESCOPE_ZIP_PASSWORD = 'COLOQUE_A_SENHA_AQUI'
```

A senha deve ser informada localmente (variável de ambiente ou `--senha`); **não** publique sua senha. O `pyzipper` é necessário para arquivos ZIP protegidos com AES.

## 1. Auditoria do ZIP completo

```powershell
python .\scripts\extrair_metricas_pcaps.py `
  --zip "$dataset" `
  --saida '.\outputs\completo\auditoria' `
  --perfil-origens `
  --relatorio-a-cada 100
```

Sem `--max-arquivos`: processa todos os PCAPs ainda pendentes do ZIP. Com `--max-arquivos 30`: processa só 30 **novos** PCAPs, distribuídos entre meses/regiões. Execuções interrompidas retomam os arquivos concluídos; para tentar os que falharam, use `--repetir-erros`. Não misture ZIPs e não altere `--perfil-origens` na mesma pasta de saída.

Saídas: `auditoria.sqlite`, `resumo_por_arquivo.csv`, `contagens_hora_regiao.csv`, `contagens_dia_regiao.csv`, `portas_destino_dia.csv`, `resumo_geral.json` e outros CSVs de auditoria.

**Verifique** `arquivos_processados` e `arquivos_com_erro` em `resumo_geral.json` antes das próximas etapas. A execução completa pode consumir muito tempo e espaço em disco, dependendo do computador e da quantidade de tráfego.

Opcional, distribuição de volumes para **todas as origens do banco** (não usa K-Means):

```powershell
python .\scripts\analisar_distribuicao_ips.py `
  --banco '.\outputs\completo\auditoria\auditoria.sqlite' `
  --saida '.\outputs\completo\distribuicao'
```

## 2. Amostragem e histórico dos IPs

Exemplo de seleção de **até 10.000 IPs**: 2.000 de baixa atividade, 4.000 de média e 4.000 de alta atividade. O número real depende de quantos IPs cada faixa contém. Os limites são `1–9`, `10–999` e `1.000 ou mais` pacotes na auditoria, respectivamente.

```powershell
python .\scripts\piloto_perfis_ips.py `
  --fase selecionar `
  --banco '.\outputs\completo\auditoria\auditoria.sqlite' `
  --saida '.\outputs\completo\amostra' `
  --baixa 2000 --media 4000 --alta 4000 --semente 42

python .\scripts\piloto_perfis_ips.py `
  --fase historico `
  --zip "$dataset" `
  --banco '.\outputs\completo\auditoria\auditoria.sqlite' `
  --saida '.\outputs\completo\amostra' `
  --somente-auditados `
  --relatorio-a-cada 100

python .\scripts\piloto_perfis_ips.py `
  --fase exportar `
  --saida '.\outputs\completo\amostra'
```

Saídas: `ips_selecionados.csv`, `resumo_ips.csv`, `historico_diario_ips.csv`, `atividade_mensal_ips.csv`, `resumo_piloto.json` e `perfis.sqlite`. Não troque a seleção de IPs ou o modo `--somente-auditados` na mesma pasta de amostra. Para gerar outra amostra, use outro `--saida`.

**Atenção:** se a auditoria tinha apenas 30 PCAPs quando você selecionou os IPs, a amostra **não** vira automaticamente uma seleção do dataset inteiro depois que a auditoria é completada. Para o estudo completo, use uma pasta de auditoria/amostra nova (ou complete a auditoria antes de selecionar).

## 3. K-Means (G1–G7)

```powershell
python .\scripts\clusterizar_perfis_ampliado.py `
  --entrada '.\outputs\completo\amostra' `
  --saida '.\outputs\completo\clusters' `
  --grupos 7 `
  --total-regioes 26
```

Saídas: `ips_clusterizados.csv` (grupo de cada IP amostrado), `resumo_clusters.csv`, `exemplos_representativos.csv`, `validacao_quantidade_grupos.csv`, `indicadores_temporais.csv` e PNGs `grafico_perfis_pca.png`, `grafico_dias_por_perfil.png`, `grafico_portas_por_perfil.png`, `grafico_historico_exemplos.png`. A clusterização exige uma quantidade suficiente de IPs com características distintas; testes pequenos podem exigir `--grupos 3`.

O parâmetro `--total-regioes` define o denominador da característica de proporção de regiões AWS; o padrão é 26 para o estudo original. Se modificar o estudo, confirme essa referência.

## 4. Gráficos dos grupos e dos IPs individuais

```powershell
python .\scripts\gerar_graficos_temporais_cloud.py `
  --entrada '.\outputs\completo\amostra' `
  --clusters '.\outputs\completo\clusters\ips_clusterizados.csv' `
  --saida '.\outputs\completo\graficos' `
  --ips-por-grupo 2
```

Saídas: gráficos comparativos mensais, um PNG de intensidade para cada grupo, três PNGs por IP selecionado (pacotes por mês, portas distintas por mês e datas observadas) e `indicadores_mensais_grupos.csv`. Para restringir a G1 e G4 use `--grupos-foco G1 G4`; para IPs informados manualmente use `--casos IP1 IP2`. O padrão considera outubro/2023 a fevereiro/2024; para outro período, use `--inicio-mes AAAA-MM --fim-mes AAAA-MM`. Zeros em períodos sem capturas não provam que o IP estava inativo.

## 5. Análise de porta próxima de uma CVE (opcional)

```powershell
python .\scripts\investigar_cve_cloud_telescope.py `
  --zip "$dataset" `
  --clusters '.\outputs\completo\clusters\ips_clusterizados.csv' `
  --banco '.\outputs\completo\auditoria\auditoria.sqlite' `
  --somente-auditados `
  --saida '.\outputs\completo\cve_46604' `
  --evento 2023-10-27 --porta 61616 --dias 14
```

Saídas: `serie_diaria_porta.csv`, `serie_diaria_clusters.csv`, `comparacao_clusters.csv`, `por_ip_dia.csv` e três PNGs de tráfego TCP/porta. O script **não detecta exploração de CVE**; apenas compara tráfego para uma porta no entorno de uma data. Quando poucos PCAPs cobrem a janela, muitos zeros podem indicar **falta de observação**, e não ausência de atividade.

## Teste pequeno antes da análise completa

Para repetir o teste dos 30 PCAPs, troque os caminhos para `outputs/teste/...` e acrescente `--max-arquivos 30` na etapa 1. Faça uma amostra menor na etapa 2, por exemplo `--baixa 10 --media 10 --alta 10`. Na etapa 2, mantenha `--somente-auditados`, para reutilizar apenas os PCAPs que passaram na auditoria. Se houver perfis insuficientes, use `--grupos 3` na etapa 3.

**Nunca reutilize `outputs/teste` para publicar resultados da execução integral.** Dados gerados em `outputs/` e ZIPs estão ignorados pelo Git. Para uma publicação reproduzível, registre os parâmetros da execução, a versão do código, o total de PCAPs efetivamente processados e o número de erros.

## Verificações realizadas nesta revisão

- Compilação sintática de todos os scripts Python.
- Pipeline ponta a ponta com ZIP sintético contendo 20 PCAPs, 40 IPs e diferentes protocolos/portas/datas.
- Comparação dos CSVs e agregações SQLite antes/depois da modularização; resultados idênticos no teste.
- Criação de sete clusters e geração de gráficos mensais, individuais e de porta/evento.
- **Não houve nova execução com os 21.326 PCAPs originais nem validação de descompactação AES neste ambiente.**
