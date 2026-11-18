"""Position-transition alert rules: 60s throttle, day P/L consolidation,
consecutive-loss streak and the withdrawal reminder (operation result by equity)."""
from __future__ import annotations

import time
from types import SimpleNamespace

import pandas as pd
import pytest

from services.alert_service import AlertService, SOUND_WITHDRAWAL_REMINDER


def _service() -> AlertService:
    """A lightweight AlertService: providers replaced by recorders."""
    svc = object.__new__(AlertService)
    svc.last_position_count = None
    svc.last_all_positions_closed_alert = None
    svc.triggered_financial_alerts = set()
    svc._new_position_alert_until = 0.0
    svc._day_consecutive_losses = 0
    svc._last_day_profit_at_flat = None
    svc._operation_start_equity = None
    svc._withdrawal_due_at = None
    svc._withdrawal_next_reminder_at = None
    svc._withdrawal_target_profit = 0.0
    svc._withdrawal_scheduled_at = None
    svc._withdrawal_last_alert_at = None
    svc.alert_history = []
    svc._history_lock = __import__("threading").RLock()
    svc.data_storage = SimpleNamespace(
        save_alert_history=lambda *a, **k: None,
        load_alerts_config=lambda: {},
        load_withdrawal_state=lambda: {},
        save_withdrawal_state=lambda state: None,
    )
    svc.sent = {"desktop": [], "ntfy": []}
    svc.sounds = []
    svc.send_desktop_notification = lambda title, message: svc.sent["desktop"].append((title, message)) or True
    svc.send_ntfy_notification = lambda title, message, **k: svc.sent["ntfy"].append((title, message)) or True
    svc.send_sound_alert = lambda *a, **k: svc.sounds.append(k.get("alert_type") or a) or True
    return svc


def _positions(n: int = 1) -> pd.DataFrame:
    return pd.DataFrame([
        {"ticket": 100 + i, "symbol": "XAUUSD", "type": "buy", "volume": 0.1}
        for i in range(n)
    ])


# ------------------------------------------------------------------ throttle
def test_new_position_alerts_once_per_60s():
    svc = _service()
    svc.check_new_positions(1, _positions())          # seed
    svc.check_new_positions(2, _positions(2))         # first new -> alerts
    assert len(svc.sent["desktop"]) == 1
    svc.check_new_positions(3, _positions(3))         # inside 60s window -> silent
    svc.check_new_positions(4, _positions(4))
    assert len(svc.sent["desktop"]) == 1              # nothing new was announced
    svc._new_position_alert_until = time.time() - 1   # window elapsed
    svc.check_new_positions(5, _positions(5))
    assert len(svc.sent["desktop"]) == 2              # allowed again


# ------------------------------------------------------- day P/L consolidation
def test_flat_transition_carries_day_consolidation():
    svc = _service()
    svc.check_new_positions(1, _positions())
    svc.check_new_positions(0, _positions(0), closed_profit=35.0, closed_count=1,
                            day_profit=80.0, day_trades=3)
    assert any("Resultado do dia: +80.00" in msg and "3 trade(s)" in msg
               for _, msg in svc.sent["desktop"])
    assert svc.sent["ntfy"] and "Dia: +80.00" in svc.sent["ntfy"][0][1]
    hist = [h for h in svc.alert_history if h["type"] == "all_positions_closed"]
    assert hist and hist[0]["day_profit"] == 80.0 and hist[0]["day_trades"] == 3


# ---------------------------------------------------------------- loss streak
def test_consecutive_loss_streak_counts_only_when_day_profit_drops():
    svc = _service()
    svc.check_new_positions(1, _positions())
    # 1st losing close (streak 1 -> no alert)
    svc.check_new_positions(0, _positions(0), closed_profit=-10.0, day_profit=90.0)
    assert not any("perda" in (t or "").lower() for t, _ in svc.sent["desktop"])
    # position opens and closes losing again (streak 2 -> alert)
    svc.check_new_positions(1, _positions())
    svc.check_new_positions(0, _positions(0), closed_profit=-15.0, day_profit=75.0)
    assert any("2ª perda" in t for t, _ in svc.sent["desktop"])
    # a profitable close resets the streak
    sent_after_reset = len(svc.sent["desktop"])
    svc.check_new_positions(1, _positions())
    svc.check_new_positions(0, _positions(0), closed_profit=20.0, day_profit=95.0)
    assert svc._day_consecutive_losses == 0
    # next drop starts counting again (streak 1, no alert)
    svc.check_new_positions(1, _positions())
    svc.check_new_positions(0, _positions(0), closed_profit=-5.0, day_profit=90.0)
    assert svc._day_consecutive_losses == 1
    assert not any("perda seguida" in t for t, _ in svc.sent["desktop"][sent_after_reset:])


