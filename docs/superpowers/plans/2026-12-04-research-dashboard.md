# Research Dashboard Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add a dedicated offline research page, API and isolated task integration.

**Architecture:** A stdlib-only service manages a bounded in-memory task list and
launches an attested child. A separate FastAPI router exposes the service. React
uses the catalog to submit allowlisted offline operations and display real output.

**Tech Stack:** Python 3.14, FastAPI/Pydantic, React 19, Vite, Node test runner.

**Spec:** `docs/superpowers/specs/2026-12-04-research-dashboard-design.md`

## Global Constraints

- No real acquisition/MT5/live operations, arbitrary commands, or autoapproval.
- Confine server-owned configs and data to RESEARCH_DASHBOARD_ROOT.
- API never imports research implementation; child installs early provenance.
- Preserve existing changes/evidence. No commit, merge or push.

## Review Focus

- Traversal, drive/UNC, ADS, symlinks/junctions/hardlinks fail before execution.
- Nested config outputs/references cannot escape the selected workspace.
- Partial/blocked/malformed output and timeout never become successful tasks.
- Duplicate submissions, full history and API outages remain recoverable.
- UI never labels preparation as authorization or technical success as edge.

### Task 1: Isolated task service and child

**Files:** create `services/research_dashboard.py`, `scripts/research_dashboard.py`,
`services/research/dashboard.py`, `tests/test_research_dashboard.py`.

**Interfaces:** `ResearchDashboard(root).catalog()`, `.submit(payload)`,
`.jobs()`, `.job(id)`; child accepts workspace and JSON payload, returns JSON.

- [x] Write tests for allowlist/confinement/catalog, bounded jobs, subprocess exit
  states/timeout/invalid output, nested config confinement and real offline child.
- [x] Run `py -3.14 -m pytest tests/test_research_dashboard.py -q`; observe RED.
- [x] Implement manager, bounded subprocess execution, bootstrap and child dispatch.
- [x] Run focused tests; confirm GREEN and offline guards.

### Task 2: FastAPI integration

**Files:** create `api/research.py`, `tests/test_research_api.py`; modify `api/main.py`.

**Interfaces:** GET catalog/jobs/job, POST jobs with strict operation/ID schema.

- [x] Write tests for routes, missing/extra inputs, unknown jobs, busy state and
  existing mutation auth; run focused tests and observe RED.
- [x] Add router and lazy singleton manager; reuse existing auth middleware.
- [x] Run API and manager tests; confirm GREEN.

### Task 3: Dedicated React page and documentation

**Files:** create `src/pages/Research.jsx`, `src/research.js`,
`src/research.test.js`, `src/research.css`; modify `src/main.jsx`,
`docs/research/README.md`.

**Interfaces:** operation metadata/payload helpers match strict API model.

- [x] Write failing Node tests for payload requirements and task-state labels.
- [x] Implement page with selects, polling, errors, receipt/result/report panels,
  offline notices and existing visual patterns; add lazy navigation.
- [x] Run `node --test src/research.test.js` and `npm run build`.
- [x] Document setup, allowed operations, path/auth limits, transient task history.

### Task 4: Review and verification

- [x] Review changes for scope/security and address findings with regression tests.
- [x] Run focused integration suites and full `tests/research`; preserve fresh logs.
- [x] Inspect `git diff --check`/status and record exact results and limitations.

## Execution record

Proceed inline after the user's request to follow the recommended integration.
No source changes from the previous provenance task are to be reverted.

Verification so far: backend **50 passed in 39.55s**; Node **7 passed**;
final Vite build **passed** (449 modules, 1.79s). Independent review's three
Important findings were reproduced and corrected via RED→GREEN regressions.
Real browser: synthetic offline G5 receipt succeeded with `not_granted`;
375px/812px layout checked without horizontal overflow, keyboard focus visible;
simulated network failure blocked submission and recovered without another job.
Temporary browser tab and only the smoke servers on 5187/8017 were closed;
existing user tabs/5173 console were not touched. Full research and project
reruns remain pending; exact evidence is retained in
`.superpowers/sdd/2026-12-04-research-dashboard/progress.md` and adjacent logs.

Follow-on repair verification: full research now **773 passed, 1 skipped in
2782.25s**, recorded in `.superpowers/sdd/2026-12-04-project-green/research-suite-green.log`.
The skip is the host's missing symlink privilege, confirmed with `-rs`.
Full-project acceptance remains pending its independent execution result.

Final additive acceptance: full project **2151 passed, 4 skipped in 3734.46s**.
No failures; skips are one host symlink limitation and three intentionally disabled
live-provider tests. Independent repair review found no issues. Both dashboard and
whole-project offline acceptance gates are complete. Worktree/logs preserved,
without commit/merge/push; live-provider behavior remains outside this acceptance.
