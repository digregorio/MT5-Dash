"""The exact modular close must not wait for an extra full period."""
import pytest

from services.ict.alert_worker import _next_close_delay


def test_exact_close_keeps_only_minimum_delay():
    assert _next_close_delay(300, 0.0, now=600.0) == 30.0


@pytest.mark.parametrize(
    ("now", "expected"),
    [(599.0, 30.0), (570.0, 40.0), (601.0, 309.0)],
)
def test_close_schedule_preserves_grace_and_floor(now, expected):
    assert _next_close_delay(300, 0.0, now=now) == expected


@pytest.mark.parametrize("seconds", [300, 900, 3600, 14400])
@pytest.mark.parametrize("offset", [0.0, 5.5, -3.25])
def test_exact_close_with_fractional_offsets(seconds, offset):
    now = seconds * 3 - offset * 3600

    assert _next_close_delay(seconds, offset, now=now) == 30.0


def test_just_before_and_after_close_are_distinct():
    before = _next_close_delay(300, 0.0, now=600.0 - 0.001)
    after = _next_close_delay(300, 0.0, now=600.0 + 0.001)

    assert before == 30.0
    assert after == pytest.approx(309.999)
