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

## Open questions (G3)
- BE tolerance (currently exact zero).
- Favorable TP gap policy.
- N_min for matrix highlight.
- Sharpe definition.
- Causality gate verdict per class (9 names / 8 classes).
