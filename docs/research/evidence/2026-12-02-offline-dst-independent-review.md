# Final Task 6 Review

**Assessment: With fixes.** One **Important** coverage-validation issue should receive the authorized TDD fix pass before Task 6 is presented as complete. One **Minor** normalization issue can be deferred. No Critical issues found.

Reviewed range:

- **Base:** `238e5930a18a5b244a8a250c152304c44369aaf1`
- **HEAD:** `3b53f730cfd1eecf16b5b33505227dbf1bf674c9`
- **Branch:** `research/historical-offline-g1`
- Implementation delta: only `services/research/adapters/dst.py` and `tests/research/test_dst_adapter.py`.

## Strengths

- **Small, additive implementation.** The adapter delegates execution to the native engine once, passes all six resolved parameters explicitly, and does not modify or reproduce native execution policy. Implementation roots include both the adapter and native engine (`dst.py:61–68,115–118`).
- **Correct event precision.** Entries and flip exits use UTC bar close; stops retain inclusive whole-bar intervals without fabricated scalar execution times (`dst.py:143–157`). An independent real-engine probe confirmed a stop with `gross_r=-1`, the correct interval, and `exit_time_utc=None`.
- **Continuous state and separate eligibility.** Context, evaluation and tail are replayed together. Native outcome, normalized validity and sample membership remain separate; pre-window positions and new tail decisions are preserved rather than silently discarded (`dst.py:115–130,159–185`).
- **Warm-up boundary works, including the exact first eligible instant.** A real DEMA(200) fixture entering on the close of the 399th bar was eligible when that close equaled evaluation start. Moving evaluation start back one bar correctly produced `insufficient_context`.
- **Meaningful parity coverage.** The committed parity tests require nonempty native results and compare prices, stops and R—not merely counts (`test_dst_adapter.py:95–114`). Independent probes confirmed three closed trades plus one open trade for each of M5, M15, H1 and H4. The DEMA(200) fixture also produced a real closed trade.
- **Open trades and invalid risk are distinguished.** Open native zero-R placeholders become `gross_r=None`; zero/nonfinite risk and nonfinite closed results are excluded through normalized invalidity without overwriting `native_status` (`dst.py:169–185`).
- **Stable, physically scoped identity.** IDs bind source/instrument/timeframe, opportunity, variant and native path, not aliases. The independent prefix probe preserved entry fields and IDs while allowing an open outcome to become closed.
- **Safe import surface.** Static inspection and guarded subprocess probes found no operational configuration, MT5, storage, AI or backtest-runtime imports.

## Issues

### Critical

None found.

### Important

#### I1 — A “complete” report is trusted without checking that it covers the requested evaluation

**References:** `services/research/adapters/dst.py:77–81,124–130`; `tests/research/test_dst_adapter.py:304–315`.

**Problem:** The adapter checks the coverage report’s series key and status, but not its temporal relationship to evaluation or replayed history. A legitimate report that is complete for an **older interval** is accepted for a later, entirely unaudited evaluation window.

This does not require corrupt bars or a falsely marked report. Starting with the committed `_input()` fixture:

```python
data = _input()
end = data.series["M15"].coverage.requested.end
data = replace(
    data,
    evaluation=TimeRange(end + STEP, end + 10 * STEP),
    data_end_utc=end + 10 * STEP,
)
result = DSTAdapter().run(data, CONFIG)
```

**Observed in an independent probe:** `result.quality == ()`, with zero eligible trades, one carry-in and three outside records—even though coverage ends before evaluation starts.

A separate probe also showed that replayed evaluation bars can lie outside `coverage.requested` without producing a quality issue.

**Impact:** Missing requested history becomes indistinguishable from a legitimately covered no-entry window. A later quality consumer receives no blocking issue to prevent interpretation of the incomplete sample. This is an adapter-consumption defect, not a reopening of the upstream coverage implementation.

**Fix:** Validate that coverage evidence spans the requested evaluation and the context/tail actually consumed, with compatible closed-bar watermark evidence. Reject structurally inconsistent input or emit scoped, job-wide blocking quality for unaudited dependencies. Do not manufacture completeness from bar presence, absence, or a later `data_end_utc`.

Add regression cases for:

1. Valid complete coverage ending before evaluation.
2. Consumed context or tail outside the audited interval.
3. Consumed bars beyond the report’s closure evidence.

