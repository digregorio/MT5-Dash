"""The 29 ``pages/Forex Scorecard`` captures, frozen value by value (contract v2).

``scripts/extract_forex_scorecard_reference.py`` is the only writer of
``fixtures/forex_scorecard_reference``.  It reads every widget by its geometry,
so each card owns the gauge drawn inside its own frame.  These tests are the
lock: a moved mark, a re-ranked list or a broken identity fails here instead of
drifting silently from the reference.

Every identity is *measured* against independent prints — the six gauges, the
EdgeFinder Bias gauge and the Symbol list are three separate widgets — so none
of them is true by construction.  Where the reference disagrees with itself
(AUDJPY, AUDCHF) the disagreement is pinned verbatim.
"""
from __future__ import annotations

import json
import re
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / "fixtures" / "forex_scorecard_reference" / "forex_scorecard.json"
TOP_SETUPS = ROOT / "fixtures" / "contracts" / "v1" / "top_setups_reference_2026-10-22T0618.json"

CAPTURE = json.loads(FIXTURE.read_text(encoding="utf-8"))
SYMBOLS = CAPTURE["symbols"]
KEYS = ("technical", "cot", "sentiment", "eco", "jobs", "inflation")

BLUE, BLUE_SOFT = "rgb(63,72,204)", "rgb(197,202,233)"
RED, RED_SOFT = "rgb(239,98,97)", "rgb(244,199,195)"
GREY = "rgb(75,73,82)"


def _verdict(score: int) -> str:
    if score >= 7:
        return "Very Bullish"
    if score >= 4:
        return "Bullish"
    if score > -4:
        return "Neutral"
    if score > -7:
        return "Bearish"
    return "Very Bearish"


def _sign(word: str) -> int:
    return 1 if "Bullish" in word else -1 if "Bearish" in word else 0


def _pct(text: str) -> float:
    return float(text.rstrip("%"))


# --- corpus shape -------------------------------------------------------------


def test_the_corpus_is_29_captures_one_per_pair() -> None:
    assert CAPTURE["contract"] == "edgefinder-forex-scorecard-reference/v2"
    assert CAPTURE["capture_count"] == 29
    assert CAPTURE["unique_symbols"] == 29
    assert CAPTURE["duplicates"] == []
    assert set(SYMBOLS) == set(CAPTURE["leaderboard"]["order"])
    for row in SYMBOLS.values():
        assert row["captured_at"].startswith("2026-10-22T13:")


def test_the_symbol_list_is_one_contiguous_leaderboard() -> None:
    board = CAPTURE["leaderboard"]
    # 25 exports were taken with the drop-down open; every window agrees on
    # both the score and the absolute rank of each pair it shows.
    assert CAPTURE["leaderboard_captures_present"] == 25
    assert len(CAPTURE["leaderboard_captures_absent"]) == 4
    assert CAPTURE["leaderboard_divergences"] == []
    assert board["row_px"] == 37
    scores = [board["scores"][symbol] for symbol in board["order"]]
    assert scores == sorted(scores, reverse=True)
    assert board["order"][0] == "GBPJPY" and board["scores"]["GBPJPY"] == 13
    assert board["order"][-1] == "EURGBP" and board["scores"]["EURGBP"] == -10
    # Ties are not alphabetical (GBPCHF before CHFJPY at 9; USDCAD, AUDCAD,
    # AUDCHF, EURUSD at 0), the same undocumented tie-break as Top Setups (D-05).
    assert board["order"][1:3] == ["GBPCHF", "CHFJPY"]
    assert board["order"][15:19] == ["USDCAD", "AUDCAD", "AUDCHF", "EURUSD"]
    # Each open list highlights the pair its own export selected.
    for symbol, row in SYMBOLS.items():
        window = row["leaderboard_window"]
        if window:
            assert window["selected"] == [symbol]


# --- the page's own identities -------------------------------------------------


def test_every_card_word_is_the_sign_of_its_own_gauge() -> None:
    words = Counter()
    for symbol, row in SYMBOLS.items():
        for key in KEYS:
            card = row["cards"][key]
            assert card["word"] in {"Bullish", "Bearish", "Neutral"}, (symbol, key)
            assert _sign(card["word"]) == (card["value"] > 0) - (card["value"] < 0), (symbol, key, card)
            words[card["word"]] += 1
    assert sum(words.values()) == 174


