# Relatório pós-implementação — paridade das páginas `pages/`

> **Documento histórico (13–17/09/2026).** O corpus de 32 snapshots descrito aqui
> foi removido da árvore e os números de teste/status foram superados. O estado
> atual, página a página, está em [`PARITY_REGISTER.md`](PARITY_REGISTER.md).
> Este arquivo permanece como registro da verificação daquela data.

**Data:** 13/09/2026  
**Implementação verificada em:** `src/main.jsx`, `src/styles.css`  
**Fontes:** 32 snapshots HTML em `pages/`, 4 prints em `prints/`, APIs FastAPI existentes e componentes React integrados.

## Resultado da implementação

A aplicação deixou de usar o HTML estático como tela. O `iframe`/`srcDoc` foi removido e o frontend agora possui:

- `REPORT_PAGES` com uma entrada para cada snapshot;
- navegação por página individual;
- carregamento periódico via API, com refresh de 5 minutos;
- Asset Scorecard recriado em React com controles, indicadores, score split, COT, macro groups, veredictos, technical signal e score history;
- páginas específicas para as variantes de Top Setups, COT e heatmaps regionais;
- estados explícitos `Missing/Source unavailable` quando a fonte correspondente não existe;
- dados reais/fixture consumidos pelos endpoints existentes, sem preencher lacunas com números inventados.

**Validações:**

- `npm run build` — aprovado.
- `py -m pytest` — 140 testes aprovados.
- `git diff --check` — aprovado.
- Busca de `srcDoc`, `originalAssetScorecardHtml` e `Scorecard` vazio — nenhum resultado indevido.

> **Atualização de 17/09/2026:** as linhas de validação acima são de 13/09/2026 (140 testes). A reexecução de ponta a ponta — servidor em modo `fixture`, servidor em modo `live`, build, diff e suíte completa — está na seção **"Verificação de execução (fixture + live) — 17/09/2026"**, no fim deste documento. Resultado atual: `npm run build` aprovado, `git diff --check` limpo, `py -m pytest -q` com **271 aprovados e 2 falhas** de reprodutibilidade descritas na seção 5 daquela verificação.

## Convenções de status

- **Integrada:** possui rota própria no clone e consulta a API/fonte existente.
- **Integrada com fonte ausente:** possui a estrutura da página e mantém o local do dado, exibindo indisponibilidade.
- **Integrada por template de dados:** possui rota própria e usa o tipo de visual correspondente, mas o endpoint entrega somente parte dos campos do modelo.
- **Fixture:** o backend fornece dados determinísticos rotulados como fixture; isso não é exibido como live.

## Análise página por página

