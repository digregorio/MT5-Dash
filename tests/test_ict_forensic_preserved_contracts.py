"""Preserve behaviors that the revised forensic report explicitly refuted."""
import pytest

from services.storage.sqlite_store import SQLiteStore


def _zone(zone_id, status="active"):
    return {
        "zone_id": zone_id,
        "symbol": "X",
        "canonical_symbol": "X",
        "timeframe": "H1",
        "status": status,
        "time": "2026-01-01T00:00:00",
    }


@pytest.mark.parametrize("third_status", ["active", "mitigated", "partial"])
def test_retired_zone_contract_preserves_current_and_expires_missing(tmp_path, third_status):
    store = SQLiteStore(tmp_path / "ops.sqlite")
    store.upsert_zones([_zone("z1"), _zone("z2"), _zone("z3", third_status)])
    current_ids, retired_ids = {"z1"}, {"z2"}

    active = store.list_zones(symbol="X", timeframe="H1", status="active", limit=5000)
    invalidated_ids = {
        item["zone_id"] for item in active if item["zone_id"] in retired_ids
    }
    keep = current_ids | ({item["zone_id"] for item in active} - invalidated_ids)
    if invalidated_ids:
        store.mark_zones_missing("X", "H1", keep, status="invalidated")
    store.mark_zones_missing("X", "H1", current_ids, status="expired")

    statuses = {
        zone_id: store._rows("SELECT status FROM zones WHERE zone_id=?", (zone_id,))[0]["status"]
        for zone_id in ("z1", "z2", "z3")
    }
    assert keep == {"z1", "z3"}
    assert statuses == {"z1": "active", "z2": "invalidated", "z3": "expired"}


@pytest.mark.parametrize(
    ("kind", "expected", "rows"),
    [("IDEA_TARGET", [True, False, False], 1), ("PRICE_IN_ZONE", [True, True, True], 3)],
)
def test_lifecycle_uniqueness_does_not_forbid_recurring_generic_alerts(
    tmp_path, kind, expected, rows
):
    store = SQLiteStore(tmp_path / "ops.sqlite")
    alert = {"alert_key": "same-key", "type": kind}

    results = [store.append_alert(alert) for _ in range(3)]

    assert results == expected
    count = store._rows(
        "SELECT COUNT(*) AS n FROM alerts WHERE alert_key=? AND type=?",
        ("same-key", kind),
    )[0]["n"]
    assert count == rows
