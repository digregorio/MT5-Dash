"""Aggregate take-profit calculator based on the live MT5 position snapshot.

A global dollar target has no unique TP price when symbols differ. The
calculator therefore documents its allocation: positions are grouped by
symbol and direction, each group receives an equal share of the remaining
target, and the group's single TP price is derived from its aggregate cash
sensitivity (one TP per asset — never one per position) and rounded to the
symbol tick. The projected total is recalculated after that rounding so
operators can see the residual error before using the values.
"""

from __future__ import annotations

import math
from typing import Any, Iterable


# Versioned execution margin. Zero until realized slippage is measured in a
# separate, authorized history-deals review; it is not a claim of zero cost.
execution_margin_rate = 0.0


def _finite(value: Any) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def _required_flag(value: Any) -> bool:
    """Normalize the ``account_sensitivity_required`` marker.

    The producer sends a real ``bool``; an integer ``1`` (JSON/serialization)
    is also honored. NaN (pandas filling a missing optional column) and any
    other value are ``False`` — a missing marker must never silently force the
    conversion path, and a non-bool must never silently force raw ticks.
    """
    return value is True or value == 1


def _direction(position_type: Any) -> int:
    return 1 if str(position_type or "").strip().lower() in {"buy", "long", "0"} else -1


def _digits(value: Any, default: int = 5) -> int:
    parsed = _finite(value)
    if parsed is None:
        return default
    return max(0, min(10, int(parsed)))


def _round_to_tick(price: float, tick_size: float | None, digits: int) -> float:
    if tick_size is None or tick_size <= 0:
        return round(price, digits)
    return round(round(price / tick_size) * tick_size, digits)


def _input_economics_basis(item: dict[str, Any]) -> str:
    if item.get("economics_version") == "1" and item.get("economics_basis") == "verified_metadata":
        return "verified_metadata"
    return "blocked"


def _with_economics(result: dict[str, Any], rows: list[dict[str, Any]]) -> dict[str, Any]:
    bases: dict[str, str] = {}
    for row in rows:
        symbol = str(row.get("symbol") or "—")
        basis = row.get("economics_basis") or "blocked"
        if symbol in bases and bases[symbol] != basis:
            bases[symbol] = "mixed"
        else:
            bases[symbol] = basis
    unique = set(bases.values())
    result["economics_version"] = "1"
    result["economics_bases"] = bases
    result["economics_basis"] = unique.pop() if len(unique) == 1 else "mixed" if unique else "blocked"
    return result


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
        "economics_version": "1",
        "economics_basis": _input_economics_basis(item),
    }


