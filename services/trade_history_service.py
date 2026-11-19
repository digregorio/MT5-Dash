"""Historical MT5 deal ingestion for the operational worker.

Runs only inside the worker (the sole MT5 owner). Produces normalized,
idempotent trade records keyed by ``account_key:position:<position_id>`` so
re-syncing the same window never duplicates trades and several
brokers/accounts consolidate by ``canonical_symbol``.
"""
from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timedelta
import logging
from typing import Any, Optional

import pandas as pd

from services.instrument_identity import account_identity, canonical_symbol
from services.trade_strategy_source import strategy_source
from services.trade_enrichment import server_time_from_epoch, time_context

logger = logging.getLogger(__name__)


class TradeHistoryService:
    """Import closed positions from MT5 history without direct API access."""

    SCHEMA_VERSION = 2

    def __init__(self, mt5_service: Any, data_storage: Any, server_offset_hours: Optional[float] = None):
        self.mt5_service = mt5_service
        self.data_storage = data_storage
        self._server_offset_hours = server_offset_hours

    # ------------------------------------------------------------------ helpers
    def server_offset_hours(self) -> float:
        if self._server_offset_hours is not None:
            return float(self._server_offset_hours)
        getter = getattr(self.mt5_service, "get_server_utc_offset_hours", None)
        if callable(getter):
            try:
                value = getter()
                if value is not None:
                    return float(value)
            except Exception:  # noqa: BLE001 - offset is best effort
                logger.debug("server offset unavailable from MT5", exc_info=True)
        try:
            from config import MT5_SERVER_UTC_OFFSET_HOURS
            return float(MT5_SERVER_UTC_OFFSET_HOURS)
        except Exception:  # noqa: BLE001
            return 2.0

    @staticmethod
    def _deal_dict(deal: Any) -> dict[str, Any]:
        when = server_time_from_epoch(getattr(deal, "time", None))
        return {
            "ticket": getattr(deal, "ticket", None),
            "order": getattr(deal, "order", None),
            "position_id": getattr(deal, "position_id", None),
            "time": when.isoformat(timespec="seconds") if when else None,
            "type": getattr(deal, "type", None),
            "entry": getattr(deal, "entry", None),
            "reason": getattr(deal, "reason", None),
            "volume": getattr(deal, "volume", 0.0),
            "price": getattr(deal, "price", 0.0),
            "profit": getattr(deal, "profit", 0.0),
            "commission": getattr(deal, "commission", 0.0),
            "swap": getattr(deal, "swap", 0.0),
            "fee": getattr(deal, "fee", 0.0),
            "symbol": getattr(deal, "symbol", ""),
            "comment": getattr(deal, "comment", ""),
            "magic": getattr(deal, "magic", None),
        }

    @staticmethod
    def _number(value: Any) -> float:
        try:
            return float(value or 0.0)
        except (TypeError, ValueError):
            return 0.0

    @staticmethod
    def _parse(value: Any) -> Optional[datetime]:
        if not value:
            return None
        try:
            return datetime.fromisoformat(str(value))
        except (TypeError, ValueError):
            return None

    def _fetch_deals(self, date_from: datetime, date_to: datetime) -> list[dict[str, Any]]:
        def fetch():
            import MetaTrader5 as mt5
            return mt5.history_deals_get(date_from, date_to)

        try:
            raw = self.mt5_service.run_serialized(fetch, timeout=10.0, priority="bulk")
        except TypeError:
            raw = self.mt5_service.run_serialized(fetch, timeout=10.0)
        if raw is None:
            raise RuntimeError("MT5 history unavailable: history_deals_get returned None")
        return [self._deal_dict(deal) for deal in raw]

    def _fetch_position_deals(self, position_id: int) -> list[dict[str, Any]]:
        def fetch():
            import MetaTrader5 as mt5
            return mt5.history_deals_get(position=position_id)
        try:
            raw = self.mt5_service.run_serialized(fetch, timeout=10.0, priority="bulk")
        except TypeError:
            raw = self.mt5_service.run_serialized(fetch, timeout=10.0)
        if raw is None:
            raise RuntimeError(f"MT5 history unavailable for position {position_id}")
        return [self._deal_dict(deal) for deal in raw]

    # ------------------------------------------------------------------ public
    #: Columns the DataFrame always carries, so an empty window still answers
    #: ``"position_id" in frame.columns`` for the consumers below.
    DEAL_COLUMNS = (
        "ticket", "order", "position_id", "time", "type", "entry", "reason",
        "volume", "price", "profit", "commission", "swap", "fee", "symbol",
        "comment", "magic",
    )

    def get_deals(
        self,
        date_from: Optional[datetime] = None,
        date_to: Optional[datetime] = None,
        symbol: str = "*",
        ticket: Optional[int] = None,
    ) -> pd.DataFrame:
        """Deals as a DataFrame — the contract ``NotificationService`` consumes.

        ``NotificationService`` is handed a ``TradeHistoryService`` (the only
        MT5 owner is the worker, so it cannot use ``services.history_service``
        — that module imports MT5 at import time and would break the
        bridge-only API boundary). It expects ``get_deals()`` to return a
        DataFrame with ``ticket``/``position_id``/``comment``/``reason``/
        ``symbol``/``profit`` columns.

        The MT5 access itself goes through ``mt5_service.run_serialized``, so
        this never touches the terminal outside the worker's queue.
        """
        if date_to is None:
            date_to = datetime.now()
        if date_from is None:
            date_from = date_to - timedelta(days=30)

        deals = self._fetch_deals(date_from, date_to)
        if symbol and symbol != "*":
            deals = [deal for deal in deals if deal.get("symbol") == symbol]
        if ticket is not None:
            deals = [deal for deal in deals if deal.get("ticket") == ticket]

        if not deals:
            return pd.DataFrame(columns=list(self.DEAL_COLUMNS))
        return pd.DataFrame(deals)

    # ------------------------------------------------------------------ build
    def _build_trades(self, deals: list[dict[str, Any]], account: dict[str, Any], offset_hours: Optional[float] = None) -> list[dict[str, Any]]:
        offset = self.server_offset_hours() if offset_hours is None else float(offset_hours)
        identity = account_identity(account)
        groups: dict[str, list[dict[str, Any]]] = defaultdict(list)
        seen_tickets: set[str] = set()
        for deal in deals:
            position_id = deal.get("position_id")
            if position_id in (None, 0, "0", ""):
                continue
            ticket = str(deal.get("ticket") or "")
            if ticket and ticket in seen_tickets:
                continue
            if ticket:
                seen_tickets.add(ticket)
            groups[str(position_id)].append(deal)

        trades: list[dict[str, Any]] = []
        for position_id, items in groups.items():
            items.sort(key=lambda item: str(item.get("time") or ""))
            entries = [item for item in items if item.get("entry") in (0, 2)]
            exits = [item for item in items if item.get("entry") in (1, 2, 3)]
            if not entries or not exits:
                continue
            entry = entries[0]
            exit_deal = exits[-1]
            broker_symbol = str(entry.get("symbol") or exit_deal.get("symbol") or "UNKNOWN")
            gross = sum(self._number(item.get("profit")) for item in items)
            swap = sum(self._number(item.get("swap")) for item in items)
            commission = sum(self._number(item.get("commission")) for item in items)
            fee = sum(self._number(item.get("fee")) for item in items)
            net = gross + swap + commission + fee
            direction = "Buy" if entry.get("type") in (0, "0") else "Sell"
            entry_dt = self._parse(entry.get("time"))
            exit_dt = self._parse(exit_deal.get("time"))
            entry_ctx = time_context(entry_dt, offset)
            exit_ctx = time_context(exit_dt, offset)
            volume = sum(self._number(item.get("volume")) for item in entries)
            entry_price = self._number(entry.get("price"))
            exit_price = self._number(exit_deal.get("price"))
            price_move = (exit_price - entry_price) if direction == "Buy" else (entry_price - exit_price)
            trade_id = f"{identity['account_key']}:position:{position_id}"
            trades.append({
                "schema_version": self.SCHEMA_VERSION,
                "trade_id": trade_id,
                "position_id": int(position_id) if str(position_id).isdigit() else position_id,
                "account": identity,
                "broker_symbol": broker_symbol,
                "canonical_symbol": canonical_symbol(broker_symbol),
                "direction": direction,
                "entry_time": entry_ctx["time"],
                "entry_time_utc": entry_ctx["time_utc"],
                "entry_hour": entry_ctx["hour_server"],
                "entry_session": entry_ctx["session"],
                "entry_killzone": entry_ctx["killzone"],
                "exit_time": exit_ctx["time"],
                "exit_time_utc": exit_ctx["time_utc"],
                "exit_hour": exit_ctx["hour_server"],
                "exit_session": exit_ctx["session"],
                "weekday": entry_ctx["weekday"],
                "server_utc_offset_hours": offset,
                "duration_seconds": max(0.0, (exit_dt - entry_dt).total_seconds()) if entry_dt and exit_dt else None,
                "entry_price": entry_price,
                "exit_price": exit_price,
                "price_move": round(price_move, 8),
                "volume": volume,
                "gross_profit": gross,
                "swap": swap,
                "commission": commission,
                "fee": fee,
                "net_profit": net,
                "outcome": "WIN" if net > 0 else "LOSS" if net < 0 else "BREAKEVEN",
                "entry_reason": entry.get("reason"),
                "exit_reason": exit_deal.get("reason"),
                "comment": entry.get("comment") or exit_deal.get("comment"),
                "magic": entry.get("magic"),
                "deal_count": len(items),
                "partial_exits": max(0, len(exits) - 1),
                "source": strategy_source(entry, origin="mt5_history"),
                "historical": True,
                "updated_at": datetime.now().isoformat(timespec="seconds"),
            })
        return trades

    # ------------------------------------------------------------------ sync
    def sync(self, *, days: int = 3650) -> dict[str, Any]:
        """Synchronize a bounded history window and return health metadata."""
        started = datetime.now()
        account = self.mt5_service.get_account_info() or {}
        if not account or not account.get("login"):
            metadata = {
                "status": "error",
                "source": "mt5_history_deals",
                "account": account_identity(account),
                "error": "MT5 account unavailable: refusing to sync history without an account identity",
                "completed_at": datetime.now().isoformat(timespec="seconds"),
            }
            self.data_storage.save_history_sync_metadata(metadata)
            return metadata
        date_to = datetime.now() + timedelta(days=1)
        date_from = date_to - timedelta(days=max(1, min(int(days), 7300)) + 1)
        try:
            offset = self.server_offset_hours()
            deals = self._fetch_deals(date_from, date_to)
            opened = {d.get("position_id") for d in deals if d.get("entry") in (0, 2)}
            missing = {d.get("position_id") for d in deals if d.get("entry") in (1, 2, 3) and d.get("position_id") not in opened}
            by_ticket = {d.get("ticket"): d for d in deals}
            for position_id in sorted(p for p in missing if p):
                by_ticket.update({d["ticket"]: d for d in self._fetch_position_deals(int(position_id))})
            deals = list(by_ticket.values())
            trades = self._build_trades(deals, account, offset)
            self.data_storage.save_historical_trades(trades)
            times = sorted(t["exit_time"] for t in trades if t.get("exit_time"))
            metadata = {
                "status": "ok",
                "source": "mt5_history_deals",
                "schema_version": self.SCHEMA_VERSION,
                "account": account_identity(account),
                "server_utc_offset_hours": offset,
                "date_from": date_from.isoformat(timespec="seconds"),
                "date_to": date_to.isoformat(timespec="seconds"),
                "coverage": {"first_exit": times[0] if times else None, "last_exit": times[-1] if times else None},
                "deals_seen": len(deals),
                "trades_imported": len(trades),
                "completed_at": datetime.now().isoformat(timespec="seconds"),
                "duration_seconds": (datetime.now() - started).total_seconds(),
            }
            self.data_storage.save_history_sync_metadata(metadata)
            return metadata
        except Exception as exc:  # noqa: BLE001 - recorded as data-health, never crashes the worker
            logger.exception("Historical trade synchronization failed")
            metadata = {
                "status": "error",
                "source": "mt5_history_deals",
                "account": account_identity(account),
                "error": str(exc),
                "completed_at": datetime.now().isoformat(timespec="seconds"),
            }
            self.data_storage.save_history_sync_metadata(metadata)
            return metadata
