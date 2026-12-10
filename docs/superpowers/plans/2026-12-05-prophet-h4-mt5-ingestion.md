# Pepperstone MT5 H4 — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Reconcile the acquired MT5 snapshot, prepare valid offline inputs where eligible, and deliver one audited result per asset.

**Architecture:** `mt5_import.py` builds an independent candidate calendar from source-backed server sessions, compares timestamps without modeling, and publishes the existing canonical contract only for eligible assets. The existing CLI freezes development, evaluates eligible holdouts once, and audits published results; unresolved assets get explicit status-only results.

**Tech Stack:** Python 3.14, standard library for ingestion, isolated Prophet environment for modeling.

**Spec:** [Ingestion design](../specs/2026-12-05-prophet-h4-mt5-ingestion-design.md) and [evaluation protocol](../specs/2026-12-05-prophet-h4-evaluation-protocol.md).

## Global Constraints

- Offline input conversion only; do not connect to MT5, inspect account data, or change the dashboard, orders, ICT, or operational runtime.
- XAUUSD and NAS100 are separate physical series, with no substitutes or aliases. Do not use observed bars to generate the calendar.
- UTC Monday cuts: 2025-11-17, 2026-05-18, 2026-08-10, 2026-11-30, all at 00:00; 26/12/16 weeks. Preserve all protocol minimums and the development-before-holdout gate.
- Preserve the original snapshot; contain private outputs under `data/research/prophet_h4/`. Historical availability is reconstructed at eligible slot close, not observed.

## Review Focus

- Legacy `+00:00` is a representation of MT5 server-clock fields, not an assertion of historical UTC (DST tests).
- A shortened last H4 bar can still be expected; a bar opening exactly at early close is not (calendar test).
- An unmatched observed open or missing archive month must never enter confirmation (preparation tests).
- Missing bars must stay missing, counted in the independent denominator (preparation test).
- Tampered input and repeat publication must not change the input or replace the output (integrity tests).

### Task 1 — Offline MT5 preparation

**Files:** `services/research/prophet_h4/mt5_import.py`, `services/research/prophet_h4/__main__.py`, `tests/research/prophet_h4/test_mt5_import.py`.

**Interfaces:** `pepperstone_utc(wall: datetime) -> datetime`; `calendar_slots(symbol: str, start: date, end: date, overrides: dict[str, str | None]) -> tuple[Slot, ...]`; `prepare_mt5(snapshot: Path, calendar: Path, output: Path, *, code_sha256: str, lock_sha256: str, protocol_sha256: str) -> dict`.

- [x] RED: test DST `2026-03-06 16:00 → 14:00Z`, `2026-03-09 16:00 → 13:00Z`, `2026-11-02 16:00 → 14:00Z`; Friday early close at 16:15 retains the 16:00 bucket but clips its close; 20:00 early close excludes the 20:00 bucket.
- [x] RED: assert registration rejects unsupported/unreviewed evidence per asset, retains missing slots, blocks unmatched bars, enforces wall-clock/identifier evidence and snapshot hashes, and refuses to overwrite. Verify `load_partition` reads the generated supported fixture and that the candidate remains distinct from confirmation.
- [x] GREEN: add `prepare-mt5 --snapshot DIR --calendar FILE --output DIR`, scoped to research imports. Require evidence per month and per-series attestations before canonical export, honor the UTC split containment rule, and write discrepancy details without reporting prices. Keep each asset's state independent.
- [x] Run the research suite, including the dedicated virtual environment smoke: 63 passed.
- [x] Independent review and regressions: preserve boundary adjacency, require explicit quote/clock/price-basis evidence, hash the exact bytes used, verify diagnostic metadata in `audit`, and prevent a second holdout attempt for the same registration.

### Task 2 — Evidence, gated execution, and audited report

**Files:** `docs/research/prophet-h4.md`, `docs/research/pepperstone-h4-calendar-2025-2026.json`, `docs/research/prophet-h4-pepperstone-report.md`; local imports and run artifacts.

**Interfaces:** calendar input uses `calendar_version`, `calendar_kind`, `regular_source`, `monthly_sources` (`YYYY-MM` to source URL), and per-asset `overrides` (server date to close time or `null`), `price_basis`, and `review_evidence`. A missing month or attestation is an explicit barrier, not a default approval.

- [x] Transcribe broker-published session/holiday evidence without inspecting holdout price values. Document discrepancies instead of changing slot rules to fit the data.
- [x] Run `prepare-mt5`, inspect timestamp-only coverage/exclusions, and run `develop`. Both assets insufficient; `evaluate` not called. Audit the status-only artifacts.
- [x] Publish a human-readable report with exact cuts, tuple identities, counts and exclusions, evidence and its limits, individual verdicts, audit outcome, and concrete evidence still needed if data are insufficient.
- [x] Verify snapshot hashes, artifact audit, `git diff --check`, and research tests. Retain artifacts; no merge or deployment.
- [ ] Full project suite green. Attempted; stopped on the unrelated ICT review test returning `not_configured`. No operational changes made to bypass it.
