"""Versioned reader for the ``market-context/v1`` contract (Task 6).

``market_context()`` (Task 5) produces the envelope; this module is the
guarded front door for every consumer of stored kv/features documents. It
refuses anything that is not a current-schema document and degrades to
``None`` instead of raising — mirroring the fail-open style of
``services/instrument_identity.py`` (wrong ``schema_version`` → fallback
``None``, never an exception at the call site).

The shared fixture ``shared-contracts/market_context.v1.json`` is a real
``market_context()`` output kept purely as documentation/test example; the
reader never loads it at runtime.

Validation is intentionally stdlib-only (no jsonschema): closed enums, strict
int/float/None typing (``bool`` is never accepted where a number is expected),
finite numbers, known timeframe, and an ISO timestamp without a ``Z`` suffix
(the producer emits naive server-clock close times).
"""
from __future__ import annotations

import math
from datetime import datetime as _dt

# Local copies of the producer's closed sets (importing market_context would
# drag the indicator module into every consumer; the reader stays stdlib-only).
_TF = frozenset({"M1", "M5", "M15", "M30", "H1", "H4", "D1"})
_REGIMES = frozenset({"TREND_UP", "TREND_DOWN", "RANGE", "HIGH_VOLATILITY"})
_DIRS = frozenset({"bull", "bear", "doji"})
_PATTERNS = frozenset({"DOJI", "BULL_ENGULF", "BEAR_ENGULF", "INSIDE",
                       "PIN_BULL", "PIN_BEAR", "NONE"})
_STACKS = frozenset({"BULLISH", "BEARISH", "MIXED"})
_SLOPES = frozenset({"RISING", "FALLING", "FLAT"})
_STRUCTURE_EVENTS = frozenset({"SWEEP", "MSS"})

SCHEMA = "market-context/v1"
SCHEMA_VERSION = 1

_REQUIRED_TOP = ("schema", "schema_version", "symbol", "timeframe", "time",
                 "time_basis", "candle", "candles", "regime", "trend",
                 "momentum", "strength", "volatility", "volume", "structure",
                 "levels")

_REQUIRED_BLOCKS: dict[str, tuple[str, ...] | None] = {
    "candle": ("o", "h", "l", "c", "dir", "body_pct", "upper_wick_pct",
               "lower_wick_pct", "close_position_pct", "range_atr",
               "exhaustion_risk", "gap_pct", "pattern"),
    "candles": None,  # list of dicts, shape checked per element
    "trend": ("ema_fast", "ema_mid", "ema_slow", "stack", "slow_slope",
              "htf_bias", "htf_note"),
    "momentum": ("rsi", "macd_hist", "macd_hist_rising"),
    "strength": ("adx", "di_plus", "di_minus"),
    "volatility": ("atr", "atr_percentile", "volatility_state"),
    "volume": ("source", "relative"),
    "structure": ("bias", "event", "last_swing_high", "last_swing_low",
                  "bars_since_sweep", "bars_since_mss"),
    "levels": ("prev_day_high", "prev_day_low"),
}


def _num(path: str, value) -> str | None:
    """Finite number or ``None``; ``bool`` is never a number, NaN/inf rejected."""
    if value is None:
        return None
    if type(value) is bool:
        return f"{path}: bool is not a valid number"
    if not isinstance(value, (int, float)):
        return f"{path}: expected number or null, got {type(value).__name__}"
    if isinstance(value, float) and not math.isfinite(value):
        return f"{path}: non-finite number"
    return None


def _int(path: str, value, lo: int | None = None, hi: int | None = None) -> str | None:
    """Producer-int fields: ``int`` (never bool) in an optional band, or ``None``
    while the measurement is still warming up."""
    if value is None:
        return None
    if type(value) is not int:
        return f"{path}: expected int or null, got {type(value).__name__}"
    if lo is not None and value < lo:
        return f"{path}: {value} outside band {lo}-{hi}"
    if hi is not None and value > hi:
        return f"{path}: {value} outside band {lo}-{hi}"
    return None