def test_the_bias_word_is_the_band_of_the_bias_gauge_on_all_29() -> None:
    assert CAPTURE["identities"]["bias_word_is_gauge_band"] == 29
    for symbol, row in SYMBOLS.items():
        assert row["bias"]["word"] == _verdict(row["bias"]["value"]), symbol


def test_the_six_cards_sum_to_the_bias_gauge_except_audjpy() -> None:
    identities = CAPTURE["identities"]
    assert identities["six_cards_sum_to_gauge"] == 28
    assert identities["six_cards_equal_leaderboard"] == 28
    assert identities["gauge_equals_leaderboard"] == 27
    broken = {symbol for symbol, row in SYMBOLS.items()
              if sum(row["cards"][key]["value"] for key in KEYS) != row["bias"]["value"]}
    assert broken == {"AUDJPY"}


def test_the_reference_disagreements_are_pinned_verbatim() -> None:
    # AUDJPY: the gauge prints 5 ("Bullish", correct for 5) while its six cards
    # (3 + 0 − 1 + 6 + 0 + 0) and its list row both say 8.  AUDCHF: page total
    # −1 everywhere on the page, but the list open in the same export says 0.
    assert CAPTURE["anomalies"] == {
        "AUDJPY": [
            {"check": "six_cards_sum_to_the_bias_gauge", "six_card_sum": 8, "bias_gauge": 5},
            {"check": "bias_gauge_equals_its_leaderboard_row", "bias_gauge": 5, "leaderboard": 8,
             "same_export": False},
        ],
        "AUDCHF": [
            {"check": "bias_gauge_equals_its_leaderboard_row", "bias_gauge": -1, "leaderboard": 0,
             "same_export": True},
        ],
    }
    assert SYMBOLS["AUDJPY"]["bias"] == {**SYMBOLS["AUDJPY"]["bias"], "word": "Bullish", "value": 5}


# --- gauge geometry ------------------------------------------------------------


def test_every_gauge_arc_is_the_value_on_its_own_decoded_range() -> None:
    ranges = CAPTURE["gauge_ranges"]
    assert ranges == {"technical": 4.1, "cot": 3.1, "sentiment": 2.1, "eco": 5.1,
                      "jobs": 3.1, "inflation": 4.1, "bias": 18.1}
    clipped = []
    for symbol, row in SYMBOLS.items():
        for key in (*KEYS, "bias"):
            gauge = row["bias"] if key == "bias" else row["cards"][key]
            span = ranges[key]
            expected = min(1.0, max(0.0, (gauge["value"] + span) / (2 * span)))
            assert abs(gauge["fraction"] - expected) < 0.001, (symbol, key, gauge)
            if gauge["value"] > span:
                clipped.append((symbol, key))
    # Two eco cards print a mark above the gauge's own maximum.
    assert sorted(clipped) == [("AUDJPY", "eco"), ("GBPJPY", "eco")]


def test_gauge_colours_follow_the_sign_and_the_bias_follows_its_band() -> None:
    for symbol, row in SYMBOLS.items():
        for key in KEYS:
            card = row["cards"][key]
            value = card["value"]
            if value > CAPTURE["gauge_ranges"][key]:
                expected = ("rgb(255,255,255)", "rgb(183,183,183)")
            elif value > 0:
                expected = (BLUE_SOFT, BLUE)
            elif value < 0:
                expected = (RED, RED_SOFT)
            else:
                expected = (GREY, GREY)
            assert (card["background"], card["arc"]) == expected, (symbol, key, card)
        bias = row["bias"]
        band = _verdict(bias["value"])
        expected = (GREY, GREY) if band == "Neutral" else (BLUE_SOFT, BLUE) if "Bullish" in band else (RED, RED_SOFT)
        assert (bias["background"], bias["arc"]) == expected, symbol


# --- sub-rows ------------------------------------------------------------------


def test_the_technical_card_is_seasonality_one_point_plus_a_one_or_two_point_trend() -> None:
    for symbol, row in SYMBOLS.items():
        words = {item["label"]: item["word"] for item in row["subrows"]["technical"]}
        seasonality, trend = _sign(words["Seasonality"]), _sign(words["Trend reading"])
        assert seasonality != 0 and trend != 0, symbol
        trend_mark = row["cards"]["technical"]["value"] - seasonality
        assert trend_mark in {trend, 2 * trend}, (symbol, words, row["cards"]["technical"]["value"])


