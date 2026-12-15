"""R9/R4: inventario observacional de ancoras por ativo/arquivo (G1).

Somente sintetico. O inventario e descritivo: presenca de uma ancora no
timestamp declarado e ``consistent``; ausencia e ``not_available``; ativo
sem ancora aplicavel e ``not_applicable``; ``inconsistent`` e reservado a
evidencia de incompatibilidade e bloqueia G2.
"""
from __future__ import annotations

import pytest

from services.orb_research.anchors import build_anchor_inventory, validate_anchor_inventory
from services.orb_research.contracts import ASSET_STEMS


def _report(files):
    return {"files": files}


def _file(asset, targets=None, found=None, source_file=None):
    return {
        "asset": asset,
        "source_file": source_file or f"{asset}_M1_2024.csv",
        "anchor_targets_utc": dict(targets or {}),
        "anchor_targets_found": dict(found or {}),
    }


def test_index_all_exact_anchors_is_consistent():
    targets = {
        "cash_open_2024-01-02": "2024-01-02T14:30:00+00:00",
        "cash_open_2024-07-01": "2024-07-01T13:30:00+00:00",
    }
    report = _report(
        [_file("USATECHIDXUSD", targets, {name: True for name in targets})]
    )
    inventory = build_anchor_inventory(report)
    entry = inventory["USATECHIDXUSD"]
    assert entry["status"] == "consistent"
    assert entry["coverage"] == {
        "expected": 2,
        "found": 2,
        "missing": [],
        "found_targets": targets,
    }
    assert entry["source"].startswith("oracle_report")


def test_oracle_index_labels_map_to_internal_asset_ids():
    targets = {"cash_open": "2024-01-02T14:30:00+00:00"}
    report = _report(
        [
            _file(
                "NAS100-equivalent-export",
                targets,
                {"cash_open": True},
                source_file="USATECHIDXUSD_M1_2024.csv",
            ),
            _file(
                "US500-equivalent-export",
                targets,
                {"cash_open": True},
                source_file="USA500IDXUSD_M1_2024.csv",
            ),
            _file(
                "US30-equivalent-export",
                targets,
                {"cash_open": True},
                source_file="USA30IDXUSD_M1_2024.csv",
            ),
        ]
    )
    inventory = build_anchor_inventory(report)
    assert set(inventory) == set(ASSET_STEMS)
    for asset in ("USATECHIDXUSD", "USA500IDXUSD", "USA30IDXUSD"):
        assert inventory[asset]["asset"] == asset
        assert inventory[asset]["status"] == "consistent"
        assert inventory[asset]["source_file"] == f"{asset}_M1_2024.csv"
    assert "NAS100-equivalent-export" not in inventory
    assert validate_anchor_inventory(inventory) == []


def test_partial_exact_anchors_is_consistent_with_partial_coverage():
    targets = {
        "sunday_reopen_2024-01-07": "2024-01-07T22:00:00+00:00",
        "sunday_reopen_2024-07-07": "2024-07-07T21:00:00+00:00",
    }
    report = _report(
        [_file("GBPUSD", targets, {"sunday_reopen_2024-01-07": True, "sunday_reopen_2024-07-07": False})]
    )
    entry = build_anchor_inventory(report)["GBPUSD"]
    assert entry["status"] == "consistent"
    assert entry["coverage"]["expected"] == 2
    assert entry["coverage"]["found"] == 1
    assert entry["coverage"]["missing"] == ["sunday_reopen_2024-07-07"]


def test_no_exact_anchor_is_not_available():
    targets = {"cash_open": "2024-01-02T14:30:00+00:00"}
    report = _report([_file("USA500IDXUSD", targets, {"cash_open": False})])
    assert build_anchor_inventory(report)["USA500IDXUSD"]["status"] == "not_available"


def test_btc_without_anchor_targets_is_not_applicable():
    report = _report([_file("BTCUSD")])
    assert build_anchor_inventory(report)["BTCUSD"]["status"] == "not_applicable"


def test_xau_without_anchor_targets_is_not_available():
    report = _report([_file("XAUUSD")])
    assert build_anchor_inventory(report)["XAUUSD"]["status"] == "not_available"


def test_validate_inventory_requires_six_assets_and_blocks_inconsistent():
    valid = {
        asset: {
            "asset": asset,
            "source_file": f"{asset}.csv",
            "status": "not_available",
            "source": "synthetic",
            "coverage": {"expected": 0, "found": 0, "missing": [], "found_targets": {}},
        }
        for asset in ASSET_STEMS
    }
    assert validate_anchor_inventory(valid) == []
    missing = dict(valid)
    missing.pop("XAUUSD")
    assert any("anchor_inventory_assets_mismatch" in p for p in validate_anchor_inventory(missing))
    bad = {asset: dict(entry) for asset, entry in valid.items()}
    bad["BTCUSD"]["status"] = "inconsistent"
    assert any("anchor_inventory_inconsistent:BTCUSD" in p for p in validate_anchor_inventory(bad))
    unknown = {asset: dict(entry) for asset, entry in valid.items()}
    unknown["BTCUSD"]["status"] = "bogus"
    assert any("anchor_inventory_unknown_status:BTCUSD" in p for p in validate_anchor_inventory(unknown))


def test_validate_inventory_requires_coverage_shape():
    inventory = {
        asset: {
            "asset": asset,
            "source_file": f"{asset}.csv",
            "status": "not_available",
            "source": "synthetic",
            "coverage": {},
        }
        for asset in ASSET_STEMS
    }
    problems = validate_anchor_inventory(inventory)
    assert any("anchor_inventory_invalid_coverage:BTCUSD" in p for p in problems)
