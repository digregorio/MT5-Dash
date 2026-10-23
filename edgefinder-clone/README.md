# EdgeFinder clone — market intelligence platform

> Estado operacional atual: 29/09/2026. Os planos históricos em `implementation_plan.md` e `docs/IMPLEMENTATION_PLAN.md` são referência de evolução, não lista atual de defeitos.

## Execução e dados atuais

- Catálogo curado com **66 instrumentos** (7 classes). Score de `/api/scanner` e `overview` é fixture claramente rotulado; cotação usa o último OHLCV do store, quando disponível. `quote_quality` e `score_quality` identificam cada parte separadamente.
- `run_edgefinder.bat` inicia worker de refresh, API na porta 8174 e UI na porta 5174. Logs ficam em `logs/`; o launcher cria a pasta antes de redirecionar e confere heartbeat/PID do worker.
- O worker (`py -m jobs.refresh_worker`) é responsável por barras diárias/intraday, PCR de opções, histórico de scores, janelas profundas de cenários (inclusive VIX/FRED), contratos compartilhados, releases, pressão de hedge e ranking pré-calculado. Um lock impede dois workers do mesmo store. Contratos têm thread própria para não aguardar capturas longas; status e heartbeat em `data/store/refresh_worker_status.json`.
- Requests GET de preço, score history e PCR leem o store ou fixtures rotulados; não iniciam coleta nem gravação desses dados. `POST /api/releases/update` exige worker saudável, enfileira a atualização e devolve `status: queued` e `job_id`; `GET /api/releases/update/{job_id}` permite consultar o resultado. O modo embedded legado mantém a execução direta.
- `/api/top-setups` responde com `cached`, `computed_at`, `stale`, `partial` e `missing` quando um ativo não pode ser composto. O worker publica `data/store/top_setups.json`; se estiver antigo, a API ainda o serve com `stale=true`. O cache por chave no processo aceita seleções diferentes sem invalidar o universo inteiro. Sem pré-cálculo, um miss ainda calcula o ranking no request; iniciar o worker antes da API reduz a latência fria.
- `/health` informa `market_coverage` (fresh/stale/missing com timestamp por ativo) e status do worker; `/api/data-health` expõe `storage_errors` caso o histórico PCR/daily esteja ilegível. Provider configurado não implica 66 instrumentos atualizados.
- Operações de negociação, automações e inicialização MT5 pertencem exclusivamente ao console pai; este projeto mantém propósito de pesquisa independente.

**Desenvolvimento:** `py -m pytest -q` e `npm run build` neste diretório. Comando manual do worker: `py -m jobs.refresh_worker` (`--once` para uma passagem). Para fixture/offline, não configure chaves de provider; campos de proveniência continuam explícitos.

Standalone project specification and planning workspace for an EdgeFinder-inspired market overview and analysis product.

## Product boundary

This is a separate application from the existing MT5 Operational Console.

It is designed to help a person form market context and compare opportunities. It does **not**:

- open, close, modify, or manage trades;
- contain MT5 automations, safety controls, or execution commands;
- own an MT5 runtime or worker;
- depend on the operational console to start;
- treat a score as a trading signal or financial advice.

Market data may eventually come from an MT5 adapter, but only as one optional read-only provider. The platform must also run with fixtures or another approved market-data provider.

## Asset universe

O catálogo foi expandido de 39 para 66 ativos em 7 classes. A lista abaixo é um recorte histórico; a fonte atual é `api/catalog.py` e `GET /api/instruments`:

- Commodities: USOIL, UKOIL, NATGAS, XAUUSD, XAGUSD, COPPER, WHEAT, CORN
- Forex: EURUSD, GBPUSD, USDJPY, AUDUSD, USDCAD, USDCHF, NZDUSD, EURGBP
- Indices: US30, US500, NAS100, GER40, UK100, JPN225, VIX
- Rates/macro: US10Y, US02Y, DXY
- Crypto: BTCUSD, ETHUSD, SOLUSD
- Equities: AAPL, MSFT, NVDA, TSLA, AMZN, META
- ETFs: SPY, QQQ, GLD, TLT

This is the product’s initial research universe, not a claim that every symbol is available in a specific broker terminal. Broker/exchange inventory must be loaded later through a provider-specific read-only adapter and mapped into the canonical instrument schema.

## Reference

Supplied report:

`https://datastudio.google.com/u/0/reporting/9dcec9fb-10be-4f20-b7f1-367ba41a192f/page/p_1pe2kd5uzd?params=%7B%22df1513%22:%22include%25EE%2580%25800%25EE%2580%2580IN%25EE%2580%2580USOIL%22%7D`

Observed from the public page:

