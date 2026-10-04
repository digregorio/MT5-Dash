from services.notification_service import NotificationService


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
