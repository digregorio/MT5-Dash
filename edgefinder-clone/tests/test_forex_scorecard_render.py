"""Render the Forex Scorecard canvas from the reference's own Top Setups rows.

The reference page is the pair's Top Setups row grouped into six cards
(tests/test_forex_scorecard_reference.py). This test drives the clone's whole
chain with the reference's inputs — the 22/10 06:18 Top Setups matrix as the
shared table, the 16/10 Latest COT Report books, the page's own 30-day score
series and volatility prints — through ``api.fx_scorecard_service`` and the
real JSX (Vite's SSR loader), then compares the markup with the 29 captures of
the 13:43 Forex Scorecard. Release-driven cards must match on every pair; the
trend and crowd columns moved between the two exports, and those counts are
pinned so a regression in either direction shows.
"""
from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "render_forex_scorecard.mjs"
REFERENCE = json.loads((ROOT / "fixtures" / "forex_scorecard_reference" / "forex_scorecard.json").read_text(encoding="utf-8"))
MATRIX = json.loads((ROOT / "fixtures" / "contracts" / "v1" / "top_setups_reference_2026-10-22T0618.json").read_text(encoding="utf-8"))
COT_PAGES = json.loads((ROOT / "fixtures" / "cot_reference" / "pages.json").read_text(encoding="utf-8"))

KEYS = ("trend", "seasonality", "cot", "crowd", "gdp", "mpmi", "spmi", "retail", "cnsmr",
        "cpi", "ppi", "pce", "rates", "nfp", "urate", "claims", "adp", "jolts")
CARD_ORDER = ("technical", "cot", "sentiment", "eco", "jobs", "inflation")
TITLES = ("Technical Signal", "Institutional Activity (COT)", "Sentiment Bias",
          "Eco Growth Comparison", "Jobs Market Comparison", "Inflation Data Comparison")
COMPUTED_AT = "2026-10-22T11:43:57+00:00"  # the captures' "data last updated" (13:43:57 local)
SERVED_AT = "2026-10-22T11:44:26+00:00"    # GBPJPY's UTC TIME cell


def _pct(text: str) -> float:
    return float(str(text).replace("%", "").replace(",", ""))


def _cot_books() -> dict[str, dict]:
    board = next(page for page in COT_PAGES["pages"] if "Latest COT Report" in page["file"])
    return {row[0]: {"symbol": row[0], "long_pct": _pct(row[5]), "short_pct": _pct(row[6]),
                     "net_pct_change": _pct(row[7]), "report_date": "2026-10-13", "published_date": "2026-10-16"}
            for row in board["rows"] if len(row) == 11}


def _table() -> dict:
    books = _cot_books()
    rows = []
    for symbol in MATRIX["display_order"]:
        if symbol not in REFERENCE["symbols"]:
            continue
        marks = MATRIX["rows"][symbol]
        cells = {key: {"value": marks[key], "tone": "bull" if marks[key] > 0 else "bear" if marks[key] < 0 else "neutral",
                       "note": f"{key}: the 22/10 06:18 Top Setups capture"} for key in KEYS}
        rows.append({
            "symbol": symbol, "asset_class": "forex", "score": marks["score"], "bias": marks["bias"],
            "status": "fixture", "cells": cells,
            "inputs": {"legs": {"base": symbol[:3], "quote": symbol[3:]},
                       "cot": {"base": books.get(symbol[:3]), "quote": books.get(symbol[3:])},
                       "crowd": None},
        })
    return {"rows": rows, "computed_at": COMPUTED_AT, "stale": False}


def _history(symbol: str) -> list[dict]:
    series = REFERENCE["symbols"][symbol]["score_history"]
    return [{"symbol": symbol, "score": 0.0, "reference_score": value, "calculated_at": f"{day}T20:00:00+00:00"}
            for day, value in zip(series["dates"], series["values"])]


