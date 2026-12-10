# Independent review — original G4 integration range

Recorded additively by the implementer from the completed independent review. This is the review of `a732c6b..8e04324`, **not** a review of subsequent corrections. The reviewer's full report follows; correction decisions and evidence are separate in the execution ledger and verification document. No second review was dispatched.

---

Final Git checks confirm the expected HEAD and no tracked changes, but the worktree is no longer entirely clean: `docs/research/evidence/2026-12-03-offline-integration-verification.md` is now untracked. I did not create it; I’m leaving it untouched and excluding it from the committed review range. Both diff checks passed.

## Review result

**Three Important findings and one Minor finding; no Critical issue demonstrated. Technical verdict: With fixes.**

Reviewed `a732c6b04efe7b726e050a7f48a3b289f3ab0863..8e04324b18fbb408cca8a618d633650c8be23742` personally, without subagents, in separate source, evidence, and boundary-diagnostic passes.

No suites or benchmarks were rerun. Diagnostics wrote only review-created temporary data under `C:/Users/aland/AppData/Local/Temp/opencode`. No repository edits, installations, network access, MT5 operations, or real campaign execution were performed.

## Strengths

- **The integration largely respects the inherited architecture.** Publication, configuration, reporting, and CLI behavior sit above the existing engines, runner, metrics, and evaluation. Of 576 previously inventoried Python files, 574 remain byte-identical; the two changes are the documented test-helper adjustments.
- **Publication has substantial integrity protection:** cooperative process locks, sibling staging, no-overwrite publication, strict bundle membership, file hashes, identity verification, and verified winner reuse. Existing tests exercise two-process publication, interruption before rename, checkpoint resume, and tampering.
- **Campaign accounting precedes replay.** Immutable protocols retain all declared variants, failed attempts are recorded, and exception text is not persisted indiscriminately.
- **Quality and statistical reporting are appropriately conservative.** Failed/empty-job inventories, cohort blocking reasons, alternative scenarios, and inconclusive conclusions survive. Reports distinguish normalized R from funded equity and separate the three ICT parity/fidelity claims.
- **The CLI boundary is generally disciplined.** Typed TOML decoding rejects coercions, unknown model fields, unsupported schemas, and naive dates; ICT clock policy and cost mode are explicit. Provider imports remain behind acquisition permission and approval checks.
- **The evidence does not disguise the red project suite or benchmark limitations.** The retained outlier, overlapping timing scopes, single-worker restriction, and estimated-versus-measured memory distinction are disclosed.

### Verification evidence

The retained final project result is:

**87 failed, 1889 passed, 4 skipped, 13 warnings, 6 collection errors; exit code 1.**

I independently checked the final XML, log hashes, and failure inventories. The research subset contains **683 passed, one skipped, zero failures/errors**. The same 87 failure nodeids and six collection-error files appear in all five preserved baselines. That establishes **nominal equality—not causal equivalence, absence of regressions, or a green project suite**.

Recorded dedicated results, **not rerun during this review**, are task 12: 17 passed; task 13: 15 passed; E2E: eight passed; regression selections: 35 and 20 passed.

Preservation checks matched all **230 inherited evidence files**, all **62 prior evidence-inventory entries**, and all **47 recorded target paths**. The recorded target HEAD and other-worktree registrations also matched. The six benchmark receipts, public/original result copies, retained bundles, counts, content hashes, artifact sizes, and memory values were checked; their receipts’ 587 source hashes match the reviewed sources.

## Issues

### Critical — Must Fix

None demonstrated. In particular, I did **not** demonstrate corruption of an existing operational database through a complete public CLI invocation.

### Important — Should Fix

#### 1. Windows aliases bypass the protected-path guard

**Locations:** `services/research/artifacts.py:43–55`; affected write primitive at `services/research/artifacts.py:116–123`; benchmark consumer at `scripts/benchmark_research.py:146–150` and `:203`.

**What is wrong:** Protected names are checked lexically before resolution. Windows trailing-dot/space spellings and alternate-data-stream syntax are not rejected.

