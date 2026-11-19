"""Instrument and account identity shared by journal, history, analytics and alerts.

Broker terminals frequently expose the same instrument as GOLD, XAUUSD,
XAUUSDm or XAUUSD.pro. We retain the broker symbol for auditability and use a
canonical symbol only for cross-account aggregation.

Alias precedence (§4.3 of the evolution plan):

1. ``shared-contracts/instrument_aliases.v1.json`` exported by the EdgeFinder
   clone (loaded as *data*, never as code);
2. the internal fallback table below;
3. the raw normalized symbol.

An unknown symbol is never rewritten into a known one, and the contract's
``distinct_instruments`` (``GC`` is not ``XAUUSD``) are never merged.
"""
from __future__ import annotations

import json
import logging
import re
import threading
import time
from pathlib import Path
from typing import Any, Iterable

logger = logging.getLogger(__name__)

_FALLBACK_ALIASES: dict[str, tuple[str, ...]] = {
    "XAUUSD": ("GOLD", "GOLDUSD", "GOLD SPOT", "XAU", "OURO"),
    "XAGUSD": ("SILVER", "SILVERUSD", "XAG", "PRATA"),
    "US30": ("DOW", "DOWJONES", "DJI", "DJIA", "US30CASH", "WS30", "USA30"),
    "NAS100": ("NASDAQ", "NASDAQ100", "NDX", "US100", "USTEC", "USA100"),
    "US500": ("SPX500", "SP500", "SPX", "US500CASH", "USA500"),
    "USOIL": ("WTI", "CRUDE", "CRUDEOIL", "OIL", "XTIUSD"),
    "UKOIL": ("BRENT", "BRENTOIL", "XBRUSD"),
    "NATGAS": ("NGAS", "NATURALGAS", "XNGUSD"),
    "EURUSD": ("EUR", "EURO", "EUROFX"),
    "GBPUSD": ("GBP", "CABLE", "STERLING"),
    "USDJPY": ("JPY", "YEN"),
    "AUDUSD": ("AUD", "AUSSIE"),
    "USDCAD": ("CAD", "LOONIE"),
    "USDCHF": ("CHF", "SWISSIE"),
    "NZDUSD": ("NZD", "KIWI"),
    "BTCUSD": ("BTC", "BITCOIN", "XBTUSD"),
    "ETHUSD": ("ETH", "ETHEREUM"),
}

_SEPARATORS = re.compile(r"[^A-Z0-9]+")
_SUFFIXES = ("PERPETUAL", "FUTURES", "MICRO", "MINI", "CASH", "SPOT", "INDEX", "PRO", "ECN", "RAW", "PERP", "CFD", "M", "C", "I", "Z", "X", "S", "R")

_LOCK = threading.RLock()
_CONTRACT_CHECK_INTERVAL = 30.0


def normalize_symbol(raw: Any) -> str:
    return _SEPARATORS.sub("", str(raw or "").strip().upper())


class _AliasTable:
    """Resolved alias index with a lazily loaded contract overlay."""

    def __init__(self) -> None:
        self.source = "internal"
        self.contract_generated_at: str | None = None
        self.aliases: dict[str, tuple[str, ...]] = dict(_FALLBACK_ALIASES)
        self.distinct: dict[str, str] = {}
        self.index: dict[str, str] = {}
        self._contract_path: Path | None = None
        self._contract_signature: tuple[int, int] | None = None
        self._last_check = 0.0
        self._rebuild()

    def _rebuild(self) -> None:
        index: dict[str, str] = {}
        for canonical, aliases in self.aliases.items():
            for alias in (canonical, *aliases):
                key = normalize_symbol(alias)
                if key and key not in index:
                    index[key] = canonical
        for name in self.distinct:
            index.pop(normalize_symbol(name), None)
        self.index = index

    def _contract_file(self) -> Path | None:
        if self._contract_path is not None:
            return self._contract_path
        try:
            from config import SHARED_CONTRACTS_DIR
            self._contract_path = Path(SHARED_CONTRACTS_DIR) / "instrument_aliases.v1.json"
        except Exception:  # config unavailable in isolated tests
            self._contract_path = Path("shared-contracts") / "instrument_aliases.v1.json"
        return self._contract_path

    def refresh(self, force: bool = False) -> None:
        now = time.monotonic()
        if not force and now - self._last_check < _CONTRACT_CHECK_INTERVAL:
            return
        self._last_check = now
        path = self._contract_file()
        try:
            stat = path.stat()
            signature = (stat.st_mtime_ns, stat.st_size)
        except OSError:
            if self.source != "internal":
                self.aliases = dict(_FALLBACK_ALIASES)
                self.distinct = {}
                self.source = "internal"
                self.contract_generated_at = None
                self._contract_signature = None
                self._rebuild()
            return
        if signature == self._contract_signature:
            return
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
            if int(payload.get("schema_version", 0)) != 1 or not isinstance(payload.get("aliases"), dict):
                raise ValueError("unsupported alias contract schema")
            merged: dict[str, tuple[str, ...]] = {}
            for canonical, names in payload["aliases"].items():
                merged[str(canonical).upper()] = tuple(str(name) for name in names or ())
            # Internal fallback entries only fill gaps: the contract wins.
            for canonical, names in _FALLBACK_ALIASES.items():
                merged.setdefault(canonical, names)
            self.aliases = merged
            self.distinct = {str(k).upper(): str(v) for k, v in (payload.get("distinct_instruments") or {}).items()}
            self.source = "shared_contract"
            self.contract_generated_at = payload.get("generated_at")
            self._contract_signature = signature
            self._rebuild()
            logger.info("Loaded %d canonical instruments from %s", len(self.aliases), path)
        except (OSError, ValueError, json.JSONDecodeError) as exc:
            logger.warning("Alias contract unusable (%s); keeping %s table", exc, self.source)


