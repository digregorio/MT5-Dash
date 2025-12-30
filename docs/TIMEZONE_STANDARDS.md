# Timezone Standards & Architecture

## The "Three Clocks" Problem
In algorithmic trading with MetaTrader 5, we deal with three distinct time domains. Mixing these up is the #1 cause of "missing signals" and execution errors.

### 1. System Time (Local)
- **Source**: The computer running the Python script.
- **Timezone**: Variable (User's local time).
- **Use Case**: Logging, UI display timestamps.
- **Risk**: Should **NEVER** be used for trading logic or scheduling.

### 2. MT5 Server Time (Broker)
- **Source**: The `time` column in price dataframes.
- **Timezone**: Broker-dependent (Usually UTC+2 or UTC+3).
- **Use Case**: Price history, candle closing times.
- **Risk**: Changes with Daylight Savings (DST) differently than NY or London.

### 3. Strategy Time (New York / EDT/EST)
- **Source**: `America/New_York` (UTC-4/UTC-5).
- **Timezone**: Eastern Time.
- **Use Case**: **ALL** trading schedules, killzones, and institutional opens (e.g., 09:30 Open).
- **Rule**: All strategies must define their active hours in NY Time.

---

## The Solution: `TimeService`

The `core/time_service.py` module is the **Single Source of Truth** for time.

### Primitives
1. **Current Time**: Always derived from `datetime.now(pytz.utc)`.
2. **NY Conversion**: Converted definitively using `pytz('America/New_York')`.

### Usage Rules
1. **Never** use `datetime.now()` without a timezone for logic.
2. **Always** check `TimeService.get_ny_time()` for schedule gating.
3. **Always** use `TimeService.get_current_ny_hour()` for killzone checks.

### Index Handling
- **Live**: `idx=-1` is the current forming bar.
- **Confirmed**: `idx=-2` is the last closed bar.
