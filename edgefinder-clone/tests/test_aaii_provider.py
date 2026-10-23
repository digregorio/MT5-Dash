"""AAII survey parser: the weekly table, the Wednesday→Monday bucket, the blame.

The numbers the reference page plots come from AAII's public table, so the
parser is the only thing standing between a real survey and an invented one:
it must map the reported Wednesday onto the Monday the page labels, infer the
year of a table that prints none, and refuse a bot-challenge page instead of
caching it as if it were the survey.
"""
from __future__ import annotations

from datetime import date

import pytest

from providers import aaii
from providers.cot import ProviderError

RESULTS_HTML = """
<table>
  <tr><td class="tableSubHd2">Reported Date</td></tr>
  <tr>
    <td align="left" class="tableTxt">Oct 14</td>
    <td align="right" class="tableTxt">38.7% </td>
    <td align="right" class="tableTxt">19.7%</td>
    <td align="right" class="tableTxt">41.6% </td>
  </tr>
  <tr>
    <td align="left" class="tableTxt">Oct 7</td>
    <td align="right" class="tableTxt">40.3% </td>
    <td align="right" class="tableTxt">20.8%</td>
    <td align="right" class="tableTxt">39.0% </td>
  </tr>
</table>
"""

SURVEY_HTML = """
<div class="ssv2-gauge-head">
  <span class="ssv2-gauge-week">Week ending October 14, 2026</span>
</div>
<div class="ssv2-sbar">
  <div class="ssv2-slabel bull">Bullish</div>
  <div class="ssv2-snum bull">38.7%</div>
  <div class="ssv2-savg">Avg 37.5%</div>
</div>
<div class="ssv2-sbar">
  <div class="ssv2-slabel neut">Neutral</div>
  <div class="ssv2-snum neut">19.7%</div>
  <div class="ssv2-savg">Avg 31.0%</div>
</div>
<div class="ssv2-sbar">
  <div class="ssv2-slabel bear">Bearish</div>
  <div class="ssv2-snum bear">41.6%</div>
  <div class="ssv2-savg">Avg 31.5%</div>
</div>
"""


def test_the_reported_wednesday_lands_in_its_monday_week():
    rows = aaii.parse_results(RESULTS_HTML, today=date(2026, 10, 21))
    assert rows[0]["reported"] == "2026-10-14"
    assert rows[0]["week_start"] == "2026-10-12"


def test_a_month_ahead_of_today_is_last_year():
    rows = aaii.parse_results(RESULTS_HTML, today=date(2027, 1, 4))
    assert {row["reported"][:4] for row in rows} == {"2026"}


def test_the_table_keeps_its_published_shares():
    rows = aaii.parse_results(RESULTS_HTML, today=date(2026, 10, 21))
    assert [(row["bullish"], row["neutral"], row["bearish"]) for row in rows] == [
        (38.7, 19.7, 41.6),
        (40.3, 20.8, 39.0),
    ]


def test_the_current_week_carries_the_long_run_averages():
    current = aaii.parse_current(SURVEY_HTML)
    assert current is not None
    assert current["week_start"] == "2026-10-12"
    assert (current["bullish"], current["neutral"], current["bearish"]) == (38.7, 19.7, 41.6)
    assert current["averages"] == {"bullish": 37.5, "neutral": 31.0, "bearish": 31.5}


def test_a_page_without_the_table_is_an_error_not_an_empty_survey():
    with pytest.raises(ProviderError):
        aaii.parse_results("<html><body>nope</body></html>")


def test_the_year_inference_keeps_the_order_newest_first():
    rows = aaii.parse_results(RESULTS_HTML, today=date(2026, 10, 21))
    assert [row["reported"] for row in rows] == ["2026-10-14", "2026-10-07"]


def test_a_challenge_page_is_never_cached(monkeypatch, tmp_path):
    """AAII answers a blocked request with HTTP 200 and its bot wall."""
    from providers import feed_cache

    monkeypatch.setattr(feed_cache, "CACHE_DIR", tmp_path)
    writes: list[str] = []
    monkeypatch.setattr(feed_cache, "write", lambda key, body: writes.append(key))
    monkeypatch.setattr(aaii, "_HEADERS", {"User-Agent": "test"})

    class _Response:
        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def read(self):
            return b"<html><noscript><title>Pardon Our Interruption</title></noscript></html>"

    monkeypatch.setattr(aaii.urllib.request, "urlopen", lambda request, timeout: _Response())
    with pytest.raises(ProviderError) as excinfo:
        aaii._fetch(aaii.RESULTS_URL, 'class="tableTxt"')
    assert excinfo.value.code == "aaii_challenge"
    assert writes == []


def test_the_adapter_serves_weeks_sorted_and_the_current_gauge(monkeypatch):
    def fetch(url, marker, timeout=0):
        return RESULTS_HTML if url == aaii.RESULTS_URL else SURVEY_HTML

    monkeypatch.setattr(aaii, "_fetch", fetch)
    from providers import feed_cache

    monkeypatch.setattr(feed_cache, "read", lambda key, ttl: None)
    monkeypatch.setattr(feed_cache, "write", lambda key, body: None)
    payload = aaii.AaiiAdapter().survey(force=True)
    assert payload["status"] == "live"
    assert len(payload["weeks"]) == 2
    assert payload["current"]["week_ending"] == "2026-10-14"