| # | Página modelo | Rota do clone | Componente/template | API/fonte | Estado pós-implementação | Divergência restante |
|---:|---|---|---|---|---|---|
| 1 | Asset Scorecard | `?page=scorecard` | `Scorecard` | `/api/assets/{symbol}/overview`, `/chart`, `/scorecard-pack`, `/score-history` | **Integrada** | Valores podem ser fixture quando o provider live não está configurado; campos sem fonte mantêm `No data`. |
| 2 | Forex Scorecard | `?page=forex` | `ForexScorecard` + `Scorecard` | scanner, overview, chart, scorecard-pack | **Integrada** | A composição usa o template React integrado; fonte e cobertura dependem do ativo selecionado. |
| 3 | Top Setups | `?page=top-setups` | `TopSetups` | `/api/scanner` | **Integrada** | Ranking depende das colunas disponíveis no scanner; não inventa colunas ausentes. |
| 4 | Top Setups (Compact) | `?page=top-setups-compact` | `ReportRankingVariant` | `/api/scanner` | **Integrada por template** | O endpoint não possui um payload compacto distinto; a estrutura usa as linhas disponíveis e mantém status. |
| 5 | Top Setups (Macro Only) | `?page=top-setups-macro` | `ReportRankingVariant` | `/api/scanner` + nota de cobertura | **Integrada com fonte ausente** | Não existe endpoint de ranking macro-only; a tela indica que essa fonte/regra não está configurada. |
| 6 | EdgeFinder Score History | `?page=score-history` | `ScoreHistoryPage` | `/api/assets/{symbol}/score-history` | **Integrada** | Histórico disponível é o armazenado pelo sistema; não há backfill proprietário além dos snapshots existentes. |
| 7 | Trade Ideas | `?page=trade-ideas` | `IdeasPage` | `/api/assets/{symbol}/idea` | **Integrada** | Mantém leitura somente pesquisa; não cria execução, alvo, stop ou previsão. |
| 8 | Latest COT Report | `?page=latest-cot` | `CotReportVariant` | `/api/cot/{symbol}/history` | **Integrada por recorte** | O endpoint de latest é representado pelo último relatório da série; fonte CFTC/fixture é indicada. |
| 9 | COT Data History | `?page=cot-history` | `CotReportVariant` | `/api/cot/{symbol}/history`, disaggregated | **Integrada** | Campos ficam limitados ao contrato de COT existente. |
| 10 | COT Trends | `?page=cot-trends` | `CotReportVariant` / `CotTrendsCard` | `/api/cot/{symbol}/trends` | **Integrada** | Fórmula é a derivação documentada do backend, não uma fórmula proprietária inferida. |
| 11 | COT Velocity | `?page=cot-velocity` | `CotReportVariant` / `CotVelocityCard` | `/api/cot/{symbol}/velocity` | **Integrada** | Unidade permanece contratos/delta conforme contrato da API. |
| 12 | Eco Strength Index | `?page=eco-strength` | `ReportDataPage` | macro overview/series não fornece índice dedicado | **Integrada com fonte ausente** | A estrutura permanece, mas o índice específico não é inventado. |
| 13 | Eco Surprise Index | `?page=eco-surprise` | `ReportDataPage` | `/api/calendar` | **Integrada com fonte parcial** | Actual/forecast disponíveis apenas quando o calendário fornece; consenso/histórico completo não existe. |
| 14 | Stock Surprise Meter | `?page=stock-surprise` | `ReportDataPage` | nenhuma fonte de earnings | **Integrada com fonte ausente** | Mostra indisponibilidade; não transforma retorno de ação em earnings surprise. |
| 15 | Carry Trade Scanner | `?page=carry` | `ReportDataPage` | `/api/carry-scanner` | **Integrada** | Valores seguem o status fixture/live do endpoint. |
| 16 | AU Economic Heatmap | `?page=au-heatmap` | `EconomicHeatmap` | `/api/economic-heatmap/AU` | **Integrada** | Linhas dependem do catálogo regional disponível. |
| 17 | CN Economic Heatmap | `?page=cn-heatmap` | `EconomicHeatmap` | `/api/economic-heatmap/CN` | **Integrada** | Linhas dependem do catálogo regional disponível. |
| 18 | EU Economic Heatmap | `?page=eu-heatmap` | `EconomicHeatmap` | `/api/economic-heatmap/EU` | **Integrada** | Região é tratada pela chave `EU` do sistema; não há fonte adicional inventada. |
| 19 | JP Economic Heatmap | `?page=jp-heatmap` | `EconomicHeatmap` | `/api/economic-heatmap/JP` | **Integrada** | Linhas dependem do catálogo regional disponível. |
| 20 | UK Economic Heatmap | `?page=uk-heatmap` | `EconomicHeatmap` | `/api/economic-heatmap/UK` | **Integrada** | Linhas dependem do catálogo regional disponível. |
| 21 | US Economic Heatmap | `?page=us-heatmap` | `EconomicHeatmap` | `/api/economic-heatmap/US` | **Integrada** | FRED/fixture e status por célula são preservados. |
| 22 | GDP Growth | `?page=gdp-growth` | `ReportDataPage` | `/api/macro/series/{series_id}` somente quando houver mapeamento | **Integrada com fonte parcial** | Não existe mapeamento fixo extraído do snapshot; sem série, permanece indisponível. |
| 23 | GDP Growth Forecast | `?page=gdp-forecast` | `ReportDataPage` | nenhuma fonte licenciada de forecast | **Integrada com fonte ausente** | Forecast não é substituído por actual. |
| 24 | Services PMI | `?page=services-pmi` | `ReportDataPage` | nenhuma fonte PMI dedicada | **Integrada com fonte ausente** | PMI não é inventado a partir de outra série macro. |
| 25 | Monthly Seasonality | `?page=seasonality` | `SeasonalityPage` | `/api/seasonality/{symbol}` | **Integrada** | Amostra e método seguem o endpoint armazenado. |
| 26 | Market Heatmap | `?page=market-heatmap` | `ReportDataPage` | `/api/market-heatmap/XAUUSD` | **Integrada** | O endpoint está centrado no ativo solicitado; não cria universo diferente do contrato. |
| 27 | Momentum Heatmap | `?page=momentum-heatmap` | `MomentumHeatmapPage` | `/api/technical-scanners/momentum` | **Integrada com referência** | Matriz impressa do export (24 linhas × 7 colunas, fills condicionais, `fixtures/technical_scanners_reference/momentum-heatmap.json`) + overlay vivo nas 23 linhas com série; 69/115 células de SMA e 0/23 médias (REF-58, D-35). |
| 28 | Volatility Heatmap | `?page=volatility-heatmap` | `VolatilityHeatmapPage` | `/api/technical-scanners/volatility` | **Integrada com referência** | As 50 barras impressas (25 rotuladas) são travadas e redesenhadas; overlay vivo nas 25 rotuladas, 0/25 dentro de 0,5 p.p. e rank correlation 0,67 (REF-59, D-35). |
| 29 | Economic Calendar | `?page=calendar` | `CalendarPage` | `/api/calendar` | **Integrada** | Forecast/actual seguem a disponibilidade do calendário; fixture é rotulado. |
| 30 | Real Yield History | `?page=real-yield` | `ReportDataPage` | `/api/real-yield/US10Y` | **Integrada** | Série é derivada apenas quando nominal e breakeven existem. |
| 31 | Scenario Backtests | `?page=backtests` | `ScenarioBacktestsPage` | `/api/scenario-backtests/{symbol}` | **Integrada com referência** | Matriz impressa do export (18 linhas, `fixtures/scenario_backtests_reference/sp500.json`) + replay em SPY; 0/18 `match` estrito e 5 contagens exatas (REF-57). |
| 32 | Data Updates Log | `?page=updates` | `UpdatesPage` | `/api/updates-log` | **Integrada** | Log vazio permanece vazio; nenhuma atualização é fabricada. |

## Correções principais realizadas

