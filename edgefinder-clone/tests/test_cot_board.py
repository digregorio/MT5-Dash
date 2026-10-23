"""Reference COT board contracts — hermetic, no network.

The four reference COT pages (Latest COT Report, COT Velocity, COT Trends, COT
Data History) are four views of one CFTC dataset. These tests pin the things
that made the earlier COT pages useless: the instrument set is the reference's
own 23 contracts (not the price catalog), every column is derived from the same
contract's own history, and a contract the source does not carry is reported as
missing rather than filled from a sibling.
"""
from __future__ import annotations

from datetime import date, timedelta

import pytest

from api import cot_service
from fastapi.testclient import TestClient

from api.main import app
from providers.cot import (
    CFTC_CONTRACT_MAP,
    NO_CFTC_REPORT,
    REFERENCE_COT_CODES,
    REFERENCE_COT_INSTRUMENTS,
    REFERENCE_COT_NAMES,
)

client = TestClient(app)

# The 23 instruments the reference "Latest COT Report" page lists, in its own
# order, with the values that page prints for the 2026-09-01 week.
REFERENCE_WEEK = {
    "NZD": (11300, 19321, 107274),
    "NASDAQ": (89434, 63544, 300314),
    "SILVER": (35403, 8664, 104362),
    "DOW": (26546, 9218, 86927),
    "CAD": (36262, 144405, 334800),
    "EUR": (203477, 228402, 864910),
    "AUD": (114105, 153511, 391924),
    "PLATINUM": (25692, 10692, 67810),
    "USOil": (332448, 202537, 1921211),
    "US10T": (562537, 1471812, 5277361),
    "Gold": (260485, 32361, 414993),
    "ZAR": (17497, 5590, 36349),
    # S&P 500 Consolidated (13874+), the reference's own SPX row.
    "SPX": (231701, 321072, 2079148),
    "NATGAS": (301642, 510553, 1807149),
    "COPPER": (119686, 38817, 283210),
    "CHF": (19912, 42788, 137301),
    "ETHEREUM": (22553, 20940, 24619),
    "GBP": (85386, 134961, 318450),
    "BTC": (16530, 15827, 19697),
    "USD": (28240, 11215, 50051),
    "NIKKEI": (6639, 3944, 31043),
    "RUSSELL": (63898, 135561, 425318),
    "JPY": (117169, 209396, 411882),
}


def _series(weeks: int = 20) -> dict[str, list[dict]]:
    """Synthetic weekly history for every reference contract, newest first."""
    start = date(2026, 9, 1)
    series: dict[str, list[dict]] = {}
    for index, name in enumerate(REFERENCE_COT_NAMES):
        long_base, short_base, oi_base = REFERENCE_WEEK[name]
        reports = []
        for week in range(weeks):
            # A deterministic, contract-specific drift so deltas differ from zero
            # and no two contracts share a change.
            drift = (index + 1) * 37 * week
            long_ = long_base + drift
            short = short_base - drift // 2
            reports.append({
                "report_date": (start - timedelta(weeks=week)).isoformat(),
                "contract": f"{name} TEST CONTRACT",
                "open_interest": oi_base + drift,
                "noncommercial_long": long_,
                "noncommercial_short": short,
                "noncommercial_net": long_ - short,
                "commercial_long": 1000,
                "retrieved_at": "2026-09-12T00:00:00+00:00",
            })
        series[REFERENCE_COT_CODES[name]] = reports
    return series


@pytest.fixture()
def board(monkeypatch):
    monkeypatch.setattr(cot_service, "_series", lambda weeks=cot_service._HISTORY_WEEKS: _series(weeks=40))
    cot_service.reset_cot_board_state()
    yield cot_service
    cot_service.reset_cot_board_state()


# --- the instrument set --------------------------------------------------------

def test_reference_set_is_the_one_the_page_lists():
    assert REFERENCE_COT_NAMES == (
        "NZD", "NASDAQ", "SILVER", "DOW", "CAD", "EUR", "AUD", "PLATINUM", "USOil",
        "US10T", "Gold", "ZAR", "SPX", "NATGAS", "COPPER", "CHF", "ETHEREUM",
        "GBP", "BTC", "USD", "NIKKEI", "RUSSELL", "JPY",
    )
    assert len(REFERENCE_COT_INSTRUMENTS) == 23


def test_every_reference_instrument_has_one_unique_cftc_code():
    codes = list(REFERENCE_COT_CODES.values())
    assert len(codes) == len(set(codes))
    assert all(code for code in codes)


def test_reference_codes_never_collide_with_the_price_catalog_map():
    """A COT instrument and a price instrument may share a code — as long as the
    code is right for both. What must never happen is a catalog symbol and a COT
    name pointing at *different* futures for the same underlying."""
    for name, code in REFERENCE_COT_INSTRUMENTS:
        if name in CFTC_CONTRACT_MAP:
            assert CFTC_CONTRACT_MAP[name] == code
    # And nothing the board lists may also be declared "no CFTC report".
    assert not (set(REFERENCE_COT_NAMES) & set(NO_CFTC_REPORT))


