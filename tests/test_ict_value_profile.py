"""Pure mathematical and session-boundary tests for previous-session value profiles."""
from datetime import datetime, timedelta, timezone
import math
from zoneinfo import ZoneInfo

import pytest

from services.ict.value_profile import (
    ALGORITHM_VERSION,
    SymbolProfileConfig,
    ValueProfileError,
    build_session_profile,
    previous_value_session,
)


UTC = timezone.utc
START = datetime(2026, 1, 2, tzinfo=UTC)


def _iso(value):
    return value.isoformat(timespec="seconds").replace("+00:00", "Z")


def _session(start=START):
    end = start + timedelta(days=1)
    return {
        "session_start_utc": _iso(start),
        "session_end_utc": _iso(end),
        "valid_from_utc": _iso(end),
        "valid_until_utc": _iso(end + timedelta(days=1)),
    }


def _bar(minute, low, high, close, volume, *, start=START):
    return {
        "time": _iso(start + timedelta(minutes=minute)),
        "open": close,
        "high": high,
        "low": low,
        "close": close,
        "volume": volume,
    }


def _profile(bars, *, expected, session=None, max_bins=512):
    return build_session_profile(
        bars,
        session=session or _session(),
        timeframe="M15",
        symbol_config=SymbolProfileConfig(price_step=1.0, expected_m15_bars=expected),
        max_bins=max_bins,
    )


def test_volume_is_conserved_and_value_area_is_contiguous():
    crossing = _bar(0, 0.0, 3.0, 1.5, 12.0)
    crossing_profile = _profile([crossing], expected=1)

    # [0, 3] intersects three unit bins; its volume is not counted once per bin.
    assert [item["volume"] for item in crossing_profile["bins"]] == pytest.approx([4.0, 4.0, 4.0])
    assert math.fsum(item["volume"] for item in crossing_profile["bins"]) == pytest.approx(12.0, abs=1e-9)

    bars = [crossing, _bar(15, 1.0, 2.0, 1.5, 2.0), _bar(30, 3.0, 4.0, 3.5, 1.0)]
    profile = _profile(bars, expected=3)

    assert profile["schema_version"] == 1
    assert profile["algorithm_version"] == ALGORITHM_VERSION == "range_uniform_v1"
    assert profile["expected_bars"] == 3
    assert profile["observed_bars"] == 3
    assert profile["coverage"] == 1.0
    assert profile["total_volume"] == pytest.approx(15.0)
    assert math.fsum(item["volume"] for item in profile["bins"]) == pytest.approx(15.0, abs=1e-9)
    assert [item["volume"] for item in profile["bins"]] == pytest.approx([4.0, 6.0, 4.0, 1.0])
    assert profile["poc"] == pytest.approx(1.5)
    assert profile["val"] == pytest.approx(0.0)
    assert profile["vah"] == pytest.approx(3.0)

    value_indexes = [item["index"] for item in profile["bins"] if item["in_value"]]
    assert value_indexes == [0, 1, 2]
    assert value_indexes == list(range(min(value_indexes), max(value_indexes) + 1))
    assert profile == _profile(list(reversed(bars)), expected=3)


def test_range_zero_candle_and_exact_bin_boundaries():
    bars = [
        _bar(0, 0.0, 3.0, 1.5, 9.0),
        _bar(15, 2.0, 2.0, 2.0, 4.0),
    ]
    profile = _profile(bars, expected=2)

    # The zero-range close at 2.0 belongs to [2, 3), not either neighbor or [3, 4).
    assert [item["index"] for item in profile["bins"]] == [0, 1, 2]
    assert [item["volume"] for item in profile["bins"]] == pytest.approx([3.0, 3.0, 7.0])
    assert profile["poc"] == pytest.approx(2.5)
    assert profile["total_volume"] == pytest.approx(13.0)
    assert math.fsum(item["volume"] for item in profile["bins"]) == pytest.approx(13.0, abs=1e-9)


def test_poc_and_neighbor_ties_choose_the_lower_price():
    poc_tie = _profile(
        [_bar(0, 0.5, 0.5, 0.5, 5.0), _bar(15, 1.5, 1.5, 1.5, 5.0)],
        expected=2,
    )
    assert poc_tie["poc"] == pytest.approx(0.5)

    neighbor_tie = _profile(
        [
            _bar(0, 0.5, 0.5, 0.5, 2.0),
            _bar(15, 1.5, 1.5, 1.5, 6.0),
            _bar(30, 2.5, 2.5, 2.5, 2.0),
        ],
        expected=3,
    )
    assert neighbor_tie["poc"] == pytest.approx(1.5)
    assert neighbor_tie["val"] == pytest.approx(0.0)
    assert neighbor_tie["vah"] == pytest.approx(2.0)
    assert [item["index"] for item in neighbor_tie["bins"] if item["in_value"]] == [0, 1]