1. Removido o import do HTML original e o `iframe` estático.
2. Criado `REPORT_PAGES` com as 32 páginas nomeadas individualmente.
3. A navegação lateral passou a usar as chaves reais de cada snapshot, sem redirecionar heatmaps para uma única rota genérica.
4. Implementado carregamento de scorecard, histórico, COT, seasonality, heatmaps, rankings, calendário, derivados e logs pelas APIs existentes.
5. Implementado refresh automático de cinco minutos para as consultas de página.
6. O scorecard agora renderiza dados atuais/fixture do backend nos widgets correspondentes.
7. Fontes ausentes são exibidas como indisponíveis; não são substituídas por valores inventados.
8. Variantes que compartilham comprovadamente o tipo de visual usam templates configuráveis, mas continuam possuindo rotas próprias.

## Limitações restantes de dados, não de integração

As seguintes diferenças não são ocultadas porque dependem de fonte que não existe no sistema:

- crowd/retail sentiment;
- earnings/stock surprise;
- GDP forecast;
- PMI produtivo dedicado;
- consenso macro completo;
- news/AI news/geopolitical risk;
- fórmulas proprietárias não expostas pelos snapshots.

Nesses casos, a tela existe e identifica a ausência. Não é correto preencher esses valores usando outro indicador.

## Verificação de execução (fixture + live) — 17/09/2026

Esta seção registra a reexecução completa da matriz acima com os dois modos de backend no ar, para as 32 páginas snapshotadas e também para as rotas que não têm snapshot. Não substitui a análise de 13/09/2026: ela confirma, corrige e quantifica o estado de cada página.

### 1. Método e evidências

| Execução | Como foi iniciada | Guarda de ambiente | Artefato |
|---|---|---|---|
| `fixture` | `py _serve.py fixture` → `127.0.0.1:8199` | `MARKET_DATA_API_KEY`, `FRED_API_KEY`, `SENTIMENT_API_KEY`, `OPTIONS_API_KEY` vazios; `OPTIONS_PROVIDER=tradier`; `LIVE_SYMBOL_ALLOWLIST` removido; `RELEASES_REFRESH_ON_STARTUP=0`; `PERSIST_WARMUP_ON_STARTUP=0` | `_probe_out.txt` (45 endpoints) |
| `live` | `py _serve.py live` → `127.0.0.1:8210` | `.env` real preservado, mas os dois workers pesados de startup desligados (varredura de provider para os 66 símbolos e captura de releases em Chrome headless) | `_probe_live.txt` (25 endpoints do `LIVE_SUBSET`) |
| build | `npm run build` | — | aprovado em 3,34 s: 21 módulos, `dist/assets/index-DRinlXT3.js` 323,56 kB, `index-BjM0XmJG.css` 41,92 kB |
| diff | `git --no-pager diff --check` | — | limpo (exit 0) |

Inventário conferido antes das probes: 43 rotas declaradas em `api/main.py`, 32 snapshots em `pages/`, 33 entradas em `REPORT_PAGES` (`src/main.jsx`).

Os dois servidores foram encerrados depois da coleta. Os auxiliares `_serve.py`, `_probe.py`, `_scan.py` e `_g*.py` são scripts de leitura criados para esta verificação; o `_probe.py` foi estendido com um subconjunto `LIVE_SUBSET` (um endpoint por família de página) para não repetir a varredura pesada no modo com chaves reais.

Observações de modo que afetam a leitura da tabela:

- em `fixture`, `/health` devolve `market_data: fixture`, `macro: fixture`, `positioning: fixture`, `seasonality: fixture`, `catalog: healthy` e — isso mesmo — `consensus_calendar: live`, porque o feed comunitário do calendário não exige chave (ver D2);
- em `live`, `/health` devolveu todos os providers como `live` (`market_data`, `macro`, `release_store`, `crowd_sentiment`, `positioning`, `seasonality`, `consensus_calendar`);
- `/api/data-health` passou de 9 linhas (fixture) para 10 linhas (live), refletindo o provider de mercado ativo.

### 2. Navegação de referência × navegação do clone

A sidebar de referência foi extraída do DOM dos próprios snapshots (atributos `xap-nav-link` / `xap-nav-item-N-label`), não de leitura visual:

| Snapshot | Rótulos extraídos | Observação |
|---|---:|---|
| Market Heatmap | **58** | sidebar completa: 14 grupos + 44 itens |
| COT Trends | 35 | grupos recolhidos no print |
| Asset Scorecard | 27 | grupos recolhidos no print |

Grupos da referência (14): Top Setups, COT Data, Crowd Sentiment, Macro Scanners, Economic Heatmaps, Economic Data, Economic Growth Data, Inflation Data, Labor Market Data, Interest Rates Data, US Housing Data, Market Spreads, Seasonality Scanners, Technical Scanners.

Diferenças estruturais:

