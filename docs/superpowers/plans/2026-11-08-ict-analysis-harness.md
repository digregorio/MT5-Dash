# Lookahead + Walk-Forward Analysis Harness — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans (inline). Steps use checkbox (`- [ ]`) syntax.

**Goal:** Prove mechanically that ICT features and the Drex state carry no future data, via a reusable lookahead harness and a rolling-origin walk-forward stability report.

**Architecture:** New pure module `services/ict/analysis.py`. `lookahead_report` compares feature rows of setups detected at bar *t* computed from a truncated window `bars[:t]` vs a window extended with future bars `bars[:t+horizon]` — any difference is a leak. `walk_forward_report` re-fits the calibration model at chronological origins and scores strictly-ahead rows, comparing aggregate OOS Brier against the single-shot `calibration.train` fit. Drex gets a light no-mutation check. Runs inside the normal pytest suite.

**Tech Stack:** Python 3.14, pytest, existing `engine.analyze_timeframe`, `calibration.train/predict`, `backfill.replay_symbol`.

**Spec:** Roadmap Phase 3 (`docs/superpowers/plans/2026-11-08-dashboard-improvements-roadmap.md`): lookahead + recursive-analysis harness; CI = pytest; done-when includes an injected future-peek fixture that makes the harness fail.

## Global Constraints
- Read-only; no DB writes; no MT5/bridge access; no new dependencies.
- Pure functions over bars/rows; worker times are naive server time (see `protections._parse_ts`).
- Harness must be usable with synthetic bars in tests (fast) and real cached bars (worker path), without writing to the store.

## Review Focus
- **Anchor identity:** a setup's identity across windows is its `setup_id`/`zone_id` (deterministic hash) — features compare only when the same setup exists in both windows; absence in the longer window counts as `dropped_by_cap` (max_zones ranking), never as a leak.
- **Empty/short windows:** cuts before `min_bars` must be skipped, not crash.
- **Byte-identical comparison:** float dicts compare via canonical JSON; NaN must not equal NaN silently (json dumps non-finite floats — the repo already sanitizes non-finite floats elsewhere; comparison flags any difference).
- **Leak must bite:** the injected-leak fixture test must FAIL the harness (ok=False), proving the harness detects leaks.

---

### Task 1: `lookahead_report` (pure harness)

**Files:**
- Create: `services/ict/analysis.py`
- Test: `tests/test_ict_analysis.py`

**Interfaces:**
- Consumes: `engine.analyze_timeframe(symbol, tf, win, *, bias=None, config=cfg, now=close_dt, context=..., ref_levels=...) -> {"status","setups",...}` (setups carry `setup_id`, `features`, `detected_bar_time`, `created_bar_time`).
- Produces:
```python
def lookahead_report(bars: list[dict], extract: Callable[[list[dict], Any], list[dict]], *,
                     cuts: Optional[list[int]] = None, horizon: int = 3, min_bars: int = 30) -> dict:
    """extract(window, as_of_time) -> list[feature-dicts] for setups detected at as_of (window's last bar).
    Returns {"ok": bool, "cuts_checked": int, "compared": int, "dropped_by_cap": int,
             "mismatches": [{"cut": t, "setup_id": str, "keys": [differing keys]}]}"""

def engine_extract(symbol: str, tf: str, *, config: Optional[dict] = None,
                   htf_bars: Optional[list[dict]] = None, htf: str = "H4") -> Callable:
    """Binds the real engine path: runs analyze_timeframe on the window and returns
    feature dicts of setups whose detected_bar_time == as_of."""
```

- [ ] **Step 1:** Failing tests: `test_lookahead_ok_on_causal_engine` (real engine on `_bullish_setup_series`; ok True, mismatches []), `test_lookahead_bites_on_injected_leak` (leaky stub extractor returning `{"peek": bars[-1]["close"]}` from the *window passed to the extended call* anchored incorrectly — the stub reads the full bars list captured at construction, so the value changes with the horizon; ok False, mismatch listed), `test_lookahead_skips_short_cuts` (cuts below min_bars skipped, no crash).
- [ ] **Step 2:** Run → RED (ModuleNotFoundError).
- [ ] **Step 3:** Implement both functions. Comparison: `sorted(json.dumps(f, sort_keys=True, default=str))` per row; per-key diff via recursive compare of the two dicts.
- [ ] **Step 4:** Run → GREEN.
- [ ] **Step 5:** Commit `feat(ict): lookahead harness proving causal feature extraction`.

### Task 2: `walk_forward_report` (rolling-origin stability)

**Files:** Modify `services/ict/analysis.py`; extend `tests/test_ict_analysis.py`.

**Interfaces:**
- Consumes: `calibration.train(rows, kind)` → model dict; `calibration.predict(model, row)` → `{"p": float}`; rows in the `ideas_for_training` shape (`features`, `outcome`, `detected_at`, `trade.rr`); label y = 1 iff `outcome == "alvo"`.
- Produces:
```python
def walk_forward_report(rows: list[dict], kind: str = "m5", *, min_train: int = 30, step: int = 10,
                        tolerance: float = 0.15) -> dict:
    """Rolling-origin: for each cut, train(rows[:cut]) then Brier over rows[cut:cut+step].
    Returns {"folds": [{"cut","n_train","n_test","brier"}], "oos_brier", "insample_brier",
             "stable": bool} — stable iff mean OOS brier <= insample brier * (1 + tolerance)
             and at least one fold has n_test > 0."""
```

- [ ] **Step 1:** Failing tests: `test_walk_forward_stable_on_separable_rows` (synthetic rows where `rr` separates outcomes; stable True), `test_walk_forward_unstable_on_reversed_labels` (labels flipped mid-series → stable False), `test_walk_forward_needs_min_rows` (fewer rows than min_train → `{"folds": [], "stable": True}` vacuous, no crash).
- [ ] **Step 2:** Run → RED.
- [ ] **Step 3:** Implement. Brier = mean((p − y)²); insample = single-shot `calibration.train(rows)` validation brier (reuse `model["validation"]["brier"]` when present, else compute in-sample).
- [ ] **Step 4:** Run → GREEN.
- [ ] **Step 5:** Commit `feat(ict): rolling-origin walk-forward stability report`.

### Task 3: Drex state no-mutation check

**Files:** extend `tests/test_ict_analysis.py` (test only; implementation = existing `services/ai/drex_state.py`).

- [ ] **Step 1:** Test `test_drex_state_only_stamps_metadata`: given a rich state dict, the stamped copy differs from the input only by `as_of`/`state_schema_version` keys, and the input dict is not mutated.
- [ ] **Step 2:** Run → expect GREEN already (documents the contract); if RED, fix `drex_state.py`.
- [ ] **Step 3:** Commit `test(ict): pin drex state stamping to metadata-only`.

### Task 4: Suite + commit

- [ ] `py -3.14 -m pytest -q` → all pass; commit any fixups.
