# Design — DST chop/spike filters in shadow mode

> **Reconciliação (2026-12-10):** `in_progress/branch-only`. A implementação está em `feature/dst-shadow-v1`, não no HEAD documentado em `docs/STATUS.md`. Holdout previsto para 2026-12-23; enforcement continua desligado por ADR-010.

## Intent

Evaluate whether candidate chop and price-spike filters improve the existing
DEMA Supertrend (DST) alerts, without changing live behavior before there is
comparative evidence. Keep the current DEMA(200) directional filter and the
existing Supertrend signal/exit rules as the baseline.

## Goals

- Define reproducible, closed-bar candidate features for chop and spikes.
- Record at each eligible DST entry whether each candidate filter would pass
  or reject it, without suppressing alerts, ledger entries, or notifications.
- Compare the baseline with each candidate and their combination on historical
  bars and a later, untouched evaluation period.
- Report sample size and risk-adjusted outcomes by symbol and direction; avoid
  asserting an edge when the sample is too small or uncertainty includes no
  improvement.

## Non-goals

- Replacing DST with the full Kalman SuperTrend Sentinel.
- Changing DEMA length, Supertrend parameters, entries, stops, exits, or alert
  delivery.
- Enforcing either filter on live alerts in this work.
- Using unclosed bars, future information, or extra market-data requests.

## Current project constraints

- `services/dema_supertrend_indicators.py` already computes DEMA/Supertrend,
  replays trades, and exposes `dst_risk_context` with ATR ratio, distance from
  DEMA in ATR units, and recent flip count.
- `services/ict/alert_worker.py::_dema_supertrend_alerts` processes stored bars
  and opens the paper-trade ledger; it also invokes the existing Drex risk gate.
- `services/dema_supertrend_tracker.py` persists trade annotations, and the
  gate already uses that mechanism. Existing tests cover indicator math,
  backtest/tracker parity, the worker, and risk context.
- The DST is configured for M15 by default and uses a 1,000-bar window with a
  700-bar minimum. The Drex gate defaults to `shadow`; this experiment is
  separate and must not change its behavior.

## Approaches considered

1. **Shadow instrumentation plus historical comparison (chosen).** Calculate
   candidate flags from information available at each closed signal bar, store
   them alongside the unchanged baseline trade, and compare baseline/filter
   variants in replay. This directly tests the recommendation while keeping
   live alerts safe.
2. **Enforce filters in the live worker now (rejected).** This can reduce
   alerts immediately but changes behavior before the filters have been
   validated and makes attribution harder.
3. **Replace DST with the full Kalman Sentinel (rejected for this experiment).**
   This tests a different strategy, so any result would not isolate whether
   chop/spike filtering benefits the existing system.

## Proposed experiment design

- Preserve the current DST as the control: DEMA(200), current Supertrend
  settings, current entry/exit rules.
- Compute candidate filter inputs strictly from bars up through the signal
  close. Start with existing measurable context: recent Supertrend flips for
  chop; ATR expansion and/or distance from DEMA in ATR units for spike risk.
- These are **proxies**, not ports of Kalman SuperTrend Sentinel (KSTS):
  `flips_last_50` is not its variance-ratio regime measure, and ATR expansion
  is not its 4-sigma spike definition. More importantly, KSTS spike-proofing
  changes whether a spike bar can flip the trend (signal generation); it is
  not merely an entry filter. Therefore a negative result here does not refute
  KSTS, and a positive result does not validate it. Testing that KSTS behavior
  requires a separate signal-generator variant and experiment.
- Before scoring outcomes, inspect historical feature distributions and set
  documented, configurable thresholds for each candidate. Keep chop-only,
  spike-only, and combined variants distinct. Freeze thresholds before the
  holdout period; do not infer thresholds from holdout outcomes.
- Attach a versioned shadow record to every baseline entry containing the
  feature values, threshold/version, pass/reject flags, and timestamp. A
  missing/invalid feature is recorded as unknown and never changes the
  baseline signal or alert.
