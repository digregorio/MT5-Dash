import json
import sys
from types import SimpleNamespace

import pandas as pd

from services.alert_service import (
    AlertService,
    SOUND_ALL_POSITIONS_CLOSED_LOSS,
    SOUND_ALL_POSITIONS_CLOSED_PROFIT,
    SOUND_CROSS_ZERO_UP,
    SOUND_MAX_PROFIT,
)
from services.data_storage import DataStorage
from services.notification_service import NotificationService
from services.notifications.sound import SoundNotificationProvider


def _bare_alert_service():
    service = object.__new__(AlertService)
    service.last_position_count = None
    service.last_all_positions_closed_alert = None
    service.send_desktop_notification = lambda *args, **kwargs: True
    service.send_ntfy_notification = lambda *args, **kwargs: True
    service._add_to_history = lambda alert: None
    service._get_timestamp = lambda: "2026-10-22 00:00:00"
    return service


def test_first_position_snapshot_seeds_without_replaying_positions():
    service = _bare_alert_service()
    calls = []
    service.alert_new_position = lambda *args: calls.append(("new", args))
    service.alert_all_positions_closed = lambda *args: calls.append(("closed", args))
    positions = pd.DataFrame([
        {"ticket": 1, "symbol": "EURUSD", "type": "BUY", "volume": 0.1},
        {"ticket": 2, "symbol": "GBPUSD", "type": "SELL", "volume": 0.2},
    ])

    service.check_new_positions(2, positions)

    assert service.last_position_count == 2
    assert calls == []


def test_all_positions_closed_uses_accumulated_count_and_realized_profit():
    service = _bare_alert_service()
    service.last_position_count = 1
    calls = []
    service.alert_new_position = lambda *args: None
    service.alert_all_positions_closed = lambda count, profit: calls.append((count, profit))

    service.check_new_positions(
        0,
        pd.DataFrame(),
        closed_count=3,
        closed_profit=-42.5,
    )

    assert calls == [(3, -42.5)]
    assert service.last_position_count == 0


def test_all_positions_closed_has_distinct_profit_and_loss_sounds():
    service = _bare_alert_service()
    sounds = []
    history = []
    service.send_sound_alert = lambda **kwargs: sounds.append(kwargs["alert_type"])
    service._add_to_history = history.append

    service.alert_all_positions_closed(2, 125.0)
    service.last_all_positions_closed_alert = None
    service.alert_all_positions_closed(2, -50.0)

    assert sounds == [
        SOUND_ALL_POSITIONS_CLOSED_PROFIT,
        SOUND_ALL_POSITIONS_CLOSED_LOSS,
    ]
    assert [event["outcome"] for event in history] == ["profit", "loss"]


def test_all_positions_closed_patterns_are_distinct(monkeypatch):
    beeps = []
    fake_winsound = SimpleNamespace(Beep=lambda frequency, duration: beeps.append((frequency, duration)))
    monkeypatch.setitem(sys.modules, "winsound", fake_winsound)
    provider = SoundNotificationProvider(enabled=True)

    provider._play_sound(SOUND_ALL_POSITIONS_CLOSED_PROFIT, 1000, 500)
    profit_pattern = list(beeps)
    beeps.clear()
    provider._play_sound(SOUND_ALL_POSITIONS_CLOSED_LOSS, 1000, 500)
    loss_pattern = list(beeps)

    assert profit_pattern[0][0] == 523
    assert profit_pattern[-1][0] == 1568
    assert loss_pattern[0][0] == 392
    assert loss_pattern[-1][0] == 196
    assert profit_pattern != loss_pattern


def test_disabled_max_profit_key_is_respected():
    service = object.__new__(AlertService)
    service.data_storage = type(
        "Storage",
        (),
        {"load_alerts_config": lambda self: {"sound_settings": {
            SOUND_MAX_PROFIT: {"enabled": False},
        }}},
    )()
    sent = []
    service._sound = type("Sound", (), {"send": lambda self, *args, **kwargs: sent.append(kwargs)})()

    assert service.send_sound_alert(alert_type=SOUND_MAX_PROFIT) is False
    assert sent == []


def test_legacy_sound_aliases_are_migrated_and_retired_keys_pruned(tmp_path, monkeypatch):
    import services.data_storage as storage_module

    config_file = tmp_path / "alerts_config.json"
    config_file.write_text(json.dumps({
        "sound_settings": {
            "max_profit": {"enabled": False},
            "zero_cross_up": {"enabled": False},
            "price_alert": {"enabled": True},
            "all_positions_closed": {"enabled": False},
        },
    }), encoding="utf-8")
    monkeypatch.setattr(storage_module, "ALERTS_FILE", config_file)

    config = object.__new__(DataStorage).load_alerts_config()
    sound_settings = config["sound_settings"]

    assert sound_settings["new_max_profit"] == {"enabled": False}
    assert sound_settings["profit_cross_zero_up"] == {"enabled": False}
    assert "price_alert" not in sound_settings
    assert "all_positions_closed" not in sound_settings
    assert sound_settings["all_positions_closed_profit"]["enabled"] is True


def test_cross_zero_uses_persisted_profit_cross_zero_key():
    service = _bare_alert_service()
    sounds = []
    service.send_sound_alert = lambda **kwargs: sounds.append(kwargs["alert_type"])

    service.alert_profit_cross_zero(10.0, "up")

    assert sounds == [SOUND_CROSS_ZERO_UP]


def test_trade_journal_returns_realized_profit_for_flat_transition():
    class Journal:
        def open_trade_ids(self):
            return {"position:7"}

        def observe(self, *args, **kwargs):
            return {"opened": [], "updated": [], "closed": ["position:7"]}

        def get_trade(self, trade_id):
            return {"result": {"net_profit": -12.5}}

    service = object.__new__(NotificationService)
    service._mt5_service = SimpleNamespace(last_positions_snapshot_valid=True)
    service._history_service = None
    service._trade_journal = Journal()

    result = service._update_trade_journal({}, pd.DataFrame())

    assert result == {"closed_count": 1, "closed_profit": -12.5}


def test_positions_total_profit_includes_swap_and_commission():
    positions = pd.DataFrame([
        {"profit": 10.0, "swap": -1.0, "commission": -0.5},
        {"profit": -4.0, "swap": 0.0, "commission": -0.5},
    ])

    assert NotificationService._positions_total_profit(positions) == 4.0


def test_first_profit_sample_is_silent_baseline():
    service = object.__new__(NotificationService)
    service._is_profit_positive = None
    service._last_profit_cross_0_time = 0.0
    service._profit_cross_cooldown = 60.0
    service._alert_service = None
    service._check_profit_cross_zero(100.0)
    assert service._is_profit_positive is True


def test_cross_zero_is_not_emitted_during_cooldown(monkeypatch):
    service = object.__new__(NotificationService)
    service._is_profit_positive = True
    service._last_profit_cross_0_time = 100.0
    service._profit_cross_cooldown = 60.0
    class Alerts:
        calls = 0
        def alert_profit_cross_zero(self, *_): self.calls += 1
    service._alert_service = Alerts()
    monkeypatch.setattr('services.notification_service.time.time', lambda: 110.0)
    service._check_profit_cross_zero(-1.0)
    assert service._alert_service.calls == 0
