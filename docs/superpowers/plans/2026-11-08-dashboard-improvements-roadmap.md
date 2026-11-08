# MT5-Dash Alert Dashboard — Phased Improvement Roadmap

**Date:** 2026-11-08
**Scope rule:** the dashboard works **only with alerts**. Nothing in this roadmap touches real-trade automation or order execution.
**Companion plan:** Phase 1 is fully specced in `docs/superpowers/plans/2026-11-08-dashboard-improvements-protections.md`. Later phases get their own detailed plan (same template) when they start.

---

## Prioritization (most → least useful)

| # | Phase | Why this order |
|---|-------|----------------|
| 1 | Protections for the alert feed | Kills noise on data you already compute; biggest UX win per line of code; freqtrade vocabulary, config-driven, zero execution risk |
| 2 | Per-symbol/setup performance report | Makes Phase 1's mutes *explainable* in the UI; you already have the track-record data; cheap |
| 3 | Lookahead + recursive analysis harness | Protects everything else: proves the calibration model and Drex state use no future data; hardens the whole pipeline |
| 4 | Hyperopt for ICT thresholds | Turns hand-tuned constants into a searched space, measured against the same ER/Brier you already track; depends on Phase 3 being trustworthy |
| 5 | Dynamic pairlist | Replaces hand-mapped universe with filter-driven selection (volume, volatility, spread, range stability); needs the Phase 3 harness to validate the filters |
| 6 | Plotting/annotation | Mark sweep/MSS/zone/killzone events + ideas on the chart (plot-dataframe style); nice-to-have, no accuracy impact |

**Note on the FreqUI analysis:** the freqtrade/freqUI ecosystem is trade-centric (wallet balance, trade view, backtesting in webserver mode). Almost nothing of it transfers to an alerts-only dashboard, except its *protections* concept (Phase 1) and its *dashboard/multi-bot overview pattern* (the read-only status endpoint in Phase 1 Task 4). Multi-bot fleet features, wallet charts and backtest UI are explicitly out of scope here.

---

## Phase 1 — Alert-feed protections

**Value:** 9/10 — directly reduces alert noise; uses existing `ict_ideas` data; no execution surface.

**Deliverables:**
- `services/ict/protections.py` — `ProtectionManager` with 4 config-driven rules, in freqtrade vocabulary:
  - **CooldownPeriod** — mute `(symbol, timeframe)` for `ICT_PROT_COOLDOWN_BARS` after a loss
  - **StoplossGuard** — mute after `ICT_PROT_STOPLOSS_MAX_STOPS` stop-losses within `ICT_PROT_STOPLOSS_WINDOW_BARS`
  - **MaxDrawdown** — global risk-off after `ICT_PROT_DRAWDOWN_MAX_CONSECUTIVE_LOSSES` consecutive losing ideas; clears as the window slides
  - **LowProfitPairs** — mute symbol whose mean `result_r` over the last N ideas is below `ICT_PROT_LOWPROFIT_MIN_ER`
- Config via `ICT_PROT_*` env vars in `config.py`
- Suppression gate in `services/ict/alert_worker.py` (log-only, no DB writes)
- Read-only `GET /api/ict/protections` so the dashboard can show current mutes

**Status:** ✅ detailed plan written — `docs/superpowers/plans/2026-11-08-dashboard-improvements-protections.md`

**Done when:** the 4 rule tests + worker suppression test + API test pass; fresh store keeps emitting alerts (protections are inert without loss history).

---

## Phase 2 — Per-symbol / per-setup performance report

**Value:** 8/10 — turns the Phase 1 mutes from opaque to explainable.

