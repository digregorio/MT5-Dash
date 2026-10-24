"""Operation cycle tracker: the single owner of "Métricas e extremos da sessão".

An operation (cycle) is the period in which the account continuously holds at
least one position. It is identified by the MT5 position tickets that belong
to it, and that membership is persisted. Whether the positions open now are
the same operation or a new one is decided from that durable record, never
from an in-memory flat/open flag. The flag is what the previous detectors
used: a worker restart (or a missed poll) between "flat" and "open" re-seeded
it with the new positions, so they were adopted as the old operation and the
old extremes stayed on screen.

Rules, applied to every valid account + positions reading, where ``O`` is the
set of tickets open now and ``K`` the tickets that belong to the cycle:

* ``O`` empty: the operation ended. The cycle is closed and its extremes stay
  frozen for review until the next operation opens.
* ``O`` and ``K`` share a ticket: same operation, and new tickets join ``K``.
  A cycle marked closed is reopened, because MT5 never reopens a closed
  ticket, so the flat reading was spurious.
* ``O`` not empty and disjoint from ``K``: every position of the previous
  operation is gone and the open ones are new (flat -> open, also when the
  flat moment happened while the worker was down). A new cycle starts and the
  four extremes restart from this reading.
* A different account always starts a new cycle.

Membership and status changes are written to ``data/operation_cycle.json``
immediately and retried on the next reading if the write fails. Extreme
updates are throttled. If the file cannot be read at start-up, the tracker
makes no decision until it can, instead of guessing.
"""
from __future__ import annotations

import copy
import logging
import math
import threading
import time
import uuid
from datetime import datetime
from typing import Any, Callable, Iterable, Optional

logger = logging.getLogger(__name__)

SCHEMA_VERSION = 2

STATUS_NONE = "none"      # no operation observed yet
STATUS_OPEN = "open"      # the cycle's positions are open
STATUS_CLOSED = "closed"  # the cycle ended; extremes frozen for review

KIND_NEW_OPERATION = "new_operation"
KIND_FIRST_OBSERVATION = "first_observation"
KIND_ACCOUNT_CHANGED = "account_changed"
KIND_MANUAL_RESET = "manual_reset"
KIND_MIGRATED = "migrated"

REASON_CLOSED = "operação encerrada (todas as posições fechadas)"

# (extreme, account field, keep the larger value?)
_EXTREMES = (
    ("max_profit", "profit", True),
    ("min_profit", "profit", False),
    ("max_equity", "equity", True),
    ("min_equity", "equity", False),
)


def _number(value: Any) -> Optional[float]:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def _empty_extremes() -> dict[str, Any]:
    extremes: dict[str, Any] = {}
    for name, _field, _larger in _EXTREMES:
        extremes[name] = None
        extremes[f"{name}_at"] = None
    return extremes


def _position_records(positions: Any) -> Optional[list]:
    """Records of a positions snapshot (DataFrame or list); None if unreadable."""
    if positions is None:
        return None
    if isinstance(positions, (list, tuple)):
        return list(positions)
    if getattr(positions, "empty", False):
        return []
    to_dict = getattr(positions, "to_dict", None)
    if not callable(to_dict):
        return None
    try:
        return list(to_dict(orient="records"))
    except Exception:  # noqa: BLE001 - an unreadable snapshot is skipped, never guessed
        return None


def _identify(records: list) -> Optional[tuple[set[int], list[str]]]:
    """Tickets and symbols of the open positions; None if any position lacks a ticket."""
    tickets: set[int] = set()
    symbols: set[str] = set()
    for record in records:
        if not isinstance(record, dict):
            return None
        try:
            ticket = int(record.get("ticket"))
        except (TypeError, ValueError, OverflowError):
            return None
        if ticket <= 0:
            return None
        tickets.add(ticket)
        symbol = str(record.get("symbol") or "").strip().upper()
        if symbol:
            symbols.add(symbol)
    return tickets, sorted(symbols)


