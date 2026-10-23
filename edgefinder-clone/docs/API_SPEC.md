# API specification

The API is read-only. There is intentionally no command, order, trade, broker mutation, automation, or notification-execution endpoint.

## 1. Conventions

- Base URL in local development: `http://127.0.0.1:8174`.
- JSON responses use ISO-8601 timestamps in UTC plus the source timezone when relevant.
- Every response includes `request_id` and `generated_at`.
- Pagination uses `limit` and `cursor` where collections can grow.
- Invalid symbols return `404` only when no canonical mapping exists; provider outages return `503` with a structured health detail.

## 2. Health

### `GET /health`

Returns application health, read-only mode, cache status, and provider summary.

```json
{
  "ok": true,
  "read_only": true,
  "generated_at": "2026-09-07T14:30:02Z",
  "release_store_updated_at": "2026-09-07T14:12:44Z",
  "providers": {"market_data": "healthy", "consensus_calendar": "stale"}
}
```

Every value in `providers` is a status literal (`healthy`, `live`, `delayed`, `fixture`, `partial`, `stale`, `missing`, `error`, `disabled`) — the map never carries timestamps, so freshness of the release store is reported in the top-level `release_store_updated_at` (null when the store has no writes). A provider that cannot be read is reported as `missing`. This route is the startup readiness probe: it must answer `200` with `ok: true` for the launcher to consider the API up.

### `GET /api/data-health`

Returns provider health records, freshness thresholds, last success, last error, and affected capabilities.

## 3. Instruments and scanner

### `GET /api/instruments`

Query: `q`, `asset_class`, `watchlist`, `limit`, `cursor`.

Returns canonical instrument records and availability.

### `GET /api/scanner`

Query: `asset_class`, `direction`, `min_score`, `timeframe`, `sort`, `order`, `limit`, `cursor`.

Returns ranked rows:

```json
{
  "items": [
    {
      "instrument": {"symbol": "USOIL", "name": "US Oil"},
      "last_price": null,
      "change_pct": null,
      "score": null,
      "direction": "insufficient_data",
      "factor_summary": {},
      "completeness": 0.35,
      "quality": "partial"
    }
  ],
  "model_version": "edgefinder-v0"
}
```

## 4. Asset analysis

### `GET /api/assets/{symbol}/overview`

Returns quote, score, factor summary, returns, market state, related events, and data health.

### `GET /api/assets/{symbol}/chart`

Query: `timeframe`, `start`, `end`, `include`.

Returns bars, overlays, and chart metadata.

### `GET /api/assets/{symbol}/factors`

Returns raw/normalized factor observations and exclusions.

### `GET /api/assets/{symbol}/macro`

Not served yet (planned): relevant macro series and asset relationship explanations.

### `GET /api/assets/{symbol}/sentiment`

Not served yet: no approved/licensable retail-sentiment source exists (DATA_GAP_REPORT §4.6). COT positioning is served instead — see section 8.

### `GET /api/assets/{symbol}/seasonality`

Implemented at `GET /api/seasonality/{symbol}` (section 8).

### `GET /api/assets/{symbol}/correlations`

Implemented at `GET /api/assets/{symbol}/correlations` (section 8).

## 5. Calendar and macro

### `GET /api/calendar`

Query: `from`, `to`, `currency`, `impact`, `limit`.

### `GET /api/macro/series/{series_id}`

Query: `start`, `end`, `frequency`.

Returns values, units, release metadata, and revisions.

### `GET /api/macro/overview`

Returns current macro regime and the enabled series used by the selected model.

## 6. Watchlists

For the first local release, watchlists may be local-only frontend state. If API persistence is enabled later:

- `GET /api/watchlists`
- `POST /api/watchlists` — create research list, not an alert/execution list.
- `GET /api/watchlists/{id}`
- `PUT /api/watchlists/{id}`
- `DELETE /api/watchlists/{id}`

No watchlist endpoint may trigger trades or notifications.

## 7. Methodology

### `GET /api/methodology`

Returns model versions, factors, formulas, weights, source policies, and disclaimers.

### `GET /api/methodology/models/{model_version}`

Returns immutable model configuration and changelog.

## 8. History, positioning, and enrichment endpoints (implemented)

All responses carry provenance and an explicit quality state; fixture data is never presented as live.

### Score history and auditability