def _volatility(symbol: str) -> dict:
    printed = REFERENCE["symbols"][symbol]["volatility"]
    return {"symbol": symbol, "status": "live", "sample_end": "2026-10-21", "band": printed["band"],
            "avg_move_7d_pct": _pct(printed["avg_move_7d"]), "avg_move_90d_pct": _pct(printed["avg_move_90d"]),
            "ratio_pct": None, "seven_day_above": printed["seven_day_bg"] == "rgb(63,72,204)",
            "method": "The capture's own prints."}


def _rgb(hex_colour: str) -> str:
    value = hex_colour.lstrip("#")
    return "rgb({},{},{})".format(*(int(value[index:index + 2], 16) for index in (0, 2, 4)))


def _fraction(gauge: dict) -> float:
    background, arc = gauge["circles"][0], (gauge["circles"] + [None])[1]
    circumference = background["dasharray"]
    track = circumference - background["dashoffset"]
    return 0.0 if arc is None else (circumference - arc["dashoffset"]) / track


@pytest.fixture(scope="module")
def rendered(tmp_path_factory):
    node = shutil.which("node")
    assert node, "node is required to render the React page (frontend toolchain missing)"
    from _pytest.monkeypatch import MonkeyPatch

    from api import fx_scorecard_service, technical_scanners_service

    table = _table()
    patch = MonkeyPatch()
    patch.setattr(fx_scorecard_service.history_store, "read_score_history", lambda symbol, limit=60: _history(symbol))
    patch.setattr(technical_scanners_service, "realized_volatility", lambda symbol, before=None: _volatility(symbol))
    directory = tmp_path_factory.mktemp("forex_scorecard_packs")
    payloads = {}
    try:
        for row in table["rows"]:
            fx = fx_scorecard_service.fx_scorecard(row["symbol"], table)
            payloads[row["symbol"]] = fx
            pack = {"symbol": row["symbol"], "generated_at": SERVED_AT, "retrieved_at": "2026-10-21T16:00:00+00:00",
                    "fx_scorecard": fx}
            (directory / f"{row['symbol']}.json").write_text(json.dumps(pack), encoding="utf-8")
        (directory / "XAUUSD.json").write_text(json.dumps({"symbol": "XAUUSD", "generated_at": SERVED_AT,
                                                           "fx_scorecard": None}), encoding="utf-8")
    finally:
        patch.undo()
    completed = subprocess.run([node, str(SCRIPT), str(directory)], cwd=ROOT, capture_output=True,
                               text=True, encoding="utf-8", timeout=240)
    assert completed.returncode == 0, completed.stderr
    pages = json.loads(completed.stdout)
    return {"pages": pages, "payloads": payloads, "table": table}


def test_every_pair_renders_its_six_cards_from_its_own_row(rendered) -> None:
    rows = {row["symbol"]: row for row in rendered["table"]["rows"]}
    assert len(rows) == 29
    for symbol, row in rows.items():
        page = rendered["pages"][symbol]
        assert [card["title"] for card in page["headlines"]] == list(TITLES), symbol
        marks = {key: row["cells"][key]["value"] for key in KEYS}
        groups = {card: sum(marks[key] for key in columns)
                  for card, columns in REFERENCE_GROUPS.items()}
        words = [("Bullish" if groups[card] > 0 else "Bearish" if groups[card] < 0 else "Neutral") for card in CARD_ORDER]
        assert [card["word"] for card in page["headlines"]] == words, symbol
        # Gauge 0 is the EdgeFinder Bias: the row's score, the sum of the six cards.
        assert [gauge["value"] for gauge in page["gauges"]] == [str(row["score"])] + [str(groups[card]) for card in CARD_ORDER]
        assert sum(groups.values()) == row["score"], symbol
        assert page["bias"]["word"] == row["bias"], symbol


REFERENCE_GROUPS = {
    "technical": ("trend", "seasonality"), "cot": ("cot",), "sentiment": ("crowd",),
    "eco": ("gdp", "mpmi", "spmi", "retail", "cnsmr"), "jobs": ("nfp", "urate", "claims", "jolts", "adp"),
    "inflation": ("cpi", "ppi", "pce", "rates"),
}


