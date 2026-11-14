import os
import pytest

from services.ict.notifier import IctNotifier, SOUNDS

# Test: toast failure consumes no budget

def test_failed_toast_is_not_sent_and_spends_no_budget(monkeypatch):
    n = IctNotifier(desktop=True, sound=True, per_day=1, ntfy=False)
    monkeypatch.setattr(n, "_toast", lambda *a, **kw: False)
    out = n.notify("in_zone", "t", ["l"])
    assert out == {**out, "sent": False, "reason": "toast_failed"}
    assert n.count == 0

# Test: DST kinds do not spend ICT budget

def test_dst_kinds_do_not_spend_the_ict_budget(monkeypatch):
    n = IctNotifier(desktop=True, sound=True, per_day=1, ntfy=False)
    monkeypatch.setattr(n, "_toast", lambda *a, **kw: True)
    # send 3 DST signals
    for _ in range(3):
        n.notify("dst_signal", "t", ["l"])
    assert n.notify("in_zone", "t", ["l"])["sent"] is True

# Test: hard kinds do not spend soft budget

def test_hard_kinds_do_not_spend_the_soft_budget(monkeypatch):
    n = IctNotifier(desktop=True, sound=True, per_day=1, ntfy=False)
    monkeypatch.setattr(n, "_toast", lambda *a, **kw: True)
    n.notify("target", "t", ["l"])  # hard kind should bypass budget count
    assert n.notify("in_zone", "t", ["l"])["sent"] is True

# Test: DST kinds have their own sounds distinct

def test_dst_kinds_have_their_own_sounds():
    assert SOUNDS["dst_signal"] != SOUNDS["armed"]
    assert "dst_closed" in SOUNDS
