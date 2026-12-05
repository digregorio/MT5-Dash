# G5 Offline Preparation Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add an offline-only `g5-prepare` command that validates a strict G5 wrapper plus an existing acquisition configuration and emits a deterministic, redacted receipt that explicitly grants no authorization.

**Architecture:** A new `services.research.g5_preparation` module owns wrapper parsing, reused acquisition validation, lexical terminal/data path checks, reference/budget validation, and receipt construction. The existing CLI adds a lazy `g5-prepare --config` dispatch that serializes the result with `canonical_json`; documentation explains the boundary and records G4 acceptance additively.

**Tech Stack:** Python 3.14, `argparse`, `tomllib`, existing `services.research.configuration`, contracts and `pytest`.

**Spec:** `docs/superpowers/specs/2026-12-04-g5-offline-preparation-design.md`

## Global Constraints

- No MT5 SDK import, provider construction, terminal interaction or initialization, network access, history acquisition, live-order operation, or campaign execution.
- Do not put credentials, passwords, tokens, account identifiers, absolute terminal/data paths, or approval references in cleartext in the receipt, fixtures, logs, or committed evidence.
- Structural validation must not claim path existence, filesystem identity, provisioning, external approval authenticity, or runtime terminal identity.
- A successful receipt is `status="prepared"` and `authorization="not_granted"`; it does not authorize the existing `acquire` path.
- The wrapper references one existing `acquire.toml`; reuse `load_config(..., kind="acquire")` and `plan_chunks` rather than copying acquisition validation.
- Use only `native_input_parity` / `historical_verified` and `net_scenarios` / `gross_only`; enforce existing worker constraints and positive finite memory budgets without adding a new global ceiling.
- Terminal and data paths receive lexical checks only: absolute; no traversal, Win32 trailing-dot/space aliases, or ADS syntax; no overlap with each other or declared operational exclusions. Do not resolve or inspect target paths.
- Preserve existing CLI behavior, provenance/path sentinels, sealed evidence, historical results, and other worktrees. G4 acceptance documentation is additive.

## Review Focus

- `True`, zero, negative, NaN, or infinity supplied as a memory budget must be rejected (Task 1 test `test_g5_wrapper_rejects_invalid_memory_budget_and_workers`).
- Nonexistent but lexically safe terminal/data targets must pass structural checks, while traversal, ADS, Win32 trailing aliases, and path overlaps fail without resolving targets (Task 1 test `test_g5_paths_are_lexical_and_reject_unsafe_or_overlapping_targets`).
- Empty, duplicate, placeholder, malformed, or credential-shaped approval references/keys must fail without leaking values in errors (Task 1 test `test_g5_wrapper_rejects_invalid_or_credential_shaped_references`).
- Reordered wrapper keys must keep the receipt stable, while changing the referenced config bytes/path or a validated G5 field must change the fingerprint; no reference/path may appear in output (Task 2 test `test_g5_receipt_is_deterministic_redacted_and_bound_to_inputs`).
- CLI preparation must not import the SDK, make network connections, initialize a terminal, construct a provider, or write operational targets (Task 3 test `test_g5_prepare_subprocess_is_offline_and_has_no_operational_writes`).

---

## File Map

- Create `services/research/g5_preparation.py`: strict wrapper schema, offline validation, redacted receipt and fingerprint.
- Modify `services/research/cli.py`: add `g5-prepare --config` and lazy dispatch; leave other branches unchanged.
- Create `tests/research/test_g5_preparation.py`: unit tests for schema, validation, redaction, and fingerprint stability.
- Modify `tests/research/test_cli.py`: parser/help and subprocess safety coverage.
- Modify `docs/research/README.md`: document the command and explain that a prepared receipt is not authorization.
- Modify `docs/research/2026-12-03-historical-integration.md`: append a dated G4 acceptance note without rewriting capture-time statements or sealed evidence.

## Wrapper Interface

Use this strict schema-1 TOML interface; field names below are implementation choices within the approved design:

```toml
schema_version = 1
acquire_config = "relative/or/absolute/acquire.toml"
g4_acceptance_reference = "G4-ACCEPTANCE-REF"
human_approval_reference = "G5-REVIEW-REF"
clock_mode = "native_input_parity"
cost_mode = "gross_only"
split_id = "SPLIT-REF"
baseline_id = "BASELINE-REF"
memory_budget_mb = 512
workers = 1
# cost_profile_id is required with net_scenarios and omitted with gross_only.
```

The wrapper parser accepts exactly the fields above, plus `cost_profile_id` only for `net_scenarios`; TOML values must have exact types (booleans are not integers). Require nonempty stable identifiers for split/baseline/profile fields. Require positive finite numeric `memory_budget_mb` and workers in the existing run range `(1, 2)`. Use `^[A-Za-z0-9][A-Za-z0-9._:/-]{2,127}$` for all four approval-reference values; reject case-insensitive placeholder/example markers (`placeholder`, `example`, `tbd`, `change-me`, `not-approved`), credential-shaped values/keys, and duplicate references across wrapper and acquisition-terminal references. Scan wrapper and acquisition TOML for credential-shaped keys and value patterns; errors must not reproduce the value. Never resolve approval references externally. The acquire config continues to supply policy-exception/provisioning references, terminal/data paths, source, series, requested range, and descriptor calendar information.

For lexical path validation on this Windows target, normalize separators and dot segments with `ntpath` only; reject any explicit `..` component before normalization, trailing dot/space components, ADS colons outside the drive prefix, and non-absolute paths. Compare normalized case-folded component paths for overlap (equality or ancestor/descendant), without `resolve`, filesystem metadata calls, or symlink inspection. The acquisition config itself must exist to be read; this does not imply target terminal/data paths are checked for existence.

The receipt shape and pending-check values are exactly those in the design spec. `scope.source` is the validated identity object (`source_uid`, `broker_server`, `feed_label`); `scope.series` is an array of identity objects (`source_uid`, `broker_symbol`, `timeframe`); `scope.requested_range.start` and `.end` are integer UTC Unix epoch seconds. These come from the validated acquisition config; `clock_mode` and `cost_mode` come from the wrapper. Hash the referenced acquisition config bytes and the normalized absolute config-path representation. The preparation fingerprint binds canonical JSON of a sanitized projection of the wrapper plus those acquisition hashes; replace approval references by presence/validity data. Never include cleartext paths or references.

### Task 1: Strict G5 Wrapper and Offline Validation

**Files:**
- Create: `services/research/g5_preparation.py`
- Create: `tests/research/test_g5_preparation.py`
- Reuse: `services/research/configuration.py`, `services/research/acquisition.py`, `services/research/contracts.py`

**Interfaces:**
- Produces: private immutable `PreparationInputs` with fields `wrapper: dict[str, object]`, `acquire_path: Path`, `acquire_path_sha256: str`, `acquire_config_sha256: str`, and `acquire_data: dict[str, object]`; `_load_inputs(config_path: Path) -> PreparationInputs` raises sanitized `ResearchError` for malformed input.
- Consumes: `load_config(path, kind="acquire") -> Config` and `plan_chunks(spec) -> tuple[ChunkRequest, ...]`.
- Test helper: create the referenced acquisition TOML under `tmp_path`; use generated absolute test paths only, never committed absolute target paths.

- [x] **Step 1: Write failing wrapper-schema and reused-validation tests**

Add tests for:
- A complete wrapper with `schema_version=1`, a relative `acquire_config`, an existing strict acquisition TOML, approved clock/cost values, required approval/split/baseline references, positive memory budget, and `workers=1` produces validated `PreparationInputs` via `_load_inputs`.
- Unknown/missing wrapper fields, future schema versions, string/bool coercions, unsupported modes, invalid interval/config values, missing descriptors, and an invalid nested acquisition config are rejected through the existing error boundary.
- `gross_only` omits `cost_profile_id`; `net_scenarios` requires it.
- `test_g5_wrapper_rejects_invalid_memory_budget_and_workers`: positive finite numeric memory budget and existing worker constraints are enforced without adding a new memory ceiling; reject bool, zero, negative, NaN, and infinity.

