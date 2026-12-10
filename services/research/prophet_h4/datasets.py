"""Strict, read-only loading for preregistered Prophet H4 datasets."""

from __future__ import annotations

import csv
import hashlib
import json
import math
import re
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .contracts import (
    Bar,
    CacheCount,
    Coverage,
    InvalidDataset,
    Partition,
    Registration,
    SeriesKey,
    SeriesSpec,
    Slot,
    Split,
)

_SHA256 = re.compile(r"^[0-9a-f]{64}$")
_OHLC_FIELDS = ("open", "high", "low", "close")


def _is_link_or_junction(path: Path) -> bool:
    junction = getattr(path, "is_junction", None)
    return path.is_symlink() or bool(junction and junction())


def _utc(value: object, field: str) -> datetime:
    if not isinstance(value, str) or not value.strip():
        raise InvalidDataset(f"{field} must be an ISO-8601 timestamp with timezone")
    raw = value.strip()
    try:
        parsed = datetime.fromisoformat(raw[:-1] + "+00:00" if raw.endswith("Z") else raw)
    except ValueError as exc:
        raise InvalidDataset(f"invalid timestamp in {field}") from exc
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise InvalidDataset(f"{field} must include UTC offset")
    return parsed.astimezone(timezone.utc)


def _sha256(value: object, field: str) -> str:
    if not isinstance(value, str) or not _SHA256.fullmatch(value):
        raise InvalidDataset(f"{field} must be a lowercase SHA-256 digest")
    return value


def _read_json(path: Path) -> dict[str, Any]:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise InvalidDataset("registration is not readable JSON") from exc
    if not isinstance(value, dict):
        raise InvalidDataset("registration must be a JSON object")
    return value


def load_registration(path: Path) -> Registration:
    """Read only registration metadata; do not open any bar CSV."""
    path = path.resolve(strict=True)
    raw = _read_json(path)
    mode = raw.get("mode")
    if mode not in {"diagnostic", "confirmatory", "observational"}:
        raise InvalidDataset("mode must be diagnostic, confirmatory, or observational")
    assets_raw = raw.get("assets")
    if not isinstance(assets_raw, dict) or not assets_raw:
        raise InvalidDataset("assets must contain registered series or explicit reasons")
    assets: dict[str, SeriesSpec | str] = {}
    for asset, value in assets_raw.items():
        if not isinstance(asset, str) or not asset.strip():
            raise InvalidDataset("asset names must be non-empty strings")
        if not re.fullmatch(r"[A-Za-z0-9_-]+", asset):
            raise InvalidDataset("asset name contains unsafe path characters")
        if isinstance(value, str):
            if not value.strip():
                raise InvalidDataset(f"asset {asset} has an empty unavailability reason")
            assets[asset] = value
            continue
        if not isinstance(value, dict):
            raise InvalidDataset(f"asset {asset} must be an object or unavailability reason")
        key = SeriesKey(
            source_uid=str(value.get("source_uid", "")),
            broker_symbol=str(value.get("broker_symbol", "")),
            timeframe=str(value.get("timeframe", "")).upper(),
        )
        if not key.source_uid or not key.broker_symbol or key.timeframe != "H4":
            raise InvalidDataset(f"asset {asset} requires source_uid, broker_symbol and H4 timeframe")
        availability = value.get("availability_mode")
        if availability not in {"observed", "reconstructed_as_of"}:
            raise InvalidDataset(f"asset {asset} has invalid availability_mode")
        evidence_fields = ("identity_evidence", "clock_evidence", "price_basis", "calendar_version")
        if any(not isinstance(value.get(name), str) or not value[name].strip() for name in evidence_fields):
            raise InvalidDataset(f"asset {asset} lacks identity, clock, price-basis, or calendar evidence")
        partitions = value.get("partitions")
        if not isinstance(partitions, dict) or not partitions:
            raise InvalidDataset(f"asset {asset} has no partition manifests")
        checked_partitions: dict[str, dict[str, object]] = {}
        for phase, item in partitions.items():
            if not isinstance(phase, str) or not isinstance(item, dict):
                raise InvalidDataset(f"asset {asset} has invalid partition metadata")
            rel = item.get("path")
            if not isinstance(rel, str) or not rel:
                raise InvalidDataset(f"asset {asset}/{phase} has no CSV path")
            candidate = Path(rel)
            if candidate.is_absolute() or ".." in candidate.parts:
                raise InvalidDataset(f"asset {asset}/{phase} path must stay inside its asset directory")
            start = _utc(item.get("start"), f"{asset}/{phase}.start")
            end = _utc(item.get("end"), f"{asset}/{phase}.end")
            if end <= start:
                raise InvalidDataset(f"asset {asset}/{phase} has an empty or reversed split")
            checked_partitions[phase] = {
                **item,
                "path": rel,
                "start_at": start,
                "end_at": end,
                "sha256": _sha256(item.get("sha256"), f"{asset}/{phase}.sha256"),
            }
        assets[asset] = SeriesSpec(
            key=key,
            availability_mode=availability,
            identity_evidence=value["identity_evidence"],
            clock_evidence=value["clock_evidence"],
            price_basis=value["price_basis"],
            calendar_version=value["calendar_version"],
            slots_sha256=_sha256(value.get("slots_sha256"), f"{asset}.slots_sha256"),
            partitions=checked_partitions,
            root=asset,
        )
    splits_raw = raw.get("splits")
    if not isinstance(splits_raw, list) or len(splits_raw) != 3:
        raise InvalidDataset("registration must declare exactly three ordered splits")
    splits: list[Split] = []
    for item in splits_raw:
        if not isinstance(item, dict):
            raise InvalidDataset("split must be an object")
        split = Split(str(item.get("name", "")), _utc(item.get("start"), "split.start"),
                      _utc(item.get("end"), "split.end"))
        if not split.name or split.end <= split.start:
            raise InvalidDataset("split name and positive interval are required")
        if splits and (split.start < splits[-1].end or not split.name):
            raise InvalidDataset("splits must be ordered and non-overlapping")
        splits.append(split)
    return Registration(
        path=str(path), mode=mode, protocol_version=str(raw.get("protocol_version", "")),
        assets=assets, splits=tuple(splits),
        code_sha256=_sha256(raw.get("code_sha256"), "code_sha256"),
        lock_sha256=_sha256(raw.get("lock_sha256"), "lock_sha256"),
    )