def test_the_release_driven_cards_reproduce_the_reference_page(rendered) -> None:
    """COT, growth, jobs and inflation did not move between the 06:18 matrix and
    the 13:43 page: rendered from the matrix row, the clone prints the page's own
    word, gauge value, arc fill and ring colours on all 29 pairs."""
    equal = {card: 0 for card in CARD_ORDER}
    for symbol, printed in REFERENCE["symbols"].items():
        page = rendered["pages"][symbol]
        for index, card in enumerate(CARD_ORDER):
            reference = printed["cards"][card]
            gauge = page["gauges"][index + 1]
            if gauge["value"] != str(reference["value"]):
                continue
            equal[card] += 1
            assert page["headlines"][index]["word"] == reference["word"], (symbol, card)
            assert abs(_fraction(gauge) - reference["fraction"]) <= 0.0006, (symbol, card, _fraction(gauge))
            assert [_rgb(circle["stroke"]) for circle in gauge["circles"]][:1] == [reference["background"]], (symbol, card)
            if len(gauge["circles"]) > 1:
                assert _rgb(gauge["circles"][1]["stroke"]) == reference["arc"], (symbol, card)
    assert equal == {"technical": 21, "cot": 29, "sentiment": 21, "eco": 29, "jobs": 29, "inflation": 29}


def test_the_bias_gauge_reproduces_the_page_where_its_six_cards_do(rendered) -> None:
    same = 0
    for symbol, printed in REFERENCE["symbols"].items():
        page = rendered["pages"][symbol]
        if page["gauges"][0]["value"] != str(printed["bias"]["value"]):
            continue
        same += 1
        bias = page["gauges"][0]
        assert abs(_fraction(bias) - printed["bias"]["fraction"]) <= 0.0006, symbol
        assert _rgb(bias["circles"][0]["stroke"]) == printed["bias"]["background"], symbol
        assert page["bias"]["word"] == printed["bias"]["word"], symbol
        # The bias gauge is the thicker ring (r 47.5, stroke 25), the cards r 50.
        assert bias["circles"][0]["radius"] == 47.5 and page["gauges"][1]["circles"][0]["radius"] == 50
    # The 15 pairs whose technical and crowd marks held between the exports, plus
    # GBPCHF, whose technical +1 and crowd −1 moves cancel (9 on both).
    assert same == 16


def test_the_sub_rows_are_the_signs_of_the_row_marks(rendered) -> None:
    from api.fx_scorecard_service import SUBROW_LABELS

    tables = {"technical": "Technical Signal readings", "eco": "Eco growth readings",
              "jobs": "Jobs market readings", "inflation": "Inflation readings"}
    compared = matched = 0
    misses = []
    for symbol, printed in REFERENCE["symbols"].items():
        page = rendered["pages"][symbol]
        for card, caption in tables.items():
            rows = page["tables"][caption]
            # The clone prints the caption the reference stacks over each label;
            # the label underneath is the reference's own row label.
            assert [row["label"] for row in rows] == [caption_text for _, _, caption_text in SUBROW_LABELS[card]]
            assert [row["label"] for row in printed["subrows"][card]] == [label for _, label, _ in SUBROW_LABELS[card]]
            for clone, reference in zip(rows, printed["subrows"][card]):
                compared += 1
                if clone["word"] == reference["word"]:
                    matched += 1
                    # Bullish blue, Bearish red; Neutral is plain text in the tables.
                    assert clone["tone"] == {"Bullish": "bull", "Bearish": "bear", "Neutral": "neutral"}[clone["word"]]
                    assert (reference["bg"] == "transparent") == (clone["word"] == "Neutral"), (symbol, reference)
                else:
                    misses.append((symbol, reference["label"], reference["word"], clone["word"]))
    assert compared == 464
    assert matched == 462, misses