- `GET /api/assets/{symbol}/score-history` — stored snapshots (JSONL, append-only, once per day/score change); deterministic labeled demo series in fixture mode.
- `GET /api/updates-log` — newest-first ingest log; empty log is an honest `missing`.

### Economic calendar and heatmaps

- `GET /api/economic-heatmap/{region}/releases` — the recreated Economic Heatmap
  (US, EU, UK, JP, CA, AU, NZ, CH, CN). Query `as_of` (ISO date) picks the
  newest store print on or before that day. Returns the printed release table
  (rank, indicator, weight, date, surprise, actual, forecast, previous), the
  currency/stock impact per rank, both gauges, the US asset/FX scores, and per
  row the store reading (`live`), its `status`
  (`match`/`revised`/`vintage`/`newer`/`missing`/`unmapped`/`empty`) and the
  field-by-field `divergences`. The printed value is never replaced by a newer
  vintage. Unknown region: 404 with the valid list; invalid `as_of`: 400.
- `GET /api/economic-heatmap/{region}` — clone-only FRED series matrix (US, AU,
  CN, EU, JP, UK have approved series). A region without an approved series
  (CA/NZ/CH) returns 404 with the rejected IDs and the `/releases` path; the
  matrix is not the reference page.

### Economic Data (25 snapshot pages)

- `GET /api/economic-data` — the index: six `sections`, 25 page descriptors
  (`slug`, `title`, `section`, `kind` = `table`/`store`/`cross`/`notes`,
  `placeholder`, `snapshot`) and the measured `counts`.
- `GET /api/economic-data/{slug}` — one captured page. Query `as_of` freezes
  the live overlay. Returns `captured` (snapshot stamp and source HTML),
  `table` (columns, `dated`, rows as printed, `headline` = last row carrying
  actual+forecast), `cross_section`, `notes`, `not_reproduced` for chart-only
  pages, the additive `live` release series (`points`, `latest`, `next`, `key`),
  and  `reconciliation` of the captured print against the store
  (`match`/`revised`, with field-by-field printed × live).
  The captured value is never rewritten by a newer store print. Unknown slug:
  404 with the valid list.

  Date/column caveats are explicit in the payload: ADP has no printed dates
  (its axis belongs to the NFP chart), PPI prints forecast before actual (the
  match is by value), and Wage Growth/Mortgage Applications have no usable axis
  (`table.dated=false`).

### Positioning (CFTC COT, public data, no key)

- `GET /api/cot/{symbol}/latest`, `GET /api/cot/{symbol}/history` — Legacy Futures-Only (`6dca-aqww`).
- `GET /api/cot/{symbol}/disaggregated` — Disaggregated Futures-Only (`72hh-3qpy`), separately labeled; never merged with Legacy.
- `GET /api/cot/{symbol}/trends`, `GET /api/cot/{symbol}/velocity` — derived from stored reports; velocity is in contracts (not percent).

### Derived research views

- `GET /api/seasonality/{symbol}` — mean monthly return + win rate over the stored daily sample (sample label travels in the payload); this is the clone's own derived view (`?page=seasonality`), not the reference page.
- `GET /api/seasonality-scanner` — the two recreated Seasonality Scanners pages (`monthly-seasonality`, `annual-seasonality`) with capture stamps, printed symbol and row counts.
- `GET /api/seasonality-scanner/{slug}` — one captured page: the printed 12-row monthly table (`printed_headers` verbatim, `rows` with the printed strings and parsed numbers, `null` kept), the 52-week curve(s), the printed `data_updated` stamp, plus an additive live overlay computed from stored daily bars for the same symbol (`monthly_from_sample`/`weekly_from_sample`: month-over-month and week-over-week averages). The averages use the ten completed years before the capture (2016–2025 at this capture), matching the reference's own frame; the in-progress year is the printed "This year" column. The printed `SPX500` is resolved through `api.aliases` to the store's `US500`, so `live.store` reports the symbol, bar count and first/last date actually read, `live.window` the years averaged, and `store_note`/`coverage_note` state them in words (including any month averaging 9 of 10 years because the store starts mid-2016). Each row is classified `match`/`differs`/`missing`/`printed-null` (tolerance half a printed unit); the capture is never rewritten. Unknown slug: 404 with the valid list.
- `GET /api/market-heatmap/{symbol}` — momentum/volatility heatmaps derived from the chart sample. Clone-only secondary view: the reference Market Heatmap route is served by `/api/others/market-heatmap`.
- `GET /api/real-yield/US10Y` — derived (nominal DGS10 − breakeven T10YIE); periods missing a leg are omitted, never interpolated.
- `GET /api/carry-scanner` — carry decomposition with fixture-labeled policy rates.

