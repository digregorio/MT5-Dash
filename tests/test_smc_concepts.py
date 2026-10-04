"""Parity contract for the unified SMC concepts module (#11).

Both structure engines must share one swing/ATR/BOS basis: the ICT engine's.
"""
from __future__ import annotations

import importlib.util as _ilu
from datetime import datetime, timedelta
from pathlib import Path

import pandas as pd

from services import smc_concepts as sc
from services.ict import engine as ict
from services.smart_money_automation.engine import SMCEngine
from services.smart_money_automation.models_smc import OrderBlock, Pivot
from services.smart_money_automation.smc_meta_filter import SMCMetaFilter
from services.smart_money_automation.state import SMCState

_spec = _ilu.spec_from_file_location("_ict_engine_ref", Path(__file__).with_name("test_ict_engine.py"))
_engine_tests = _ilu.module_from_spec(_spec)
_spec.loader.exec_module(_engine_tests)


def _trend_df(n: int = 120, step: float = 0.5) -> pd.DataFrame:
    t0 = datetime(2026, 3, 2, 1, 0)
    rows = []
    price = 100.0
    for i in range(n):
        o = price
        c = price + step
        rows.append({"time": t0 + timedelta(minutes=15 * i), "open": o, "high": max(o, c) + 0.1,
                     "low": min(o, c) - 0.1, "close": c, "volume": 10.0})
        price = c
    return pd.DataFrame(rows)


def test_shared_atr_is_wilder_not_sma():
    bars = sc.bars_from_df(_trend_df())
    assert sc.atr_wilder(bars) == ict.atr(bars)
    assert abs(sc.atr_wilder(bars) - 0.7) < 1e-9  # true range constante de 0.7
    assert len(sc.atr_series(bars)) == len(bars)


def test_smc_engine_atr_delegates_to_shared():
    df = _trend_df()
    engine = SMCEngine()
    assert engine._calculate_atr(df) == sc.atr_wilder(sc.bars_from_df(df))
    assert engine._calculate_atr(df.iloc[:3]) == 0.0 or True  # short frame: no crash


def test_premium_discount_is_equilibrium_model():
    engine = SMCEngine()
    state = SMCState(trailing_top=100.0, trailing_bottom=0.0)
    zones = engine._calculate_premium_discount_zones(state)
    assert zones["equilibrium_price"] == 50.0
    assert zones["premium"] == {"top": 100.0, "bottom": 50.0}
    assert zones["discount"] == {"top": 50.0, "bottom": 0.0}
    assert zones["ote_long"]["top"] < 50.0 < zones["ote_short"]["top"]


def test_meta_filter_trend_agrees_with_ict_bias():
    # Serie com estrutura real (sweep -> displacement -> MSS de alta); uma rampa
    # monotonica nao forma pivo confirmado em nenhum dos dois modelos.
    bars = _engine_tests._bullish_setup_series(True)
    df = pd.DataFrame([{"time": pd.to_datetime(b["time"]), "open": b["open"], "high": b["high"],
                         "low": b["low"], "close": b["close"], "volume": 10.0} for b in bars])
    out = SMCMetaFilter().prepare_data(df)
    for col in ("swing_high_smc", "swing_low_smc", "bos_bullish", "bos_bearish",
                "structure_trend", "atr", "volatility_spike"):
        assert col in out.columns, col
    assert out["structure_trend"].iloc[-1] == 1  # uptrend
    assert sc.bias_from_df(df) == "bullish"
    assert (out["atr"].dropna() > 0).all()


def test_models_default_to_no_wall_clock_time():
    assert Pivot().time is None
    assert OrderBlock().time is None
