"""Fase 2: teto diário por braço de IA.

(O antigo pre-trade risk que recusava armar automações por limite de
posições/drawdown foi removido; regressão em
``tests/test_automation_arm_no_exposure_limit.py``.)
"""
from services.ai import vyce_client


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
