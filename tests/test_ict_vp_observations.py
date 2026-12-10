"""Causal, read-only annotations of persisted ICT ideas."""
from copy import deepcopy
from datetime import datetime, timedelta

import pytest

from services.ict.value_profile import SymbolProfileConfig, previous_value_session
from services.ict.vp_observations import build_observation, profile_key


DETECTED = datetime(2026, 3, 20, 19, 15)  # server UTC+2; 13:15 in New York
SESSION_START_SERVER = datetime(2026, 3, 18, 23, 0)  # 2026-03-18 21:00 UTC


def historical_offset(server_dt):
    """US DST is active before the broker's European DST transition."""
    return 3.0 if server_dt >= datetime(2026, 3, 29, 1, 0) else 2.0


def _config(expected=3):
    return SymbolProfileConfig(price_step=1.0, expected_m15_bars=expected)


def _run(cutoff="2026-04-01T00:00:00Z"):
    return {"run_id": "run-1", "cutoff_at": cutoff}


def _idea():
    return {
        "schema_version": 1,
        "idea_id": "idea-1",
        "setup_id": "setup-1",
        "source": "live",
        "symbol": "GOLD.pro",
        "canonical_symbol": "XAUUSD",
        "timeframe": "M15",
        "direction": "long",
        "detected_at": DETECTED.isoformat(),
        "zone": {"zone_id": "zone-1", "kind": "OB", "top": 1.5, "bottom": 0.5, "ce": 1.0},
        "levels": {"entry_ref": 1.5, "stop": 0.25, "target": 4.0, "atr": 0.5},
        "sweep": {"pool": "PDL", "price": 2.75, "extreme": 2.95, "time": "2026-03-20T18:00:00"},
        "features": {"rr": 4.0, "nested": {"leave_untouched": True}},
        "outcome": "alvo",
        "result_r": 2.0,
        "resolved_at": "2026-03-20T20:00:00",
        "trade": {"status": "alvo", "at": "2026-03-20T20:00:00", "rr": 3.0},
        "limit_outcome": "stop",
        "limit_r": -1.0,
        "limit_trade": {"status": "stop", "at": "2026-03-20T20:30:00", "rr": 2.0},
        "account": {"login": "must-not-be-copied"},
        "notified": ["must-not-be-copied"],
    }


def _bar(minutes, low, high, close, volume):
    return {
        "time": (SESSION_START_SERVER + timedelta(minutes=minutes)).isoformat(),
        "open": close,
        "low": low,
        "high": high,
        "close": close,
        "tick_volume": volume,
    }


def _bars():
    # Unit bins receive volumes [4, 6, 4, 1]: POC=1.5, VAL=0, VAH=3.
    # The zero-volume last slot proves server-naive opens are shifted to UTC: without
    # the historical -2h normalization it would appear after the session close.
    return [
        _bar(0, 0.0, 3.0, 1.5, 12.0),
        _bar(15, 1.0, 2.0, 1.5, 2.0),
        _bar(30, 3.0, 4.0, 3.5, 1.0),
        _bar(24 * 60 - 15, 4.0, 4.0, 4.0, 0.0),
    ]


def _build(idea=None, bars=None, *, config=None, run=None, persisted_profile=None):
    return build_observation(
        run or _run(),
        _idea() if idea is None else idea,
        _bars() if bars is None else bars,
        symbol_config=_config() if config is None else config,
        offset_for=historical_offset,
        persisted_profile=persisted_profile,
    )


def test_future_bars_cannot_change_an_included_observation():
    idea = _idea()
    original = deepcopy(idea)
    truncated = _build(idea=idea)
    future = [
        *_bars(),
        _bar(2 * 1440, 100.0, 200.0, 150.0, 10000.0),
        {"time": "2026-03-20T19:15:00", "low": 9000.0, "high": 1.0, "close": 5000.0, "volume": -1.0},
    ]

    extended = _build(idea=idea, bars=future)

    assert truncated["status"] == "included"
    assert extended == truncated
    assert idea == original
    assert idea["features"] == original["features"]
    assert set(truncated) == {
        "run_id", "idea_id", "source", "symbol", "canonical_symbol", "timeframe", "direction",
        "detected_at", "status", "exclusion_reason", "profile_id", "profile", "diagnostics",
        "idea_hash", "outcomes",
    }
    assert "account" not in truncated and "notified" not in truncated


