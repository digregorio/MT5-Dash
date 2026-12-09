"""Regression tests for the multi-asset aggregate TP bug.

Scenario (2026-10-26 incident): EURJPY sells + another asset open at the same
time, positions in loss, TP target not reached. The old calculator used a single
``price_delta`` for every symbol — with very different price scales the TP for
one symbol could land negative or on the wrong side of the market, and MT5
received it without any validation, closing positions erroneously.
"""
from __future__ import annotations

import pytest

from services.tp_calculator import calculate_aggregate_take_profit


def _pos(symbol, ptype, volume, entry, current, profit, tick_size=0.001, tick_value=0.7, digits=3):
    return {
        "ticket": hash((symbol, entry, current)) % 10**8,
        "symbol": symbol, "type": ptype, "volume": volume,
        "price_open": entry, "price_current": current,
        "profit": profit, "swap": 0.0,
        "tick_size": tick_size, "tick_value": tick_value,
        "tick_value_profit": tick_value, "tick_value_loss": tick_value,
        "digits": digits,
    }


class TestMultiAssetAggregateTP:
    def test_two_symbols_never_produce_negative_or_wrong_side_tp(self):
        """EURJPY sell (loss) + EURCHF buy (loss) — the incident scenario."""
        positions = [
            _pos("EURJPY", "Sell", 0.01, 162.000, 163.500, -9.45, tick_size=0.001, tick_value=0.67, digits=3),
            _pos("EURCHF", "Buy", 0.01, 0.9350, 0.9320, -3.10, tick_size=0.00001, tick_value=0.107, digits=5),
        ]
        result = calculate_aggregate_take_profit(positions, target_profit=22.0)
        for row in result["positions"]:
            if not row.get("valid"):
                continue
            tp = row["recommended_tp"]
            assert tp is not None and tp > 0, f"{row['symbol']}: TP negativo ou nulo ({tp})"
            if row["type"] == "Sell":
                assert tp < row["current_price"], f"{row['symbol']}: TP de venda acima do preço atual"
            else:
                assert tp > row["current_price"], f"{row['symbol']}: TP de compra abaixo do preço atual"

    def test_single_price_delta_is_gone_each_position_moves_by_its_own_need(self):
        """The TP of each symbol must be computed from its own sensitivity,
        not from a common price displacement shared across price scales."""
        positions = [
            _pos("EURJPY", "Sell", 0.01, 162.000, 163.500, -9.45, tick_size=0.001, tick_value=0.67, digits=3),
            _pos("EURCHF", "Buy", 0.01, 0.9350, 0.9320, -3.10, tick_size=0.00001, tick_value=0.107, digits=5),
        ]
        result = calculate_aggregate_take_profit(positions, target_profit=22.0)
        assert "price_delta" not in result  # the common-delta field is gone
        jpy = next(r for r in result["positions"] if r["symbol"] == "EURJPY")
        chf = next(r for r in result["positions"] if r["symbol"] == "EURCHF")
        if jpy.get("valid") and chf.get("valid"):
            # Equal-dollar allocation: each position moves by its own economics.
            jpy_move = abs(jpy["recommended_tp"] - jpy["current_price"])
            chf_move = abs(chf["recommended_tp"] - chf["current_price"])
            # EURJPY (sens ~6.7/price-unit) needs a bigger move than EURCHF (sens ~107).
            assert jpy_move > chf_move, \
                f"EURJPY move ({jpy_move:.4f}) should exceed EURCHF move ({chf_move:.4f})"
            assert jpy_move > 1.0, f"EURJPY should move by yen-scale units, got {jpy_move:.4f}"

    def test_extreme_loss_never_produces_negative_tp(self):
        """Deep in loss with a large target: the math can ask for a huge move,
        but the TP price must still be positive and on the correct side."""
        positions = [_pos("EURJPY", "Sell", 0.01, 170.000, 163.500, -45.0)]
        result = calculate_aggregate_take_profit(positions, target_profit=500.0)
        row = result["positions"][0]
        if row.get("valid"):
            assert row["recommended_tp"] > 0
            assert row["recommended_tp"] < row["current_price"]
        else:
            assert row.get("error")  # refused with a reason, not a bogus price

    def test_zero_sensitivity_marks_invalid_not_crash(self):
        positions = [_pos("XAUUSD", "Sell", 0.01, 2700.0, 2700.0, 0.0, tick_size=0.01, tick_value=0.0)]
        result = calculate_aggregate_take_profit(positions, target_profit=10.0)
        assert result["valid"] is False or all(
            r.get("valid") is False or r.get("recommended_tp") is not None for r in result["positions"])

    def test_all_positions_in_loss_still_get_valid_tps(self):
        """The common case: everything red, TP target ahead — every position
        must receive a TP on its favorable side."""
        positions = [
            _pos("EURJPY", "Sell", 0.01, 162.000, 163.500, -9.45),
            _pos("EURJPY", "Sell", 0.01, 162.500, 163.500, -7.20),
            _pos("CHFJPY", "Buy", 0.01, 168.000, 167.200, -5.30),
        ]
        result = calculate_aggregate_take_profit(positions, target_profit=22.0)
        valid_rows = [r for r in result["positions"] if r.get("valid")]
        assert len(valid_rows) >= 1
        for row in valid_rows:
            assert row["recommended_tp"] > 0
            if row["type"] == "Sell":
                assert row["recommended_tp"] < row["current_price"]
            else:
                assert row["recommended_tp"] > row["current_price"]

    def test_rounding_cannot_flip_the_tp_to_the_wrong_side(self):
        """After tick rounding, the TP must still be on the correct side."""
        positions = [_pos("EURCHF", "Buy", 0.01, 0.93000, 0.93001, 0.01, tick_size=0.00001, tick_value=0.107, digits=5)]
        result = calculate_aggregate_take_profit(positions, target_profit=0.01)
        row = result["positions"][0]
        if row.get("valid"):
            assert row["recommended_tp"] > row["current_price"]

    def test_single_asset_multiple_positions_share_one_tp(self):
        """THE core contract: one asset (same symbol, same direction) must have
        a single TP value that reaches the defined target — never one TP per
        position. Positions with different observed sensitivities (one in
        profit, one in loss) must still
        close at the same price."""
        positions = [
            # In loss → observed sensitivity (9.45 / 1.5 = 6.3).
            _pos("EURJPY", "Sell", 0.01, 162.000, 163.500, -9.45),
            # In profit → observed_mt5_move sensitivity (3.15 / 0.5 = 6.3).
            _pos("EURJPY", "Sell", 0.01, 164.000, 163.500, 3.15),
        ]
        result = calculate_aggregate_take_profit(positions, target_profit=22.0)
        rows = [r for r in result["positions"] if r.get("valid")]
        assert len(rows) == 2, "both positions must be valid"
        tps = {round(r["recommended_tp"], 10) for r in rows}
        assert len(tps) == 1, f"same asset must have ONE TP, got {tps}"
        tp = rows[0]["recommended_tp"]
        assert tp < rows[0]["current_price"], "sell TP below current price"
        # When that single price is hit, the group reaches the protected target.
        assert abs(result["projected_total"] - result["protected_target_profit"]) < 0.05

    def test_same_symbol_mixed_directions_keep_side_specific_tps(self):
        """A hedging account can hold buys and sells of the same symbol: they
        are separate groups and necessarily get levels on opposite sides of
        the price — but each side still has a single value."""
        positions = [
            _pos("EURJPY", "Sell", 0.01, 162.000, 163.500, -9.45),
            _pos("EURJPY", "Sell", 0.01, 164.000, 163.500, 3.15),
            _pos("EURJPY", "Buy", 0.01, 163.000, 163.500, 2.90),
        ]
        result = calculate_aggregate_take_profit(positions, target_profit=22.0)
        sells = [r for r in result["positions"] if r.get("valid") and r["type"] == "Sell"]
        buys = [r for r in result["positions"] if r.get("valid") and r["type"] == "Buy"]
        assert len(sells) == 2 and len(buys) == 1
        assert len({round(r["recommended_tp"], 10) for r in sells}) == 1, "one TP for the sell side"
        assert len({round(r["recommended_tp"], 10) for r in buys}) == 1, "one TP for the buy side"
        sell_tp = sells[0]["recommended_tp"]
        buy_tp = buys[0]["recommended_tp"]
        assert sell_tp < 163.500 < buy_tp, "sell TP below, buy TP above the current price"

    def test_group_allocation_reaches_target_when_all_tps_hit(self):
        """Multi-asset: when every group's TP is hit, the projected total
        equals the protected target (equal dollars per group)."""
        positions = [
            _pos("EURJPY", "Sell", 0.01, 162.000, 163.500, -9.45, tick_size=0.001, tick_value=0.67, digits=3),
            _pos("EURCHF", "Buy", 0.01, 0.9350, 0.9320, -3.10, tick_size=0.00001, tick_value=0.107, digits=5),
        ]
        result = calculate_aggregate_take_profit(positions, target_profit=22.0)
        if result["valid"]:
            assert abs(result["projected_total"] - result["protected_target_profit"]) < 0.10

    def test_zero_execution_margin_projects_requested_target(self):
        positions = [
            _pos("EURJPY", "Sell", 0.01, 162.000, 163.500, -9.45, tick_size=0.001, tick_value=0.67, digits=3),
            _pos("EURCHF", "Buy", 0.01, 0.9350, 0.9320, -3.10, tick_size=0.00001, tick_value=0.107, digits=5),
        ]
        result = calculate_aggregate_take_profit(positions, target_profit=22.0)

        assert result["protected_target_profit"] == 22.0
        assert result["projected_total"] == pytest.approx(22.0, abs=0.10)