- Google Looker Studio/Data Studio report.
- Title: `EdgeFinder Free Week: 8/31/2026-9/7/2026`.
- Filter value in the URL: `USOIL`.
- Page identifier: `p_1pe2kd5uzd`.

The dashboard is dynamically rendered. The exact visual inventory and connector configuration were not exposed by automated text inspection. Exact visual parity therefore remains gated on an authorized screenshot, PDF/export, or successful browser inspection by the dashboard owner.

## Project documents

- [`docs/PARITY_REGISTER.md`](docs/PARITY_REGISTER.md) — **estado canônico de paridade**: o que foi provado igual ao original, o que é parcial, de onde vem cada dado e por que há divergência.
- [`docs/MACRO_SCANNERS_PARITY_PLAN.md`](docs/MACRO_SCANNERS_PARITY_PLAN.md) — evidência das 5 páginas de Macro Scanners: fixtures, fórmulas decodificadas, 47/49 meses e 20/20 pares.
- [`docs/ECONOMIC_HEATMAPS_AUDIT.md`](docs/ECONOMIC_HEATMAPS_AUDIT.md) — recriação das 9 páginas de Economic Heatmaps: tabela de releases célula a célula, regra de impacto 55/55, gauges/escores como captura (D-24) e reconciliação do store (D-25).
- [`docs/PRODUCT_SPEC.md`](docs/PRODUCT_SPEC.md) — product goals, users, scope, and non-goals.
- [`docs/REFERENCE_AUDIT.md`](docs/REFERENCE_AUDIT.md) — evidence-based reference inventory and validation matrix.
- [`docs/UX_SPEC.md`](docs/UX_SPEC.md) — screens, information architecture, interactions, and states.
- [`docs/DATA_SPEC.md`](docs/DATA_SPEC.md) — canonical data model, providers, freshness, storage, and licensing.
- [`docs/SCORING_METHODOLOGY.md`](docs/SCORING_METHODOLOGY.md) — transparent factor model and versioning rules.
- [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) — independent technical architecture and boundaries.
- [`docs/API_SPEC.md`](docs/API_SPEC.md) — read-only API contract.
- [`docs/IMPLEMENTATION_PLAN.md`](docs/IMPLEMENTATION_PLAN.md) — phases, work packages, dependencies, and acceptance criteria.
- [`docs/DECISIONS.md`](docs/DECISIONS.md) — decisions that must be made before provider integration.
- [`docs/PAGES_AUDIT.md`](docs/PAGES_AUDIT.md) — page-by-page audit of the 32 reference snapshots, data bottlenecks, unknown sources, and implementation gaps.
- [`docs/DESIGN_VALIDATION.md`](docs/DESIGN_VALIDATION.md) — validated visual/interaction direction for shell, templates, charts, tables, filters, density, and parity gates.
- [`docs/SYMBOL_ALIASES.md`](docs/SYMBOL_ALIASES.md) — every name an instrument goes by (`US30` = `DOW` = `DJI` = `DJIA` …), which names are intentionally out of scope, and which similar tickers must never be aliased. Generated from [`api/aliases.py`](api/aliases.py).

## Quick start (Windows)

Double-click **`run_edgefinder.bat`** — it starts everything needed:

1. checks Python (`py`) and Node/npm are available;
2. installs backend (`requirements.txt`) and frontend (`npm install`) dependencies on first run;
3. starts the detached refresh worker and the FastAPI backend (`uvicorn api.main:app`) on `http://127.0.0.1:8174` and waits for `/health` to answer;
4. starts the Vite frontend on `http://127.0.0.1:5174` and opens the browser.

Logs go to `logs/edgefinder_worker.log`, `logs/edgefinder_api.log` and `logs/edgefinder_web.log` (Git-ignored). To stop, close the three minimized windows ("EdgeFinder Worker" / "EdgeFinder API" / "EdgeFinder Web"). Without API keys in `.env` the product runs on labeled fixtures; adding keys enables a capability, and the worker must collect the data before a GET view can display it.

## Current status

The repository started **fixture-first**. Live providers are now connected for market data (Twelve Data), macro (FRED) and positioning (CFTC COT, keyless public data); the remaining documented capabilities (sentiment, licensed consensus/calendar) stay visibly unavailable until approved sources exist. The frontend/API supports Overview, Scanner, Asset analysis, Macro, Multi-region Economic Heatmaps, Calendar, Methodology, Data health, Score History, Updates Log, Seasonality, COT Positioning (Legacy + Disaggregated + Trends + Velocity), Cross-asset Correlations, Trade Ideas (read-only), Scenario Backtests and a Looker-style light/dark theme over a deterministic 39-asset catalog.