def _clean_tickets(values: Any) -> list[int]:
    cleaned: list[int] = []
    seen: set[int] = set()
    for value in values if isinstance(values, (list, tuple, set)) else []:
        try:
            ticket = int(value)
        except (TypeError, ValueError, OverflowError):
            continue
        if ticket > 0 and ticket not in seen:
            seen.add(ticket)
            cleaned.append(ticket)
    return cleaned


def _account_key(account: dict) -> Optional[str]:
    key = account.get("account_key")
    if key:
        return str(key)
    login = account.get("login")
    if login in (None, "", 0):
        return None
    return f"{login}:{account.get('server') or ''}"


def _describe(tickets: set[int], symbols: list[str]) -> str:
    noun = "posição" if len(tickets) == 1 else "posições"
    where = f" em {', '.join(symbols)}" if symbols else ""
    return f"{len(tickets)} {noun}{where}"


class OperationCycleTracker:
    """Thread-safe, persisted owner of the operation cycle and its extremes."""

    def __init__(
        self,
        storage: Any,
        *,
        clock: Optional[Callable[[], datetime]] = None,
        save_interval: float = 2.0,
        max_known_tickets: int = 500,
    ) -> None:
        self._storage = storage
        self._clock = clock or datetime.now
        self._save_interval = max(0.0, float(save_interval))
        self._max_known = max(10, int(max_known_tickets))
        self._lock = threading.RLock()
        self._state: dict[str, Any] = self._blank_state()
        self._loaded = False
        self._dirty = False   # memory differs from the file
        self._urgent = False  # a membership/status change is not on disk yet
        self._last_save = float("-inf")
        self._last_error_log = float("-inf")
        self._try_load()

    # ------------------------------------------------------------ public API
    def observe(self, account: Any, positions: Any) -> dict[str, Any]:
        """Feed one authoritative MT5 reading (account dict + open positions).

        A reading that cannot be identified (no account, unreadable positions,
        a position without a ticket) is skipped without touching the cycle.
        """
        if not isinstance(account, dict):
            return {"event": "skipped", "why": "account_unavailable"}
        records = _position_records(positions)
        identity = _identify(records) if records is not None else None
        if identity is None:
            return {"event": "skipped", "why": "positions_unidentifiable"}
        tickets, symbols = identity
        with self._lock:
            if not self._loaded and not self._try_load():
                return {"event": "skipped", "why": "state_unavailable"}
            now = self._now_iso()
            event = self._transition(account, tickets, symbols, now)
            if self._state["status"] == STATUS_OPEN and self._update_extremes(account, now):
                self._state["updated_at"] = now
                self._dirty = True
            self._persist()
            return {"event": event, "cycle_id": self._state["cycle_id"], "status": self._state["status"]}

    def reset(self, account: Any, positions: Any, reason: str = "reset manual pelo operador") -> dict[str, Any]:
        """Operator "Zerar métricas": start a new cycle from the current reading."""
        if not isinstance(account, dict):
            raise ValueError("a valid account reading is required to reset the metrics")
        records = _position_records(positions)
        identity = _identify(records) if records is not None else None
        if identity is None:
            raise ValueError("a valid positions reading is required to reset the metrics")
        tickets, symbols = identity
        with self._lock:
            if not self._loaded and not self._try_load():
                raise RuntimeError("operation cycle state unavailable; reset not applied")
            now = self._now_iso()
            previous_key = self._state.get("account_key")
            account_key = _account_key(account) or previous_key
            # Tickets of the same account keep counting as members, so the
            # automatic rule never mistakes the reset operation for a new one.
            seed = self._state["known_tickets"] if account_key == previous_key or not previous_key else []
            label = f"{reason} · {_describe(tickets, symbols)}" if tickets else f"{reason} · sem posições abertas"
            self._start(KIND_MANUAL_RESET, label, tickets, symbols, account_key, now, seed_known=seed)
            if tickets:
                self._update_extremes(account, now)
            self._persist(force=True)
            return self.public_state()

    def public_state(self) -> dict[str, Any]:
        """Cycle summary published in the snapshot as ``operation_cycle``."""
        with self._lock:
            state = self._state
            return {
                "schema_version": SCHEMA_VERSION,
                "cycle_id": state["cycle_id"],
                "status": state["status"],
                "account_key": state["account_key"],
                "started_at": state["started_at"],
                "start_kind": state["start_kind"],
                "start_reason": state["start_reason"],
                "closed_at": state["closed_at"],
                "reason": state["reason"],
                "open_positions": len(state["open_tickets"]),
                "tickets": list(state["open_tickets"]),
                "symbols": list(state["symbols"]),
                "updated_at": state["updated_at"],
                "extremes": dict(state["extremes"]),
                "state_loaded": self._loaded,
            }

    def profit_statistics(self, current_profit: Optional[float] = None) -> dict[str, Any]:
        """Snapshot ``profit_statistics`` (Maior lucro / Maior loss) of the cycle."""
        with self._lock:
            extremes = self._state["extremes"]
            return {
                "current_profit": current_profit,
                "max_profit": extremes["max_profit"],
                "max_profit_at": extremes["max_profit_at"],
                "min_profit": extremes["min_profit"],
                "min_profit_at": extremes["min_profit_at"],
                "cycle_id": self._state["cycle_id"],
                "cycle_status": self._state["status"],
            }

    def account_statistics(self) -> dict[str, Any]:
        """Snapshot ``account_statistics`` (Maior / Menor equity) of the cycle."""
        with self._lock:
            extremes = self._state["extremes"]
            return {
                "max_equity": extremes["max_equity"],
                "max_equity_at": extremes["max_equity_at"],
                "min_equity": extremes["min_equity"],
                "min_equity_at": extremes["min_equity_at"],
                "cycle_id": self._state["cycle_id"],
                "cycle_status": self._state["status"],
            }

    def flush(self) -> bool:
        """Write pending changes now (worker shutdown)."""
        with self._lock:
            return self._persist(force=True)

    # ------------------------------------------------------------ transitions
    def _transition(self, account: dict, tickets: set[int], symbols: list[str], now: str) -> str:
        state = self._state
        account_key = _account_key(account)
        previous_key = state.get("account_key")
        if account_key and previous_key and account_key != previous_key:
            logger.info("Operation cycle: account changed (%s -> %s)", previous_key, account_key)
            if tickets:
                self._start(KIND_ACCOUNT_CHANGED, f"conta alterada · {_describe(tickets, symbols)}",
                            tickets, symbols, account_key, now)
                return "started"
            # Nothing of the other account's operation applies to this one.
            self._state = self._blank_state()
            self._state.update(account_key=account_key, updated_at=now)
            self._mark_urgent()
            return "account_changed"
        if account_key and not previous_key:
            state["account_key"] = account_key
            self._dirty = True

        if not tickets:
            if state["status"] == STATUS_OPEN:
                state.update(status=STATUS_CLOSED, closed_at=now, open_tickets=[], reason=REASON_CLOSED, updated_at=now)
                logger.info("Operation cycle %s closed (all positions closed); extremes kept until the next operation",
                            state["cycle_id"])
                self._mark_urgent()
                return "closed"
            return "idle"

        known = set(state["known_tickets"])
        if state["cycle_id"] is None or state["status"] == STATUS_NONE:
            self._start(KIND_FIRST_OBSERVATION, f"primeira leitura com posições abertas · {_describe(tickets, symbols)}",
                        tickets, symbols, account_key or previous_key, now)
            return "started"
        if not tickets & known:
            if state["status"] == STATUS_CLOSED:
                reason = f"nova operação (sem posições → posições abertas) · {_describe(tickets, symbols)}"
            else:
                reason = f"nova operação: as posições anteriores foram encerradas · {_describe(tickets, symbols)}"
            self._start(KIND_NEW_OPERATION, reason, tickets, symbols, account_key or previous_key, now)
            return "started"

        # Same operation: at least one ticket of the cycle is still open.
        event = "continued"
        if state["status"] == STATUS_CLOSED:
            logger.warning("Operation cycle %s reopened: tickets %s are still open, the flat reading was spurious",
                           state["cycle_id"], sorted(tickets & known))
            state.update(status=STATUS_OPEN, closed_at=None, reason=state.get("start_reason") or "", updated_at=now)
            self._mark_urgent()
            event = "reopened"
        if tickets != set(state["open_tickets"]):
            joined = sorted(tickets - known)
            if joined:
                logger.info("Operation cycle %s: positions joined %s", state["cycle_id"], joined)
            state.update(
                open_tickets=sorted(tickets),
                known_tickets=self._merge_known(state["known_tickets"], tickets),
                symbols=symbols,
                updated_at=now,
            )
            self._mark_urgent()
        return event

    def _start(self, kind: str, reason: str, tickets: set[int], symbols: list[str],
               account_key: Optional[str], now: str, *, seed_known: Iterable[int] = ()) -> None:
        previous = self._state
        state = self._blank_state()
        state.update(
            cycle_id=uuid.uuid4().hex,
            status=STATUS_OPEN if tickets else STATUS_CLOSED,
            account_key=account_key,
            started_at=now,
            start_kind=kind,
            start_reason=reason,
            closed_at=None if tickets else now,
            reason=reason,
            open_tickets=sorted(tickets),
            known_tickets=self._merge_known(list(seed_known), tickets),
            symbols=symbols,
            updated_at=now,
        )
        self._state = state
        logger.info("Operation cycle %s started (%s): %s | tickets=%s | previous cycle %s (%s) replaced",
                    state["cycle_id"], kind, reason, state["open_tickets"], previous.get("cycle_id"), previous.get("status"))
        self._mark_urgent()

    def _update_extremes(self, account: dict, now: str) -> bool:
        extremes = self._state["extremes"]
        changed = False
        for name, field_name, larger in _EXTREMES:
            value = _number(account.get(field_name))
            if value is None:
                continue
            current = _number(extremes.get(name))
            if current is None or (value > current if larger else value < current):
                extremes[name] = value
                extremes[f"{name}_at"] = now
                changed = True
        return changed

    def _merge_known(self, known: list[int], current: set[int]) -> list[int]:
        """Cycle members, bounded, always keeping every ticket open now."""
        older = [ticket for ticket in known if ticket not in current]
        room = max(0, self._max_known - len(current))
        return (older[-room:] if room else []) + sorted(current)

    # ------------------------------------------------------------ persistence
    def _mark_urgent(self) -> None:
        self._dirty = True
        self._urgent = True

    def _persist(self, force: bool = False) -> bool:
        if not self._dirty:
            return True
        now = time.monotonic()
        if not (force or self._urgent) and now - self._last_save < self._save_interval:
            return False
        saver = getattr(self._storage, "save_operation_cycle_state", None)
        if not callable(saver):
            self._dirty = self._urgent = False
            return True
        try:
            saver(copy.deepcopy(self._state))
        except Exception as exc:  # noqa: BLE001 - kept in memory and retried on the next reading
            if now - self._last_error_log >= 30.0:
                self._last_error_log = now
                logger.warning("Operation cycle state not saved (%s); retrying on the next reading", exc)
            return False
        self._dirty = self._urgent = False
        self._last_save = now
        return True

    def _try_load(self) -> bool:
        loader = getattr(self._storage, "load_operation_cycle_state", None)
        if not callable(loader):
            self._loaded = True
            return True
        try:
            raw = loader()
        except Exception as exc:  # noqa: BLE001 - no decision without the persisted membership
            now = time.monotonic()
            if now - self._last_error_log >= 30.0:
                self._last_error_log = now
                logger.warning("Operation cycle state unreadable (%s); no cycle decision until it can be read", exc)
            return False
        self._state = self._from_persisted(raw)
        self._loaded = True
        logger.info("Operation cycle loaded: %s cycle=%s since=%s open_tickets=%d",
                    self._state["status"], self._state["cycle_id"], self._state["started_at"],
                    len(self._state["open_tickets"]))
        return True

    def _from_persisted(self, raw: Any) -> dict[str, Any]:
        state = self._blank_state()
        if not isinstance(raw, dict):
            return state
        if raw.get("schema_version") != SCHEMA_VERSION:
            return self._migrate_v1(raw, state)
        if raw.get("status") not in (STATUS_NONE, STATUS_OPEN, STATUS_CLOSED):
            return state
        for key in ("cycle_id", "status", "account_key", "started_at", "start_kind", "start_reason",
                    "closed_at", "reason", "updated_at"):
            state[key] = raw.get(key)
        state["open_tickets"] = _clean_tickets(raw.get("open_tickets"))
        state["known_tickets"] = _clean_tickets(raw.get("known_tickets"))
        state["symbols"] = [str(item).strip().upper() for item in (raw.get("symbols") or []) if item][:50]
        stored = raw.get("extremes") if isinstance(raw.get("extremes"), dict) else {}
        for name, _field, _larger in _EXTREMES:
            value = _number(stored.get(name))
            state["extremes"][name] = value
            state["extremes"][f"{name}_at"] = stored.get(f"{name}_at") if value is not None else None
        return state

    def _migrate_v1(self, raw: dict, state: dict[str, Any]) -> dict[str, Any]:
        """Adopt the pre-rebuild file (started_at / reason / tickets / symbols).

        Its tickets are the only membership the old detector left behind. An
        empty list means the account was flat, so the next open position is a
        new operation. For a cycle that is still open, extremes the legacy
        ProfitManager recorded after the cycle start are carried over so the
        upgrade does not lose them.
        """
        tickets = _clean_tickets(raw.get("tickets"))
        started = raw.get("started_at") if isinstance(raw.get("started_at"), str) else None
        if not tickets and not started:
            return state
        reason = str(raw.get("reason") or "ciclo do formato anterior")
        state.update(
            cycle_id=uuid.uuid4().hex,
            status=STATUS_OPEN if tickets else STATUS_CLOSED,
            started_at=started,
            start_kind=KIND_MIGRATED,
            start_reason=reason,
            closed_at=None if tickets else started,
            reason=reason if tickets else REASON_CLOSED,
            open_tickets=list(tickets),
            known_tickets=tickets[-self._max_known:],
            symbols=[str(item).strip().upper() for item in (raw.get("symbols") or []) if item][:50],
            updated_at=started,
        )
        if tickets and started:
            self._adopt_legacy_extremes(state, started)
        self._dirty = True  # rewrite as schema 2 on the next reading
        return state

    def _adopt_legacy_extremes(self, state: dict[str, Any], started: str) -> None:
        sources = []
        for loader_name in ("load_profit_tracking", "load_account_records"):
            loader = getattr(self._storage, loader_name, None)
            if not callable(loader):
                continue
            try:
                data = loader()
            except Exception:  # noqa: BLE001 - best effort, migration only
                continue
            if isinstance(data, dict):
                sources.append(data)
        for name, _field, _larger in _EXTREMES:
            for data in sources:
                value = _number(data.get(name))
                at = data.get(f"{name}_at")
                if value is not None and isinstance(at, str) and at >= started:
                    state["extremes"][name] = value
                    state["extremes"][f"{name}_at"] = at
                    break

    # ------------------------------------------------------------ helpers
    def _now_iso(self) -> str:
        return self._clock().isoformat(timespec="seconds")

    @staticmethod
    def _blank_state() -> dict[str, Any]:
        return {
            "schema_version": SCHEMA_VERSION,
            "cycle_id": None,
            "status": STATUS_NONE,
            "account_key": None,
            "started_at": None,
            "start_kind": None,
            "start_reason": None,
            "closed_at": None,
            "reason": "nenhuma operação registrada",
            "open_tickets": [],
            "known_tickets": [],
            "symbols": [],
            "updated_at": None,
            "extremes": _empty_extremes(),
        }
