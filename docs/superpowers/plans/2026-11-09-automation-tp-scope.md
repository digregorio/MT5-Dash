# Automation TP Scope + Redundant Toggle Cleanup — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: superpowers:executing-plans (inline). Checkbox steps.

**Goal:** (1) Aggregate TP/SL automation covers **only the first asset** of an operation; additional assets are ignored by automation and left for manual analysis. (2) Remove the redundant "Plano de proteção habilitado" toggle — activation happens on save.

**Architecture:** The primary scope is captured when the FIRST position appears (`saw_position` false → true): its tickets/symbols are frozen in the runtime scope. `AutomationWatch` filters the account sample to scope tickets before arming/TP-install/evaluation. The reconcile gate now requires `runtime.armed` (disarm is respected; disarm also removes the installed aggregate TP). UI: delete the plan-level toggle row; `plan.enabled` is set server-side on save (PUT /api/automation/plan with a non-empty plan ⇒ enabled=true; empty ⇒ false), validation no longer mentions the toggle.

**Tech Stack:** Python (automation_watch/control, mt5_service), React (AutomationConsole), pytest.

**Spec:** Operator decision (this conversation): multi-asset positions must NOT receive automated TP/SL — only the first asset; global value rules; disarmed must stop TP updates permanently until re-arm.

## Global Constraints
- Alerts/automation only — no new execution paths beyond existing close/SLTP commands.
- Disarm must ALWAYS remove the installed aggregate TP (no orphan server-side TP).
- Fail-safe: scope filter failure ⇒ treat sample as out-of-scope (no TP install).
- No schema migration; plan JSON keeps `enabled` for compatibility (set server-side).

## Review Focus
- **First-asset scoping:** a 2nd symbol appearing later never receives TP and never triggers global close of the operation… wait — global rules (equity seeker, stop) evaluate on the ACCOUNT; spec says "o importante é sempre o valor global". So: account-level rules keep using the FULL account sample; only the per-position TP installation is scoped to first-asset tickets. Test: 2nd symbol gets no TP; account profit in evaluate() still sums both.
- **Disarm stickiness:** after `arm(False)`, no cycle may reinstall the TP — even the auto-rearm path; disarm removes the TP once.
- **Toggle removal:** UI save flow without the toggle must arm on save exactly as today (worker does it in AUTOMATION_PLAN_REPLACE); a disabled plan save (empty plan) still possible via Desativar.
- **No regression:** existing tests in test_automation_control/lifecycle/resilience, test_server_side_tp keep passing (update where behavior intentionally changed).

---

### Task 1: Scope filter in AutomationWatch (worker)
**Files:** Modify `services/automation_control.py` (add scope capture), `services/automation_watch.py` (filter + gate), Test: `tests/test_automation_scope.py` (create).

**Interfaces:**
- Produces (AutomationControl):
```python
def scope_tickets(self) -> list[int]          # frozen at first position sighting
def _capture_scope(self, account) -> None     # called in evaluate() when saw_position flips false->true
```
- Produces (AutomationWatch): `_filtered_sample(sample)` — returns sample with `tickets`/`positions_count` restricted to scope (falls back to full sample if scope empty).

- [ ] **Step 1: Failing tests** — `test_scope_captures_first_asset_only` (arm with GOLD ticket → open US30 ticket → scope stays GOLD); `test_watch_installs_tp_only_for_scope_tickets` (FakeMT5 records tickets passed to install via positions_get); `test_disarmed_never_installs_tp` (arm(False) → cycle → install called 0 times, remove called once); `test_account_level_rules_use_full_account` (equity seeker sees total profit of both symbols).
- [ ] **Step 2: Run → RED.** Implement: capture scope in `evaluate()` at the `r.saw_position` flip; `AutomationWatch.cycle` computes filtered sample for reconcile; add `if not getattr(self.control.runtime, 'armed', False): return True` at the top of `_reconcile_server_side_protection`; `arm(False)` → best-effort `remove_aggregate_take_profit()` via a new optional callback `on_disarm`.
- [ ] **Step 3: Run → GREEN.** Commit `feat(automation): first-asset TP scope + disarm removes TP`.

### Task 2: MT5 install honors ticket scope
**Files:** Modify `services/mt5_service.py` (`install_aggregate_take_profit(target_profit, tickets=None)` — filter `positions` by ticket set when provided), Test: extend `tests/test_server_side_tp.py`.
- [ ] **Step 1:** Failing test `test_install_aggregate_tp_only_touches_scoped_tickets` (2 positions, tickets=[1] → only ticket 1 gets a TRADE_ACTION_SLTP request).
- [ ] **Step 2: RED → implement → GREEN.** Commit `feat(mt5): aggregate TP install accepts ticket scope`.

### Task 3: Remove the redundant plan toggle (UI + API contract)
**Files:** Modify `src/components/AutomationConsole.jsx` (delete the `ac-switch-label` block at line ~384; `savePlan` no longer branches on planEnabled for arming — the worker's AUTOMATION_PLAN_REPLACE already arms on save; `planEnabled` derived from persisted/draft as display-only), `services/automation_domain.py` (server-side: in `AutomationPlan.errors()`, drop the `plan.enabled && !configured` dependency in the API layer — actually keep: PUT handler sets `enabled=True` when any rule configured, `False` otherwise before validation), `api/main.py` (PUT /api/automation/plan normalizes `enabled`), Test: `tests/test_automation_plan_lifecycle.py` extend.
- [ ] **Step 1:** Failing test `test_plan_put_normalizes_enabled_from_rules` (PUT with rules but `enabled: false` → stored plan enabled=true; PUT with no rules → enabled=false).
- [ ] **Step 2: RED → implement → GREEN** (API normalization in `replace_automation_plan` before `_command`; UI removes the toggle + `update('enabled', …)` references; keep "Desativar proteções" button as the off-switch).
- [ ] **Step 3:** Commit `feat(ui): plan activation happens on save; remove redundant enabled toggle`.

### Task 4: Full verification
- [ ] `py -3.14 -m pytest -q` all pass; `npx vite build` OK.
- [ ] Update `docs/superpowers/plans/2026-11-08-dashboard-improvements-roadmap.md` with the TP-scope decision note.
- [ ] Commit fixups.
