"""Confirmation must not skip unknown market history or undercount known coarse time."""
from datetime import timedelta

import pytest

from services.ict import ideas
from test_ict_ideas import APPROACH, START, drift, h1_rows, m5_rows, make_idea, mirror, to_h1


@pytest.mark.parametrize("short", [False, True])
def test_missing_invalidation_bar_cannot_turn_into_a_confirmed_winner(short):
    rows = APPROACH[:8] + [(99.9, 98.5, 98.8)] + APPROACH[9:] + drift(101.2, 104.5, 60)
    full = m5_rows(mirror(rows) if short else rows)
    idea = make_idea("short", target=96) if short else make_idea()
    assert ideas.evaluate(idea, to_h1(full), full)["state"] == "invalidada"
    sparse = [b for b in full if b["time"] != (START + timedelta(minutes=40)).isoformat()]
    result = ideas.evaluate(idea, to_h1(full), sparse)
    assert result["confirmation"] is None
    assert result["outcome"] is None
    assert result["m5_coverage"] is False
    assert result["state"] == "sem_m5"


def test_single_m5_echo_cannot_freeze_a_ten_hour_confirmation_clock():
    coarse = h1_rows([(100.5, 99.8, 100.2)] * 10, START)
    result = ideas.evaluate(make_idea(), coarse, m5_rows([(100.5, 99.8, 100.2)]))
    assert result["state"] == "sem_m5"
    assert result["m5_coverage"] is False
    assert result["resolved_at"] == "2026-10-20T14:00:00"


def test_gap_after_valid_zone_touch_blocks_later_confirmation_and_counts_coarse_time():
    rows = APPROACH[:8] + [(100.3, 99.7, 100)] * 4
    full = m5_rows(rows + drift(100, 104.5, 60))
    sparse = full[:12] + full[24:]
    result = ideas.evaluate(make_idea(), to_h1(full), sparse)
    assert result["confirmation"] is None
    assert result["m5_coverage"] is False
    assert result["state"] == "sem_m5"
    assert result["resolved_at"] == "2026-10-20T14:30:00"


def test_unexplained_m5_gap_without_coarse_data_is_not_a_market_closure():
    full = m5_rows(APPROACH + drift(101.2, 104.5, 24))
    sparse = full[:8] + full[9:]
    result = ideas.evaluate(make_idea(), [], sparse)
    assert result["confirmation"] is None
    assert result["m5_coverage"] is False
    assert result["state"] == "na_zona"
    # No evidence for the missing five minutes: do not invent trading time either.
    assert result["window"]["used_minutes"] == 145


def test_missing_m5_interval_before_confirmation_is_not_filled_by_duplicate_timestamps():
    full = m5_rows(APPROACH + drift(101.2, 104.5, 60))
    sparse = full[:8] + [full[7]] + full[9:]
    result = ideas.evaluate(make_idea(), to_h1(full), sparse)
    assert result["confirmation"] is None
    assert result["m5_coverage"] is False


def test_confirmation_before_a_later_feed_gap_is_preserved():
    full = m5_rows(APPROACH + drift(101.2, 104.5, 24))
    result = ideas.evaluate(make_idea(), to_h1(full), full[:12] + full[24:])
    assert result["confirmation"]["at"] == "2026-10-20T10:55:00"
    assert result["state"] == "alvo"


def test_confirmation_timeout_inside_an_incomplete_hour_does_not_gain_extra_time():
    full = m5_rows(APPROACH[:8] + [(100.3, 99.7, 100)] * 52)
    sparse = full[:12] + full[24:48]
    result = ideas.evaluate(make_idea(), to_h1(full), sparse)
    assert result["state"] == "sem_m5"
    assert result["resolved_at"] == "2026-10-20T14:30:00"


def test_known_invalidation_after_the_confirmation_deadline_does_not_rewrite_expiry():
    full = m5_rows(APPROACH[:8] + [(100.3, 99.7, 100)] * 51 + [(99.7, 98.8, 98.9)])
    sparse = full[:12] + full[24:48] + full[-1:]
    result = ideas.evaluate(make_idea(), to_h1(full), sparse)
    assert result["state"] == "sem_m5"
    assert result["resolved_at"] == "2026-10-20T14:30:00"
