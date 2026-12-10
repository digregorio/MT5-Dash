## Review outcome

**Two Important findings; no Critical or Minor findings identified. The delivery is not ready to present as ready for G3 acceptance until these defects are corrected and verified.**

Reviewed Tasks 11A–11C in the specified isolated worktree, BASE `023168c2091d3502b27d4c8eb34f6ec17e8a8efc` → HEAD `3d14a1ac79417deaa651dc4b96fad54d6b7c8137`. This review was read-only.

### Strengths

- **Identity and causal partitioning are explicit.** Scenario observations have separate identities, conflicting native copies are rejected before cohort filtering, and uncertain event times are not replaced by convenient scalar timestamps.
- **Bootstrap dependence is preserved.** The implementation retains empty and partial UTC weeks and reuses one locally seeded resampling matrix across series and scenarios.
- **Quality is joined independently of surviving trades.** Expected-job inventory retains zero-trade members and considers all matched job dependencies. Temporal intervals and bare evidence flags do not silently certify independence.
- **Cohort boundaries are respected.** Filters do not shrink expected inventory, primary-series selection is explicit, and cohort intervals are reaggregated rather than averaged from individual-series confidence limits.
- **The change remains additive.** The manifest contains 576 sources, preserves all 570 inherited hashes, and adds exactly the six declared Python files. All 576 current file hashes matched the manifest. Inherited contracts, costs, metrics, runner and engines were not modified.

### Issues

#### Critical — None identified

#### Important

**1. Intermediate weekly rounding can reverse the pooled expectancy and automatic classification.**

**Locations:** `services/research/evaluation.py:196–204`, `:214–219`, `:550–562`.

`_make_leaf` accumulates exact weekly totals but converts each series total to `float` before `_pool_leaves` combines series. Reconstructing a `Fraction` from those rounded values cannot recover the discarded residual.

**Confirmed trigger:** Use 20 identical weeks, five eligible baseline trades per week, matching stress copies, coherent zero costs, healthy jobs and three explicitly declared primary series:

| Series | Net R values in each week |
|---|---|
| A | `[-1e16, -1.0, 0.0]` |
| B | `[1e16]` |
| C | `[0.5]` |

The exact pooled weekly total is `-0.5`, giving expectancy `-0.1`. Series A’s weekly total rounds to `-1e16`; pooling then produces `+0.5`.

The guarded end-to-end probe returned:

```text
Exact expectancy:       -0.1
Reported expectancy:    +0.1
Baseline interval:      [+0.1, +0.1]
Stress interval:        [+0.1, +0.1]
Classification:         favorable_conditional
Reasons:                []
```

Mirroring the signs also reproduced the opposite error: exact expectancy `+0.1`, reported interval `[-0.1, -0.1]`, and classification `unfavorable`, again without reasons.

**Impact:** Accepted finite, cost-coherent observations can produce the opposite research conclusion. Strict JSON and overflow guards do not detect this finite cancellation error.

**Recommendation:** Preserve sufficient exact accumulation information through cohort aggregation and sampled ratios, or fail closed when intermediate precision loss can invalidate the result. Merely applying another accurate summation method to already-rounded leaf totals will not recover the lost residual. Add mirrored, unmocked end-to-end regressions covering both incorrect classifications.

---

**2. A blocking issue on an impossible job path can make an unexplained partial job appear sufficiently explained.**

**Locations:** `services/research/evaluation.py:452–454`, `:488–489`, `:517–527`.

Quality validation checks job references and series dependencies, but not whether an issue’s explicit path belongs to the referenced job. `_issue_for_job` ignores paths entirely. Consequently, any matching blocking job issue can suppress `unexplained_partial_job`, even when its path is absent from the job’s advertised paths and the issue is subsequently excluded from the cohort.

**Confirmed trigger:**

```python
QualityIndex(
    (job('a', status='partial', paths=('main',)),),
    (
        QualityIssue(
            'adapter_failure', 'blocking', {},
            QualityScope(job_id='a', path='nonexistent'),
        ),
    ),
)
```

With the otherwise healthy default paired sample and `main` cohort:

```text
quality_for_cohort:      ()
Expected job status:    partial
Classification:         favorable_conditional
Reasons:                []
```

**Impact:** An unrelated, contradictory path declaration bypasses the conservative partial-job safeguard. The result presents an automatic conclusion despite lacking a valid explanation for the expected job’s incomplete status.

**Recommendation:** Do not allow impossible path scopes to explain a partial job. Either reject the contradictory reference as `invalid_quality_index` or retain `unexplained_partial_job`. Preserve the intended independence case in `tests/research/test_quality_scopes.py:60–67`, where the defect belongs to another genuinely advertised path/variant.

#### Minor — None identified

### Recommendations

1. Address both Important findings in the planned material TDD correction pass.
2. Add regressions asserting the reported numerical values **and** final classifications/reasons—not only serialization or helper behavior.
3. Perform the executor’s required final-source verification, manifest refresh and evidence preservation after corrections. This review does not substitute for that verification.

### Verification and limitations

- Focused behavior probes used `py -3.14 -B` with the inherited guarded launcher’s sentinels and reproduced both findings.
- I did **not** rerun the expensive complete suites. The supplied `275 passed, 1 skipped` results remain executor evidence, not independently reproduced review results.
- Final HEAD matched the requested revision. `git diff --check` reported no whitespace errors, and final `git status --short` was empty.
- No files, evidence, Git state or worktrees were modified; no agents were dispatched.

### Declined to judge

- **Reacceptance or redesign of unchanged contracts, costs, metrics, runner and native engines:** these remain interaction authorities; their interaction with the new evaluator was reviewed.
- **Independent authentication of historical provenance or reconstruction of native event chronology:** the evaluator consumes inherited contracts and the existing I1 integrity helper; this review does not reopen their accepted scope.
- **The four deferred Task 10 minors and unrelated legacy/project-suite failures:** expressly outside this delivery.
- **A holdout-only interpretation of annual descriptive output:** the approved plan explicitly specifies the unchanged `summarize(rows)` over selected partitions.
- **Independent verification of caller-frozen canonical labels, cross-feed aliases or actual preregistration:** these are explicit trust/selection limitations, not authenticated by 11A–11C.
- **Unbounded campaign-scale resource usage and performance benchmarking:** campaign execution and benchmarking are outside the authorized batch.
- **Real historical profitability, statistical power, execution realism and funded-portfolio performance:** synthetic evaluator correctness cannot establish these claims.
- **Real MT5/acquisition behavior, expanded historical-offset support and operational parity:** no acquisition was authorized; the G2 diagnostic/restricted-domain limitations remain in force.
- **Campaign registry, artifact/CLI delivery, Tasks 12–14, deployment and live authorization:** not authorized by this review or by G3 preparation.

### Assessment

**Ready for G3 human acceptance: No—not yet.**

The core design largely follows the approved plan, but two confirmed defects can produce unjustified automatic research conclusions. Correct and verify them before presenting the delivery as ready; G3 acceptance remains an explicit human decision, not an automatic approval or merge authorization.
