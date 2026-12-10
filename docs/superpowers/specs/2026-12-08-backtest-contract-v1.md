# Backtest Contract v1 — canonical semantics

Extracted from plan §5 (F0′/F1). The contract module is `services/backtest_contract.py`.

## Input
Strategy + version, adapter version, symbol, normalized timeframe (M15, H1...), from/to,
warmup_bars, data source (`mt5`/`cache`/`fake`), data snapshot hash, normalized params,
execution policy, costs (spread/commission/swap/slippage — zero allowed, omission rejected).

## Execution policy
- Same-bar TP and SL: **SL wins** (conservative default). `sl_first`/`tp_first` configurable.
- Gap open beyond stop: fill at open. Long `min(open, SL)`; short `max(open, SL)`. `gap=True`.
- Price exits (SL/TP) are engine intrabar; signal exits evaluate on close.
- Costs mandatory.

## Canonical trade
Entry/exit time+price, side, quantity, SL/TP, exit_reason, exit_kind (`price`/`signal`/`end`),
status (`closed`/`open`/`cancelled`/`invalid`), gross/net PnL with currency, r_multiple
(null without stop) + r_reason, duration bars, flags (gap, forced_end, breakeven),
origin semantics (e.g. `kst_tp1_win`).

## Classification
WIN > 0, LOSS < 0, BE == 0 (exact zero until a tolerance is decided).
OPEN separate. UNRATED (no stop) outside W/L/BE. END outside canonical stats, counted as forced_end.

## Statistics
- Rates always fractions (0..1), never %.
- `win_rate = wins/(wins+losses)`; BE/UNRATED excluded; null when denominator zero.
- Always publish closed_trades, open_trades, breakeven, unrated, forced_end.
- `profit_factor` null when no losses; `pf_state` ∈ {ok, no_losses, no_trades, all_breakeven}.
- Never `gross_loss = 1` artificial.
- Expectancy/total/drawdown always with `unit`; R and money never mixed in ranking/matrix.
- Sharpe excluded until a written definition exists.

## Period boundaries
Warmup separate from counted period. Position opened before `from`: discarded.
Open at end: `status=open`, outside W/L, mark-to-market PnL in a separate field.

## Run persisted
run_id, status, progress, timestamps, params, input_hash, data_snapshot, source, versions
(engine/strategy/adapter), execution policy, data_quality (coverage, gaps, warmup,
requested_bars vs served_bars, truncated), warnings, structured error (code, message),
native_stats, canonical_stats, unit, ranking_key, trades.

Error = run failed, never a line of zeros. `empty_run` = legitimate 0 trades, status succeeded.

## Adhesion key
`strategy|symbol|timeframe|direction`. Session/killzone only when populated.
Matrix cells compare only same window/snapshot and same unit. Best requires n >= N_min.

## Cache
Key includes strategy, version, params, symbol, timeframe, period, data hash, engine and adapter
versions. Scope per run/instance; `_backtest_states` per run.

## Sharpe v1 (decided 2026-12-09)

Resolves the open question "Sharpe definition". Supersedes the legacy calculation in
`services/backtest/metrics.py` (event-based equity, `np.std` ddof=0, `sqrt(252)` applied to
irregular intervals, `0` used as the "undefined" value) — that code is out of envelope and must
not be ported.

### S1 — Return series
- Basis: **money equity in account currency, mark-to-market** (floating PnL of open positions
  included) sampled once per bar close by the engine loop.
