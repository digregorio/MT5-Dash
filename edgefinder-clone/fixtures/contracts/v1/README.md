# Contract fixtures v1

These deterministic JSON fixtures are local development inputs for Phase 1. They are not live market data and carry an internal-development license scope.

- `usoil.json`: canonical instrument, quote, bars, factors, score, and explicit exclusions.
- `quality_states.json`: minimal examples for live-like, stale, missing, error, and disabled observations.
- `golden_score.json`: hand-calculated score aggregation expected by the model tests.

The fixture format is an input/test artifact, not a provider payload. Provider adapters must still map their own symbols explicitly into `Instrument.provider_symbols`.