_TABLE = _AliasTable()


def _table() -> _AliasTable:
    with _LOCK:
        _TABLE.refresh()
        return _TABLE


def reload_aliases(path: Path | None = None) -> dict[str, Any]:
    """Force a contract reload (tests and admin endpoints)."""
    with _LOCK:
        if path is not None:
            _TABLE._contract_path = Path(path)
            _TABLE._contract_signature = None
        _TABLE.refresh(force=True)
        return alias_health()


def canonical_symbol(raw: Any) -> str:
    """Resolve a broker symbol without turning unknown symbols into false matches."""
    normalized = normalize_symbol(raw)
    if not normalized:
        return "UNKNOWN"
    table = _table()
    if normalized in table.distinct:
        return normalized
    direct = table.index.get(normalized)
    if direct:
        return direct
    for suffix in _SUFFIXES:
        if normalized.endswith(suffix) and len(normalized) > len(suffix):
            resolved = table.index.get(normalized[: -len(suffix)])
            if resolved:
                return resolved
    # Common MT5 suffixes are a few characters after a known symbol (XAUUSD.pro -> XAUUSDPRO).
    for canonical in table.aliases:
        if normalized.startswith(canonical) and len(normalized) <= len(canonical) + 4:
            return canonical
    return normalized


def is_distinct_instrument(raw: Any) -> bool:
    return normalize_symbol(raw) in _table().distinct


def broker_from_server(server: Any) -> str:
    value = str(server or "").strip()
    if not value:
        return "UNKNOWN"
    return re.split(r"[-_ ]", value, maxsplit=1)[0].upper() or "UNKNOWN"


def account_identity(account: dict[str, Any] | None) -> dict[str, Any]:
    account = account or {}
    login = str(account.get("login") or "UNKNOWN")
    server = str(account.get("server") or "UNKNOWN")
    broker = str(account.get("broker") or broker_from_server(server))
    return {
        "account_id": login,
        "login": account.get("login"),
        "broker": broker,
        "server": server,
        "account_key": f"{broker}:{login}:{server}",
        "currency": account.get("currency"),
        "name": account.get("name"),
    }


def alias_table() -> dict[str, list[str]]:
    table = _table()
    return {canonical: list(aliases) for canonical, aliases in table.aliases.items()}


def alias_health() -> dict[str, Any]:
    table = _table()
    return {
        "source": table.source,
        "contract_generated_at": table.contract_generated_at,
        "canonical_count": len(table.aliases),
        "distinct_count": len(table.distinct),
        "contract_path": str(table._contract_file()),
    }


def resolve_broker_symbols(canonicals: Iterable[str], broker_symbols: Iterable[str]) -> dict[str, dict[str, Any]]:
    """Map each canonical symbol to the broker symbol that resolves to it.

    Returns ``{canonical: {"broker_symbol": str | None, "status": "mapped" | "unmapped", "candidates": [...]}}``.
    Exact canonical matches win; otherwise the shortest resolving broker symbol.
    """
    desired_keys = [str(canonical).upper().strip() for canonical in canonicals if str(canonical).strip()]
    desired_set = set(desired_keys)
    by_canonical: dict[str, list[str]] = {}
    for symbol in broker_symbols:
        raw = str(symbol or "").strip()
        if not raw:
            continue
        forms = {canonical_symbol(raw)}
        # Brokers commonly expose the instrument as ``BASE.s``/``BASE.pro``.
        # Match the first component against a requested canonical too; this
        # covers tickers that are not in the known-alias table (e.g. JPN225.s).
        for part in re.split(r"[^A-Z0-9]+", raw.upper()):
            if not part:
                continue
            forms.add(canonical_symbol(part))
            if part in desired_set:
                forms.add(part)
        for form in forms & desired_set:
            by_canonical.setdefault(form, []).append(raw)
    result: dict[str, dict[str, Any]] = {}
    for canonical in desired_keys:
        key = canonical
        candidates = sorted(set(by_canonical.get(key, [])), key=lambda s: (normalize_symbol(s) != key, len(s), s))
        result[key] = {
            "canonical_symbol": key,
            "broker_symbol": candidates[0] if candidates else None,
            "status": "mapped" if candidates else "unmapped",
            "candidates": candidates[:5],
        }
    return result
