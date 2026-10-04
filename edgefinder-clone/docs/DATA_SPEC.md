# Data specification

## 1. Data ownership and provenance

Every displayed value belongs to one of three classes:

- **Observed:** directly received from an approved provider.
- **Normalized:** transformed for common units, symbols, timestamps, or asset-class comparison.
- **Derived:** calculated by this project from observed/normalized inputs.

The UI must label the class where ambiguity is possible.

## 2. Canonical envelope

All records should carry this envelope:

```json
{
  "source": "provider-name",
  "provider_symbol": "USOIL",
  "observed_at": "2026-09-07T14:30:00Z",
  "retrieved_at": "2026-09-07T14:30:02Z",
  "timezone": "UTC",
  "status": "live",
  "freshness_seconds": 2,
  "is_delayed": false,
  "is_stale": false,
  "quality_flags": [],
  "license_scope": "internal-display"
}
```

Allowed `status`: `live`, `delayed`, `stale`, `missing`, `error`, `disabled`.

## 3. Canonical entities

### Instrument

```json
{
  "id": "instrument:usoil:broker-a",
  "symbol": "USOIL",
  "name": "US Oil",
  "asset_class": "commodity",
  "subclass": "energy",
  "instrument_type": "broker_cfd",
  "currency": "USD",
  "provider_symbols": {"market_data": "USOIL"},
  "contract_month": null,
  "expiry_at": null,
  "tick_size": null,
  "price_precision": 2,
  "session_calendar": "provider-defined",
  "aliases": ["WTI", "WTI/USD", "CRUDE", "CRUDE OIL"]
}
```

**Names and aliases.** The same market is called `US30`, `DOW`, `DJI`, `DJIA`,
`Dow Jones` or `YM` depending on the platform, so an unresolved name used to be
indistinguishable from a broken data source. One instrument is now looked up
from *any* name it goes by: [`api/aliases.py`](../api/aliases.py) is the single
table, `aliases.resolve()` is the only resolver, `GET /api/instruments/resolve`
exposes it, and the `aliases` field above lists every accepted spelling. Tickers
that merely resemble a catalog instrument (COMEX `GC` futures, the `DIA` fund
standing in for the Dow) resolve to **nothing** on purpose — serving another
market's data behind a familiar label is worse than reporting no data. The full
inventory is in [`SYMBOL_ALIASES.md`](SYMBOL_ALIASES.md).

### Quote

Fields: instrument ID, bid, ask, last, midpoint, spread, day open/high/low, previous close, absolute change, percentage change, market state, envelope.

### Bar

Fields: instrument ID, timeframe, open, high, low, close, volume, volume type, bar close timestamp, envelope.

Supported initial timeframes: `1D`, `4H`, `1H`, `15M`; provider availability may reduce this set.

### Macro observation

Fields: series ID, label, value, unit, period, release timestamp, revision timestamp, country, frequency, source, envelope.

### Economic event

Fields: stable event ID, event title, country, currency, impact, scheduled timestamp, actual, forecast, previous, revision, source, envelope.

### Positioning observation

Fields: instrument mapping, report date, long positions, short positions, net positions, open interest, percentile, weekly change, participant class, source, envelope.

### Sentiment observation

Fields: instrument, long percentage, short percentage, sample size, methodology, change, sentiment label, source, envelope.

### Seasonality observation

Fields: instrument, calendar period, average return, median return, positive frequency, sample count, lookback start/end, current period flag, source, envelope.

### Factor observation

Fields: factor key, instrument, raw value, normalized value, direction, confidence/completeness, inputs, calculation version, envelope.

### Score snapshot

Fields: instrument, score, scale, direction, factor contributions, completeness, model version, calculated timestamp, warnings.

## 4. Source plan

### Tier 1: first release

- Approved market-data source for USOIL OHLCV/quotes.
- FRED for selected daily macro series where key and usage rights permit.
- Approved economic-calendar source.
- Local deterministic fixtures for unavailable families.

### Tier 2: analysis enrichment

- CFTC public COT data for futures mappings, with instrument/contract caveats.
- Approved retail sentiment provider.
- Approved seasonality calculation from permitted historical data.
- Approved volatility/options provider.

### Tier 3: optional

- News/social sentiment provider.
- Valuation/fundamental datasets.
- Alternative data.

Do not choose a commercial vendor by habit. Compare coverage, historical depth, latency, redistribution terms, attribution, rate limits, and total cost before integration.

## 5. Freshness policy

Initial defaults, to be tuned by provider:

| Data | Fresh | Delayed | Stale |
|---|---:|---:|---:|
| Quote | ≤60s | provider-defined | >5m |
| Intraday bar | ≤2× timeframe | provider-defined | >6× timeframe |
| Daily macro | ≤48h after expected update | provider-defined | >7d |
| Calendar | ≤24h cache age | provider-defined | >48h |
| COT | ≤8d after report | n/a | >15d |
| Seasonality | ≤2d after close | n/a | >14d |

Thresholds must be configurable and displayed with the data-health page.

## 6. Missing-data rules

- Missing raw inputs remain missing.
- A factor is excluded from the score and completeness falls accordingly.
- A score is allowed only if minimum completeness is met.
- If the minimum is not met, show `Insufficient data`, not a neutral score.
- Never fill a missing factor with zero unless zero is a valid observed value.
- Never use a fallback from a different instrument type without explicit mapping.

## 7. Historical and contract concerns for USOIL

`USOIL` is not a universal exchange identifier. The project must record:

- provider and broker;
- CFD/spot/future classification;
- underlying reference, if disclosed;
- rollover/continuous-contract construction;
- timezone and session;
- adjustment method;
- whether volume is real or tick volume.

A score combining a broker CFD quote with futures COT data must show the mapping and an uncertainty note.

## 8. Storage lifecycle

1. Ingest provider payload into a permitted raw cache.
2. Normalize identifiers, timestamps, units, and quality.
3. Persist normalized observation.
4. Calculate factors.
5. Persist score snapshot with model version.
6. Expose only the normalized/derived response to the UI.
7. Retain raw payload only for the period permitted by the provider.

## 9. Export policy

Exports must include source, timestamp, model version, and license scope. Do not export provider data if the provider forbids redistribution. Derived scores are not automatically free of provider restrictions.
