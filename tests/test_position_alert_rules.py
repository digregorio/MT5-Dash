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
    svc._withdrawal_scheduled_at = None
    svc._withdrawal_fired_count = 0
    svc._withdrawal_target_profit = 0.0
    svc._withdrawal_start_equity = None
    svc._withdrawal_last_alert_at = None
    svc._last_max_profit_alert_time = 0.0
    svc._last_min_profit_alert_time = 0.0
    svc._last_ntfy_max_profit_time = 0.0
    svc._last_ntfy_min_profit_time = 0.0
    svc._last_ntfy_max_profit_value = 0.0
    svc._last_ntfy_min_profit_value = 0.0
    svc._ntfy_profit_cooldown = 60.0
    svc._ntfy_profit_min_change = 5.0
    svc._profit_extreme_buffer = {
        "max": {"value": None, "previous": None, "time": 0.0, "pending": False},
        "min": {"value": None, "previous": None, "time": 0.0, "pending": False},
        "debounce_seconds": 3.0,
    }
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
    """Nova posição só alerta na transição flat->open, não em adições subsequentes."""
    svc = _service()
    svc.last_position_count = 0                       # começa em flat
    svc.check_new_positions(1, _positions())          # flat->open -> alerta
    assert len(svc.sent["desktop"]) == 1              # alertou flat->open
    svc.check_new_positions(2, _positions(2))         # open->open (mais posições) -> NÃO alerta
    svc.check_new_positions(3, _positions(3))
    svc.check_new_positions(4, _positions(4))
    assert len(svc.sent["desktop"]) == 1              # nada novo foi anunciado
    # Abre mais uma posição: em open NÃO deve alertar
    svc.check_new_positions(5, _positions(5))
    assert len(svc.sent["desktop"]) == 1              # mantém só o alerta do flat->open
    # Fecha todas as posições (open->flat)
    svc.check_new_positions(0, _positions(0), closed_profit=10.0, closed_count=5)
    assert len(svc.sent["desktop"]) == 2              # +1 alerta de operação encerrada
    # Agora flat->open novamente (após throttle de 60s)
    svc._new_position_alert_until = time.time() - 1   # window elapsed
    svc.check_new_positions(1, _positions())
    assert len(svc.sent["desktop"]) == 3              # alertou flat->open novamente (novo alerta de nova posição)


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
    """Ficar flat não reagenda nem reinicia a cadência do lembrete."""
    svc = _service()
    # Flat transition with profit -> schedules withdrawal check
    svc.check_new_positions(1, _positions())
    svc.check_new_positions(0, _positions(0), closed_profit=50.0, day_profit=60.0)
    assert svc._withdrawal_scheduled_at is not None
    scheduled_at = svc._withdrawal_scheduled_at
    # Stay flat for many polls — the withdrawal should NOT re-schedule
    for _ in range(10):
        svc.check_new_positions(0, _positions(0), closed_profit=0.0, day_profit=60.0)
    assert svc._withdrawal_scheduled_at == scheduled_at  # unchanged
    assert svc._withdrawal_fired_count == 0


# ------------------------------------------------------- withdrawal reminder
# Cadência padrão: 6 avisos de 10 em 10 min (1ª hora) + 6 de 30 em 30 min.
SCHEDULE_MINUTES = [10, 20, 30, 40, 50, 60, 90, 120, 150, 180, 210, 240]


def test_reminder_phases_parser_and_fallback():
    from services.alert_service import _parse_reminder_phases
    assert _parse_reminder_phases("10x6,30x6") == ((10.0, 6), (30.0, 6))
    assert _parse_reminder_phases("5x2, 15x3") == ((5.0, 2), (15.0, 3))
    # Entrada inválida cai no padrão em vez de deixar o lembrete sem cadência.
    assert _parse_reminder_phases("lixo") == ((10.0, 6), (30.0, 6))
    assert _parse_reminder_phases("") == ((10.0, 6), (30.0, 6))
    assert _parse_reminder_phases("0x5,-3x2") == ((10.0, 6), (30.0, 6))