def _csv_rows(path: Path) -> list[dict[str, str]]:
    try:
        with path.open("r", newline="", encoding="utf-8-sig") as stream:
            reader = csv.DictReader(stream)
            if not reader.fieldnames:
                raise InvalidDataset("CSV has no header")
            return [dict(row) for row in reader]
    except (OSError, UnicodeError, csv.Error) as exc:
        raise InvalidDataset("CSV is not readable") from exc


def _read_slots(path: Path, expected_hash: str) -> tuple[Slot, ...]:
    try:
        content_hash = hashlib.sha256(path.read_bytes()).hexdigest()
    except OSError as exc:
        raise InvalidDataset("slots CSV is missing or unreadable") from exc
    if content_hash != expected_hash:
        raise InvalidDataset("slots CSV hash does not match registration")
    slots: dict[datetime, Slot] = {}
    for row in _csv_rows(path):
        opening = _utc(row.get("open_at_utc"), "slot.open_at_utc")
        closing = _utc(row.get("close_at_utc"), "slot.close_at_utc")
        if closing <= opening:
            raise InvalidDataset("slot close must follow its open")
        slot = Slot(opening, closing)
        if opening in slots and slots[opening] != slot:
            raise InvalidDataset("conflicting duplicate calendar slot")
        slots[opening] = slot
    ordered = tuple(slots[key] for key in sorted(slots))
    if not ordered or any(right.open_at < left.close_at for left, right in zip(ordered, ordered[1:])):
        raise InvalidDataset("calendar slots must be non-empty and non-overlapping")
    return ordered


