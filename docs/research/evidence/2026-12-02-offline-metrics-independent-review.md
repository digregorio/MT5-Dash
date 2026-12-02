# Task 10 Independent Code Review

**Range:** `f7034bcb5c0da20e4829cda56fe7cd1835962b56` → `10120c821b7e1575556ad9efd9db6367620c08e9`

**Verdict: With fixes.** The core aggregation is sound, but the cost-integrity check can mark unsupported or inconsistent net results as fully covered.

This review was read-only. HEAD remained unchanged and the checkout remained clean. No full suites, network access, installation, MT5, training, or operational configuration were used.

## Strengths

- **Correct arithmetic and denominators.** Eligible closed trades alone form the performance sample; open and non-entered records do not dilute expectancy. Guarded probes reproduced `[2, -1, 0]` → expectancy `1/3`, PF/payoff `2`, total R `1`, and drawdown `1`. (`services/research/metrics.py:132–163`)
- **Incomplete observations block the full cohort.** Missing gross or net observations suppress the corresponding metrics rather than producing a selected-subset mean. Observed and closed counts remain visible. (`services/research/metrics.py:132–145`)
- **Temporal uncertainty is preserved.** Cross-year entry intervals remain `unknown`; inconsistent scalar/event combinations are rejected. Missing exits suppress drawdown, interval exits are labeled approximate, and tied exits use record IDs deterministically. (`services/research/metrics.py:45–66`, `102–129`)
- **Grouping avoids misleading independence claims.** Source, broker symbol, and timeframe remain separate before exploratory pooling. Pooled results explicitly disclaim independent-instrument counts and omit a portfolio curve. Nominal duplicate-record and reserved-path cases are rejected. (`services/research/metrics.py:240–274`)
- **Scope and preservation are disciplined.** The committed range changes only the two new Python files, additive manifest, and execution addendum. Contracts, engines, and runner are untouched. All **570 manifest hashes** matched current files; the preceding 568-source manifest was preserved byte-for-byte, with only the two new Python sources added.
- **Focused evidence is substantive but appropriately limited.** The preserved GREEN log reports **110 passed, 1 skipped**, including the 50 metric cases. The preserved second RED log reports 50 failures. I independently exercised the main arithmetic, grouping, time-uncertainty, duplication, and cost-boundary cases through guarded `-B` probes—not a full-suite rerun.

## Issues

### Critical — Must Fix

None found.

### Important — Should Fix

#### 1. Cost coverage can certify net observations without valid supporting evidence or consistent arithmetic

**Files:** `services/research/metrics.py:87–99`, consumed at `132–145` and `222–227`  
**Test gap:** `tests/research/test_metrics.py:113–134`

`_cost_reason()` checks finite values, nonnegative cost, and matching scenario/policy labels. However, it accepts:

- A `ResolvedCostRule` with empty rule ID, empty instrument identity, and no provenance.
- A finite `net_r` inconsistent with `gross_r - cost_r`.

Both cases receive `cost_coverage.complete=True` and contribute to net metrics. The immutable contracts and JSON round-trip do not reject these semantic inconsistencies.

**Reproduction:** Starting with the genuine existing cost fixture:

```python
good = apply_costs(
    trade(), profile(), instrument(),
    mode="net_scenarios", scenario="baseline",
)
# gross_r=2, cost_r=0.05, net_r=1.95

bad_net = replace(good, net_r=200.0)
blank_evidence = replace(
    good,
    resolved_rule=ResolvedCostRule(
        "", "baseline", "entry_locked", "", {}
    ),
)
```

After independently serializing/deserializing each record and calling `summarize`, observed results were:

| Input | Reported net expectancy | Complete cost coverage |
|---|---:|---|
| Genuine producer output | 1.95 | `True` |
| Inconsistent net | 200.0 | `True` |
| Blank supporting evidence | 1.95 | `True` |

