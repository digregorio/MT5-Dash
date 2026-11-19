"""Pure analytics over normalized persisted trades.

Input records come from ``TradeHistoryService`` (schema 2) or from closed
journal entries. Everything here is deterministic, MT5-free and safe to unit
test with synthetic data.
"""
from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timezone
from typing import Any, Callable, Iterable, Optional

from services.trade_enrichment import killzone_label, parse_time, naive, session_label

MIN_SAMPLE_FOR_EDGE = 5
SMALL_SAMPLE_WARNING = 20
WEEKDAY_ORDER = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
SESSION_ORDER = ["asia", "london", "overlap", "new_york", "off_hours", "unknown"]


class TradeAnalyticsService:
    """Keep analytical calculations deterministic and independent of MT5."""

    SCHEMA_VERSION = 2

    @staticmethod
    def sync_health(metadata: Optional[dict[str, Any]], now: Optional[datetime] = None) -> dict[str, Any]:
        metadata = metadata or {}
        if metadata.get("status") != "ok":
            return {"stale": True, "reason": "sync_failed_or_missing", "age_hours": None}
        end = parse_time(metadata.get("completed_at") or metadata.get("date_to"))
        if end is None:
            return {"stale": True, "reason": "coverage_missing", "age_hours": None}
        # Legacy sync metadata is local wall clock; aware values carry their offset.
        end = end.astimezone(timezone.utc)
        current = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
        age = max(0.0, (current - end).total_seconds() / 3600)
        return {"stale": age > 24, "reason": "older_than_24h" if age > 24 else None, "age_hours": round(age, 3)}

    # ----------------------------------------------------------------- basics
    @staticmethod
    def _number(value: Any) -> float:
        try:
            return float(value or 0.0)
        except (TypeError, ValueError):
            return 0.0

    @classmethod
    def _profit(cls, item: dict[str, Any]) -> float:
        if item.get("net_profit") is not None:
            return cls._number(item.get("net_profit"))
        result = item.get("result") or {}
        return cls._number(result.get("net_profit"))

    @staticmethod
    def _currency(item: dict[str, Any]) -> str:
        account = item.get("account") or item.get("account_identity") or {}
        return str(account.get("currency") or "UNKNOWN").strip().upper() or "UNKNOWN"

    @staticmethod
    def _direction(item: dict[str, Any]) -> str:
        raw = item.get("direction") if item.get("direction") not in (None, "") else item.get("type")
        value = str(raw if raw not in (None, "") else "UNKNOWN").strip().lower()
        # Preserve the persisted API contract (Buy/Sell) while accepting the
        # numeric MT5 encoding (0/1, including a falsy numeric zero).
        return {"0": "Buy", "buy": "Buy", "long": "Buy", "1": "Sell", "sell": "Sell", "short": "Sell", "unknown": "Unknown"}.get(value, value or "Unknown")

    @staticmethod
    def deduplicate_trades(trades: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
        """Return one record per position, preferring the first (history) source.

        MT5 position ids are account-scoped and stable. Exit timestamps are not:
        journal reconciliation can replace an observed close with the deal close.
        Records without enough identity are retained instead of being collapsed.
        """
        unique: dict[tuple[str, ...], dict[str, Any]] = {}
        for index, item in enumerate(trades):
            if not isinstance(item, dict):
                continue
            account = item.get("account") or item.get("account_identity") or {}
            account_key = str(account.get("account_key") or "").strip()
            raw_position = item.get("position_id")
            position = str(raw_position or "").strip()
            if position.isdigit():
                position = str(int(position))
            trade_id = str(item.get("trade_id") or "").strip()
            valid_account = bool(account_key) and account_key.upper() != "UNKNOWN"
            valid_position = bool(position) and position.upper() not in {"UNKNOWN", "NONE"} and position != "0"
            if valid_account and valid_position:
                key = ("position", account_key.casefold(), position)
            elif trade_id:
                key = ("trade_id", trade_id.casefold())
            else:
                key = ("unidentified", str(index))
            unique.setdefault(key, item)
        return list(unique.values())

    @staticmethod
    def _entry_time(item: dict[str, Any]) -> Optional[datetime]:
        return naive(parse_time(item.get("entry_time") or (item.get("entry") or {}).get("time")))

    @staticmethod
    def _exit_time(item: dict[str, Any]) -> Optional[datetime]:
        return naive(parse_time(item.get("exit_time") or (item.get("exit") or {}).get("time") or item.get("updated_at")))

    @classmethod
    def _entry_session(cls, item: dict[str, Any]) -> str:
        return str(item.get("entry_session") or session_label(cls._entry_time(item)))

    @classmethod
    def _entry_killzone(cls, item: dict[str, Any]) -> str:
        value = item.get("entry_killzone")
        if value is None and "entry_killzone" not in item:
            value = killzone_label(cls._entry_time(item))
        return str(value or "none")

    @classmethod
    def _duration_bucket(cls, item: dict[str, Any]) -> str:
        seconds = item.get("duration_seconds")
        if seconds is None:
            start, end = cls._entry_time(item), cls._exit_time(item)
            seconds = (end - start).total_seconds() if start and end else None
        if seconds is None:
            return "unknown"
        minutes = float(seconds) / 60.0
        if minutes < 5:
            return "<5m"
        if minutes < 30:
            return "5-30m"
        if minutes < 120:
            return "30m-2h"
        if minutes < 24 * 60:
            return "2h-1d"
        return ">1d"

    # ---------------------------------------------------------------- buckets
    @classmethod
    def _stats(cls, items: list[dict[str, Any]]) -> dict[str, Any]:
        profits = [cls._profit(item) for item in items]
        wins = [value for value in profits if value > 0]
        losses = [value for value in profits if value < 0]
        gross_wins = sum(wins)
        gross_losses = abs(sum(losses))
        count = len(profits)
        return {
            "trades": count,
            "wins": len(wins),
            "losses": len(losses),
            "breakeven": count - len(wins) - len(losses),
            "win_rate": round(len(wins) / count * 100, 2) if count else 0.0,
            "net_profit": round(sum(profits), 8),
            "gross_profit": round(gross_wins, 8),
            "gross_loss": round(-gross_losses, 8),
            "average_profit": round(sum(profits) / count, 8) if count else 0.0,
            "average_win": round(gross_wins / len(wins), 8) if wins else 0.0,
            "average_loss": round(sum(losses) / len(losses), 8) if losses else 0.0,
            # None when there are no losses (undefined / "infinite"); JSON cannot carry inf.
            "profit_factor": round(gross_wins / gross_losses, 8) if gross_losses else None,
            "no_losses": bool(gross_wins) and not gross_losses,
            "expectancy": round(sum(profits) / count, 8) if count else 0.0,
            "payoff_ratio": round((gross_wins / len(wins)) / (gross_losses / len(losses)), 8) if wins and losses else None,
            "best_trade": round(max(profits), 8) if profits else None,
            "worst_trade": round(min(profits), 8) if profits else None,
            "small_sample": count < SMALL_SAMPLE_WARNING,
        }

    @classmethod
    def _bucket(cls, items: Iterable[dict[str, Any]], key_fn: Callable[[dict[str, Any]], Any], label: str, order: Optional[list[str]] = None) -> list[dict[str, Any]]:
        buckets: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for item in items:
            buckets[str(key_fn(item))].append(item)
        rows = [{label: key, **cls._stats(group)} for key, group in buckets.items()]
        if order:
            rank = {value: index for index, value in enumerate(order)}
            rows.sort(key=lambda row: (rank.get(row[label], len(order)), row[label]))
        else:
            rows.sort(key=lambda row: (row.get("net_profit", 0), row.get("trades", 0)), reverse=True)
        return rows

    @classmethod
    def _hour_key(cls, moment: Optional[datetime]) -> str:
        return f"{moment.hour:02d}:00" if moment else "unknown"

    # ---------------------------------------------------------------- curves
    @classmethod
    def _equity_curve(cls, ordered: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], float, dict[str, Any]]:
        cumulative = 0.0
        peak = 0.0
        max_drawdown = 0.0
        curve = []
        streak = {"current": 0, "kind": None, "max_wins": 0, "max_losses": 0}
        for item in ordered:
            value = cls._profit(item)
            cumulative += value
            peak = max(peak, cumulative)
            drawdown = cumulative - peak
            max_drawdown = min(max_drawdown, drawdown)
            kind = "win" if value > 0 else "loss" if value < 0 else None
            if kind and kind == streak["kind"]:
                streak["current"] += 1
            elif kind:
                streak["kind"] = kind
                streak["current"] = 1
            if kind == "win":
                streak["max_wins"] = max(streak["max_wins"], streak["current"])
            elif kind == "loss":
                streak["max_losses"] = max(streak["max_losses"], streak["current"])
            exit_time = cls._exit_time(item)
            curve.append({
                "time": exit_time.isoformat() if exit_time else None,
                "trade_id": item.get("trade_id"),
                "symbol": item.get("canonical_symbol") or item.get("symbol"),
                "net_profit": round(value, 8),
                "cumulative_profit": round(cumulative, 8),
                "drawdown": round(drawdown, 8),
            })
        return curve, max_drawdown, {"max_consecutive_wins": streak["max_wins"], "max_consecutive_losses": streak["max_losses"]}

    @classmethod
    def _heatmap(cls, closed: list[dict[str, Any]]) -> list[dict[str, Any]]:
        cells: dict[tuple[str, int], list[dict[str, Any]]] = defaultdict(list)
        for item in closed:
            moment = cls._entry_time(item)
            if moment is None:
                continue
            cells[(moment.strftime("%A"), moment.hour)].append(item)
        return [
            {"weekday": weekday, "hour": hour, "trades": len(group), "net_profit": round(sum(cls._profit(i) for i in group), 8),
             "win_rate": round(sum(1 for i in group if cls._profit(i) > 0) / len(group) * 100, 2)}
            for (weekday, hour), group in sorted(cells.items(), key=lambda kv: (WEEKDAY_ORDER.index(kv[0][0]) if kv[0][0] in WEEKDAY_ORDER else 9, kv[0][1]))
        ]

    # ---------------------------------------------------------------- filters
    @staticmethod
    def filter_trades(trades: list[dict[str, Any]], *, broker: Optional[str] = None, account_key: Optional[str] = None,
                      asset: Optional[str] = None, direction: Optional[str] = None, date_from: Optional[str] = None,
                      date_to: Optional[str] = None, session: Optional[str] = None) -> list[dict[str, Any]]:
        def _norm_day(value: Any) -> str:
            text = str(value or "").strip()
            if not text:
                return ""
            try:
                if len(text) >= 10 and text[2] == "/" and text[5] == "/":
                    return datetime.strptime(text[:10], "%d/%m/%Y").date().isoformat()
                moment = parse_time(text)
                return moment.date().isoformat() if moment else ""
            except ValueError:
                return ""

        from_day = _norm_day(date_from)
        to_day = _norm_day(date_to)
        out = []
        for item in trades:
            account = item.get("account") or item.get("account_identity") or {}
            if broker and str(account.get("broker", "")).upper() != broker.upper():
                continue
            if account_key and account.get("account_key") != account_key:
                continue
            if asset and str(item.get("canonical_symbol") or item.get("symbol") or "").upper() != asset.upper():
                continue
            if direction and TradeAnalyticsService._direction(item).lower() != direction.strip().lower():
                continue
            if session and str(item.get("entry_session") or "").lower() != session.lower():
                continue
            exit_day = _norm_day(item.get("exit_time") or (item.get("exit") or {}).get("time"))
            # A bounded date filter must never admit records outside an unknowable
            # date range merely because their exit timestamp is absent/corrupt.
            if (from_day or to_day) and not exit_day:
                continue
            if from_day and exit_day < from_day:
                continue
            if to_day and exit_day > to_day:
                continue
            out.append(item)
        return out

    # ---------------------------------------------------------------- analyze
    @classmethod
    def analyze(cls, trades: list[dict[str, Any]], sync_metadata: Optional[dict[str, Any]] = None) -> dict[str, Any]:
        input_count = len(trades)
        trades = cls.deduplicate_trades(trades)
        duplicates_removed = input_count - len(trades)
        closed = []
        for item in trades:
            outcome = item.get("outcome") or (item.get("result") or {}).get("outcome")
            if outcome in {"WIN", "LOSS", "BREAKEVEN"} or item.get("status") == "closed":
                record = dict(item)
                record.setdefault("canonical_symbol", record.get("symbol", "UNKNOWN"))
                if "account" not in record or not isinstance(record.get("account"), dict) or "account_key" not in record["account"]:
                    record["account"] = record.get("account_identity") or {"account_key": "UNKNOWN", "broker": "UNKNOWN", "account_id": "UNKNOWN"}
                closed.append(record)

        by_asset = cls._bucket(closed, lambda i: i.get("canonical_symbol") or "UNKNOWN", "asset")
        by_broker_symbol = cls._bucket(closed, lambda i: f"{(i.get('account') or {}).get('broker', 'UNKNOWN')}:{i.get('broker_symbol') or i.get('symbol') or 'UNKNOWN'}", "broker_symbol")
        by_entry_hour = cls._bucket(closed, lambda i: cls._hour_key(cls._entry_time(i)), "entry_hour", order=[f"{h:02d}:00" for h in range(24)] + ["unknown"])
        by_exit_hour = cls._bucket(closed, lambda i: cls._hour_key(cls._exit_time(i)), "exit_hour", order=[f"{h:02d}:00" for h in range(24)] + ["unknown"])
        by_session = cls._bucket(closed, cls._entry_session, "session", order=SESSION_ORDER)
        by_killzone = cls._bucket(closed, cls._entry_killzone, "killzone", order=["asia_kz", "london_kz", "ny_am_kz", "ny_pm_kz", "none"])
        by_weekday = cls._bucket(closed, lambda i: (cls._entry_time(i) or cls._exit_time(i)).strftime("%A") if (cls._entry_time(i) or cls._exit_time(i)) else "Unknown", "weekday", order=WEEKDAY_ORDER + ["Unknown"])
        by_broker = cls._bucket(closed, lambda i: (i.get("account") or {}).get("broker", "UNKNOWN"), "broker")
        by_account = cls._bucket(closed, lambda i: (i.get("account") or {}).get("account_key", "UNKNOWN"), "account")
        by_direction = cls._bucket(closed, cls._direction, "direction")
        by_duration = cls._bucket(closed, cls._duration_bucket, "duration", order=["<5m", "5-30m", "30m-2h", "2h-1d", ">1d", "unknown"])
        by_month = cls._bucket(closed, lambda i: (cls._exit_time(i) or datetime.min).strftime("%Y-%m") if cls._exit_time(i) else "unknown", "month", order=sorted({(cls._exit_time(i) or datetime.min).strftime("%Y-%m") for i in closed if cls._exit_time(i)}))

        ordered = sorted(closed, key=lambda i: cls._exit_time(i) or datetime.min)
        equity_curve, max_drawdown, streaks = cls._equity_curve(ordered)

        candidates: list[dict[str, Any]] = []
        for dimension, rows in (("asset", by_asset), ("entry_hour", by_entry_hour), ("exit_hour", by_exit_hour), ("session", by_session),
                                ("killzone", by_killzone), ("weekday", by_weekday), ("direction", by_direction), ("duration", by_duration)):
            for row in rows:
                if row["trades"] >= MIN_SAMPLE_FOR_EDGE and row[dimension] not in {"unknown", "Unknown", "none"}:
                    candidates.append({
                        "dimension": dimension, "value": row[dimension], "expectancy": row["expectancy"], "net_profit": row["net_profit"],
                        "win_rate": row["win_rate"], "profit_factor": row["profit_factor"], "sample_size": row["trades"], "small_sample": row["small_sample"],
                    })
        edge_candidates = sorted([c for c in candidates if c["expectancy"] > 0], key=lambda c: (c["expectancy"] * min(1.0, c["sample_size"] / SMALL_SAMPLE_WARNING)), reverse=True)
        loss_clusters = sorted([c for c in candidates if c["expectancy"] < 0], key=lambda c: c["net_profit"])

        # Cross-broker consolidation view: one canonical asset traded on several accounts.
        consolidation = defaultdict(set)
        for item in closed:
            consolidation[item.get("canonical_symbol")].add((item.get("account") or {}).get("account_key"))
        multi_account_assets = sorted(symbol for symbol, keys in consolidation.items() if len(keys) > 1)

        currencies = sorted({cls._currency(i) for i in closed})
        coverage = {
            "records_loaded": len(trades),
            "input_records": input_count,
            "duplicates_removed": duplicates_removed,
            "closed_records": len(closed),
            "accounts": sorted({(i.get("account") or {}).get("account_key", "UNKNOWN") for i in closed}),
            "brokers": sorted({(i.get("account") or {}).get("broker", "UNKNOWN") for i in closed}),
            "assets": sorted({i.get("canonical_symbol") or "UNKNOWN" for i in closed}),
            "multi_account_assets": multi_account_assets,
            "currencies": currencies,
            "currency": currencies[0] if len(currencies) == 1 else None,
            "mixed_currencies": len(currencies) > 1,
            "first_exit": equity_curve[0]["time"] if equity_curve else None,
            "last_exit": equity_curve[-1]["time"] if equity_curve else None,
            "small_sample": len(closed) < SMALL_SAMPLE_WARNING,
            "sync": sync_metadata or {},
            "sync_health": cls.sync_health(sync_metadata),
        }
        if len(currencies) > 1:
            # Money must never be added across currencies without an FX policy.
            # Counts remain useful; each currency receives its own valid P&L.
            return {
                "schema_version": cls.SCHEMA_VERSION,
                "status": "mixed_currency",
                "generated_at": datetime.now().isoformat(timespec="seconds"),
                "summary": {key: value for key, value in cls._stats(closed).items()
                            if key in {"trades", "wins", "losses", "breakeven", "win_rate", "small_sample"}},
                "coverage": coverage,
                "by_currency": cls._bucket(closed, cls._currency, "currency"),
                "message": "Selecione uma conta/corretora com uma única moeda para ver as métricas consolidadas.",
            }

        return {
            "schema_version": cls.SCHEMA_VERSION,
            "status": "ready" if closed else "empty",
            "generated_at": datetime.now().isoformat(timespec="seconds"),
            "summary": {**cls._stats(closed), "max_drawdown": round(max_drawdown, 8), **streaks},
            "coverage": coverage,
            "by_asset": by_asset,
            "by_broker_symbol": by_broker_symbol,
            "by_entry_hour": by_entry_hour,
            "by_exit_hour": by_exit_hour,
            "by_session": by_session,
            "by_killzone": by_killzone,
            "by_weekday": by_weekday,
            "by_broker": by_broker,
            "by_account": by_account,
            "by_direction": by_direction,
            "by_duration": by_duration,
            "by_month": by_month,
            "heatmap": cls._heatmap(closed),
            "equity_curve": equity_curve[-1000:],
            "edge_candidates": edge_candidates[:20],
            "loss_clusters": loss_clusters[:20],
        }
