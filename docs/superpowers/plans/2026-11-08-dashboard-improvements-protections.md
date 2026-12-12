# Alert Feed Protections Implementation Plan

> **Reconciliação (2026-12-10):** `integrated/historical`. Há commits correspondentes às regras; os checkboxes desmarcados são transcrição original, não pendência automática. Estado e limites atuais em `docs/STATUS.md`.

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add four config-driven protection rules (CooldownPeriod, StoplossGuard, MaxDrawdown, LowProfitPairs) that mute symbols in the ICT alert feed, in the spirit of freqtrade protections but applied to *ideas/alerts*, never to trade execution.

**Architecture:** A new `services/ict/protections.py` exposes `ProtectionManager`, which reads resolved ideas from the existing `ict_ideas` table and computes per-symbol mute decisions. `services/ict/alert_worker.py` consults the manager before emitting alerts (suppression is log-only, no DB writes). A read-only API endpoint surfaces current mutes in the dashboard.

**Tech Stack:** Python 3.14, FastAPI, SQLite (existing `services/storage/sqlite_store.py`), pytest.

**Spec:** User request (2026-11-08): ranked improvement ideas for the alert dashboard, item 1 — "Protections para o feed de alertas": freqtrade's four protectors become rules over ideas; config-driven; reduce noise without touching execution. Note: this repo emits **alerts only** — real-trade automation is out of scope by explicit instruction.

## Global Constraints

- Protections may only suppress **alerts**; they must never call or modify any trading/automation path.
- All new settings follow the existing env-var pattern in `config.py`, prefixed `ICT_PROT_`.
- No new external dependencies.
- New module lives in `services/ict/`, following existing naming (snake_case module, CamelCase class).
- The manager must be read-only against `ict_ideas` (SELECT only); no schema migrations.
- All resolved-idea reads go through the existing store API; do not open raw SQL connections in the new module.

## Review Focus

- **Restart persistence:** a symbol muted by cooldown should stay muted after a worker restart, because mutes are recomputed from `ict_ideas.resolved_at` (no in-memory-only state). Test: `test_cooldown_survives_restart`.
- **Empty history:** a symbol with zero resolved ideas must never be muted. Test: `test_no_history_symbol_is_allowed`.
- **Clock order:** ideas must be ordered by `resolved_at`, not `detected_at`, when counting consecutive losses. Test: `test_consecutive_losses_use_resolved_at_order`.
- **Timeframe separation:** a loss on M15 must not mute H1 alerts for the same symbol — mute keys are `(canonical_symbol, timeframe)`. Test: `test_mute_is_per_timeframe`.
- **Global risk-off scope:** MaxDrawdown mutes ALL symbols while active, and the mute state must clear as the rolling window slides past old losses. Test: `test_global_mute_clears_when_window_slides`.

---

### Task 1: Config constants for protections

**Files:**
- Modify: `config.py` (near line 81, after `ICT_ALERT_COOLDOWN_SECONDS`)
- Modify: `.env.example` (after `ICT_UNIVERSE_LIMIT=80`)
- Test: `tests/test_protections_config.py` (create)

