"""Market close schedule + projected swap (carry) for open positions.

Pure functions only — never imports MetaTrader5. The operational worker feeds
broker data (``symbol_info`` fields: swap_mode, swap_long/short, tick values,
contract size, trade_mode) and this module answers two questions:

1. When does this market close next (server clock), and is it the daily
   rollover, an early session end, or the weekend? Crypto is 24/7: there
   is no close; the boundary is the nightly swap rollover at midnight.
2. If the position stays open through that close, what swap (carry) does the
   broker charge/credit for ONE night — and is that night a 3× rollover?

The close table is a documented default per instrument class, overridable via
``MARKET_CLOSE_JSON`` ({"US30": {"close": "23:00", "reopen_minutes": 60}, ...}).
Broker specifics that the table gets wrong are learned from observed tick gaps
(the worker records reopen delays in SQLite and passes them in).
"""
from __future__ import annotations

import json
import os
from datetime import datetime, timedelta, timezone
from typing import Any, Optional

# ---------------------------------------------------------------------------
# Swap modes (MT5 ENUM_SYMBOL_SWAP_MODE)
# ---------------------------------------------------------------------------
SWAP_MODE_DISABLED = 0
SWAP_MODE_POINTS = 1
SWAP_MODE_CURRENCY_SYMBOL = 2     # per lot, in the BASE currency
SWAP_MODE_CURRENCY_MARGIN = 3     # per lot, in the margin currency
SWAP_MODE_CURRENCY_DEPOSIT = 4    # per lot, in the ACCOUNT currency
SWAP_MODE_INTEREST_CURRENT = 5    # annual % on current price
SWAP_MODE_INTEREST_OPEN_PRICE = 6 # annual % on open price

_SWAP_MODE_NAMES = {
    SWAP_MODE_DISABLED: "desativado",
    SWAP_MODE_POINTS: "pontos",
    SWAP_MODE_CURRENCY_SYMBOL: "moeda base",
    SWAP_MODE_CURRENCY_MARGIN: "moeda da margem",
    SWAP_MODE_CURRENCY_DEPOSIT: "moeda da conta",
    SWAP_MODE_INTEREST_CURRENT: "juros anual",
    SWAP_MODE_INTEREST_OPEN_PRICE: "juros anual (preço de entrada)",
}

# ---------------------------------------------------------------------------
# Close table. Server-clock times (HH:MM). Crypto trades 24/7: no close.
# Every entry may also carry ``reopen_minutes`` (typical broker reopen delay).
# ---------------------------------------------------------------------------
_DEFAULT_CLOSE_TABLE: dict[str, dict[str, Any]] = {
    # FX majors/minors + metals: 24/5, daily rollover at server midnight.
    "fx": {"close": "00:00", "reopen_minutes": 5},
    "metal": {"close": "00:00", "reopen_minutes": 60},
    # US cash indices: stop trading at 23:00 server (16:00 ET).
    "index_us": {"close": "23:00", "reopen_minutes": 60},
    # European indices: ~23:00 server as well (22:45-23:00 per broker).
    "index_eu": {"close": "23:00", "reopen_minutes": 60},
    # Asia indices.
    "index_asia": {"close": "00:00", "reopen_minutes": 120},
    # Oil CFDs: close at server midnight, brokers often reopen late
    # (the Brent case the operator reported: ~3h).
    "oil": {"close": "00:00", "reopen_minutes": 180},
    # Crypto: 24/7 sem fechamento — só rollover diário (meia-noite) para o swap.
    # ``reopen_minutes=0`` sinaliza que não há gap de mercado.
    "crypto": {"close": "00:00", "reopen_minutes": 0},
}

# Symbol name -> class. Checked case-insensitively, prefix/substring match.
_CLASS_RULES: tuple[tuple[tuple[str, ...], str], ...] = (
    (("BTC", "ETH", "XRP", "SOL", "DOGE", "CRYPTO"), "crypto"),
    (("XAU", "GOLD", "XAG", "SILVER"), "metal"),
    (("BRENT", "CRUDE", "WTI", "OIL", "NGAS", "GAS"), "oil"),
    (("US30", "US500", "SPX", "NAS", "USTEC", "DJ30", "VIX", "US2000"), "index_us"),
    (("GER", "DAX", "UK100", "FTSE", "EU50", "STOXX", "CAC", "ESP35", "SMI"), "index_eu"),
    (("JPN", "NIKKEI", "HK", "AUS200", "CHINA"), "index_asia"),
)

_US_STOCK_HINTS = ("SPB", "STOCK", "AAPL", "MSFT", "TSLA", "AMZN", "NVDA", "META", "GOOG")