def test_withdrawal_reminder_scheduled_only_above_threshold():
    svc = _service()
    svc.schedule_withdrawal_check(20.0)
    assert svc._withdrawal_scheduled_at is None      # below $25 -> nothing scheduled
    svc.schedule_withdrawal_check(60.0)
    assert svc._withdrawal_scheduled_at is not None
    t0 = svc._withdrawal_scheduled_at
    assert not svc.withdrawal_check_due(now=t0 + 599)   # 1º aviso só aos 10 min
    assert svc.withdrawal_check_due(now=t0 + 600)


def test_withdrawal_reminder_schedule_is_10min_then_30min():
    """6 avisos de 10 em 10 min na 1ª hora, depois 6 de 30 em 30 min, e para."""
    svc = _service()
    svc.schedule_withdrawal_check(60.0)
    t0 = svc._withdrawal_scheduled_at
    assert svc.withdrawal_settings()['schedule_minutes'] == SCHEDULE_MINUTES

    for minute in SCHEDULE_MINUTES:
        assert svc.check_withdrawal_reminder(has_withdrawal=False, now=t0 + minute * 60) is True, minute

    assert len(svc.sent["desktop"]) == 12
    assert svc._withdrawal_fired_count == 12
    # Cadência esgotada: não há mais aviso, nem um dia depois.
    assert svc.withdrawal_check_due(now=t0 + 24 * 3600) is False
    assert svc.check_withdrawal_reminder(has_withdrawal=False, now=t0 + 24 * 3600) is False
    assert len(svc.sent["desktop"]) == 12
    state = svc.withdrawal_state()
    assert state['scheduled'] is False and state['exhausted'] is True


def test_withdrawal_reminder_catches_up_without_a_burst():
    """Worker fora do ar: dispara UM aviso e pula os vencidos, sem despejar a fila."""
    svc = _service()
    svc.schedule_withdrawal_check(60.0)
    t0 = svc._withdrawal_scheduled_at
    now = t0 + 200 * 60          # 3h20 depois: vencidos até o aviso de 180 min
    assert svc.check_withdrawal_reminder(has_withdrawal=False, now=now) is True
    assert len(svc.sent["desktop"]) == 1
    assert svc._withdrawal_fired_count == 10        # pulou até o de 180 min
    assert svc.withdrawal_state()['next_due_at'] == pytest.approx(t0 + 210 * 60)


def test_withdrawal_reminder_fires_once_per_due_slot_not_every_poll():
    """O loop roda a cada 1s: entre dois avisos, nada é reenviado."""
    svc = _service()
    svc.schedule_withdrawal_check(60.0)
    t0 = svc._withdrawal_scheduled_at
    assert svc.check_withdrawal_reminder(has_withdrawal=False, now=t0 + 600) is True
    for second in range(601, 1200):
        assert svc.withdrawal_check_due(now=t0 + second) is False
    assert svc.check_withdrawal_reminder(has_withdrawal=False, now=t0 + 1199) is False
    assert len(svc.sent["desktop"]) == 1
    assert svc.check_withdrawal_reminder(has_withdrawal=False, now=t0 + 1200) is True


def test_withdrawal_unknown_mt5_read_keeps_pending_without_firing():
    svc = _service()
    svc.schedule_withdrawal_check(60.0)
    t0 = svc._withdrawal_scheduled_at
    assert svc.check_withdrawal_reminder(has_withdrawal=None, now=t0 + 600) is False
    assert svc._withdrawal_fired_count == 0            # still pending
    assert svc.withdrawal_check_due(now=t0 + 600) is True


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
    assert svc._withdrawal_scheduled_at is not None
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
    assert svc._withdrawal_scheduled_at is None


def test_withdrawal_reminder_equity_below_threshold_is_not_scheduled():
    svc = _service()
    svc.check_new_positions(1, _positions(), equity=1000.0)
    svc.check_new_positions(0, _positions(0), closed_profit=24.0,
                            day_profit=24.0, equity=1024.0)
    assert svc._withdrawal_scheduled_at is None


