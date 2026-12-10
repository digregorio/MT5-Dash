"""Reproduções puras do laudo revisado de 2026-12-06.

Execute a partir da raiz do repositório:
    py -3.14 docs/forensics/2026-12-06-laudo-motores-alertas-backtest-repro.py

Não abre sessão MT5, não usa rede e não lê nem altera data/ops.sqlite.
Os bancos são temporários e removidos ao final. OPENCODE_TEMP pode definir o
diretório temporário; sem a variável, usa o padrão de tempfile do sistema.
"""
from __future__ import annotations

import os
import random
import sys
import tempfile
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from services.alert_service import AlertService
from services.backtest.engine import BacktestEngine
from services.backtest.metrics import calculate_metrics
from services.backtest.models import BacktestResult, Trade
from services.dema_supertrend_indicators import BtStats, run_backtest
from services.ict.ideas import _run_trade
from services.realtime_scanner import RealtimeScanner
from services.storage.sqlite_store import SQLiteStore

TEMP_ROOT = os.environ.get("OPENCODE_TEMP") or None


def temp_dir():
    return tempfile.TemporaryDirectory(dir=TEMP_ROOT)


def trade(profit: float) -> Trade:
    at = datetime(2024, 1, 1)
    return Trade(
        symbol="X", action="BUY", entry_time=at, entry_price=100,
        exit_time=at, exit_price=101 if profit else 100,
        stop_loss=99, take_profit=101, volume=1, profit=profit,
    )


def r1_metrics() -> None:
    at = datetime(2024, 1, 1)
    result = calculate_metrics(
        "X", 15, at, at + timedelta(days=1), 10000, 10010,
        [trade(10), trade(0)], [(at, 10000), (at, 10010)], 0, 0,
    )
    got = (result.total_trades, result.winning_trades, result.losing_trades,
           result.win_rate, result.profit_factor)
    assert got == (2, 1, 0, 50.0, 10.0), got
    print("R1 BT-05:", got)


def gen(seed: int) -> list[dict]:
    random.seed(seed)
    price = 100.0
    bars = []
    for i in range(400):
        open_ = price
        range_ = random.choice([0.15, 0.25, 0.35, 0.5, 3.0, 6.0])
        close = open_ + random.uniform(-range_, range_)
        high = max(open_, close) + random.uniform(0, range_ * 0.5)
        low = min(open_, close) - random.uniform(0, range_ * 0.5)
        bars.append({"time": str(i), "open": open_, "high": high,
                     "low": low, "close": close})
        price = close
    return bars


def r2_r3_dst() -> None:
    bad_examples = []
    for multiplier in (0.5, 1.0, 1.5, 2.0, 3.0):
        bad = total = 0
        for seed in range(120):
            result = run_backtest(
                gen(seed), symbol="X", dema_length=20,
                atr_period=12, atr_multiplier=multiplier,
            )
            for item in result["trades"]:
                total += 1
                wrong = (
                    (item["direction"] == "long" and item["stop_loss"] > item["entry_price"])
                    or (item["direction"] == "short" and item["stop_loss"] < item["entry_price"])
                )
                if wrong:
                    bad += 1
                    bad_examples.append((seed, multiplier, item))
        print(f"R3 DST-01 mult={multiplier}: wrong_side={bad}/{total}, series=120")
    assert [(seed, mult) for seed, mult, _ in bad_examples] == [(25, 0.5), (29, 0.5)]
    for seed, multiplier, item in bad_examples:
        assert item["exit_reason"] == "stop_loss" and item["profit_r"] == 1.0
        print("R2 DST-01:", seed, multiplier, item)


def r4_dst_ranking() -> None:
    stats = BtStats()
    stats.by_key = {
        "X|long": {"trades": 1, "wins": 0, "total_r": -0.16},
        "X|short": {"trades": 1, "wins": 1, "total_r": 0.13},
    }
    order = [row["key"] for row in stats.as_dict()["ranking"]]
    assert order == ["X|long", "X|short"], order
    print("R4 DST-02:", order)


def r5_first_bar_convention() -> None:
    at = datetime(2026, 1, 1)
    bars = [
        (at, 106.0, 99.0, 104.0, 5),
        (at + timedelta(minutes=5), 104.0, 97.0, 97.0, 5),
    ]
    outcomes = {
        first: _run_trade(bars, 0, 100, 98, 105, 60, True, first)["status"]
        for first in (False, True)
    }
    assert outcomes == {False: "stop", True: "alvo"}, outcomes
    print("R5 ICT-02 (somente mecanismo):", outcomes)


def zone(zone_id: str, status: str = "active") -> dict:
    return {
        "zone_id": zone_id, "symbol": "X", "canonical_symbol": "X",
        "timeframe": "H1", "status": status, "time": "2026-01-01T00:00:00",
    }


def r6_zones() -> None:
    for third_status in ("active", "mitigated", "partial"):
        with temp_dir() as directory:
            store = SQLiteStore(Path(directory) / "ops.sqlite")
            store.upsert_zones([zone("z1"), zone("z2"), zone("z3", third_status)])
            current_ids, retired_ids = {"z1"}, {"z2"}
            invalidated = store.list_zones(
                symbol="X", timeframe="H1", status="active", limit=5000,
            )
            invalidated_ids = {
                item["zone_id"] for item in invalidated
                if item["zone_id"] in retired_ids
            }
            keep = current_ids | (
                {item["zone_id"] for item in invalidated} - invalidated_ids
            )
            if invalidated_ids:
                store.mark_zones_missing("X", "H1", keep, status="invalidated")
            store.mark_zones_missing("X", "H1", current_ids, status="expired")
            statuses = {
                zone_id: store._rows(
                    "SELECT status FROM zones WHERE zone_id=?", (zone_id,),
                )[0]["status"]
                for zone_id in ("z1", "z2", "z3")
            }
            expected = {"z1": "active", "z2": "invalidated", "z3": "expired"}
            assert statuses == expected, (third_status, statuses)
            print(f"R6 ICT-01 third={third_status}: keep={sorted(keep)}, result={statuses}")


