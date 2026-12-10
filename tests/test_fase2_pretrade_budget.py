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
        "exposure 3 positions > limit 2", "drawdown 20.00% > limit 10.00% (base 1000.00)"]
    assert pre_trade_risk.check(sample, {"max_positions": 50, "max_dd_pct": 50.0}) == []
    assert pre_trade_risk.check(sample, {"max_positions": 0, "max_dd_pct": 0.0}) == []
    assert pre_trade_risk.check(None, {"max_positions": 2, "max_dd_pct": 10.0}) == []


def test_drawdown_uses_the_operation_peak_when_available():
    # Saldo encolheu (81.87) mas o pico da operação foi 224.07: a base é o pico.
    sample = {"balance": 81.87, "equity": 13.37, "withdrawable_equity": 13.37, "positions_count": 1}
    issues = pre_trade_risk.check(sample, {"max_dd_pct": 50.0, "peak_equity": 224.07})
    assert issues == ["drawdown 94.03% > limit 50.00% (base 224.07)"]
    # Sem pico — conta flat, o runtime não informa pico — a base é o saldo e o
    # drawdown é zero, mesmo com o saldo já muito pequeno.
    flat = {"balance": 81.87, "equity": 81.87, "withdrawable_equity": 81.87, "positions_count": 0}
    assert pre_trade_risk.check(flat, {"max_dd_pct": 50.0}) == []


def test_drawdown_base_is_withdrawable_equity():
    # Crédito não é sacável: o gate não pode medir a equity bruta.
    sample = {"balance": 100.0, "equity": 400.0, "credit": 350.0,
              "withdrawable_equity": 50.0, "positions_count": 1}
    assert pre_trade_risk.withdrawable_equity(sample) == 50.0
    assert pre_trade_risk.check(sample, {"max_dd_pct": 40.0}) == [
        "drawdown 50.00% > limit 40.00% (base 100.00)"]
    # Equity acima da base nunca vira drawdown negativo.
    assert pre_trade_risk.peak_drawdown_pct(
        {"balance": 100.0, "withdrawable_equity": 150.0}, 100.0) == 0.0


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
