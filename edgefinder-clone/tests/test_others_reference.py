"""The five ``pages/others`` captures are frozen value by value.

``scripts/extract_others_reference.py`` is the only writer of
``fixtures/others_reference``.  These tests are the lock: a changed page, a
reworded headline, a moved fill or a re-decoded chart point fails here instead
of silently drifting from the reference.
"""
from __future__ import annotations

import json
from pathlib import Path

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "others_reference"


def _fixture(slug: str) -> dict:
    return json.loads((FIXTURES / f"{slug}.json").read_text(encoding="utf-8"))


# --- Market Heatmap -----------------------------------------------------------


def test_the_market_heatmap_prints_all_fifty_four_cards() -> None:
    capture = _fixture("market-heatmap")
    assert capture["cards_total"] == 54
    assert len(capture["cards"]) == 54
    assert [card["asset"] for card in capture["cards"][:4]] == ["ETHEREUM", "DAX", "USOIL", "DOW"]
    # The export ends with the second grid's two index cards.
    assert [card["asset"] for card in capture["cards"][-2:]] == ["SPX500", "UK100"]
    first = capture["cards"][0]
    assert (first["price"], first["change"], first["change_pct"]) == ("56.43", "1.36", "2.47%")
    assert first["fill"] == "#3f48cc"


def test_the_market_heatmap_keeps_each_card_fill_and_the_ninety_axis() -> None:
    capture = _fixture("market-heatmap")
    assert capture["fills"] == ["#3f48cc", "#4682b4", "#797c80", "#AED6F1", "#Ee6262", "#F5B7B1", "#e63607"]
    assert capture["axis"]["ticks"] == [-1.5, -1.0, -0.5, 0.0, 0.5, 1.0, 1.5, 2.0, 2.5]
    assert capture["sort"] == {"column": "Daily Change %", "direction": "desc"}
    natgas = next(card for card in capture["cards"] if card["asset"] == "NATGAS")
    assert (natgas["change_pct"], natgas["fill"]) == ("-5.05%", "#e63607")
    # The fills are not monotone in the printed percentage — the note must say so.
    assert "#4682b4" in capture["fill_note"] and "#3f48cc" in capture["fill_note"]


def test_the_main_grid_is_sorted_and_the_second_component_is_not_part_of_it() -> None:
    capture = _fixture("market-heatmap")
    main = [card for card in capture["cards"] if card["grid"] == 0]
    secondary = [card for card in capture["cards"] if card["grid"] == 1]
    assert len(main) == 52 and len(secondary) == 2
    values = [card["change_pct_value"] for card in main]
    assert values == sorted(values, reverse=True)
    assert [card["asset"] for card in secondary] == ["SPX500", "UK100"]
    assert capture["grids"]["main"] == {"cards": 52, "sorted": "Daily Change % descending"}


# --- Economic Calendar --------------------------------------------------------


def test_the_calendar_prints_38_weekday_cards_and_44_events() -> None:
    capture = _fixture("economic-calendar")
    assert capture["days_total"] == 38
    assert capture["events_total"] == 44
    assert capture["weekday_headers"] == ["Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday"]
    assert capture["date_range"] == "Oct 18, 2026 - Nov 30, 2026"
    assert [card["day"] for card in capture["days"][:3]] == ["10/18", "10/19", "10/20"]


def test_the_calendar_marks_today_with_the_printed_yellow_border() -> None:
    capture = _fixture("economic-calendar")
    today = next(card for card in capture["days"] if card["day"] == "10/22")
    assert capture["today"] == "10/22"
    assert today["border"] == {"style": "solid", "color": "yellow", "width_px": 7}
    other = next(card for card in capture["days"] if card["day"] == "10/23")
    assert other["border"]["style"] == "hidden"
    assert {card["fill"] for card in capture["days"]} == {"#878bc1", "#ff8989"}


