"""Technical Scanners: captured matrices frozen, live overlay declared.

The two captures publish their values (the momentum matrix as DOM cells, the
volatility bars through the chart's accessibility table).  The service must
serve them unchanged, map the chart's thinned labels to bars, and report the
live comparison per cell without inventing a printed value.
"""
from __future__ import annotations

import json
from datetime import datetime, timedelta
from pathlib import Path

import pytest

from api import technical_scanners_service as service

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "fixtures" / "technical_scanners_reference"
# The gate tests the versioned snapshot the suite actually reads (conftest
# freezes every store seam onto ``fixtures/``), not the live worker store.
STORE = ROOT / "fixtures" / "store_reference" / "daily_bars" / "NZDUSD.json"


def _fixture(slug: str) -> dict:
    return json.loads((FIXTURES / f"{slug}.json").read_text(encoding="utf-8"))


def _series(bars: int = 300) -> list[tuple[datetime, float]]:
    start = datetime(2025, 1, 1)
    rows, value = [], 100.0
    for index in range(bars):
        value *= 0.99 if index % 13 == 0 else 1.0012
        rows.append((start + timedelta(days=index), round(value, 4)))
    return rows


@pytest.fixture
def offline(monkeypatch: pytest.MonkeyPatch) -> list[tuple[datetime, float]]:
    rows = _series()
    monkeypatch.setattr(
        service.history_store, "daily_sample",
        lambda symbol, min_rows=30, before=None: {"rows": rows, "source": "test"},
    )
    return rows


def test_the_momentum_capture_is_frozen() -> None:
    fixture = _fixture("momentum-heatmap")
    assert fixture["source"].endswith("Momentum Heatmap (22_10_2026 03：18：39).html")
    assert fixture["captured_at"] == "2026-10-22T03:18:39"
    assert len(fixture["rows"]) == 24
    assert fixture["columns"][0] == "Asset"
    # The export prints the volatility header over the asset column.
    assert fixture["printed_headers"][0] == "Recent volatility"
    assert "instead of 'Asset'" in fixture["header_note"]
    for row in fixture["rows"]:
        assert row["asset"]
        assert row["volatility"] in {"Low", "Normal", "High"}
        assert row["avg_move"].endswith("%") and row["avg_move_pct"] is not None
        assert set(row["sma"]) == {"20", "50", "100", "200"}
        assert set(row["sma"].values()) <= {"Bullish", "Bearish", "Neutral"}
        assert row["fills"]["20"] in {"rgb(63,72,204)", "rgb(239,98,97)", "transparent"}


def test_the_volatility_capture_maps_its_thinned_labels() -> None:
    fixture = _fixture("volatility-heatmap")
    assert fixture["captured_at"] == "2026-10-22T03:21:52"
    assert fixture["bars_total"] == 50 == len(fixture["bars"])
    assert fixture["labelled"] == 25 and fixture["unlabelled"] == 25
    values = [bar["value"] for bar in fixture["bars"]]
    assert values == sorted(values)
    assert values[0] == 39.79 and values[-1] == 148.26
    assert fixture["axis"] == {"min": 0, "max": 160, "ticks": [0, 20, 40, 60, 80, 100, 120, 140, 160]}
    assert fixture["thresholds"]["normal_band"] == [75, 125]
    labelled = {item["label"]: item["bar_index"] for item in fixture["label_mapping"]}
    assert len(labelled) == 25
    assert labelled["NZDCAD"] == 0 and labelled["COPPER"] == 2 and labelled["EURGBP"] == 48
    assert all(item["bar_index"] % 2 == 0 for item in fixture["label_mapping"])
    assert all(item["offset_px"] < 5 for item in fixture["label_mapping"])
    assert fixture["bars"][1]["label"] is None  # the export thins every second bar


def test_the_momentum_page_serves_the_print_and_the_live_overlay(offline) -> None:
    fixture = _fixture("momentum-heatmap")
    payload = service.momentum_heatmap()
    assert payload["captured_at"] == fixture["captured_at"]
    assert payload["printed_headers"] == fixture["printed_headers"]
    assert len(payload["rows"]) == 24
    for printed, row in zip(fixture["rows"], payload["rows"]):
        assert row["asset"] == printed["asset"]
        assert row["volatility"] == printed["volatility"]
        assert row["avg_move"] == printed["avg_move"]
        assert row["sma"] == printed["sma"]
        assert row["fills"] == printed["fills"]
        assert set(row["cells"]) == {"avg_move", "20", "50", "100", "200"}
    # US10T has no instrument in the daily store: declared, never zeroed.
    us10 = next(row for row in payload["rows"] if row["asset"] == "US10T")
    assert us10["symbol"] is None and us10["live"] is None
    assert us10["reference_status"] == "missing"
    assert set(us10["cells"].values()) == {"missing"}
    assert payload["parity"]["missing"] == 1
    assert payload["parity"]["compared"] == 23


