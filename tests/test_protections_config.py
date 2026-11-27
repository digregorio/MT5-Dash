"""Tests for protection configuration constants."""
from __future__ import annotations

import importlib

import pytest


@pytest.fixture(autouse=True)
def _restore_config_after_reload(monkeypatch):
    """`reload(config)` troca valores globais para o resto da sessão.

    Sem restaurar, testes seguintes (ex.: performance API, proteções) veem
    `ICT_PROT_ENABLED=False` deixado pelo teste de env overrides.
    """
    yield
    # O monkeypatch ainda está ativo neste ponto: remover as vars de env
    # ANTES do reload, senão o reload reaplica os valores do teste.
    for name in ("ICT_PROT_ENABLED", "ICT_PROT_COOLDOWN_BARS", "ICT_PROT_STOPLOSS_MAX_STOPS",
                 "ICT_PROT_DRAWDOWN_MAX_CONSECUTIVE_LOSSES", "ICT_PROT_LOWPROFIT_MIN_IDEAS",
                 "ICT_PROT_LOWPROFIT_MIN_ER"):
        monkeypatch.delenv(name, raising=False)
    import config
    importlib.reload(config)


def test_protection_defaults(monkeypatch):
    """Defaults should match the plan when env vars are unset."""
    for name in (
        "ICT_PROT_ENABLED",
        "ICT_PROT_COOLDOWN_BARS",
        "ICT_PROT_STOPLOSS_MAX_STOPS",
        "ICT_PROT_DRAWDOWN_MAX_CONSECUTIVE_LOSSES",
        "ICT_PROT_LOWPROFIT_MIN_ER",
    ):
        monkeypatch.delenv(name, raising=False)
    import config
    importlib.reload(config)
    assert config.ICT_PROT_ENABLED is True
    assert config.ICT_PROT_COOLDOWN_BARS == 4
    assert config.ICT_PROT_STOPLOSS_MAX_STOPS == 3
    assert config.ICT_PROT_DRAWDOWN_MAX_CONSECUTIVE_LOSSES == 5
    assert config.ICT_PROT_LOWPROFIT_MIN_ER == 0.0


def test_protection_env_overrides(monkeypatch):
    """Env overrides should be respected."""
    monkeypatch.setenv("ICT_PROT_ENABLED", "0")
    monkeypatch.setenv("ICT_PROT_COOLDOWN_BARS", "10")
    monkeypatch.setenv("ICT_PROT_STOPLOSS_MAX_STOPS", "7")
    monkeypatch.setenv("ICT_PROT_DRAWDOWN_MAX_CONSECUTIVE_LOSSES", "12")
    monkeypatch.setenv("ICT_PROT_LOWPROFIT_MIN_IDEAS", "20")
    monkeypatch.setenv("ICT_PROT_LOWPROFIT_MIN_ER", "0.15")
    import config
    importlib.reload(config)
    assert config.ICT_PROT_ENABLED is False
    assert config.ICT_PROT_COOLDOWN_BARS == 10
    assert config.ICT_PROT_STOPLOSS_MAX_STOPS == 7
    assert config.ICT_PROT_DRAWDOWN_MAX_CONSECUTIVE_LOSSES == 12
    assert config.ICT_PROT_LOWPROFIT_MIN_IDEAS == 20
    assert config.ICT_PROT_LOWPROFIT_MIN_ER == 0.15