"""Broker volume grids are finite, capped and validated before entry."""
import logging
from decimal import Decimal
from types import SimpleNamespace

import pytest

from test_engine_signals import _one_signal, _prepare_run, _run


def _normalize(volume, minimum, maximum, step):
    from services.backtest.sizing import normalize_volume

    return normalize_volume(volume, minimum, maximum, step)


@pytest.mark.parametrize(
    ("requested", "expected"),
    [(0.005, 0.01), (0.037, 0.03), (5.0, 1.0)],
)
def test_volume_obeys_broker_grid_and_cap(requested, expected):
    assert _normalize(requested, 0.01, 1.0, 0.01) == pytest.approx(expected)


@pytest.mark.parametrize(("requested", "expected"), [(0.03, 0.1), (1.0, 0.9)])
def test_non_aligned_limits_never_exceed_cap(requested, expected):
    normalized = _normalize(requested, 0.03, 0.95, 0.1)

    assert normalized == pytest.approx(expected)
    assert Decimal(str(normalized)) <= Decimal("0.95")
    quotient = Decimal(str(normalized)) / Decimal("0.1")
    assert quotient == quotient.to_integral_value()


@pytest.mark.parametrize(
    ("volume", "minimum", "maximum", "step"),
    [
        (0.1, 0.01, 1.0, 0.0),
        (0.1, 0.01, 1.0, float("inf")),
        (0.1, 0.01, 1.0, float("nan")),
        (0.1, 1.0, 0.01, 0.01),
        (0.04, 0.03, 0.05, 0.1),
        (0.0, 0.01, 1.0, 0.01),
        (-1.0, 0.01, 1.0, 0.01),
        (float("nan"), 0.01, 1.0, 0.01),
        (0.1, 0.0, 1.0, 0.01),
        (0.1, 0.01, float("inf"), 0.01),
    ],
)
def test_invalid_volume_or_metadata_raises(volume, minimum, maximum, step):
    with pytest.raises(ValueError):
        _normalize(volume, minimum, maximum, step)


@pytest.mark.parametrize(
    "overrides",
    [
        {"volume_step": 0.0},
        {"volume_min": 0.1, "volume_max": 0.05},
        {"volume_max": None},
    ],
)
def test_run_rejects_invalid_volume_metadata(engine_env, monkeypatch, overrides):
    values = {
        "trade_tick_value": 1.0,
        "point": 0.01,
        "trade_contract_size": 1.0,
        "trade_tick_size": 0.01,
        "volume_min": 0.01,
        "volume_max": 100.0,
        "volume_step": 0.01,
        "currency_profit": "USD",
        **overrides,
    }
    monkeypatch.setattr(
        engine_env.module.mt5, "symbol_info", lambda *args: SimpleNamespace(**values)
    )
    engine_env.engine._get_smart_money_data_for_backtest = lambda *args: None

    result = engine_env.engine.run(
        "FAKE_DATA_VOLUME", 15, engine_env.start, engine_env.start.replace(day=2),
    )

    assert result.error and "volume" in result.error.lower()
    assert result.total_trades == 0 and result.total_profit == 0
    assert engine_env.engine.smart_money_service is engine_env.original_service


@pytest.mark.parametrize("family", ["smc", "mtf", "protocol", "automation"])
def test_invalid_signal_volume_never_opens_trade(engine_env, monkeypatch, family, caplog):
    strategy = _prepare_run(engine_env, monkeypatch, family, _one_signal(volume=0.0))

    with caplog.at_level(logging.ERROR, logger="services.backtest.engine"):
        result = _run(engine_env, strategy)

    assert result.trades == []
    assert result.signals_generated == 1 and result.signals_accepted == 0
    assert any("volume" in record.getMessage().lower() for record in caplog.records)
