# Repro: zombie API (WinError 64) — Proactor vs Selector event loop

Evidence artifacts for the 2026-12-11 incident (see
`docs/forensics/2026-12-11-api-zombie-and-history-payload.md` §2).
Localhost-only, ephemeral ports; never touches the dashboard stack.
Windows-only and slow by design — gated off in normal test runs.

## Files

- `repro.py` — pure-asyncio loop test: does one client RST during
  `accept()` kill a default (Proactor) server's listener?
  Usage: `py -3.14 repro.py [seconds] [normal_threads] [rst_threads] [loop] [rst_delay_ms]`
- `mini_app.py` — minimal FastAPI app (same uvicorn stack, no dashboard code).
- `storm.py` — client load (well-behaved polls + RST aborts) against a
  throwaway uvicorn port; prints `VERDICT: API ALIVE|DEAD`.

## Pytest entry points (`tests/test_accept_storm.py`)

Skipped unless the environment enables them:

```powershell
$env:MT5_ACCEPT_STORM = "1"          # main test: Selector survives the storm
py -3.14 -m pytest tests/test_accept_storm.py -q
$env:MT5_ACCEPT_STORM_SENTINEL = "1" # sentinel: Proactor still dies without the flag
py -3.14 -m pytest tests/test_accept_storm.py -q
```

The sentinel matters: if a future Python/uvicorn upgrade stops dying
without the flag, the sentinel fails and `--loop asyncio:SelectorEventLoop`
can be dropped knowingly instead of by habit.

## Soak criterion (48 h, replaces the old compressed-soak idea)

The storm above is the accelerated proof. The long soak is just the
watchdog log (`logs/api_watchdog.log`): zero `restart`/`alert` actions
and zero listener absences over 48 h of normal stack operation.