def _float(path: str, value) -> str | None:
    """Ratio fields: the producer emits floats (or ``None`` during warmup); a
    bare int or a bool is not a v1 ratio value."""
    if value is None:
        return None
    if type(value) is bool:
        return f"{path}: bool is not a valid number"
    if not isinstance(value, float):
        return f"{path}: expected float or null, got {type(value).__name__}"
    if not math.isfinite(value):
        return f"{path}: non-finite number"
    return None


def _enum(path: str, value, allowed: frozenset[str]) -> str | None:
    """Closed enum; ``None`` is the honest warmup/absent marker. All members
    are strings, so any non-string is rejected up front — an unhashable value
    (list/dict/set) must never reach the frozenset membership test, which
    would raise TypeError and break the never-raises contract."""
    if value is None:
        return None
    if not isinstance(value, str) or value not in allowed:
        return f"{path}: invalid enum value {value!r}"
    return None


def _str(path: str, value) -> str | None:
    if value is None or isinstance(value, str):
        return None
    return f"{path}: expected string or null, got {type(value).__name__}"


def _bool(path: str, value) -> str | None:
    if value is None or type(value) is bool:
        return None
    return f"{path}: expected bool or null, got {type(value).__name__}"


def _block(doc: dict, name: str) -> list[str]:
    """Structural shape of a named block: dict (or list for ``candles``)."""
    value = doc.get(name)
    if value is None:
        return [f"{name}: missing required block"]
    if name == "candles":
        if not isinstance(value, list):
            return [f"candles: expected list, got {type(value).__name__}"]
        errs: list[str] = []
        for i, c in enumerate(value):
            if not isinstance(c, dict):
                errs.append(f"candles[{i}]: expected dict, got {type(c).__name__}")
                continue
            for key in ("bars_ago", "o", "h", "l", "c", "dir", "body_pct",
                        "range_atr", "pattern"):
                if key not in c:
                    errs.append(f"candles[{i}]: missing {key}")
            errs.append(_int(f"candles[{i}].bars_ago", c.get("bars_ago"), 0, None) or "")
            for key in ("o", "h", "l", "c"):
                errs.append(_float(f"candles[{i}].{key}", c.get(key)) or "")
            errs.append(_enum(f"candles[{i}].dir", c.get("dir"), _DIRS) or "")
            errs.append(_int(f"candles[{i}].body_pct", c.get("body_pct"), 0, 100) or "")
            errs.append(_float(f"candles[{i}].range_atr", c.get("range_atr")) or "")
            errs.append(_enum(f"candles[{i}].pattern", c.get("pattern"), _PATTERNS) or "")
        return [e for e in errs if e]
    if not isinstance(value, dict):
        return [f"{name}: expected dict, got {type(value).__name__}"]
    return []


def _required_block_fields(doc: dict, name: str) -> list[str]:
    keys = _REQUIRED_BLOCKS[name]
    if keys is None:
        return []
    block = doc.get(name)
    if not isinstance(block, dict):
        return []  # shape already reported by _block
    return [f"{name}.{key}: missing required field"
            for key in keys if key not in block]


def _time_err(value) -> str | None:
    """Naive ISO server-clock timestamp: no ``Z`` and no offset suffix."""
    if value is None:
        return "time: expected ISO timestamp"
    if not isinstance(value, str):
        return f"time: expected ISO timestamp, got {type(value).__name__}"
    if value.endswith("Z") or value.endswith("z"):
        return f"time: Z suffix not allowed (server clock, no UTC marker): {value!r}"
    try:
        dt = _dt.fromisoformat(value)
    except ValueError:
        return f"time: unparseable ISO timestamp {value!r}"
    if dt.tzinfo is not None:
        return f"time: offset suffix not allowed (server clock, no UTC marker): {value!r}"
    return None