**Interfaces:**
- Consumes: nothing (leaf task).
- Produces: module-level constants in `config.py`, consumed by all later tasks:
  - `ICT_PROT_ENABLED: bool` (default `"1"`)
  - `ICT_PROT_COOLDOWN_BARS: int` (default `"4"` — bars of the idea's timeframe; converted to seconds by the manager using the timeframe map)
  - `ICT_PROT_STOPLOSS_MAX_STOPS: int` (default `"3"` — stop-outs within the window before muting)
  - `ICT_PROT_STOPLOSS_WINDOW_BARS: int` (default `"48"`)
  - `ICT_PROT_DRAWDOWN_MAX_CONSECUTIVE_LOSSES: int` (default `"5"` — consecutive losing ideas before global risk-off)
  - `ICT_PROT_LOWPROFIT_MIN_IDEAS: int` (default `"10"` — minimum resolved ideas before the ER rule applies)
  - `ICT_PROT_LOWPROFIT_MIN_ER: float` (default `"0.0"` — mute symbol if mean `result_r` < this)

- [ ] **Step 1: Write the failing test**

```python
# tests/test_protections_config.py
import importlib

def test_protection_defaults(monkeypatch):
    for name in ("ICT_PROT_ENABLED", "ICT_PROT_COOLDOWN_BARS",
                 "ICT_PROT_STOPLOSS_MAX_STOPS", "ICT_PROT_DRAWDOWN_MAX_CONSECUTIVE_LOSSES",
                 "ICT_PROT_LOWPROFIT_MIN_ER"):
        monkeypatch.delenv(name, raising=False)
    import config
    importlib.reload(config)
    assert config.ICT_PROT_ENABLED is True
    assert config.ICT_PROT_COOLDOWN_BARS == 4
    assert config.ICT_PROT_STOPLOSS_MAX_STOPS == 3
    assert config.ICT_PROT_DRAWDOWN_MAX_CONSECUTIVE_LOSSES == 5
    assert config.ICT_PROT_LOWPROFIT_MIN_ER == 0.0
```

- [ ] **Step 2: Run test to verify it fails**

Run: `py -3.14 -m pytest tests/test_protections_config.py -v`
Expected: FAIL with `AttributeError: ... ICT_PROT_ENABLED`

- [ ] **Step 3: Implement the constants in `config.py`**

Follow the existing one-line pattern, e.g.:

```python
ICT_PROT_ENABLED = os.getenv("ICT_PROT_ENABLED", "1") not in ("0", "false", "False")
ICT_PROT_COOLDOWN_BARS = int(os.getenv("ICT_PROT_COOLDOWN_BARS", "4"))
```

(remaining five constants follow the same pattern with the defaults above)

- [ ] **Step 4: Add the same variables with comments to `.env.example`**

- [ ] **Step 5: Run test to verify it passes**

Run: `py -3.14 -m pytest tests/test_protections_config.py -v`
Expected: PASS

- [ ] **Step 6: Commit**

```bash
git add config.py .env.example tests/test_protections_config.py
git commit -m "feat(ict): add ICT_PROT_* config constants for alert feed protections"
```

---

### Task 2: ProtectionManager with the four rules (pure logic)

**Files:**
- Create: `services/ict/protections.py`
- Test: `tests/test_protections.py` (create)

**Interfaces:**
- Consumes:
  - `config` constants from Task 1.
  - `SQLiteStore.ideas_for_training(sources: Iterable[str] = ("live", "replay")) -> list[dict]` — returns idea dicts including `canonical_symbol`, `timeframe`, `outcome`, `result_r`, `resolved_at` (verified at `services/storage/sqlite_store.py:605-618`).
- Produces (consumed by Task 3 and Task 4):

```python
class ProtectionManager:
    TIMEFRAME_SECONDS: dict[str, int]  # M5..D1, used to convert bars -> seconds

    def __init__(self, store) -> None: ...
    def refresh(self) -> None:
        """Recompute all mute decisions from resolved ideas."""

    def is_muted(self, canonical_symbol: str, timeframe: str) -> bool:
        """True if alerts for this symbol+timeframe should be suppressed."""

    def status(self) -> dict:
        """{
          "global_mute": bool,
          "global_reason": str | None,
          "muted": [{"symbol": str, "timeframe": str, "rules": [str], "until": str}, ...]
        }"""
```

- [ ] **Step 1: Write the failing tests**

Four test cases, one per rule, all seeding `ict_ideas` via `store.upsert_ideas(...)` with `source="live"`, and asserting on `ProtectionManager(store).status()` / `is_muted(...)` after `refresh()`:

```python
# tests/test_protections.py  (names and assertions required)
def test_cooldown_mutes_symbol_after_loss()          # loss resolved now -> is_muted(sym, tf) True; another tf False
def test_no_history_symbol_is_allowed()              # empty store -> status()["muted"] == []
def test_stoploss_guard_mutes_after_n_stops()        # ICT_PROT_STOPLOSS_MAX_STOPS losses in window -> muted; n-1 -> not muted
def test_global_mute_clears_when_window_slides()     # N consecutive losses, oldest resolved_at moved outside window -> global_mute False
```

Use `outcome="loss"` with negative `result_r` for losers, `outcome="win"` for winners (reuse whatever outcome values existing tests in `tests/test_sqlite_store.py` write — match them exactly).

- [ ] **Step 2: Run tests to verify they fail**

Run: `py -3.14 -m pytest tests/test_protections.py -v`
Expected: FAIL with `ModuleNotFoundError: services.ict.protections`

- [ ] **Step 3: Implement `services/ict/protections.py`**

One class, four private rule methods, each returning mute decisions over the same shape:

```python
class ProtectionManager:
    def refresh(self) -> None:
        ideas = [i for i in self.store.ideas_for_training(sources=("live", "replay"))
                 if i.get("resolved_at")]
        ideas.sort(key=lambda i: i["resolved_at"])
        self._muted: dict[tuple[str, str], dict] = {}
        self._apply_cooldown(ideas)
        self._apply_stoploss_guard(ideas)
        self._apply_lowprofit_pairs(ideas)
        self._apply_max_drawdown(ideas)   # sets self._global_mute / self._global_reason
```

Rule semantics (freqtrade vocabulary):
- `_apply_cooldown`: for each `(symbol, tf)`, if the most recent resolved idea with negative `result_r` is younger than `ICT_PROT_COOLDOWN_BARS * TIMEFRAME_SECONDS[tf]`, mute until that age expires.
- `_apply_stoploss_guard`: if >= `ICT_PROT_STOPLOSS_MAX_STOPS` losing ideas within the last `ICT_PROT_STOPLOSS_WINDOW_BARS * tf_seconds`, mute the symbol.
- `_apply_lowprofit_pairs`: if >= `ICT_PROT_LOWPROFIT_MIN_IDEAS` resolved ideas and mean `result_r` < `ICT_PROT_LOWPROFIT_MIN_ER`, mute the symbol.
- `_apply_max_drawdown`: if the last `ICT_PROT_DRAWDOWN_MAX_CONSECUTIVE_LOSSES` resolved ideas (chronological by `resolved_at`) are all losses, set `global_mute=True` with reason string; clears automatically once any win enters the tail.

When `config.ICT_PROT_ENABLED` is false, `refresh()` clears state and everything is unmuted.

- [ ] **Step 4: Run tests to verify they pass**

Run: `py -3.14 -m pytest tests/test_protections.py tests/test_protections_config.py -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add services/ict/protections.py tests/test_protections.py
git commit -m "feat(ict): ProtectionManager with cooldown/stoploss/drawdown/lowprofit rules over ideas"
```

---

### Task 3: Wire the manager into the alert worker

**Files:**
- Modify: `services/ict/alert_worker.py` — in `refresh_universe` (line ~290) and at both alert-emission sites (`append_alert` calls at lines ~380 and ~836)
- Test: `tests/test_protections.py` (extend)

**Interfaces:**
- Consumes: `ProtectionManager.is_muted(canonical_symbol, timeframe) -> bool` and `.refresh()` from Task 2.
- Produces: suppressed alerts produce a `logger.debug("protection muted alert for %s %s (%s)", ...)` and no `append_alert` call; nothing else changes.

- [ ] **Step 1: Write the failing test**

```python
# tests/test_protections.py (add)
def test_worker_skips_muted_symbol(monkeypatch):
    # Seed a store whose last idea for "XAUUSD|M15" is a loss -> manager mutes it.
    # Patch the store's append_alert with a counter; run one worker scan cycle
    # (the same entry point existing worker tests use); assert append_alert
    # was NOT called for XAUUSD|M15 and WAS called for an unmuted symbol.
```

(Reuse the worker construction pattern from existing worker tests in `tests/`; if none exist, construct the worker the same way `api/main.py` does.)

- [ ] **Step 2: Run test to verify it fails**

Run: `py -3.14 -m pytest tests/test_protections.py::test_worker_skips_muted_symbol -v`
Expected: FAIL (alert is emitted despite mute)

- [ ] **Step 3: Implement the gate**

In `alert_worker.py`:
1. Instantiate `self.prot_mgr = ProtectionManager(self.store)` where the store is created.
2. Call `self.prot_mgr.refresh()` at the top of `refresh_universe`.
3. Guard both emission sites: `if self.prot_mgr.is_muted(canonical_symbol, timeframe): log + continue/skip`.

- [ ] **Step 4: Run the full test suite**

Run: `py -3.14 -m pytest -q`
Expected: all existing tests still PASS (protections must not change behavior when history has no losses)

- [ ] **Step 5: Commit**

```bash
git add services/ict/alert_worker.py tests/test_protections.py
git commit -m "feat(ict): suppress alerts for protected symbols in alert_worker"
```

---

### Task 4: Dashboard visibility endpoint

**Files:**
- Modify: `api/main.py` (near the other `/api/ict/*` routes, e.g. `/api/ict/track-record` at ~line 1157)
- Test: `tests/test_protections_api.py` (create)

**Interfaces:**
- Consumes: `ProtectionManager.status() -> dict` from Task 2.
- Produces: `GET /api/ict/protections` returning the `status()` dict verbatim (`200`), so the React dashboard can list muted symbols.

- [ ] **Step 1: Write the failing test**

```python
# tests/test_protections_api.py
def test_protections_endpoint_returns_status(client, seeded_store_with_loss):
    resp = client.get("/api/ict/protections")
    assert resp.status_code == 200
    body = resp.json()
    assert set(body) >= {"global_mute", "muted"}
```

(Follow the client fixture pattern used by existing API tests in `tests/`.)

- [ ] **Step 2: Run test to verify it fails**

Run: `py -3.14 -m pytest tests/test_protections_api.py -v`
Expected: FAIL with 404

- [ ] **Step 3: Implement the route**

Read-only: return the live manager's `status()`. If `api/main.py` has no access to the worker's manager, expose it via the same pattern the existing `/api/ict/*` routes use to reach shared services.

- [ ] **Step 4: Run test to verify it passes**

Run: `py -3.14 -m pytest tests/test_protections_api.py -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add api/main.py tests/test_protections_api.py
git commit -m "feat(api): GET /api/ict/protections exposes current alert mutes"
```

---

### Task 5: Full verification

- [ ] **Step 1: Run the entire suite**

Run: `py -3.14 -m pytest -q`
Expected: all PASS

- [ ] **Step 2: Manual smoke**

Run the dashboard (`run_dashboard.bat` / `start_services.bat`), confirm `/api/ict/protections` responds with `{"global_mute": false, "muted": []}` on a fresh store, and that alerts still flow.

- [ ] **Step 3: Commit any remaining fixes**

```bash
git commit -am "chore(ict): protections smoke fixes"
```
