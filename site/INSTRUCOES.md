# Cloud Telescope Dataset 3 — site local de apresentação

## Abrir e navegar

Dê um duplo clique em [index.html](index.html) para abrir o site no navegador. O comando abaixo também abre a página pelo PowerShell, a partir da raiz `cloud_telescope_dataset3_revisado_github`.

```powershell
Start-Process -FilePath (Resolve-Path -LiteralPath 'outputs/site_apresentacao_ia_2026_2/index.html').Path
```

A página funciona com arquivos locais. No repositório, os caminhos relativos partem de `outputs/site_apresentacao_ia_2026_2/`.

Para percorrer o projeto rapidamente, use o menu para passar pela cobertura dos dados, pelo método e pelos resultados. Selecione uma região AWS no resumo de fevereiro e use as abas de casos para alternar entre Osaka (V01), Seul (V02) e o controle (V09). Os gráficos podem ser ampliados e os detalhes técnicos podem ser expandidos durante a demonstração. O [dashboard v03](../investigacao_if_v03/dashboard/index.html) oferece a exploração detalhada das séries e decisões.

Clique em **Apresentar** para abrir o modo de tela grande. Um roteiro de cerca de 45 segundos passa pelo **Problema** (8 s), **Método** (12 s), **Resultados** (12 s) e **Casos** (13 s, começando por Osaka). Use os botões ou as setas esquerda e direita para avançar manualmente e `Esc` para voltar ao site.

## Levar para outro computador

Na raiz do projeto, indique uma pasta nova para o [copiador](copiar_site.py). Leve essa pasta inteira e abra o `index.html` no subdiretório que o comando indicar. A cópia reúne o site, os recursos locais do painel v03, os gráficos e as fontes usadas pela página. O navegador abre a cópia diretamente.

```powershell
python -B outputs/site_apresentacao_ia_2026_2/copiar_site.py 'C:/Users/Murilo/Downloads/cloud_telescope_site_portatil'
```

## Fontes e reprodução

| Material | Uso na página |
| --- | --- |
| [Resumo técnico v03.1](../fechamento_ia_2026_2/RESUMO_TECNICO_ENTREGA.md) e [manifesto](../fechamento_ia_2026_2/manifesto.json) | Metodologia, proveniência e limites da interpretação |
| [Configuração congelada](../fechamento_ia_2026_2/configuracao_congelada.json) e [resultados da auditoria](../fechamento_ia_2026_2/auditoria/resultados.json) | Parâmetros finais, cobertura, contagens, contraste entre calibrações e comparação histórica com NB2 |
| [Comparação regional](../investigacao_if_v03/regional/comparativo_regional.csv), [resumo de estabilidade](../investigacao_if_v03/estabilidade/resumo.json) e [estabilidade por região](../investigacao_if_v03/estabilidade/resumo_regional.csv) | Indicadores por região e variação das decisões entre sementes |
| [Fichas corrigidas](../fechamento_ia_2026_2/casos/casos.csv), [contexto diário](../fechamento_ia_2026_2/casos/contexto.csv), [atributos](../fechamento_ia_2026_2/casos/atributos.csv) e [sensibilidade](../fechamento_ia_2026_2/casos/sensibilidade_resumo.csv) | Séries, referência histórica e exploração por família |
| [Cobertura](../investigacao_if_v03/regional/cobertura_integral.png), [comparação de fevereiro](../investigacao_if_v03/regional/comparativo_fevereiro.png), [estabilidade](../investigacao_if_v03/estabilidade/estabilidade_26_regioes.png), [V01](../fechamento_ia_2026_2/casos/graficos/V01.png), [V02](../fechamento_ia_2026_2/casos/graficos/V02.png) e [V09](../fechamento_ia_2026_2/casos/graficos/V09.png) | Figuras experimentais reaproveitadas por caminhos relativos |

O primeiro comando regenera o [arquivo de dados](dados.js) a partir dos artefatos existentes. O segundo verifica a reprodução sem gravar arquivos. Execute ambos a partir da raiz do repositório.

```powershell
python -B outputs/site_apresentacao_ia_2026_2/gerar_dados.py
python -B outputs/site_apresentacao_ia_2026_2/gerar_dados.py --verificar
```

O navegador usa o arquivo JavaScript gerado para acessar os valores com o endereço local `file:`. O site reaproveita a paleta azul-marinho e verde-petróleo, os padrões de cartões e seleção regional do dashboard e os gráficos PNG publicados. A apresentação funciona com HTML, CSS e JavaScript locais.

## Registro técnico da revisão v02

A revisão acrescentou quatro etapas interativas do método, comparação com as mesmas árvores sob duas reservas, perfis dos protocolos de cada região frente à rede e gráficos focalizados por família nos três casos. A árvore de demonstração é ilustrativa. As medidas, escores, decisões e ensaios de sensibilidade exibidos vêm das fontes da v03.1.

A página apresenta a referência experimental congelada. Ela usa Isolation Forest ABC compartilhado, reserva regional de 28 dias, regra +1, P5 e semente 42 no escopo TOTAL. Fevereiro de 2024 teve 35 alertas em 754 decisões, em 12 regiões. O ganho líquido de +6,22 pontos percentuais compara duas políticas de reserva com a mesma floresta e com intervenções sintéticas pareadas. [Resultados e definições](../fechamento_ia_2026_2/RESUMO_TECNICO_ENTREGA.md)

Fevereiro participou do refinamento. As decisões variaram entre sementes e o conjunto carece de rótulos naturais independentes para medir precisão em incidentes reais. Os alertas orientam triagem e investigação, com atribuição causal em aberto. A página estática resume as 26 regiões e três casos já documentados. [Limitações científicas](../fechamento_ia_2026_2/RESUMO_TECNICO_ENTREGA.md)

Os 218 testes de regressão passaram. A abertura via `file:` no Edge conferiu as 26 regiões, os três casos, a explicação do método e os modais. As quatro cenas da apresentação couberam sem rolagem em 1024×576, 1280×720 e 1920×1080. O gerador reproduziu `dados.js` byte a byte também na cópia portátil.
