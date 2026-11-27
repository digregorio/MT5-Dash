"""Fase 2: pre-trade risk determinístico e teto diário por braço."""
from services import pre_trade_risk
from services.ai import vyce_client


def test_drawdown_pct():
    assert pre_trade_risk.drawdown_pct(1000, 900) == 10.0
    assert pre_trade_risk.drawdown_pct(0, 900) is None
    assert pre_trade_risk.drawdown_pct(None, 900) is None


def test_check_arm_blocks_exposure_and_drawdown():
    sample = {"balance": 1000.0, "equity": 800.0, "positions_count": 3}
    assert pre_trade_risk.check(sample, {"max_positions": 2, "max_dd_pct": 10.0}) == [
        "exposure 3 positions > limit 2", "drawdown 20.00% > limit 10.00%"]
    assert pre_trade_risk.check(sample, {"max_positions": 50, "max_dd_pct": 50.0}) == []
    assert pre_trade_risk.check(sample, {"max_positions": 0, "max_dd_pct": 0.0}) == []
    assert pre_trade_risk.check(None, {"max_positions": 2, "max_dd_pct": 10.0}) == []


class _Settings:
    KEY_NAME = "TEST_KEY"

    def api_key(self):
        return "k"

    def base_url(self):
        return "https://example.invalid/v1"

    def model(self):
        return "m-primary"


class _FakeSettings:
    def __init__(self, model="m-primary"):
        self._m = model

    def api_key(self):
        return "k"

    def base_url(self):
        return "https://example.invalid/v1"

    def model(self):
        return self._m


def _post_ok(path, payload, *, timeout, api_key, base_url):
    return {"choices": [{"message": {"content": '{"v": 1}'}}], "usage": {"total_tokens": 5}}


def test_per_arm_budget_is_enforced_independently(monkeypatch):
    monkeypatch.setattr(vyce_client, "settings", _FakeSettings())
    monkeypatch.setattr(vyce_client, "_post", _post_ok)
    vyce_client.reset_state()
    msg = [{"role": "user", "content": "oi"}]
    # braço A: 2 chamadas ok com teto 2
    vyce_client.chat(msg, model="arm-a", daily_limit=100, per_arm_limit=2)
    vyce_client.chat(msg, model="arm-a", daily_limit=100, per_arm_limit=2)
    try:
        vyce_client.chat(msg, model="arm-a", daily_limit=100, per_arm_limit=2)
        raise AssertionError("deveria ter levantado arm_daily_limit")
    except vyce_client.AiError as exc:
        assert exc.code == "arm_daily_limit"
    # braço B: orçamento próprio, ainda livre
    assert vyce_client.calls_today_for("arm-a") == 2
    assert vyce_client.calls_today_for("arm-b") == 0
    vyce_client.chat(msg, model="arm-b", daily_limit=100, per_arm_limit=2)
    assert vyce_client.calls_today() == 3
    # teto desligado (0) nunca bloqueia
    vyce_client.chat(msg, model="arm-a", daily_limit=100, per_arm_limit=0)
    vyce_client.reset_state()
