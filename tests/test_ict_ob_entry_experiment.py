"""Offline paired entry experiments must preserve native limit semantics and coverage."""
from __future__ import annotations

from copy import deepcopy
from datetime import datetime, timedelta, timezone

import pytest

from services.ict import ideas
from services.ict.ob_entry_experiment import entry_for_cap, evaluate_pair, net_r

UTC = timezone.utc
START = datetime(2026, 1, 5, 10, 0, tzinfo=UTC)
CUTOFF = START + timedelta(hours=2)


def make_idea(direction: str = "long", *, atr: float = 2.0) -> dict:
    long = direction == "long"
    setup = {
        "setup_id": f"OB-{direction}",
        "symbol": "TEST",
        "canonical_symbol": "TEST",
        "timeframe": "M15",
        "direction": direction,
        "bias": "bullish" if long else "bearish",
        "zone_id": "Z-OB",
        "zone_kind": "OB",
        "zone_top": 104.0 if long else 100.0,
        "zone_bottom": 100.0 if long else 96.0,
        "zone_ce": 102.0 if long else 98.0,
        "score": 80,
        "tier": "A",
        "levels": {
            "entry_ref": 104.0 if long else 96.0,
            "stop": 99.0 if long else 101.0,
            "target": 110.0 if long else 90.0,
            "atr": atr,
        },
    }
    return ideas.idea_from_setup(setup, source="replay", detected_at=START.isoformat())


def bar(minutes: int, high: float, low: float, close: float | None = None) -> dict:
    opened = START + timedelta(minutes=minutes)
    close = (high + low) / 2 if close is None else close
    return {
        "time": opened.isoformat(),
        "open": close,
        "high": high,
        "low": low,
        "close": close,
        "volume": 1,
    }


def run_pair(idea: dict, rows: list[dict], *, cutoff: datetime = CUTOFF) -> dict:
    return evaluate_pair(idea, rows, [], tick_size=0.25, cutoff=cutoff)


def test_cap_mirrors_long_and_short() -> None:
    long = make_idea("long")
    short = make_idea("short")
    snapshots = deepcopy((long, short))

    assert entry_for_cap(long, tick_size=0.25) == pytest.approx(102.0)
    assert entry_for_cap(short, tick_size=0.25) == pytest.approx(98.0)
    assert (long, short) == snapshots
    assert long["levels"]["stop"] == 99.0 and long["levels"]["target"] == 110.0
    assert short["levels"]["stop"] == 101.0 and short["levels"]["target"] == 90.0


def test_coarse_tick_rejects_variant() -> None:
    assert entry_for_cap(make_idea(), tick_size=4.0) is None
    assert entry_for_cap(make_idea("short"), tick_size=4.0) is None


def test_baseline_matches_native_limit() -> None:
    idea = make_idea()
    rows = [
        bar(-15, 106.0, 100.0),  # Before detection: cannot fill either arm.
        bar(0, 105.5, 103.0),
        bar(15, 111.0, 103.8),
    ]
    native = ideas.evaluate(deepcopy(idea), rows, [], now=CUTOFF.replace(tzinfo=None))

    pair = run_pair(idea, rows)

    assert native["limit_outcome"] == "alvo"
    assert pair["original"]["status"] == "closed"
    assert pair["original"]["entry"] == 104.0
    assert pair["original"]["stop"] == 99.0
    assert pair["original"]["target"] == 110.0
    assert pair["original"]["gross_r"] == pytest.approx(native["limit_r"])
    assert pair["original"]["fill_interval"] == {
        "start": "2026-01-05T10:00:00+00:00",
        "end": "2026-01-05T10:15:00+00:00",
    }
    assert pair["cap_1atr"]["entry"] == 102.0


def test_cap_can_miss_fill() -> None:
    rows = [bar(0, 105.5, 103.0), bar(15, 111.0, 103.8)]

    pair = run_pair(make_idea(), rows)

    assert pair["original"]["status"] == "closed"
    assert pair["original"]["gross_r"] == pytest.approx(1.2)
    assert pair["cap_1atr"]["status"] == "not_entered"
    assert pair["cap_1atr"]["gross_r"] == 0.0
    assert pair["cap_1atr"]["fill_interval"] is None


