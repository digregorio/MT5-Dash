# Single independent final review — 0f714ff..538dda9

Preserved from the completed reviewer response in the conversation. No second
review is authorized. Reviewer session: ses_dcadcbe95ffek4HfgX9VaFwFPL.

## Review outcome

**Four Important findings; no Critical or Minor findings. Changes are required for technical readiness.**

Scope: `0f714ffc116eff9c8a96d950e52b510565bb5fa0..538dda9`, including the authorized pure replay extraction and tasks 7B–9C. I reviewed the whole-batch diff against the binding briefs, architecture, and ledger rulings.

The review remained read-only in the checkout. Focused offline probes used memory or files outside it; no broad suites, network/MT5 operations, implementation changes, or additional reviewers were used. Final checks showed a clean working tree and index, with HEAD still at `538dda9cca28dff0e3485e75bb3e2cbeec833877`.

## Strengths

- The authorized extraction preserves the native replay algorithm while separating research imports from operational configuration/store defaults. I did not treat the superseded extraction blocker as an outstanding defect.
- ICT normalization preserves alternative paths, uncertain intrabar event intervals, native outcomes, and open trades after tracking expires. Same-input parity remains explicitly distinct from historical fidelity and operational parity.
- Costs use entry-locked regimes, decimal unit comparisons, instrument-authoritative units, and explicit unknown/gross-only results rather than manufacturing free net returns.
- Physical source identity is carried through jobs and records. The runner reuses loaded series across variants and replay results across cost scenarios, while retaining failed zero-record jobs in quality.
- JSON worker transport, importable factories, structured worker failures, and separate estimated/measured memory diagnostics are sound choices. The recorded rulings on process-local locations, additive source approval, public resources, main-module aliases, and intentional over-invalidation are reasonable.

## Critical findings

**None identified.**

## Important findings

### 1. Computed strategy-resource reads escape fingerprinting

**Location:** `services/research/fingerprints.py:72–77`, `services/research/fingerprints.py:158–161`

**Issue:** Resource discovery recognizes a narrow set of literal expressions, but silently ignores ordinary computed or named paths:

```python
RESOURCE = Path(__file__).with_name("weights.json")
def value():
    return RESOURCE.read_text()
```

Unlike an unmanifested imported module, a resource read has no loaded-module barrier afterward.

**Concrete effect:** An input that changes strategy behavior can change without changing the run/job fingerprint or invalidating a checkpoint. In a temporary approved-helper probe, changing the resource changed the helper’s output from `"one"` to `"two"`, but both captures had the same fingerprint, the resource was absent from `CodeFingerprint.resources`, and `verify_code()` accepted the original capture.

This violates task 9A’s requirement that unresolved strategy resources require declaration and hashing.

**Minimal recommended fix:** Provide an explicit resource-declaration path through capture and runner execution. Resolve supported path expressions, and require declaration for unresolved strategy-resource reads instead of silently treating them as absent. Distinguish these resources from legitimate runtime dataset/checkpoint I/O.

**Regression test:** Cover named paths, `Path(__file__).with_name(...)`, and joined paths. An undeclared strategy resource must block capture; once declared, changing it must change the fingerprint and invalidate verification/checkpoint reuse.

### 2. Captured disk hashes do not establish which source version is executing

**Location:** `services/research/fingerprints.py:162–168`, `services/research/fingerprints.py:193–198`  
**Execution boundary:** `services/research/runner.py:402–405`

**Issue:** The loaded-module barrier checks whether `__file__` belongs to the approved source set. Implementation verification also hashes the current file on disk. Neither establishes that the already-loaded module was compiled from those bytes.

**Concrete effect:** In a long-lived process, a source edit **before** the next capture produces a new fingerprint while execution can continue using the old imported implementation. A fresh spawned worker can then execute the new implementation under that same fingerprint.

A focused probe demonstrated this: an approved helper loaded with `VERSION=1` remained at version 1 after its source changed to version 2. Capture and verification passed. Reloading the helper produced version 2 without changing that captured fingerprint.

This undermines both checkpoint attribution and inline/spawn equivalence.

**Minimal recommended fix:** Bind executed modules to verifiable import-time source digests, rejecting stale or unverifiable implementations, or execute runs through a clean, controlled import boundary against an immutable verified snapshot. File-path membership and current disk hashes alone are insufficient.

**Regression test:** Import a helper, edit its source before capture, then compare execution with a fresh process. The stale process must be rejected or safely refreshed; different implementations must not execute successfully under the same fingerprint.

### 3. ICT coverage checks can accept an under-supplied replay without blocking quality

**Location:** `services/research/adapters/ict.py:143–148`, `services/research/adapters/ict.py:170–173`

**Issue:** Tail sufficiency is checked against `data_end_utc`, the closed-data watermark—not the extent of the supplied history. Coverage validation primarily checks whether each report contains its own observed bars, rather than whether it covers the dependency interval required by the replay.