**Why it matters:** Restored or partially populated records can silently publish unsupported positive net performance under a “complete” coverage indicator. This concerns descriptive result integrity, not future quality or holdout classification.

**Recommended fix:** Fail closed when essential cost provenance/identity is absent, and validate basic gross/cost/net consistency using an appropriate rounding tolerance. No cost-engine replay or cryptographic attestation is necessary. Assign explicit reasons and preserve the existing whole-cohort blocking behavior. Add mixed-cohort tests proving that one invalid observation blocks the entire group’s net metrics, including pooled diagnostics.

### Minor — Nice to Have

#### 1. Whitespace bypasses the reserved aggregate-path guard

**File:** `services/research/metrics.py:250–252`

The reserved-path comparison uses `trade.path.lower()` without trimming whitespace. Consequently, `" all "` and `" * "` are accepted.

**Reproduction:**

```python
padded = replace(good, trade=replace(good.trade, path=" all "))
report = summarize([padded], group_by=REQUIRED)
```

The resulting group retains `path=" all "` and is labeled `series_metrics`.

**Why it matters:** Incidental whitespace defeats the intended reserved-sentinel protection. Built-in adapters currently emit canonical path labels, so this is a boundary-hardening issue rather than a demonstrated built-in execution regression.

**Recommended fix:** Check `trade.path.strip().lower()` against the reserved values, without otherwise rewriting legitimate path identities. Add padded/case-varied sentinel tests.

## Recommendations

1. Address the cost-integrity finding with targeted validation and regression tests; existing contracts and runner need not change.
2. Consider retaining compact cost-rule/provenance references in `MetricsReport`. Genuine `apply_costs` provenance and financing assumptions currently disappear from the summary. This is an auditability improvement, not a requirement to implement the future reporting layer now.
3. Before integration, complete the parent’s planned guarded verification and compare named failures/collection errors against the inherited inventory. **110 focused passes are not project-green evidence**; the inherited general inventory remains **87 failures and 6 collection errors**, and the full suite has not yet been rerun for this range.

## Declined to Judge

The following considered behaviors are explicitly outside this verdict:

- **Reconstructing missing/failed jobs or propagating `QualityIndex`:** set aside under the ledger’s record-only ruling and stable `summarize(records, ...)` signature.
- **Inferring canonical symbols, asset classes, or sessions from aliases:** set aside under the explicit unknown-tags ruling; no frozen mapping is supplied.
- **Selecting primary instruments or implementing funded portfolio accounting:** not required here; exploratory pooling appropriately disclaims those capabilities.
- **Partitioning, purging, bootstrap intervals, minimum samples, campaign controls, and favorable/unfavorable classifications:** later authorized tasks, not Task 10 acceptance.
- **Final human-readable reports, complete cost-disclosure presentation, CLI, and artifact publication:** future reporting/integration work. The metadata suggestion above is nonblocking.
- **Re-acceptance of stages 7–9, engine parity, or historical fidelity of the inherited cost model:** unchanged producers/contracts were inspected only to assess Task 10 integration.
- **General validation of arbitrary inputs violating annotated field types, or pathological unbounded identifiers/timestamps:** not treated as a requirement for this focused aggregator. The important finding concerns representable, correctly typed cost records with inconsistent semantics.
- **Large-history performance guarantees and unrelated general-suite remediation:** no benchmark or full suite was launched, as instructed.
- **Push, merge, cleanup, and final evidence publication:** parent-session responsibilities; no authorization was inferred to perform them during this read-only review.
- **Real-market execution, MT5 acquisition, credentials, training, live behavior, or G2/G3 acceptance:** expressly excluded and not exercised.

## Assessment

**Ready to merge? With fixes.**

The aggregation, separation of experiments, uncertainty handling, and finite-JSON arithmetic are well implemented. Fix the cost-integrity boundary before relying on “complete” net coverage, then complete the planned verification; this review provides neither project-green status nor G2/G3 acceptance.
