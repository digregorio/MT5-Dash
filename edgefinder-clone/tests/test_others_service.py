"""The five ``pages/others`` pages: capture + the measured live overlay.

The capture assertions live in ``test_others_reference.py``.  Here the subject is
the service contract and the divergence numbers: which cards have a live series,
which calendar events map to the release store *on their own date*, which
updates-log metrics have a durable source, and that the two generative pages
never claim a live model run when no key is configured.
"""
from __future__ import annotations

from pathlib import Path

import pytest

from api import others_service
from providers import ai_commentary

ROOT = Path(__file__).resolve().parents[1]
STORE = ROOT / "data" / "store"
# The gates test the versioned snapshots the suite actually reads (conftest
# freezes every store seam onto ``fixtures/``), not the live worker store.
HAS_DAILY = (ROOT / "fixtures" / "store_reference" / "daily_bars").exists()
HAS_RELEASES = (ROOT / "fixtures" / "releases_reference" / "store").exists()

needs_daily = pytest.mark.skipif(not HAS_DAILY, reason="the daily store is not present in this checkout")
needs_releases = pytest.mark.skipif(not HAS_RELEASES, reason="the release store is not present in this checkout")


# --- Market Heatmap -----------------------------------------------------------


@needs_daily
def test_the_market_heatmap_compares_53_of_the_54_cards() -> None:
    payload = others_service.market_heatmap()
    parity = payload["parity"]
    assert parity["cards"] == 54
    assert parity["compared"] == 53
    assert parity["missing"] == 1
    assert parity["proxy"] == 6
    # The overlay is pinned to the session the capture describes (21/10), so
    # these numbers no longer move when the worker appends a later bar.
    assert parity["matched"] == 6
    assert parity["median_abs_delta_pct"] == 0.19
    assert parity["max_abs_delta_pct"] == 2.14
    missing = [card["asset"] for card in payload["cards"] if card["reference_status"] == "missing"]
    assert missing == ["US10T"]


@needs_daily
def test_every_card_keeps_its_printed_fill_and_names_its_proxy() -> None:
    payload = others_service.market_heatmap()
    assert all(card["fill"] for card in payload["cards"])
    proxies = {card["asset"]: card["live"]["symbol"] for card in payload["cards"]
               if card["live"] and card["live"]["proxy"]}
    assert proxies == {
        "DAX": "GER40", "DOW": "US30", "GOLD": "GLD",
        "NIKKEI": "JPN225", "NASDAQ": "NAS100", "SPX500": "US500",
    }
    gold = next(card for card in payload["cards"] if card["asset"] == "GOLD")
    assert gold["live"]["sample_end"] == "2026-10-21"
    assert gold["live_tint"] == others_service.market_tint(gold["live"]["change_pct"])


def test_the_live_tint_is_the_clone_ramp_and_saturates_at_the_ends() -> None:
    assert others_service.market_tint(None) is None
    assert others_service.market_tint(2.5) == "#3f48cc"
    assert others_service.market_tint(0.4) == "#4682b4"
    assert others_service.market_tint(0.1) == "#AED6F1"
    assert others_service.market_tint(0) == "#797c80"
    assert others_service.market_tint(-0.1) == "#F5B7B1"
    assert others_service.market_tint(-1.0) == "#Ee6262"
    assert others_service.market_tint(-5.0) == "#e63607"


# --- Economic Calendar --------------------------------------------------------


@needs_releases
def test_the_calendar_maps_17_events_and_never_borrows_another_date() -> None:
    payload = others_service.economic_calendar()
    parity = payload["parity"]
    assert parity["days"] == 38
    assert parity["events"] == 44
    assert parity["mapped"] == 17
    # The UK CPI of 21/10 was the one store-pending row (REF-61); the regional
    # release sweep filled its actual (3.5, the print's own value), so the row
    # moved from store-pending to a full match.
    assert parity["match"] == 1
    assert parity["differs"] == 0
    assert parity["store_pending"] == 0
    assert parity["scheduled"] == 12
    assert parity["not_in_store"] == 31
    for day in payload["days"]:
        for event in day["events"]:
            if event["store"]:
                # The stored occurrence must be this event's day (the calendar
                # prints a local clock and the release store records UTC, so a
                # one-day window is allowed — never a different occurrence).
                assert abs(event["store"]["date_distance_days"]) <= 1
                assert event["store"]["observed_at"][:7] in {"2026-10", "2026-11"}