def test_cutoff_excludes_later_m5_and_limit_outcomes():
    idea = _idea()
    idea.update(
        resolved_at="2026-03-21T14:00:00+02:00",  # 12:00 UTC, exactly at the cutoff
        outcome="alvo",
        result_r=2.0,
        trade={"status": "alvo", "at": "2026-03-21T14:00:00+02:00", "rr": 3.0, "account": "omit"},
        limit_outcome="stop",
        limit_r=-1.0,
        limit_trade={"status": "stop", "at": "2026-03-21T13:00:00Z", "rr": 2.0, "notification": "omit"},
    )

    observation = _build(idea=idea, run=_run("2026-03-21T12:00:00Z"))

    assert observation["outcomes"] == {
        "m5": {"outcome": "alvo", "result_r": 2.0, "trade": {"rr": 3.0}},
        "limit": {"outcome": None, "result_r": None, "trade": None},
    }
    both_later = _build(idea=idea, run=_run("2026-03-21T11:59:59Z"))
    assert both_later["outcomes"] == {
        "m5": {"outcome": None, "result_r": None, "trade": None},
        "limit": {"outcome": None, "result_r": None, "trade": None},
    }
    # The M5 timestamp cannot make a later limit outcome available, or vice versa.
    idea["resolved_at"] = "2026-03-21T10:00:00Z"
    idea["trade"]["at"] = idea["resolved_at"]
    idea["limit_trade"]["at"] = "2026-03-21T14:00:00Z"
    independent = _build(idea=idea, run=_run("2026-03-21T12:00:00Z"))
    assert independent["outcomes"]["m5"]["outcome"] == "alvo"
    assert independent["outcomes"]["limit"]["outcome"] is None


@pytest.mark.parametrize("kind", ["m5", "limit"])
@pytest.mark.parametrize(
    ("cutoff", "available"),
    [
        ("2026-03-20T17:59:59Z", False),
        ("2026-03-20T18:00:00Z", True),
        ("2026-03-20T18:00:01Z", True),
    ],
)
def test_server_naive_outcomes_use_historical_offset_at_cutoff(kind, cutoff, available):
    idea = _idea()
    # With the historical UTC+2 server rule this resolution is 18:00Z. The
    # aware-UTC run cutoff must not compare it as though 20:00 were UTC.
    idea["resolved_at"] = "2026-03-20T20:00:00"
    idea["trade"]["at"] = "2026-03-20T20:00:00"
    idea["limit_trade"]["at"] = "2026-03-20T20:00:00"

    arm = _build(idea=idea, run=_run(cutoff))["outcomes"][kind]

    resolved_outcome = {"m5": "alvo", "limit": "stop"}[kind]
    assert arm["outcome"] == (resolved_outcome if available else None)


def test_zone_poc_ahead_is_direction_aware():
    long_observation = _build()
    short_idea = _idea()
    short_idea["direction"] = "short"
    short_observation = _build(idea=short_idea)

    assert long_observation["profile"]["poc"] == pytest.approx(1.5)
    assert long_observation["profile"]["observed_bars"] == 4
    assert long_observation["profile"]["session_end_utc"] == "2026-03-19T21:00:00Z"
    assert long_observation["profile"]["val"] == pytest.approx(0.0)
    assert long_observation["profile"]["vah"] == pytest.approx(3.0)
    assert long_observation["diagnostics"] == {
        "zone_in_value": True,
        "zone_poc_ahead_atr": pytest.approx(1.0),
        "sweep_nearest_value_atr": pytest.approx(0.5),
        "sweep_nearest_value_level": "vah",
        "stop_nearest_value_atr": pytest.approx(0.5),
        "stop_nearest_value_level": "val",
    }
    assert short_observation["diagnostics"]["zone_poc_ahead_atr"] == pytest.approx(-1.0)
    assert short_observation["diagnostics"]["zone_in_value"] is True


def test_missing_config_coverage_and_bad_idea_are_excluded_not_dropped():
    missing = build_observation(
        _run(), _idea(), _bars(), symbol_config=None, offset_for=historical_offset,
    )
    coverage = _build(config=_config(expected=5))
    bad_idea = _idea()
    bad_idea["levels"]["atr"] = 0.0
    invalid = _build(idea=bad_idea)

    assert missing["status"] == "excluded" and missing["exclusion_reason"] == "missing_symbol_config"
    assert coverage["status"] == "excluded" and coverage["exclusion_reason"] == "insufficient_coverage"
    assert invalid["status"] == "excluded" and invalid["exclusion_reason"] == "invalid_idea"
    for observation in (missing, coverage, invalid):
        assert observation["run_id"] == "run-1"
        assert observation["idea_id"] == "idea-1"
        assert observation["profile"] is None
        assert observation["profile_id"] is None
        assert observation["diagnostics"] is None
        assert len(observation["idea_hash"]) == 64