1. A navegação do clone tem duas camadas e nenhuma delas reproduz a hierarquia da referência. `REPORT_PAGES` é plano (33 chaves, confirmadas em `src/main.jsx`) e é o que a sidebar de relatório renderiza (`REPORT_NAV`, linha 463). Existe também uma navegação agrupada (`NAV`, linhas 450-458) com 7 grupos e 14 itens — Scorecards, Rankings, Macro, History, Ideas & Scenarios, Options, Reference —, mas a referência tem **14 grupos e 44 itens** (Top Setups com 3 variantes, COT Data com 4 páginas, Economic Heatmaps com 9 regiões, Economic Data com 5 subgrupos, além de Market Spreads, Seasonality Scanners e Technical Scanners).
2. Itens presentes na referência e sem rota no clone: CA Economic Heatmap, NZ Economic Heatmap, CH Economic Heatmap, Manufacturing PMI, Retail Sales, Consumer Confidence, Balance of Trade, BTC/GOLD Ratio, Credit Spreads Tracker, Annual Seasonality, AI News Feed, Geopolitical Risk Tracker, Help.
   - **CA/NZ/CH heatmap: lacuna de fonte *e* de rota.** O catálogo regional aprovado tem seis regiões, não nove: `/api/economic-heatmap/CA`, `/NZ` e `/CH` devolvem **404** com `"detail": "Economic heatmap for 'CA' is not available; approved regions: US, AU, CN, EU, JP, UK"`. Faltam as séries macro regionais e, junto com elas, as rotas de frontend.
   - **Manufacturing PMI, Retail Sales, Consumer Confidence, Balance of Trade: divergência de rota sobre fonte que já existe.** O store de releases (`data/store/releases/`) contém esses indicadores minerados do investing.com, mas não há página que os consuma.
   - **BTC/GOLD Ratio, Credit Spreads Tracker, Annual Seasonality: sem fonte.** Permanecem corretamente fora do clone.
   - **AI News Feed e Geopolitical Risk Tracker: sem fonte.** Já listados nas limitações de dados do documento original.
   - **Help:** item de navegação, fora do escopo de dados.
3. Navegação com aliases herdados: as chaves `setups`, `heatmap`, `macro`, `cot`, `history`, `ideas`, `pcr`, `netvol`, `methodology` e `health` aparecem em `NAV` (`src/main.jsx:49` e `450-458`) e coexistem com as páginas nomeadas equivalentes de `REPORT_PAGES` (`setups` → `top-setups`, `history` → `score-history`, `ideas` → `trade-ideas`, `cot` → `latest-cot`). Também há um item explicitamente desabilitado: `Crowd Sentiment`, com a razão declarada ("Retail sentiment has no free reliable source; module stays disabled") — o mesmo grupo que a referência exibe e que permanece sem fonte.
4. Rota do clone sem snapshot e sem rótulo de referência: **CPI Year x Year** (`?page=cpi-year`), servida por `/api/cpi/{currency}/year-x-year` e `/api/cpi/countries`. A referência tem o grupo "Inflation Data", cujas folhas não aparecem no DOM capturado; portanto a página do clone é coerente com a existência do grupo, mas não tem print modelo em `pages/` para comparação. Na verificação live ela devolveu 22 pontos e último release de 2026-09-11 = 3,4 % (meta 2,0 %), para 8 moedas disponíveis.

### 3. Página por página — o que a API entregou em cada modo

Legenda da coluna **Cobertura**: `live` (payload real na execução live), `fixture` (payload determinístico rotulado), `template` (rota existe e usa o template de visual, mas o endpoint entrega só parte do modelo), `sem fonte` (rota existe e declara indisponibilidade).