A valid snapshot may end at `evaluation.end`, omit the tail, and still have a much later `closed_at_utc`.

**Concrete effect:** A real-replay, M15-only probe supplied **zero seconds of tail**, although its declared requirement was **792,000 seconds**. With a sufficiently late watermark, the adapter emitted no `insufficient_tail` issue. Its only issue was the independently missing M5 input.

For direct `AdapterInput` callers, a short M5 report has the same validation gap. Adding one M5 bar with a truthful, complete five-minute coverage report removed `missing_m5`, emitted no replacement coverage issue, and changed the native limit result from open to a closed `-1R`. The resulting quality collection was empty despite the missing required horizon.

The ordinary frozen runner generally gives M5 a broader requested interval, but that does not protect the public adapter interface, and the watermark/tail defect is reachable through a frozen dataset without a tail.

**Minimal recommended fix:** Validate supplied coverage against the required causal/context/evaluation/tail intervals, using the supplied bars, frozen calendar, and actual traded availability—not merely a later watermark. Validate supplied M5 across its dependent intervals and scope deficiencies to every affected path, including `limit` where native merging consumes M5. Preserve descriptive native results; no engine rewrite or fabricated liquidation is needed.

**Regression tests:**
- A complete snapshot ending at evaluation end, with a far-future watermark, must report insufficient tail.
- A complete M5 report for only a short subrange must not certify the whole M5 dependency.
- Supplied sparse M5 affecting native merging must retain appropriate blocking quality for dependent paths.
- Declared closures must remain distinguishable from missing traded observations.

### 4. Parallel execution turns an estimate into a stricter per-job budget

**Location:** `services/research/runner.py:342–343`  
**Contrasting checks:** `services/research/runner.py:150–156`, `services/research/runner.py:436`

**Issue:** Sequential jobs receive the full run budget. Parallel workers receive only their initial estimated reservation as their budget. If the post-load estimate grows beyond that reservation, the worker refuses the job even when the global budget has ample room—including when only one instrument is pending.

**Concrete effect:** Worker count alone can turn a fitting sequential job into an error. A focused sizing probe using 100,000 ordinary distinct bars and 16 variants measured:

- Initial reservation: **545,554,432 bytes**
- Post-load estimate: **at least 549,582,670 bytes**
- Run budget: **1,073,741,824 bytes**

The sequential check permits this case; the parallel worker’s check rejects it. Full `SeriesData` metadata only increases the measured lower bound. This finding is based on measured sizing plus the execution-path trace, not an additional multiprocessing suite run.

**Minimal recommended fix:** Apply a consistent per-job allowance and reservation policy. If post-load requirements grow, obtain/reschedule against available global headroom rather than unconditionally treating the initial estimate as the worker’s ceiling. Simply giving every concurrent worker the entire global budget would not preserve aggregate accounting.

**Regression test:** With one instrument, multiple variants, and a sufficient global budget, exercise a post-load estimate above the initial reservation and require equivalent successful semantics for one and two workers. Separately verify aggregate reservations remain within the cooperative budget.

## Minor findings

**None identified.**

## Recommendations

1. Close the two fingerprint identity gaps before relying on checkpoint reuse or cross-process reproducibility.
2. Correct ICT dependency-coverage validation without changing the preserved native lifecycle algorithm.
3. Align post-load memory admission across sequential and parallel execution.
4. Add the focused regressions above, then incorporate the independently running suite results. I did not rerun those suites or infer a project-wide green result from recorded task-level evidence.

## Declined to judge

- **Historical or operational ICT truth from same-input parity.** Native equality does not verify feed provenance, execution realism, or live/cache equivalence.
- **ICT outside the declared UTC/zero historical domain.** Nonzero, variable, or insufficiently evidenced historical clocks remain intentionally unsupported.
- **Inherited native replay/lifecycle choices.** Preserved algorithmic behavior is not an introduced defect merely because broader modeling choices could be debated.
- **7A, prior G1/DST work, and deferred minors.** These remain outside the requested implementation range.
- **Stages 10–14 and persistent artifact/checkpoint guarantees.** An abstract checkpoint interface does not establish corruption-resistant or atomic storage. I did not elevate a hypothetical malformed store response into an additional finding.
- **Hard RSS/OOM guarantees, campaigns, MT5, or live readiness.** The cooperative budget and detectable worker-failure handling do not promise survival if the OS kills the coordinator.
- **Retained descriptive records from a failed variant.** Where the failure remains blocking and scoped in quality, preserving those partial observations is not itself evidence of an incorrectly successful job.

## Assessment of technical readiness

**Not yet technically ready for whole-batch acceptance.** The extraction, normalization, costs, and runner structure provide a solid foundation, but the outstanding findings affect reproducibility, honest dependency quality, and worker-count behavior.

This is a technical review assessment—not merge permission, G2 approval, expanded historical ICT approval, or authorization for acquisition, campaigns, or live operations.
