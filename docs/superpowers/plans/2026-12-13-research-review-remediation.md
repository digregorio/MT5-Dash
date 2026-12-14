# Research Review Remediation Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Close the verified code-review findings on `fix/research-baseline-signature` before regenerating the unsigned research proposal and requesting human approval.

**Architecture:** Keep the existing fail-closed attestation design and make only local safety corrections. Normalize Windows extended-drive representations consistently at the repository-write guard, create manifests with exclusive no-replace semantics, tighten portable output names, and record documentation corrections additively.

**Tech Stack:** Python 3.14, `pathlib`, `threading`, pytest; Markdown governance records.

**Spec:** `docs/superpowers/plans/2026-12-12-consolidation-cleanup.md` (official tree, corrected v2.1), `docs/superpowers/specs/2026-12-13-consolidation-cleanup-design.md` (official tree), and the independent read-only review of `c4f1161..789779d` completed on 2026-12-13 (`ses_d8f83762bffeljkLmZKUJLEaUa`).

## Global Constraints

- Work only in `C:\Users\aland\.local\share\opencode\worktree\459cfb\integration-consolidate` on `fix/research-baseline-signature`; integration remains `integration/consolidate-features` and is not modified directly.
- Do not change production `capture_code`, its `sys.modules` scan, or fail-closed dependency semantics.
- Never overwrite or delete a signed manifest/approval. Corrections to historical records are dated addenda; missing bytes are reported as a limitation, not recreated or claimed verified.
- No push, merge, checkout, signature, `git add -A`, MT5/providers/automation/orders, or interference with the live stack. Local commits require the operator's existing authorization for this remediation; otherwise stop before committing.
- Do not edit tracked code while the already-running global gate for `789779d` is still executing. Its result is diagnostic for that HEAD only and never certifies a later HEAD.
- The final proposal must be generated on a clean committed HEAD, archived externally before any signature, and presented for explicit human approval of its exact SHA-256. Research/global/Node/build gates precede approval.
- This is attestation infrastructure, not a strategy/indicator analysis; no AEI entry is required unless the scope changes to strategy or indicator evaluation.

## Review Focus

- Extended Windows repository path plus an ordinary or extended target must not bypass the `data/research` write boundary; pinned by Task 1 regressions.
- Two concurrent generators targeting one output must yield exactly one success and one refusal; pinned by Task 2.
- ADS, trailing dot/space, reserved Windows names, and non-JSON output names must be rejected without writing; pinned by Task 2.
- Duplicate names across additive manifests must produce one current-byte hash, and loader output must equal generator output; pinned by Task 2.
- Documentation must distinguish the unavailable historical signed 633 bytes from the current unsigned 699 proposal and put gates before approval; pinned by Task 3 review and `git diff --check`.

---

### Task 0: Preserve the Running Gate Evidence

**Files:**
- Modify: `.superpowers/sdd/2026-12-12-consolidation-cleanup/progress.md`

- [x] **Step 1: Let the current global gate finish without polling or interruption**

Use the automatic background completion notification for shell `sh_270b150ab001IpdBh6e0iFf0qD`. Record its exact observed counts and log path `%TEMP%\global-gate-699b-bg.txt`; do not call it a gate for any later commit.

- [x] **Step 2: Record the independent review verdict and verified reproductions**

Record: no Critical findings; four Important and two Minor findings; Windows extended-repository reproduction accepted `services/research/runner.py` while the normal-repository control rejected it; stale existence-check reproduction overwrote TEMP-only historical bytes; the historical signed SHA `5e046bb367f802887c7a30d8103293aeafa51d0f3d9829eba073b6268767cabf` was not found in the known preserved JSON locations. Also record that the review's statement assigning Node/build evidence to `c4f1161` is incorrect: fresh runs on `789779d` produced Node 101/101 and build 459 modules, with clean tracked status.

### Task 1: Close the Extended-Repository Write-Guard Bypass

**Files:**
- Modify: `services/research/artifacts.py:48-70`
- Test: `tests/research/test_artifacts.py:183-239`

**Interfaces:**
- Consumes: existing `research_path(path)` and imported `_REPOSITORY`.
- Produces: one internal helper that removes only the extended drive prefix `\\?\C:` consistently; UNC remains unchanged.

- [x] **Step 1: Write the failing regression**

Add a Windows-only test that monkeypatches `artifacts._REPOSITORY` to `Path('\\\\?\\' + str(repository))`, rejects `repository/services/research/runner.py` with `ResearchError('unsafe_path')`, and accepts `repository/data/research/results`. Cover an extended resolved target as well as an ordinary target without weakening the existing UNC and hostile-component tests.

- [x] **Step 2: Run RED**

Run: `py -3.14 -m pytest -q -m "not live_provider" tests/research/test_artifacts.py -k "extended_repository"`
Expected: FAIL because the forbidden repository source path is returned instead of rejected.

- [x] **Step 3: Implement the minimal normalization fix**

Apply the same extended-drive normalization to the resolved target, `_REPOSITORY`, and `_REPOSITORY/'data/research'` before both `is_relative_to` checks. Do not resolve UNC differently or alter any other path validation.

- [x] **Step 4: Run GREEN and neighboring path tests**

Run: `py -3.14 -m pytest -q -m "not live_provider" tests/research/test_artifacts.py -k "research_path or extended_drive or extended_unc or atomic_rejects_protected_alias"`
Expected: all selected tests pass.

