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

- `GET /api/economic-heatmap/{region}` — US, AU, CN, EU, JP, UK (approved FRED catalog); unapproved region returns 404 with the valid list.

### Positioning (CFTC COT, public data, no key)

- `GET /api/cot/{symbol}/latest`, `GET /api/cot/{symbol}/history` — Legacy Futures-Only (`6dca-aqww`).
- `GET /api/cot/{symbol}/disaggregated` — Disaggregated Futures-Only (`72hh-3qpy`), separately labeled; never merged with Legacy.
- `GET /api/cot/{symbol}/trends`, `GET /api/cot/{symbol}/velocity` — derived from stored reports; velocity is in contracts (not percent).

### Derived research views

- `GET /api/seasonality/{symbol}` — mean monthly return + win rate over the stored daily sample (sample label travels in the payload).
- `GET /api/market-heatmap/{symbol}` — momentum/volatility heatmaps derived from the chart sample.
- `GET /api/real-yield/US10Y` — derived (nominal DGS10 − breakeven T10YIE); periods missing a leg are omitted, never interpolated.
- `GET /api/carry-scanner` — carry decomposition with fixture-labeled policy rates.
- `GET /api/assets/{symbol}/correlations` — query `window` (10–365, default 90), `related_symbols` (comma-separated; empty = same asset class). Pearson correlation of daily returns over the aligned date intersection; pairs below 30 aligned returns stay `missing` with a reason; zero-variance legs are `null`, never 0. Derived context — not a forecast.

### Read-only research (non-executable by design)

- `GET /api/ideas`, `GET /api/assets/{symbol}/idea` — rules-based read of the current scorecard; no target/stop/size/forecast.
- `GET /api/assets/{symbol}/backtest/{scenario}` — deterministic replay over stored daily closes (`trend_continuation`, `score_reversal`); horizons via `horizons` (1–120 days); partial windows excluded; limitations travel in the payload.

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