### Macro Scanners (implementation in `api/macro_scanners_service.py`)

- `GET /api/macro-scanners/eco-strength` — query `as_of`; 8-currency 0–25 component scores, totals/Bias, 32 fundamental rows, score history and the labelled 139-point long-term capture. Live readings come from the release store; a currency missing a level is reported `partial`, never filled. Each row also carries `reference_total`, `reference_levels`, `reference_delta` and `level_divergences`, and the payload has a `reconciliation` block (capture stamp, currencies with differences, CAD MoM/QoQ basis).
- `GET /api/macro-scanners/eco-surprise` — query `as_of`, `window_days` (7–120, default 30); 11 gauges + AVG, 11-row ranking and 28-session history. Each gauge carries `source` (`release store` or `reference`), `beats` and `releases`.
- `GET /api/macro-scanners/stock-surprise` — the 8 stock gauges + AVG from the 21/10/2026 capture; `status=fixture` because the equity weight is not published.
- `GET /api/macro-scanners/real-yield` — query `as_of`, `months` (12–120, default 49); monthly CPI keyed by release month, Fed Funds rate in force, and `rate − CPI`. A month without both legs has no bar; a month without a CPI release is carried and flagged `cpi_carried_forward`.
- `GET /api/macro-scanners/carry` — query `as_of`; the reference's 20 pairs with base/quote policy rate, `divergence` and `direction`; TRY/ZAR rates are flagged `rate_source='reference'`.
- `GET /api/assets/{symbol}/correlations` — query `window` (10–365, default 90), `related_symbols` (comma-separated; empty = same asset class). Pearson correlation of daily returns over the aligned date intersection; pairs below 30 aligned returns stay `missing` with a reason; zero-variance legs are `null`, never 0. Derived context — not a forecast.

### Read-only research (non-executable by design)

- `GET /api/ideas`, `GET /api/assets/{symbol}/idea` — rules-based read of the current scorecard; no target/stop/size/forecast.
- `GET /api/assets/{symbol}/backtest/{scenario}` — deterministic replay over stored daily closes (`trend_continuation`, `score_reversal`); horizons via `horizons` (1–120 days); partial windows excluded; limitations travel in the payload.
- `GET /api/scenario-backtests/symbols` — the instruments the reference's Symbol selector offers, each with the series its matrix is actually priced on (`US500 → SPY`, `XAUUSD → GLD`).
- `GET /api/scenario-backtests/{symbol}` — the reference's matrix for one instrument (query `category`, `scenario`). Rows come from the instrument's catalog and carry the computed `occurrences` + five forward averages, plus the printed counterpart when the export prints that row: `reference.occurrences`, `reference.horizons`, the verbatim `printed_occurrences`/`printed_horizons` and `source` (`capture` or `print`). `reference_status` is `match` (count + all five averages within half a printed unit), `differs` (with `divergence_note` and `reference_delta_occurrences`/`reference_delta_horizons`), `not-printed` (the virtualised export does not render the row — no value is invented), `unverified` (a print transcription with no image in the tree) or `unavailable`. `capture` carries the export's file, symbol, verbatim headers, the printed-row count and `as_of`/`as_of_note` — the session the matrix is measured on (the export has no stamp, so the fixture records the inferred window; the series is otherwise the merged central store + older archive, and the central store wins on every date it holds); `parity` counts only captured rows (`compared`, `matched`, `occurrences_matched`, `divergent`, `not_printed`, `unverified`, `unavailable` plus row lists). A missing daily sample is 404; a row without a source is never a zero.

### Technical Scanners (implementation in `api/technical_scanners_service.py`)

