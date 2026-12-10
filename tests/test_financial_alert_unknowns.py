"""Financial alerts must not turn unknown account readings into zero."""
from types import SimpleNamespace

import pytest

from services.alert_service import AlertService
from test_position_alert_rules import _service as _delivery_service


def _service(alerts, latched=()):
    svc = object.__new__(AlertService)
    svc.data_storage = SimpleNamespace(
        load_alerts_config=lambda: {"financial_alerts": alerts}
    )
    svc.triggered_financial_alerts = set(latched)
    svc.calls = []
    svc._trigger_financial_alert = (
        lambda alert, profit, equity: svc.calls.append((alert["id"], profit, equity))
    )
    return svc


def _alert(alert_id, alert_type, value):
    return {"id": alert_id, "type": alert_type, "value": value, "enabled": True}


@pytest.mark.parametrize("unknown", [None, float("nan"), float("inf"), float("-inf")])
def test_unknown_profit_does_not_trigger_or_rearm(unknown):
    svc = _service(
        [
            _alert("p", "profit", 5),
            _alert("l", "loss", 5),
            _alert("pp", "profit_pct", 10),
            _alert("lp", "loss_pct", 10),
        ],
        latched={"p"},
    )

    svc.check_financial_alerts(unknown, 100.0)

    assert svc.triggered_financial_alerts == {"p"}
    assert svc.calls == []


@pytest.mark.parametrize(
    "unknown", [None, 0, -1, float("nan"), float("inf"), float("-inf")]
)
def test_unknown_equity_skips_only_percentage_rules(unknown):
    svc = _service(
        [_alert("absolute", "profit", 5), _alert("percent", "profit_pct", 1)],
        latched={"percent"},
    )

    svc.check_financial_alerts(10.0, unknown)

    assert [call[0] for call in svc.calls] == ["absolute"]
    assert svc.triggered_financial_alerts == {"absolute", "percent"}


def test_known_profit_below_threshold_rearms():
    svc = _service([_alert("p", "profit", 5)], latched={"p"})

    svc.check_financial_alerts(4.0, 100.0)

    assert svc.triggered_financial_alerts == set()
    assert svc.calls == []


@pytest.mark.parametrize(
    ("alert_type", "current_profit", "expected_text"),
    [
        ("profit", 10.0, "Target: 5.00"),
        ("loss", -10.0, "Threshold: -5.00"),
        ("profit_pct", 10.0, "5.0% of account"),
        ("loss_pct", -10.0, "5.0% of account"),
    ],
)
def test_numeric_string_threshold_reaches_real_delivery(alert_type, current_profit, expected_text):
    svc = _delivery_service()
    svc.data_storage.load_alerts_config = lambda: {
        "financial_alerts": [{
            "id": "rule", "type": alert_type, "value": "5",
            "enabled": True, "sound": {},
        }]
    }

    svc.check_financial_alerts(current_profit, 100.0)

    assert svc.triggered_financial_alerts == {"rule"}
    assert len(svc.sent["desktop"]) == 1
    assert expected_text in svc.sent["desktop"][0][1]
    assert len(svc.alert_history) == 1
