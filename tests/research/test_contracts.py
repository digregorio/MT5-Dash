"""Catches loss of physical identity, mutable inputs and unsafe boundaries."""
from dataclasses import FrozenInstanceError, replace
from datetime import datetime, timezone, timedelta
import hashlib
import json
import os
from pathlib import Path

import pytest

from services.research.contracts import (
    Bar, CodeBaseline, EventTime, ResearchError, SeriesKey, SourceIdentity,
    TimeRange, canonical_json, fingerprint, from_dict, to_jsonable,
)
from services.research.clock import utc_second, event_in_range
from services.research.identity import (
    source_uid, freeze_aliases, freeze_asset_classes, assert_research_path, paths_overlap,
)
from services.research.validation import validate_bar


def test_contracts_reject_naive_time_and_nonfinite_prices():
    with pytest.raises(ResearchError, match="timezone_required"):
        utc_second(datetime(2020, 1, 1))
    bar = Bar(0, -3, 0, -5, -1, 1, None, 0, 0)
    assert validate_bar(bar) is None
    assert validate_bar(replace(bar, close=0)) is None
    with pytest.raises(ResearchError, match="nonfinite_price"):
        validate_bar(replace(bar, close=float("nan")))
    with pytest.raises(ResearchError, match="ohlc_envelope"):
        validate_bar(replace(bar, close=1))
    assert utc_second(datetime(2020, 1, 1, 2, tzinfo=timezone(timedelta(hours=2)))) == 1577836800


def test_source_uid_binds_server_and_feed():
    expected = hashlib.sha256(b'["source-v1","Broker","raw"]').hexdigest()
    assert source_uid(" Broker ", "raw") == expected
    assert source_uid("Broker", "raw") != source_uid("Broker2", "raw")
    assert source_uid("Broker", "raw") != source_uid("Broker", "std")
    assert source_uid("Broker", "raw") != source_uid("broker", "raw")
    assert source_uid("\u00e9", "raw") == source_uid("e\u0301", "raw")


def test_schema_range_and_physical_symbol_are_not_guessed():
    with pytest.raises(ResearchError, match="unsupported_schema"):
        from_dict(TimeRange, {"start": 0, "end": 1, "schema_version": 99})
    with pytest.raises(ResearchError, match="unknown_fields"):
        from_dict(TimeRange, {"start": 0, "end": 1, "future": True})
    with pytest.raises(ResearchError, match="invalid_range"):
        TimeRange(1, 1)
    with pytest.raises(ResearchError, match="invalid_range"):
        TimeRange(True, 2)
    with pytest.raises(ResearchError, match="unsupported_timeframe"):
        SeriesKey("s", "XAUUSD.pro", "D1")
    a = SeriesKey("s", "XAUUSD.pro", "M5")
    assert a.broker_symbol == "XAUUSD.pro"
    assert a != SeriesKey("other", "XAUUSD.pro", "M5")


def test_aliases_are_frozen_without_environment_config(tmp_path):
    contract = tmp_path / "aliases.json"
    contract.write_text(json.dumps({"schema_version": 1, "aliases": {"XAUUSD": ["GOLD"]},
                                    "distinct_instruments": {"GC": "futures"}}))
    frozen = freeze_aliases(["GOLD", "GC", "XAUUSD.pro"], contract_path=contract)
    contract.write_text(json.dumps({"schema_version": 1, "aliases": {"OTHER": ["GOLD"]}}))
    assert frozen["GOLD"] == frozen["XAUUSD.pro"] == "XAUUSD"
    assert frozen["GC"] == "GC"
    with pytest.raises(TypeError):
        frozen["GOLD"] = "OTHER"


def test_natgas_never_uses_six_letter_forex_heuristic():
    classes = freeze_asset_classes("v1", {})
    assert classes.lookup("s", "NATGAS") == "unknown"
    assert freeze_asset_classes("v1", {("s", "NATGAS"): "commodities"}).lookup("s", "NATGAS") == "commodities"
    with pytest.raises(ResearchError, match="invalid_asset_class"):
        freeze_asset_classes("v1", {("s", "NATGAS"): "inferred_fx"})


def test_event_interval_must_fit_entire_half_open_range():
    interval = TimeRange(10, 20)
    assert event_in_range(EventTime(10, 10), interval)
    assert not event_in_range(EventTime(20, 20), interval)
    assert not event_in_range(EventTime(19, 20), interval)
    assert not event_in_range(None, interval)
    with pytest.raises(ResearchError, match="invalid_event"):
        EventTime(2, 1)


