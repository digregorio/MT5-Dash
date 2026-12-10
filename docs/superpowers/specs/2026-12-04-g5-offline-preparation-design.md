# G5 Offline Preparation — Design

## Intent

Provide a local, offline `g5-prepare` command that checks whether an acquisition
configuration and its preparation wrapper are structurally ready for a later
human review. It must not touch a real terminal, call `initialize()`, download
history, or execute a campaign. G4 acceptance is a prerequisite record, never
operational authorization.

## Goals

- Add a distinct `g5-prepare` CLI subcommand; it is not an alias for
  `acquire --dry-run` and does not alter existing command behavior.
- Accept a strict G5 TOML wrapper that references one existing `acquire.toml`,
  then reuse the existing acquisition loader and validation rather than
  duplicating acquisition parameters.
- Validate the declared scope, lexical paths, opaque approval references, and
  positive finite resource budgets offline.
- Emit deterministic JSON that reports successful structural preparation while
  explicitly withholding authorization and listing checks that remain pending.
- Preserve existing provenance sentinels, path protections, provider checks,
  prior evidence, and historical test records.

## Non-goals and anti-goals

- No MT5 SDK import, provider construction, terminal interaction or
  initialization, network access, history acquisition, live-order operation,
  or campaign execution.
- No credentials, passwords, tokens, account identifiers, absolute terminal or
  data paths, or approval references in cleartext in the receipt, fixtures,
  logs, or committed evidence.
- No claim that structural validation verifies path existence, filesystem
  identity, provisioning, external approval authenticity, or runtime terminal
  identity.
- No operational G5 approval and no change to the authorization/enforcement
  contract of the existing real-acquisition path. Any later real operation
  remains a separate decision and scope.
- No rewriting or resealing of historical evidence; any G4 acceptance note is
  additive.

## Approaches considered

1. **Documentation only.** Keeps the current interface untouched, but provides
   no machine-checked preparation receipt.
2. **A dedicated offline `g5-prepare` wrapper (selected).** Reuses an existing
   acquisition configuration and its strict validation, adds only G5-specific
   preparation metadata, and emits a redacted receipt. This matches the
   requested offline scope without conflating preparation with execution.
3. **Extend `acquire --dry-run` or implement a real smoke test.** The former
   conflates two different outputs and weakens the distinct preparation
   boundary; the latter performs real operations outside the selected scope.

## Proposed design

### Configuration and validation

The CLI accepts a dedicated G5 TOML wrapper. It references an existing
`acquire.toml` and carries the additional G5 preparation metadata and references
not already represented by that acquisition configuration: G4 acceptance and
human approval references, declared calendar/clock and cost-profile choices,
split/baseline identifiers, and memory/work budgets. The wrapper has a strict
schema: reject missing or unknown fields. Resolve the referenced config
relative to the wrapper, load it through `services.research.configuration`
with `kind="acquire"`, and retain the existing acquisition checks (including
`plan_chunks`) instead of copying or weakening them. Hash the referenced file's
bytes and the normalized absolute config-path representation, but never emit
the path itself.

Use only existing policy vocabulary: ICT clock modes are
`native_input_parity` and `historical_verified`; cost modes are
`net_scenarios` and `gross_only`; existing acquisition/run worker constraints
remain in force. Every G5-specific numeric budget must be positive and finite.
Do not invent a new global ceiling. Preparation records budgets but does not
execute work or claim that a later executor enforces them.

The acquisition configuration supplies the terminal executable, research data
directory, source, series, and requested interval. Validate path strings
lexically only: terminal and data paths must be absolute; reject traversal,
Win32 trailing-dot/space aliases, and ADS syntax; and reject overlap between
the two paths or with declared operational exclusions. Do not test whether
those target paths exist or inspect symlinks, junctions, hardlinks, resolved
filesystem identity, terminal identity, or effective data-directory identity.
Do not label operational exclusions as verified.