@needs_releases
def test_the_formerly_pending_uk_cpi_agrees_with_the_store() -> None:
    """REF-61 resolved: the 21/10 UK CPI now carries its store actual.

    At capture time the store had the forecast and the previous print but not
    the actual, so the row kept the *printed* actual beside the store forecast
    (never the store's emptiness over the print). The regional release sweep
    filled the actual with the same 3.5 the page prints, so every cell now
    agrees — the same row, one state further along.
    """
    payload = others_service.economic_calendar()
    day = next(day for day in payload["days"] if day["day"] == "10/21")
    event = next(event for event in day["events"] if event["event"] == "CPI y/y")
    assert event["store_key"] == "UK CPI YoY"
    assert event["store_status"] == "match"
    assert event["actual"] == "3.5%"
    assert event["store"]["actual"] == 3.5
    assert event["store"]["forecast"] == 3.4
    assert event["store"]["previous"] == 3.1
    assert event["cells"] == {"actual": True, "forecast": True, "previous": True}


def test_an_event_without_a_same_basis_series_is_not_guess_matched() -> None:
    assert others_service.calendar_key("CAD", "CPI m/m") is None
    assert others_service.calendar_key("GBP", "Annual Budget Release") is None
    assert others_service.calendar_key("USD", "Federal Funds Rate") == "Interest Rates (Fed Funds)"
    assert others_service.calendar_key("GBP", "Official Bank Rate") == "UK Interest Rates (BoE)"
    assert others_service.calendar_key("AUD", "Cash Rate") == "AU Interest Rates (RBA)"


# --- Data Updates Log ---------------------------------------------------------


@needs_daily
def test_the_updates_log_finds_a_live_source_for_14_of_the_18_metrics() -> None:
    """The 22/10 capture against the store as it stands (REF-62).

    One metric fewer than the capture-time 15: the "Economic calendar" metric's
    observation is the release store's own refresh stamp, which the regional
    release sweep overwrote *after* the capture — and the log answers as of the
    capture, so no observation at-or-before it exists anymore. That pair used
    to move on every release sweep; the suite now reads the release store from
    its versioned snapshot (``fixtures/releases_reference/store/``, D-27), so
    both counters are pinned to the snapshot's vintage — as are the printed
    rows and the sources behind the other seventeen.
    """
    payload = others_service.data_updates_log()
    parity = payload["parity"]
    assert parity["metrics"] == 18
    assert parity["with_live_source"] == 14
    assert parity["missing"] == 4
    assert parity["same_day"] == 0
    assert parity["behind"] == 5
    assert parity["stale"] == 9
    missing = {row["metric"] for row in payload["metrics"] if row["status"] == "missing"}
    assert missing == {"Carry trade scanner", "AI news feed", "AAII investor sentiment",
                       "Economic calendar"}


@needs_daily
def test_the_updates_log_shows_the_observation_date_not_the_ingestion_stamp() -> None:
    payload = others_service.data_updates_log()
    quotes = next(row for row in payload["metrics"] if row["metric"] == "Price quotes (all symbols)")
    assert quotes["last_update"].startswith("Oct 21, 2026")
    assert quotes["live"]["observed_date"] == "2026-10-21"
    assert quotes["age_days"] == 1
    assert quotes["status"] == "behind"
    cot = next(row for row in payload["metrics"] if row["metric"] == "COT data")
    assert cot["status"] == "stale"
    # The book's own newest report date, not the file's last row (D-38): the
    # 13/10 report is 9 days before the capture's day, not the 100 the
    # oldest-first row order used to report. The 20/10 report — published
    # 23/10, the day after the capture — is excluded by the publication cut,
    # so this answers 13/10 however late the suite runs; the exact age follows
    # the CFTC publication cycle, so the pin is the cycle bound the fix
    # guarantees and the bug (~100 days) cannot meet.
    assert cot["age_days"] <= 14


