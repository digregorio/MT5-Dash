"""Parity with the original COT pages, cell by cell, without the network.

The fixtures are frozen from the snapshots in ``pages/COT Data``
(``fixtures/cot_reference/pages.json`` — tables and texts — and ``charts.json``
— numbers decoded from the chart SVGs) plus the raw CFTC rows they describe
(``cftc_rows.json``). Recomputing the pages from those rows is the only honest
check that a divergence is a *derivation* bug and not a data-source mismatch.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from api import cot_service
from providers.cot import REFERENCE_COT_CODES, REFERENCE_COT_INSTRUMENTS

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "cot_reference"
PAGES = json.loads((FIXTURES / "pages.json").read_text(encoding="utf-8"))
CHARTS = json.loads((FIXTURES / "charts.json").read_text(encoding="utf-8"))
ROWS = json.loads((FIXTURES / "cftc_rows.json").read_text(encoding="utf-8"))["by_code"]

BOARD_COLUMNS = [
    "long_contracts", "short_contracts", "delta_long", "delta_short", "long_pct",
    "short_pct", "net_pct_change", "net_position", "open_interest", "delta_open_interest",
]

# The one date the original gets wrong: the 2026-09-15 report is labelled
# Sep 19 (a Saturday) instead of the publication Friday Sep 18. Documented in
# docs/COT_PARITY_PLAN.md §2 and deliberately not replicated.
KNOWN_REFERENCE_DATE_ANOMALY = "Sep 19, 2026"


def _page(marker: str) -> dict:
    return next(page for page in PAGES["pages"] if marker in page["file"])


def _board_reference() -> dict[str, list[str]]:
    page = _page("Latest COT Report")
    return {row[0]: row[1:] for row in page["rows"] if len(row) == 11}


def _number(text: str) -> float | None:
    cleaned = text.replace(",", "").replace("%", "")
    if cleaned.endswith("K"):
        return float(cleaned[:-1]) * 1000
    try:
        return float(cleaned)
    except ValueError:
        return None


@pytest.fixture()
def board(monkeypatch):
    series = {code: list(rows) for code, rows in ROWS.items()}
    monkeypatch.setattr(cot_service, "_series", lambda weeks=cot_service._HISTORY_WEEKS: series)
    cot_service.reset_cot_board_state()
    yield cot_service
    cot_service.reset_cot_board_state()


def test_the_spx_row_is_the_consolidated_contract():
    """The 2026-10-13 print (224,888 / 367,597 / 1,948,056) is 13874+, not the
    e-mini 13874A (224,804 / 365,799 / 1,931,607)."""
    assert REFERENCE_COT_CODES["SPX"] == "13874+"
    row = ROWS["13874+"][0]
    assert (row["noncommercial_long"], row["noncommercial_short"], row["open_interest"]) == (
        224888, 367597, 1948056,
    )


def test_every_board_cell_matches_the_reference(board):
    payload = board.get_cot_board()
    rows = {row["symbol"]: row for row in payload["rows"]}
    reference = _board_reference()
    assert set(rows) == set(reference)
    mismatches = []
    for symbol, cells in reference.items():
        for key, text in zip(BOARD_COLUMNS, cells):
            want = _number(text)
            got = rows[symbol].get(key)
            if want is None:
                continue
            # Open Interest prints in whole thousands on the page, so the
            # comparison allows the rounding the reference itself applies.
            tolerance = 500 if key == "open_interest" else 0.01
            if got is None or abs(got - want) > tolerance:
                mismatches.append(f"{symbol}.{key}: page {text} vs clone {got}")
    assert not mismatches, mismatches


def test_board_order_matches_the_reference_sort(board):
    payload = board.get_cot_board()
    assert [row["symbol"] for row in payload["rows"]] == list(_board_reference())


def test_board_chart_is_a_full_height_long_short_stack_by_long_share(board):
    payload = board.get_cot_board()
    chart = payload["chart"]
    symbols = [row["symbol"] for row in chart["rows"]]
    assert symbols[0] == "GBP" and symbols[-1] == "Gold"
    shares = [row["long_pct"] for row in chart["rows"]]
    assert shares == sorted(shares)
    # 100 % stacked: long + short fill the full bar for every contract, and
    # there is no contract-count axis to scale (the reference has none either).
    assert "axis_max" not in chart
    for row in chart["rows"]:
        assert abs((row["long_pct"] or 0) + (row["short_pct"] or 0) - 100) < 0.01
    assert [series["label"] for series in chart["series"]] == ["Long", "Short"]


def test_velocity_matches_the_decoded_bars(board):
    """The panels are the long-share delta at lags 1 / 4 / 11, not % of net."""
    payload = board.get_cot_velocity()
    clone = {panel["key"]: {item["symbol"]: item["value"] for item in panel["values"]}
             for panel in payload["panels"]}
    missing = {"ETHEREU…": "ETHEREUM"}  # the SVG clips long labels
    mismatches = []
    loose = []
    for panel, key in zip(CHARTS["velocity"], ("weekly_change", "monthly_change", "quarterly_change")):
        for item in panel["values"]:
            symbol = missing.get(item["symbol"], item["symbol"])
            got = clone[key].get(symbol)
            # Decoded pixel values carry ~0.15 p.p. of chart rounding; two cells
            # sit further out because the reference's own weekly series has a
            # gap that shifts NATGAS/COPPER by one report (documented in
            # docs/COT_PARITY_PLAN.md §2). A wrong formula misses by hundreds.
            error = abs((got if got is not None else 1e9) - item["value"])
            if error > 0.2:
                loose.append(f"{key}.{symbol}: page {item['value']} vs clone {got} ({error:.2f})")
            if error > 0.5:
                mismatches.append(f"{key}.{symbol}: page {item['value']} vs clone {got}")
    assert not mismatches, mismatches
    assert len(loose) <= 2, loose


def test_velocity_panels_carry_their_own_colour_and_ticks(board):
    payload = board.get_cot_velocity()
    assert [(panel["label"], panel["color"]) for panel in payload["panels"]] == [
        ("Weekly change", "#ef6261"),
        ("Monthly change", "#bdbdbd"),
        ("Quarterly change", "#669df6"),
    ]
    assert payload["panels"][0]["ticks"] == [-10, -5, 0, 5, 10, 15]
    assert payload["panels"][1]["ticks"] == [-40, -30, -20, -10, 0, 10]
    assert payload["panels"][2]["ticks"] == [-20, -10, 0, 10, 20, 30]


def test_history_reproduces_the_visible_rows(board):
    payload = board.get_cot_history("USD")
    page_rows = [row for row in _page("COT Data History")["rows"] if len(row) == 9]
    by_date = {cot_service.published_date(point["date"]): point for point in payload["points"]}
    mismatches = []
    for cells in page_rows:
        label = cells[0]
        if label == KNOWN_REFERENCE_DATE_ANOMALY:
            continue
        point = by_date.get(_iso(label))
        if point is None:
            mismatches.append(f"{label}: row missing")
            continue
        want = {
            "net_change": _number(cells[1]),
            "long_contracts": _number(cells[2]),
            "short_contracts": _number(cells[3]),
            "delta_long": _number(cells[4]),
            "delta_short": _number(cells[5]),
            "long_pct": _number(cells[6]),
            "short_pct": _number(cells[7]),
            "net_position": _number(cells[8]),
        }
        for key, value in want.items():
            if value is not None and abs((point.get(key) or 0) - value) > 0.011:
                mismatches.append(f"{label}.{key}: page {cells} vs clone {point.get(key)}")
    assert not mismatches, mismatches


def test_history_uses_the_reference_window_and_axis(board):
    payload = board.get_cot_history("USD")
    assert payload["window"]["filter_start"] == "2025-04-01"
    assert payload["window"]["end"] == "2026-10-16"
    assert payload["chart"]["axis_max_contracts"] == 60000
    assert [tick["label"] for tick in payload["chart"]["series"]] == ["Long Positions", "Short Positions", "Long %"]
    # The frozen snapshot only carries 20 weeks, so the first point is the
    # oldest row on/after the filter start rather than Apr 2025 itself.
    assert payload["points"][0]["published_date"] >= "2025-04-04"
    assert payload["points"][-1]["published_date"] == "2026-10-16"


def test_trends_plots_the_reference_twelve_weeks_and_colours(board):
    payload = board.get_cot_trends()
    assert payload["weeks"] == 12
    now = payload["contracts"]
    assert [contract["symbol"] for contract in now] == [
        "Gold", "USD", "NASDAQ", "JPY", "EUR", "SPX", "GBP",
    ]
    assert [contract["color"] for contract in now] == [
        "#ffb300", "#ffccbc", "#ffecb3", "#c8e6c9", "#5c6bc0", "#e1bee7", "#e57373",
    ]
    for contract in now:
        assert len(contract["points"]) == 12


def test_trends_carries_the_publication_dates_the_x_axis_plots(board):
    """The reference x-axis starts at Jul 31 (the Friday the 28/07 report came
    out), not at Jul 28 — every point must carry its publication date."""
    payload = board.get_cot_trends()
    points = payload["contracts"][0]["points"]
    assert points[0]["date"] == "2026-07-28"
    assert points[0]["published_date"] == "2026-07-31"
    assert points[-1]["published_date"] == "2026-10-16"
    assert all(point["published_date"] for point in points)


def test_trends_reproduces_the_decoded_weekly_values(board):
    """The 12 weekly values per contract are the chart's own, not a proxy.

    Each line of "COT Trends (Long % over time)" is a right-angle step through
    12 weekly points: 23 path vertices, where the even ones are the points
    themselves. ``scripts/decode_cot_charts.py`` reads every vertex and dates
    it from the x-axis labels; the decoded values then land exactly on the
    clone's ``long_pct`` (measured error 0.00 p.p. across all 84 points, so the
    0.1 below is half a rounding step of pixel slack, not a looser rule).

    The one date that cannot match is the report of 15/09: the reference plots
    it at Sep 19 (a Saturday) instead of the publication Friday Sep 18 — its
    own mislabel, documented in docs/COT_PARITY_PLAN.md §2 and already excluded
    in the History test above.
    """
    payload = board.get_cot_trends()
    reference = {line["label"]: line for line in CHARTS["trends"]["lines"]}
    mismatches = []
    for contract in payload["contracts"]:
        line = reference[contract["symbol"]]
        assert len(line["values"]) == line["points"] == 23
        weekly = line["weekly"]
        if len(weekly) != len(contract["points"]):
            mismatches.append(f"{contract['symbol']}: chart {len(weekly)} points vs clone {len(contract['points'])}")
            continue
        for row, point in zip(weekly, contract["points"]):
            expected_date = "2026-09-19" if point["date"] == "2026-09-15" else point["published_date"]
            if row["date"] != expected_date:
                mismatches.append(f"{contract['symbol']}: chart {row['date']} vs clone {expected_date}")
            if abs(row["value"] - point["long_pct"]) > 0.1:
                mismatches.append(
                    f"{contract['symbol']} {row['date']}: chart {row['value']} vs clone {point['long_pct']}")
    assert not mismatches, mismatches


def test_header_stamps_are_the_publication_friday_at_1610_et(board):
    payload = board.get_cot_board()
    assert payload["last_update"].startswith("2026-10-16T16:10:31")
    assert payload["last_update"].endswith("-04:00")  # EDT on Oct 16
    assert payload["next_update"]["at"].startswith("2026-10-23T16:10:31")


def _iso(label: str) -> str:
    from datetime import datetime

    return datetime.strptime(label, "%b %d, %Y").date().isoformat()