| # | Snapshot (page-id) | Rota do clone | Endpoints verificados | Observado: fixture → live | Cobertura |
|---:|---|---|---|---|---|
| 1 | Asset Scorecard (`p_1pe2kd5uzd`) | `?page=scorecard` | `/api/assets/XAUUSD/overview` · `/scorecard-pack` · `/score-history` · `/chart` · `/factors` | quote Twelve Data XAU/USD 4284,32 (+0,475 %, `observed_at` 2026-09-17); pack com 21 colunas e 66 linhas; `instrument_type=spot` | `live` |
| 2 | Forex Scorecard (`p_entcpay0wd`) | `?page=forex` | `/api/instruments` · `/api/scanner` · overview/pack do par selecionado | 66 instrumentos em 6 classes (`commodities`, `crypto`, `equities`, `etfs`, `forex`, `indices`); `inventory_source=curated_development_catalog` | `live` |
| 3 | Top Setups (`p_yccf3kzgfd`) | `?page=top-setups` | `/api/scanner?limit=` · `/api/top-setups` | `/api/scanner` respondeu 3/66 em 200; **`/api/top-setups` estourou o timeout de 90 s do cliente** no modo live (agregado de 66 ativos com coleta de PCR) | `live` com risco de timeout no agregado |
| 4 | Top Setups (Compact) (`p_hdupnjs1qd`) | `?page=top-setups-compact` | `/api/scanner` | não existe payload compacto distinto; a grade usa as mesmas linhas do scanner | `template` |
| 5 | Top Setups (Macro Only) (`p_gg3soog1qd`) | `?page=top-setups-macro` | `/api/scanner` + nota de cobertura | não existe regra de ranking macro-only no backend | `sem fonte` |
| 6 | EdgeFinder Score History (`p_vrujpr74zd`) | `?page=score-history` | `/api/assets/XAUUSD/score-history` | 200 nos dois modos; a série é o histórico gravado pelo próprio sistema (`data/store/score_history/*.jsonl`), sem backfill proprietário | `live` |
| 7 | Trade Ideas (`p_2jzr4uh8rd`) | `?page=trade-ideas` | `/api/assets/XAUUSD/idea` · `/api/ideas` | `idea_state=aligned_bullish`, 3 condições, `composite_score=0.97`, `completeness=0.9`, 2 fatores bull; porém `context.quote_status` ficou `fixture` na mesma execução live (D4) | `live` |
| 8 | Latest COT Report (`p_vq5ja62vyd`) | `?page=latest-cot` | `/api/cot/XAUUSD/latest` · `/api/cot-board` | 23 contratos no board; relatório de 2026-09-08 com próxima publicação em 2026-09-18T21:30Z | `live` |
| 9 | COT Data History (`p_x6pv0bi9ld`) | `?page=cot-history` | `/api/cot-board/history?contract=GOLD` · `/api/cot/XAUUSD/history` | board: `weeks: 104`, 104 pontos, `last_update` 2026-09-11; série do contrato: 26 relatórios | `live` |
| 10 | COT Trends (`p_182xj0vs2d`) | `?page=cot-trends` | `/api/cot-board/trends` · `/api/cot/XAUUSD/trends` | net 134 972 contratos, WoW −1 799 (−1,32 %), média 8s 133 899, direção `falling`; fonte CFTC Disaggregated | `live` |
| 11 | COT Velocity (`p_ljh6ko9j2d`) | `?page=cot-velocity` | `/api/cot-board/velocity` · `/api/cot/XAUUSD/velocity` | board com 3 painéis e 23 linhas; XAUUSD `velocity_direction: accelerating_short` (Δ semanal −1 799, Δ 4 semanas −672, série de 25 pontos) | `live` |
| 12 | Eco Strength Index (`p_unqa9ujhyd`) | `?page=eco-strength` | `/api/macro/overview` (contexto), sem índice dedicado | regime `Curve steepening / rates-sensitive`, `curve_10y_2y=0.33`, `quality=live`; o índice da página continua sem fonte | `sem fonte` |
| 13 | Eco Surprise Index (`p_n5qm8xilrd`) | `?page=eco-surprise` | `/api/calendar` | 4 linhas com `source=development_fixture` e `window=next_7_days` **nos dois modos** (D2) | `fixture` |
| 14 | Stock Surprise Meter (`p_s9xxu4bltd`) | `?page=stock-surprise` | — (nenhuma fonte de earnings surprise) | segue declarando indisponibilidade | `sem fonte` |
| 15 | Carry Trade Scanner (`p_rh8byw7l3c`) | `?page=carry` | `/api/carry-scanner` | **mesmo no modo live**: `status=fixture`, `retrieved_at=2026-09-07T14:30:00Z`, 8 linhas, `method_note` declara taxas fixture e ajuste de volatilidade placeholder (D6) | `template` (nunca `live`) |
| 16 | AU Economic Heatmap (`p_wqts8i8kqd`) | `?page=au-heatmap` | `/api/economic-heatmap/AU` | fixture: 200, 4 séries, períodos 2026-02-09 → 2026-07-09, `coverage_note: "OECD CPI source may lag…"`; a mesma rota atende a região US em live | `fixture`/`live` conforme série |
| 17 | CN Economic Heatmap (`p_befiknrqqd`) | `?page=cn-heatmap` | `/api/economic-heatmap/CN` | região aprovada no catálogo (`approved regions` inclui CN), coberta pela mesma rota parametrizada; não foi probada individualmente nesta rodada | `fixture`/`live` conforme série |
| 18 | EU Economic Heatmap (`p_uaqsd87kqd`) | `?page=eu-heatmap` | `/api/economic-heatmap/EU` | região aprovada; não probada individualmente nesta rodada | `fixture`/`live` conforme série |
| 19 | JP Economic Heatmap (`p_hdhaoe8kqd`) | `?page=jp-heatmap` | `/api/economic-heatmap/JP` | região aprovada; não probada individualmente nesta rodada | `fixture`/`live` conforme série |
| 20 | UK Economic Heatmap (`p_txt26a8kqd`) | `?page=uk-heatmap` | `/api/economic-heatmap/UK` | região aprovada; não probada individualmente nesta rodada | `fixture`/`live` conforme série |
| 21 | US Economic Heatmap (`p_s5c4a45kqd`) | `?page=us-heatmap` | `/api/economic-heatmap/US` | fixture: períodos 2026-02-09 → 2026-07-09; live: períodos 2026-09-03 → 2026-09-11, `consensus_note` explica que a coluna de consenso fica vazia por falta de licença | `live` |
| 22 | GDP Growth (`p_9309v91ydd`) | `?page=gdp-growth` | `/api/macro/series/{series_id}` | live (DGS10): `status=live`, `source=FRED (DGS10)`, `observed_at` 2026-09-15, `freshness_seconds` 213 140, `quality_flags: ["fred.observation_date_is_release_date_estimate"]`; continua sem mapeamento fixo da série de GDP do print | `live` (contexto macro) |
| 23 | GDP Growth Forecast (`p_ra7jqqustd`) | `?page=gdp-forecast` | — (sem fonte licenciada de forecast) | inalterado: declarar indisponível em vez de substituir por actual | `sem fonte` |
| 24 | Services PMI (`p_wa6fla2ydd`) | `?page=services-pmi` | — (sem PMI dedicado na API de páginas) | observação: o store de releases tem `Services PMIS` e `Manufacturing PMIS` minerados, mas nenhum endpoint de página os expõe | `sem fonte` |
| 25 | Monthly Seasonality (`p_q3dgzgkg3c`) | `?page=seasonality` | `/api/seasonality/XAUUSD` | 240 anos-meses de closes armazenados; melhor mês Jan (0,14 %, win 57 %, n=214); `source_detail=stored daily closes (provider)` | `live` |
| 26 | Market Heatmap (`p_3mj3yfv72c`) | `?page=market-heatmap` | `/api/market-heatmap/{symbol}` | modo live devolveu **`status=fixture`** com `momentum_rows` 2 e `volatility_rows` 1, enquanto o quote do mesmo ativo estava `live` na mesma execução (D3) | `fixture` por payload |
| 27 | Momentum Heatmap (`p_to8opdcsxd`) | `?page=momentum-heatmap` | `/api/market-heatmap/{symbol}` (`momentum_rows`) | usa o mesmo payload; nenhum endpoint separado, por desenho | `fixture` por payload |
| 28 | Volatility Heatmap (`p_86eam119xd`) | `?page=volatility-heatmap` | `/api/market-heatmap/{symbol}` (`volatility_rows`) | idem | `fixture` por payload |
| 29 | Economic Calendar (`p_k4izxalncd`) | `?page=calendar` | `/api/calendar` | 4 eventos fixture com `source=development_fixture` nos dois modos; `/health` anuncia `consensus_calendar: live` no mesmo instante (D2) | `fixture` |
| 30 | Real Yield History (`p_xxysbv7azd`) | `?page=real-yield` | `/api/real-yield/US10Y` | **mudança de estado entre modos**: fixture → `status=fixture` com 90 pontos; live → `status=live` com 85 pontos (DGS10 − T10YIE, períodos sem uma das pernas omitidos) | `live` |
| 31 | Scenario Backtests (`p_x83v9v2hzd`) | `?page=backtests` | `/api/assets/XAUUSD/backtest/{scenario}` | 153 observações, janela 2019-06-24 → 2026-08-26 (2 600 closes armazenados), 3 linhas de outcome e limitações declaradas no próprio payload | `live` |
| 32 | Data Updates Log (`p_tqod1pswtc`) | `?page=updates` | `/api/updates-log` | 25 entradas com `status=live`; o log vazio continua vazio, sem fabricação | `live` |
| — | **CPI Year x Year** (sem snapshot) | `?page=cpi-year` | `/api/cpi/USD/year-x-year` · `/api/cpi/countries` | 22 pontos, último release 2026-09-11 = 3,4 % contra meta 2,0 %, 8 moedas, intervalo 2025-01 → 2026-10, `source=investing.com release store (CPI YoY)` | `live` |