def _field(name: str, value) -> str | None:
    """Typed check for one named field; unknown names are left to the
    block-level checks (tolerant reader: extra fields are not an error)."""
    if name == "schema":
        if value != SCHEMA:
            return f"schema: expected {SCHEMA!r}, got {value!r}"
        return None
    if name == "schema_version":
        if type(value) is not int or value != SCHEMA_VERSION:
            return f"schema_version: expected {SCHEMA_VERSION}, got {value!r}"
        return None
    if name == "symbol":
        return _str("symbol", value)
    if name == "timeframe":
        if not (isinstance(value, str) and value in _TF):
            return f"timeframe: unknown timeframe {value!r}"
        return None
    if name == "time":
        return _time_err(value)
    if name == "time_basis":
        return _str("time_basis", value)
    if name == "regime":
        return _enum("regime", value, _REGIMES)
    if name in ("candle.o", "candle.h", "candle.l", "candle.c",
                "candle.range_atr", "candle.gap_pct",
                "trend.ema_fast", "trend.ema_mid", "trend.ema_slow",
                "momentum.macd_hist", "volatility.atr", "volume.relative",
                "structure.last_swing_high", "structure.last_swing_low",
                "levels.prev_day_high", "levels.prev_day_low"):
        return _float(name, value)
    if name in ("candle.body_pct", "candle.upper_wick_pct",
                "candle.lower_wick_pct", "candle.close_position_pct"):
        return _int(name, value, 0, 100)
    if name == "momentum.rsi":
        return _int("momentum.rsi", value, 0, 100)
    if name in ("strength.adx", "strength.di_plus", "strength.di_minus"):
        return _int(name, value, 0, 100)
    if name == "volatility.atr_percentile":
        return _int("volatility.atr_percentile", value, 0, 100)
    if name == "volatility.volatility_state":
        return _int("volatility.volatility_state", value, 0, 3)
    if name in ("structure.bars_since_sweep", "structure.bars_since_mss"):
        return _int(name, value, 0, None)
    if name == "candle.dir":
        return _enum("candle.dir", value, _DIRS)
    if name == "candle.pattern":
        return _enum("candle.pattern", value, _PATTERNS)
    if name == "trend.stack":
        return _enum("trend.stack", value, _STACKS)
    if name == "trend.slow_slope":
        return _enum("trend.slow_slope", value, _SLOPES)
    if name == "structure.event":
        return _enum("structure.event", value, _STRUCTURE_EVENTS)
    if name in ("structure.bias", "trend.htf_bias", "trend.htf_note",
                "volume.source"):
        return _str(name, value)
    if name in ("candle.exhaustion_risk", "momentum.macd_hist_rising"):
        return _bool(name, value)
    return None


def validate_context(doc: dict) -> list[str]:
    """Validate a ``market-context/v1`` document.

    Returns the list of human-readable validation errors; an empty list means
    the document is a valid v1 envelope. Never raises: non-dict input yields a
    single error, and every check degrades to an error string instead of
    an exception. Unknown extra fields are tolerated (forward compatibility;
    schema evolution happens through the ``schema_version`` gate).
    """
    if not isinstance(doc, dict):
        return [f"document: expected dict, got {type(doc).__name__}"]

    errs: list[str] = []
    for key in _REQUIRED_TOP:
        if key not in doc:
            errs.append(f"{key}: missing required field")

    for key in _REQUIRED_TOP:
        if key in doc:
            errs.append(_field(key, doc.get(key)) or "")
    for block_name, keys in _REQUIRED_BLOCKS.items():
        if block_name not in doc:
            continue  # missing reported at the top level
        errs.extend(_block(doc, block_name))
        errs.extend(_required_block_fields(doc, block_name))
        if keys is not None and isinstance(doc.get(block_name), dict):
            for key in keys:
                errs.append(_field(f"{block_name}.{key}",
                                   doc[block_name].get(key)) or "")
    return [e for e in errs if e]


def validated_context(doc: object) -> dict | None:
    """Tolerant reader: the document itself when it is a valid v1 envelope,
    else ``None`` — never raises. The versioned analogue of the alias
    contract's ``schema_version`` refusal in ``instrument_identity.py``."""
    if not isinstance(doc, dict):
        return None
    if validate_context(doc):
        return None
    return doc