### Task 2: Make Manifest Publication No-Replace and Harden Output Names

**Files:**
- Modify: `scripts/build_research_baseline.py:146-168`
- Test: `tests/research/test_hash_basis.py:354-455`

**Interfaces:**
- Consumes: `write_manifest(repository=ROOT, output=None)` and `_resolve_output(root, output)` without changing their public signatures.
- Produces: exclusive destination creation with the same `RuntimeError(... refusing to overwrite)` contract; output remains a direct `.json` child of `docs/research/baselines`.

- [x] **Step 1: Write the failing concurrent-publication regression**

Use two threads and a `threading.Barrier` inside a monkeypatched `Path.exists` after both callers observe a missing target. Monkeypatch `build_manifest` to return a small deterministic proposal so no real repository or production code is touched. Assert exactly one success, one `RuntimeError` refusal, and one intact output. The old check-then-write implementation must produce two successes; exclusive creation must pass without relying on the barrier.

- [x] **Step 2: Write failing output-name and loader-parity regressions**

Parameterize rejection of `proposal.json:review`, `trailing.`, `trailing `, `CON.json`, and `proposal.txt`. Extend the additive-loader fixture with the same path in original/integration/consolidated manifests carrying different stale hashes and assert one entry hashed from current bytes. After generation in the closure test, assert `load_research_baseline(...).source_manifest == proposal["source_manifest"]`.

- [x] **Step 3: Run RED**

Run: `py -3.14 -m pytest -q -m "not live_provider" tests/research/test_hash_basis.py -k "concurrent or output_name or shared_loader or generator_declared_closure"`
Expected: concurrent overwrite and unsafe-name cases fail; any already-correct loader behavior is documented as passing coverage rather than forced RED.

- [x] **Step 4: Implement exclusive creation and portable-name validation**

Serialize before opening the destination. Open with exclusive mode `x` and translate `FileExistsError` to the existing refusal `RuntimeError`, removing reliance on the separate `exists()` check. Reject colon, trailing dot/space, reserved Windows stems, and suffix other than `.json`; retain the existing relative-path, no-`..`, and direct-baselines-parent checks.

- [x] **Step 5: Run GREEN and the complete hash-basis module**

Run: `py -3.14 -m pytest -q -m "not live_provider" tests/research/test_hash_basis.py`
Expected: all tests pass with no new skip.

### Task 3: Reconcile Historical Records and Commit the Remediation

**Files:**
- Modify: `docs/STATUS.md:40-46`
- Modify: `docs/forensics/2026-12-10-research-baseline-approval.md` (dated addendum; preserve prior record)
- Modify: `docs/forensics/2026-12-10-consolidation-hardening-verification.md` (dated addendum; preserve prior measurements)
- Modify: `.superpowers/sdd/2026-12-12-consolidation-cleanup/progress.md`

- [x] **Step 1: Add the documentation corrections**

State that the historical 633 approval remains invalidated, its signed bytes were not found in the known preserved locations, and the same legacy pathname now holds an unsigned 699 proposal rather than the approved artifact. Do not claim the historical bytes are preserved on disk. Reconcile the required order to: clean proposal → complete gates with 0F/0E → exact-SHA human approval → separate signature commit → separately authorized merge.

- [x] **Step 2: Run focused verification and whitespace checks**

Run the focused tests from Tasks 1–2, then `git diff --check`. Inspect the full diff to ensure previous conclusions and approval identity remain present and no unrelated file changed.

- [x] **Step 3: Commit only the reviewed files on the feature branch**

Use explicit `git add` paths; never `git add -A`. Suggested message: `fix(research): close review path and manifest publication races`. Record the resulting full SHA and clean tracked status. Do not push or merge.

### Task 4: Regenerate and Re-Gate the New Identity

**Files:**
- Ignored/generated: `docs/research/baselines/2026-12-10-integration-sources.json`
- External archive: a new timestamped `%TEMP%\mt5-dash-proposal*-presign-*` directory
- Modify: `.superpowers/sdd/2026-12-12-consolidation-cleanup/progress.md`

- [x] **Step 1: Preserve and regenerate the proposal**

Verify the existing external pre-sign archive matches the current ignored JSON, remove only that unsigned worktree JSON, and regenerate on the new clean HEAD. Record full SHA-256, byte size, commit, source count, delta counts, per-file EOL classification, and archive path. Smoke-test loader equality and hashes.

- [x] **Step 2: Run all required gates on the new HEAD**

Run, without excluding failures:
1. `py -3.14 -m pytest -q -ra -m "not live_provider" tests/research tests/test_research_dashboard.py tests/test_research_api.py`
2. `py -3.14 -m pytest -q -m "not live_provider"`
3. `node --test tests/*.test.mjs`
4. `npm run build`

Require observed 0 failed/0 errors for pytest, Node failure count zero, and build exit zero with a clean tracked tree afterward. Long pytest gates run in background without tool-timeout termination.

- [x] **Step 3: Stop before approval**

Present the new exact proposal SHA-256, counts, `hash_basis`, HEAD, gate logs/counts, review disposition, and archive path. Do not sign or merge until the operator explicitly approves that exact SHA; any later code change invalidates the proposal and requires regeneration and fresh gates.