### 4. Divergências encontradas nesta execução

| # | Divergência | Evidência | Impacto |
|---|---|---|---|
| D1 | O modo `fixture` não isola o processo do estado durável em disco, e a suíte de testes herda esse estado | `tests/test_phase7_options_scorecard.py` falha com o store `data/store/pcr_history/` presente e passa com ele fora do lugar (detalhe completo na seção 5) | Testes deixam de ser reprodutíveis entre máquinas/execuções |
| D2 | `/health` e `/api/calendar` discordam sobre o calendário | No modo `fixture`: `/health` → `consensus_calendar: live`; `/api/calendar` → `source=development_fixture`, 4 eventos, `window=next_7_days`. O status de saúde vem de `scorecard_service.calendar_provider_status()` → `CalendarAdapter.window()` (`providers/calendar.py:223`), que mede o feed comunitário do ForexFactory (sem exigência de chave); a página serve o fixture rotulado de `macro_service.get_calendar()` | Rótulo ambíguo: quem lê `/health` espera a página do calendário em modo live |
| D3 | `/api/market-heatmap/{symbol}` ficou `status=fixture` durante a execução `live` | Mesma execução: `/api/assets/XAUUSD/scorecard-pack` devolveu quote Twelve Data e `/api/assets/XAUUSD/correlations` devolveu `status=live` (90 retornos diários), enquanto `/api/market-heatmap/XAUUSD` devolveu `status=fixture` com `momentum_rows` 2 e `volatility_rows` 1 e `derivation_note` "Derived from the chart sample (fixture when no provider data)" | As três páginas de heatmap (Market, Momentum, Volatility) podem aparecer como fixture mesmo com provider ativo |
| D4 | `/api/assets/XAUUSD/idea` devolveu `context.quote_status: fixture` na execução `live` | O topo do payload tem `status=live` e `idea_state=aligned_bullish`, mas o contexto da cotação ficou `fixture`; a leitura de Trade Ideas mistura dois estados | Inconsistência interna do mesmo payload |
| D5 | `/api/top-setups` não respondeu dentro de 90 s no modo `live` | `_probe.py` usa `timeout=90`; a chamada terminou em `TimeoutError: timed out`, e o trabalho continuou no servidor (sessões de PCR foram gravadas no store até ~2 min depois) | A página Top Setups pode parecer vazia/timeout dependendo do provider ativo |
| D6 | `/api/carry-scanner` permanece `status=fixture` mesmo em modo `live` | Payload live: `retrieved_at=2026-09-07T14:30:00Z`, 8 linhas, `method_note` explícito ("fixture rates… volatility adjustment is a labeled placeholder") | É a única página "template" que nunca chega a live; está rotulada, mas a referência mostra o scanner preenchido |
| D7 | Orientação a `Tradier` no payload de cobertura de opções | `/api/options/coverage` (live) → `status: live`, `note: "Options intelligence runs on Tradier market data."`; porém as sessões gravadas carregam `environment: "public"`, `status: "delayed"`, `proxy_symbol: "GLD"` — assinatura da cadeia pública/keyless de `providers/options_provider.py` (em `api/options_service.py:92-107` o adaptador Tradier só é construído com chave) | O rótulo de fonte não corresponde ao dado efetivamente usado |
| D8 | `live_sessions: 2` em `/api/options/XAUUSD/net-volume` no modo live | A série live passou a 63 linhas e o store `pcr_history/XAUUSD.json` registra `count: 2` (sessões de 2026-09-16 e 2026-09-17) | A calibração de referência do print é parcialmente substituída por medição real — comportamento desejado, mas é o que dispara D1 nos testes |