def test_withdrawal_reminder_threshold_is_configurable():
    svc = _service()
    svc.data_storage.load_alerts_config = lambda: {
        'withdrawal_reminder': {'enabled': True, 'min_profit': 200.0}}
    svc.schedule_withdrawal_check(150.0)
    assert svc._withdrawal_scheduled_at is None
    svc.data_storage.load_alerts_config = lambda: {
        'withdrawal_reminder': {'enabled': True, 'min_profit': 100.0}}
    svc.schedule_withdrawal_check(150.0)
    assert svc._withdrawal_scheduled_at is not None


def test_withdrawal_reminder_disabled_in_settings():
    svc = _service()
    svc.data_storage.load_alerts_config = lambda: {
        'withdrawal_reminder': {'enabled': False, 'min_profit': 1.0}}
    svc.schedule_withdrawal_check(500.0)
    assert svc._withdrawal_scheduled_at is None


def test_withdrawal_reminder_fires_with_its_own_sound():
    svc = _service()
    svc.schedule_withdrawal_check(60.0)
    t0 = svc._withdrawal_scheduled_at
    assert svc.check_withdrawal_reminder(has_withdrawal=False, now=t0 + 600) is True
    assert SOUND_WITHDRAWAL_REMINDER in svc.sounds
    assert any("Operação encerrada com lucro" in msg for _, msg in svc.sent["desktop"])
    # O aviso diz em que ponto da cadência está.
    assert any("aviso 1 de 12" in msg for _, msg in svc.sent["desktop"])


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
    assert revived._withdrawal_scheduled_at is not None
    assert revived._withdrawal_target_profit == pytest.approx(133.0)


def test_pending_withdrawal_reminder_survives_restart():
    saved = {}
    svc = _service()
    svc.data_storage.save_withdrawal_state = lambda state: saved.update(state)
    svc.schedule_withdrawal_check(80.0)
    assert saved['scheduled_at'] is not None
    assert saved['fired_count'] == 0

    revived = _service()
    revived.data_storage.load_withdrawal_state = lambda: dict(saved)
    revived._load_withdrawal_state()
    assert revived._withdrawal_target_profit == pytest.approx(80.0)
    due = saved['scheduled_at'] + 600
    assert revived.withdrawal_check_due(now=due) is True
    assert revived.check_withdrawal_reminder(has_withdrawal=False, now=due) is True
    assert revived._withdrawal_fired_count == 1
    # A cadência continua de onde parou, não do começo.
    assert revived.withdrawal_state()['next_due_at'] == pytest.approx(saved['scheduled_at'] + 1200)


def test_new_position_only_alerts_flat_to_open():
    """Nova posição em estado open NÃO gera alerta.
    
    Apenas a transição flat->open gera notificação de nova posição.
    Adições subsequentes enquanto há posições abertas são silenciosas.
    """
    svc = _service()
    svc.last_position_count = 0  # começa flat
    
    # flat -> open: gera alerta
    svc.check_new_positions(1, _positions())
    first_alert_count = len(svc.sent["desktop"])
    assert first_alert_count == 1  # alerta de "New Position Opened"
    
    # open -> open (mais posições): NÃO gera alerta
    svc.check_new_positions(3, _positions(3))
    # Verifica que não aumentou o número de alertas de nova posição
    assert len(svc.sent["desktop"]) == first_alert_count
    
    # open -> open (mais posições): ainda não alerta
    svc.check_new_positions(5, _positions(5))
    assert len(svc.sent["desktop"]) == first_alert_count
    
    # close all -> flat: gera alerta de operação encerrada
    svc.check_new_positions(0, _positions(0), closed_count=5)
    # Agora tem +1 alerta (de operação encerrada)
    assert len(svc.sent["desktop"]) == first_alert_count + 1


def test_withdrawal_found_cancels_the_whole_schedule():
    svc = _service()
    svc.schedule_withdrawal_check(60.0)
    t0 = svc._withdrawal_scheduled_at
    assert svc.check_withdrawal_reminder(has_withdrawal=False, now=t0 + 600) is True
    assert svc.check_withdrawal_reminder(has_withdrawal=True, now=t0 + 1200) is False
    assert svc._withdrawal_scheduled_at is None
    assert svc._withdrawal_fired_count == 0
    assert svc.withdrawal_check_due(now=t0 + 24 * 3600) is False

