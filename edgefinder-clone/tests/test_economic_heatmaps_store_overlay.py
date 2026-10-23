"""Freeze the measured store overlay of the Economic Heatmaps.

The release store is live and untracked, so asserting its current contents would
break every refresh.  Instead ``scripts/snapshot_heatmap_store_overlay.py``
records, for one ``as_of`` day, the reading behind every mapped row and the
status/ranks the service derived from it.  These tests replay that fixture
through ``release_table()``:

* every mapped row has a recorded reading (a new store key must be recorded);
* each region reproduces the exact match/revised/vintage/unmapped/empty ranks;
* the aggregate counts are the measured ones (36 match, 15 revised, 2 newer,
  7 vintage,
  3 unmapped, 1 empty over 64 printed rows).

A change in the matching, precision or vintage rules fails here without
depending on today's store.  Re-record with:
``py scripts/snapshot_heatmap_store_overlay.py --as-of YYYY-MM-DD``.
"""
from __future__ import annotations

import json
from collections import Counter
from pathlib import Path

import pytest

from api import economic_heatmap_service as service

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "economic_heatmap_reference"
OVERLAY = FIXTURES / "store_overlay.json"
STATUSES = ("match", "revised", "vintage", "newer", "missing", "unmapped", "empty")


@pytest.fixture(scope="module")
def overlay() -> dict:
    assert OVERLAY.exists(), f"missing {OVERLAY}; run scripts/snapshot_heatmap_store_overlay.py"
    return json.loads(OVERLAY.read_text(encoding="utf-8"))


@pytest.fixture()
def replay(overlay, monkeypatch):
    """Make `_live` answer from the recorded readings, never from the store."""
    monkeypatch.setattr(service, "_live", lambda key, as_of: overlay["readings"].get(key))
    return overlay


def test_every_mapped_row_has_a_recorded_reading(overlay):
    for region in service.REGIONS:
        reference = json.loads((FIXTURES / f"{region.lower()}.json").read_text(encoding="utf-8"))
        for item in reference["indicators"]:
            key = service.store_key(region, item["indicator"])
            if key:
                assert key in overlay["readings"], (region, item["indicator"], key)


def test_the_recorded_overlay_reproduces_each_region_status_ranks(replay):
    for region, expected in replay["expected"].items():
        payload = service.release_table(region, as_of=replay["as_of"])
        assert payload["coverage"]["rows_with_store"] == expected["rows_with_store"], region
        assert payload["coverage"]["impact_pairs_verified"] == expected["impact_pairs_verified"], region
        for status in STATUSES:
            ranks = [row["rank"] for row in payload["rows"] if row["status"] == status]
            assert ranks == expected["ranks"][status], (region, status, ranks, expected["ranks"][status])


def test_the_frozen_aggregate_is_the_measured_one(replay):
    totals: Counter[str] = Counter()
    rows = 0
    for region in service.REGIONS:
        payload = service.release_table(region, as_of=replay["as_of"])
        rows += len(payload["rows"])
        totals.update(row["status"] for row in payload["rows"])
    assert rows == 64
    # revised 17 → 15 + newer 2 (CA rank 1, NZ rank 3): the classifier reads
    # ``newer`` before ``revised`` now — a store row that is a *later release*
    # than the printed one is not a revision of it (D-25).
    assert totals == Counter({"match": 36, "revised": 15, "newer": 2, "vintage": 7, "unmapped": 3, "empty": 1})
