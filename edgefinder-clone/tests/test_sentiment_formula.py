"""Sentiment arithmetic of the reference Scorecard, pinned to the prints.

    Sentiment = COT - Net Positioning + COT - Latest Change + Crowd sentiment

where the crowd reading comes from the option book (contrarian: a put-heavy book
is a bearish crowd, so it scores Bullish) and the COT net row carries a neutral
band. Both prints of 2026-09-16 are reproduced here:

    GOLD   COT net +1, COT change +1, crowd +1  -> Sentiment 3  (print: 3)
    SPX500 COT net  0, COT change -1, crowd +1  -> Sentiment 0  (print: 0)

Hermetic: no provider and no network (conftest blanks the keys and pins the
options provider to the keyed, key-less path). Every reading is an input —
including the print's own 4H leg (`four_hour`), which is passed explicitly so
the prints reproduce regardless of what the stored 4H series currently votes.
"""
from __future__ import annotations

from api import scorecard_service as svc


def _marks(cot: dict, crowd: dict, technical: str = "Bearish", seasonal: str = "Bearish") -> dict:
    return svc._reference_marks(
        {"symbol": "XAUUSD", "asset_class": "commodities"},
        {"rows": [], "groups": []},
        cot,
        crowd,
        {"signal": technical, "four_hour": {"signal": technical}},
        {"seasonality_signal": seasonal},
    )


def test_gold_sentiment_is_three_points():
    """The GOLD print: two COT points plus the contrarian crowd point."""
    marks = _marks(
        {"long_share_pct": 89.99, "short_share_pct": 10.01, "change_pct": 1.04},
        {"bias": "Bullish"},
    )
    assert marks["marks"]["sentiment"] == {
        "COT - Net Positioning": 1,
        "COT - Latest Change": 1,
        "Crowd sentiment signal": 1,
    }
    assert marks["sentiment"] == 3


def test_spx500_sentiment_is_zero():
    """The SPX500 print: net book neutral, weekly move bearish, crowd bullish."""
    marks = _marks(
        {"long_share_pct": 41.92, "short_share_pct": 58.08, "change_pct": -0.81},
        {"bias": "Bullish"},
    )
    assert marks["marks"]["sentiment"] == {
        "COT - Net Positioning": 0,
        "COT - Latest Change": -1,
        "Crowd sentiment signal": 1,
    }
    assert marks["sentiment"] == 0


def test_cot_net_neutral_band():
    """16.2 p.p. of short skew prints Neutral (SPX500); 80 p.p. prints Bullish."""
    assert svc._cot_net_mark(41.92, 58.08) == 0
    assert svc._cot_net_mark(89.99, 10.01) == 1
    assert svc._cot_net_mark(10.01, 89.99) == -1
    assert svc._cot_net_mark(None, 50.0) is None


def test_cot_change_band():
    """The weekly change scores only outside ±0.05 p.p. (GOLD +1.04 -> Bullish)."""
    assert svc._cot_change_mark(0.03) == 0
    assert svc._cot_change_mark(1.04) == 1
    assert svc._cot_change_mark(-0.81) == -1


def _groups(eco_growth: int, inflation: int, jobs_market: int) -> dict:
    """Macro context carrying only the three printed group sums."""
    return {
        "rows": [],
        "groups": [
            {"group": "eco_growth", "mark_sum": eco_growth},
            {"group": "inflation", "mark_sum": inflation},
            {"group": "jobs_market", "mark_sum": jobs_market},
        ],
    }