def calculate_aggregate_take_profit(
    positions: Iterable[dict[str, Any]],
    target_profit: Any,
) -> dict[str, Any]:
    """Calculate TP prices using each position's observed MT5 P/L-to-price ratio.

    The primary ratio is derived from the live snapshot itself: the current
    price-only profit is compared with the entry price and current price. This
    follows the same movement already reported by MT5 instead of assuming a
    universal tick value across assets. Tick metadata is used only as a fallback
    when the observed movement is too small or unavailable. For live foreign-
    currency instruments, an MT5 account-currency projection takes priority;
    missing conversion prevents installation instead of trusting raw ticks.
    """
    target = _finite(target_profit)
    if target is None:
        raise ValueError("target_profit must be a finite number")
    # Keep the API field while making the execution-margin version explicit.
    protected_target = target * (1.0 + execution_margin_rate)

    rows = list(positions or [])
    if not rows:
        return _with_economics({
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
        }, [])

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
        # Some MT5 adapters publish no entry field. Infer it only from
        # verified economics; blocked metadata must not become an observed-
        # sensitivity bypass. A valid native projection does not need entry.
        if entry_price is None:
            native_available = any(
                (_finite(item.get(name)) or 0.0) > 0
                for name in ("account_sensitivity_profit", "account_sensitivity_loss")
            )
            if _input_economics_basis(item) != "verified_metadata" and not native_available:
                warnings.append(f"{symbol}: preço de entrada ausente e economia não verificada")
                prepared.append(_invalid_row(item, "Preço de entrada indisponível e economia não verificada"))
                continue
            if native_available:
                entry_price = current_price
            else:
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
            "account_sensitivity_required": _required_flag(item.get("account_sensitivity_required")),
            "account_sensitivity_profit": _finite(item.get("account_sensitivity_profit")),
            "account_sensitivity_loss": _finite(item.get("account_sensitivity_loss")),
            "economics_version": "1",
            "economics_basis": _input_economics_basis(item),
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
        direction = row["direction"]
        observed_move = direction * (row["current_price"] - row["entry_price"]) if row.get("entry_price") is not None else 0.0
        observed_profit = row["profit"]  # Swap is a cash offset, not price sensitivity (see below)
        native_sensitivity = row['account_sensitivity_profit' if favorable_move else 'account_sensitivity_loss']
        if native_sensitivity is not None and native_sensitivity > 0:
            row['profit_per_price'] = native_sensitivity
            row['ratio_source'] = 'mt5_account_currency'
            row['economics_basis'] = 'account_currency_projection'
            row["sensitivity"] = row["profit_per_price"]
            total_sensitivity += row["sensitivity"]
            continue
        if row['account_sensitivity_required'] and row['economics_basis'] != 'verified_metadata':
            # A known foreign-currency instrument must not silently fall back
            # to unconverted ticks (or a cent-rounded near-entry observation).
            row.update(valid=False, recommended_tp=None, projected_profit=None,
                       error='Conversão MT5 para a moeda da conta indisponível')
            warnings.append(f"{row['symbol']}: {row['error']}")
            continue
        tick_value = row["tick_value_profit"] if favorable_move else row["tick_value_loss"]
        if row["tick_size"] is None or tick_value is None or row["tick_size"] <= 0 or tick_value <= 0 or row["volume"] <= 0:
            warnings.append(f"{row['symbol']}: tick size/value real ausente ou inválido")
            row["valid"] = False
            row["error"] = "MT5 não forneceu tick size/value válido para este ativo"
            continue
        row["tick_value_used"] = tick_value
        if (observed_move > 0 and observed_profit > 0) or (observed_move < 0 and observed_profit < 0):
            # Both gains and losses reveal the account-currency sensitivity.
            # Some CFDs report tick values in the instrument's profit currency;
            # falling back merely because a trade is losing misprices its TP.
            # Swap is a cash offset, already in floating_profit, not a price
            # sensitivity. Including it here counts financing as price movement.
            row["profit_per_price"] = observed_profit / observed_move
            row["ratio_source"] = "observed_mt5_move"
            row["economics_basis"] = "account_currency_projection"
        else:
            if row["economics_basis"] != "verified_metadata":
                row.update(valid=False, recommended_tp=None, projected_profit=None,
                           error="Economia por metadados não verificada")
                warnings.append(f"{row['symbol']}: {row['error']}")
                continue
            # Tick-metadata fallback: money per price unit is
            # (tick_value / tick_size) * volume. Use the direction-correct
            # tick value so shorts/longs both get a positive sensitivity.
            row["profit_per_price"] = (tick_value / row["tick_size"]) * row["volume"]
            row["ratio_source"] = "tick_metadata_fallback"
        row["sensitivity"] = row["profit_per_price"]
        total_sensitivity += row["sensitivity"]

    if total_sensitivity <= 0:
        return _with_economics({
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
            "method": "TP por posição: alocacao igual em dolares, validacao de lado e preco positivo",
        }, prepared)

    # One TP per asset: positions of the same symbol and direction share a
    # single price level — a single asset must have a single TP that reaches
    # the defined target, never one TP per position (positions of the same
    # symbol can carry different sensitivities — observed vs tick fallback —
    # which per-position allocation would split into different prices). A
    # hedging account can still hold buys and sells of the same symbol; those
    # are separate groups and necessarily live on opposite sides of the price.
    # Allocation is equal-dollar per symbol-direction group, and each group's
    # price move comes from its own aggregate sensitivity — a JPY pair at ~163
    # and EURCHF at ~0.93 must never be forced to move by the same absolute
    # price displacement (which sensitivity-proportional allocation would do).
    valid_candidates = [row for row in prepared if "sensitivity" in row]
    if not valid_candidates:
        return _with_economics({
            "target_profit": target,
            "protected_target_profit": protected_target,
            "current_profit": current_profit,
            "current_swap": current_swap,
            "current_floating_profit": current_floating_profit,
            "remaining_profit": remaining_profit,
            "projected_total": None,
            "target_error": None,
            "total_sensitivity": 0.0,
            "positions": prepared,
            "warnings": warnings or ["Não foi possível calcular a sensibilidade dos ativos"],
            "valid": False,
            "method": "TP único por ativo (símbolo+direção), validação de lado e preço positivo",
        }, prepared)
    groups: dict[tuple[str, int], dict[str, Any]] = {}
    for row in valid_candidates:
        key = (str(row["symbol"]), int(row["direction"]))
        group = groups.setdefault(key, {"rows": [], "sensitivity": 0.0})
        group["rows"].append(row)
        group["sensitivity"] += row["profit_per_price"]

    allocated_per_group = remaining_profit / len(groups)
    projected_total = 0.0
    valid_count = 0
    for (symbol, direction), group in groups.items():
        rows = group["rows"]
        sensitivity = group["sensitivity"]
        current_price = rows[0]["current_price"]
        tick_size = rows[0]["tick_size"]
        digits = rows[0]["digits"]
        # One price move for the whole group: its allocated dollars over the
        # group's aggregate sensitivity — every row closes at the same price.
        group_price_move = allocated_per_group / sensitivity
        raw_tp = current_price + direction * group_price_move
        # Per-row share of the group allocation (informative only).
        for row in rows:
            row["allocated_profit"] = allocated_per_group * row["profit_per_price"] / sensitivity
        # Sanity: the TP must be a positive price on the favorable side of the
        # current price. A negative or wrong-side TP never reaches MT5.
        min_distance = tick_size or 0.0
        error = None
        if raw_tp <= 0:
            error = f"TP calculado ({raw_tp:.5f}) é negativo ou zero"
        elif direction > 0 and raw_tp <= current_price + min_distance:
            error = f"TP de compra ({raw_tp:.5f}) não está acima do preço atual"
        elif direction < 0 and raw_tp >= current_price - min_distance:
            error = f"TP de venda ({raw_tp:.5f}) não está abaixo do preço atual"
        if error is None:
            recommended = _round_to_tick(raw_tp, tick_size, digits)
            # Re-validate after rounding: rounding can push the TP to the wrong side.
            if (direction > 0 and recommended <= current_price) or (direction < 0 and recommended >= current_price) or recommended <= 0:
                error = f"TP após arredondamento ({recommended:.5f}) ficou inválido"
        if error is not None:
            for row in rows:
                row.update({"recommended_tp": None, "projected_profit": None,
                            "valid": False, "error": error})
            warnings.append(f"{symbol}: {error} — instalação recusada")
            continue
        for row in rows:
            projected = row["floating_profit"] + row["direction"] * (recommended - row["current_price"]) * row["profit_per_price"]
            row.update({
                "recommended_tp": recommended,
                "projected_profit": projected,
                "valid": True,
                "error": None,
            })
            projected_total += projected
            valid_count += 1

    target_error = target - projected_total

    return _with_economics({
        "target_profit": target,
        "protected_target_profit": protected_target,
        "current_profit": current_profit,
        "current_swap": current_swap,
        "current_floating_profit": current_floating_profit,
        "remaining_profit": remaining_profit,
        "total_sensitivity": total_sensitivity,
        "projected_total": projected_total,
        "target_error": target_error,
        "positions": prepared,
        "warnings": warnings,
        "valid": valid_count > 0 and valid_count == len(prepared),
        "method": "TP único por ativo (símbolo+direção): alocação igual em dólares por grupo, deslocamento pela sensibilidade agregada do grupo",
    }, prepared)