**Deliverables:**
- Extend `services/trade_analytics_service.py` (already computes stats at line ~80, heatmaps at ~163) with idea-based stats: hit rate, mean `result_r` (ER), win streak, last outcome, per symbol **and** per setup type
- New route `GET /api/ict/performance` (mirrors freqtrade's `/performance` endpoint, applied to ideas instead of trades)
- Dashboard table: sortable by ER, with the mute state from Phase 1 shown inline

**Dependencies:** Phase 1 (shows protection state next to each symbol)
**Done when:** per-symbol table renders from `/api/ict/performance`; numbers reconcile with the existing `/api/ict/track-record` (same source rows, `ict_ideas`).

---

## Phase 3 — Lookahead + recursive analysis harness

**Value:** 8/10 — infrastructure that de-risks Phases 4 and 5; hardens `services/ict/calibration.py` and the Drex pipeline.

**Deliverables:**
- `services/ict/analysis.py` (or `tools/`) with two pytest-invokable harnesses:
  - **lookahead**: for each feature used in `calibration.py` (`NUMERIC`/`FLAGS`), rebuild the feature row on a truncated candle window and assert it is byte-identical to the feature row computed with the full history (no future peeking)
  - **recursive walk-forward**: train on [0..t], score [t..t+1], slide; assert aggregate Brier/ER is stable vs the single-shot `calibration.train` fit (within a configured tolerance)
- CI step in the test run (`py -3.14 -m pytest -q` already the entry point; harness runs there)

**Dependencies:** none (pure test infrastructure)
**Done when:** both harnesses pass on the current feature set; a deliberately injected future-peek feature (test fixture) makes the lookahead harness fail — proof it bites.

---

## Phase 4 — Hyperopt for ICT thresholds

**Value:** 7/10 — replaces hand-tuned constants (wick ATR, displacement, `dist_atr`, score weights) with a search measured on the replay.

**Deliverables:**
- `services/ict/hyperopt.py`: objective = mean `result_r` (ER) and/or Brier score on the replay sample (same metric `calibration` already reports)
- Parameter space defined in config (env-var ranges), sweep over the replay store
- Output: best parameter set + a comparison table (current vs best), **applied only to the alert engine** — no trading logic involved
- Reuses the Phase 3 harness so every hyperopt result is validated against lookahead

**Dependencies:** Phase 3 (otherwise a hyperopt could "improve" metrics via lookahead leakage)
**Done when:** a documented run finds a parameter set; changing only env vars reproduces the alert score difference.

---

## Phase 5 — Dynamic pairlist

**Value:** 6/10 — the universe is currently hand-mapped via `contracts.universe()[:ICT_UNIVERSE_LIMIT]` (`alert_worker.refresh_universe`, line ~290).

**Deliverables:**
- Filters (each individually toggleable, config-driven): average volume, volatility (ATR%), spread, range stability
- `services/ict/pairlist.py` producing a scored, capped universe; worker swaps the hardcoded slice for it
- The Phase 3 harness validates the filter features too
- Fallback: on filter failure, keep the previous universe (log warning)

**Dependencies:** Phase 3
**Done when:** on a replay, the filtered universe keeps the top symbols by ER and drops the bottom ones; disabling all filters reproduces the old hand-mapped universe.

---

## Phase 6 — Plotting / annotation

**Value:** 5/10 — visual context; no accuracy impact.

**Deliverables:**
- Annotate the Lightweight-Charts view (`src/ict/IctChart.jsx` + `src/ict/overlay.js`) with ICT events: sweep, MSS, zone, killzone (plot-dataframe style: marker + optional line)
- Data path: extend `/api/ict/chart` (line ~1802 in `api/main.py`) to include event markers alongside candles
- Optional: mark stored ideas on the chart (entry/exit of the setup)

**Dependencies:** none, but low priority
**Done when:** a symbol with known events shows them as markers that disappear when the events are filtered out in the API response.

---

## Suggested execution order

1. Implement Phase 1 from its detailed plan (5 tasks, TDD).
2. Phase 2 (small, builds on Phase 1 data) — or Phase 3 first if you prefer to lock in test infra before adding features.
3. Phase 3 → 4 → 5 in order (each depends on the previous for trustworthiness).
4. Phase 6 whenever it's convenient — it's independent.

Each phase after Phase 1 gets a detailed plan in `docs/superpowers/plans/` using the same template before implementation starts.