### 5. Defeito de reprodutibilidade dos testes (D1) — achado mais importante desta verificação

**Sintoma.** `py -m pytest -q` → **271 aprovados, 2 falhas em 71,89 s**, sempre os mesmos dois testes:

| Teste | Local | Mensagem verbatim |
|---|---|---|
| `test_pcr_service_shape_and_zones` | `tests/test_phase7_options_scorecard.py:42` | `assert 0.2464 == 0.2464356120826709 ± 2.5e-05` |
| `test_pcr_gold_curve_reaches_reference_extremes` | `tests/test_phase7_options_scorecard.py:59` | `assert 'neutral' == 'bearish'` |

**Causa raiz (no código).** `_reference_daily_values()` em `api/options_service.py:252-271` consome o store durável **sem verificar se existe adaptador live**:

- linha 264: `for row in history_store.load_pcr_series(symbol_upper)`;
- linha 269: `values[str(row["date"])] = round(put / call, 4)` — a sessão medida tem precedência sobre o valor de calibração do print na mesma data;
- o store é o mesmo alimentado por `_live_rows()` (`api/options_service.py:354-366`), que só coleta com adaptador ativo, mas **a leitura não tem essa guarda**;
- `conftest.py` desliga a rede (chaves vazias, `OPTIONS_PROVIDER=tradier`, `LIVE_SYMBOL_ALLOWLIST` removido, `RELEASES_REFRESH_ON_STARTUP=0`, `config.OPTIONS_API_KEY = None`), o que impede *coleta nova* — mas **nada redireciona o diretório do store** (`data/history.py`), então sessões gravadas por uma execução live anterior continuam visíveis para a suíte.

**Prova executada nesta sessão** (store restaurado logo depois):

| Passo | Comando | Resultado |
|---|---|---|
| 1 | `py -m pytest tests/test_phase7_options_scorecard.py -q` | `2 failed, 19 passed in 8.10s` |
| 2 | `Rename-Item data\store\pcr_history pcr_history.bak` | store fora do lugar |
| 3 | `py -m pytest tests/test_phase7_options_scorecard.py -q` | **`21 passed in 6.88s`** |
| 4 | `Rename-Item pcr_history.bak pcr_history` | store restaurado (`Test-Path` → `True`) |

O arquivo que dispara as duas falhas é `data/store/pcr_history/XAUUSD.json`: `count: 2`, `updated_at: 2026-09-17T11:11:03.515077+00:00`, `source: "provider"`, com a sessão de 2026-09-16 (`environment: "public"`, `proxy_symbol: "GLD"`, `status: "delayed"`) e a de 2026-09-17 (put 155 008, call 629 000 → `pcr_raw = 0.2464`). É essa segunda sessão — gravada pelas probes desta verificação — que entra no payload de fixture e produz as duas falhas. Confirmação cruzada: o payload live de `/api/options/XAUUSD/put-call-ratio` devolveu `current_sentiment: "neutral"` e `latest_pcr_5d_ma: 0.7154`, exatamente o estado que o teste de fixture rejeita.

**Detalhe adicional:** `pcr_raw` é arredondado para 4 casas na linha 269, mas o teste compara com `rel=1e-4` — mais apertado que o próprio arredondamento (0.2464 vs 0.24643561 excede ±2.5e-05). Mesmo com o store isolado, a asserção precisa acompanhar o contrato do serviço.

**Alcance.** O store é ignorado pelo git (`.gitignore` linha 8 → `data/`), então o defeito não aparece em clone limpo ou em CI; ele aparece exatamente na máquina de quem verifica as páginas com **chaves reais**, que é o cenário desta verificação. Consequência prática: o resultado da suíte depende de quanto tráfego live a máquina já gerou.

### 6. Ações recomendadas (registradas, não aplicadas nesta verificação)

Esta verificação foi somente de leitura: o único arquivo alterado foi este relatório. As ações abaixo ficam registradas para decisão.

**Reprodutibilidade dos testes (prioridade 1)**

1. `conftest.py`: redirecionar o diretório do store para um caminho temporário do teste (o mesmo ponto único usado por `data/history.py` para `pcr_history`, `cot_history`, `score_history`), executando depois a suíte completa, porque `tests/test_release_store.py` opera deliberadamente sobre o store real de releases.
   - Alternativa mínima e localizada: nos testes de PCR, aplicar `monkeypatch` em `history_store.load_pcr_series` para devolver `[]` — reproduz o experimento de "store fora do lugar" sem tocar no disco.
2. `tests/test_phase7_options_scorecard.py:42`: comparar contra o valor arredondado do serviço (`pytest.approx(round(put / call, 4), abs=1e-4)`), em vez de `rel=1e-4` sobre a razão exata.
3. `tests/test_phase7_options_scorecard.py:59`: avaliar `current_sentiment` apenas sobre a janela de calibração publicada (ou condicionar a asserção à ausência de sessões medidas no store), já que a página muda de zona quando a medição real substitui a média do print.

**Paridade de páginas (prioridade 2)**