def test_consecutive_losses_fires_ONCE_per_flat_transition_not_on_every_poll():
    """THE 40-ALERT BUG: the consecutive losses counter incremented on EVERY
    poll while flat (every 1s), firing alert_consecutive_losses 40+ times.

    The fix: the counter only increments on the open→flat TRANSITION, never
    on subsequent polls that still see 0 positions."""
    svc = _service()
    # Open a position, then close it at a loss (streak 1 -> no alert)
    svc.check_new_positions(1, _positions())
    svc.check_new_positions(0, _positions(0), closed_profit=-10.0, day_profit=90.0)
    assert svc._day_consecutive_losses == 1

    # Open and close losing again (streak 2 -> alert fires ONCE)
    svc.check_new_positions(1, _positions())
    svc.check_new_positions(0, _positions(0), closed_profit=-15.0, day_profit=75.0)
    assert svc._day_consecutive_losses == 2
    alerts_after_transition = len(svc.sent["desktop"])

    # NOW: stay flat for 40 more polls (simulating the notification loop)
    # The counter must NOT increment, and NO additional alerts must fire
    for _ in range(40):
        svc.check_new_positions(0, _positions(0), closed_profit=-15.0, day_profit=75.0)

    assert svc._day_consecutive_losses == 2  # unchanged
    assert len(svc.sent["desktop"]) == alerts_after_transition  # no new alerts


def test_withdrawal_reminder_does_not_refire_while_flat():
    """The withdrawal reminder must not re-schedule while the account stays flat."""
    svc = _service()
    # Flat transition with profit -> schedules withdrawal check
    svc.check_new_positions(1, _positions())
    svc.check_new_positions(0, _positions(0), closed_profit=50.0, day_profit=60.0)
    assert svc._withdrawal_due_at is not None
    scheduled_at = svc._withdrawal_due_at
    # Stay flat for many polls — the withdrawal should NOT re-schedule
    for _ in range(10):
        svc.check_new_positions(0, _positions(0), closed_profit=0.0, day_profit=60.0)
    assert svc._withdrawal_due_at == scheduled_at  # unchanged


# ------------------------------------------------------- withdrawal reminder
def test_withdrawal_reminder_scheduled_only_above_threshold():
    svc = _service()
    svc.schedule_withdrawal_check(20.0)
    assert svc._withdrawal_due_at is None           # below $25 -> nothing scheduled
    svc.schedule_withdrawal_check(60.0)
    assert svc._withdrawal_due_at is not None
    assert not svc.withdrawal_check_due(now=time.time())          # not due yet (1h)
    assert svc.withdrawal_check_due(now=time.time() + 3601)


def test_withdrawal_reminder_fires_and_repeats_every_3h():
    svc = _service()
    svc.schedule_withdrawal_check(60.0)
    t0 = time.time()
    due = t0 + 3601
    # WD found -> cancelled without alert
    assert svc.check_withdrawal_reminder(has_withdrawal=True, now=due) is False
    assert svc._withdrawal_due_at is None
    # reschedule: no WD -> fires once, then only after 3h
    svc.schedule_withdrawal_check(60.0)
    assert svc.check_withdrawal_reminder(has_withdrawal=False, now=due) is True
    assert any("Saque não realizado" in t for t, _ in svc.sent["desktop"])
    assert svc.check_withdrawal_reminder(has_withdrawal=False, now=due + 60) is False
    assert svc.check_withdrawal_reminder(has_withdrawal=False, now=due + 3 * 3600 + 1) is True


def test_withdrawal_unknown_mt5_read_keeps_pending_without_firing():
    svc = _service()
    svc.schedule_withdrawal_check(60.0)
    due = time.time() + 3601
    assert svc.check_withdrawal_reminder(has_withdrawal=None, now=due) is False
    assert svc._withdrawal_due_at is not None                      # still pending


