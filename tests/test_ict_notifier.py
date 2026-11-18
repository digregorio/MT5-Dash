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

# Test: global sound toggle (alerts_config) silences ICT sounds

def test_ict_notifier_sound_default_respects_global_toggle(monkeypatch):
    import services.data_storage as storage_module
    monkeypatch.setattr(
        storage_module, "DataStorage",
        type("Storage", (), {"load_alerts_config": lambda self: {"alert_settings": {"sound_enabled": False}}}),
    )
    n = IctNotifier(desktop=False, ntfy=False)
    assert n.sound is False

    monkeypatch.setattr(
        storage_module, "DataStorage",
        type("Storage", (), {"load_alerts_config": lambda self: {"alert_settings": {"sound_enabled": True}}}),
    )
    assert IctNotifier(desktop=False, ntfy=False).sound is True

    # Explicit override always wins over the persisted toggle.
    assert IctNotifier(desktop=False, sound=True, ntfy=False).sound is True


def test_ict_notifier_live_toggle_silences_without_restart(monkeypatch):
    import services.data_storage as storage_module
    enabled = {"alert_settings": {"sound_enabled": True}}
    monkeypatch.setattr(
        storage_module, "DataStorage",
        type("Storage", (), {"load_alerts_config": lambda self: enabled}),
    )
    n = IctNotifier(desktop=True, sound=True, per_day=10, ntfy=False)
    played = []
    monkeypatch.setattr(n, "_play", lambda kind: played.append(kind))
    monkeypatch.setattr(n, "_toast", lambda *a, **kw: True)
    assert n.notify("in_zone", "t", ["l"])["channels"]["sound"] is True
    assert played == ["in_zone"]
    enabled["alert_settings"]["sound_enabled"] = False
    out = n.notify("in_zone", "t", ["l"])
    assert out["channels"]["sound"] is False
    assert played == ["in_zone"], "toggle desligado não pode tocar som novo"
    assert n.status()["sound"] is False


def test_ict_notifier_explicit_sound_false_stays_off(monkeypatch):
    import services.data_storage as storage_module
    monkeypatch.setattr(
        storage_module, "DataStorage",
        type("Storage", (), {"load_alerts_config": lambda self: {"alert_settings": {"sound_enabled": True}}}),
    )
    n = IctNotifier(desktop=True, sound=False, ntfy=False)
    assert n._live_sound() is False