def test_the_calendar_events_keep_the_printed_values_and_tones() -> None:
    capture = _fixture("economic-calendar")
    events = [event for card in capture["days"] for event in card["events"]]
    first = events[0]
    assert first == {
        "time": "8:30am", "currency": "CAD", "event": "CPI m/m", "actual": "0.1%",
        "actual_tone": "negative", "expected": "0.2%", "previous": "-0.1%",
    }
    tones = [event["actual_tone"] for event in events]
    assert tones.count("negative") == 2 and tones.count("positive") == 1
    # A single time/currency header carries the following events (10/27 AUD).
    day = next(card for card in capture["days"] if card["day"] == "10/27")
    assert [event["event"] for event in day["events"]] == [
        "CPI m/m", "CPI y/y", "Trimmed Mean CPI m/m", "Official Cash Rate",
    ]
    assert {event["currency"] for event in day["events"][:3]} == {"AUD"}


# --- Data Updates Log ---------------------------------------------------------


def test_the_updates_log_prints_18_metrics_and_the_provider_error_verbatim() -> None:
    capture = _fixture("data-updates-log")
    assert len(capture["metrics"]) == 18
    first = capture["metrics"][0]
    assert first == {
        "metric": "US GDP growth QoQ", "last_update": "Oct 21, 2026, 8:00:21 AM",
        "frequency": "Daily", "since": "15 H, 04 min. ago", "until": "8:55:34",
    }
    assert capture["provider_error_row"] == "AAII investor sentiment"
    assert capture["provider_error_text"] == "It seems our script didn't work this time, please contact our staff"


def test_the_updates_log_prints_twelve_of_fifty_four_quotes() -> None:
    capture = _fixture("data-updates-log")
    assert capture["quotes_shown"] == 12
    assert capture["quotes_total"] == 54
    assert [(quote["asset"], quote["price"]) for quote in capture["quotes"][:2]] == [
        ("USOIL", "98.3700"), ("USDZAR", "16.3837"),
    ]
    assert capture["quotes"][0]["price_value"] == 98.37


# --- Geopolitical Risk Tracker ------------------------------------------------


def test_the_risk_series_is_decoded_from_the_plotted_circles() -> None:
    capture = _fixture("geopolitical-risk")
    assert capture["points_total"] == 28
    assert capture["thresholds"] == {"high": 70, "low": 30}
    assert capture["axis"]["ticks"] == [0, 20, 40, 60, 80, 100]
    bottom, top = capture["axis"]["bottom_px"], capture["axis"]["top_px"]
    for point in capture["points"]:
        assert abs(point["value"] - (bottom - point["y"]) / (bottom - top) * 100) < 0.01
    assert capture["points"][0]["value"] == 74.84
    assert capture["points"][12]["value"] == 85.51
    assert capture["points"][-1]["value"] == 81.18


def test_the_risk_axis_labels_are_the_fifteen_printed_dates() -> None:
    capture = _fixture("geopolitical-risk")
    labels = capture["axis_labels"]
    assert len(labels) == 15
    assert labels[0]["date"] == "Sep 22, 2026"
    assert labels[-1]["date"] == "Oct 20, 2026"
    assert capture["date_range"] == "Sep 22, 2026 - Oct 22, 2026"
    # The chart thins its labels: 15 dates for 28 points, never interpolated.
    assert "28" in capture["label_note"]


# --- AI News Feed -------------------------------------------------------------


def test_the_ai_feed_prints_24_of_54_asset_rows() -> None:
    capture = _fixture("ai-news-feed")
    assert len(capture["asset_rows"]) == 24
    assert capture["pagination"] == {"shown": 24, "total": 54}
    assert capture["asset_rows"][0]["asset"] == "GBPJPY"
    assert capture["asset_rows"][0]["test_score"] == 14
    assert capture["asset_rows"][-1]["asset"] == "AUDCAD"
    assert capture["asset_rows"][-1]["test_score"] == 1
    assert capture["summary_caption"] == "EdgeFinder AI Generated News Summary"
    assert (capture["selected_asset"], capture["selected_asset_count"]) == ("GOLD", 1)


def test_the_ai_feed_prints_six_market_items() -> None:
    capture = _fixture("ai-news-feed")
    assert len(capture["news_rows"]) == 6
    first = capture["news_rows"][0]
    assert first["headline"] == "Oil Prices Rebound Above $109 on Middle East Supply Risks"
    assert first["datetime"] == "Oct 21, 2026, 6:06:31 PM"
    assert first["body"].startswith("Brent crude rose about 0.8%")