# ------------------------------------- withdrawal reminder: operation by equity
def test_withdrawal_reminder_uses_operation_equity_not_day_profit():
    """O caso real de 17/11: operação fechou +133.06 com o dia em -7.68.

    O critério é o resultado da operação (equity flat − equity na abertura), então
    o lembrete PRECISA ser agendado mesmo com o dia-calendário negativo.
    """
    svc = _service()
    svc.check_new_positions(1, _positions(), equity=1000.0)          # flat -> open
    svc.check_new_positions(0, _positions(0), closed_profit=133.06,
                            day_profit=-7.68, day_trades=138, equity=1133.06)
    assert svc._withdrawal_due_at is not None
    assert svc._withdrawal_target_profit == pytest.approx(133.06)
    # A base do cálculo sobrevive ao fechamento da operação (o painel mostra ela).
    assert svc.withdrawal_state()['operation_start_equity'] == pytest.approx(1000.0)
    assert svc._operation_start_equity is None        # âncora viva liberada


def test_withdrawal_reminder_not_scheduled_for_losing_operation():
    """Dia positivo mas operação no prejuízo: nada a sacar, nada agendado."""
    svc = _service()
    svc.check_new_positions(1, _positions(), equity=1000.0)
    svc.check_new_positions(0, _positions(0), closed_profit=-10.0,
                            day_profit=500.0, equity=990.0)
    assert svc._withdrawal_due_at is None


def test_withdrawal_reminder_equity_below_threshold_is_not_scheduled():
    svc = _service()
    svc.check_new_positions(1, _positions(), equity=1000.0)
    svc.check_new_positions(0, _positions(0), closed_profit=24.0,
                            day_profit=24.0, equity=1024.0)
    assert svc._withdrawal_due_at is None


def test_withdrawal_reminder_threshold_is_configurable():
    svc = _service()
    svc.data_storage.load_alerts_config = lambda: {
        'withdrawal_reminder': {'enabled': True, 'min_profit': 200.0}}
    svc.schedule_withdrawal_check(150.0)
    assert svc._withdrawal_due_at is None
    svc.data_storage.load_alerts_config = lambda: {
        'withdrawal_reminder': {'enabled': True, 'min_profit': 100.0}}
    svc.schedule_withdrawal_check(150.0)
    assert svc._withdrawal_due_at is not None


def test_withdrawal_reminder_disabled_in_settings():
    svc = _service()
    svc.data_storage.load_alerts_config = lambda: {
        'withdrawal_reminder': {'enabled': False, 'min_profit': 1.0}}
    svc.schedule_withdrawal_check(500.0)
    assert svc._withdrawal_due_at is None


def test_withdrawal_reminder_fires_with_its_own_sound():
    svc = _service()
    svc.schedule_withdrawal_check(60.0)
    due = time.time() + 3601
    assert svc.check_withdrawal_reminder(has_withdrawal=False, now=due) is True
    assert SOUND_WITHDRAWAL_REMINDER in svc.sounds
    assert any("Operação encerrada com lucro" in msg for _, msg in svc.sent["desktop"])


def test_operation_equity_anchor_survives_restart():
    """Restart no meio da operação: a âncora gravada continua valendo."""
    saved = {}
    svc = _service()
    svc.data_storage.save_withdrawal_state = lambda state: saved.update(state)
    svc.check_new_positions(1, _positions(), equity=1000.0)
    assert saved['operation_start_equity'] == pytest.approx(1000.0)

    revived = _service()
    revived.data_storage.load_withdrawal_state = lambda: dict(saved)
    revived._load_withdrawal_state()
    revived.last_position_count = 1
    revived.check_new_positions(0, _positions(0), closed_profit=0.0,
                                day_profit=-50.0, equity=1133.0)
    assert revived._withdrawal_due_at is not None
    assert revived._withdrawal_target_profit == pytest.approx(133.0)


def test_pending_withdrawal_reminder_survives_restart():
    saved = {}
    svc = _service()
    svc.data_storage.save_withdrawal_state = lambda state: saved.update(state)
    svc.schedule_withdrawal_check(80.0)
    assert saved['due_at'] is not None

    revived = _service()
    revived.data_storage.load_withdrawal_state = lambda: dict(saved)
    revived._load_withdrawal_state()
    assert revived._withdrawal_target_profit == pytest.approx(80.0)
    assert revived.withdrawal_check_due(now=saved['due_at'] + 1) is True
    assert revived.check_withdrawal_reminder(has_withdrawal=False,
                                             now=saved['due_at'] + 1) is True