def test_the_sentiment_card_is_the_contrarian_crowd() -> None:
    texts = {1: "Crowd is bearish", 0: "Crowd is mixed", -1: "Crowd is bullish"}
    words = {1: "Bullish", 0: "Neutral", -1: "Bearish"}
    tally = Counter()
    for symbol, row in SYMBOLS.items():
        value = row["cards"]["sentiment"]["value"]
        rows = {item["label"]: item for item in row["subrows"]["sentiment"]}
        assert rows["Retail sentiment"]["word"] == words[value], symbol
        assert rows["Crowd Bias"]["text"] == texts[value], symbol
        tally[value] += 1
    assert tally == Counter({-1: 17, 0: 9, 1: 3})


def test_the_cot_rows_are_the_base_currency_own_book() -> None:
    """Net Positioning / Weekly Change repeat per base currency: they are the
    base leg's own Latest COT Report row (net side and weekly long-share move),
    not the pair's differential that the card gauge carries."""
    by_base: dict[str, set] = {}
    for symbol, row in SYMBOLS.items():
        words = tuple(item["word"] for item in row["subrows"]["cot"])
        by_base.setdefault(symbol[:3], set()).add(words)
    assert {base: sorted(words) for base, words in by_base.items()} == {
        "AUD": [("Bearish", "Bearish")], "CAD": [("Bearish", "Bearish")], "CHF": [("Bearish", "Bullish")],
        "EUR": [("Bearish", "Bearish")], "GBP": [("Bearish", "Bearish")], "NZD": [("Bearish", "Bearish")],
        "USD": [("Bullish", "Bullish")],
    }
    # ... which is the 16/10 Latest COT Report: long% vs short% and Net % Change.
    cot_pages = json.loads((ROOT / "fixtures" / "cot_reference" / "pages.json").read_text(encoding="utf-8"))
    board = next(page for page in cot_pages["pages"] if "Latest COT Report" in page["file"])
    books = {row[0]: row for row in board["rows"] if len(row) == 11}
    for base, words in by_base.items():
        book = books[base]
        net = _sign("Bullish" if _pct(book[5]) > _pct(book[6]) else "Bearish")
        change = (_pct(book[7]) > 0) - (_pct(book[7]) < 0)
        assert next(iter(words)) == ({1: "Bullish", -1: "Bearish"}[net], {1: "Bullish", -1: "Bearish"}[change]), base


def test_the_macro_rows_never_outvote_their_card() -> None:
    """Each comparison row is a ±1/±2 base-vs-quote cell, so the card sits on
    the side of its rows and is at least as large as their sign count."""
    for symbol, row in SYMBOLS.items():
        for key in ("eco", "jobs", "inflation"):
            signs = [_sign(item["word"]) for item in row["subrows"][key]]
            value = row["cards"][key]["value"]
            assert len(signs) == (4 if key == "inflation" else 5), (symbol, key)
            bullish, bearish = signs.count(1), signs.count(-1)
            assert bullish - 2 * bearish <= value <= 2 * bullish - bearish, (symbol, key, signs, value)


# --- left column ----------------------------------------------------------------


def test_the_volatility_band_is_the_seven_to_ninety_day_ratio() -> None:
    """High above ~1.05, Low below ~0.95, Normal between — consistent with all
    29 prints once their two-decimal rounding is allowed for; the 7-day cell is
    blue when the short window is above the long one and red otherwise."""
    bands = Counter()
    for symbol, row in SYMBOLS.items():
        vol = row["volatility"]
        seven, ninety = _pct(vol["avg_move_7d"]), _pct(vol["avg_move_90d"])
        low, high = (seven - 0.005) / (ninety + 0.005), (seven + 0.005) / (ninety - 0.005)
        if vol["band"] == "High":
            assert high > 1.05, symbol
        elif vol["band"] == "Low":
            assert low < 0.95, symbol
        else:
            assert vol["band"] == "Normal" and low <= 1.05 and high >= 0.95, symbol
        assert vol["seven_day_bg"] == (BLUE if seven > ninety else RED), symbol
        bands[vol["band"]] += 1
    assert bands == Counter({"High": 14, "Low": 11, "Normal": 4})