def test_the_momentum_comparison_is_cell_by_cell(offline) -> None:
    payload = service.momentum_heatmap()
    for row in payload["rows"]:
        if row["live"] is None:
            continue
        assert row["live"]["symbol"]
        assert row["live"]["avg_move_pct"] is not None
        assert set(row["live"]["sma"]) == {"20", "50", "100", "200"}
        assert set(row["cells"].values()) <= {"match", "differs"}
        assert row["reference_status"] in {"match", "differs"}
    parity = payload["parity"]
    assert parity["cells_compared"] == parity["compared"] * 5
    assert 0 <= parity["cells_matched"] <= parity["cells_compared"]
    assert parity["avg_move"]["compared"] == 23


def test_the_volatility_page_serves_all_fifty_bars(offline) -> None:
    fixture = _fixture("volatility-heatmap")
    payload = service.volatility_heatmap()
    assert payload["captured_at"] == fixture["captured_at"]
    assert payload["series_label"] == "7 day avg volatility / 90 day avg volatility"
    assert len(payload["bars"]) == 50
    for printed, bar in zip(fixture["bars"], payload["bars"]):
        assert bar["index"] == printed["index"]
        assert bar["value"] == printed["value"]
        assert bar["label"] == printed["label"]
    unlabelled = [bar for bar in payload["bars"] if not bar["label"]]
    assert len(unlabelled) == 25
    assert all(bar["status"] == "not-labelled" and bar["live"] is None for bar in unlabelled)
    assert payload["parity"]["compared"] == 25
    assert payload["parity"]["missing"] == 0
    assert payload["distribution"]["captured_min"] == 39.79
    assert payload["distribution"]["captured_max"] == 148.26
    assert payload["distribution"]["below_normal_band"] == 9
    assert payload["distribution"]["inside_normal_band"] == 36
    assert payload["distribution"]["above_normal_band"] == 5


def test_the_live_volatility_ratio_is_the_documented_mean(offline) -> None:
    payload = service.volatility_heatmap()
    closes = [close for _, close in _series()]
    moves = [abs(closes[index] / closes[index - 1] - 1) for index in range(1, len(closes))]
    expected = round(sum(moves[-7:]) / 7 / (sum(moves[-90:]) / 90) * 100, 2)
    first = next(bar for bar in payload["bars"] if bar["label"] == "NZDCAD")
    assert first["live"]["ratio_pct"] == expected
    assert first["live"]["sample_end"] == "2025-10-27"  # 300 sessions from 2025-01-01
    assert isinstance(payload["parity"]["rank_correlation"], float)


def test_a_missing_series_is_never_a_zero(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(service.history_store, "daily_sample",
                        lambda symbol, min_rows=30, before=None: None)
    momentum = service.momentum_heatmap()
    assert momentum["parity"]["compared"] == 0
    assert all(row["live"] is None for row in momentum["rows"])
    assert all(row["reference_status"] == "missing" for row in momentum["rows"])

    volatility = service.volatility_heatmap()
    assert volatility["parity"]["compared"] == 25
    assert volatility["parity"]["missing"] == 25
    assert volatility["parity"]["rank_correlation"] is None
    assert all(bar["live"] is None for bar in volatility["bars"] if bar["label"])


@pytest.mark.skipif(not STORE.exists(), reason="the daily store is not present in this checkout")
def test_the_store_measurement_against_the_captures() -> None:
    """The measurement recorded in docs/PARITY_REGISTER.md (REF-58/59)."""
    momentum = service.momentum_heatmap()
    assert momentum["parity"]["compared"] == 23
    assert momentum["parity"]["missing"] == 1
    assert momentum["parity"]["avg_move"] == {"compared": 23, "matched": 0}
    assert momentum["parity"]["sma"] == {
        "20": {"compared": 23, "matched": 22},
        "50": {"compared": 23, "matched": 13},
        "100": {"compared": 23, "matched": 19},
        "200": {"compared": 23, "matched": 20},
    }
    assert momentum["parity"]["cells_matched"] == 74
    assert momentum["parity"]["cells_compared"] == 115

    volatility = service.volatility_heatmap()
    assert volatility["parity"] == {
        "bars": 50, "labelled": 25, "unlabelled": 25,
        "compared": 25, "matched": 2, "missing": 0, "rank_correlation": 0.808,
    }