def test_profile_key_is_stable_scoped_and_idea_hash_covers_the_full_idea():
    idea = _idea()
    original = deepcopy(idea)
    session = previous_value_session(DETECTED, "M15", historical_offset)
    key = profile_key(idea, session, _config())

    assert key == profile_key(deepcopy(idea), deepcopy(session), _config())
    assert len(key) == 64 and all(character in "0123456789abcdef" for character in key)
    changed_symbol = deepcopy(idea)
    changed_symbol["canonical_symbol"] = "OTHER"
    assert profile_key(changed_symbol, session, _config()) != key
    changed_session = {**session, "session_start_utc": "2026-03-17T21:00:00Z"}
    assert profile_key(idea, changed_session, _config()) != key
    assert profile_key(idea, session, SymbolProfileConfig(price_step=0.5, expected_m15_bars=3)) != key
    assert profile_key(idea, session, SymbolProfileConfig(price_step=1.0, expected_m15_bars=4)) != key

    observation = _build(idea=idea)
    changed_notification = deepcopy(idea)
    changed_notification["notified"].append("another-full-idea-change")
    assert _build(idea=changed_notification)["idea_hash"] != observation["idea_hash"]
    assert idea == original


@pytest.mark.parametrize(
    ("field", "wrong_value"),
    [
        ("expected_bars", 99),
        ("algorithm_version", "other_algorithm"),
        ("timeframe", "H1"),
        ("session_start_utc", "1999-01-01T00:00:00Z"),
        ("session_end_utc", "1999-01-02T00:00:00Z"),
        ("valid_from_utc", "1999-01-02T00:00:00Z"),
        ("valid_until_utc", "1999-01-03T00:00:00Z"),
        ("price_step", 0.25),
    ],
)
def test_mismatched_cached_profile_metadata_is_recomputed(field, wrong_value):
    fresh = _build()
    cached = deepcopy(fresh["profile"])
    cached[field] = wrong_value

    observation = _build(persisted_profile=cached)

    assert observation["status"] == "included"
    assert observation["profile"] == fresh["profile"]
    assert observation["profile"][field] != wrong_value


def _srv_bar(day, clock, low, high, close, volume):
    return {
        "time": f"2026-03-{day:02d}T{clock}:00",
        "open": close,
        "low": low,
        "high": high,
        "close": close,
        "tick_volume": volume,
    }


def _monday_idea():
    idea = _idea()
    # Monday 2026-03-23 19:15 server (UTC+2) -> 13:15 in New York.
    idea["detected_at"] = "2026-03-23T19:15:00"
    return idea


def _thursday_session_bars():
    # Thu 17h -> Fri 17h NY = Mar 19 21:00 UTC -> Mar 20 21:00 UTC
    # (server Mar 19 23:00+). expected_m15_bars=3 in _config().
    return [
        _srv_bar(19, "23:00", 0.0, 3.0, 1.5, 12.0),
        _srv_bar(19, "23:15", 1.0, 2.0, 1.5, 2.0),
        _srv_bar(19, "23:30", 3.0, 4.0, 3.5, 1.0),
    ]


def test_monday_idea_steps_back_over_the_weekend_to_friday():
    observation = _build(idea=_monday_idea(), bars=_thursday_session_bars())

    assert observation["status"] == "included"
    assert observation["profile"]["session_start_utc"] == "2026-03-19T21:00:00Z"
    assert observation["profile"]["session_end_utc"] == "2026-03-20T21:00:00Z"
    assert observation["profile"]["observed_bars"] == 3


def test_friday_partial_session_does_not_halt_the_weekend_walk():
    # One Friday-evening bar (Fri 17h-Sat 17h NY) is insufficient coverage,
    # not a verdict: the walk must continue to Friday's full session.
    bars = [
        *_thursday_session_bars(),
        _srv_bar(20, "23:00", 0.0, 1.0, 0.5, 5.0),  # Mar 20 21:00 UTC, Friday session open
    ]
    observation = _build(idea=_monday_idea(), bars=bars)

    assert observation["status"] == "included"
    assert observation["profile"]["session_end_utc"] == "2026-03-20T21:00:00Z"
    assert observation["profile"]["observed_bars"] == 3


def test_weekday_gap_is_excluded_without_stepping_back():
    idea = _idea()
    # Wednesday 2026-03-25 19:15 server -> Tuesday's session, a weekday.
    idea["detected_at"] = "2026-03-25T19:15:00"
    observation = _build(idea=idea, bars=[])

    assert observation["status"] == "excluded"
    assert observation["exclusion_reason"] == "no_profile_bars"