def test_targets_print_only_when_the_bias_is_directional() -> None:
    directional = 0
    for symbol, row in SYMBOLS.items():
        targets = row["targets"]
        band = _verdict(row["bias"]["value"])
        if band == "Neutral":
            assert targets == ["N/A", "N/A", "N/A"], symbol
            continue
        directional += 1
        levels = [float(value) for value in targets]
        steps = [round(b - a, 6) for a, b in zip(levels, levels[1:])]
        assert all(step > 0 for step in steps) if "Bullish" in band else all(step < 0 for step in steps), symbol
        assert abs(steps[0] - steps[1]) <= 2e-5 * max(1.0, abs(levels[0])), (symbol, steps)
    assert directional == 15


def test_the_score_chart_is_thirty_daily_bars_with_the_five_point_bands() -> None:
    for symbol, row in SYMBOLS.items():
        history = row["score_history"]
        assert history["dates"][0] == "2026-09-22" and history["dates"][-1] == "2026-10-21", symbol
        assert len(history["dates"]) == len(history["values"]) == 30, symbol
        assert history["headers"] == ["Score", "Reference Line #1", "Bearish", "Bearish", "Bullish", "Bullish"]
        assert history["reference_lines"] == [[0, -5, -12, 5, 12]]
    assert SYMBOLS["EURUSD"]["score_history"]["values"][-3:] == [-3, 0, 0]


def test_the_stamps_are_the_data_refresh_not_the_export_time() -> None:
    stamps = Counter(row["data_last_updated"] for row in SYMBOLS.values())
    assert stamps == Counter({"10/22/2026 1:43:57 PM": 28, "10/22/2026 1:43:52 PM": 1})
    assert all(re.fullmatch(r"Oct 22, 2026, 11:\d{2}:\d{2}\s?AM", row["utc_time"]) for row in SYMBOLS.values())


# --- cross-page: the cards are the Top Setups row grouped ------------------------


def test_the_cards_are_the_top_setups_groups_of_the_same_pair() -> None:
    """06:18 matrix vs 13:43 scorecard: the weekly/release-driven groups are
    identical on all 29 pairs; trend and crowd moved during the day."""
    matrix = json.loads(TOP_SETUPS.read_text(encoding="utf-8"))["rows"]
    groups = {
        "technical": ("trend", "seasonality"), "cot": ("cot",), "sentiment": ("crowd",),
        "eco": ("gdp", "mpmi", "spmi", "retail", "cnsmr"),
        "jobs": ("nfp", "urate", "claims", "jolts", "adp"),
        "inflation": ("cpi", "ppi", "pce", "rates"),
    }
    equal = Counter()
    for symbol, row in SYMBOLS.items():
        for key, columns in groups.items():
            equal[key] += int(row["cards"][key]["value"] == sum(matrix[symbol][column] for column in columns))
    assert equal == Counter({"cot": 29, "eco": 29, "jobs": 29, "inflation": 29, "technical": 21, "sentiment": 21})

    order = {"technical": ("seasonality", "trend"), "eco": groups["eco"], "jobs": groups["jobs"],
             "inflation": groups["inflation"]}
    same = total = 0
    for symbol, row in SYMBOLS.items():
        for key, columns in order.items():
            for item, column in zip(row["subrows"][key], columns):
                total += 1
                mark = matrix[symbol][column]
                same += int(_sign(item["word"]) == (mark > 0) - (mark < 0))
    assert (same, total) == (462, 464)


def test_eurusd_card_strip_is_frozen() -> None:
    eurusd = SYMBOLS["EURUSD"]
    assert eurusd["bias"]["value"] == 0 and eurusd["bias"]["word"] == "Neutral"
    assert {key: (card["word"], card["value"]) for key, card in eurusd["cards"].items()} == {
        "technical": ("Neutral", 0), "cot": ("Bearish", -2), "sentiment": ("Bearish", -1),
        "eco": ("Bullish", 2), "jobs": ("Bullish", 1), "inflation": ("Neutral", 0),
    }
    assert eurusd["volatility"] == {"band": "Low", "avg_move_7d": "0.15%", "avg_move_90d": "0.21%",
                                    "seven_day_bg": RED}
    assert eurusd["leaderboard"] == 0


def test_gbpjpy_tops_the_board_as_very_bullish() -> None:
    gbpjpy = SYMBOLS["GBPJPY"]
    assert gbpjpy["bias"]["value"] == 13 and gbpjpy["bias"]["word"] == "Very Bullish"
    assert gbpjpy["cards"]["eco"]["value"] == 7
    assert gbpjpy["targets"] == ["210.4", "211.31", "212.22"]