def test_hash_is_strict_order_independent_and_models_are_deeply_frozen():
    assert canonical_json({"b": 2, "a": 1}) == '{"a":1,"b":2}'
    assert fingerprint({"b": 2, "a": 1}) == fingerprint({"a": 1, "b": 2})
    with pytest.raises(ResearchError, match="invalid_json"):
        canonical_json({"value": float("inf")})
    with pytest.raises(ResearchError, match="invalid_json"):
        canonical_json({1: "not_a_json_key"})
    original = {"a.py": "abc"}
    baseline = CodeBaseline("commit", original, (), "approval")
    original["a.py"] = "changed"
    assert baseline.source_manifest["a.py"] == "abc"
    with pytest.raises(FrozenInstanceError):
        baseline.commit = "changed"
    assert from_dict(CodeBaseline, to_jsonable(baseline)) == baseline


def test_research_path_cannot_escape_root_or_target_protected_file(tmp_path):
    root = tmp_path / "research"
    root.mkdir()
    protected = tmp_path / "ops.sqlite"
    protected.touch()
    assert assert_research_path(root / "a.sqlite", root=root, forbidden=[protected]) == root / "a.sqlite"
    for target in (root / ".." / "escape.sqlite", protected):
        with pytest.raises(ResearchError, match="unsafe_path"):
            assert_research_path(target, root=root, forbidden=[protected])
    hardlink = root / "alias.sqlite"
    hardlink.hardlink_to(protected)
    with pytest.raises(ResearchError, match="unsafe_path"):
        assert_research_path(hardlink, root=root, forbidden=[protected])


def test_symlink_escape_is_resolved(tmp_path):
    root = tmp_path / "root"
    root.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    try:
        (root / "link").symlink_to(outside, target_is_directory=True)
    except OSError:
        pytest.skip("host requires symlink privilege; hardlink test still exercises file identity")
    with pytest.raises(ResearchError, match="unsafe_path"):
        assert_research_path(root / "link" / "a", root=root, forbidden=[])


@pytest.mark.parametrize('child,parent,want', [
    ('research', 'research', True),
    ('research/child/archive.sqlite', 'research', True),
    ('research-extra/archive.sqlite', 'research', False),
    ('research', 'research/child', False),
])
def test_path_overlap_respects_component_boundaries(tmp_path, child, parent, want):
    assert paths_overlap(tmp_path / child, tmp_path / parent) is want


def test_volume_root_exclusion_blocks_research_storage(tmp_path):
    volume_root = Path(tmp_path.anchor)
    assert paths_overlap(tmp_path / 'archive.sqlite', volume_root)
    with pytest.raises(ResearchError, match='unsafe_path'):
        assert_research_path(tmp_path / 'archive.sqlite', root=tmp_path, forbidden=[volume_root])
    assert not (tmp_path / 'archive.sqlite').exists()


@pytest.mark.skipif(os.name != 'nt', reason='distinct drive letters require Windows')
def test_paths_on_distinct_windows_volumes_do_not_overlap(tmp_path):
    drive = 'Z:' if tmp_path.drive.upper() != 'Z:' else 'Y:'
    other = Path(drive + '/__research_disjoint_volume_fixture__/archive.sqlite')
    assert not paths_overlap(tmp_path / 'archive.sqlite', other)
    assert not paths_overlap(other, tmp_path)


@pytest.mark.parametrize('spread', ['broken', True, False, {}, -1, -0.5, float('nan'), float('inf'), -float('inf')])
def test_invalid_spread_returns_domain_error_not_type_error(spread):
    sample = Bar(0, 100, 110, 90, 100, 1, spread, 0, 0)
    with pytest.raises(ResearchError, match='invalid_spread'):
        validate_bar(sample)


@pytest.mark.parametrize('spread', [None, 0, 0.0, 1, 0.5])
def test_optional_nonnegative_numeric_spread_is_valid(spread):
    assert validate_bar(Bar(0, 100, 110, 90, 100, 1, spread, 0, 0)) is None


def test_decoded_bar_cannot_bypass_spread_validation():
    payload = to_jsonable(Bar(0, 100, 110, 90, 100, 1, None, 0, 0))
    payload['spread_points'] = 'broken'
    with pytest.raises(ResearchError, match='invalid_spread'):
        validate_bar(from_dict(Bar, payload))
