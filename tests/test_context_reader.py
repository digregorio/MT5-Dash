"""Task 6: versioned market-context/v1 reader (validate_context / validated_context).

The fixture ``shared-contracts/market_context.v1.json`` is a real
``market_context()`` output (generated once offline, documentation/test-only —
the reader itself never loads it). Validation is stdlib-only: closed enums,
strict int/float/None types, finite numbers (``bool`` rejected where a number
is expected), known timeframe, ISO time without a ``Z`` suffix.
"""
from __future__ import annotations

import copy
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from services.context.reader import validate_context, validated_context  # noqa: E402

FIXTURE = Path(__file__).resolve().parents[1] / "shared-contracts" / "market_context.v1.json"


@pytest.fixture(scope="module")
def fixture_doc() -> dict:
    return json.loads(FIXTURE.read_text(encoding="utf-8"))


def _mutate(doc: dict, **changes) -> dict:
    out = copy.deepcopy(doc)
    out.update(changes)
    return out


# ---------------------------------------------------------------- happy path
def test_fixture_is_valid_with_zero_errors(fixture_doc):
    assert validate_context(fixture_doc) == []


def test_validated_context_returns_the_dict_for_valid_doc(fixture_doc):
    doc = validated_context(fixture_doc)
    assert doc is fixture_doc


# --------------------------------------------------------------- schema gate
def test_wrong_schema_string_is_error(fixture_doc):
    errs = validate_context(_mutate(fixture_doc, schema="market-context/v2"))
    assert errs, "expected at least one error"
    assert any("schema" in e for e in errs)


def test_wrong_schema_version_is_error(fixture_doc):
    errs = validate_context(_mutate(fixture_doc, schema_version=2))
    assert any("schema_version" in e for e in errs)


def test_schema_version_bool_is_rejected(fixture_doc):
    # bool is not an int for contract purposes: True == 1 would sneak through.
    errs = validate_context(_mutate(fixture_doc, schema_version=True))
    assert any("schema_version" in e for e in errs)


# ------------------------------------------------------------------- enums
def test_unknown_regime_is_enum_error(fixture_doc):
    errs = validate_context(_mutate(fixture_doc, regime="CHOP"))
    assert any("regime" in e for e in errs)


def test_every_closed_enum_field_rejects_garbage(fixture_doc):
    bad = copy.deepcopy(fixture_doc)
    bad["candle"]["dir"] = "sideways"
    bad["candle"]["pattern"] = "TRIPLE_TOP"
    bad["trend"]["stack"] = "SORTED"
    bad["trend"]["slow_slope"] = "STEEP"
    bad["structure"]["event"] = "LIQUIDITY_GRAB"
    errs = validate_context(bad)
    for field in ("candle.dir", "candle.pattern", "trend.stack",
                  "trend.slow_slope", "structure.event"):
        assert any(field in e for e in errs), (field, errs)


def test_enum_allows_none_and_valid_members(fixture_doc):
    doc = copy.deepcopy(fixture_doc)
    doc["candle"]["dir"] = "doji"
    doc["candle"]["pattern"] = "PIN_BULL"
    doc["trend"]["stack"] = None              # warmup -> None is legal
    doc["trend"]["slow_slope"] = None
    doc["structure"]["event"] = None
    assert validate_context(doc) == []


# ------------------------------------------------------------- required keys
def test_missing_required_top_level_block_is_error(fixture_doc):
    for key in ("schema", "schema_version", "symbol", "timeframe", "time",
                "time_basis", "candle", "candles", "regime", "trend",
                "momentum", "strength", "volatility", "volume", "structure",
                "levels"):
        doc = copy.deepcopy(fixture_doc)
        doc.pop(key)
        errs = validate_context(doc)
        assert errs, f"missing {key!r} must be an error"
        assert any(key in e for e in errs), (key, errs)


def test_missing_required_sub_field_is_error(fixture_doc):
    doc = copy.deepcopy(fixture_doc)
    doc["momentum"].pop("rsi")
    assert any("momentum.rsi" in e for e in validate_context(doc))
    doc = copy.deepcopy(fixture_doc)
    doc["volatility"].pop("atr_percentile")
    assert any("volatility.atr_percentile" in e for e in validate_context(doc))


