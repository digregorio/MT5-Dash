"""Offline preparation of the Pepperstone H4 legacy MT5 snapshot."""

from __future__ import annotations

import csv
import hashlib
import io
import json
import re
import shutil
import tempfile
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path

from .artifacts import _hash_file, _write_json
from .contracts import InvalidDataset, Slot, Split
from .datasets import _is_link_or_junction, _sha256, _utc, load_partition, load_registration
from .series import is_observed_transition

_SYMBOLS = {"XAUUSD": 1, "NAS100": 0}  # Minutes after 01:00 server time.
_PHASES = (("warmup", 26), ("development", 12), ("holdout", 16))
_START = datetime(2025, 11, 17, tzinfo=timezone.utc)
_END = datetime(2026, 11, 30, tzinfo=timezone.utc)
_LEGACY_TIME_BASIS = "MT5 rates epoch converted to UTC; API date range supplied in UTC"
_OHLC = ("open", "high", "low", "close")
_SLOT_FIELDS = ("open_at_utc", "close_at_utc")


def pepperstone_utc(wall: datetime) -> datetime:
    """Convert Pepperstone server wall time using the US DST switch dates."""
    if wall.tzinfo is not None:
        raise InvalidDataset("Pepperstone conversion requires a naive server wall time")
    march = date(wall.year, 3, 1)
    november = date(wall.year, 11, 1)
    spring = march + timedelta(days=(6 - march.weekday()) % 7 + 7)
    autumn = november + timedelta(days=(6 - november.weekday()) % 7)
    # US switches at 07:00Z in March and 06:00Z in November. Neither
    # ambiguous interval can contain a standard weekday CFD session.
    if (wall.date() == spring and wall.hour == 9) or (wall.date() == autumn and wall.hour == 8):
        raise InvalidDataset("server timestamp is ambiguous or nonexistent at the DST switch")
    dst = datetime.combine(spring, time(10)) <= wall < datetime.combine(autumn, time(8))
    return (wall - timedelta(hours=3 if dst else 2)).replace(tzinfo=timezone.utc)


def _wall_slots(symbol: str, start: date, end: date, overrides: dict[str, str | None]) -> dict[datetime, Slot]:
    if symbol not in _SYMBOLS or end <= start:
        raise InvalidDataset("calendar requires a supported symbol and a nonempty interval")
    for day, close in overrides.items():
        parsed = date.fromisoformat(day)
        if parsed.isoformat() != day or parsed.weekday() >= 5:
            raise InvalidDataset("calendar override requires a weekday in YYYY-MM-DD format")
        if close is not None and (not isinstance(close, str) or not re.fullmatch(r"[0-2][0-9]:[0-5][0-9]", close)):
            raise InvalidDataset("calendar override requires HH:MM or null")
        if close is not None and not (time(1, _SYMBOLS[symbol]) < time.fromisoformat(close) <= time(23, 59)):
            raise InvalidDataset("calendar early close must follow the regular session open")

    slots = {}
    for i in range((end - start).days):
        day = start + timedelta(days=i)
        close = overrides.get(day.isoformat(), "23:55" if day.weekday() == 4 else "23:59")
        if day.weekday() >= 5 or close is None:
            continue
        session_end = datetime.combine(day, time.fromisoformat(close))
        for hour in range(0, 24, 4):
            opening = datetime.combine(day, time(hour))
            if opening < session_end:
                closing = min(opening + timedelta(hours=4), session_end)
                slots[opening] = Slot(pepperstone_utc(opening), pepperstone_utc(closing))
    return slots


def calendar_slots(symbol: str, start: date, end: date, overrides: dict[str, str | None]) -> tuple[Slot, ...]:
    """Expected H4 buckets for server dates [start, end), independent of OHLC."""
    return tuple(_wall_slots(symbol, start, end, overrides).values())


def _splits(start: datetime, end: datetime) -> tuple[Split, ...]:
    if (start, end) != (_START, _END):
        raise InvalidDataset("snapshot window does not match the frozen UTC cuts")
    splits = []
    for name, weeks in _PHASES:
        stop = start + timedelta(weeks=weeks)
        splits.append(Split(name, start, stop))
        start = stop
    return tuple(splits)


def _child(root: Path, name: object) -> Path:
    if not isinstance(name, str) or not re.fullmatch(r"[A-Za-z0-9_-]+\.[A-Za-z0-9]+", name):
        raise InvalidDataset("snapshot file must be a plain filename")
    path = root / name
    if _is_link_or_junction(path):
        raise InvalidDataset("snapshot file may not be a symlink or junction")
    return path