- **Primary comparison:** on each closed baseline trade in the untouched
  holdout, classify its entry as kept, rejected, or unknown by each frozen
  candidate filter, then compare the observed baseline R of kept vs. rejected
  trades. The primary effect is `mean_R(kept) - mean_R(rejected)`, with a
  predeclared 95% confidence interval. A positive difference means the filter
  selects a higher-R subset. To claim specifically that a filter removes
  negative-expectancy entries, the rejected group's mean R must also be below
  zero; if it is positive but below the kept group's mean, report a higher
  expectancy per retained trade, but do not describe the filter as eliminating
  losing trades. Report both group means and their confidence intervals. This
  per-baseline-trade partition avoids comparing two independently generated
  trade sets for the primary test.
- Since the worker/backtest allow only one open trade per symbol/timeframe,
  replaying a filter can also admit a later signal that the baseline could not
  enter. Thus filtered replay outcomes are a **secondary operational
  simulation**, not the primary statistical test or necessarily a literal
  subset of baseline trades. Use identical bars, baseline exits, and accounting
  in all replay variants; report replay-specific entries and outcomes
  separately.
- Use chronological development/holdout periods. For the primary comparison,
  include only baseline trades entered and resolved inside the holdout; report
  open, boundary-crossing, and unknown-feature trades separately. This leaves
  only ordinary endpoint censoring, not mismatched candidate-vs-baseline trade
  sets. Do not tune thresholds or change the split after examining holdout R.
- **Decision unit:** the pooled eligible DST cohort across configured symbols
  is the sole primary decision unit; require at least 30 closed holdout baseline
  trades overall and at least 10 kept and 10 rejected observations for a
  filter's primary comparison, otherwise mark it inconclusive. Direction-level
  analysis is a predeclared secondary stratum; it can support a direction-only
  decision only if it independently meets the same sample criteria. Per-symbol
  results are descriptive only and cannot drive a decision.
- Report counts and proportions (kept/rejected/unknown), each group's mean R,
  their mean-R difference and 95% CI, plus replay outcomes: expectancy/total R,
  win rate, profit factor, maximum drawdown, and uncertainty intervals. Use a
  date-block bootstrap for uncertainty to preserve common market periods across
  symbols. Distinguish filter-selection evidence from replay-level performance.
- Keep shadow collection and replay fail-open: diagnostic or persistence
  failures must not prevent existing DST alert processing.

## Acceptance criteria

- With the experiment enabled, a signal that passes or fails either candidate
  still creates the same DST alert and baseline ledger trade as before.
- With the experiment disabled or context unavailable, output and behavior
  match the current system.
- Historical replay reproduces baseline results exactly when candidate filters
  are disabled; each filter variant is deterministic and uses no future bars.
- Tests cover threshold boundaries, missing inputs, closed-bar/no-lookahead
  behavior, persisted annotations, replay parity, and worker fail-open behavior.
- The report clearly distinguishes measured results from hypotheses and does
  not recommend enforcement unless the predeclared sample requirements are met
  (at least 30 closed holdout baseline trades overall, with at least 10 kept
  and 10 rejected) and the primary 95% CI lower bound for
  `mean_R(kept) - mean_R(rejected)` is above zero. To claim that the filter
  removes negative-expectancy entries, the rejected group's mean R must be
  below zero; otherwise describe only the relative expectancy difference.
  Report (but do not substitute for this primary test) absolute filtered-replay
  expectancy and profit factor; if sample requirements are unmet, mark the
  result inconclusive. This adapts the minimum-sample and uncertainty discipline in
  `docs/superpowers/plans/2026-11-16-forensic-ict-dst-persistence-plan.md` to
  the entry-filter experiment.

## Implementation calls for the plan

- Choose thresholds only after inspecting the available historical DST bars;
  record the selected values and rationale in the implementation plan before
  evaluating the holdout.
- Select exact development/holdout date boundaries based on the retained
  history and sample coverage, without changing the chronological split after
  observing holdout outcomes.
- Decide whether the shadow record belongs directly on the existing trade
  annotation or in a separate append-only experiment record, based on storage
  limits and the need to preserve signal-level observations.