def r7_alert_dedup() -> None:
    with temp_dir() as directory:
        store = SQLiteStore(Path(directory) / "ops.sqlite")
        for kind, expected in (("IDEA_TARGET", [True, False, False]),
                               ("PRICE_IN_ZONE", [True, True, True])):
            alert = {"alert_key": "same-key", "type": kind}
            results = [store.append_alert(alert) for _ in range(3)]
            assert results == expected, (kind, results)
            count = store._rows(
                "SELECT COUNT(*) AS n FROM alerts WHERE alert_key=? AND type=?",
                ("same-key", kind),
            )[0]["n"]
            print(f"R7 INT-01 {kind}: inserts={results}, rows={count}")


def r8_none_profit() -> None:
    service = object.__new__(AlertService)
    service.data_storage = SimpleNamespace(load_alerts_config=lambda: {
        "financial_alerts": [{
            "id": "p", "type": "profit_pct", "value": 1.0,
            "enabled": True, "sound": {},
        }],
    })
    service.triggered_financial_alerts = set()
    try:
        service.check_financial_alerts(None, 10000.0)
    except TypeError as exc:
        print("R8 ACC-01:", type(exc).__name__, str(exc))
    else:
        raise AssertionError("ACC-01 não levantou TypeError")


def r11_tie_policy() -> None:
    item = trade(0)
    item.stop_loss = 98
    item.take_profit = 105
    result = object.__new__(BacktestEngine)._check_exit_conditions(item, 106, 97, 100)
    assert result == ("TP", 105), result
    print("R11 BT-02:", result)


def r12_scanner_signature() -> None:
    try:
        object.__new__(RealtimeScanner).run_watchlist_tasks(["X"])
    except TypeError as exc:
        assert "positional argument" in str(exc)
        print("R12 SIG-03:", type(exc).__name__, str(exc))
    else:
        raise AssertionError("A assinatura inválida foi aceita")


def r13_error_result() -> None:
    try:
        BacktestResult(
            symbol="X", timeframe="M15", start_date=datetime.now(),
            end_date=datetime.now(), initial_balance=10000,
        )
    except TypeError as exc:
        assert "unexpected keyword argument" in str(exc)
        print("R13 BT-11:", type(exc).__name__, str(exc))
    else:
        raise AssertionError("BacktestResult aceitou campo inexistente")


class MtfStrategy:
    warmup_bars = 50

    def reset(self):
        pass

    def identity(self, df):
        return df

    def check_entry(self, df_entry, df_context, symbol, idx):
        if idx != 50:
            return None
        return SimpleNamespace(
            action="BUY", entry_price=100.0, stop_loss=95.0,
            take_profit=110.0, volume=0.1,
        )


def r14_mtf_exit() -> None:
    import services.backtest.engine as module

    start = datetime(2026, 1, 1)
    df = pd.DataFrame([{
        "time": start + timedelta(minutes=15 * i),
        "open": 100.0, "high": 101.0, "low": 99.0, "close": 100.0,
        "tick_volume": 1, "spread": 0, "real_volume": 1,
    } for i in range(52)])
    df.loc[51, ["high", "low", "close"]] = [101.0, 94.0, 99.0]
    engine = BacktestEngine(SimpleNamespace(), SimpleNamespace())
    engine._get_historical_data = lambda *args, **kwargs: df.copy()
    old = (
        module.mt5.symbol_select, module.mt5.symbol_info,
        module.get_strategy_config, module.HAS_DATA_VALIDATOR,
        module.HAS_INDICATOR_CACHE,
    )
    module.mt5.symbol_select = lambda *args: True
    module.mt5.symbol_info = lambda *args: SimpleNamespace(
        trade_tick_value=1.0, point=0.01, trade_contract_size=1.0,
        trade_tick_size=0.01, volume_min=0.01, volume_step=0.01,
        currency_profit="USD",
    )
    module.get_strategy_config = lambda strategy: SimpleNamespace(
        strategy_type="mtf", context_timeframe=60,
        entry_indicator_method="identity", context_indicator_method="identity",
        entry_df_name="df_entry", context_df_name="df_context",
    )
    module.HAS_DATA_VALIDATOR = False
    module.HAS_INDICATOR_CACHE = False
    BacktestEngine.clear_context_cache()
    try:
        result = engine.run(
            "FAKE_DATA_MTF", 15, start, start + timedelta(days=1),
            strategy=MtfStrategy(),
        )
        outcomes = [(item.exit_reason, item.exit_price) for item in result.trades]
        assert outcomes == [("SL", 95.0)], outcomes
        print("R14 BT-03 MTF:", outcomes)
    finally:
        (
            module.mt5.symbol_select, module.mt5.symbol_info,
            module.get_strategy_config, module.HAS_DATA_VALIDATOR,
            module.HAS_INDICATOR_CACHE,
        ) = old


def main() -> None:
    r1_metrics()
    r2_r3_dst()
    r4_dst_ranking()
    r5_first_bar_convention()
    r6_zones()
    r7_alert_dedup()
    r8_none_profit()
    r11_tie_policy()
    r12_scanner_signature()
    r13_error_result()
    r14_mtf_exit()
    print("OK: R1-R8 and R11-R14; no MT5 session/network/account used")


if __name__ == "__main__":
    main()