def symbol_class(symbol: str) -> str:
    """Best-effort instrument class from the broker symbol name."""
    sym = str(symbol or "").upper().rstrip("M").strip()
    for keys, cls in _CLASS_RULES:
        if any(k in sym for k in keys):
            return cls
    base = sym.split(".")[0].replace("-", "")
    if len(base) == 6 and base.isalpha():
        return "fx"
    if any(h in sym for h in _US_STOCK_HINTS):
        return "index_us"
    return "fx"  # conservative default: treat as 24/5 rollover


def _close_table() -> dict[str, dict[str, Any]]:
    table = dict(_DEFAULT_CLOSE_TABLE)
    raw = os.getenv("MARKET_CLOSE_JSON", "").strip()
    if raw:
        try:
            overrides = json.loads(raw)
            if isinstance(overrides, dict):
                for cls, entry in overrides.items():
                    if isinstance(entry, dict) and entry.get("close"):
                        table[str(cls)] = entry
        except ValueError:
            pass
    return table


def close_entry(symbol: str) -> Optional[dict[str, Any]]:
    """The close rule for ``symbol``: {'close': 'HH:MM', 'reopen_minutes': int}."""
    return _close_table().get(symbol_class(symbol))


def next_market_close(symbol: str, server_now: datetime) -> Optional[dict[str, Any]]:
    """Next close/rollover for the symbol, on the server clock.

    Returns ``{'close_at': datetime(server, naive), 'kind': str,
    'close_weekday': int, 'reopen_minutes': int|None}``. ``kind``:
    'weekend' | 'daily' | 'rollover'. For crypto (24/7) the market never
    closes: ``kind='rollover'`` marks the nightly swap boundary at
    server midnight with ``reopen_minutes=0`` (no gap).
    """
    entry = close_entry(symbol)
    if not entry:
        return None
    try:
        hh, mm = (int(p) for p in str(entry.get("close", "00:00")).split(":")[:2])
    except (ValueError, AttributeError):
        return None
    today_close = server_now.replace(hour=hh, minute=mm, second=0, microsecond=0)
    if today_close <= server_now:
        today_close += timedelta(days=1)
    weekday = today_close.weekday()  # 0=Mon..6=Sun
    if symbol_class(symbol) == "crypto":
        kind = "rollover"
    else:
        kind = "weekend" if weekday == 5 else ("daily" if weekday != 4 else "daily_fri")
        if weekday == 4 and symbol_class(symbol) in {"fx", "metal", "oil", "index_us", "index_eu", "index_asia"}:
            # Friday close: the market stays shut until Sunday evening (FX) or
            # Monday (indices/oil). The reopen estimate from the table/learning
            # applies to the weekend gap too, but the banner flags it separately.
            kind = "weekend"
    reopen = entry.get("reopen_minutes")
    return {"close_at": today_close, "kind": kind, "close_weekday": weekday,
            "reopen_minutes": int(reopen) if reopen is not None else None}


# ---------------------------------------------------------------------------
# Projected swap (one night)
# ---------------------------------------------------------------------------
def _point_value(info: dict[str, Any]) -> Optional[float]:
    """Account-currency value of 1 point for 1.0 lot (None when unknown)."""
    point = info.get("point")
    tick_size = info.get("trade_tick_size")
    tick_value = info.get("trade_tick_value")
    account_currency = str(info.get("account_currency") or "").upper()
    profit_currency = str(info.get("currency_profit") or "").upper()
    if not account_currency or not profit_currency:
        return None
    if account_currency != profit_currency and not (
            info.get("economics_version") == "1"
            and info.get("economics_basis") == "verified_metadata"):
        return None
    try:
        if point and tick_size and tick_value:
            return float(tick_value) * (float(point) / float(tick_size))
    except (TypeError, ValueError):
        return None
    return None


def _base_unit_value(info: dict[str, Any]) -> Optional[float]:
    """Account-currency value of 1 unit of the base currency (approximation)."""
    price = info.get("price")
    base = str(info.get("currency_base") or "").upper()
    acct = str(info.get("account_currency") or "USD").upper()
    profit_ccy = str(info.get("currency_profit") or "").upper()
    try:
        price = float(price)
    except (TypeError, ValueError):
        return None
    if price <= 0:
        return None
    if base == acct:
        return 1.0
    if profit_ccy == acct:
        # Quote currency == account currency: 1 base unit == `price`.
        return price
    # Cross pair with account currency elsewhere: unsolvable without a rate.
    return None