- [x] **Step 2: Run focused tests and confirm they fail for the missing implementation**

Run: `py -3.14 -m pytest tests/research/test_g5_preparation.py -q`
Expected: FAIL because `services.research.g5_preparation._load_inputs` does not exist.

- [x] **Step 3: Implement strict wrapper parsing and acquisition reuse**

Implement `_load_inputs(config_path: Path) -> PreparationInputs` using `tomllib`, an explicit allowed-key set, exact type checks, wrapper-relative resolution of `acquire_config`, existing `load_config(..., kind="acquire")`, and `plan_chunks`. Do not import `providers.mt5` or its SDK. Keep receipt serialization in Task 2 and CLI wiring in Task 3.

- [x] **Step 4: Add failing lexical-path and reference tests**

Add `test_g5_paths_are_lexical_and_reject_unsafe_or_overlapping_targets` and `test_g5_wrapper_rejects_invalid_or_credential_shaped_references`. Check relative paths, traversal, ADS, trailing dot/space aliases, executable/data overlap, forbidden executable/data overlap, non-existing safe paths, empty/duplicate/example references, credential-like values/keys, and sanitized errors. Assert no target path existence check is required.

- [x] **Step 5: Implement lexical and reference validation**

Validate path strings using the lexical algorithm above; do not use `resolve()`, `stat()`, `is_file()`, `is_dir()`, symlink/junction inspection, or provider calls on target paths. Validate stable opaque reference syntax, reject placeholders/examples and credential-shaped inputs recursively, and do not include offending values in `ResearchError` messages.

- [x] **Step 6: Run focused core tests**

Run: `py -3.14 -m pytest tests/research/test_g5_preparation.py -q`
Expected: PASS.

- [x] **Step 7: Commit the independently tested validation unit**

```bash
git add services/research/g5_preparation.py tests/research/test_g5_preparation.py
git commit -m "feat: validate offline G5 preparation wrapper"
```

### Task 2: Deterministic Redacted Preparation Receipt

**Files:**
- Modify: `services/research/g5_preparation.py`
- Modify: `tests/research/test_g5_preparation.py`

**Interfaces:**
- Consumes: Task 1's `_load_inputs(config_path: Path) -> PreparationInputs` validation path.
- Produces: `prepare(config_path: Path) -> dict[str, JSONValue]` and the exact receipt contract from the design spec, including `status`, `authorization`, `preparation_fingerprint`, `acquire_config`, `scope`, `approvals`, `checks`, and `pending_checks`.

- [x] **Step 1: Write failing exact-receipt and fingerprint tests**

Add `test_g5_receipt_is_deterministic_redacted_and_bound_to_inputs`. Assert all approved public fields and pending checks, lowercase SHA-256 shapes, byte-identical JSON for identical inputs despite wrapper TOML key order, and absence of terminal/data paths and all cleartext approval references. Assert changing acquisition bytes/path or non-reference G5 metadata changes `preparation_fingerprint`; changing one valid opaque reference to another with the same presence/validity does not expose that reference in the receipt.

- [x] **Step 2: Run the receipt test to confirm it fails**

Run: `py -3.14 -m pytest tests/research/test_g5_preparation.py::test_g5_receipt_is_deterministic_redacted_and_bound_to_inputs -q`
Expected: FAIL because the complete receipt/fingerprint contract is not implemented.

- [x] **Step 3: Implement receipt and digest construction**

Build only the approved receipt fields. Use `canonical_json` and `fingerprint` from `services.research.contracts`; hash raw acquisition TOML bytes for `config_sha256`, and hash a normalized absolute config path for `path_sha256`. Bind a canonical sanitized projection of all validated wrapper values and acquisition hashes; replace references with booleans/validity rather than cleartext. Include no timestamps, randomness, filesystem-resolved identities, or path/reference values.

- [x] **Step 4: Run all focused preparation tests**

Run: `py -3.14 -m pytest tests/research/test_g5_preparation.py -q`
Expected: PASS.

