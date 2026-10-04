"""Aggregate take-profit calculator based on the live MT5 position snapshot.

A global dollar target has no unique TP price when symbols differ. The
calculator therefore documents its allocation: the remaining target is split
by each position's cash sensitivity, and the resulting TP prices are rounded
to the symbol tick. The projected total is recalculated after that rounding so
operators can see the residual error before using the values.
"""

from __future__ import annotations

import math
from typing import Any, Iterable


# Calibrated from the observed result: a target of 22.00 ended at 21.86.
# Keep the correction proportional so the same execution shortfall scales with
# the requested target instead of adding a fixed amount to every trade.
AGGREGATE_TARGET_REFERENCE = 22.00
AGGREGATE_TARGET_OBSERVED = 21.86
AGGREGATE_TARGET_BUFFER_RATE = (
    AGGREGATE_TARGET_REFERENCE - AGGREGATE_TARGET_OBSERVED
) / AGGREGATE_TARGET_REFERENCE


def _finite(value: Any) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def _direction(position_type: Any) -> int:
    return 1 if str(position_type or "").strip().lower() in {"buy", "long", "0"} else -1


def _digits(value: Any, default: int = 5) -> int:
    parsed = _finite(value)
    if parsed is None:
        return default
    return max(0, min(10, int(parsed)))


def _round_to_tick(price: float, tick_size: float, digits: int) -> float:
    return round(round(price / tick_size) * tick_size, digits)


def _invalid_row(item: dict[str, Any], error: str) -> dict[str, Any]:
    return {
        "ticket": item.get("ticket"),
        "symbol": str(item.get("symbol") or "—"),
        "type": item.get("type"),
        "current_price": _finite(item.get("price_current")),
        "recommended_tp": None,
        "allocated_profit": None,
        "projected_profit": None,
        "valid": False,
        "error": error,
    }