The existing coverage test only changes `status` on an otherwise unchanged input; it cannot detect this failure.

### Minor

#### M1 — Uncomputed killzone is normalized as `"none"` rather than `"unknown"`

**References:** `services/research/adapters/dst.py:186`; `services/dema_supertrend_indicators.py:144–145`; design specification §9, line 164.

**Problem:** The native replay never computes these tags and supplies its default `killzone="none"`. The adapter copies that sentinel directly into normalized tags.

**Observed:** Every probed record contained:

```python
{"session": "unknown", "killzone": "none"}
```

**Impact:** Downstream grouping can interpret an uncomputed tag as an affirmative “outside all killzones” classification. The specification requires unavailable tags to remain `unknown`.

**Fix:** Normalize the native uncomputed sentinel to `unknown`, without computing new classifications or changing the native engine. Preserve the raw sentinel separately only if diagnostically useful.

This does not affect current entries, exits or R and can be deferred.

## Recommendations

1. Use the single authorized TDD fix pass for **I1**, preserving replay continuity, native results and scoped quality semantics.
2. Retain the current real parity tests. Consider strengthening the warm-up regression with the exact first-ready-bar fixture: the existing 399-bar test only asserts that some later records exist (`test_dst_adapter.py:226–229`). The implementation passed this stronger independent probe.
3. Keep reported verification claims scoped. This review did not rerun or certify the general suite and does not establish operational parity or historical execution fidelity.

## Verification Performed

**Read-only inspection:**

- Review package and both new implementation/test files.
- Task 6 plan and brief, specification §§5, 8 and 9.
- Continuation authorization, pre-flight, evidence and applicable ledger rulings.
- Native engine and named native regression files.
- Consumed contracts, validation and dataset-loading behavior.

**Commands/probes actually run:**

- Read-only Git status, branch, SHA and range-stat commands.
- Targeted filesystem reads/searches.
- Two successful `py -3.14 -B -c ...` offline probes with guards against operational imports:
  - Real native parity across all four timeframes; coverage-range failures; explicit partial/unknown/error propagation; default DEMA(200) result; unavailable tags.
  - Exact 399-bar eligibility, 398-bar rejection, real stop interval/R, inclusive carry-in boundary, prefix identity/entry stability and canonical serialization.
- One earlier Python invocation failed at parsing because of PowerShell quoting; it executed no Python imports or strategy code.
- Final Git checks confirmed HEAD unchanged and no working-tree differences in the adapter, its tests, or the named native files.

**Not run:** pytest, any full suite, network/download/install commands, real SDK/MT5 calls, or operational-store calls.

I made no writes. Final status also showed a newly untracked `docs/research/2026-12-02-historical-offline-dst.md` alongside the pre-existing plan modification; I did not create, modify or review that concurrent handoff artifact.

## Declined to Judge

- **Review Focus 1 — revision reversion, ingestion interruption and snapshot preservation:** inherited Task 2 behavior, unchanged by this delta; no G1 recertification.
- **Review Focus 2 — terminal aliases, junctions, shared data directories and approvals:** inherited Task 3 behavior; no terminal interaction was performed.
- **Review Focus 3 — provider-level empty/closed-market/transport distinctions:** inherited Task 4 behavior. Adapter consumption of coverage was reviewed and produced I1.
- **Review Focus 4 — ICT offset transitions and three clock claims:** future Task 7A, not delivered or authorized here.
- **Review Focus 5 — development/holdout purging and selection isolation:** future Task 11A. This review checked adapter continuity, event precision and sample labels, not a nonexistent partitioner or selector.
- **Native execution-model quirks and operational/historical fill fidelity:** the native engine is read-only and parity is explicitly against identical inputs; no engine redesign or live-fidelity certification is implied.
- **Costs, runner, evaluation, campaigns and real acquisition:** outside this Task 6 authorization.
- **Inherited general-suite failures and previously deferred G1 M1:** not reopened. Executor-owned suite evidence remains separate from this review.

## Assessment for the Next Human Checkpoint

**With fixes:** the adapter substantially meets Task 6’s parity, continuity, initialization, identity and event-precision requirements. **I1 should be resolved before presenting Task 6 as complete; the Minor tag issue may remain explicitly deferred.**

This assessment is **not authorization to merge, push, connect to MT5, acquire real data, start ICT work, or cross a later gate**.