def _snapshot_files(snapshot: Path) -> tuple[dict[str, str], dict[str, bytes]]:
    digests = {}
    contents = {}
    for line in _child(snapshot, "SHA256SUMS.txt").read_text(encoding="utf-8").splitlines():
        digest, _, name = line.partition("  ")
        data = _child(snapshot, name).read_bytes()
        if name in digests or hashlib.sha256(data).hexdigest() != _sha256(digest, "snapshot digest"):
            raise InvalidDataset(f"snapshot digest mismatch or duplicate: {name}")
        digests[name] = digest
        contents[name] = data
    if "snapshot_metadata.json" not in digests:
        raise InvalidDataset("snapshot digest missing for metadata")
    return digests, contents


def _json_object(data: bytes, description: str) -> dict:
    value = json.loads(data)
    if not isinstance(value, dict):
        raise InvalidDataset(f"{description} must be a JSON object")
    return value


def _text(value: object) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _reviewed(review: object, source_uid: str, symbol: str) -> bool:
    return (isinstance(review, dict) and review.get("source_uid") == source_uid
            and review.get("broker_symbol") == symbol
            and all(_text(review.get(key)) for key in ("clock", "quote_schedule", "price_basis")))


def _snapshot_open(row: dict[str, str]) -> datetime:
    # Legacy capture wrote fromtimestamp(..., UTC): the +00:00 is serialization
    # of server wall clock, not a description of the historical broker offset.
    tag = row.get("open_at_utc")
    if not isinstance(tag, str) or not tag.endswith("+00:00"):
        raise InvalidDataset("legacy snapshot open requires its original +00:00 encoding")
    wall = _utc(tag, "legacy snapshot open").replace(tzinfo=None)
    if wall.hour % 4 or wall.minute or wall.second or wall.microsecond:
        raise InvalidDataset("legacy snapshot open is not on the server H4 grid")
    return wall


def _snapshot_rows(data: bytes):
    with io.StringIO(data.decode("utf-8-sig"), newline="") as stream:
        rows = csv.DictReader(stream)
        if not {"open_at_utc", *_OHLC}.issubset(rows.fieldnames or ()):
            raise InvalidDataset("snapshot CSV lacks the legacy timestamp or OHLC columns")
        for row in rows:
            yield _snapshot_open(row), row


def _observed_rows(data: bytes):
    """Read the snapshot's explicit UTC timestamps without server-clock conversion."""
    with io.StringIO(data.decode("utf-8-sig"), newline="") as stream:
        rows = csv.DictReader(stream)
        if not {"open_at_utc", "close_at_utc", *_OHLC}.issubset(rows.fieldnames or ()):
            raise InvalidDataset("observed CSV lacks UTC timestamps or OHLC columns")
        previous = None
        for row in rows:
            opening = _utc(row.get("open_at_utc"), "observed open")
            closing = _utc(row.get("close_at_utc"), "observed close")
            if closing <= opening or (previous is not None and opening <= previous):
                raise InvalidDataset("observed bars must have increasing, positive intervals")
            previous = opening
            yield opening, closing, row


