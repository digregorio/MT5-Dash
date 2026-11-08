# Hyperopt for ICT Thresholds — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans (inline). Steps use checkbox (`- [ ]`) syntax.

**Goal:** Replace hand-tuned ICT engine constants with a searched parameter space, measured on the causal replay with the same objective the project already tracks (E[R]/Brier), gated by the Phase 3 lookahead harness.

**Architecture:** New pure module `services/ict/hyperopt.py`. The parameter space is a JSON env var (`ICT_HYPEROPT_SPACE`); evaluation reuses the existing pure `backfill.replay_symbol(symbol, bars_by_tf, ..., engine_config=params)` over bars already cached in the store (no MT5, no writes). The objective is mean `result_r` (E[R]) on resolved replay ideas with Brier as tiebreak. `sweep()` grid-searches, then validates the winner with `analysis.lookahead_report` — a leaky parameter set is rejected. Output is a report (best params + comparison table + the exact `ICT_ENGINE_CONFIG` JSON to apply); nothing auto-applies to the running worker.

**Tech Stack:** Python 3.14, `itertools.product`, existing `backfill.replay_symbol`, `ideas.outcome_stats`, `calibration`, `analysis.lookahead_report`.

**Spec:** Roadmap Phase 4. Applied only to the alert engine; no trading path.

## Global Constraints
- No MT5 access, no store writes during evaluation (replay_symbol is pure).
- Sweep cost is bounded: grid = cartesian product of the space; each cell replays the requested symbols only.
- The objective and its inputs must be identical for every candidate (same bars, same labelling) — only `engine_config` varies.
- Config: `ICT_HYPEROPT_SPACE` (JSON dict param → list of values), `ICT_HYPEROPT_MAX_COMBOS` (default 24, cap on grid size).

## Review Focus
- **Fair objective:** every candidate is labelled with `now=end_of_data` inside replay_symbol — no wall clock in the objective.
- **Leak gate:** the winning params must pass `lookahead_report` with those params active; a harness failure disqualifies the candidate (logged in the report as `rejected_by_lookahead`).
- **Determinism:** same input bars + same space → same ranking (no RNG).
- **Empty data:** no replay ideas → report `{"best": None, "reason": "no_ideas"}`, never crash.

---

### Task 1: Space + objective

**Files:**
- Modify: `config.py` (+ `.env.example`), after the ICT_PROT block
- Create: `services/ict/hyperopt.py`
- Test: `tests/test_ict_hyperopt.py`

**Interfaces:**
- Produces:
```python
DEFAULT_SPACE = {"displacement_atr": [1.25, 1.5, 2.0], "sweep_max_bars": [2, 3, 4],
                 "stop_buffer_atr": [0.4, 0.5, 0.7], "min_rr": [1.5, 2.0]}

def space() -> dict[str, list]:            # ICT_HYPEROPT_SPACE override or DEFAULT_SPACE
def grid(space: dict, max_combos: int) -> list[dict]:   # cartesian product, capped (deterministic order)
def objective(ideas: list[dict]) -> dict:  # {"n","exp_r","total_r","win_rate","brier"} via ideas.outcome_stats + labels
```
- `objective` brier: from calibration labels when a model exists is out of scope — Brier here = mean((1 − p̂)²) is not available per-candidate without refits; instead tiebreak = `win_rate` (documented in the report as tiebreak). Keep the report honest: `exp_r` primary, `n` secondary, `win_rate` tertiary.

- [ ] **Step 1:** Failing tests: `test_space_defaults_and_override` (env override parsed), `test_grid_capped_deterministic` (27 combos → first 24 in product order), `test_objective_on_known_rows` (2 alvo 2R + 1 stop −1R → exp_r = 1.0, n = 3).
- [ ] **Step 2:** Run → RED. **Step 3:** Implement. **Step 4:** GREEN. **Step 5:** Commit `feat(ict): hyperopt space and objective`.

### Task 2: Replay-backed evaluation + sweep

**Files:** Modify `services/ict/hyperopt.py`; extend tests.

**Interfaces:**
- Consumes: `backfill.replay_symbol(symbol, bars_by_tf, m5_bars, timeframes=..., htf=..., window=..., engine_config=params, min_score=..., min_rr_confirmed=..., offset_for=...) -> {"ideas": [...], ...}` (pure); store bars via `store.list_bars(symbol, tf, limit=...)`; `store.bar_symbols(tf)`.
- Produces:
```python
def evaluate_candidate(params: dict, *, bars_by_symbol: dict[str, dict[str, list]], m5_by_symbol: dict[str, list],
                       **replay_kwargs) -> dict:   # {"params", **objective, "ideas": n}
def sweep(space: dict, bars_by_symbol, m5_by_symbol, *, current: Optional[dict] = None,
          lookahead_fn: Optional[Callable[[dict], dict]] = None, max_combos: int = 24) -> dict:
    """{"current": {...}|None, "table": [candidate rows sorted by rank],
        "best": params|None, "best_score": {...}, "rejected_by_lookahead": [...],
        "engine_config_json": "<ICT_ENGINE_CONFIG JSON for the winner>"}"""
```
- `bars_by_symbol` built once by the caller (load bars from the store, reuse across candidates).
- Default `lookahead_fn` = real engine path bound via `analysis.engine_extract` on the first symbol's bars.

- [ ] **Step 1:** Failing tests: `test_evaluate_candidate_over_synthetic_replay` (reuse `test_ict_engine._bullish_setup_series` bars → replay produces ideas → objective fields present, n >= 1), `test_sweep_picks_best_and_ranks_deterministically` (fake bars crafted so one param value yields strictly better ER; run twice → same best), `test_sweep_rejects_leaky_winner` (lookahead_fn stub returning `{"ok": False}` for the would-be best → best falls to the next candidate, rejected list populated), `test_sweep_empty_data` (no bars → `{"best": None, "reason": "no_ideas"}`).
- [ ] **Step 2:** RED. **Step 3:** Implement. **Step 4:** GREEN. **Step 5:** Commit `feat(ict): replay-backed hyperopt sweep with lookahead gate`.

### Task 3: CLI report (documented run)

**Files:** Modify `services/ict/hyperopt.py` (`main(argv)` + `if __name__ == "__main__"`); docs in module docstring.

- [ ] **Step 1:** Test `test_main_prints_report` (capsys; args `--symbols TEST --json` on synthetic store → prints best params + table).
- [ ] **Step 2:** RED → implement argparse (`--symbols`, `--max-combos`, `--json`, `--db`) reusing `_job`-style bar loading from `backfill.py` patterns → GREEN.
- [ ] **Step 3:** Commit `feat(ict): hyperopt CLI report`.

### Task 4: Full suite + real smoke

- [ ] `py -3.14 -m pytest -q` all pass.
- [ ] Optional smoke (documented, not required for done-when): `py -3.14 -m services.ict.hyperopt --max-combos 6` against the real store if bars exist; record output in the final message.
- [ ] Commit fixups.
