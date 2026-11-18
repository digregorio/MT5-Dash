"""Rebase legacy trade-journal clocks onto one basis.

Before this fix the journal mixed three renderings of the same instant:

* ``entry.time`` came from ``datetime.fromtimestamp(pos.time)`` — the broker
  *server* clock shifted by the machine's own UTC offset;
* ``exit.time`` came from a deal (server clock, no shift) when the closing
  deals were available, or from ``datetime.now()`` (host wall clock) when the
  entry was closed from a position snapshot;
* ``created_at`` and the observation/event stamps are genuinely host clock.

781 of 924 records ended up with ``exit.time < entry.time``, which poisoned
every duration, session and period bucket built from them.

The migration recovers the terminal reading for both fields, recomputes the UTC
pair, the duration and the session labels, then stamps the payload with
``clock_schema_version: 2``. Dry-run by default; ``--apply`` writes a backup
next to the journal first.
"""
from __future__ import annotations

import argparse
import copy
from datetime import datetime, timedelta, timezone
import json
import math
import os
from pathlib import Path
import sys
import uuid
from typing import Any, Callable, Optional, Union

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from services.data_storage import FileLock
from services.trade_enrichment import killzone_label, session_label

UTC = timezone.utc
CLOCK_SCHEMA_VERSION = 2

OffsetSource = Union[float, Callable[[datetime], float]]


# --------------------------------------------------------------------- helpers
def _parse(value: Any) -> Optional[datetime]:
    """ISO string -> naive datetime (a trailing offset is normalised to UTC)."""
    if value is None or value == "":
        return None
    if isinstance(value, datetime):
        moment = value
    else:
        try:
            moment = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        except (TypeError, ValueError):
            return None
    if moment.tzinfo is not None:
        return moment.astimezone(UTC).replace(tzinfo=None)
    return moment


def _stamp(moment: Optional[datetime]) -> Optional[str]:
    return moment.isoformat(timespec="seconds") if moment else None


def _utc_stamp(moment: Optional[datetime]) -> Optional[str]:
    if moment is None:
        return None
    return moment.replace(tzinfo=UTC).isoformat(timespec="seconds")


def _offset(source: OffsetSource, local_naive: datetime) -> float:
    """Host offset for a given local moment (a callable covers DST changes)."""
    value = float(source(local_naive) if callable(source) else source)
    if not math.isfinite(value):
        raise ValueError("offset must be finite")
    return value


def _is_deal_exit(exit_block: Optional[dict[str, Any]]) -> bool:
    """An exit summarized from real deals already carries the server clock."""
    if not isinstance(exit_block, dict):
        return False
    return any(isinstance(deal, dict) and deal.get("entry") in (1, 2, 3)
               for deal in exit_block.get("deals") or [])


def _inverted(record: dict[str, Any]) -> bool:
    entry = _parse((record.get("entry") or {}).get("time"))
    exit_block = record.get("exit") or {}
    exit_time = _parse(exit_block.get("time")) if isinstance(exit_block, dict) else None
    return entry is not None and exit_time is not None and exit_time < entry


def _count_inverted(records: list[dict[str, Any]]) -> int:
    return sum(1 for record in records if _inverted(record))


# ------------------------------------------------------------------- migration
def migrate_record(
    record: dict[str, Any],
    *,
    server_offset_hours: float,
    host_offset_hours: OffsetSource,
    apply: bool = True,
) -> tuple[dict[str, Any], str]:
    """Return ``(record, status)`` for one journal entry.

    ``status`` is one of ``"repaired"``, ``"clamped"``, ``"already"`` (written by
    the current writer, untouched) or ``"no-entry"`` (unusable, untouched).
    """
    entry_block = record.get("entry")
    if not isinstance(entry_block, dict):
        return record, "no-entry"
    if entry_block.get("time_utc"):
        # Current-writer records always carry the UTC companion: leave alone.
        return record, "already"
    entry_rendered = _parse(entry_block.get("time"))
    if entry_rendered is None:
        return record, "no-entry"

    # ``fromtimestamp(server epoch)`` on this host = server clock + host offset.
    entry_server = (
        entry_rendered - timedelta(hours=_offset(host_offset_hours, entry_rendered))
    ).replace(tzinfo=None)
    entry_utc = (entry_server - timedelta(hours=server_offset_hours)).replace(tzinfo=None)

    exit_block = record.get("exit")
    exit_server: Optional[datetime] = None
    exit_source = "snapshot"
    if isinstance(exit_block, dict) and exit_block.get("time") is not None:
        exit_rendered = _parse(exit_block.get("time"))
        if exit_rendered is not None:
            host = _offset(host_offset_hours, exit_rendered)
            if _is_deal_exit(exit_block):
                exit_server = exit_rendered
                exit_source = "deal"
            elif exit_block.get("deal_count") or exit_block.get("deals"):
                # The old writer used a deal clock even when its summary held
                # opening deals only. Preserve that evidence pending reconciliation.
                exit_server = exit_rendered
                exit_source = "unverified_deal"
            else:
                # Snapshot close: ``datetime.now()`` host wall clock -> server.
                exit_server = (
                    exit_rendered + timedelta(hours=server_offset_hours - host)
                ).replace(tzinfo=None)

    clamped = False
    if exit_server is not None and exit_server < entry_server:
        clamped = True
    status = "clamped" if clamped else "repaired"
    if not apply:
        return record, status

    migrated = copy.deepcopy(record)
    entry_block = migrated["entry"]
    entry_block["time"] = _stamp(entry_server)
    entry_block["time_utc"] = _utc_stamp(entry_utc)
    entry_block["time_source"] = "migrated"
    entry_block["server_utc_offset_hours"] = server_offset_hours
    migrated["entry_time"] = entry_block["time"]
    migrated["entry_time_utc"] = entry_block["time_utc"]
    migrated["entry_session"] = session_label(entry_server)
    migrated["entry_killzone"] = killzone_label(entry_server)

    if exit_server is None:
        migrated["duration_seconds"] = None
        return migrated, status

    exit_utc = (exit_server - timedelta(hours=server_offset_hours)).replace(tzinfo=None)
    previous_exit = (migrated.get("exit") or {}).get("time")
    exit_block = migrated["exit"]
    exit_block["time"] = _stamp(exit_server)
    exit_block["time_utc"] = _utc_stamp(exit_utc)
    exit_block["time_source"] = f"migrated_{exit_source}"
    exit_block["server_utc_offset_hours"] = server_offset_hours
    migrated["exit_time"] = exit_block["time"]
    migrated["exit_time_utc"] = exit_block["time_utc"]
    migrated["exit_session"] = session_label(exit_server)
    migrated["exit_killzone"] = killzone_label(exit_server)

    duration = max(0.0, (exit_utc - entry_utc).total_seconds())
    migrated["duration_seconds"] = duration
    migrated["duration_source"] = {"deal": "deals", "snapshot": "estimated", "unverified_deal": "unverified"}[exit_source]
    # Keep the close event on the same clock as the exit it describes.
    for event in migrated.get("events") or []:
        if isinstance(event, dict) and event.get("type") == "closed" and event.get("at") == previous_exit:
            event["at"] = exit_block["time"]
    analysis = migrated.get("analysis")
    if isinstance(analysis, dict):
        analysis["holding_time_seconds"] = duration
        if exit_source == "unverified_deal":
            analysis["close_data_warning"] = "no_closing_deal"
        if clamped:
            analysis["clock_warning"] = "exit_before_entry"
    return migrated, status