- Resampled to **one observation per trading day**, taken from the **last bar close of that day**
  (the session's final bar), not from calendar midnight. Days with no bars are dropped, never
  forward-filled.
- Returns are **simple**: `r_t = E_t / E_{t-1} - 1`. No log returns in v1.
- `initial_balance` is `E_0` only and is not itself a return.
- External cash flows: none in v1 (single initial balance). If deposits/withdrawals are added
  later, the series must become TWR and this section reopens.

Rationale: daily is the only basis comparable across timeframes in the matrix. Bar-level returns
are not (M15 and H1 produce different `n` and different `sigma`), so a bar-level Sharpe cannot
sit in the same matrix cell comparison.

### S2 — Frequency and annualisation
- `A = 252` trading days/year, fixed. Annualisation factor `sqrt(252)`.
- **Not** fitted to the observed span (fitting rewards short runs and breaks comparability).
- `sharpe = mean(r_t - rf_d) / stdev(r_t - rf_d, ddof=1) * sqrt(252)`, stdev is the **sample**
  stdev (ddof=1), not population.

### S3 — Risk-free rate
- Constant annual rate `rf_annual`, recorded per run in the envelope, **default `0.0`**.
  `rf_d = rf_annual / 252`, subtracted from every return.
- No risk-free *series* in v1.
- `rf_annual` is part of the cache key (changing it invalidates cached runs).

### S4 — Minimum sample
- Sharpe is published only when `n_returns >= 30` **and** `closed_trades >= 10`.
  `open`, `unrated` and `forced_end` do not count towards `closed_trades`.
- Otherwise `sharpe = null`, `sharpe_state = "insufficient_sample"`, and `n_returns` is still
  published so the caller can see how far off it is.
- Constants: `SHARPE_MIN_RETURNS = 30`, `SHARPE_MIN_TRADES = 10`. Same floor as `N_min` for the
  matrix highlight (one number, not two).

### S5 — Zero and degenerate deviation
- `stdev == 0` (including `n_returns < 2`) → `sharpe = null`, `sharpe_state = "zero_variance"`.
  **Never `0.0`** as a stand-in. A computed `0.0` (mean excess exactly zero with non-zero
  deviation) is a legitimate value and stays `0.0` with `sharpe_state = "ok"`.
- `flat_fraction` = share of returns exactly `0.0`, always published. If `flat_fraction > 0.5`
  → `sharpe_state = "degenerate_flat"`; the value is kept for inspection but excluded from the
  matrix and from ranking (frozen equity deflates `sigma` and inflates Sharpe).
- `E_t <= 0` anywhere in the series → `sharpe_state = "non_positive_equity"`, `sharpe = null`
  (returns are undefined past ruin).
- No winsorisation, no clipping, no resampling other than S1 in v1.

### S6 — States
| `sharpe_state` | condition | `sharpe` |
| --- | --- | --- |
| `ok` | all of S1–S4 satisfied, `sigma > 0`, `flat_fraction <= 0.5` | value |
| `no_trades` | `closed_trades == 0` | `null` |
| `insufficient_sample` | `n_returns < 30` or `closed_trades < 10` | `null` |
| `zero_variance` | `sigma == 0` | `null` |
| `degenerate_flat` | `flat_fraction > 0.5` | value, excluded from matrix/ranking |
| `non_positive_equity` | `E_t <= 0` in the series | `null` |

Only `ok` may enter `ranking_key`, matrix aggregation or "best" selection. Display of a null is
`N/D`, never `0.00`.

### S7 — Output contract
`canonical_stats` stays trade-based and gains no Sharpe. A sibling key `risk_stats` is added to
the run envelope:

```json
"risk_stats": {
  "sharpe": 1.84,
  "sharpe_state": "ok",
  "n_returns": 412,
  "rf_annual": 0.0,
  "flat_fraction": 0.06,
  "annualisation_days": 252,
  "stdev_ddof": 1,
  "equity_basis": "money",
  "sampling": "daily_last_bar"
}
```

Pure entry point, next to `classify_trades` in `services/backtest_contract.py` (no MetaTrader5, no
numpy — stdlib `statistics` only):

```python
sharpe_v1(equity_points, *, unit="money", closed_trades=0, rf_annual=0.0) -> dict
# equity_points: [(datetime, equity_mtm), ...] bar-close samples, ascending
# returns the risk_stats dict above; never raises on empty/short input
```

### S8 — Edge cases
- **Day boundary** = the date of the bar timestamp as served (broker server time). No timezone
  conversion in v1; a session spilling past midnight splits into two days, documented, accepted.
- **Gaps / truncated data**: Sharpe is still published; data problems surface through
  `data_quality` and `warnings`, not by silently suppressing the metric.
- **`unit`**: Sharpe is defined on money equity only. R-based and per-trade Sharpe are out of
  scope for v1 and must not be emitted under the same key.
- Rounding at the boundary only (`3` decimals for `sharpe`); internally full precision.

### S9 — Acceptance vectors
Assert with `abs(got - expected) < 1e-9` unless noted.

| case | input | expected |
| --- | --- | --- |
| flat equity, 40 days | `r_t = 0` for all `t` | `sharpe=null`, `zero_variance`, `flat_fraction=1.0` |
| no deviation, rising | `r_t = +0.001` × 30 | `sharpe=null`, `zero_variance` (must **not** be `inf` or a huge number) |
| real zero | 40 days alternating `+0.01` / `-0.01`, `rf=0` | `sharpe=0.0`, state `ok` |
| normal case | 29 × `+0.002` and 1 × `-0.001`, `rf=0` | `mean=0.0019`, `sd=5.47723e-4`, `sharpe≈55.07` (2 dp) |
| rf shift | as above, `rf_annual=0.0252` | `mean_excess=0.0018`, `sharpe≈52.18` (2 dp) |
| short | 29 returns | `sharpe=null`, `insufficient_sample`, `n_returns=29` |
| few trades | 200 returns, `closed_trades=9` | `sharpe=null`, `insufficient_sample` |
| ruin | series reaching `0.0` | `sharpe=null`, `non_positive_equity` |

### S10 — Implementation checklist
1. Engine: record `(bar_time, equity_mark_to_market)` at **every** bar close (one append per bar,
   floating PnL included) — today `equity_curve` is only appended on trade events.
2. `services/backtest_contract.py`: `sharpe_v1` + constants + states, stdlib only.
3. Facade / `backtest_adapters`: emit `risk_stats` in the envelope; old `BacktestResult.sharpe_ratio`
   either becomes this value or is removed — never two different Sharpes in one run.
4. Cache key: add `rf_annual`.
5. `backtest_matrix` / ranking: ignore any `sharpe_state != "ok"`.
6. Tests: the eight S9 vectors plus an engine test that the per-bar series has one point per bar.

## Open questions (G3)
- BE tolerance (currently exact zero).
- Favorable TP gap policy.
- N_min for matrix highlight (reuses `SHARPE_MIN_*` = 30 returns / 10 trades; confirm).
- ~~Sharpe definition~~ → resolved above, §Sharpe v1.
- Causality gate verdict per class (9 names / 8 classes).
