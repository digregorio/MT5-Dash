# Prophet H4 — validação offline | Pepperstone MT5

O ensaio verifica se o Prophet reduz o erro ao prever a amplitude relativa da próxima barra H4, `100 × (máxima − mínima da próxima barra) / fechamento da barra atual`, frente a referências simples. Não estima direção, níveis de preço ou rentabilidade.

**Veredito confirmatório v3: XAUUSD — `insufficient_data`; NAS100 — `insufficient_data`.** Esse caminho permanece bloqueado por falta de calendário histórico de cotação, correspondência de relógio e base Bid/Last documentadas.

**Atualização observacional v2: XAUUSD — `insufficient_evidence`; NAS100 — `insufficient_evidence`.** A via separada consumiu as barras reais observadas, congelou o desenvolvimento, abriu o holdout uma vez e foi auditada. Ela produz evidência observacional, mas não `eligible_for_shadow`: não há denominador independente de slots programados nem confirmação histórica de chegada das barras.

## Resultado observacional v2

O pacote foi preparado com `mode=observational` a partir de
`imports/pepperstone-h4-observed-v2`, sem reescrever o snapshot e sem consultar
MT5, conta, banco operacional ou runtime. Os timestamps `open_at_utc` e
`close_at_utc` foram consumidos como serializados; não foi aplicada a conversão
de relógio UTC+2/+3. A base Bid/Last permanece não registrada
(`MT5_OHLC_basis_unrecorded`) e `available_at` é `reconstructed_as_of`, igual ao
fechamento da barra.

A política observacional aceitou transições de 3h45–4h15 ou 24–56h. Outras
transições foram ambíguas. O snapshot teve 1.602 barras XAUUSD e 1.606 NAS100;
houve uma transição ambígua em cada ativo após a política revisada, resultando em
1.600 e 1.604 pares contínuos, respectivamente. As partições observadas tiveram
cobertura estrutural de 100% nos arquivos derivados: XAUUSD 762/360/480 barras e
NAS100 766/360/480, em aquecimento/desenvolvimento/holdout.

| Ativo | Pares holdout | Prophet selecionado | Baseline campeão | MAE Prophet | Skill vs campeão | Limite inferior bootstrap | Cobertura da banda | Interval score Prophet / referência |
|---|---:|---|---|---:|---:|---:|---:|---:|
| XAUUSD | 479 | `prophet_005_dw2` | `seasonal_median` | 0,2896 | 2,68% | −1,67% | 83,72% | 1,4295 / 1,4627 |
| NAS100 | 479 | `prophet_001_dw2` | `seasonal_median` | 0,3542 | 3,53% | −15,80% | 75,57% | 1,8334 / 1,7254 |

Os valores de skill são calculados contra o baseline correspondente nas mesmas
origens. No holdout, XAUUSD teve skill pontual positiva contra todas as cinco
referências, mas os limites inferiores bootstrap não foram positivos para todas.
NAS100 perdeu para `ewma010`, `mean20` e `median20`, apesar de superar o
`seasonal_median` pontualmente. XAUUSD ficou dentro da faixa nominal de cobertura
e teve interval score menor que a referência; NAS100 ficou dentro da faixa de
cobertura, mas teve interval score pior que a referência. Esses números não
mudam o veredito observacional conservador.

O desenvolvimento foi congelado com 359 pares por ativo; o holdout foi avaliado
com 479 pares por ativo e 16 semanas presentes. A única exclusão de cobertura
registrada por ativo foi `no_scheduled_target:2026-11-27T20:00:00+00:00`, porque
não havia uma próxima barra observada no arquivo. Não houve preenchimento de OHLC
nem salto para uma barra posterior.

Artefatos da via observacional:

| Artefato | SHA-256 |
|---|---|
| `imports/pepperstone-h4-observed-v2/preregistration.json` | `429181d279e205c737b62d4281bb78e048a35d63fe0627e8a5504d5ef254357c` |
| `imports/pepperstone-h4-observed-v2/observed_reconciliation.json` | `446fbab588e41f5e9c9a81ca4d8faf7e3ed716a0f4a7fa04dcd1743ffa1e4f8c` |
| `runs/pepperstone-h4-observed-v2/evaluation-20261205T181134207553Z/manifest.json` | `c4b5771129fa92251976664ac58d7ce4cafa20d36f107aaeeb4c3b817f4062f5` |
| `runs/pepperstone-h4-observed-v2/evaluation-20261205T181134207553Z/metrics.json` | `04ff20a1792f55d9b739385c7145403776bbc57aa75051cb4aac9549ee6a72ba` |

A auditoria independente do diretório de avaliação retornou `ok=True`, sem
razões. A avaliação foi aberta uma única vez para esta inscrição. O resultado é
pesquisa observacional offline; não autoriza sombra, dashboard, ICT, ordens,
banco ou runtime operacional.

## Fonte e cortes congelados

- Snapshot local `mt5-snapshot-20251205`, capturado em `2026-12-05T09:49:40.840842Z` via API histórica do MetaTrader 5. O nome do diretório é legado; a data de captura vem do manifesto. A identificação Pepperstone foi confirmada pelo usuário, não inferida do campo `terminal.company` (MetaQuotes é a fornecedora da plataforma).
- Séries candidatas: `pepperstone-mt5:mt5-snapshot-20251205 / XAUUSD / H4` (Gold vs US Dollar) e `pepperstone-mt5:mt5-snapshot-20251205 / NAS100 / H4` (US Tech 100 Index). Não foram usados aliases, contratos futuros nem outros feeds para preencher lacunas.

| Fase | Início UTC, inclusivo | Fim UTC, exclusivo |
|---|---|---|
| Aquecimento (26 semanas) | 2025-11-17 00:00 | 2026-05-18 00:00 |
| Desenvolvimento (12 semanas) | 2026-05-18 00:00 | 2026-08-10 00:00 |
| Teste final (16 semanas) | 2026-08-10 00:00 | 2026-11-30 00:00 |

## O que a evidência sustenta