def swap_one_night(info: dict[str, Any], side: str, volume: float) -> dict[str, Any]:
    """Swap the broker will charge/credit for ONE rollover night.

    ``info`` needs: swap_mode, swap_long, swap_short, point, trade_tick_value,
    trade_tick_size, trade_contract_size, price, currency_base, account_currency.
    Returns ``{'amount': float|None, 'currency': str, 'mode': str, 'exact': bool}``.
    Amount is in the ACCOUNT currency; negative = the trader pays.
    """
    mode = int(info.get("swap_mode") or 0)
    raw = float(info.get("swap_long") if side == "long" else info.get("swap_short") or 0.0) if (
        info.get("swap_long") is not None and info.get("swap_short") is not None) else 0.0
    vol = max(0.0, float(volume or 0.0))
    base = {"mode": _SWAP_MODE_NAMES.get(mode, str(mode)), "currency": info.get("account_currency") or "?", "exact": True}

    if mode == SWAP_MODE_DISABLED:
        return {**base, "amount": 0.0}
    if mode == SWAP_MODE_POINTS:
        pv = _point_value(info)
        if pv is None:
            return {**base, "amount": None, "exact": False}
        return {**base, "amount": round(raw * pv * vol, 2)}
    if mode in (SWAP_MODE_CURRENCY_DEPOSIT, SWAP_MODE_CURRENCY_MARGIN):
        return {**base, "amount": round(raw * vol, 2)}
    if mode == SWAP_MODE_CURRENCY_SYMBOL:
        unit = _base_unit_value(info)
        if unit is None:
            return {**base, "amount": None, "exact": False}
        return {**base, "amount": round(raw * unit * vol, 2)}
    if mode in (SWAP_MODE_INTEREST_CURRENT, SWAP_MODE_INTEREST_OPEN_PRICE):
        # Annual percent on notional. swap_long holds e.g. -3.2 (percent).
        # Notional in account currency:
        # - quote == account (BTCUSD, EURUSD): vol*contract*price (price already in account)
        # - base == account (USDJPY, USDCAD): vol*contract (base units already in account)
        # - cross without a rate: unknown (honest).
        contract = float(info.get("trade_contract_size") or 0.0)
        price = float(info.get("price") or 0.0)
        base_ccy = str(info.get("currency_base") or "").upper()
        profit_ccy = str(info.get("currency_profit") or "").upper()
        acct = str(info.get("account_currency") or "USD").upper()
        if contract <= 0 or price <= 0 or vol <= 0:
            return {**base, "amount": None, "exact": False}
        if profit_ccy == acct:
            notional = vol * contract * price
        elif base_ccy == acct:
            notional = vol * contract
        else:
            return {**base, "amount": None, "exact": False}
        if notional <= 0:
            return {**base, "amount": None, "exact": False}
        return {**base, "amount": round(raw / 100.0 / 360.0 * notional, 2)}
    # Unknown/rare modes (REOPEN_*): honest "unknown".
    return {**base, "amount": None, "exact": False}


def is_triple_swap_night(close_weekday: int, swap_rollover3days: Optional[int]) -> bool:
    """The night starting at this close carries 3× swap.

    MT5 ``SYMBOL_SWAP_ROLLOVER3DAYS`` uses DAY_OF_WEEK (0=Sunday..3=Wednesday
    ...6=Saturday); most brokers use Wednesday=3 for FX.
    """
    return swap_rollover3days is not None and close_weekday == int(swap_rollover3days)


def position_close_brief(symbol: str, side: str, volume: float, info: dict[str, Any],
                         server_now: datetime, reopen_observed_minutes: Optional[int] = None) -> dict[str, Any]:
    """Everything the banner/notification needs for one open position.

    Crypto (24/7) nunca fecha, mas tem rollover diário de swap à meia-noite:
    ``trades_24_7=True`` marca a ausência de gap e ``close_kind='rollover'``
    marca a virada de carry. Todo ativo (incluindo os da watchlist ICT)
    recebe projeção de swap aqui.
    """
    close = next_market_close(symbol, server_now)
    if close is None:
        return {"symbol": symbol, "trades_24_7": True}
    minutes = (close["close_at"] - server_now).total_seconds() / 60.0
    swap = swap_one_night(info, side, volume)
    triple = is_triple_swap_night(close["close_weekday"], info.get("swap_rollover3days"))
    reopen = reopen_observed_minutes if reopen_observed_minutes is not None else close["reopen_minutes"]
    return {
        "symbol": symbol,
        "trades_24_7": symbol_class(symbol) == "crypto",
        "class": symbol_class(symbol),
        "close_at": close["close_at"].isoformat(timespec="minutes"),
        "close_in_minutes": round(minutes) if minutes >= 0 else 0,
        "close_kind": close["kind"],
        "reopen_minutes": reopen,
        "swap_one_night": swap,
        "triple_swap_night": triple,
        "swap_mode": swap["mode"],
    }