# --- Latest COT Report ---------------------------------------------------------

def test_board_reports_every_contract_with_the_eleven_reference_columns(board):
    payload = board.get_cot_board()
    assert payload["status"] == "live"
    assert payload["coverage"] == {"contracts": 23, "live": 23, "missing": 0, "reason": None}
    assert [column["key"] for column in payload["columns"]] == [
        "symbol", "long_contracts", "short_contracts", "delta_long", "delta_short",
        "long_pct", "short_pct", "net_pct_change", "net_position",
        "open_interest", "delta_open_interest",
    ]
    assert [column["label"] for column in payload["columns"]] == [
        "Symbol", "Long Contracts", "Short Contracts", "Δ Long Contracts",
        "Δ Short Contracts", "Long %", "Short %", "Net % Change", "Net Position",
        "Open Interest", "Δ Open Interest",
    ]


def test_board_derives_each_column_from_the_contracts_own_history(board):
    payload = board.get_cot_board()
    rows = {row["symbol"]: row for row in payload["rows"]}
    series = _series()
    for name, (long_, short, oi) in REFERENCE_WEEK.items():
        reports = series[REFERENCE_COT_CODES[name]]
        row = rows[name]
        assert row["long_contracts"] == long_
        assert row["short_contracts"] == short
        assert row["net_position"] == long_ - short
        assert row["long_pct"] == round(long_ / (long_ + short) * 100, 2)
        assert row["short_pct"] == round(short / (long_ + short) * 100, 2)
        assert row["open_interest"] == oi
        assert row["delta_long"] == long_ - reports[1]["noncommercial_long"]
        assert row["delta_short"] == short - reports[1]["noncommercial_short"]
        assert row["delta_open_interest"] == oi - reports[1]["open_interest"]
        previous_net = reports[1]["noncommercial_net"]
        # Net % Change is the move in the long share of the book, in p.p. —
        # verified on the reference print (AUD 43.68 vs 42.64 → +1.04; NZD
        # 56.78 vs 36.90 → +19.87), NOT the % move of the net position.
        previous_book = reports[1]["noncommercial_long"] + reports[1]["noncommercial_short"]
        expected = round(
            long_ / (long_ + short) * 100
            - reports[1]["noncommercial_long"] / previous_book * 100,
            2,
        )
        assert row["net_pct_change"] == expected
        # The net-based move survives under its own explicit name.
        assert row["net_pct_change_of_net"] == round(
            (row["net_position"] - previous_net) / abs(previous_net) * 100, 2
        )
        # Rows carry the publication Friday (report Tue + 3d), the date the
        # reference table labels (2026-09-01 report → "Sep 4" row date).
        assert row["published_date"] >= row["report_date"]


def test_net_change_semantics_match_the_reference_prints(board):
    """The two COT Data History prints pin the arithmetic end to end."""
    payload = board.get_cot_history("AUD", weeks=26)
    latest = payload["points"][-1]
    before = payload["points"][-2]
    assert latest["net_change"] == round(
        latest["long_contracts"] / (latest["long_contracts"] + latest["short_contracts"]) * 100
        - before["long_contracts"] / (before["long_contracts"] + before["short_contracts"]) * 100,
        2,
    )
    assert latest["delta_long"] == latest["long_contracts"] - before["long_contracts"]
    assert latest["delta_short"] == latest["short_contracts"] - before["short_contracts"]
    assert latest["net_position"] == latest["long_contracts"] - latest["short_contracts"]
    assert latest["long_pct"] + latest["short_pct"] == 100.0
    # Publication Friday for a Tuesday report: +3 days.
    assert latest["published_date"] > latest["date"]


def test_board_is_ordered_by_net_percent_change_descending(board):
    payload = board.get_cot_board()
    changes = [row["net_pct_change"] for row in payload["rows"]]
    assert changes == sorted(changes, reverse=True)
    assert all(change is not None for change in changes)


def test_board_carries_the_reference_colour_rule_per_column(board):
    payload = board.get_cot_board()
    tones = {column["key"]: column["tone"] for column in payload["columns"]}
    assert tones["symbol"] == "sign-net-pct"
    assert tones["net_pct_change"] == "sign-pct5"
    assert tones["net_position"] == "sign-solid"
    assert tones["long_contracts"] == "blue-relative"
    assert tones["short_contracts"] == "red-relative"
    assert tones["delta_long"] == "blue-minmax"
    assert tones["delta_short"] == "red-minmax"
    # Absolute scales name their own ceiling so the canvas never guesses one.
    scales = {column["key"]: column.get("scale_max") for column in payload["columns"]}
    assert scales["open_interest"] == 1_000_000
    assert scales["delta_open_interest"] == 100_000
    assert scales["long_pct"] == "column"