**Input and reproduction:**

- With a review-created temporary `ops.sqlite`, `research_path(tmp / "ops.sqlite.")` accepted the alias, and `_atomic(tmp / "ops.sqlite.", payload)` overwrote that temporary sentinel. A trailing-space spelling was also accepted.
- For another temporary existing `ops.sqlite`, `ops.sqlite:review` passed the guard. Modeling the benchmark’s exact output/fixture preflight and final `write_text` sequence wrote the named stream while leaving the primary file bytes unchanged.

**Why it matters:** The shared guard does not enforce its protected-destination boundary on the supported Windows environment. The benchmark has an ADS-capable final write after that guard.

**Impact boundary:** The first demonstration concerns the shared write primitive. Generated-child revalidation limits some public trailing-alias routes, and the benchmark’s ordinary existence check prevents a straightforward existing-file overwrite. The ADS demonstration is **not** proof of primary database-content corruption or a completed benchmark exploit.

**Minimal remedy:** Reject Win32 trailing-dot/space aliases and ADS syntax, allowing only the actual drive separator. Recheck protected components after resolution. Add focused tests for both the shared primitive and benchmark output preflight, requiring rejection before persistence.

#### 2. Common credential-key spellings reach campaign storage before adapter rejection

**Locations:** `services/research/artifacts.py:69–74`, `:195–214`, and `:312–330`; arbitrary configuration dictionaries enter through `services/research/configuration.py:23–32`.

**What is wrong:** `_safe` recognizes underscore/hyphen-delimited sensitive words, but not common camelCase or dotted spellings. Punctuation can cause the word set to become empty.

**Input and reproduction:** The isolated diagnostic supplied each of:

- `terminalPassword`
- `terminal.password`
- `apiToken`

with the dummy value `REVIEW-DUMMY-NOT-A-CREDENTIAL`. Each passed `_safe` and was persisted by `_begin` in a campaign protocol. The ordinary `password` spelling was rejected.

DST parameter validation subsequently rejected these unknown fields, but `execute_run` records the campaign **before** invoking runner/adapter validation.

**Why it matters:** A malformed configuration containing a credential can leave that value in durable audit evidence even though execution is later rejected. This violates the intended pre-persistence secret boundary.

**Impact boundary:** This was a direct `_safe`/`_begin` persistence diagnostic plus inspection of public execution ordering—not an executed approved campaign.

**Minimal remedy:** Normalize camelCase and punctuation when identifying sensitive keys, and reject invalid strategy parameters before campaign persistence while retaining attempt-before-replay accounting. Test that these spellings leave no campaign or other artifact behind.

#### 3. Partial reports omit retained job diagnostics, including clock assessments

**Locations:** `services/research/artifacts.py:276–282` and `:250–265`; `services/research/reporting.py:27–33` and `:53–54`.

**What is wrong:** Partial publication removes all jobs from the stored run, then renders that stripped run. Although `diagnostics.json` retains job diagnostics, `read_bundle` neither exposes that diagnostic structure separately nor restores a diagnostic view for rendering. Regeneration repeats the omission.

**Input and reproduction:** A small synthetic partial run contained:

- one job with counters `bars=17` and `replays=1`;
- a per-variant clock assessment containing `JOB-CLOCK-EVIDENCE-REVIEW`;
- a blocking quality issue and an inconclusive cohort.

After `_publish`:

- `diagnostics.json` retained the job counters and clock evidence;
- `report.md` omitted them;
- `read_bundle(...)[“run”].jobs` was empty;
- report regeneration reproduced the same omission.

**Why it matters:** A partial report tells readers to consult individual clock assessments but does not render the available assessments. This impairs diagnosis of partial execution and assessment of variant-specific ICT claims.

**Impact boundary:** Quality inventory, blocking reasons, cohort evaluation, and the raw diagnostic sidecar survive. This is **not** erased quality evidence or accidental publication of partial trade results.

