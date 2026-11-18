"""Persistent per-ticket trade journal.

The journal observes valid MT5 position snapshots, keeps an open trade record
safe across worker restarts, and atomically finalizes the record when a ticket
disappears.  It deliberately stores the mark-to-market path as well as the
final deals so the operator can review what happened, not only the outcome.
"""

from __future__ import annotations

from copy import deepcopy
from datetime import datetime, timedelta, timezone
import logging
import math
import threading
from typing import Any, Callable, Dict, Iterable, List, Optional

from services.data_storage import DataStorage
from services.instrument_identity import account_identity, canonical_symbol
from services.trade_enrichment import killzone_label, session_label
from services.trade_strategy_source import strategy_source

logger = logging.getLogger(__name__)

UTC = timezone.utc

#: Fallback broker clock offset when nothing better is available (matches
#: ``config.MT5_SERVER_UTC_OFFSET_HOURS`` and ``TradeHistoryService``).
DEFAULT_SERVER_UTC_OFFSET_HOURS = 2.0


class TradeJournalService:
    """Build and persist a rich diary entry for each MT5 position ticket."""

    SCHEMA_VERSION = 1
    MAX_TRADES = 2000
    # A 68MB journal (2000 trades x 1000 observations) froze the worker:
    # deepcopy+json.dump+fsync every 5s from two threads saturated the CPU
    # and stalled snapshots. Open trades keep a working window; closed ones
    # keep context + extremes (extrema are stored outside observations).
    MAX_OBSERVATIONS = 300
    CLOSED_OBSERVATIONS = 30
    OBSERVATION_INTERVAL_SECONDS = 30.0
    PROFIT_CHANGE_THRESHOLD = 0.01
    # Routine checkpoints (no open/close) are cheap metadata; the disk write
    # of the whole journal happens at most every 30s. Closures flush now.
    SAVE_INTERVAL_SECONDS = 30.0

    def __init__(
        self,
        data_storage: DataStorage,
        *,
        server_offset_hours: Optional[float] = None,
        host_utc_offset_hours: Optional[float] = None,
        offset_provider: Optional[Callable[[], Optional[float]]] = None,
    ):
        self.data_storage = data_storage
        # Clock resolution order for the broker offset:
        # ``offset_provider`` (live MT5 tick) -> ``server_offset_hours`` (explicit)
        # -> ``config.MT5_SERVER_UTC_OFFSET_HOURS`` -> DEFAULT.
        self._offset_provider = offset_provider
        self._static_server_offset = server_offset_hours
        # ``None`` means "read the host clock"; a number pins it for tests.
        self._static_host_offset = host_utc_offset_hours
        self._lock = threading.RLock()
        payload = data_storage.load_trade_journal()
        loaded = payload.get("trades", []) if isinstance(payload, dict) else []
        self._trades: List[Dict[str, Any]] = [
            deepcopy(item) for item in loaded if isinstance(item, dict) and item.get("trade_id")
        ]
        rekeyed = False
        for item in self._trades:
            identity = item.get("account_identity") or {}
            key = identity.get("account_key") if isinstance(identity, dict) else identity
            position_id = self._ticket(item.get("position_id")) or self._ticket(item.get("ticket"))
            if key and position_id and str(item["trade_id"]).startswith("position:"):
                item["legacy_trade_id"] = item["trade_id"]
                item["trade_id"] = f"{key}:position:{position_id}"
                rekeyed = True
        unique = {}
        for item in self._trades:
            key = str(item["trade_id"])
            previous = unique.get(key)
            if previous is not None:
                # Append order is the writer's lifecycle order. Retain the old
                # record as evidence, outside active counts and realized P/L.
                item.setdefault("superseded_records", []).append(previous)
                item["reconciliation_reason"] = "duplicate_identity_consolidated"
                rekeyed = True
            unique[key] = item
        self._trades = list(unique.values())
        self._by_trade_id = unique
        self._baselined: set[str] = set()
        self._last_save_at = 0.0
        self._dirty = rekeyed
        # Compact a legacy oversized journal once at startup (68MB files made
        # every checkpoint a multi-second stop-the-world dump).
        try:
            if self._prune():
                self._dirty = True
        except Exception:
            pass

    @staticmethod
    def _float(value: Any, default: float = 0.0) -> float:
        try:
            number = float(value)
            return number if math.isfinite(number) else default
        except (TypeError, ValueError):
            return default

    @staticmethod
    def _time(value: Any, fallback: Optional[datetime] = None) -> datetime:
        if isinstance(value, datetime):
            return value.replace(tzinfo=None)
        if value is not None:
            try:
                return datetime.fromisoformat(str(value).replace("Z", "+00:00")).replace(tzinfo=None)
            except (TypeError, ValueError):
                pass
        return fallback or datetime.now()

    @classmethod
    def _iso(cls, value: Any, fallback: Optional[datetime] = None) -> str:
        return cls._time(value, fallback).isoformat(timespec="seconds")

    @classmethod
    def _state(cls, profit: Any) -> str:
        value = cls._float(profit)
        if value > 0:
            return "profit"
        if value < 0:
            return "loss"
        return "flat"

    @staticmethod
    def _ticket(value: Any) -> Optional[int]:
        try:
            ticket = int(value)
            return ticket if ticket > 0 else None
        except (TypeError, ValueError):
            return None

    @classmethod
    def _position_ticket(cls, position: Dict[str, Any]) -> Optional[int]:
        return cls._ticket(position.get("ticket", position.get("position_id")))

    @classmethod
    def _floating_profit(cls, position: Dict[str, Any]) -> float:
        return cls._float(position.get("profit")) + cls._float(position.get("swap"))

    @classmethod
    def position_trade_id(cls, account: Dict[str, Any], position: Dict[str, Any]) -> str:
        position_id = cls._ticket(position.get("position_id")) or cls._position_ticket(position)
        return f"{account_identity(account)['account_key']}:position:{position_id}"

    # ------------------------------------------------------------------ clock
    # MT5 hands the journal four renderings of the same instant:
    #
    # * a raw epoch (``pos.time`` / ``deal.time``, surfaced here as
    #   ``time_epoch``): the broker *server* wall clock written as if it were UTC;
    # * ``MT5Service.get_positions`` -> ``datetime.fromtimestamp(pos.time)``:
    #   that epoch read back through the *host* clock, so the value is the server
    #   wall clock shifted by the machine's own UTC offset;
    # * ``TradeHistoryService._deal_dict`` -> ``server_time_from_epoch``: the
    #   server wall clock with no host shift;
    # * ``datetime.now()``: the host wall clock, which is what ``observed_at``
    #   carries.
    #
    # The journal stores the **server clock** in ``*.time`` (what the operator
    # reads in the terminal) and the true instant in ``*.time_utc``. Durations
    # come from the UTC pair only, never from two different clocks.
    def server_offset_hours(self) -> float:
        """Broker clock offset from UTC: provider -> explicit -> config -> 2h."""
        if self._offset_provider is not None:
            try:
                live = self._offset_provider()
            except Exception:  # noqa: BLE001 - offset discovery is best effort
                logger.debug("server offset provider failed", exc_info=True)
                live = None
            if live is not None:
                return float(live)
        if self._static_server_offset is not None:
            return float(self._static_server_offset)
        try:
            from config import MT5_SERVER_UTC_OFFSET_HOURS

            return float(MT5_SERVER_UTC_OFFSET_HOURS)
        except Exception:  # noqa: BLE001 - configuration is optional here
            return DEFAULT_SERVER_UTC_OFFSET_HOURS

    def host_offset_hours(self) -> float:
        """This machine's wall-clock offset from UTC (pinned in tests)."""
        if self._static_host_offset is not None:
            return float(self._static_host_offset)
        offset = datetime.now().astimezone().utcoffset()
        return offset.total_seconds() / 3600 if offset is not None else 0.0

    @staticmethod
    def _server_from_epoch(epoch: Any) -> Optional[datetime]:
        """Raw MT5 epoch (server wall clock written as UTC) -> server clock."""
        try:
            value = float(epoch)
        except (TypeError, ValueError):
            return None
        if value <= 0:
            return None
        return datetime.fromtimestamp(value, tz=UTC).replace(tzinfo=None)

    @staticmethod
    def _as_datetime(value: Any) -> Optional[datetime]:
        """Parse ``datetime`` / ISO string / epoch without assuming a clock."""
        if isinstance(value, datetime):
            return value
        if value is None or value == "":
            return None
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            return TradeJournalService._server_from_epoch(value)
        try:
            return datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        except (TypeError, ValueError):
            return None

    def _local_to_utc(self, value: Any) -> Optional[datetime]:
        """Host wall clock (``datetime.now``/``fromtimestamp``) -> naive UTC."""
        moment = self._as_datetime(value)
        if moment is None:
            return None
        if moment.tzinfo is not None:
            return moment.astimezone(UTC).replace(tzinfo=None)
        return (moment - timedelta(hours=self.host_offset_hours())).replace(tzinfo=None)

    def _server_to_utc(self, server_dt: Optional[datetime]) -> Optional[datetime]:
        """Naive server clock -> naive UTC."""
        if server_dt is None:
            return None
        return (server_dt - timedelta(hours=self.server_offset_hours())).replace(tzinfo=None)

    @staticmethod
    def _utc_iso(utc_dt: Optional[datetime]) -> Optional[str]:
        """Naive UTC -> ISO string carrying an explicit ``+00:00``.

        The ``trades`` store already renders ``*_time_utc`` this way; the
        journal keeps the same shape so the two stores can be compared as
        strings without guessing which one is offset-aware.
        """
        if utc_dt is None:
            return None
        if utc_dt.tzinfo is None:
            utc_dt = utc_dt.replace(tzinfo=UTC)
        return utc_dt.astimezone(UTC).isoformat(timespec="seconds")

    def _utc_to_server(self, utc_dt: Optional[datetime]) -> Optional[datetime]:
        """Naive UTC -> naive server clock."""
        if utc_dt is None:
            return None
        return (utc_dt + timedelta(hours=self.server_offset_hours())).replace(tzinfo=None)

    def _local_to_server(self, value: Any) -> Optional[datetime]:
        """Host wall clock (``datetime.now()``) -> naive server clock."""
        return self._utc_to_server(self._local_to_utc(value))

    def _rendered_to_server(self, value: Any) -> Optional[datetime]:
        """``datetime.fromtimestamp(pos.time)`` output -> naive server clock.

        ``pos.time`` is the server wall clock written as a UTC epoch, so
        ``fromtimestamp`` already returned ``server clock + host offset``.
        Undoing the host shift alone recovers the terminal reading — the broker
        offset is *not* involved, which is why this differs from
        :meth:`_local_to_server`.
        """
        moment = self._as_datetime(value)
        if moment is None:
            return None
        if moment.tzinfo is not None:
            moment = moment.replace(tzinfo=None)
        return (moment - timedelta(hours=self.host_offset_hours())).replace(tzinfo=None)

    def _entry_clock(self, position: Dict[str, Any], at: datetime) -> tuple[datetime, str]:
        """Server-clock entry instant plus how it was resolved.

        The raw epoch wins. Without it, ``time`` came from
        ``datetime.fromtimestamp``, so undoing the host shift recovers the
        server clock exactly. Last resort is the observation itself.
        """
        # ``observe`` keeps ``at`` on the host clock, so a missing stamp has to
        # go through the host shift before it can be read as the server clock.
        server = self._server_from_epoch(position.get("time_epoch"))
        if server is not None:
            return server, "epoch"
        rendered = self._rendered_to_server(position.get("time"))
        if rendered is not None:
            return rendered, "rendered"
        fallback = self._local_to_server(at)
        return (fallback if fallback is not None else at), "observation"

    def _deal_clock(self, deal: Optional[Dict[str, Any]], at: datetime) -> tuple[datetime, str]:
        """Server-clock exit instant plus how it was resolved.

        Deal epochs are raw MT5 epochs; a rendered deal string is *already* on
        the server clock because ``_deal_dict`` never applies the host shift.
        """
        if isinstance(deal, dict):
            server = self._server_from_epoch(deal.get("time_epoch"))
            if server is not None:
                return server, "deals"
            moment = self._as_datetime(deal.get("time"))
            if moment is not None:
                if moment.tzinfo is not None:
                    moment = moment.astimezone(UTC).replace(tzinfo=None)
                return moment, "deals"
        fallback = self._local_to_server(at)
        return (fallback if fallback is not None else at), "observation"

    def _new_record(self, position: Dict[str, Any], account: Dict[str, Any], observed_at: datetime) -> Dict[str, Any]:
        """Build the diary entry for a newly seen position.

        ``observed_at`` is the host wall clock. The entry instant comes from
        the raw MT5 epoch when present,
        otherwise from the host rendering with the host shift undone.
        """
        ticket = self._position_ticket(position)
        if ticket is None:
            raise ValueError("A journal entry requires a positive MT5 position ticket")
        floating = self._floating_profit(position)
        offset = self.server_offset_hours()
        entry_server, entry_source = self._entry_clock(position, observed_at)
        entry_utc = self._server_to_utc(entry_server)
        entry_price = self._float(position.get("price_open"))
        direction = str(position.get("type") or position.get("direction") or "Unknown")
        return {
            "schema_version": self.SCHEMA_VERSION,
            "trade_id": self.position_trade_id(account, position),
            "position_id": self._ticket(position.get("position_id")) or ticket,
            "ticket": ticket,
            "status": "open",
            "symbol": str(position.get("symbol") or "UNKNOWN"),
            "broker_symbol": str(position.get("symbol") or "UNKNOWN"),
            "canonical_symbol": canonical_symbol(position.get("symbol")),
            "direction": direction,
            "entry_session": session_label(entry_server),
            "entry_killzone": killzone_label(entry_server),
            "source": strategy_source(position),
            "entry": {
                "time": entry_server.isoformat(timespec="seconds"),
                "time_utc": self._utc_iso(entry_utc),
                "time_source": entry_source,
                "server_utc_offset_hours": offset,
                "price": entry_price,
                "volume": self._float(position.get("volume")),
                "stop_loss": position.get("sl", position.get("stop_loss")),
                "take_profit": position.get("tp", position.get("take_profit")),
                "reason": position.get("reason"),
            },
            "entry_time_utc": self._utc_iso(entry_utc),
            "exit": None,
            "account_identity": account_identity(account),
            "account": {
                "entry_balance": account.get("balance"),
                "entry_equity": account.get("equity"),
                "entry_free_margin": account.get("free_margin"),
                "exit_balance": None,
                "exit_equity": None,
            },
            "result": {
                "outcome": "OPEN",
                "gross_profit": None,
                "swap": None,
                "commission": None,
                "fee": None,
                "net_profit": None,
                "data_source": "mark_to_market",
            },
            "extremes": {
                "max_floating_profit": floating,
                "max_floating_profit_at": observed_at.isoformat(timespec="seconds"),
                "min_floating_profit": floating,
                "min_floating_profit_at": observed_at.isoformat(timespec="seconds"),
                "max_price": self._float(position.get("price_current"), entry_price),
                "min_price": self._float(position.get("price_current"), entry_price),
            },
            "time_in_state": {
                "profit_seconds": 0.0,
                "loss_seconds": 0.0,
                "flat_seconds": 0.0,
                "observed_seconds": 0.0,
                "profit_percentage": 0.0,
                "loss_percentage": 0.0,
                "flat_percentage": 0.0,
                "last_profit_at": observed_at.isoformat(timespec="seconds") if floating > 0 else None,
                "last_loss_at": observed_at.isoformat(timespec="seconds") if floating < 0 else None,
                "last_state": self._state(floating),
                "last_observation_at": observed_at.isoformat(timespec="seconds"),
            },
            "observations": [],
            "events": [{
                "type": "opened",
                "at": observed_at.isoformat(timespec="seconds"),
                "price": entry_price,
                "volume": self._float(position.get("volume")),
            }],
            "analysis": {},
            "created_at": observed_at.isoformat(timespec="seconds"),
            "updated_at": observed_at.isoformat(timespec="seconds"),
        }

    @staticmethod
    def _deal_native(deal: Dict[str, Any]) -> Optional[datetime]:
        """Ordering key for a deal: the raw epoch wins over the string."""
        server = TradeJournalService._server_from_epoch(deal.get("time_epoch"))
        if server is not None:
            return server
        moment = TradeJournalService._as_datetime(deal.get("time"))
        return moment.replace(tzinfo=None) if moment is not None and moment.tzinfo is not None else moment

    @classmethod
    def _deal_sort_key(cls, deal: Dict[str, Any]) -> str:
        moment = cls._deal_native(deal)
        return moment.isoformat() if moment is not None else ""

    @classmethod
    def _deal_server_iso(cls, deal: Dict[str, Any]) -> Optional[str]:
        """Deal instant rendered on the server clock (``time`` is one already)."""
        moment = cls._deal_native(deal)
        return moment.isoformat(timespec="seconds") if moment is not None else None

    def _deal_summary(self, deals: Iterable[Dict[str, Any]]) -> Dict[str, Any]:
        items = [item for item in deals if isinstance(item, dict)]
        if not any(item.get("entry") in (1, 2, 3) for item in items):
            return {}
        ordered = sorted(items, key=self._deal_sort_key)
        safe_items = []
        for item in items:
            safe = dict(item)
            # ``time_epoch`` is the raw MT5 stamp; the sanitized ``time`` string
            # is what every reader consumes, so drop the raw one.
            safe.pop("time_epoch", None)
            if safe.get("time") is not None:
                safe["time"] = self._deal_server_iso(safe)
            safe_items.append(safe)
        first = ordered[0]
        last = ordered[-1]
        gross = sum(self._float(item.get("profit")) for item in items)
        swap = sum(self._float(item.get("swap")) for item in items)
        commission = sum(self._float(item.get("commission")) for item in items)
        fee = sum(self._float(item.get("fee")) for item in items)
        return {
            "time": self._deal_server_iso(last),
            "price": self._float(last.get("price")),
            "volume": sum(self._float(item.get("volume")) for item in items if item.get("entry") == 1),
            "ticket": last.get("ticket"),
            "order": last.get("order"),
            "reason": last.get("reason"),
            "comment": last.get("comment"),
            "deal_count": len(items),
            "gross_profit": gross,
            "swap": swap,
            "commission": commission,
            "fee": fee,
            "net_profit": gross + swap + commission + fee,
            "first_deal_time": self._deal_server_iso(first),
            "deals": safe_items,
        }

    @classmethod
    def _recalculate_percentages(cls, stats: Dict[str, Any]) -> None:
        observed = sum(cls._float(stats.get(key)) for key in ("profit_seconds", "loss_seconds", "flat_seconds"))
        stats["observed_seconds"] = observed
        for state in ("profit", "loss", "flat"):
            stats[f"{state}_percentage"] = (
                cls._float(stats.get(f"{state}_seconds")) / observed * 100 if observed else 0.0
            )

    @classmethod
    def _add_observation(cls, record: Dict[str, Any], position: Dict[str, Any], account: Dict[str, Any], at: datetime, force: bool = False) -> None:
        floating = cls._floating_profit(position)
        price = cls._float(position.get("price_current"), cls._float(position.get("price_open")))
        stats = record["time_in_state"]
        state = cls._state(floating)
        last_at = cls._time(stats.get("last_observation_at"), at)
        previous_state = stats.get("last_state")
        if previous_state in {"profit", "loss", "flat"}:
            elapsed = max(0.0, (at - last_at).total_seconds())
            stats[f"{previous_state}_seconds"] = cls._float(stats.get(f"{previous_state}_seconds")) + elapsed
        stats["last_state"] = state
        stats["last_observation_at"] = at.isoformat(timespec="seconds")
        if state == "profit":
            stats["last_profit_at"] = at.isoformat(timespec="seconds")
        elif state == "loss":
            stats["last_loss_at"] = at.isoformat(timespec="seconds")
        cls._recalculate_percentages(stats)

        extremes = record["extremes"]
        if floating >= cls._float(extremes.get("max_floating_profit"), floating):
            extremes["max_floating_profit"] = floating
            extremes["max_floating_profit_at"] = at.isoformat(timespec="seconds")
        if floating <= cls._float(extremes.get("min_floating_profit"), floating):
            extremes["min_floating_profit"] = floating
            extremes["min_floating_profit_at"] = at.isoformat(timespec="seconds")
        extremes["max_price"] = max(cls._float(extremes.get("max_price"), price), price)
        extremes["min_price"] = min(cls._float(extremes.get("min_price"), price), price)

        observations = record["observations"]
        last_observation = observations[-1] if observations else None
        should_append = force or last_observation is None
        if last_observation and not should_append:
            elapsed = (at - cls._time(last_observation.get("at"), at)).total_seconds()
            should_append = (
                elapsed >= cls.OBSERVATION_INTERVAL_SECONDS
                or abs(floating - cls._float(last_observation.get("floating_profit"))) >= cls.PROFIT_CHANGE_THRESHOLD
                or abs(price - cls._float(last_observation.get("price"))) > 0
                or cls._float(position.get("volume")) != cls._float(last_observation.get("volume"))
            )
        if should_append:
            observations.append({
                "at": at.isoformat(timespec="seconds"),
                "price": price,
                "volume": cls._float(position.get("volume")),
                "floating_profit": floating,
                "profit": cls._float(position.get("profit")),
                "swap": cls._float(position.get("swap")),
                "equity": account.get("equity"),
                "balance": account.get("balance"),
            })
            if len(observations) > cls.MAX_OBSERVATIONS:
                del observations[:-cls.MAX_OBSERVATIONS]
        record["account"]["last_balance"] = account.get("balance")
        record["account"]["last_equity"] = account.get("equity")
        record["account"]["last_free_margin"] = account.get("free_margin")
        record["current"] = {
            "at": at.isoformat(timespec="seconds"),
            "price": price,
            "volume": cls._float(position.get("volume")),
            "floating_profit": floating,
        }
        record["updated_at"] = at.isoformat(timespec="seconds")

    def _close_clock(self, deals: Iterable[Dict[str, Any]], at: datetime) -> tuple[datetime, str]:
        """Latest deal instant on the server clock, or the observation."""
        latest: Optional[datetime] = None
        source = "observation"
        for deal in deals:
            if not isinstance(deal, dict) or deal.get("entry") not in (1, 2, 3):
                continue
            moment, moment_source = self._deal_clock(deal, at)
            if latest is None or moment > latest:
                latest, source = moment, moment_source
        if latest is None:
            fallback = self._local_to_server(at)
            return (fallback if fallback is not None else at), "observation"
        return latest, source

    def _finalize(self, record: Dict[str, Any], account: Dict[str, Any], at: datetime, close_data: Optional[Dict[str, Any]]) -> None:
        stats = record["time_in_state"]
        last_at = self._time(stats.get("last_observation_at"), at)
        previous_state = stats.get("last_state")
        if previous_state in {"profit", "loss", "flat"}:
            elapsed = max(0.0, (at - last_at).total_seconds())
            stats[f"{previous_state}_seconds"] = self._float(stats.get(f"{previous_state}_seconds")) + elapsed
        self._recalculate_percentages(stats)

        close = close_data or {}
        deals = close.get("deals") if isinstance(close.get("deals"), list) else []
        summary = self._deal_summary(deals)
        final_profit = summary.get("net_profit")
        if final_profit is None:
            final_profit = self._float(record.get("current", {}).get("floating_profit"))

        offset = self.server_offset_hours()
        close_server, close_source = self._close_clock(deals, at)
        close_utc = self._server_to_utc(close_server)
        entry_server = self._time(record.get("entry", {}).get("time"), at)
        entry_utc = self._as_datetime(record.get("entry", {}).get("time_utc"))
        if entry_utc is None:
            if not record.get("entry", {}).get("time_source"):
                entry_server -= timedelta(hours=self.host_offset_hours())
                record["entry"]["time"] = entry_server.isoformat(timespec="seconds")
                record["entry"]["time_source"] = "legacy_host_normalized"
            entry_utc = self._server_to_utc(entry_server)
            record["entry"]["time_utc"] = self._utc_iso(entry_utc)
        if entry_utc is not None and entry_utc.tzinfo is not None:
            entry_utc = entry_utc.astimezone(UTC).replace(tzinfo=None)
        if entry_utc is not None and close_utc is not None:
            duration = max(0.0, (close_utc - entry_utc).total_seconds())
        else:
            duration = max(0.0, (close_server - entry_server).total_seconds())

        record["exit"] = {
            "time": close_server.isoformat(timespec="seconds"),
            "time_utc": self._utc_iso(close_utc),
            "time_source": close_source,
            "server_utc_offset_hours": offset,
            "price": summary.get("price", record.get("current", {}).get("price")),
            "volume": summary.get("volume", record.get("current", {}).get("volume")),
            "reason": summary.get("reason"),
            "order": summary.get("order"),
            "ticket": summary.get("ticket"),
            "comment": summary.get("comment"),
            "deal_count": summary.get("deal_count", 0),
        }
        record["account"]["exit_balance"] = account.get("balance")
        record["account"]["exit_equity"] = account.get("equity")
        result = record["result"]
        result.update({
            "outcome": "WIN" if final_profit > 0 else "LOSS" if final_profit < 0 else "BREAKEVEN",
            "gross_profit": summary.get("gross_profit"),
            "swap": summary.get("swap"),
            "commission": summary.get("commission"),
            "fee": summary.get("fee"),
            "net_profit": final_profit,
            "data_source": "mt5_deals" if summary else "position_snapshot",
        })
        record["status"] = "closed"
        record["exit_session"] = session_label(close_server)
        record["exit_killzone"] = killzone_label(close_server)
        record["outcome"] = result["outcome"]
        record["net_profit"] = final_profit
        record["exit_time"] = close_server.isoformat(timespec="seconds")
        record["exit_time_utc"] = self._utc_iso(close_utc)
        record["entry_time"] = record["entry"].get("time")
        record["entry_time_utc"] = self._utc_iso(entry_utc)
        record["duration_seconds"] = duration
        record["duration_source"] = "deals" if close_source == "deals" else "estimated"
        record["events"].append({
            "type": "closed",
            "at": close_server.isoformat(timespec="seconds"),
            "outcome": result["outcome"],
            "net_profit": final_profit,
            "data_source": result["data_source"],
        })
        record["analysis"] = {
            "holding_time_seconds": record["duration_seconds"],
            "max_favorable_excursion": max(0.0, self._float(record["extremes"].get("max_floating_profit"))),
            "max_adverse_excursion": min(0.0, self._float(record["extremes"].get("min_floating_profit"))),
            "peak_profit_at": record["extremes"].get("max_floating_profit_at"),
            "deepest_loss_at": record["extremes"].get("min_floating_profit_at"),
            "entry_to_exit_price_change": self._float(record["exit"].get("price")) - self._float(record["entry"].get("price")),
            "close_data_warning": None if summary else "MT5 não retornou os deals; resultado baseado no último snapshot da posição.",
        }
        if summary:
            record["exit"]["deals"] = summary["deals"]
        record["updated_at"] = at.isoformat(timespec="seconds")

    def open_trade_ids(self, account: Optional[Dict[str, Any]] = None) -> set[str]:
        with self._lock:
            return {
                str(record["trade_id"])
                for record in self._trades
                if record.get("status") == "open"
                and (account is None or str(record["trade_id"]).startswith(account_identity(account)["account_key"] + ":position:"))
            }

    def entry_times_for(self, trade_ids: Iterable[str]) -> List[datetime]:
        wanted = {str(item) for item in trade_ids}
        with self._lock:
            return [
                self._time(record.get("entry", {}).get("time"))
                for record in self._trades
                if str(record.get("trade_id")) in wanted
            ]

    def position_ids_for(self, trade_ids: Iterable[str]) -> Dict[str, int]:
        """Map lifecycle ticket ids to MT5 position identifiers for deal joins."""
        wanted = {str(item) for item in trade_ids}
        with self._lock:
            return {
                str(record.get("trade_id")): int(record.get("position_id"))
                for record in self._trades
                if str(record.get("trade_id")) in wanted and self._ticket(record.get("position_id")) is not None
            }

    def observe(
        self,
        account: Optional[Dict[str, Any]],
        positions: Optional[Iterable[Dict[str, Any]]],
        *,
        observed_at: Optional[datetime] = None,
        close_deals: Optional[Dict[Any, Dict[str, Any]]] = None,
        snapshot_valid: bool = True,
    ) -> Dict[str, Any]:
        """Observe one valid position snapshot and finalize disappeared tickets."""
        if not snapshot_valid or positions is None:
            return {"opened": [], "updated": [], "closed": [], "ignored": True}
        account = account or {}
        at = observed_at or datetime.now()
        close_deals = close_deals or {}
        normalized = {}
        for position in positions:
            if isinstance(position, dict):
                ticket = self._position_ticket(position)
                if ticket is not None:
                    normalized[ticket] = position

        opened: List[str] = []
        updated: List[str] = []
        closed: List[str] = []
        with self._lock:
            open_records = {
                str(record.get("trade_id")): record
                for record in self._trades
                if record.get("status") == "open"
                and str(record.get("trade_id")).startswith(account_identity(account)["account_key"] + ":position:")
            }
            for ticket, position in normalized.items():
                trade_id = self.position_trade_id(account, position)
                record = self._by_trade_id.get(trade_id)
                if record is None or record.get("status") != "open":
                    previous = record
                    record = self._new_record(position, account, at)
                    if previous is None:
                        self._trades.append(record)
                    else:
                        record["superseded_records"] = [previous]
                        record["reconciliation_reason"] = "position_reobserved"
                        self._trades[self._trades.index(previous)] = record
                    self._by_trade_id[trade_id] = record
                    self._baselined.add(trade_id)
                    opened.append(trade_id)
                else:
                    restart_baseline = trade_id not in self._baselined
                    if restart_baseline:
                        # After a worker restart, do not count the downtime as
                        # time in profit/loss. Start a fresh interval now.
                        self._baselined.add(trade_id)
                        stats = record["time_in_state"]
                        stats["last_observation_at"] = at.isoformat(timespec="seconds")
                        stats["last_state"] = self._state(self._floating_profit(position))
                    _ = open_records.pop(trade_id, None)
                    updated.append(trade_id)
                self._add_observation(record, position, account, at, force=trade_id in opened)
                self._dirty = True

            for trade_id, record in list(open_records.items()):
                # Only a live process baseline may close an entry with elapsed
                # time. After restart the final state is still recorded, but the
                # downtime remains intentionally unclassified.
                close_key = record.get("position_id")
                close_data = close_deals.get(close_key) or close_deals.get(str(close_key)) or close_deals.get(record.get("ticket")) or close_deals.get(str(record.get("ticket")))
                if trade_id in self._baselined:
                    self._finalize(record, account, at, close_data)
                else:
                    # A persisted open position vanished before this process
                    # observed it; finalize without adding the restart gap.
                    record["time_in_state"]["last_observation_at"] = at.isoformat(timespec="seconds")
                    self._finalize(record, account, at, close_data)
                closed.append(trade_id)
                self._baselined.discard(trade_id)
                self._dirty = True

            if len(self._trades) > self.MAX_TRADES:
                self._trades = self._trades[-self.MAX_TRADES:]
                self._by_trade_id = {str(item["trade_id"]): item for item in self._trades}

        # Active entries are checkpointed; closure is always flushed immediately.
        self._save(force=bool(closed))
        return {"opened": opened, "updated": updated, "closed": closed, "ignored": False}

    def _prune(self) -> bool:
        """Trim observation windows in place. Returns True when trimmed."""
        trimmed = False
        for item in self._trades:
            if not isinstance(item, dict):
                continue
            observations = item.get("observations")
            if not isinstance(observations, list):
                continue
            cap = self.MAX_OBSERVATIONS if item.get("status") == "open" else self.CLOSED_OBSERVATIONS
            if len(observations) > cap:
                del observations[:-cap]
                trimmed = True
        return trimmed

    def _save(self, force: bool = False) -> None:
        import time
        # Snapshot the payload under the lock, then do the seconds-long
        # deepcopy+dump+fsync WITHOUT holding it, so the poll thread is never
        # stuck behind the notification thread's checkpoint (or vice versa).
        with self._lock:
            if not self._dirty:
                return
            if not force and time.time() - self._last_save_at < self.SAVE_INTERVAL_SECONDS:
                return
            self._prune()
            payload = {
                "schema_version": self.SCHEMA_VERSION,
                "updated_at": datetime.now().isoformat(timespec="seconds"),
                "trades": deepcopy(self._trades),
            }
            self._last_save_at = time.time()
            self._dirty = False
        try:
            self.data_storage.save_trade_journal(payload)
        except Exception:
            with self._lock:
                self._dirty = True
            raise

    def flush(self) -> None:
        """Force a final checkpoint during orderly worker shutdown."""
        self._save(force=True)

    @staticmethod
    def _summary(record: Dict[str, Any]) -> Dict[str, Any]:
        stats = record.get("time_in_state", {})
        result = record.get("result", {})
        return {
            "trade_id": record.get("trade_id"),
            "ticket": record.get("ticket"),
            "symbol": record.get("symbol"),
            "broker_symbol": record.get("broker_symbol", record.get("symbol")),
            "canonical_symbol": record.get("canonical_symbol", record.get("symbol")),
            "account": record.get("account_identity", {}),
            "direction": record.get("direction"),
            "status": record.get("status"),
            "entry_time": record.get("entry", {}).get("time"),
            "exit_time": record.get("exit", {}).get("time") if record.get("exit") else None,
            "duration_seconds": record.get("duration_seconds") or stats.get("observed_seconds", 0.0),
            "volume": record.get("entry", {}).get("volume"),
            "net_profit": result.get("net_profit"),
            "outcome": result.get("outcome", "OPEN"),
            "max_floating_profit": record.get("extremes", {}).get("max_floating_profit"),
            "min_floating_profit": record.get("extremes", {}).get("min_floating_profit"),
            "profit_percentage": stats.get("profit_percentage", 0.0),
            "loss_percentage": stats.get("loss_percentage", 0.0),
            "last_profit_at": stats.get("last_profit_at"),
            "last_loss_at": stats.get("last_loss_at"),
            "close_data_source": result.get("data_source"),
        }

    def list_trades(self, limit: int = 50, status: Optional[str] = None, symbol: Optional[str] = None) -> List[Dict[str, Any]]:
        with self._lock:
            items = list(self._trades)
        if status and status.lower() != "all":
            items = [item for item in items if item.get("status") == status.lower()]
        if symbol:
            items = [item for item in items if str(item.get("symbol", "")).upper() == symbol.upper()]
        items.sort(key=lambda item: (item.get("exit") or {}).get("time") or item.get("updated_at") or item.get("created_at") or "", reverse=True)
        return [deepcopy(item) for item in items[:max(1, min(int(limit), 200))]]

    def summaries(self, limit: int = 20) -> List[Dict[str, Any]]:
        return [self._summary(item) for item in self.list_trades(limit=limit)]

    def get_trade(self, trade_id: str) -> Optional[Dict[str, Any]]:
        with self._lock:
            record = self._by_trade_id.get(str(trade_id))
            if record is None and str(trade_id).startswith("position:"):
                ticket = self._ticket(str(trade_id).split(":")[-1])
                matches = [item for item in self._trades if ticket and self._ticket(item.get("ticket")) == ticket]
                record = matches[0] if len(matches) == 1 else None
            return deepcopy(record) if record else None

    def statistics(self) -> Dict[str, Any]:
        with self._lock:
            closed = [item for item in self._trades if item.get("status") == "closed"]
        profits = [self._float(item.get("result", {}).get("net_profit")) for item in closed]
        wins = [value for value in profits if value > 0]
        losses = [value for value in profits if value < 0]
        return {
            "total_records": len(self._trades),
            "open_trades": len(self._trades) - len(closed),
            "closed_trades": len(closed),
            "winning_trades": len(wins),
            "losing_trades": len(losses),
            "breakeven_trades": len(profits) - len(wins) - len(losses),
            "win_rate": len(wins) / len(closed) * 100 if closed else 0.0,
            "net_profit": sum(profits),
            "average_profit": sum(profits) / len(closed) if closed else 0.0,
            "best_trade": max(profits) if profits else None,
            "worst_trade": min(profits) if profits else None,
        }
