# Scoring methodology

## 1. Purpose

The score is a compact summary of current market context. It is not a forecast, trade instruction, or replication of an unknown proprietary formula.

The initial model is intentionally transparent and will be called `edgefinder-v0` until validated against approved reference evidence.

## 2. Score scale

Use a symmetric scale from `-10` to `+10`:

- `+6.0` to `+10.0`: strongly constructive context.
- `+2.0` to `<+6.0`: constructive context.
- `>-2.0` to `<+2.0`: mixed/neutral context.
- `>-6.0` to `-2.0`: unfavorable context.
- `-10.0` to `-6.0`: strongly unfavorable context.

These ranges are product defaults, not claims about the reference. The public EdgeFinder material describes a positive score threshold around `+5`; this must be verified before any visual or semantic parity claim.

## 3. Factor groups

Initial groups and provisional weights:

| Group | Weight | MVP availability |
|---|---:|---|
| Technical trend and momentum | 35% | Yes, from approved price history |
| Volatility and market regime | 15% | Yes, realized volatility/ATR |
| Macro context | 25% | Partial, FRED/calendar and approved series |
| Positioning/sentiment | 15% | Disabled until source is approved |
| Seasonality | 10% | Disabled until history/method is approved |

Disabled groups are excluded from score aggregation, but the default completeness denominator is the full declared model weight (`1.0`), so the UI discloses reduced coverage instead of displaying false 100% coverage. A future model may explicitly define another denominator, but that choice must be versioned and tested.

## 4. Factor normalization

Each raw factor maps to `[-1, +1]`.

General approach:

1. define the raw metric and unit;
2. define lookback and comparison universe;
3. winsorize extreme values only if documented;
4. calculate percentile or z-score;
5. clamp to `[-1, +1]`;
6. map direction using an explicit function;
7. preserve the raw metric in the response.

No factor may use an undocumented hand-tuned threshold.

## 5. Proposed MVP factor definitions

### Technical trend

Inputs: daily closes from the durable store (`data/store/daily_bars/`).

Rule (matches the reference "4H / Daily Chart Trend"):

```
SMA(3)  = mean of the last 3 daily closes
SMA(14) = mean of the last 14 daily closes

SMA(3) > SMA(14)   → Bullish   → normalized = +1
SMA(3) < SMA(14)   → Bearish   → normalized = −1
SMA(3) = SMA(14)   → Neutral   → normalized =  0
```

The reference grades a crossover, so the reading carries direction only. The
distance between the two averages travels separately as `spread_pct`; grading
*how* bullish is a different claim and no source for that grading exists in the
reference snapshot, so no threshold is invented here.

Symbols the price provider will not serve directly are priced through a named,
transparent stand-in (see `api/provider_registry.py`). Where the stand-in moves
opposite the instrument — the Treasury *yield* rows, priced through bond ETFs —
the direction is inverted and the payload says so in `proxy` and `method`.

Output: `technical_trend` in `[-1, +1]`.

Two earlier versions of this reading were replaced and must not return: a hash
of the symbol name (which produced a "Bearish" gold while gold rose), and an
EMA(10)/EMA(30)-plus-slope pair that was not the reference's rule.

### Momentum

Inputs: RSI(14), rate of change, rolling return.

Rules:

- momentum is not equivalent to overbought/oversold;
- document whether extreme RSI is trend-confirming or mean-reversion evidence;
- conflicting momentum inputs reduce confidence rather than being silently averaged away.

### Volatility/regime

Inputs: ATR, realized volatility percentile, range expansion/contraction.

Volatility does not automatically imply bullish or bearish direction. It contributes to regime/context and may reduce confidence in directional factors.

### Macro context

Inputs initially may include:

- US10Y level and trend;
- USD index level/trend when available;
- relevant economic-event proximity and surprise data when available;
- oil-sensitive cross-asset relationship.

Macro direction must be asset-specific. For example, a stronger USD may have a different interpretation for oil than for USD-denominated cash holdings. The relationship must be documented, not assumed.

### Positioning/sentiment

Inputs when available:

- institutional net positioning and percentile;
- retail long/short split and change;
- volatility/options sentiment.

Extreme positioning is context, not a direct reversal signal. The model must identify whether it is using trend-following or contrarian interpretation.

### Seasonality

Inputs:

- average and median return for current calendar period;
- positive-return frequency;
- sample size;
- recent versus full-history comparison.

Small samples reduce the factor confidence and may exclude the factor.

## 6. Aggregation

For active factors:

```text
weighted_score = sum(normalized_factor * effective_weight)
                 / sum(effective_weight)
score = round(10 * weighted_score, 2)
```

Where `effective_weight` is zero for missing/invalid factors. A factor may be marked invalid due to stale data, incompatible instrument mapping, or provider error.

Completeness:

```text
completeness = sum(covered_model_weight) / sum(all_declared_model_weights)
```

Minimum default completeness: `0.60`.

Below the minimum:

- direction is `insufficient_data`;
- score is nullable in the API;
- UI displays available evidence without a directional conclusion.

## 7. Conflict handling

Expose:

- strongest positive contribution;
- strongest negative contribution;
- group-level dispersion;
- conflict label when groups disagree beyond a configured threshold.

Example:

> Technical trend is constructive, while positioning is unusually crowded short. Context is mixed; inspect the underlying observations.

## 8. Model versioning

Every score stores:

- model ID;
- semantic model version;
- factor list and weights;
- normalization lookbacks;
- data snapshot IDs;
- calculation timestamp;
- code/schema version.

Changing a weight, lookback, threshold, mapping, or source requires a new model version and golden-test fixtures.

## 9. Validation plan

- Validate each factor against hand-calculated fixtures.
- Compare score stability under small data changes.
- Backtest descriptively, not as proof of future performance.
- Test missing/stale/conflicting factors.
- Compare reference labels only after authorized capture.
- Never tune solely to reproduce a screenshot without understanding the formula.

## 10. Methodology UI requirements

Users can inspect:

- current raw value;
- normalized value;
- weight and contribution;
- source and timestamps;
- formula description;
- data quality;
- why a factor was excluded;
- model version.