Approval references are opaque, nonempty, distinct values in a stable,
credential-free format. Reject placeholders, example values, credential-shaped
values, and duplicates. Check presence/structure only; do not resolve a
reference externally or claim that it is authentic. The G4 acceptance, policy
exception, provisioning, and human-approval inputs are represented in the
receipt only as presence/validity flags, not as cleartext references or
identities.

### Receipt contract

On a valid preparation, emit one deterministic JSON object on stdout with this
shape (digest strings are lowercase SHA-256 hex):

```json
{
  "status": "prepared",
  "authorization": "not_granted",
  "preparation_fingerprint": "<sha256>",
  "acquire_config": {
    "path_sha256": "<sha256>",
    "config_sha256": "<sha256>"
  },
  "scope": {
    "source": "<validated source identity>",
    "series": ["<validated series identity>"],
    "requested_range": {"start": "<UTC instant>", "end": "<UTC instant>"},
    "clock_mode": "<validated mode>",
    "cost_mode": "<validated mode>"
  },
  "approvals": {
    "g4_acceptance_present": true,
    "policy_exception_present": true,
    "provisioning_present": true,
    "human_approval_present": true
  },
  "checks": {
    "paths_structurally_safe": true,
    "approval_references_structurally_valid": true,
    "credentials_absent": true
  },
  "pending_checks": [
    "filesystem_existence_and_identity",
    "runtime_terminal_and_data_directory_identity_after_initialize",
    "external_approval_authenticity"
  ]
}
```

The scope values are the validated, necessary preparation scope; do not include
terminal/data paths, approval references, human identities, or credentials.
Represent `source` as its validated identity object (`source_uid`,
`broker_server`, `feed_label`), `series` as an array of validated series
identity objects (`source_uid`, `broker_symbol`, `timeframe`), and
`requested_range.start` / `requested_range.end` as integer UTC Unix epoch
seconds from the already-validated acquisition contract.
`path_sha256` hashes the normalized absolute reference path and `config_sha256`
hashes the referenced TOML bytes. `preparation_fingerprint` binds a canonical,
sanitized projection of the validated wrapper and referenced acquisition
configuration, including their path/content hashes and the validated
G5-specific metadata; replace reference values with presence/validity data
rather than cleartext. The exact digest serialization follows the existing
canonical JSON convention. The same inputs must produce byte-identical JSON
and the same fingerprint; include no clock, randomness, or machine-specific
resolved filesystem data. A successful receipt means only that the offline
structural checks passed. It is not an approval, provisioning proof, or
authorization to run `acquire`.

### Safety boundary

The `g5-prepare` code path must not instantiate an acquisition provider or
import its SDK, call `initialize()`, make network calls, acquire data, execute a
campaign, or write to operational paths. Filesystem existence/identity,
runtime terminal/data-directory identity after `initialize()`, and external
approval authenticity remain explicitly pending for any separately authorized
future process. This design does not define or implement that future process's
authorization enforcement or smoke action.

## Verification

- RED tests cover missing/unknown fields, invalid budgets, unsafe lexical paths,
  overlaps, unsupported policy values, malformed/placeholding/duplicate
  references, and credential-shaped inputs.
- GREEN tests cover a valid wrapper and strict acquisition-config reuse.
- Receipt tests assert the exact public fields, absence of cleartext paths and
  approval references, stable hashes/fingerprint, `prepared` status,
  `authorization="not_granted"`, and explicit pending checks.
- Subprocess tests prove `g5-prepare` does not import the MT5 SDK, construct a
  provider, initialize a terminal, access the network, acquire data, execute a
  campaign, or write operational paths.
- Run relevant existing suites and report new results honestly. Preserve old
  sealed evidence/results without requiring new test counts to match historical
  runs. No real provider, terminal, or network is used.

## Builder calls

- Choose the smallest implementation consistent with the existing immutable
  contracts, strict TOML loader, and CLI conventions.
- Preserve existing public CLI commands and error-code meanings.
- Keep any exact wrapper field names and compatibility details within the
  approved semantic contract above; record implementation choices in the plan
  and evidence without changing the receipt's redaction or authorization
  semantics.