def test_target_without_fill_in_both_arms_is_proven_no_fill() -> None:
    rows = [bar(0, 108.0, 104.5), bar(15, 111.0, 104.5)]

    pair = run_pair(make_idea(), rows)

    assert pair["original"]["status"] == "not_entered"
    assert pair["cap_1atr"]["status"] == "not_entered"
    assert pair["original"]["gross_r"] == pair["cap_1atr"]["gross_r"] == 0.0
    for arm_name in ("original", "cap_1atr"):
        assert pair[arm_name]["resolution_interval"] == {
            "start": "2026-01-05T10:15:00+00:00",
            "end": "2026-01-05T10:30:00+00:00",
        }


def test_gap_and_open_are_not_no_fill() -> None:
    complete = [bar(0, 105.0, 103.0), bar(15, 106.0, 103.0), bar(30, 111.0, 103.5)]
    with_gap = [complete[0], complete[2]]

    assert run_pair(make_idea(), complete)["cap_1atr"]["status"] == "not_entered"
    gapped = run_pair(make_idea(), with_gap)["cap_1atr"]
    assert gapped["status"] == "censored"
    assert gapped["gross_r"] is None
    assert gapped["reason"] == "coverage_gap"

    open_pair = run_pair(
        make_idea(),
        [bar(0, 105.0, 101.5)],
        cutoff=START + timedelta(minutes=15),
    )
    for arm in ("original", "cap_1atr"):
        assert open_pair[arm]["status"] == "censored"
        assert open_pair[arm]["gross_r"] is None
        assert open_pair[arm]["reason"] == "open_at_cutoff"
        assert open_pair[arm]["fill_interval"] is not None


def test_coverage_gap_preserves_only_a_fill_with_complete_prefix() -> None:
    after_fill = [bar(0, 105.0, 101.5), bar(30, 105.0, 103.0)]
    pair = run_pair(make_idea(), after_fill, cutoff=START + timedelta(minutes=45))

    for arm_name in ("original", "cap_1atr"):
        assert pair[arm_name]["status"] == "censored"
        assert pair[arm_name]["reason"] == "coverage_gap"
        assert pair[arm_name]["fill_interval"] == {
            "start": "2026-01-05T10:00:00+00:00",
            "end": "2026-01-05T10:15:00+00:00",
        }

    before_fill = [bar(0, 105.0, 104.5), bar(30, 106.0, 101.5)]
    uncertain = run_pair(make_idea(), before_fill, cutoff=START + timedelta(minutes=45))
    for arm_name in ("original", "cap_1atr"):
        assert uncertain[arm_name]["status"] == "censored"
        assert uncertain[arm_name]["fill_interval"] is None


def test_frozen_confirmed_state_does_not_reuse_original_limit_for_cap() -> None:
    idea = make_idea()
    idea.update({
        "state": "confirmada",
        "confirmation": {"at": "2026-01-05T10:30:00+00:00", "price": 104.5, "level": 104.0},
        "zone_entry": {"at": "2026-01-05T10:00:00+00:00", "bar_minutes": 15, "price": 104.0},
        "limit_trade": {"status": "alvo", "entry": 104.0, "r": 1.2, "at": "2026-01-05T10:30:00+00:00"},
        "limit_outcome": "alvo",
        "limit_r": 1.2,
    })
    rows = [bar(0, 105.5, 103.0), bar(15, 111.0, 103.8)]

    pair = run_pair(idea, rows)

    assert pair["original"]["status"] == "closed"
    assert pair["cap_1atr"]["status"] == "not_entered"
    assert pair["cap_1atr"]["gross_r"] == 0.0
    assert pair["cap_1atr"]["fill_interval"] is None


def test_cost_scales_with_risk() -> None:
    assert net_r(1.2, entry=104.0, stop=99.0, roundtrip_price=0.30) == pytest.approx(1.14)
    assert net_r(1.2, entry=102.0, stop=99.0, roundtrip_price=0.30) == pytest.approx(1.10)
    with pytest.raises(ValueError):
        net_r(float("nan"), entry=104.0, stop=99.0, roundtrip_price=0.30)
    with pytest.raises(ValueError):
        net_r(float("inf"), entry=104.0, stop=99.0, roundtrip_price=0.30)
    with pytest.raises(ValueError):
        net_r(0.0, entry=1e-308, stop=0.0, roundtrip_price=1e308)
