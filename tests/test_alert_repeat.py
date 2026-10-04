from services.alert_service import AlertService


def test_margin_warning_only_on_entry(monkeypatch):
    class Storage:
        def load_alerts_config(self): return {'alert_settings': {}}
        def load_alert_history(self): return []
        def save_alert_history(self, *_args, **_kwargs): pass
    service = AlertService(Storage())
    calls = []
    service.alert_margin_warning = lambda value: calls.append(value)
    service.check_margin_warning(100)
    service.check_margin_warning(100)
    service.check_margin_warning(100)
    service.check_margin_warning(250)
    service.check_margin_warning(100)
    assert calls == [100, 100]
