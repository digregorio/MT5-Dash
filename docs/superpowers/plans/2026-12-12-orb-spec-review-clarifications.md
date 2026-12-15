# ORB Spec Review Clarifications Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Update the unapproved ORB design proposal with explicitly provisional defaults for the independent review's open methodological points, and record the revision in AEI-004.

**Architecture:** Documentation-only edit to the existing design spec and its required analysis ledger. Keep proposed defaults visibly pending human approval; do not create the separate G1–G3 implementation plan or run data/performance work.

**Tech Stack:** Markdown; Git diff checks only.

**Spec:** `docs/superpowers/specs/2026-12-12-orb-reversal-backtest-lab-design.md`

## Global Constraints

- Keep six assets separate; use `NAS100`, never `US100`.
- Treat source timestamps as declared UTC+0 and convert to `America/New_York`; distinguish declaration from independent evidence.
- Do not infer order flow from OHLC or tick volume.
- No MT5, provider, automation, order, P&L, or runtime activity in this document-only task.
- G1–G3 implementation and any paper-trading recommendation remain gated on human approval and the required later evidence.
- Preserve the existing unapproved status and prior AEI-004 conclusions; use an addendum rather than rewriting history.

## Review Focus

- Source-clock claims versus E0 replay fidelity: keep them separately reported and do not mistake missing anchors for proof of a wrong clock.
- Script/report inequality mismatch: preserve exact source artifacts and require reconciliation before claiming E0 equivalence.
- E0-strict/E15 event and censoring denominators: never treat missing-path outcomes as zero or failure.
- OR15 candidate gate: require both predeclared primary contrasts under the proposed rule; do not select a favorable contrast after results.
- Bootstrap determinism and residual blocks: specify the generator, seed derivation, block selection, and matching 2026 liquid-R interval method.

---

### Task 1: Revise the ORB design proposal

**Files:**
- Modify: `docs/superpowers/specs/2026-12-12-orb-reversal-backtest-lab-design.md`

**Interfaces:**
- Consumes: current G1 provenance contract, E0/E15 definitions, primary contrast family, bootstrap protocol, G5 gate, and the verified read-only E0 script/report.
- Produces: revised proposal text with each added methodological default explicitly labeled as proposed and subject to human approval.

- [x] Add a revision note and distinguish E0 replay fidelity from independently verified timestamp semantics; allow conditional research while keeping G5 blocked per asset until independent time evidence is available.
- [x] Make the proposed OR15 candidate rule explicit: both F1-OR15 primary contrasts must be favorable; keep PRE's single contrast mapped explicitly.
- [x] Define E0-strict as a supplementary same-trigger-bar opposite-boundary diagnostic with an `intrabar_order_unknown` state, preserving E0 outputs and denominators.
- [x] Define E15 range completeness, trigger/outcome denominators, and gap censoring so incomplete paths are separately counted and never imputed as failures.
- [x] Record the verified script/report inequality discrepancy (`<`/`>` in code versus `<=`/`>=` in report metadata) as a G1 reconciliation blocker; do not silently choose one as the canonical oracle.
- [x] Specify SHA-256-to-seed conversion, NumPy `PCG64DXSM`, residual-block weighting by included daily observations, and reuse of the same declared bootstrap protocol for the 2026 liquid-R interval.
- [x] Re-read changed sections and confirm G0 remains pending, no G1–G3 implementation plan is created, and no P&L/runtime authorization is introduced.

### Task 2: Record the spec revision in AEI-004

**Files:**
- Modify: `docs/ANALISES_ESTRATEGIAS_INDICADORES.md`

**Interfaces:**
- Consumes: the actual spec diff from Task 1.
- Produces: dated AEI-004 addendum and matching index summary, preserving previous review and study conclusions.

- [x] Add an addendum describing the provisional defaults, the new oracle/report discrepancy, the decision to keep final design approval pending, and the documentary-only validation limits.
- [x] Update the AEI index summary without changing the analysis to completed or implying any P&L evidence.
- [x] Verify references point to the current spec and that prior AEI-004 addenda remain intact.

### Task 3: Verify the documentation diff

**Files:**
- Verify: `docs/superpowers/specs/2026-12-12-orb-reversal-backtest-lab-design.md`
- Verify: `docs/ANALISES_ESTRATEGIAS_INDICADORES.md`

**Interfaces:**
- Consumes: completed Tasks 1–2.
- Produces: clean diff check and reviewed final status; no runtime or financial test results.

- [x] Run `git diff --check` and resolve any whitespace errors.
- [x] Review `git diff` and `git status --short`; confirm only the spec and AEI records changed beyond this document-only planning artifact.
- [x] Confirm no script, CSV, hash, oracle, test suite, P&L, MT5, provider, automation, or order was executed.

---

## Self-Review

- Scope is documentation-only and distinct from the blocked G1–G3 implementation plan.
- Each substantive review concern is assigned to the spec or AEI task that owns it.
- The code/report inequality conflict is recorded as unresolved pending reconciliation rather than silently resolved.
- Final human design approval remains unchecked; this plan does not confer it.

## Execution record — 2026-12-12

- Tasks 1–2: text edited and re-read; Task 3: `git diff --check` returned 0 with only an LF/CRLF warning. Untracked spec/plan separately checked using `git diff --no-index --check -- /dev/null <path>`: no whitespace diagnostics, only LF/CRLF warnings (exit 1 denotes the new-file difference). No product suite run.
- Pre-flight: Task 1 produces provisional rules consumed by Task 2; Task 3 checks both. No conflicting approval boundary found.
- Ruling: use this documentary checklist as the execution ledger; no production tests, commits or financial implementation — the approved scope is Markdown and Git checks only — this does not validate executable behavior.
- Ruling: self-review only, without delegation, honoring the operator's explicit inline/no-delegation choice — less independent assurance than a fresh reviewer.
- Review: preserved prior AEI addenda; added the adapter/DD clarifications from the same reviewed findings as proposed definitions, with G4 microedges explicitly deferred. No runtime contract changed.
- Review correction: E0-strict now censors a gap before the observed trigger; preserving E0's legacy directional label does not establish the first break in an unobserved path.
- Statistical limitation: length-weighted block selection is explicitly size-biased; uniform selection remains sensitivity only, not an interchangeable primary method. Statistical performance remains untested.