4. Regiões de heatmap que faltam: CA, NZ e CH não existem nem como rota nem como catálogo (`404` com a lista de regiões aprovadas) — exigem primeiro as séries macro regionais; depois, as rotas de frontend, junto com as páginas de Manufacturing PMI / Retail Sales / Consumer Confidence / Balance of Trade, cujos dados já estão em `data/store/releases/` mas não têm endpoint de página.
5. Reproduzir a hierarquia de grupos da sidebar de referência (14 grupos) — hoje `REPORT_PAGES` é plano.
6. `/api/market-heatmap/{symbol}`: derivar `status` do provider efetivamente ativo, como já fazem `scorecard-pack` e `correlations` (D3).
7. `/api/assets/{symbol}/idea`: alinhar `context.quote_status` ao status do payload (D4).
8. `/health`: distinguir "consensus calendar store" (feed comunitário) do "calendar servido" por `/api/calendar` (D2).
9. `/api/top-setups`: cache ou limite no agregado de 66 ativos para não depender do timeout do cliente (D5).
10. `/api/options/coverage`: rotular a fonte real quando o adaptador é keyless (D7).

**Validações desta verificação**

- `npm run build` — aprovado (3,34 s; 21 módulos transformados).
- `git --no-pager diff --check` — limpo (exit 0).
- `py -m pytest -q` — **271 aprovados, 2 falhas** (as duas de D1, causa isolada na seção 5).
- `py -m pytest tests/test_phase7_options_scorecard.py -q` com o store de PCR fora do lugar — **21 aprovados em 6,88 s**; store restaurado em seguida.
- Servidores `fixture` (:8199) e `live` (:8210) encerrados após a coleta; nenhum dado de store foi apagado.

### 7. Páginas de puts e calls (Crowd Sentiment): revisão e correção

**O que já existia.** As duas páginas que analisam puts e calls — *Put-Call Ratio (5 day MA)* e *Net Options Volume (Call-Put Volume Spread)* — estão implementadas desde a fase 7: `api/options_service.py` (calibração de referência + merge de sessões medidas), endpoints `/api/options/{symbol}/put-call-ratio`, `/api/options/{symbol}/net-volume`, `/api/options/{symbol}/positioning`, `/api/options/coverage`, e os componentes `PcrPage`/`NetOptionsVolumePage` em `src/main.jsx`.

**O que não existia.** Elas não tinham rota na sidebar de referência: `REPORT_NAV` era derivado de `REPORT_PAGES`, que não continha `pcr`/`netvol`, e o único `NAV` agrupado que as listava (`Options`) fica inalcançável, porque o shell de referência sempre renderiza `ReportSidebar` (`reportShell = true` em `src/main.jsx`). Resultado: as páginas só apareciam digitando `?page=pcr`/`?page=netvol` — o grupo *Crowd Sentiment* do print simplesmente não existia.

**Sobre `pages/`.** Os snapshots HTML da referência **não** contêm essas duas páginas (nenhum arquivo traz "Put-Call" ou "Net Options" como conteúdo — apenas "Crowd Sentiment" como rótulo de grupo na sidebar, e "AAII" no Data Updates Log). A única referência disponível é a dos prints (`prints/NEW prints/Putcall-ratio.png`, `prints/NEW prints/NetOptionsVolume.png`, `prints/NetOptions.png`), que é exatamente a fonte que `options_service.REFERENCE_SOURCE` declara.

**Correção aplicada.** `src/main.jsx`: `REPORT_NAV` plano foi substituído por `NAV_TREE`, uma árvore declarativa que reproduz o acordeão do print, e `ReportSidebar` passou a renderizar grupos com caret, filhos indentados e estado de grupo ativo (azul, como na referência; filhos sem fonte ficam esmaecidos e desabilitados com o motivo em `title`). Grupos reconstruídos a partir dos prints (posição verificável): *Top Setups* (Top Setups, Compact, Macro Only, EdgeFinder Score History, Trade Ideas), *COT Data* (Latest COT Report, COT Data History, **COT Velocity, COT Trends** — a ordem do clone estava invertida) e *Crowd Sentiment* com os seis filhos da referência: Retail Sentiment, Retail Sent. History, **Put-Call Ratio**, **Net Options Volume**, Put & Call Walls, AAII Sentiment. Os dois primeiros e os dois últimos estão desabilitados (sem fonte licenciada / sem cadeia por strike); as duas páginas implementadas são exatamente as duas com print. Todo `REPORT_PAGES` continua alcançável: as chaves que não estão na árvore são anexadas em ordem de catálogo, de modo que uma rota nova nunca desaparece da navegação.

**Pendências (não aplicadas).** (a) As quatro páginas do grupo sem fonte: *Put & Call Walls* exige cadeia de open interest por strike (o adaptador configurado devolve volume agregado atrasado); *AAII Sentiment* é login-gated; *Retail Sentiment* / *Retail Sent. History* não têm feed licenciado. (b) O chrome das duas páginas implementadas ainda é o do clone (cartão claro, chips de símbolo, parágrafo de método, selo "Delayed"), enquanto o print mostra painel escuro, dropdown de intervalo ("Jul 27, 2026 - Sep 15, 2026"), dropdown de símbolo, faixas "BULLISH/BEARISH SENTIMENT" e linhas de limiar rotuladas à esquerda. (c) Os grupos restantes da referência (*Macro Scanners*, *Economic Heatmaps*, *Economic Data*, *Market Spreads*, *Seasonality Scanners*, *Technical Scanners*, *AI News Feed*, *Geopolitical Risk Tracker*) continuam planos: os prints os mostram recolhidos, então a composição de cada um não é verificável neles.