# --------------------------------------------------------------------- types
def test_int_fields_reject_float_and_string(fixture_doc):
    doc = copy.deepcopy(fixture_doc)
    doc["momentum"]["rsi"] = 55.5                  # producer emits int
    doc["strength"]["adx"] = "31"
    errs = validate_context(doc)
    assert any("momentum.rsi" in e for e in errs)
    assert any("strength.adx" in e for e in errs)


def test_ratio_fields_reject_int_and_string(fixture_doc):
    doc = copy.deepcopy(fixture_doc)
    doc["candle"]["range_atr"] = 1                 # producer emits float (or None)
    doc["volume"]["relative"] = "1.04"
    errs = validate_context(doc)
    assert any("candle.range_atr" in e for e in errs)
    assert any("volume.relative" in e for e in errs)


def test_bool_is_not_a_number(fixture_doc):
    doc = copy.deepcopy(fixture_doc)
    doc["momentum"]["rsi"] = True
    doc["strength"]["adx"] = False
    doc["volatility"]["atr_percentile"] = True
    doc["candle"]["range_atr"] = True
    doc["trend"]["ema_fast"] = False
    doc["volatility"]["atr"] = True
    doc["candle"]["o"] = True
    errs = validate_context(doc)
    for field in ("momentum.rsi", "strength.adx", "volatility.atr_percentile",
                  "candle.range_atr", "trend.ema_fast", "volatility.atr",
                  "candle.o"):
        assert any(field in e for e in errs), (field, errs)


def test_string_fields_reject_wrong_types(fixture_doc):
    doc = copy.deepcopy(fixture_doc)
    doc["symbol"] = 7
    doc["candle"]["dir"] = 3
    errs = validate_context(doc)
    assert any("symbol" in e for e in errs)
    assert any("candle.dir" in e for e in errs)


def test_structural_type_errors(fixture_doc):
    doc = copy.deepcopy(fixture_doc)
    doc["candles"] = {}                            # must be a list
    doc["structure"] = []                          # must be a dict
    doc["momentum"] = None                         # must be a dict
    errs = validate_context(doc)
    assert any("candles" in e for e in errs)
    assert any("structure" in e for e in errs)
    assert any("momentum" in e for e in errs)


def test_non_finite_numbers_are_rejected(fixture_doc):
    doc = copy.deepcopy(fixture_doc)
    doc["trend"]["ema_fast"] = float("inf")
    doc["candle"]["gap_pct"] = float("nan")
    doc["momentum"]["macd_hist"] = float("-inf")
    errs = validate_context(doc)
    for field in ("trend.ema_fast", "candle.gap_pct", "momentum.macd_hist"):
        assert any(field in e for e in errs), (field, errs)


def test_time_without_z_suffix_and_known_timeframe(fixture_doc):
    assert fixture_doc["time"].endswith("00:00")   # sanity on the fixture itself
    doc = copy.deepcopy(fixture_doc)
    doc["time"] = doc["time"] + "Z"
    errs = validate_context(doc)
    assert any("time" in e for e in errs)
    doc = copy.deepcopy(fixture_doc)
    doc["time"] = "not-a-timestamp"
    assert any("time" in e for e in validate_context(doc))
    doc = copy.deepcopy(fixture_doc)
    doc["timeframe"] = "H2"
    assert any("timeframe" in e for e in validate_context(doc))


# ------------------------------------------------------------ tolerant reader
def test_validated_context_returns_none_for_invalid_doc(fixture_doc):
    assert validated_context(_mutate(fixture_doc, regime="CHOP")) is None
    assert validated_context(_mutate(fixture_doc, schema="market-context/v2")) is None


@pytest.mark.parametrize("bad", ["market-context/v1", 42, [], None, 3.14])
def test_validated_context_returns_none_for_non_dict(bad):
    assert validated_context(bad) is None


def test_validated_context_never_raises(fixture_doc):
    # adversarial junk of every shape: must degrade to None, never blow up
    junk_variants = [
        {"schema": 1, "schema_version": "1"},
        {"schema": "market-context/v1", "schema_version": 1, "candle": "x",
         "candles": None, "regime": None, "trend": 5, "momentum": [],
         "strength": True, "volatility": 1.5, "volume": "v", "structure": 0,
         "levels": b"bytes", "symbol": None, "timeframe": None, "time": None,
         "time_basis": None},
        dict.fromkeys(fixture_doc, object()),
    ]
    for junk in junk_variants:
        assert validated_context(junk) is None
        assert isinstance(validate_context(junk), list)   # errors, not raises