Os [horários oficiais da Pepperstone](https://pepperstone.com/en/about-us/trading-hours) informam horários normais de negociação e o relógio de servidor (UTC+2 fora do horário de verão dos EUA; UTC+3 durante). Os [avisos históricos consultados](pepperstone-h4-calendar-2025-2026.json) fornecem exceções datadas. Não foi verificada uma tabela mensal aplicável para janeiro, setembro, outubro ou novembro de 2026; o aviso de dezembro de 2025 cobre o Ano Novo, não o restante de janeiro. A consulta a arquivos públicos não demonstra ausência de outras exceções.

O diagnóstico interpreta o `+00:00` legado como serialização do relógio do servidor, seguindo o tratamento de `rates.time` em [`operational_runtime.py`](../../services/operational_runtime.py) e [`trade_enrichment.py`](../../services/trade_enrichment.py). A [referência genérica da API MT5](https://www.mql5.com/en/docs/python_metatrader5/mt5copyratesrange_py) descreve retorno em UTC. A regra operacional e o calendário público sustentam a hipótese usada na reconciliação; não substituem a confirmação independente da correspondência entre rótulo, UTC e barras no terminal deste feed. O snapshot original não foi reescrito.

Horários de **negociação** não certificam horários históricos de **cotação** nem fechamento dos candles. A API [SymbolInfoSessionQuote](https://www.mql5.com/en/docs/marketinformation/symbolinfosessionquote) descreve sessões por dia da semana, não um arquivo de exceções históricas. A documentação do [modo de gráfico](https://www.mql5.com/en/docs/constants/environment_state/marketinfoconstants#enum_symbol_chart_mode) distingue Bid de Last, mas o snapshot não registrou esse modo para os símbolos. Disponibilidade no fechamento seria `reconstructed_as_of`: não há timestamps observados de chegada nem histórico de revisões.

## Reconciliação por ativo

Cada célula mostra **aberturas do snapshot que coincidem com slots candidatos / slots candidatos**. O denominador foi construído a partir dos avisos, sem usar as barras observadas; nos meses sem tabela, aplicou-se a sessão normal apenas para diagnóstico. As taxas não são a cobertura de barras válidas do protocolo, mesmo quando atingem 100%.

| Ativo | Linhas no snapshot | Aquecimento | Desenvolvimento | Teste final (só timestamps) | Veredito |
|---|---:|---:|---:|---:|---|
| XAUUSD | 1.602 | 761/761 | 357/357 | 479/479 | `insufficient_data` |
| NAS100 | 1.606 | 763/764 | 356/356 | 479/479 | `insufficient_data` |

- **XAUUSD:** há duas aberturas não previstas pelo calendário candidato, em **19/06** e **03/07 de 2026**, às `20:00` do servidor (`17:00Z` na conversão candidata), exatamente quando os avisos indicam fechamento. Nenhum slot candidato contido nas partições ficou sem abertura correspondente.
- **NAS100:** há cinco aberturas não previstas às `20:00` do servidor: **27/11/2025** e **16/02/2026** (`18:00Z`), **25/05**, **19/06** e **03/07/2026** (`17:00Z`). Além disso, o slot candidato de **19/01/2026** às `20:00` servidor (`18:00Z`) não consta no snapshot. Sem o aviso aplicável de janeiro, não é possível dizer se foi uma lacuna ou um fechamento programado.
- **Cortes:** três aberturas observadas por ativo foram excluídas por cruzarem os limites de início, desenvolvimento e teste: `2025-11-16 22:00Z`, `2026-05-17 21:00Z` e `2026-08-09 21:00Z`. Um slot que cruza o fim exclusivo (`2026-11-29 22:00Z`) não integra o denominador nem foi observado na aquisição. Não se uniram duas barras pulando um slot que cruza o corte.

## Decisão e reprodução — via confirmatória v3 (histórico)

`prepare-mt5` gerou reconciliação e pré-registro diagnósticos, sem exportar CSV canônico de preços. `develop` publicou `insufficient_data` por ativo, com `freeze.json` sem ativos elegíveis e `predictions.csv` sem previsões. `evaluate` não foi chamado para a via confirmatória v3. O `audit` desse resultado verifica integridade dos artefatos e os estados publicados, não desempenho preditivo. Os mínimos e cortes do [protocolo](../superpowers/specs/2026-12-05-prophet-h4-evaluation-protocol.md) não foram reduzidos; os mínimos baseados em rótulos e previsões não foram medidos.

Artefatos locais (fora do Git, com o snapshot e sem publicação de preços):

| Caminho relativo a `data/research/prophet_h4/` | SHA-256 |
|---|---|
| `imports/pepperstone-h4-prepared-v3/preregistration.json` | `b3a1680b474b3fc825811c50f04c1b837c2b984da8c49aaf4e325b2e1cc1c4aa` |
| `imports/pepperstone-h4-prepared-v3/calendar_reconciliation.json` | `6738815e3732ed10e526d96c0c374885b4d2638baff1dbaf2fb9cc8ef6c078d9` |
| `runs/pepperstone-h4-status-v3/manifest.json` | `2f84cdfed0aee08e1274c665ce7390629787a40d063089c48d477d182df3f086` |

A auditoria da execução confirmatória devolveu código `0`. Foi conferida também a cadeia de hashes do snapshot, calendário público transcrito, reconciliação, protocolo, código, dependências e pré-registro. A suíte isolada passou com **63 testes** nessa execução histórica; a suíte geral não foi validada: a execução com parada na primeira falha chegou a `test_on_demand_review_valid`, de ICT, que devolveu `not_configured` em vez de `valid`. A execução observacional v2 posterior passou com **70 testes**; comandos de reprodução e restrições estão no [runbook](prophet-h4.md). Para repetir qualquer preparação, use novos diretórios de saída.

Para liberar nova tentativa com esses cortes, falta comprovar o calendário histórico de **cotações e formação de barras** para cada símbolo e feed, incluindo os meses e horários em conflito, confirmar a interpretação UTC do snapshot e documentar a base Bid/Last do histórico. Só depois se pode verificar cobertura confirmatória e refazer o pré-registro offline; acrescentar mais barras ou usar outro feed não resolve a falta de proveniência. Nada foi promovido a dashboard, scoring ICT, ordens, banco ou runtime operacional.