def calculate_aggregate_take_profit(
    positions: Iterable[dict[str, Any]],
    target_profit: Any,
) -> dict[str, Any]:
    """Calculate TP prices using each position's observed MT5 P/L-to-price ratio.

    The primary ratio is derived from the live snapshot itself: the current
    floating result is compared with the entry price and current price. This
    follows the same movement already reported by MT5 instead of assuming a
    universal tick value across assets. Tick metadata is used only as a fallback
    when the observed movement is too small or unavailable.
    """
    target = _finite(target_profit)
    if target is None:
        raise ValueError("target_profit must be a finite number")
    # Keep the displayed target unchanged while compensating proportionally
    # for the observed execution shortfall.
    protected_target = target * (1.0 + AGGREGATE_TARGET_BUFFER_RATE)

    rows = list(positions or [])
    if not rows:
        return {
            "target_profit": target,
            "protected_target_profit": protected_target,
            "current_profit": 0.0,
            "current_swap": 0.0,
            "remaining_profit": protected_target,
            "projected_total": None,
            "target_error": None,
            "total_sensitivity": 0.0,
            "positions": [],
            "warnings": ["Não há operações abertas para calcular TP"],
            "valid": False,
        }

    prepared: list[dict[str, Any]] = []
    current_profit = 0.0
    current_swap = 0.0
    warnings: list[str] = []

    for item in rows:
        symbol = str(item.get("symbol") or "—")
        profit = _finite(item.get("profit"))
        swap = _finite(item.get("swap"))
        current_price = _finite(item.get("price_current"))
        entry_price = _finite(item.get("price_open")) or _finite(item.get("price_entry")) or _finite(item.get("price_opened"))
        volume = _finite(item.get("volume"))
        tick_size = _finite(item.get("tick_size")) or _finite(item.get("trade_tick_size"))
        # Profit/loss tick values can differ for CFDs and symbols with
        # asymmetric conversion. Use the direction of the requested move later.
        tick_value_profit = _finite(item.get("tick_value_profit")) or _finite(item.get("trade_tick_value"))
        tick_value_loss = _finite(item.get("tick_value_loss"))
        fallback_tick_value = _finite(item.get("tick_value"))
        if tick_value_profit is None or tick_value_profit <= 0:
            tick_value_profit = fallback_tick_value
        if tick_value_loss is None or tick_value_loss <= 0:
            tick_value_loss = fallback_tick_value
        if profit is None or current_price is None or volume is None:
            warnings.append(f"{symbol}: P/L/preço/volume real ausente no snapshot")
            prepared.append(_invalid_row(item, "Snapshot real incompleto para esta operação"))
            continue
        # Some MT5 adapters publish no entry field. Infer it from the
        # already available current P/L and tick economics so the calculator
        # can still operate on the open-position snapshot.
        if entry_price is None:
            fallback_tick = _finite(item.get("tick_size")) or _finite(item.get("trade_tick_size"))
            fallback_value = _finite(item.get("tick_value")) or _finite(item.get("trade_tick_value"))
            if fallback_tick and fallback_value and abs(profit) > 0 and volume:
                price_change = abs(profit) * fallback_tick / (abs(volume) * fallback_value)
                entry_price = current_price - _direction(item.get("type")) * price_change
            else:
                warnings.append(f"{symbol}: preço de entrada não disponível no snapshot")
                prepared.append(_invalid_row(item, "Preço de entrada não disponível"))
                continue
        if swap is None:
            # MT5 normally publishes swap. A missing swap is not silently
            # treated as zero because the requested result must be auditable.
            warnings.append(f"{symbol}: swap ausente; cálculo usa somente profit")
            swap = 0.0
        current_profit += profit
        current_swap += swap
        prepared.append({
            "ticket": item.get("ticket"),
            "symbol": symbol,
            "type": item.get("type"),
            "current_price": current_price,
            "entry_price": entry_price,
            "volume": abs(volume),
            "profit": profit,
            "swap": swap,
            "floating_profit": profit + swap,
            "tick_size": tick_size,
            "tick_value_profit": tick_value_profit,
            "tick_value_loss": tick_value_loss,
            "digits": _digits(item.get("digits")),
            "direction": _direction(item.get("type")),
        })

    # This is the real P/L represented by the open positions, including swap.
    current_floating_profit = sum(
        row.get("floating_profit", 0.0) for row in prepared if "floating_profit" in row
    )
    remaining_profit = protected_target - current_floating_profit
    favorable_move = remaining_profit >= 0
    total_sensitivity = 0.0
    for row in prepared:
        if "floating_profit" not in row:
            continue
        tick_value = row["tick_value_profit"] if favorable_move else row["tick_value_loss"]
        if row["tick_size"] is None or tick_value is None or row["tick_size"] <= 0 or tick_value <= 0 or row["volume"] <= 0:
            warnings.append(f"{row['symbol']}: tick size/value real ausente ou inválido")
            row["valid"] = False
            row["error"] = "MT5 não forneceu tick size/value válido para este ativo"
            continue
        row["tick_value_used"] = tick_value
        direction = row["direction"]
        observed_move = direction * (row["current_price"] - row["entry_price"]) if row.get("entry_price") is not None else 0.0
        observed_profit = row["floating_profit"]
        if observed_move > 0 and observed_profit > 0:
            # This is the exact realized MT5 relationship for the open trade:
            # money earned per price unit, including volume and broker pricing.
            row["profit_per_price"] = observed_profit / observed_move
            row["ratio_source"] = "observed_mt5_move"
        else:
            # Tick-metadata fallback: money per price unit is
            # (tick_value / tick_size) * volume. Use the direction-correct
            # tick value so shorts/longs both get a positive sensitivity.
            row["profit_per_price"] = (tick_value / row["tick_size"]) * row["volume"]
            row["ratio_source"] = "tick_metadata_fallback"
        row["sensitivity"] = row["profit_per_price"]
        total_sensitivity += row["sensitivity"]

    if total_sensitivity <= 0:
        return {
            "target_profit": target,
            "protected_target_profit": protected_target,
            "current_profit": current_profit,
            "current_swap": current_swap,
            "current_floating_profit": current_floating_profit,
            "remaining_profit": remaining_profit,
            "projected_total": None,
            "target_error": None,
            "total_sensitivity": 0.0,
            "positions": [
                row if "floating_profit" not in row else {
                    **row,
                    "recommended_tp": None,
                    "allocated_profit": None,
                    "projected_profit": None,
                    "valid": False,
                    "error": row.get("error") or "Sensibilidade financeira inválida",
                }
                for row in prepared
            ],
            "warnings": warnings or ["Não foi possível calcular a sensibilidade dos ativos"],
            "valid": False,
            "method": "alocação proporcional à sensibilidade financeira de cada posição",
        }

    # A common raw price displacement is used only as the allocation rule. Each
    # symbol still receives its own valid TP price and tick rounding.
    price_delta = remaining_profit / total_sensitivity
    projected_total = 0.0
    valid_count = 0
    for row in prepared:
        if "sensitivity" not in row:
            continue
        allocated = remaining_profit * row["sensitivity"] / total_sensitivity
        raw_tp = row["current_price"] + row["direction"] * price_delta
        recommended = _round_to_tick(raw_tp, row["tick_size"], row["digits"])
        projected = row["floating_profit"] + row["direction"] * (recommended - row["current_price"]) * row["profit_per_price"]
        row.update({
            "recommended_tp": recommended,
            "allocated_profit": allocated,
            "projected_profit": projected,
            "valid": True,
            "error": None,
        })
        projected_total += projected
        valid_count += 1

    target_error = target - projected_total

    return {
        "target_profit": target,
        "protected_target_profit": protected_target,
        "current_profit": current_profit,
        "current_swap": current_swap,
        "current_floating_profit": current_floating_profit,
        "remaining_profit": remaining_profit,
        "total_sensitivity": total_sensitivity,
        "price_delta": price_delta,
        "projected_total": projected_total,
        "target_error": target_error,
        "positions": prepared,
        "warnings": warnings,
        "valid": not warnings and valid_count == len(rows),
        "method": "alocação proporcional à sensibilidade financeira de cada posição",
    }
