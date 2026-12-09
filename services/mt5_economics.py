"""Pure, adapter-driven economics collection with no MT5 import or side effects."""
from __future__ import annotations

import hashlib
import json
import math
import platform
from typing import Any, Sequence


def tolerance_floor(currency_digits: int) -> float:
    """Smallest absolute tolerance in account-currency units."""
    return 10.0 ** (-max(0, int(currency_digits)))


def _number(value: Any) -> float | None:
    try:
        result = float(value)
    except (TypeError, ValueError):
        return None
    return result if math.isfinite(result) else None


def _round_to_step(value: float, step: float) -> float:
    return round(round(value / step) * step, 10) if step > 0 else value


def _clamped_move(info: Any, reference: float, requested: float) -> tuple[float, bool]:
    upper = _number(getattr(info, "session_price_limit_upper", 0.0)) or 0.0
    lower = _number(getattr(info, "session_price_limit_lower", 0.0)) or 0.0
    move = requested
    if upper > 0:
        move = min(move, max(0.0, upper - reference))
    if lower > 0:
        move = min(move, max(0.0, reference - lower))
    move = _round_to_step(move, float(info.trade_tick_size))
    return move, move < requested


def _probe(adapter, info: Any, name: str, requested_move: float, volume: float,
           currency_digits: int) -> dict[str, Any]:
    tick_size = float(info.trade_tick_size)
    directions = []
    for action_name, action_value, reference in (
        ("BUY", adapter.ORDER_TYPE_BUY, float(adapter.symbol_info_tick(info.name).ask)),
        ("SELL", adapter.ORDER_TYPE_SELL, float(adapter.symbol_info_tick(info.name).bid)),
    ):
        move, clamped = _clamped_move(info, reference, requested_move)
        for sign in (1, -1):
            close = _round_to_step(reference + sign * move, tick_size)
            expected = action_value == adapter.ORDER_TYPE_BUY and 1 or -1
            expected *= (close - reference) / tick_size * float(info.trade_tick_value) * volume
            native = adapter.order_calc_profit(action_value, info.name, volume, reference, close)
            if native is None or not math.isfinite(float(native)) or float(native) == 0.0:
                status, reason, ratio = "not_measured", "native_zero", None
                tolerance = None
            else:
                native = float(native)
                tolerance = tolerance_floor(currency_digits) + 0.01 * abs(expected)
                ratio = abs(expected / native) if native else None
                error = abs(native - expected)
                status = "verified" if error <= tolerance else "mismatch"
                reason = "within_tolerance" if status == "verified" else "outside_tolerance"
            expected_profit = (1 if action_value == adapter.ORDER_TYPE_BUY else -1) * (
                (close - reference) / tick_size * float(info.trade_tick_value_profit) * volume
            )
            expected_loss = (1 if action_value == adapter.ORDER_TYPE_BUY else -1) * (
                (close - reference) / tick_size * float(info.trade_tick_value_loss) * volume
            )
            ratio_profit = abs(expected_profit / float(native)) if native else None
            ratio_loss = abs(expected_loss / float(native)) if native else None
            directions.append({
                "action": action_name,
                "reference": reference,
                "close": close,
                "expected": expected,
                "native": native,
                "expected_profit": expected_profit,
                "expected_loss": expected_loss,
                "ratio": ratio,
                "ratio_profit": ratio_profit,
                "ratio_loss": ratio_loss,
                "tolerance": tolerance,
                "status": status,
                "reason": reason,
            })
    ratios = [item for direction in directions for item in (direction["ratio_profit"], direction["ratio_loss"])
              if item is not None]
    asymmetric = bool(ratios and max(ratios) - min(ratios) > 0.01 * max(ratios))
    statuses = {direction["status"] for direction in directions}
    if "not_measured" in statuses:
        status = "not_measured"
    elif "mismatch" in statuses:
        status = "mismatch"
    else:
        status = "verified"
    reason = next((direction["reason"] for direction in directions
                   if direction["status"] != "verified"), "within_tolerance")
    return {
        "name": name,
        "requested_move": requested_move,
        "move": directions[0]["close"] - directions[0]["reference"] if directions else 0.0,
        "clamped": any(abs(direction["close"] - direction["reference"]) < requested_move
                       for direction in directions),
        "directions": directions,
        "asymmetric": asymmetric,
        "status": status,
        "reason": reason,
    }


def _base_record(info: Any) -> dict[str, Any]:
    return {
        "symbol": info.name,
        "canonical": str(info.name).upper(),
        "path": getattr(info, "path", None),
        "currency_base": getattr(info, "currency_base", None),
        "currency_profit": getattr(info, "currency_profit", None),
        "digits": getattr(info, "digits", None),
        "point": getattr(info, "point", None),
        "trade_tick_size": getattr(info, "trade_tick_size", None),
        "trade_tick_value": getattr(info, "trade_tick_value", None),
        "trade_tick_value_profit": getattr(info, "trade_tick_value_profit", None),
        "trade_tick_value_loss": getattr(info, "trade_tick_value_loss", None),
        "trade_contract_size": getattr(info, "trade_contract_size", None),
        "volume_min": getattr(info, "volume_min", None),
        "volume_step": getattr(info, "volume_step", None),
        "volume_max": getattr(info, "volume_max", None),
        "volume_limit": getattr(info, "volume_limit", None),
        "trade_calc_mode": getattr(info, "trade_calc_mode", None),
        "trade_mode": getattr(info, "trade_mode", None),
        "spread": getattr(info, "spread", None),
        "spread_float": getattr(info, "spread_float", None),
        "spread_points": getattr(info, "spread", None),
        "trade_stops_level": getattr(info, "trade_stops_level", None),
        "trade_freeze_level": getattr(info, "trade_freeze_level", None),
        "session_price_limit_upper": getattr(info, "session_price_limit_upper", None),
        "session_price_limit_lower": getattr(info, "session_price_limit_lower", None),
        "select": bool(getattr(info, "visible", False)),
        "visible": bool(getattr(info, "visible", False)),
    }


