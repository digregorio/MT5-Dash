"""Trend readings vote on closed bars only, with a dead zone on ties.

Regression cover for the 01/10 GOLD divergence: a forming 4H bar flipped the
leg twice in an hour (+0.06% -> -0.03%), and provider labels arrived ~10h ahead
of the fetch (Exchange timezone). None of that may move the vote silently.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

UTC = timezone.utc


@dataclass
class _Bar:
    timestamp: datetime
    close: float


def _bars(base: datetime, step_hours: int, closes: list[float]) -> list[_Bar]:
    return [_Bar(timestamp=base + timedelta(hours=i * step_hours), close=c) for i, c in enumerate(closes)]


def test_deadzone_neutralizes_ties_but_not_trends():
    from api.scorecard_service import _crossover_verdict_with_deadzone

    assert _crossover_verdict_with_deadzone(4169.56, 4167.08)[0] == "Neutral"
    assert _crossover_verdict_with_deadzone(4173.63, 4278.31)[0] == "Bearish"
    assert _crossover_verdict_with_deadzone(4400.0, 4335.0)[0] == "Bullish"
    assert _crossover_verdict_with_deadzone(100.0, 100.0)[0] == "Neutral"
    assert _crossover_verdict_with_deadzone(None, 100.0)[0] is None


def test_forming_4h_bar_is_excluded_zone_independently():
    from api.scorecard_service import _closed_bars_4h

    now = datetime(2026, 10, 2, 0, 6, tzinfo=UTC)
    # Labels 10h ahead (the Exchange-timezone series), last one still forming.
    rows = _bars(datetime(2026, 10, 1, 1, 0, tzinfo=UTC), 4, [1.0] * 6)
    kept = _closed_bars_4h(rows, now)
    assert len(kept) == len(rows) - 1
    # Unknown fetch time: nothing is dropped.
    assert _closed_bars_4h(rows, None) == rows


def test_forming_daily_bar_is_excluded():
    from api.scorecard_service import _closed_daily_rows

    today = datetime.now(tz=UTC).date()
    rows = [(_dt, 1.0) for _dt in
            [datetime.combine(today - timedelta(days=i), datetime.min.time(), tzinfo=UTC)
             for i in range(20, 0, -1)] + [(datetime.combine(today, datetime.min.time(), tzinfo=UTC))]]
    assert len(rows) == 21
    assert len(_closed_daily_rows(rows)) == 20


def test_last_good_cache_never_shrinks(tmp_path, monkeypatch):
    import data.store as store

    monkeypatch.setattr(store, "_LAST_GOOD_DIR", tmp_path)
    monkeypatch.setattr(store, "_RAW_LOG_DIR", tmp_path)

    from core.protocols import ProviderRecord, ProviderResult

    def _result(n: int):
        now = datetime.now(tz=UTC)
        return ProviderResult(
            records=tuple(ProviderRecord(timestamp=now, open=1.0, high=1.0, low=1.0, close=2.0, volume=None) for _ in range(n)),
            source="test", provider_symbol="X", observed_at=now, retrieved_at=now,
            status="live", warnings=(),
        )

    store.save_last_good("TST", "ohlcv_4h", _result(90), timeframe="4H")
    store.save_last_good("TST", "ohlcv_4h", _result(3), timeframe="4H")  # probe-sized fetch
    assert len(store.load_last_good("TST", "ohlcv_4h")["records"]) == 90
