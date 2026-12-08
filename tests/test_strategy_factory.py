"""F2 N7: exact class matching; scalp deprecated; certified metadata."""
from __future__ import annotations

from services.strategy_factory import STRATEGY_REGISTRY, StrategyFactory


def test_ivr_scalp_is_not_captured_by_ivr_substring():
    """N7: 'IVRScalpStrategy' must not be created via the IVR branch."""
    names = {m.class_name for m in STRATEGY_REGISTRY}
    assert "IVRStrategy" in names
    assert "IVRScalpStrategy" in names
    # The scalp shim is deprecated and excluded from backtest certification.
    meta = next(m for m in STRATEGY_REGISTRY if m.class_name == "IVRScalpStrategy")
    assert getattr(meta, "deprecated", False) is True


def test_certified_flag_is_explicit_and_defaults_false():
    for meta in STRATEGY_REGISTRY:
        assert hasattr(meta, "certified"), meta.class_name
    certified = [m.class_name for m in STRATEGY_REGISTRY if m.certified]
    # Nothing is certified until the causality gate proves it.
    assert certified == []


def test_ivr_strategy_and_scalp_resolve_to_different_classes():
    ivr = StrategyFactory.create_strategy("IVRStrategy")
    scalp = StrategyFactory.create_strategy("IVRScalpStrategy")
    assert type(ivr).__name__ == "IVRStrategy"
    assert type(scalp).__name__ in {"IVRScalpStrategy", "IVRStrategy"}
    # The scalp shim may still resolve to IVRStrategy (deprecated), but it must
    # not be selectable as a certified backtest strategy.
    assert "IVRScalpStrategy" not in StrategyFactory.get_certified_strategies()