def collect_economics(adapter, *, account_login: int, candidates: Sequence[str],
                      collected_utc: str, script_sha256: str) -> dict[str, Any]:
    """Collect probes through the explicit adapter allowlist only."""
    account = adapter.account_info()
    if int(account.login) != int(account_login):
        raise ValueError("account_login_mismatch")
    # ACCOUNT_TRADE_EXPERT is an EA permission, not the toolbar's current
    # Algo Trading state. The allowlist, not this permission, guards collection.
    terminal = adapter.terminal_info()
    adapter.symbols_get()

    records = []
    failures = []
    for symbol in dict.fromkeys(str(item).strip() for item in candidates if str(item).strip()):
        try:
            info = adapter.symbol_info(symbol)
            if info is None:
                records.append({"symbol": symbol, "canonical": symbol.upper(),
                                "status": "not_measured", "reason": "symbol_info_unavailable", "probes": []})
                continue
            record = _base_record(info)
            record["bid"] = float(adapter.symbol_info_tick(symbol).bid)
            record["ask"] = float(adapter.symbol_info_tick(symbol).ask)
            if not bool(getattr(info, "visible", False)):
                record.update({"status": "not_measured", "reason": "symbol_not_in_market_watch", "probes": []})
            else:
                tick_size = _number(getattr(info, "trade_tick_size", None))
                volume_min = _number(getattr(info, "volume_min", None))
                volume_step = _number(getattr(info, "volume_step", None))
                if not tick_size or tick_size <= 0 or not volume_min or volume_min <= 0 or not volume_step or volume_step <= 0:
                    record.update({"status": "not_measured", "reason": "invalid_probe_metadata", "probes": []})
                else:
                    volume = _round_to_step(volume_min, volume_step)
                    large_move = max(100 * tick_size, 0.01 * record["ask"])
                    reference = float(adapter.symbol_info_tick(symbol).ask)
                    requested_large, clamped = _clamped_move(info, reference, large_move)
                    if requested_large <= 0:
                        record.update({"status": "not_measured", "reason": "price_limit_clamped", "probes": []})
                    else:
                        record["volume"] = volume
                        record["probes"] = [
                            _probe(adapter, info, "tick_1", tick_size, volume, account.currency_digits),
                            _probe(adapter, info, "tick_10", 10 * tick_size, volume, account.currency_digits),
                            _probe(adapter, info, "large", large_move, volume, account.currency_digits),
                        ]
                        record["asymmetric"] = any(probe["asymmetric"] for probe in record["probes"])
                        decisive = [probe for probe in record["probes"] if probe["name"] != "tick_1"]
                        statuses = {probe["status"] for probe in decisive}
                        record["status"] = ("not_measured" if "not_measured" in statuses else
                                            "mismatch" if "mismatch" in statuses else "verified")
                        record["reason"] = next((probe["reason"] for probe in decisive
                                                 if probe["status"] != "verified"), "within_tolerance")
            records.append(record)
        except (AttributeError, TypeError, ValueError, RuntimeError) as exc:
            failures.append({"function": "symbol_probe", "symbol": symbol, "message": str(exc)})
            records.append({"symbol": symbol, "canonical": symbol.upper(),
                            "status": "error", "reason": str(exc), "probes": []})

    return {
        "schema_version": "mt5-economics/1",
        "collected_utc": collected_utc,
        "script_sha256": script_sha256,
        "python": platform.python_version(),
        "terminal": {"build": getattr(terminal, "build", None), "name": getattr(terminal, "name", None)},
        "account": {
            "login_sha256": hashlib.sha256(str(account.login).encode()).hexdigest(),
            "currency": account.currency,
            "server": account.server,
            "company": getattr(account, "company", None),
            "currency_digits": account.currency_digits,
            "margin_mode": getattr(account, "margin_mode", None),
            "trade_allowed": getattr(account, "trade_allowed", None),
            "trade_expert": getattr(account, "trade_expert", None),
        },
        "records": records,
        "not_measured": [record["symbol"] for record in records if record["status"] == "not_measured"],
        "failures": failures,
    }


def validate_report(report: dict[str, Any]) -> None:
    """Reject incomplete or privacy-breaking reports before publication."""
    if report.get("schema_version") != "mt5-economics/1":
        raise ValueError("invalid_schema_version")
    for key in ("collected_utc", "script_sha256", "python", "terminal", "account", "records", "not_measured", "failures"):
        if key not in report:
            raise ValueError(f"missing_{key}")
    if "login" in report["account"] or not report["account"].get("login_sha256"):
        raise ValueError("login_privacy_contract")
    if report["terminal"].get("build") is None or not report["script_sha256"]:
        raise ValueError("missing_provenance")
    json.dumps(report, allow_nan=False)