def test_the_updates_log_keeps_the_provider_error_verbatim() -> None:
    payload = others_service.data_updates_log()
    row = next(row for row in payload["metrics"] if row["metric"] == payload["provider_error_row"])
    assert row["until"] == "It seems our script didn't work this time, please contact our staff"
    assert payload["quotes_shown"] == 12 and payload["quotes_total"] == 54


# --- Geopolitical Risk Tracker ------------------------------------------------


def test_the_risk_page_serves_the_capture_and_declares_the_missing_feed() -> None:
    payload = others_service.geopolitical_risk()
    assert payload["live"] is None
    assert payload["status"] == "fixture"
    assert payload["distribution"] == {
        "points": 28, "min": 74.18, "max": 85.51, "mean": 80.11,
        "above_high_threshold": 28, "below_low_threshold": 0,
    }
    assert payload["ai"]["provider"]["enabled"] is False
    assert payload["ai"]["latest_run"] is None
    assert any("No free geopolitical-risk feed" in item for item in payload["limitations"])


# --- AI News Feed -------------------------------------------------------------


@needs_daily
def test_the_ai_page_prepares_twelve_live_movers_and_labels_the_run_fixture(monkeypatch, tmp_path) -> None:
    monkeypatch.setattr(ai_commentary, "STORE", tmp_path / "ai-news")
    payload = others_service.ai_news()
    assert payload["parity"]["asset_rows_printed"] == 24
    assert payload["parity"]["asset_rows_total"] == 54
    assert payload["parity"]["news_rows"] == 6
    assert payload["parity"]["movers_with_live"] == 12
    assert payload["ai"]["inputs"]["instruments"] == 12
    assert payload["ai"]["provider"]["enabled"] is False
    assert payload["ai"]["provider"]["status"] == "disabled"
    assert payload["ai"]["latest_run"] is None
    assert len(payload["ai"]["inputs"]["movers"]) == 12


# --- HTTP contract ------------------------------------------------------------


@pytest.fixture(scope="module")
def client():
    from fastapi.testclient import TestClient

    from api.main import app

    return TestClient(app)


@pytest.mark.parametrize("path", [
    "/api/others/market-heatmap",
    "/api/others/economic-calendar",
    "/api/others/data-updates-log",
    "/api/others/geopolitical-risk",
    "/api/others/ai-news",
])
def test_every_others_route_serves_its_capture(client, path) -> None:
    response = client.get(path)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["request_id"].startswith("req")
    assert body["status"] == "fixture"
    assert body["source"].startswith("pages/others/")
    assert body["captured_at"].startswith("2026-10-22T")


def test_the_ai_generation_is_503_without_a_key(client, monkeypatch, tmp_path) -> None:
    # One mover keeps the run keyed on the provider, not on the daily store, and
    # an empty store keeps a developer's generated run out of the assertion.
    monkeypatch.setattr(ai_commentary, "STORE", tmp_path / "ai_news")
    monkeypatch.setattr(others_service, "_ai_movers", lambda: [
        {"asset": "GOLD", "symbol": "GLD", "price": 379.0, "change_pct": 1.2}
    ])
    for path in ("/api/others/ai-news/generate", "/api/others/geopolitical-risk/generate"):
        response = client.post(path)
        assert response.status_code == 503, response.text
        assert "not_configured" in response.json()["detail"]


def test_generating_news_from_an_empty_store_is_409_not_a_provider_outage(client, monkeypatch, tmp_path) -> None:
    monkeypatch.setattr(ai_commentary, "STORE", tmp_path / "ai_news")
    monkeypatch.setattr(others_service, "_ai_movers", list)
    response = client.post("/api/others/ai-news/generate")
    assert response.status_code == 409, response.text
    assert "no live instrument move" in response.json()["detail"]