- [x] **Step 5: Commit the receipt unit**

```bash
git add services/research/g5_preparation.py tests/research/test_g5_preparation.py
git commit -m "feat: emit redacted G5 preparation receipt"
```

### Task 3: CLI Integration, Offline Boundary Tests, and Documentation

**Files:**
- Modify: `services/research/cli.py`
- Modify: `tests/research/test_cli.py`
- Modify: `docs/research/README.md`
- Modify: `docs/research/2026-12-03-historical-integration.md`

**Interfaces:**
- Consumes: `prepare(config_path: Path) -> dict[str, JSONValue]` from `services.research.g5_preparation`.
- CLI: `python -m services.research g5-prepare --config <wrapper.toml>`; valid output is canonical JSON on stdout, sanitized errors remain stderr and code 2.

- [x] **Step 1: Write failing CLI parser/dispatch tests**

Update `test_help_lists_exact_commands_without_sdk_or_runtime_writes` to include `g5-prepare`. Add tests for `g5-prepare --help`, a valid wrapper producing exactly one JSON receipt, invalid input returning code 2 without leaking values, and unchanged existing `acquire --dry-run` behavior.

- [x] **Step 2: Run CLI tests and confirm they fail**

Run: `py -3.14 -m pytest tests/research/test_cli.py::test_help_lists_exact_commands_without_sdk_or_runtime_writes -q`
Expected: FAIL because the parser has no `g5-prepare` command.

- [x] **Step 3: Add lazy CLI wiring**

Add `g5-prepare` with required `--config`. In `_dispatch`, import `prepare` only in that command branch, call it, `_emit` the receipt, and return 0. Keep existing commands, provider construction boundary, and error-code handling unchanged.

- [x] **Step 4: Add subprocess side-effect tests**

Add `test_g5_prepare_subprocess_is_offline_and_has_no_operational_writes`. Use the existing SDK-import trap from `command()`, a temporary wrapper/acquisition config, and nonexistent operational target paths. Assert successful JSON output, no SDK/provider initialization, no socket connection (use an isolated subprocess audit hook or equivalent test guard), no campaign/acquisition side effects, and no operational target creation. Ensure cleartext paths/references are absent from stdout/stderr.

- [x] **Step 5: Run focused CLI and preparation tests**

Run: `py -3.14 -m pytest tests/research/test_g5_preparation.py tests/research/test_cli.py -q`
Expected: PASS.

- [x] **Step 6: Update user documentation and append G4 acceptance**

Document the `g5-prepare --config` invocation, wrapper field meanings, deterministic redacted output, lexical-only checks, pending runtime/authenticity checks, and explicit `authorization="not_granted"`. In `2026-12-03-historical-integration.md`, append a dated note that G4 was accepted, while explicitly stating that this does not authorize G5. Do not rewrite the earlier handoff wording or edit sealed evidence.

- [x] **Step 7: Commit CLI, tests, and additive documentation**

```bash
git add services/research/cli.py tests/research/test_cli.py docs/research/README.md docs/research/2026-12-03-historical-integration.md
git commit -m "feat: expose offline G5 preparation command"
```

### Task 4: Regression and Preservation Verification

**Files:**
- Test only: relevant research test suites and workspace/evidence inventories.

**Interfaces:**
- Consumes: Tasks 1–3 implementation and tests.
- Produces: fresh test outputs and a preservation record; no edits to historical receipts or other worktrees.

- [x] **Step 1: Run the focused G5 and neighboring suites**

Run: `py -3.14 -m pytest tests/research/test_g5_preparation.py tests/research/test_cli.py tests/research/test_import_boundary.py tests/research/test_mt5_provider.py tests/research/test_acquisition.py -q`
Expected: PASS; report exact counts and any skips.

Actual: 104 passed in 156.10s (0:02:36), including the final-review regressions.

- [x] **Step 2: Run the full research suite**

Run: `py -3.14 -m pytest tests/research -q`
Expected: report the actual result honestly; do not require historical counts to match and do not relabel pre-existing failures as caused by this change without evidence.

