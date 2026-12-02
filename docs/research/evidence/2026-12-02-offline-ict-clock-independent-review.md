# Task 7A Review

**Assessment: With fixes — two Important issues.** The restricted clock design is substantially implemented, but interval validation can approve timestamps the bridge cannot represent, and missing metadata can escape the promised refusal/error contract.

**Reviewed range:** `d783bd5afcf740a78c3ed4b2daef3033775d4277` → `cd823dec9cb3ed8135524fd582861ee524de2a2d`.

The product diff contains only `services/research/clock.py` and `tests/research/test_clock.py`. I read the approved specification, plan, reviewer template, and every ledger `Ruling:` line. This was one read-only review; no suites were rerun or files modified.

## Strengths

- **Clear separation of claims.** Assessments consistently retain `native_parity='not_tested'` and `operational_parity='not_claimed'`. Native-mode acceptance remains historically `unverified`, with job-wide approximation evidence. (`services/research/clock.py:85–108`)
- **The bridge preserves UTC identity.** Conversion uses epoch arithmetic rather than host-local timestamp APIs, and broker offsets never shift the bridge itself. (`services/research/clock.py:115–139`)
- **Schedule handling is conservative.** Missing coverage, gaps, overlaps, duplicate periods, and noninteger offsets are refused. Adjacent periods use half-open boundaries, and lookup does not require a preceding `validate()` call. (`services/research/clock.py:61–83`, `110–113`)
- **Independent temporal expectations.** Killzone expectations use individual UTC instants and `ZoneInfo`; calendar expectations group dates/weeks independently of the native helpers. Missing New York timezone resources fail fixture setup rather than skipping or falling back. (`tests/research/test_clock.py:44–75`, `253–299`)
- **Useful transition coverage.** Both requested March and October windows exercise all 384 M15 instants, round trips, ordering, uniqueness, and offset-switch boundaries. (`tests/research/test_clock.py:192–212`)

### Evidence inspected

The saved logs and JUnit XML agree:

| Recorded run | Result |
|---|---|
| Focused clock tests | 67 passed; no failures/errors/skips |
| Research suite | 260 passed; no failures/errors; one inherited Windows symlink skip |

Both XML files identify `America/New_York`, Python `3.14.10`, tzdata `2026.6`, and resource SHA-256 `d7f2206b3a45989fc9ad63d558922532fa7352280d5f87176bf1db79cb1d1fa9`.

These are **recorded focused/research results**, not a fresh general-suite result. General verification for 7A remains open; the inherited general suite is known red.

## Issues

### Critical — None found

### Important

#### 7A-I01 — Interval validation can approve an unusable bridge domain

**Location:** `services/research/clock.py:51–52`, `85–87`  
**Related test gap:** `tests/research/test_clock.py:178–184`

`_reason()` checks declarations and schedule coverage but never checks whether the consumed interval is representable by the UTC-naive `datetime` bridge. Consequently, `validate()` can return historical fidelity `pass` for a fully covered interval that cannot be converted.

A small, read-only diagnostic reproduced:

```text
interval = [1790000000000, 1790000000002)
validate(...).historical_fidelity -> 'pass'
to_engine(1790000000000)          -> ResearchError('invalid_utc_second', ...)
```

The same contradiction occurs when an interval crosses the upper datetime boundary, such as `[253402300799, 253402300801)`. The existing overflow test checks conversion rejection but not the preceding assessment.

**Effect:** A caller following the documented whole-interval validation workflow can receive a positive domain assessment and then fail while consuming that same interval. Milliseconds accidentally supplied as seconds are a plausible trigger; overflow confined to context or tail is another.

**Suggested fix:** Include bridge representability in interval validation. Check `start` and `end - 1`, preserving the half-open contract: an exclusive end one second beyond the largest representable instant is valid when every included second is representable. Return an unsupported assessment with an explicit reason for invalid intervals. Add lower-bound, upper-bound, boundary-crossing, and milliseconds-as-seconds cases in both modes.