def load_partition(reg: Registration, asset: str, phase: str) -> Partition:
    """Load one declared partition, validating all timestamps, keys, and hashes."""
    spec = reg.assets.get(asset)
    if isinstance(spec, str):
        raise InvalidDataset(f"asset {asset} is unavailable: {spec}")
    if not isinstance(spec, SeriesSpec):
        raise InvalidDataset(f"asset {asset} is not registered")
    part = spec.partitions.get(phase)
    if part is None:
        raise InvalidDataset(f"partition {phase} is not registered for {asset}")
    registration_path = Path(reg.path)
    asset_root = registration_path.parent / asset
    slots_path = asset_root / "slots.csv"
    if _is_link_or_junction(asset_root) or _is_link_or_junction(slots_path):
        raise InvalidDataset("asset directory and calendar may not be symlinks or junctions")
    cursor = registration_path.parent.resolve()
    for part_name in (asset, "slots.csv"):
        cursor = cursor / part_name
        if _is_link_or_junction(cursor):
            raise InvalidDataset("asset directory and calendar may not traverse symlinks")
    slots = _read_slots(slots_path, spec.slots_sha256)
    start = part["start_at"]
    end = part["end_at"]
    split = Split(phase, start, end)  # type: ignore[arg-type]
    expected_slots = tuple(slot for slot in slots if start <= slot.open_at < end and slot.close_at <= end)
    if not expected_slots:
        raise InvalidDataset(f"partition {phase} contains no registered calendar slots")
    path = asset_root / str(part["path"])
    if _is_link_or_junction(path) or not path.resolve().is_relative_to(asset_root.resolve()):
        raise InvalidDataset("partition path resolves outside its asset directory")
    cursor = registration_path.parent.resolve()
    for part_name in (asset, *Path(str(part["path"])).parts):
        cursor = cursor / part_name
        if _is_link_or_junction(cursor):
            raise InvalidDataset("partition path may not traverse symlinks or junctions")
    try:
        actual_hash = hashlib.sha256(path.read_bytes()).hexdigest()
    except OSError as exc:
        raise InvalidDataset(f"partition {phase} CSV is missing or unreadable") from exc
    if actual_hash != part["sha256"]:
        raise InvalidDataset(f"partition {phase} hash does not match registration")
    expected_by_open = {slot.open_at: slot for slot in expected_slots}
    bars_by_open: dict[datetime, Bar] = {}
    observed_rows = 0
    for row in _csv_rows(path):
        observed_rows += 1
        if (row.get("source_uid"), row.get("broker_symbol"), row.get("timeframe", "").upper()) != (
            spec.key.source_uid, spec.key.broker_symbol, spec.key.timeframe
        ):
            raise InvalidDataset("bar series key does not match registered source_uid/broker_symbol/timeframe")
        opening = _utc(row.get("open_at_utc"), "bar.open_at_utc")
        closing = _utc(row.get("close_at_utc"), "bar.close_at_utc")
        available = _utc(row.get("available_at_utc"), "bar.available_at_utc")
        if available < closing:
            raise InvalidDataset("bar available_at_utc cannot precede close_at_utc")
        if expected_by_open.get(opening) != Slot(opening, closing):
            raise InvalidDataset("bar timestamp does not match a preregistered calendar slot")
        values: dict[str, float] = {}
        for name in _OHLC_FIELDS:
            try:
                values[name] = float(row[name])
            except (KeyError, TypeError, ValueError) as exc:
                raise InvalidDataset(f"bar {name} must be numeric") from exc
            if not math.isfinite(values[name]):
                raise InvalidDataset(f"bar {name} must be finite")
        if values["high"] < max(values["open"], values["close"], values["low"]):
            raise InvalidDataset("bar high is inconsistent with OHLC")
        if values["low"] > min(values["open"], values["close"], values["high"]):
            raise InvalidDataset("bar low is inconsistent with OHLC")
        bar = Bar(opening, closing, available, **values)
        prior = bars_by_open.get(opening)
        if prior is not None and prior != bar:
            raise InvalidDataset("conflicting duplicate OHLC rows")
        bars_by_open[opening] = bar
    bars = tuple(bars_by_open[key] for key in sorted(bars_by_open))
    exclusions: list[str] = []
    present = set(bars_by_open)
    for slot in expected_slots:
        if slot.open_at not in present:
            exclusions.append(f"missing_bar:{slot.open_at.isoformat()}")
    coverage = Coverage(
        expected_bars=len(expected_slots),
        observed_bars=observed_rows,
        valid_bars=len(bars),
        ratio=len(bars) / len(expected_slots),
        exclusions=tuple(exclusions),
    )
    boundary_slots = tuple(slot for slot in slots if slot.open_at < start < slot.close_at
                           or slot.open_at < end < slot.close_at)
    sequence_mode = part.get("sequence_mode", "scheduled")
    if sequence_mode not in {"scheduled", "observed"}:
        raise InvalidDataset(f"{asset}/{phase} has an invalid sequence mode")
    return Partition(spec.key, split, expected_slots, bars, coverage, boundary_slots, sequence_mode)


def cache_inventory(copy: Path) -> list[CacheCount]:
    """Inventory an independent SQLite snapshot without writes or WAL sidecars."""
    copy = copy.resolve(strict=True)
    if Path(str(copy) + "-wal").exists() or Path(str(copy) + "-shm").exists():
        raise InvalidDataset("cache inventory requires an independent, checkpointed SQLite copy")
    uri = copy.as_uri() + "?mode=ro"
    try:
        with sqlite3.connect(uri, uri=True, timeout=4) as connection:
            connection.execute("PRAGMA query_only=ON")
            table = connection.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='ict_bars'"
            ).fetchone()
            if not table:
                raise InvalidDataset("SQLite snapshot does not contain ict_bars")
            rows = connection.execute(
                "SELECT symbol, timeframe, COUNT(*), MIN(timestamp), MAX(timestamp) "
                "FROM ict_bars GROUP BY symbol, timeframe ORDER BY symbol, timeframe"
            ).fetchall()
    except (sqlite3.Error, OSError) as exc:
        raise InvalidDataset("SQLite snapshot could not be inventoried read-only") from exc
    return [CacheCount(str(row[0]), str(row[1]), int(row[2]), row[3], row[4]) for row in rows]