Actual after final-review fixes: 41 failed, 720 passed, 1 skipped, 3 errors in 585.03s. The failing cases report `unverifiable_implementation: services/__init__.py`; isolated reproduction and the root test bootstrap show `tests/conftest.py` imports `services.storage.sqlite_store` before research provenance instrumentation is installed. This work does not alter that bootstrap or provenance code.

Follow-up provenance-bootstrap correction (2026-12-04, separate from the G5
implementation): the first complete rerun recorded **6 failed, 765 passed,
1 skipped in 2205.01s**. All six failures were spawned scheduling cases; a
diagnostic confirmed missing child-process import evidence. An initial
active-caller attestation was rejected during review and removed after a failing
comment-only source-change regression. The current approach installs provenance
as an early pytest plugin and a stdlib-only process-pool initializer, without
attesting callers or reloading modules. Bootstrap/negative regressions: **9
passed**; full scheduling tests: **20 passed in 579.88s**. A new full research run
and the project-wide pytest command are in progress; no green integral result is
claimed yet. Detailed additive evidence is recorded under
`.superpowers/sdd/2026-12-04-provenance-bootstrap/`.

Completed follow-up results (additive, not a rewrite of capture-time evidence):
`research-suite-v2.log` finished **772 passed, 1 skipped in 3582.16s**;
`project-suite.log` finished **19 failed, 2081 passed, 4 skipped in 4229.85s**.
The full project is not green: 13 scheduling failures, five ICT AI failures and
one ICT performance failure are retained by exact node ID in that log. The later
dashboard integration is running fresh integral suites with stable Python
sources; its pending results are recorded separately under
`.superpowers/sdd/2026-12-04-research-dashboard/`. No historical evidence,
approval, baseline or sealed result was changed to obtain these results.

Final follow-up acceptance (2026-12-05, additive): the pending/failing runs above
are historical investigation records, not the current acceptance state. After
the synthetic dependency-closure and offline AI/date fixture repairs, full project
verification completed with **2151 passed, 4 skipped in 3734.46s** and full research
with **773 passed, 1 skipped in 2782.25s**. Skips are one host symlink-privilege
limitation and three intentionally disabled live-provider smoke tests. Independent
reviews found no remaining blocking issues. See
`docs/superpowers/plans/2026-12-04-project-green.md` for final acceptance and the
local `.superpowers/sdd/2026-12-04-project-green/` for detailed logs (not versioned).
Historical baselines, receipts and approval boundaries remain unchanged; offline
test success does not authorize acquisition or certify live-provider behavior.

- [x] **Step 3: Verify public receipt redaction and absence of operational effects**

Run the CLI subprocess tests again and inspect their output. Confirm receipt values contain no absolute terminal/data paths or approval references, `authorization` remains `not_granted`, and pending checks include filesystem/runtime identity and external approval authenticity.

- [x] **Step 4: Verify preservation and working-tree scope**

Run `git status --short` and inspect the final diff. Confirm no sealed evidence receipt/snapshot, provenance sentinel, operational data path, destination, or other-worktree registration was modified. Leave prior G4 evidence immutable.

- [x] **Step 5: Commit verification notes only if the project’s additive evidence workflow requires them**

Do not amend or replace old receipts. If a new verification record is needed, write a new dated additive artifact with exact commands/results and no credentials, cleartext approval references, or absolute terminal/data paths.

## Self-Review

- Spec coverage: wrapper parsing, strict acquisition reuse, modes, budgets, lexical paths, opaque refs, redacted deterministic receipt, pending checks, no SDK/network/terminal operation, additive G4 note, and preservation are assigned to Tasks 1–4.
- Interface consistency: Task 1 defines `_load_inputs(Path) -> PreparationInputs`; Task 2 defines `prepare(Path) -> dict[str, JSONValue]`; Task 3 consumes that public function. CLI uses the existing `--config` pattern and `_emit` canonical JSON.
- Review-focus cases are explicitly tested in their owning tasks.
- The plan does not implement or authorize real G5 execution and does not define future acquisition enforcement.