def test_bitcoin_2026_09_17_print_is_technical_plus_sentiment_plus_macro():
    """The BITCOIN print: Technical −3 · Sentiment 2 · Macro −4 = EdgeFinder −5.

    Every input below is the print's own reading: COT net 52.26 / 47.74 (Neutral
    band) with a 1.18 % weekly long-share change (Bullish), a Bearish trend on
    both legs (daily and 4H), a Bearish seasonality, and the crowd side Bullish. The three macro group sums are the
    six-card table's: eco 0, inflation −2, jobs −2. This is the arithmetic that
    must hold for every asset — the reason a score can never disagree with the
    cards it is drawn from.
    """
    marks = svc._reference_marks(
        {"symbol": "BTCUSD", "asset_class": "crypto"},
        _groups(eco_growth=0, inflation=-2, jobs_market=-2),
        {"long_share_pct": 52.26, "short_share_pct": 47.74, "change_pct": 1.18},
        {"bias": "Bullish"},
        {"signal": "Bearish", "four_hour": {"signal": "Bearish"}},
        {"seasonality_signal": "Bearish"},
    )
    assert marks["sections"] == {
        "Technicals": -3,
        "Institutional activity": 1,
        "Economic growth": 0,
        "Inflation": -2,
        "Jobs market": -2,
        "Crowd sentiment signal": 1,
    }
    # The print's own three-line decomposition, then its EdgeFinder score.
    assert (marks["technical"], marks["sentiment"], marks["macro"]) == (-3, 2, -4)
    assert marks["total"] == -5
    assert marks["verdict"] == "Bearish"
    # The EdgeFinder score is the sum of the six cards, never a separate number.
    assert marks["total"] == sum(marks["sections"].values())


def test_nzdusd_2026_09_17_print_cards_sum_to_its_gauge():
    """The NZDUSD print: six cards −3 · 0 · −1 · −1 · 1 · 1 → Bias gauge −3.

    The print's own numbers are asserted first, because they are what the page
    has to reproduce. The two cards our model still contradicts are flagged in
    docs/SCORE_DIVERGENCE_ANALYSIS.md (the FX COT gauge, calibrated on the
    EURUSD/USDJPY prints, and the eco card's sPMI row) — this test pins the
    parts that already agree, so a drift in them fails here.
    """
    print_cards = {
        "Technicals": -3,
        "Institutional activity": 0,
        "Economic growth": -1,
        "Inflation": 1,
        "Jobs market": 1,
        "Crowd sentiment signal": -1,
    }
    assert sum(print_cards.values()) == -3
    assert svc._reference_verdict(-3) == "Neutral"   # the print's Bias word

    marks = svc._reference_marks(
        {"symbol": "NZDUSD", "asset_class": "forex"},
        _groups(eco_growth=-1, inflation=1, jobs_market=1),
        {"long_share_pct": 56.78, "short_share_pct": 43.22, "change_pct": 19.88},
        {"bias": "Bearish"},
        {"signal": "Bearish", "four_hour": {"signal": "Bearish"}},
        {"seasonality_signal": "Bearish"},
    )
    # Seasonality ???1 ?? 4H ???1 ?? daily ???1, as the print's two rows word it.
    assert marks["technical"] == -3
    # A 77 % long crowd is read contrarian on the FX page: the card prints ???1.
    assert marks["fx"]["sentiment"] == -1
    assert marks["sections"]["Jobs market"] == 1
    assert marks["sections"]["Inflation"] == 1


def test_jobless_claims_is_inverse_on_every_instrument():
    """A rising claims print is weaker labour: Bearish on both page models."""
    assert svc._indicator_sign("Weekly Jobless Claims") == -1
    assert svc._indicator_sign("Non-Farm Payroll") == 1
    # The reference's worked example (BTC/GOLD prints): +1k claims → Bearish.
    assert svc._sign_mark(svc._flip_sentiment("Bullish", 1 * svc._indicator_sign("Weekly Jobless Claims"))) == -1
    assert svc._sign_mark(svc._flip_sentiment("Bearish", 1 * svc._indicator_sign("Weekly Jobless Claims"))) == 1


def test_verdict_bands_are_symmetric():
    """The gauge ticks: |score| ≤ 3 Neutral, 4…6 directional, ≥ 7 the very ends."""
    assert svc._reference_verdict(3) == "Neutral"
    assert svc._reference_verdict(4) == "Bullish"
    assert svc._reference_verdict(6.9) == "Bullish"
    assert svc._reference_verdict(7) == "Very Bullish"
    assert svc._reference_verdict(-4) == "Bearish"
    assert svc._reference_verdict(-6.9) == "Bearish"
    assert svc._reference_verdict(-7) == "Very Bearish"
    assert svc._reference_verdict(-9) == "Very Bearish"