The test suite is hermetic: `conftest.py` forces fixture mode regardless of the developer machine's `.env` or OS environment. Use the commands above for the current test count.

The 32 HTML files under `pages/` are Looker Studio exports used as reference evidence. They are not production components or trusted data sources. See [`docs/DESIGN_VALIDATION.md`](docs/DESIGN_VALIDATION.md) for the approved design/template direction and [`docs/PAGES_AUDIT.md`](docs/PAGES_AUDIT.md) before implementing any page from that inventory.

## First release target

A read-only multi-asset market context application backed by deterministic fixtures, then approved providers:

1. selected asset and quote context;
2. cross-asset scanner and rankings;
3. returns and OHLCV time series;
4. trend, momentum, and volatility factors;
5. macro/event context;
6. explainable composite score;
7. factor-level source, freshness, and completeness state;
8. methodology and data-health view.

The first release is not restricted to USOIL; **XAUUSD is the leading asset** and first deep-analysis case, with USOIL as a secondary commodity reference. Sentiment, COT, options, news, valuation, and seasonality remain visibly unavailable until approved sources are integrated.

## Next steps to reach functional completion

1. Decide the approved price/calendar providers, the reference contract identity, licensing, and whether the target is functional equivalence or an inspired product. **XAUUSD (gold spot) is the leading asset** — the default deep-analysis instrument and the first live-provider symbol; USOIL is a secondary catalog asset (it was only the filter value of the supplied reference URL).
2. **Fase 1 concluída:** contratos Pydantic estritos, envelopes de proveniência, mappings namespaced, score golden e estados fixture/stale/missing/error/disabled estão em `api/schemas.py` e `fixtures/contracts/v1`, com cobertura em `tests/test_schemas.py` e `tests/test_phase1_contracts.py`.
3. **Fase 2 concluída:** o fixture MVP agora possui macro/calendário via API, watchlist local, deep links, timeframe real, filtros server-side e estados de qualidade na UI.
4. **Fase 3 (implementada):** primeiro provider live atrás de adapter (`providers/twelvedata.py`), com mapping explícito de símbolos (`api/provider_registry.py`), rate limiter, cache last-good + log bruto (`data/store.py`), fallback explícito para fixture, marcação stale e status por capability no Data health. Sem `MARKET_DATA_API_KEY`, o produto segue 100% fixture — desligar a chave degrada para fixture/offline de modo explícito.
5. **Fase 4 (implementada):** macro e heatmap confiáveis — adapter FRED (`providers/fred.py`) com catálogo aprovado de séries (US + internacional) e vintage/as-of sem look-ahead, séries em `/api/macro/series/{id}` com release/revision, heatmaps em `/api/economic-heatmap/{region}` (US/AU/CN/EU/JP/UK), calendário com actual/forecast/previous e fallback labeled fixture. Sem `FRED_API_KEY` tudo continua fixture rotulado; consenso/forecast permanece vazio porque nenhuma fonte gratuita licencia consenso de mercado. A UI segue a linguagem visual da referência em `pages/` (tema claro estilo Looker, sidebar hierárquica, scorecard, ranking, heatmap, calendário).
6. **Fase 5 (implementada — ondas 1, 2 e 3):** histórico e enriquecimento — Score History persistido (JSONL append-only, guarda once-per-day+score, nunca reprocessado), `/api/updates-log` sobre o log de ingestão da Fase 3, `/api/seasonality/{symbol}` (média mensal + win rate sobre a amostra armazenada), **COT real do CFTC** (`providers/cot.py`, Legacy `6dca-aqww` + **Disaggregated `72hh-3qpy`** com proveniência separada, sem chave; mapping explícito XAUUSD→088691 COMEX gold), `/api/cot/{symbol}/trends` e `/velocity` (derivados do histórico), `/api/real-yield/US10Y` (derivado DGS10−T10YIE), `/api/market-heatmap/{symbol}` e `/api/carry-scanner`. **Job de persistência diária** `py -m jobs.persist_daily` (idempotente; persiste barras 1D, snapshots COT em `data/store/cot_history/` e score snapshot; agendável via `scripts/crontab.txt` ou `scripts/run_daily.ps1`).
7. **Fase 5 onda 3 (implementada, com FRED key ativa):** **Trade Ideas read-only** (`/api/ideas`, `/api/assets/{symbol}/idea` — leitura rules-based do scorecard, sem target/stop/tamanho), **Scenario Backtests** (`/api/assets/{symbol}/backtest/{scenario}` — replay determinístico sobre closes persistidos, sem look-ahead, limitações no payload), **Multi-region Economic Heatmaps** (`/api/economic-heatmap/{region}` para US/AU/CN/EU/JP/UK com séries FRED validadas e notas de cobertura honestas), acessibilidade (skip-link, aria-current, breakpoint ≤560px) e footer de termos/fontes reforçado.
8. **Fase 6 (em andamento):** **Correlações cross-asset** (`/api/assets/{symbol}/correlations` — Pearson sobre retornos diários no intersection de datas; pares com menos de 30 retornos alinhados ficam `missing` com motivo; zero-variância é `null`, nunca 0; derivado, não-previsão). Suíte de testes hermética (`conftest.py` força fixture mode mesmo com keys no ambiente). Pendências: calibração visual final contra capturas autorizadas; `pages/` foi excluído do Git via `.gitignore` (arquivos mantidos em disco apenas como referência).
10. **Fase 7c (16/09/2026):** **Opções com calibração da referência + coleta live keyless** — os prints `Putcall-ratio.png` e `NetOptionsVolume.png` (16/set) foram transcritos para `fixtures/contracts/v1/options_volume_reference.json` (MA-5 do PCR GOLD com thresholds reais 0.77/0.42; spread diário net-volume Jun 18 – Sep 15). Páginas **Put-Call Ratio** e **Net Options Volume** servem essa janela e acrescentam sessões reais coletadas da cadeia de opções do proxy (`OPTIONS_PROVIDER=yahoo`, keyless, rotulado `delayed`; GOLD ⇒ GLD). O **crowd do Scorecard agora é o livro de opções** (contrarian) — GOLD Sentiment 3 = COT +1, COT change +1, crowd +1 (print ✓); SPX500 Sentiment 0 (net na banda neutra de 20 p.p.) — e o veredito do gauge ficou simétrico (−4 Bearish, −7 Very Bearish).
9. **Fase 7 (10/09/2026):** **Inteligência de opções + Scorecard de referência** — `GET /api/options/{symbol}/put-call-ratio` (PCR diário + média móvel de 5 dias, limiares `high_put_volume`/`high_call_volume` por símbolo, zona de sentimento por ponto; fixture golden com a curva GOLD calibrada no print de referência; somente símbolos com mapeamento — XAUUSD, USOIL, SPY, GLD — os demais são 404, nunca inventados), `GET /api/options/{symbol}/positioning` (posicionamento líquido derivado dos mesmos volumes), `GET /api/options/coverage` e `GET /api/assets/{symbol}/scorecard-pack` (layout do Scorecard de referência: grupos de macro com Actual/Forecast/Surprise, divisão de votos Neutral/Bullish/Bearish, COT Long%/Short%/Change% + série semanal de Compras/Vendas, Technical Signal e Total Score com veredito −12..+12). UI: nova página **Put-Call Ratio (5d MA)** com gráfico de zonas (gradiente bearish no topo, bullish na base, linhas de limiar rotuladas) e o pack de referência embutido no Asset Scorecard.
10. **Fase 7b (10/09/2026):** **Provider de opções ao vivo (Tradier)** — `OPTIONS_API_KEY`/`OPTIONS_ENV` no `.env` habilitam o adapter `providers/options_provider.py` (endpoints verificados: `/markets/options/expirations` + `/markets/options/chains`, Bearer auth; sandbox rotulado `delayed`, nunca `live`). O snapshot diário de volumes put/call da expiração mais próxima do proxy (`XAUUSD→GLD`, `USOIL→USO`) é coletado **uma vez por sessão** no store durável `data/store/pcr_history/` (merge por data; linha fixture nunca sobrescreve linha live) pelo job `jobs/persist_daily.py` ou no primeiro acesso do dia. A MA de 5 dias **constrói-se dia a dia e nunca é retroalimentada**: com menos de 5 sessões armazenadas o status é `live` mas a MA fica `null` com aviso `history_building.5d_ma_pending` — a UI mostra os pontos crus e o estado "history building". Sem chave, o fixture golden rotulado permanece. 12 testes novos (138 no total).
9. Only after authorized reference capture, perform visual calibration and document intentional differences.

Detailed sequencing and acceptance criteria are in [`docs/IMPLEMENTATION_PLAN.md`](docs/IMPLEMENTATION_PLAN.md). Risks and gaps by page are in [`docs/PAGES_AUDIT.md`](docs/PAGES_AUDIT.md).

## Development principles

- Documentation and data contracts precede provider integration.
- Read-only by default.
- No guessed formulas presented as replicated proprietary logic.
- No provider key in source control.
- No hidden fallback between incompatible instruments, contracts, or timezones.
- Every derived value has a source set, calculation version, timestamp, and quality state.
- Existing MT5 automation code is out of scope and must remain untouched.