def test_the_cot_rows_are_the_base_currency_report_and_the_crowd_rows_the_contrarian_book(rendered) -> None:
    cot_equal = crowd_equal = wording_equal = 0
    for symbol, printed in REFERENCE["symbols"].items():
        page = rendered["pages"][symbol]
        net, change = page["tables"]["COT net positioning"][0], page["tables"]["COT weekly change"][0]
        assert (net["label"], change["label"]) == ("COT Net Positioning", "COT Weekly Change")
        cot_equal += [net["word"], change["word"]] == [row["word"] for row in printed["subrows"]["cot"]]
        retail, crowd_bias = page["tables"]["Retail sentiment"][0], page["tables"]["Crowd bias"][0]
        crowd_equal += retail["word"] == printed["subrows"]["sentiment"][0]["word"]
        wording_equal += crowd_bias["word"] == printed["subrows"]["sentiment"][1]["text"]
        assert crowd_bias["tone"] == "text"
    assert cot_equal == 29
    # The crowd column moved on 8 pairs between 06:18 and 13:43 (the card count above).
    assert (crowd_equal, wording_equal) == (21, 21)


def test_volatility_chart_and_controls_print_as_captured(rendered) -> None:
    for symbol, printed in REFERENCE["symbols"].items():
        page = rendered["pages"][symbol]
        volatility = page["tables"]["Recent realized volatility"]
        assert [row["label"] for row in volatility] == [
            "Recent realized volatility", "Avg. daily move (7 days)", "Avg. daily move (90 days)"]
        assert volatility[0]["word"] == printed["volatility"]["band"], symbol
        assert volatility[1]["tone"] == ("bull" if printed["volatility"]["seven_day_bg"] == "rgb(63,72,204)" else "bear")
        assert [_pct(row["word"]) for row in volatility[1:]] == [
            _pct(printed["volatility"]["avg_move_7d"]), _pct(printed["volatility"]["avg_move_90d"])]

        history = printed["score_history"]
        assert len(page["bars"]) == 30 and page["chartCount"] == "30 of 30 sessions stored", symbol
        assert page["dateLabels"] == [label for index, label in enumerate(_labels(history["dates"])) if index % 4 == 0]
        for bar, value in zip(page["bars"], history["values"]):
            assert abs(bar["height"] - max(0.5, abs(value) * 100.5 / 12)) < 1e-6, symbol
        # The reference's own band rectangles (<rect y=179.875 h=58.625 #ee6262>, y=37.5 #3f48cc).
        assert {(band["fill"], band["top"], band["height"]) for band in page["bands"]} == {
            ("#ee6262", 179.875, 58.625), ("#3f48cc", 37.5, 58.625)}

        assert page["symbolButton"] == {"text": f"Symbol : {symbol} (1) ▼", "expanded": "false", "popup": "listbox"}
        assert page["listbox"] is False
        assert page["hasTargets"] is False  # off the vendor's page: never drawn
    # GBPJPY's printed bar heights (the capture's <rect> list): the clone's scale
    # stays within the vendor's pixel rounding on every bar.
    printed_heights = [0.5, 0.5, 16, 33, 33, 33, 41, 16, 41, 33, 58, 58, 58, 75, 75, 66, 75,
                       108, 108, 83, 108, 92, 92, 92, 100, 100, 100, 100, 108, 117]
    clone_heights = [bar["height"] for bar in rendered["pages"]["GBPJPY"]["bars"]]
    assert all(abs(clone - vendor) <= 1.25 for clone, vendor in zip(clone_heights, printed_heights))
    assert rendered["pages"]["GBPJPY"]["utc"] == "UTC TIME Oct 22, 2026, 11:44:26 AM Data Oct 22, 2026, 11:43:57 AM"


def _labels(dates: list[str]) -> list[str]:
    from datetime import date

    return [date.fromisoformat(day).strftime("%b %d").replace(" 0", " ") for day in dates]


def test_a_pack_without_a_forex_row_says_so(rendered) -> None:
    page = rendered["pages"]["XAUUSD"]
    assert page["status"] == "No Forex Scorecard for XAUUSD"
    assert page["headlines"] == [] and page["gauges"] == []


def test_the_leaderboard_is_the_table_order_with_its_scores(rendered) -> None:
    board = rendered["payloads"]["GBPJPY"]["leaderboard"]
    assert [item["symbol"] for item in board] == [row["symbol"] for row in rendered["table"]["rows"]]
    assert all(item["score"] == MATRIX["rows"][item["symbol"]]["score"] for item in board)