# --------------------------------------------------------------------- payload
def repair_payload(
    payload: dict[str, Any],
    *,
    apply: bool = False,
    server_offset_hours: float = 2.0,
    host_offset_hours: OffsetSource = 1.0,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Plan (and optionally build) the clock repair for a journal payload."""
    records = list(payload.get("trades") or [])
    report = {
        "records": len(records),
        "inverted_before": _count_inverted(records),
        "inverted_after": _count_inverted(records),
        "would_repair": 0,
        "repaired": 0,
        "clamped": 0,
        "skipped": 0,
        "backup_key": None,
    }
    migrated: list[dict[str, Any]] = []
    for record in records:
        result, status = migrate_record(
            record,
            server_offset_hours=server_offset_hours,
            host_offset_hours=host_offset_hours,
            apply=apply,
        )
        if status in {"repaired", "clamped"}:
            report["would_repair"] += 1
            if apply:
                report["repaired"] += 1
                if status == "clamped":
                    report["clamped"] += 1
        else:
            report["skipped"] += 1
        migrated.append(result)

    if not apply:
        return payload, report

    repaired = dict(payload)
    repaired["trades"] = migrated
    repaired["clock_schema_version"] = CLOCK_SCHEMA_VERSION
    report["inverted_after"] = _count_inverted(migrated)
    return repaired, report


def repair_file(
    path: Union[str, Path],
    *,
    apply: bool = False,
    server_offset_hours: float = 2.0,
    host_offset_hours: OffsetSource = 1.0,
) -> dict[str, Any]:
    """Migrate the journal JSON on disk; ``--apply`` backs it up first."""
    target = Path(path)
    with FileLock(target, timeout=5.0):
        original = target.read_bytes()
        repaired, report = repair_payload(
            json.loads(original), apply=apply,
            server_offset_hours=server_offset_hours,
            host_offset_hours=host_offset_hours,
        )
        if not apply or not report["repaired"]:
            return report
        backup_key = f"{target.stem}_backup_{datetime.now():%Y%m%d-%H%M%S-%f}{target.suffix}"
        with (target.parent / backup_key).open("xb") as backup:
            backup.write(original)
            backup.flush()
            os.fsync(backup.fileno())
        report["backup_key"] = backup_key
        temporary = target.with_name(f"{target.name}.{uuid.uuid4().hex}.tmp")
        try:
            with temporary.open("x", encoding="utf-8") as output:
                json.dump(repaired, output, ensure_ascii=False, indent=2)
                output.flush()
                os.fsync(output.fileno())
            os.replace(temporary, target)
        finally:
            temporary.unlink(missing_ok=True)
        return report


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--path", default=None, help="journal JSON (default: data/trade_journal.json)")
    parser.add_argument("--apply", action="store_true", help="grava backup e aplica a migração")
    parser.add_argument("--server-offset", type=float, default=None)
    parser.add_argument("--host-offset", type=float, default=None)
    args = parser.parse_args()

    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
    import config

    target = Path(args.path) if args.path else Path(config.DATA_DIR) / "trade_journal.json"
    server_offset = (
        args.server_offset
        if args.server_offset is not None
        else float(getattr(config, "MT5_SERVER_UTC_OFFSET_HOURS", 2.0))
    )
    host_offset = (
        args.host_offset
        if args.host_offset is not None
        else lambda moment: moment.astimezone().utcoffset().total_seconds() / 3600.0
    )

    report = repair_file(
        target,
        apply=args.apply,
        server_offset_hours=server_offset,
        host_offset_hours=host_offset,
    )
    print(json.dumps(report, ensure_ascii=False))


if __name__ == "__main__":
    main()
