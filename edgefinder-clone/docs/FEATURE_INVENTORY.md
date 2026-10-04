# Feature inventory

## 1. Estado de evidência

| Status | Significado |
|---|---|
| Confirmed | Exposto diretamente pela URL, pelo HTML da captura ou implementado/testado neste repositório. |
| Publicly described | Família de capacidade descrita publicamente, mas não confirmada no snapshot específico. |
| Inferred from filename | Finalidade de trabalho deduzida do nome do arquivo; precisa de captura/inspeção autorizada. |
| Pending validation | Requer screenshot, export ou inspeção autorizada antes de afirmar paridade. |
| Implemented fixture-only | Existe no app, mas os valores são determinísticos e não são dados live. |

A auditoria individual está em [`PAGES_AUDIT.md`](PAGES_AUDIT.md). Ela é a fonte de verdade para o mapeamento das 32 capturas.

## 2. Inventário confirmado do material de referência

- Google Looker Studio / Data Studio.
- Título: `EdgeFinder Free Week: 8/31/2026-9/7/2026`.
- Filtro `USOIL` presente no contexto da URL de referência.
- Página `Asset Scorecard` e navegação lateral visíveis no HTML de snapshot.
- 32 arquivos HTML exportados em `pages/`, identificados individualmente em `PAGES_AUDIT.md`.
- Os snapshots carregam runtime Google, SVG/base64 e metadados de sessão; não são componentes de produção.

Não está confirmado pelo snapshot: fórmula, pesos, fonte, timestamp real, cobertura histórica, unidade, estado padrão dos filtros, sincronização entre gráficos ou direitos de reutilização.

## 3. Estado real do produto próprio (atualizado em 10/09/2026)

| Área | UI atual | API atual | Dados | Próximo passo |
|---|---|---|---|---|
| Overview | Completa | Overview + scanner + health | Live (Twelve Data) / fixture | Calibração visual autorizada |
| Scanner | Completa | `/api/scanner` com filtros server-side | Live/fixture | Nada bloqueante |
| Asset analysis | Completa | Overview/chart/factors + idea + backtest | Live/fixture | Timeframes intraday com provider aprovado |
| Macro | Completa | `/api/macro/overview`, `/api/macro/series/{id}` | Live (FRED) / fixture rotulada | Consenso segue indisponível (sem fonte gratuita licenciada) |
| Data health | Completa | `/api/data-health` + `/api/updates-log` | Evidência de cache/log | Nada bloqueante |
| Methodology | Completa | `/api/methodology` | Modelo v0 versionado | Nada bloqueante |
| Watchlists | Local (localStorage) | Nenhuma (por design local-first) | Local | API de persistência só se multiusuário for decidido |
| COT | Completa (Legacy + Disaggregated + trends + velocity) | `/api/cot/{symbol}/*` | Live CFTC (sem chave) | Interpretação trend-following vs contrarian permanece não decidida |
| Sentiment | Indisponível honesto | Nenhuma | Disabled | Sem fonte gratuita licenciável (G7) |
| Seasonality | Completa | `/api/seasonality/{symbol}` | Amostra armazenada (rotulada) | Backfill histórico mais longo |
| Heatmaps | Completas (econômicas multi-região + mercado) | `/api/economic-heatmap/{region}`, `/api/market-heatmap/{symbol}` | Live FRED / derivado rotulado | Nada bloqueante |
| History/backtests | Completas | score-history, updates-log, backtest/{scenario} | Snapshot persistido + replay determinístico | Snapshots de score históricos (hoje: trigger proxy rotulado) |
| Correlations | Pendente na UI | `/api/assets/{symbol}/correlations` | Derivado da amostra diária (rotulado) | Visualização na Asset analysis |

## 4. Capability map

### A. Instrument discovery and rankings

- Universo de ativos, busca, filtros e ranking.
- Watchlists e grupos salvos.
- Bias/context score com breakdown.
- Sort por score, retorno, classe, timeframe, completude e freshness.

### B. Macro/fundamental context

- Calendário econômico com actual/forecast/previous.
- Rates/yields, dólar e relações cross-asset.
- GDP, forecast, PMI, strength e surprise por região.
- Heatmaps AU, CN, EU, JP, UK e US.

### C. Sentiment and positioning

- Retail long/short.
- COT latest/history/trends/velocity.
- Volatilidade/opções.
- News/social, somente com fonte e licença aprovadas.

### D. Technical and market structure

- Preço, retornos, OHLCV, EMA/RSI/ATR, tendência, níveis, volume.
- Heatmaps de market, momentum e volatility.
- Multi-timeframe e qualidade de feed.

### E. Seasonality, history and scenarios

- Monthly seasonality.
- Real yield history.
- Score history.
- Scenario backtests.
- Data updates log.

### F. UX safety

- Dados observados, normalizados e derivados claramente rotulados.
- Stale, delayed, missing, error e disabled por capability.
- Sem execução, ordem, posição, automação ou promessa de retorno.

## 5. Sequência de entrega

1. Decisões de fonte, mapping do USOIL e escopo.
2. Schemas/envelopes executáveis e fixtures de qualidade.
3. MVP núcleo: Overview, Scanner, Asset analysis, Macro, Calendar, Methodology, Health.
4. Primeiro provider live e pipeline de cache.
5. Macro series/heatmaps e histórico.
6. Seasonality, COT, correlação e heatmaps técnicos.
7. Surprise/carry e apenas então Trade Ideas/Backtests.
8. Paridade visual baseada em evidência autorizada.

## 6. Decisões ainda necessárias

- Functional equivalence, visual equivalence, reprodução licenciada ou produto inspirado.
- Universo focado ou 39 ativos desde o MVP.
- Fonte primária de preço: provider comercial, exchange ou adapter MT5 somente leitura.
- Fontes e orçamento para calendário, macro, COT, sentiment, options, news e consenso.
- Persistência local versus hosted/multiusuário.
- Semântica/compliance de `bias`, `setup`, `trade idea` e ranking.
- Retenção, exportação, atribuição e tratamento de dados pessoais nos snapshots.