**Minimal remedy:** Share a records-free job-diagnostic view between initial rendering and regeneration, sourced from the verified diagnostics. Keep trade/metric suppression intact. Add a partial-report assertion for counters and per-variant clock evidence, not only quality keywords.

### Minor — Nice to Have

#### 4. The ICT example declares a cohort path the adapter cannot emit

**Locations:** `docs/research/examples/run-ict.toml:12`; supported paths at `services/research/adapters/ict.py:84–91`.

**Input and reproduction:** The example declares `path="fast"`, while ICT requirements return only `("limit", "m5")`. Comparing the parsed example with the adapter requirements is sufficient to reproduce the mismatch.

**Why it matters:** Replacing the explicitly illustrative IDs and approval placeholders still leaves a cohort that cannot receive ICT results, producing avoidable empty/inconclusive cohort output.

**Minimal remedy:** Use a supported path, or declare separate cohorts for both supported paths. Keep the example explicitly unapproved. Its deliberate placeholders and lack of immediate runnability are not themselves findings.

## Recommendations

1. Address the three Important findings in a scoped correction pass with focused RED→GREEN regressions. None requires changes to engines, inherited contracts, runner behavior, metrics, or evaluation.
2. Extend boundary tests beyond the presently covered simple `password` key and campaign identifier aliases.
3. Preserve partial-report restrictions while testing access to available diagnostics—not merely report keywords.
4. Retain existing evidence and append correction receipts; do not overwrite the red-suite history or benchmark outlier.

### Five-focus coverage

| Focus | Review conclusion |
|---|---|
| Traversal, aliases, secrets | Traversal/identifier protections exist; Important findings 1 and 2 expose uncovered Windows-path and credential-key cases. |
| Races and interrupted publication | Inspected locks, staging, rename, winner verification, checkpoint resume, and retained race/interruption tests. No additional demonstrated blocker. |
| Failed/empty jobs, all cohorts and variants | Quality inventories, cohort reasons, declared variants, and scenarios survive. Important finding 3 concerns omitted diagnostic presentation/API access. |
| Strict CLI, explicit policies, no SDK | Typed decoding, mode propagation, permission gates, lazy imports, and retained blocked-SDK tests support the intended boundary, subject to finding 2. |
| Nonempty deterministic benchmarks and honest memory | All six retained runs are complete and nonempty, with matching bundle/content evidence. Repeated-execution determinism is supported by recorded tests, not a new replay. |

The retained benchmark samples are:

| Strategy | Bars | Records¹ | Replay seconds | Process wall seconds |
|---|---:|---:|---:|---:|
| DST | 10,000 | 204 | 8.006 | 2229.760 |
| DST | 20,000 | 408 | 14.838 | 629.123 |
| DST | 40,000 | 828 | 23.523 | 841.726 |
| ICT | 2,000 | 12 | 54.625 | 328.082 |
| ICT | 4,000 | 24 | 116.115 | 423.053 |
| ICT | 8,000 | 52 | 248.314 | 623.922 |

¹ Records include alternative cost scenarios; they are not additional independent observations.

All six record one replay, workers=1, and zero real-provider calls. Estimated reservations are below the configured 512 MiB budget. Whole-process peak RSS is separately labeled; it is **not** an enforced limit. The retained DST 10k outlier prevents a claim of full-flow linear scaling.

## Declined to judge

These are explicit limits or considered matters not promoted to findings—not silent approvals:

- **Real acquisition and terminal initialization:** prohibited in this review and separately gated by G5.
- **Actual terminal/data-directory provisioning:** no real environment was inspected or connected.
- **Real-feed clock/calendar correctness:** fixture evidence cannot validate broker history or metadata.
- **General ICT historical support outside the evidenced UTC/zero-offset domain:** not established by this lot.
- **Profitability or investment suitability:** synthetic integration evidence is not market evidence.
- **Live fills, slippage, bid/ask triggers, gaps, and intrabar execution fidelity:** not established by native replay.
- **Funded-portfolio or monetary equity behavior:** outside normalized-R reporting.
- **Statistical independence of scenarios, paths, feeds, or repeated synthetic motifs:** no such independence claim is warranted.
- **Changes to inherited strategy rules, runner, contracts, metrics, or evaluation:** preservation was required; no incidental redesign was authorized.
- **Root causes or repair of the 87 failures and six collection errors:** outside this integration correction scope; matching names do not prove matching causes.
- **Deferred metrics whitespace sentinels `" all "` / `" * "`:** remain inherited and deferred.
- **Deferred compact provenance:** remains inherited and deferred.
- **Deferred DST killzone `none`:** remains inherited and deferred.
- **Deferred Unicode G1 identity using raw JSON:** remains inherited and deferred.
- **Malicious rewriting and re-signing of manifests/checksums:** checksums detect corruption, not an authorized hostile publisher.
- **Hostile concurrent symlink/junction replacement:** outside the stated cooperative-writer threat model; ordinary accepted aliases remain finding 1.
- **Universal hard-kill or power-loss durability:** not certified; the retained pre-rename failure test does not prove every crash state.
- **Automatic repair of attempts left `started` by abrupt termination:** no recovery guarantee was established; retaining an unfinished attempt is not fabricated success.
- **Undisclosed human selection or campaigns conducted elsewhere:** registry disclosures cannot technically prevent them.
- **Attempt-start campaign snapshots:** documented behavior; final status is maintained separately in the registry.
- **Separate immutable partial-attempt paths:** intentional; not a defect merely because consumers must follow returned artifact paths.
- **Verified winner reuse and exclusion of execution observations from semantic comparison:** intentional; no additional consequential conflict was demonstrated.
- **Recursive `_semantic` exclusion of nested `telemetry`, `memory`, and `workers`:** considered, but no consequential checkpoint/publication collision was reproduced.
- **A benchmark-output race causing ordinary-file overwrite:** not demonstrated; distinct from the confirmed alias weakness.
- **Complete public-command operational-database corruption:** not established by the isolated diagnostics.
- **JSON-heavy presentation and aggregate rather than per-event audit rendering:** usability/design tradeoffs, apart from the specific diagnostic omission in finding 3.
- **SQLite sidecars for explicitly selected research archives:** not a promise of zero filesystem writes and not permission to touch operational storage.
- **Immediate execution of illustrative examples:** placeholders, unapproved baselines, and dataset/timeframe preparation are deliberate prerequisites; the nonexistent ICT path is separately reported.
- **Additive benchmark phase totals:** phases overlap by design and must not be summed as exclusive durations.
- **Full-flow linearity, latency SLA, or extrapolation to years of ICT:** unsupported by these six single samples.
- **Parallel speedup:** benchmarks require workers=1.
- **Hard RSS enforcement or universal OOM safety:** cooperative estimates and process high-water measurements do not establish either.
- **Independent rerunning of expensive suites or benchmarks:** explicitly excluded; recorded results were inspected instead.
- **Every untracked byte in other worktrees:** preservation checks cover the recorded inventories and registrations, not an exhaustive filesystem snapshot.
- **Remote branch state, push, merge, human G4 acceptance, or G5 authorization:** not verified or authorized by this review.
- **The newly present untracked verification document:** outside the committed review range and not authored or modified by this review.

## Assessment

**Ready to merge? With fixes — technical assessment only, not merge authorization.**

The integration has credible offline coverage and unusually careful evidence preservation, but the protected-path bypass, pre-persistence credential-key bypass, and partial-diagnostic omission should be corrected before technical acceptance. The globally red suite remains a disclosed limitation; **human G4 acceptance is still required, and G5 remains blocked**.

Final HEAD remains `8e04324b18fbb408cca8a618d633650c8be23742` on `research/historical-offline-g1`. Working-tree and review-range `git diff --check` passed. There are no tracked changes, but final status is **not clean**: it contains the untracked `docs/research/evidence/2026-12-03-offline-integration-verification.md`, which I left untouched.
