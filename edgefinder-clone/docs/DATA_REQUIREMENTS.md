# Data requirements

## 1. Canonical instrument record

Every asset should have a normalized record independent of the provider:

```json
{
  "symbol": "USOIL",
  "display_name": "US Oil",
  "asset_class": "commodity",
  "provider_symbol": "USOIL",
  "currency": "USD",
  "exchange": null,
  "timezone": "America/New_York",
  "session": null,
  "last_price": null,
  "change": null,
  "change_pct": null,
  "as_of": null,
  "is_delayed": false,
  "is_stale": false
}
```

Required behaviors:

- Provider symbol mapping must be explicit; `USOIL` is broker-specific.
- Do not silently combine CFD/broker prices with exchange-listed futures.
- Store source, retrieval timestamp, market timestamp, and quality flags.
- Keep raw values separate from normalized scores.

## 2. Data families

| Family | Minimum fields | Initial cadence | Existing local source | Main gap |
|---|---|---:|---|---|
| Spot/CFD quote | symbol, bid, ask, last, spread, timestamp | seconds | MT5 | history/backfill and provider normalization |
| OHLCV | symbol, timeframe, open, high, low, close, volume, timestamp | 1m–1d | MT5 strategy data | durable historical store and corporate/contract adjustments |
| Instrument metadata | tick size/value, digits, session, contract details | daily/on connect | MT5 | cross-provider IDs |
| Economic calendar | event, currency, country, impact, datetime, actual, forecast, previous | daily/near release | MT5/cache/Forex Factory fallback | source licensing and stable event IDs |
| Rates/yields | series, value, date, unit, revision status | daily/intraday | FRED US10Y | additional macro series and keys |
| Dollar context | index value, return, timestamp | intraday/daily | partial strategy dependency | approved DXY feed and symbol mapping |
| Technical factors | SMA(3)/SMA(14) trend, RSI, MACD, ATR, support/resistance | per bar | strategy/diagnostics code | unified factor service and tests |
| Volatility | realized vol, ATR, implied vol/VIX where available | daily/intraday | ATR logic | options/implied-vol provider |
| Retail sentiment | long %, short %, sample/provider, timestamp | provider-defined | none confirmed | licensed provider |
| COT/institutional | long, short, net, change, percentile, report date | weekly | none confirmed | CFTC mapping and normalization |
| Options positioning | put/call, open interest, walls, expiry | intraday/daily | none confirmed | licensed options feed |
| News/social | headline, source, sentiment, confidence, timestamp | near real time | none confirmed | licensed NLP/news source |
| Seasonality | period, average return, positive rate, observations, window | daily build | none confirmed | historical series and methodology |
| Correlations | pair, window, coefficient, regime, timestamp | per bar/day | SMT strategy has rolling correlation | general-purpose cross-asset factor service |

## 3. Factor model requirements

The initial composite score must be explainable and versioned:

```json
{
  "symbol": "USOIL",
  "score": 0.0,
  "direction": "neutral",
  "model_version": "edgefinder-v0",
  "calculated_at": null,
  "factors": [
    {
      "key": "technical_trend",
      "raw_value": null,
      "normalized_value": null,
      "weight": 0.0,
      "contribution": 0.0,
      "direction": "neutral",
      "source": "mt5",
      "as_of": null,
      "quality": "missing"
    }
  ]
}
```

Rules:

- Never show a score without factor-level explanations.
- Missing factors must be marked missing; do not convert missing to bullish/positive.
- Normalize within asset class and document the lookback window.
- Version formulas and weights so historical scores are reproducible.
- Keep signal generation separate from score presentation.

## 4. Storage proposal

### Phase 1 — local development

- JSON/cache files only for configuration and small snapshots.
- Pandas/DataFrame calculations behind service interfaces.
- No new database dependency until the data contracts are stable.

### Phase 2 — historical dashboard

- Time-series storage for OHLCV and factor observations.
- Relational metadata for instruments, providers, models, and refresh jobs.
- Separate raw-ingest and normalized tables.
- Retention and backfill policy documented per provider.

### Phase 3 — hosted product

- User-scoped watchlists and preferences.
- Provider credential isolation.
- Background refresh jobs, retries, rate-limit handling, and monitoring.
- Row-level access controls if multiple users are supported.

## 5. Data quality contract

Every provider adapter must return:

- `source` and `provider_symbol`;
- `retrieved_at` and `observed_at`;
- `freshness_seconds`;
- `status`: `live`, `delayed`, `stale`, `missing`, or `error`;
- `error_code` / `error_message` when applicable;
- units, timezone, and adjustment policy;
- a stable record/event identifier when available.

UI requirements:

- show a stale badge next to affected cards;
- show the timestamp in the user’s timezone and the source timezone where relevant;
- do not let a provider failure make the whole dashboard appear healthy;
- surface the last successful update and next retry.

## 6. Provider and licensing checklist

Before connecting any third-party source:

1. Confirm commercial/reproduction rights for dashboard display.
2. Confirm whether historical storage is allowed.
3. Confirm redistribution restrictions for normalized scores.
4. Confirm rate limits, attribution requirements, and delayed-data rules.
5. Store API keys only in environment/configuration secrets.
6. Add an adapter and contract tests instead of embedding provider logic in UI.

The supplied Google dashboard’s underlying connectors are not visible from the public rendered page. We must not infer or copy those connectors without authorization.

## 7. USOIL-specific requirements

- Map broker symbol variants (`USOIL`, `WTI`, `XBRUSD`, etc.) explicitly.
- Record whether the price represents spot CFD, front-month future, or another contract.
- Capture contract rollover/expiry metadata when using futures.
- Define trading session and holiday calendars.
- Use a consistent currency and quote precision.
- Keep inventory separate from Brent (`UKOIL`) and related energy products.
- Add an instrument health panel showing last tick, last bar, spread, and source.

## 8. Minimum data to unlock the first page

The first read-only USOIL page can ship with:

- MT5 quote and OHLCV history;
- instrument metadata and session state;
- EMA/SMA trend, RSI, ATR, and realized volatility;
- economic calendar events for USD and major oil-sensitive releases;
- FRED US10Y daily context;
- a transparent score using only available factors;
- source/freshness badges;
- watchlist persistence.

Sentiment, COT, options positioning, news, valuation, and full seasonality should remain visibly unavailable until approved sources are integrated.