def test_coverage_and_bin_limit_have_explicit_reasons():
    def reason_for(bars, *, config, max_bins=512):
        with pytest.raises(ValueProfileError) as caught:
            build_session_profile(
                bars,
                session=_session(),
                timeframe="M15",
                symbol_config=config,
                max_bins=max_bins,
            )
        return caught.value.reason

    assert reason_for([], config=SymbolProfileConfig(price_step=0.0, expected_m15_bars=1)) == "invalid_symbol_config"
    assert reason_for([], config=SymbolProfileConfig(price_step=1.0, expected_m15_bars=1)) == "no_profile_bars"

    three_unique_bars = [
        _bar(0, 0.0, 1.0, 0.5, 1.0),
        _bar(15, 0.0, 1.0, 0.5, 1.0),
        _bar(30, 0.0, 1.0, 0.5, 1.0),
    ]
    duplicated_bars = [*three_unique_bars, dict(three_unique_bars[-1])]
    assert reason_for(
        duplicated_bars,
        config=SymbolProfileConfig(price_step=1.0, expected_m15_bars=4),
    ) == "insufficient_coverage"

    assert reason_for(
        [_bar(0, 0.0, 513.0, 256.5, 1.0)],
        config=SymbolProfileConfig(price_step=1.0, expected_m15_bars=1),
    ) == "too_many_bins"
    at_limit = _profile([_bar(0, 0.0, 512.0, 256.0, 1.0)], expected=1)
    assert len(at_limit["bins"]) == 512

    assert reason_for(
        [_bar(0, 0.0, 1.0, 0.5, -1.0)],
        config=SymbolProfileConfig(price_step=1.0, expected_m15_bars=1),
    ) == "invalid_volume"
    assert reason_for(
        [_bar(0, 2.0, 1.0, 1.5, 1.0)],
        config=SymbolProfileConfig(price_step=1.0, expected_m15_bars=1),
    ) == "invalid_price"


def test_session_uses_ny_close_and_historical_dst():
    # March 20, 2026: US DST is active, but EU (and the broker's EET/EEST rule) is not.
    def historical_offset(server_dt):
        return 3.0 if server_dt >= datetime(2026, 3, 29, 1, 0) else 2.0

    session = previous_value_session(datetime(2026, 3, 20, 19, 15), "M15", historical_offset)
    ny = ZoneInfo("America/New_York")
    expected_start = datetime(2026, 3, 18, 17, 0, tzinfo=ny)
    expected_end = datetime(2026, 3, 19, 17, 0, tzinfo=ny)
    expected_valid_until = datetime(2026, 3, 20, 17, 0, tzinfo=ny)

    assert session == {
        "session_start_utc": _iso(expected_start.astimezone(UTC)),
        "session_end_utc": _iso(expected_end.astimezone(UTC)),
        "valid_from_utc": _iso(expected_end.astimezone(UTC)),
        "valid_until_utc": _iso(expected_valid_until.astimezone(UTC)),
    }
    # At the 17:00 New York close that session is available, not one session too old.
    assert previous_value_session(datetime(2026, 3, 19, 23, 0), "M15", historical_offset) == session

    start = expected_start.astimezone(UTC)
    end = expected_end.astimezone(UTC)
    bars = [
        _bar(-15, 0.0, 1.0, 0.5, 100.0, start=start),  # closes at start, but opens before it
        _bar(0, 0.0, 1.0, 0.5, 2.0, start=start),
        _bar(1440 - 15, 1.0, 2.0, 1.5, 3.0, start=start),
        _bar(1440, 2.0, 3.0, 2.5, 100.0, start=start),  # opens at end, but closes after it
    ]
    profile = _profile(bars, expected=2, session=session)
    assert profile["observed_bars"] == 2
    assert profile["total_volume"] == pytest.approx(5.0)
    assert [item["volume"] for item in profile["bins"]] == pytest.approx([2.0, 3.0])
    assert profile["valid_from_utc"] == session["session_end_utc"]
    assert profile["valid_until_utc"] == session["valid_until_utc"]