def _write_csv(path: Path, fields: tuple[str, ...], rows) -> None:
    with path.open("x", encoding="utf-8", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(fields)
        writer.writerows(rows)


def _phase(slot: Slot, splits: tuple[Split, ...]) -> str | None:
    return next((split.name for split in splits if split.start <= slot.open_at < split.end
                 and slot.close_at <= split.end), None)


def prepare_mt5(snapshot: Path, calendar: Path, output: Path, *, code_sha256: str,
                lock_sha256: str, protocol_sha256: str) -> dict:
    """Reconcile the snapshot; publish OHLC only for attested, matched series."""
    if output.exists():
        raise FileExistsError("prepared package already exists")
    digests, contents = _snapshot_files(snapshot)
    metadata = _json_object(contents["snapshot_metadata.json"], "snapshot metadata")
    evidence_bytes = calendar.read_bytes()
    evidence = _json_object(evidence_bytes, "calendar evidence")
    broker = metadata.get("broker_identity")
    if (not isinstance(broker, dict) or broker.get("broker") != "Pepperstone" or not _text(broker.get("evidence"))
            or metadata.get("timeframe") != "H4" or metadata.get("time_basis") != _LEGACY_TIME_BASIS
            or not _text(metadata.get("snapshot_id"))):
        raise InvalidDataset("snapshot lacks Pepperstone H4 identity or supported legacy clock evidence")
    start = _utc(metadata.get("window_start_utc_inclusive"), "snapshot start")
    end = _utc(metadata.get("window_end_utc_exclusive"), "snapshot end")
    if _utc(metadata.get("captured_at_utc"), "snapshot capture") < end:
        raise InvalidDataset("snapshot was captured before the research window ended")
    splits = _splits(start, end)
    calendar_version = evidence.get("calendar_version")
    regular_source = evidence.get("regular_source")
    monthly_sources = evidence.get("monthly_sources")
    if not _text(calendar_version) or not _text(regular_source) or not isinstance(monthly_sources, dict):
        raise InvalidDataset("calendar requires a version, regular source and monthly evidence map")
    if any(not re.fullmatch(r"\d{4}-(0[1-9]|1[0-2])", key) or not _text(value)
           for key, value in monthly_sources.items()):
        raise InvalidDataset("calendar monthly evidence requires YYYY-MM keys and source descriptions")
    months = {(start + timedelta(days=i)).strftime("%Y-%m") for i in range((end - start).days + 1)}
    missing_months = sorted(months - monthly_sources.keys())
    calendar_hash = hashlib.sha256(evidence_bytes).hexdigest()
    source_assets = metadata.get("assets")
    calendar_assets = evidence.get("assets")
    if not isinstance(source_assets, dict) or not isinstance(calendar_assets, dict):
        raise InvalidDataset("snapshot and calendar require per-asset evidence")

    diagnostic = {
        "snapshot_id": metadata["snapshot_id"], "snapshot_sha256": digests,
        "calendar_sha256": calendar_hash, "calendar_version": calendar_version,
        "missing_documented_months": missing_months, "assets": {},
    }
    reg_assets: dict = {}
    ready = {}
    source_uid = f"pepperstone-mt5:{metadata['snapshot_id']}"
    source_paths: dict[str, Path] = {}
    for symbol in _SYMBOLS:
        asset = source_assets.get(symbol)
        if isinstance(asset, dict) and asset.get("broker_symbol") == symbol:
            name = asset.get("csv_path")
            if isinstance(name, str) and name in digests:
                source_paths[symbol] = _child(snapshot, name)
    shared_file = (len(source_paths) == 2
                   and source_paths["XAUUSD"].samefile(source_paths["NAS100"]))
    paths = {}
    for symbol in _SYMBOLS:
        asset = source_assets.get(symbol)
        if isinstance(asset, dict) and asset.get("broker_symbol") == symbol:
            name = asset.get("csv_path")
            if isinstance(name, str) and name in digests:
                paths[symbol] = _child(snapshot, name)
    shared_file = len(paths) == 2 and paths["XAUUSD"].samefile(paths["NAS100"])

    def unavailable(symbol: str, code: str, detail: str | None = None) -> None:
        reg_assets[symbol] = code
        entry = {"status": "insufficient_data", "blockers": [code]}
        if detail is not None:
            entry["detail"] = detail
        diagnostic["assets"][symbol] = entry

    for symbol in _SYMBOLS:
        asset = source_assets.get(symbol, {})
        spec = calendar_assets.get(symbol, {})
        if symbol not in paths:
            unavailable(symbol, "exact_symbol_or_snapshot_digest_missing")
            continue
        if shared_file:
            unavailable(symbol, "snapshot_file_shared_by_assets")
            continue
        raw = contents[asset["csv_path"]]
        try:
            if not isinstance(spec, dict) or not isinstance(spec.get("overrides", {}), dict):
                raise InvalidDataset("invalid per-symbol calendar overrides")
            # Include the server day of the end cut for boundary classification;
            # a local Monday midnight bucket may open Sunday in true UTC.
            slots = _wall_slots(symbol, start.date(), end.date() + timedelta(days=1), spec.get("overrides", {}))
            opens = [wall for wall, _ in _snapshot_rows(raw)]
            if len(opens) != asset.get("observed_bars") or any(a >= b for a, b in zip(opens, opens[1:])):
                raise InvalidDataset("snapshot count disagrees or opens are not strictly increasing")
            if any(not start.replace(tzinfo=None) <= wall < end.replace(tzinfo=None) for wall in opens):
                raise InvalidDataset("raw opens exceed the legacy acquisition bounds")
        except (ValueError, csv.Error) as exc:
            unavailable(symbol, "invalid_snapshot_calendar_rows", str(exc))
            continue
        present = set(opens)
        unexpected = [pepperstone_utc(wall) for wall in opens if wall not in slots]
        boundary = [slots[wall].open_at for wall in opens if wall in slots and _phase(slots[wall], splits) is None]
        blockers = []
        if missing_months:
            blockers.append("calendar_months_not_documented")
        if unexpected:
            blockers.append("unexpected_snapshot_opens")
        if evidence.get("calendar_kind") != "reviewed_quote_sessions":
            blockers.append("calendar_not_reviewed_quote_sessions")
        review = spec.get("review_evidence")
        if not _reviewed(review, source_uid, symbol):
            blockers.append("calendar_review_missing")
        if spec.get("price_basis") not in ("Bid", "Last"):
            blockers.append("price_basis_unverified")
        if not opens:
            blockers.append("snapshot_has_no_bars")
        by_phase = {}
        for split in splits:
            expected = {wall: slot for wall, slot in slots.items() if _phase(slot, splits) == split.name}
            missing = [slot.open_at.isoformat() for wall, slot in expected.items() if wall not in present]
            matched = len(expected) - len(missing)
            by_phase[split.name] = {"expected": len(expected), "observed_matched": matched,
                                    "timestamp_match_ratio": matched / len(expected) if expected else None,
                                    "missing_candidate_opens_utc": missing}
            if not expected:
                blockers.append(f"no_expected_slots:{split.name}")
        diagnostic["assets"][symbol] = {
            "status": "insufficient_data" if blockers else "canonical_input_prepared",
            "blockers": blockers, "observed_rows": len(opens), "candidate_calendar_by_phase": by_phase,
            "first_observed_open_utc": pepperstone_utc(opens[0]).isoformat() if opens else None,
            "last_observed_open_utc": pepperstone_utc(opens[-1]).isoformat() if opens else None,
            "unexpected_opens_utc": [opening.isoformat() for opening in unexpected],
            "boundary_excluded_opens_utc": [opening.isoformat() for opening in boundary],
        }
        if blockers:
            reg_assets[symbol] = "; ".join(blockers)
        else:
            ready[symbol] = (raw, slots, spec)

    registration = {
        "mode": "confirmatory" if ready else "diagnostic", "protocol_version": "h4-v1",
        "protocol_sha256": _sha256(protocol_sha256, "protocol digest"),
        "code_sha256": _sha256(code_sha256, "code digest"), "lock_sha256": _sha256(lock_sha256, "lock digest"),
        "calendar_evidence_sha256": calendar_hash, "snapshot_sha256": digests,
        "splits": [{"name": split.name, "start": split.start, "end": split.end} for split in splits],
        "assets": reg_assets,
    }
    # No final directory until all writes and local validation have finished.
    with tempfile.TemporaryDirectory(prefix=".prophet-h4-prepare-", dir=output.parent) as staging:
        package = Path(staging) / "package"
        package.mkdir()
        _write_prepared(package, registration, diagnostic, evidence_bytes, ready, source_uid, broker)
        if output.exists():
            raise FileExistsError("prepared package already exists")
        package.rename(output)
    return diagnostic


def prepare_mt5_observed(snapshot: Path, output: Path, *, code_sha256: str,
                         lock_sha256: str, protocol_sha256: str) -> dict:
    """Prepare a registration whose slots are only the bars observed in MT5.

    This deliberately does not consult the public/session calendar and does not
    reinterpret the snapshot timestamps as a broker wall clock.
    """
    if output.exists():
        raise FileExistsError("prepared observed package already exists")
    digests, contents = _snapshot_files(snapshot)
    metadata = _json_object(contents["snapshot_metadata.json"], "snapshot metadata")
    if metadata.get("timeframe") != "H4" or not _text(metadata.get("snapshot_id")):
        raise InvalidDataset("snapshot lacks an H4 identity")
    start = _utc(metadata.get("window_start_utc_inclusive"), "snapshot start")
    end = _utc(metadata.get("window_end_utc_exclusive"), "snapshot end")
    splits = _splits(start, end)
    source_assets = metadata.get("assets")
    if not isinstance(source_assets, dict):
        raise InvalidDataset("snapshot lacks per-asset metadata")
    source_uid = f"pepperstone-mt5:{metadata['snapshot_id']}"
    source_paths: dict[str, Path] = {}
    for symbol in _SYMBOLS:
        asset = source_assets.get(symbol)
        if isinstance(asset, dict) and asset.get("broker_symbol") == symbol:
            name = asset.get("csv_path")
            if isinstance(name, str) and name in digests:
                source_paths[symbol] = _child(snapshot, name)
    shared_observed_file = (len(source_paths) == 2
                            and source_paths["XAUUSD"].samefile(source_paths["NAS100"]))
    registration = {
        "mode": "observational", "protocol_version": "h4-observed-v1",
        "protocol_sha256": _sha256(protocol_sha256, "protocol digest"),
        "code_sha256": _sha256(code_sha256, "code digest"),
        "lock_sha256": _sha256(lock_sha256, "lock digest"),
        "snapshot_sha256": digests, "policy": "observed_next_bar_v1",
        "splits": [{"name": split.name, "start": split.start, "end": split.end}
                   for split in splits], "assets": {},
    }
    diagnostic = {
        "snapshot_id": metadata["snapshot_id"], "snapshot_sha256": digests,
        "mode": "observational", "assets": {},
    }
    with tempfile.TemporaryDirectory(prefix=".prophet-h4-observed-", dir=output.parent) as staging:
        package = Path(staging) / "package"
        package.mkdir()
        for symbol in _SYMBOLS:
            if shared_observed_file:
                registration["assets"][symbol] = "snapshot_file_shared_by_assets"
                diagnostic["assets"][symbol] = {"status": "insufficient_data",
                                                "blockers": ["snapshot_file_shared_by_assets"]}
                continue
            asset = source_assets.get(symbol)
            if not isinstance(asset, dict) or asset.get("broker_symbol") != symbol:
                registration["assets"][symbol] = "exact_symbol_or_snapshot_digest_missing"
                diagnostic["assets"][symbol] = {"status": "insufficient_data",
                                                "blockers": ["exact_symbol_or_snapshot_digest_missing"]}
                continue
            name = asset.get("csv_path")
            if not isinstance(name, str) or name not in digests:
                registration["assets"][symbol] = "exact_symbol_or_snapshot_digest_missing"
                diagnostic["assets"][symbol] = {"status": "insufficient_data",
                                                "blockers": ["exact_symbol_or_snapshot_digest_missing"]}
                continue
            try:
                rows = list(_observed_rows(contents[name]))
            except (ValueError, csv.Error) as exc:
                registration["assets"][symbol] = f"invalid_observed_rows:{exc}"
                diagnostic["assets"][symbol] = {"status": "insufficient_data",
                                                "blockers": ["invalid_observed_rows"], "detail": str(exc)}
                continue
            if len(rows) != asset.get("observed_bars"):
                registration["assets"][symbol] = "snapshot_count_disagrees"
                diagnostic["assets"][symbol] = {"status": "insufficient_data",
                                                "blockers": ["snapshot_count_disagrees"]}
                continue
            slots = tuple(Slot(opening, closing) for opening, closing, _ in rows)
            root = package / symbol
            root.mkdir()
            slot_path = root / "slots.csv"
            _write_csv(slot_path, _SLOT_FIELDS,
                       ((slot.open_at.isoformat(), slot.close_at.isoformat()) for slot in slots))
            by_phase: dict[str, list[tuple]] = {split.name: [] for split in splits}
            for (opening, closing, values), slot in zip(rows, slots):
                phase = _phase(slot, splits)
                if phase is not None:
                    by_phase[phase].append((source_uid, symbol, "H4", opening.isoformat(),
                                            closing.isoformat(), closing.isoformat(),
                                            *(values[key] for key in _OHLC)))
            partitions = {}
            for split in splits:
                part = root / split.name / "bars.csv"
                part.parent.mkdir()
                _write_csv(part, ("source_uid", "broker_symbol", "timeframe", *_SLOT_FIELDS,
                                  "available_at_utc", *_OHLC), by_phase[split.name])
                partitions[split.name] = {"start": split.start, "end": split.end,
                                          "path": part.relative_to(root).as_posix(),
                                          "sha256": _hash_file(part), "sequence_mode": "observed",
                                          "row_count": len(by_phase[split.name])}
            gaps = sum(1 for left, right in zip(slots, slots[1:])
                       if not is_observed_transition(left.open_at, right.open_at))
            diagnostic["assets"][symbol] = {
                "status": "canonical_input_prepared", "observed_rows": len(rows),
                "contiguous_pairs": len(rows) - gaps - 1, "ambiguous_transitions": gaps,
                "first_observed_open_utc": slots[0].open_at.isoformat(),
                "last_observed_open_utc": slots[-1].open_at.isoformat(),
            }
            registration["assets"][symbol] = {
                "source_uid": source_uid, "broker_symbol": symbol, "timeframe": "H4",
                "identity_evidence": "snapshot metadata and user-authorized Pepperstone feed",
                "clock_evidence": "snapshot open_at_utc/close_at_utc consumed as serialized UTC",
                "price_basis": "MT5_OHLC_basis_unrecorded",
                "calendar_version": "observed-bars-no-calendar-v1",
                "availability_mode": "reconstructed_as_of", "slots_sha256": _hash_file(slot_path),
                "partitions": partitions,
            }
        registration_path = package / "preregistration.json"
        _write_json(registration_path, registration)
        loaded = load_registration(registration_path)
        for symbol, spec in loaded.assets.items():
            if not isinstance(spec, str):
                for phase in ("warmup", "development", "holdout"):
                    if spec.partitions[phase].get("row_count", 0):
                        load_partition(loaded, symbol, phase)
        _write_json(package / "observed_reconciliation.json", diagnostic)
        package.rename(output)
    return diagnostic


def _write_prepared(output: Path, registration: dict, diagnostic: dict, evidence_bytes: bytes,
                    ready: dict, source_uid: str, broker: dict) -> None:
    splits = _splits(_START, _END)
    reg_assets = registration["assets"]
    for symbol, (raw, slots, spec) in ready.items():
        root = output / symbol
        root.mkdir()
        slot_path = root / "slots.csv"
        # Keep timestamp-only slots that cross cuts. They cannot be scored or
        # supply OHLC, but must block labels from skipping the actual next bar.
        _write_csv(slot_path, _SLOT_FIELDS, ((slot.open_at.isoformat(), slot.close_at.isoformat())
                   for slot in slots.values() if slot.open_at < _END and slot.close_at > _START))
        by_phase = {split.name: [] for split in splits}
        for wall, values in _snapshot_rows(raw):
            slot = slots[wall]
            phase = _phase(slot, splits)
            if phase is not None:
                opened, closed = slot.open_at.isoformat(), slot.close_at.isoformat()
                by_phase[phase].append((source_uid, symbol, "H4", opened, closed, closed, *(values[k] for k in _OHLC)))
        partitions = {}
        for split in splits:
            part = root / split.name / "bars.csv"
            part.parent.mkdir()
            _write_csv(part, ("source_uid", "broker_symbol", "timeframe", *_SLOT_FIELDS, "available_at_utc", *_OHLC),
                       by_phase[split.name])
            partitions[split.name] = {"start": split.start, "end": split.end,
                                      "path": part.relative_to(root).as_posix(), "sha256": _hash_file(part)}
        reg_assets[symbol] = {
            "source_uid": source_uid, "broker_symbol": symbol, "timeframe": "H4",
            "identity_evidence": broker["evidence"], "price_basis": spec["price_basis"],
            "clock_evidence": f"Server wall clock; UTC+2/+3 on US DST dates. {spec['review_evidence']['clock']}",
            "availability_mode": "reconstructed_as_of",
            "availability_evidence": "MT5 rates have no arrival/revision timestamps; simulate at scheduled close.",
            "calendar_version": diagnostic["calendar_version"], "calendar_review_evidence": spec["review_evidence"],
            "slots_sha256": _hash_file(slot_path), "partitions": partitions,
        }
    draft = output / "preregistration.json"
    _write_json(draft, registration)
    loaded = load_registration(draft)
    for symbol in ready:
        try:
            for phase in ("warmup", "development"):
                load_partition(loaded, symbol, phase)
        except InvalidDataset as exc:
            reason = "canonical_development_input_invalid"
            reg_assets[symbol] = reason
            diagnostic["assets"][symbol].update(status="insufficient_data", blockers=[reason], detail=str(exc))
            shutil.rmtree(output / symbol)  # Only the converter's unpublished staging files.
    registration["mode"] = "confirmatory" if any(isinstance(item, dict) for item in reg_assets.values()) else "diagnostic"
    reconciliation_path = output / "calendar_reconciliation.json"
    _write_json(reconciliation_path, diagnostic)
    (output / "calendar_evidence.json").write_bytes(evidence_bytes)
    registration["calendar_reconciliation_sha256"] = _hash_file(reconciliation_path)
    _write_json(draft, registration)