#### 7A-I02 — Missing resource/calendar metadata raises `AttributeError` instead of a controlled refusal

**Location:** `services/research/clock.py:55–58`

The resource identifier and calendar timezone are used with `.strip()` without checking that they are strings.

This is reachable through the existing deserialization path: `from_dict()` accepts JSON `null` for these fields. Diagnostics using deserialized profiles reproduced:

```text
tzdata_fingerprint = None -> AttributeError
calendar.timezone = None -> AttributeError
```

For either case, **all four public operations**—`validate`, `to_engine`, `from_engine`, and `offset_for_engine`—raise the raw exception.

**Effect:** An incomplete persisted configuration does not produce the specified unsupported assessment or `ResearchError('unsupported_clock', ...)`. Instead, it escapes the research error boundary, preventing callers from recording and handling the intended clock refusal.

**Suggested fix:** Guard these metadata values with explicit string/nonblank checks before calling `.strip()`. Keep the correction within the policy; changing inherited contracts is unnecessary. Add deserialized-null and nonstring cases for both modes, asserting unsupported assessments and controlled conversion errors.

### Minor — None reported

## Deliberate Review-Focus Assessment

1. **Incomplete, overlapping, or evaluation-only schedule coverage — Satisfied for representable intervals.** Prefix, suffix, internal-gap, duplicate, and overlap cases are tested; the coverage cursor spans the supplied whole interval. **7A-I01** is an additional interval-domain gap.
2. **Conversions without prior `validate()` — Substantially satisfied.** Every conversion reaches point-domain validation, and lookup cannot invent an offset outside coverage. **7A-I02** leaves malformed metadata outside the controlled refusal path.
3. **Strict types, aware/subsecond datetimes, negative epochs, host independence — Substantially satisfied.** Bool/float/string seconds and aware/subsecond engine datetimes are rejected. Covered negative seconds preserve valid pre-1970 UTC; uncovered negatives are refused. Negative Unix seconds are not inherently invalid under the existing contracts. **7A-I01** concerns representability beyond valid datetime bounds.
4. **24/7 offset transitions — Satisfied at the 7A bridge level.** Both transition windows preserve distinct, ordered UTC instants and correct switch boundaries. This does not establish replay-state continuity.
5. **Unavailable New York resource and independent oracle — Satisfied by implementation inspection and recorded evidence.** Resource absence blocks fixture setup; expected values are independently calculated; resource identity is recorded. I did not remove timezone resources or rerun the environment-failure path.

## Recommendations

- Resolve **7A-I01** and **7A-I02** with targeted regression tests and the smallest policy-local changes.
- Preserve the distinction between declared-domain acceptance and actual historical-feed verification.
- Keep fresh general verification explicitly open. Inventory its result without treating research-only evidence as a green general suite or expanding into legacy fixes.

## Declined to Judge

- **7B/7C replay, adapter integration, and actual propagation of job-wide blocking:** outside the authorized 7A review; only the policy’s emitted evidence was assessed.
- **Operational/live parity, MT5 behavior, acquisition, and real-feed historical certification:** expressly excluded; synthetic helper comparisons cannot establish them.
- **Inherited G1/DST findings and native-engine correctness beyond the helpers needed to understand these tests:** not reopened; inherited code was read only as integration context.
- **General-suite failure attribution or remediation:** no fresh 7A general run exists, whole-suite reruns were prohibited, and legacy repair is outside scope.
- **Independent re-audit of the complete preservation inventory:** the two-file product range and unchanged checkout status were checked; the ledger’s broader preservation inventory was not independently recomputed.

## Assessment

**Task 7A ready? With fixes.**

The core architecture, claim boundaries, schedule handling, and independent oracles align well with the approved design. Address the two Important validation/error-handling gaps before treating 7A as ready; general verification and handoff also remain open.

This verdict does **not** authorize merge, G2, subsequent tasks, operational parity, or real-feed historical certification.
