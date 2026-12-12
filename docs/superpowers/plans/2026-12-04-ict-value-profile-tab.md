# Value Profile Tab UX Implementation Plan

> **Reconciliação (2026-12-10):** `integrated` em `7c518b8`. Os passos/checkboxes são transcrição histórica; os testes Node seguem como validação complementar no README e na fonte oficial.

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Move the Value Profile diagnostic out of Alerts ICT/SMC into a dedicated lazy tab, restore alert prominence and collapse secondary information by default.

**Architecture:** Add a focused page wrapper and session-only run persistence, reusing the existing controller and API unchanged. Keep chart integration through `vp_run_id`, with observation links navigating to the idea in `#ict/<idea_id>`.

**Tech Stack:** React 19, Vite 8, existing Panel/Badge/Table/SVG, Node test runner and the synthetic Chromium smoke script.

**Spec:** `docs/superpowers/specs/2026-12-04-ict-value-profile-tab-design.md`

## Global Constraints

- Presentation/navigation only: no calculation, runner, storage, HTTP contract, alert or Phase B/C changes.
- No new dependency and no second chart instance; preserve controller states, accessibility and current test fixtures.
- Alertas ICT/SMC opens with ideas, chart, measured results and feed; no Value Profile panel.
- The new tab shows primary controls/results first; secondary observations, metrics and history are collapsed by default.
- No git mutation without fresh explicit confirmation. Use the current official checkout and preserve all local changes.

## Review Focus

- Direct `#vp` navigation, lazy import failure recovery and tab state isolation.
- Opening an old observation must return to the correct idea with the same VP run selected.
- Partial/failed run states and observation-filter provenance must remain unchanged.
- Secondary content must not be forced open on small screens or during run updates.

---

### Task 1: Dedicated navigation and run continuity

**Files:**
- Create: `src/pages/ValueProfile.jsx`
- Create: `src/ict/vpRunSession.js`
- Modify: `src/main.jsx`
- Modify: `src/pages/IctAlerts.jsx`
- Test: `tests/ict_vp_navigation.test.mjs`
- Modify: `tests/ict_lazy_pages.test.mjs`

**Interfaces:**
- Produces lazy `#vp` page and `loadVpRunId()` / `saveVpRunId(runId)` using key `ict_vp_run_id` in `sessionStorage`.
- `ValueProfileDiagnostic` receives `onOpenIdea` through URL hash and `onRunChange=saveVpRunId`.

- [x] **Step 1: Write failing navigation tests**

Test that `#vp` has its own lazy page, Alerts ICT no longer renders `ValueProfileDiagnostic`, `loadVpRunId` is null-safe and round-trips the selected run, and observation navigation is `#ict/<encoded-id>`.

Run: `node --test tests/ict_vp_navigation.test.mjs tests/ict_lazy_pages.test.mjs`
Expected: FAIL because the page/session helper does not exist and the panel remains in ICT.

- [x] **Step 2: Implement the page and session persistence**

Create `ValueProfile.jsx` as a thin wrapper, register `ValueProfile` in `TABS` and lazy imports, and make observation links navigate to the idea. Initialize the chart run in `IctAlerts` from the session helper and update it through `setVpRunId`. Remove only the diagnostic panel from ICT.

- [x] **Step 3: Verify navigation and existing lazy tests**

Run the same Node command.
Expected: PASS, including the existing `TabErrorBoundary`/`Suspense` assertion.

---

### Task 2: Collapse secondary information by default

**Files:**
- Modify: `src/ict/ValueProfileDiagnostic.jsx`
- Modify: `src/styles.css`
- Modify: `scripts/verify_ict_browser.mjs`
- Test: `tests/ict_vp_navigation.test.mjs`

**Interfaces:**
- Keeps `progressView`, `cohortRows` and `DeltaChart` behavior unchanged; only presentation structure changes.

- [x] **Step 1: Add failing structure checks**

Verify that execution/progress/coverage/primary comparison/conclusion stay in the main flow, while observations, secondary diagnostics and previous runs/B/C are native `<details>` elements closed initially.

Run: `node --test tests/ict_vp_navigation.test.mjs`
Expected: FAIL because secondary sections are still fully expanded and history is not separated.

- [x] **Step 2: Reorganize the component without changing state**

Group observations/exclusions, secondary tables and previous runs/B/C under closed `<details>` with informative summaries. Keep execution/cohort selectors and primary comparison/conclusion visible. Preserve all existing ARIA labels and controller calls.

- [x] **Step 3: Run focused structure and controller regressions**

Run: `node --test tests/ict_vp_navigation.test.mjs tests/ict_vp_diagnostic.test.mjs tests/ict_ui_races.test.mjs`
Expected: PASS without changes to polling or provenance behavior.

---

### Task 3: Visual acceptance, documentation and full regression

**Files:**
- Modify: `scripts/verify_ict_browser.mjs`
- Modify: `README.md`
- Modify: `docs/ICT_VALUE_PROFILE_DIAGNOSTIC.md`

- [x] **Step 1: Extend the synthetic Chromium checks**

Add assertions that Alerts ICT has no diagnostic panel before ideas, direct `#vp` shows the diagnostic, secondary sections start closed and observation navigation preserves the run. Check 390 px and 1440 px without horizontal overflow.

- [x] **Step 2: Run full UI verification**

Run:

```text
node --test tests/ict_feed.test.mjs tests/ict_health_status.test.mjs tests/ict_lazy_pages.test.mjs tests/ict_ui_races.test.mjs tests/ict_vp_diagnostic.test.mjs tests/ict_vp_chart.test.mjs tests/ict_vp_navigation.test.mjs
npm run build
node scripts/verify_ict_browser.mjs
```

Expected: zero Node failures, successful build and `ok:true` with zero runtime exceptions.

- [x] **Step 3: Update navigation docs and review the diff**

Document the new `#vp` tab and collapsed sections. Run `git diff --check`; do not claim operational/statistical changes. No commit without fresh explicit authorization.

## Self-review

- Spec coverage: Task 1 restores ICT and adds the dedicated tab; Task 2 reduces visible information; Task 3 verifies navigation, responsive behavior and docs.
- Interfaces: `ict_vp_run_id`, `vp_run_id` and `#ict/<idea_id>` remain consistent across wrapper, panel and chart.
- No state/model/API change is introduced; the change is limited to navigation, presentation and persistence of the selected run in the browser session.