def test_a_contract_without_reports_is_missing_not_borrowed(monkeypatch):
    empty = _series()
    empty[REFERENCE_COT_CODES["Gold"]] = []
    monkeypatch.setattr(cot_service, "_series", lambda weeks=cot_service._HISTORY_WEEKS: empty)
    cot_service.reset_cot_board_state()
    try:
        payload = cot_service.get_cot_board()
    finally:
        cot_service.reset_cot_board_state()
    row = next(row for row in payload["rows"] if row["symbol"] == "Gold")
    assert row["status"] == "missing"
    assert row["long_contracts"] is None
    assert row["cftc_code"] == REFERENCE_COT_CODES["Gold"]
    assert payload["coverage"] == {"contracts": 23, "live": 22, "missing": 1, "reason": None}


# --- COT Velocity --------------------------------------------------------------

def test_velocity_uses_weekly_monthly_and_quarterly_windows(board):
    """Panels are the long-share delta (p.p.) at lags 1 / 4 / 11.

    Lag 11 for the "quarterly" panel is measured from the reference charts, not
    assumed: 13 reports misses the decoded bars by 2.4 p.p. on average while 11
    fits inside the chart's pixel resolution. The net-percent change (what the
    page does *not* plot) is a different, much larger number.
    """
    payload = board.get_cot_velocity()
    assert [panel["label"] for panel in payload["panels"]] == [
        "Weekly change", "Monthly change", "Quarterly change",
    ]
    rows = {row["symbol"]: row for row in payload["rows"]}
    reports = _series()[REFERENCE_COT_CODES["Gold"]]

    def share(report):
        return report["noncommercial_long"] / (
            report["noncommercial_long"] + report["noncommercial_short"]
        ) * 100

    def change(offset):
        return round(share(reports[0]) - share(reports[offset]), 2)

    assert rows["Gold"]["weekly_change"] == change(1)
    assert rows["Gold"]["monthly_change"] == change(4)
    assert rows["Gold"]["quarterly_change"] == change(11)
    # And it is emphatically not the % move of the net position.
    net_change = round(
        (reports[0]["noncommercial_net"] - reports[1]["noncommercial_net"])
        / abs(reports[1]["noncommercial_net"]) * 100, 2,
    )
    assert rows["Gold"]["weekly_change"] != net_change


def test_each_velocity_panel_is_ordered_by_its_own_change(board):
    payload = board.get_cot_velocity()
    for panel in payload["panels"]:
        values = [item["value"] for item in panel["values"]]
        assert values == sorted(values, reverse=True)
        assert len(values) == 23


# --- COT Trends / Data History -------------------------------------------------

def test_trends_defaults_to_the_reference_filter_selection(board):
    payload = board.get_cot_trends()
    assert payload["metric"] == "Long % over time"
    assert payload["selected"] == ["Gold", "USD", "NASDAQ", "EUR", "SPX", "JPY", "GBP"]
    assert payload["available"] == list(REFERENCE_COT_NAMES)


def test_trends_series_is_oldest_first_long_share(board):
    payload = board.get_cot_trends(["Gold"], weeks=13)
    contract = payload["contracts"][0]
    assert contract["symbol"] == "Gold"
    assert len(contract["points"]) == 13
    dates = [point["date"] for point in contract["points"]]
    assert dates == sorted(dates)
    # Oldest → newest, and the newest point is this contract's own latest share.
    long_, short, _ = REFERENCE_WEEK["Gold"]
    assert contract["points"][-1]["long_pct"] == round(long_ / (long_ + short) * 100, 2)


def test_history_returns_one_contracts_own_points(board):
    payload = board.get_cot_history("DOW", weeks=26)
    assert payload["symbol"] == "DOW"
    assert payload["weeks"] == 26
    dates = [point["date"] for point in payload["points"]]
    assert dates == sorted(dates)
    for point in payload["points"]:
        assert point["net_position"] == point["long_contracts"] - point["short_contracts"]
        total = point["long_contracts"] + point["short_contracts"]
        assert point["long_pct"] == round(point["long_contracts"] / total * 100, 2)


def test_history_rejects_a_contract_outside_the_reference_set(board):
    with pytest.raises(KeyError):
        board.get_cot_history("XAUUSD")


# --- HTTP contract -------------------------------------------------------------

def test_board_endpoints_serve_the_reference_shape(board):
    for path in ("/api/cot-board", "/api/cot-board/velocity", "/api/cot-board/trends"):
        response = client.get(path)
        assert response.status_code == 200, path
        payload = response.json()
        assert payload["status"] == "live"
        assert payload["source"].startswith("CFTC Commitments of Traders")

    history = client.get("/api/cot-board/history", params={"symbol": "Gold"})
    assert history.status_code == 200
    body = history.json()
    assert body["symbol"] == "Gold"
    assert body["available"] == list(REFERENCE_COT_NAMES)


def test_board_endpoints_reject_an_unknown_contract(board):
    assert client.get("/api/cot-board/history", params={"symbol": "XAUUSD"}).status_code == 404
    assert client.get("/api/cot-board/trends", params={"symbols": "GOLD"}).status_code == 404


def test_board_trends_accepts_a_selection(board):
    response = client.get("/api/cot-board/trends", params={"symbols": "Gold,JPY", "weeks": 8})
    assert response.status_code == 200
    payload = response.json()
    assert payload["selected"] == ["Gold", "JPY"]
    assert all(len(contract["points"]) == 8 for contract in payload["contracts"])