- `GET /api/technical-scanners/momentum` — the 24×7 momentum matrix printed in `Technical Scanners → Momentum Heatmap (22/10/2026)`, served verbatim: `printed_headers` (including “Recent volatility” over the asset column), `captured_at`, and per row `asset`, `volatility`, `avg_move` (the printed string), `sma` states, `fills` (the reference's own `rgb(...)`/`transparent`) and `symbol`. Each row carries a live `live` block (`avg_move_pct` = mean absolute 1-day move over 7 sessions, `sma` 20/50/100/200) when the stored daily bars resolve — measured on the last session closed before `captured_at`; `reference_status` is `match`/`differs`/`missing`. `cells` classifies `avg_move` and the four SMA windows (`match`, `differs`, `missing`); `parity` reports `compared`, `missing`, `avg_move`, `sma` per window and `cells_matched`/`cells_compared`. US10T is a FRED yield: no live overlay, never zero.
- `GET /api/technical-scanners/volatility` — the printed 50-bar volatility distribution: `bars` with `index`, `value` (7-day ÷ 90-day mean absolute return), `label` (only the 25 the export names) and the live `live.ratio_pct`/`sample_end`; `axis`, `thresholds.normal_band` (75–125) and `series_label` are captured. `distribution` carries min/max/median and the band counts; `parity` counts `compared`/`matched` (±0.5 p.p.), `missing`, `rank_correlation` and the labelled/unlabelled split. An unlabelled bar keeps its value with no name and no live comparison.

### Others (implementation in `api/others_service.py`)

Five pages from `pages/others`. Every route serves the capture (`status: fixture`, `source`, `captured_at`) and **adds** a measured live layer; the printed value is never replaced. Every live reading — price card, updates-log observation, chart overlay — is taken **as of the capture**: daily bars stop at the last session closed before `captured_at.date()`, and dated observations published after the capture are ignored. A later worker run therefore cannot move a capture's numbers.

- `GET /api/others/market-heatmap` — the 54 printed cards (`asset`, `price`, `change`, `change_pct` as printed plus numeric `*_value`, the capture's own `fill`, and `grid`: 52 cards in the sorted main grid, 2 in the second component), the chart `axis` (−1.5…2.5, 9 ticks), `sort`, `filters`, `fills` and the two alias notes. Each card carries `live` (`symbol`, `proxy`, `sample_end`, `price`, `change`, `change_pct`) when the daily store resolves, `delta_pct` versus the print, `reference_status` (`match` within 0.02 p.p., `differs`, `missing`) and the clone's own `live_tint`. `parity` reports `compared`/`matched`/`missing`/`proxy`, the median and max |Δ|, and the up/down/flat split. US10T is a yield: `missing`, never zero.
- `GET /api/others/economic-calendar` — 38 day cards (`day`, `date`, captured `fill`/`border`, `events`) and 44 events (`time`, `currency`, `event`, `actual`/`expected`/`previous`, `actual_tone`). Each event carries `store_key` and the store reading on **its own date** (±1 day for UTC × local clock): `store_status` is `match`, `differs`, `scheduled` (no actual on either side), `store-pending` (the page prints an actual the store has not ingested) or `not-in-store`. `parity` counts each status and the tone split. `?page=calendar` renders it.
- `GET /api/others/data-updates-log` — the 18 metric rows (verbatim `last_update`, `frequency`, `since`, `until`) and the 12 printed quotes of 54. Each metric carries `live` (`source`, `key`, `observed_at`/`observed_date`) — the newest observation of the durable source the metric names up to the capture, **not** the page's ingestion stamp — plus `age_days` and `status` (`ahead`/`same-day`/`behind`/`stale`/`missing`). The AAII provider-error sentence is returned verbatim in `provider_error_text`.
- `GET /api/others/geopolitical-risk` — the 28-point `Geo Risk Score` decoded from the plotted circles against the 0–100 axis, the capture's own `axis` (incl. `bottom_px`/`top_px`), `thresholds` 70/30, the 15 printed `axis_labels`, and `distribution` (min/max/mean, points at/above 70 and at/below 30). `live` is `null`: no geopolitical feed is connected. `ai` carries the provider state and the last stored run.
- `POST /api/others/geopolitical-risk/generate?refresh=false` — one DeepSeek V4.1 read of the six captured headlines: `score` 0–100, `band` derived from it (`high` ≥70, `low` ≤30, else `elevated`), `rationale`, `factors`. Labeled `ai_generated`; 503 `not_configured` without a key, 409 when the page has no headline to assess.
- `GET /api/others/ai-news` — the 24 printed asset rows (of 54; the export virtualises the rest), the 6 news items, the verbatim `Test Score`, `asset`/`news` columns and `pagination`. `ai` carries the provider state, the last stored run and the `movers` (≤12) a new run would use, computed from the daily store.
- `POST /api/others/ai-news/generate?refresh=false` — one headline + score per mover from DeepSeek V4.1, memoized in `data/store/ai_news/market.json`; items that do not match the requested shape are dropped, and one follow-up call covers only the instruments still missing (a short reply costs a second call, never a silently short table). `VYCEAI_BASE_URL`/`VYCEAI_API_KEY`/`VYCEAI_MODEL` configure the provider; with no key the route is 503 `not_configured` and the capture stays complete. A store with no live move is 409 (missing input, not a provider outage) — no headline is invented for an instrument whose series is absent.
- The two `generate` routes are the only POSTs besides `/api/releases/update`: each writes one memoized run file under `data/store/ai_news/` and can execute nothing.

### Options intelligence (Phase 7, fixture-first)

- `GET /api/options/{symbol}/put-call-ratio` — PCR per session plus the 5-day SMA, with per-symbol `thresholds` (`high_put_volume`, `high_call_volume`) and a `sentiment_zone` per point (`bearish` ≥ high-put, `bullish` ≤ high-call, `neutral` between). Query `start_date`/`end_date` (ISO) window the series. Points before the 5-session window fills carry `pcr_5d_ma: null` / `sentiment_zone: null` — a partial window is never averaged.
  - **Fixture mode** (no `OPTIONS_API_KEY`): serves the golden fixture (replicating the reference GOLD curve); `status: fixture`.
  - **Live mode** (Tradier, Phase 7b): daily put/call volumes for the nearest active expiry of the symbol's proxy (`XAUUSD→GLD`, `USOIL→USO`) are collected once per session into the durable store (`data/store/pcr_history/`, git-ignored). The 5-day MA **builds up as sessions accumulate and is never backfilled**: with fewer than 5 stored sessions the response is `live` but `latest_pcr_5d_ma` is null with a `history_building.5d_ma_pending` warning. Sandbox keys serve delayed data: `status: delayed`, never `live`. A provider-enabled-but-empty store serves the labeled fixture with a `live_provider_no_observations.showing_labeled_fixture` warning.
  - Only mapped symbols are served (XAUUSD, USOIL, SPY, GLD); anything else is 404 — missing options markets are never invented.
- `GET /api/options/{symbol}/positioning` — net options positioning card (call/put share %, net PCR, zone over the last sessions) derived from the store (live) or the fixture volumes (fixture mode); never a vendor positioning report.
- `GET /api/options/coverage` — which symbols carry an options mapping; `status` reflects whether the live provider is enabled.
- `GET /api/assets/{symbol}/scorecard-pack` — reference Asset-Scorecard layout in one payload (replica of `pages/Asset Scorecard`): reference controls (Symbol/Date/Country selectors), macro group tables (Eco Growth Signal / Jobs Market / Inflation — 15 fixed reference rows with Date/Actual/Forecast/Surprise/Sentiment), score split (Neutral/Bullish/Bearish votes plus Technical/Sentiment/ECO component numbers), COT pack (Long %, Short %, Change % + weekly Buys/Sells series), summary-verdict widget (Technicals / Institutional activity / Economic growth / Inflation / Jobs market / Crowd sentiment signal on the −12..+12 scale; `null` value = honest gap, rendered "No data"), Technical Signal and Total Score with the −12..+12 verdict scale (Very Bearish … Very Bullish). Live-first: macro rows come from FRED where a series genuinely maps (currently Unemployment Rate %, Interest Rates (Fed Funds), 2 Yr Yield (21 day SMA)); metrics without a direct FRED series keep their row with status `missing` — the structure exists, the gap is honest. Forecast/surprise stay null live (no free consensus source), labeled fixtures otherwise.

## 9. Error shape

```json
{
  "error": {
    "code": "PROVIDER_STALE",
    "message": "Market data is older than the configured freshness threshold.",
    "capability": "quote",
    "source": "provider-name",
    "last_success_at": "2026-09-07T14:20:00Z",
    "retry_at": "2026-09-07T14:31:00Z"
  },
  "request_id": "req_..."
}
```

## 10. Read-only verification

Automated contract tests must assert:

- no route contains execution verbs or calls the existing command API;
- `READ_ONLY=true` is returned by health;
- provider failure preserves a stale response where safe;
- mutation methods are absent from the API application;
- all score responses contain model version, completeness, and factor evidence.
