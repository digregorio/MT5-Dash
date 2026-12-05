from __future__ import annotations

import hashlib
import json
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from services.research.prophet_h4.contracts import InvalidDataset
from services.research.prophet_h4.datasets import cache_inventory, load_partition, load_registration


UTC = timezone.utc


def _stamp(value: datetime) -> str:
    return value.isoformat().replace("+00:00", "Z")


def _dataset(tmp_path: Path, *, symbol: str = "NAS100", naive: bool = False,
             conflict: bool = False, missing: int = 0) -> Path:
    root = tmp_path / "dataset-1" / "NAS100"
    root.mkdir(parents=True)
    start = datetime(2025, 1, 6, tzinfo=UTC)
    slots = []
    bars = []
    for index in range(100):
        opening = start + timedelta(hours=4 * index)
        closing = opening + timedelta(hours=4)
        slots.append({"open_at_utc": _stamp(opening), "close_at_utc": _stamp(closing)})
        if index >= 100 - missing:
            continue
        bar = {"source_uid": "broker-a:cash", "broker_symbol": symbol, "timeframe": "H4",
               "open_at_utc": _stamp(opening), "close_at_utc": _stamp(closing),
               "available_at_utc": _stamp(closing), "open": 100.0, "high": 102.0,
               "low": 99.0, "close": 101.0}
        if naive and index == 0:
            bar["close_at_utc"] = closing.replace(tzinfo=None).isoformat()
        bars.append(bar)
        if conflict and index == 0:
            duplicate = dict(bar, high=103.0)
            bars.append(duplicate)
    slots_path = root / "slots.csv"
    bars_path = root / "warmup" / "bars.csv"
    bars_path.parent.mkdir()
    import csv
    with slots_path.open("w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fieldnames=["open_at_utc", "close_at_utc"])
        writer.writeheader()
        writer.writerows(slots)
    with bars_path.open("w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(bars[0]))
        writer.writeheader()
        writer.writerows(bars)
    manifest = {
        "protocol_version": "prophet-h4-v1",
        "mode": "diagnostic",
        "assets": {"NAS100": {"source_uid": "broker-a:cash", "broker_symbol": "NAS100",
            "timeframe": "H4", "availability_mode": "reconstructed_as_of",
            "identity_evidence": "fixture", "clock_evidence": "fixture UTC",
            "price_basis": "cash index", "calendar_version": "fixture-v1",
            "slots_sha256": hashlib.sha256(slots_path.read_bytes()).hexdigest(),
            "partitions": {"warmup": {"start": _stamp(start),
                "end": _stamp(start + timedelta(hours=400)),
                "path": "warmup/bars.csv",
                "sha256": hashlib.sha256(bars_path.read_bytes()).hexdigest()}}}},
        "code_sha256": "0" * 64, "lock_sha256": "1" * 64,
        "splits": [{"name": name, "start": _stamp(start + timedelta(days=7 * n)),
                    "end": _stamp(start + timedelta(days=7 * (n + 1)))}
                   for n, name in enumerate(("warmup", "development", "holdout"))],
    }
    registration_path = tmp_path / "dataset-1" / "preregistration.json"
    registration_path.write_text(json.dumps(manifest), encoding="utf-8")
    (root / "holdout").mkdir()
    (root / "holdout" / "bars.csv").write_text("must not open", encoding="utf-8")
    return registration_path


def test_refuses_mixed_series_key(tmp_path: Path) -> None:
    registration_path = _dataset(tmp_path, symbol="NAS100.s")
    registration = load_registration(registration_path)

    with pytest.raises(InvalidDataset, match="broker_symbol"):
        load_partition(registration, "NAS100", "warmup")


@pytest.mark.parametrize("kwargs", [{"naive": True}, {"conflict": True}])
def test_refuses_unknown_clock_or_conflicting_ohlc(tmp_path: Path, kwargs: dict) -> None:
    registration = load_registration(_dataset(tmp_path, **kwargs))

    with pytest.raises(InvalidDataset):
        load_partition(registration, "NAS100", "warmup")


def test_coverage_is_expected_slots_not_row_count(tmp_path: Path) -> None:
    registration = load_registration(_dataset(tmp_path, missing=2))
    partition = load_partition(registration, "NAS100", "warmup")
    assert partition.coverage.valid_bars == 98
    assert partition.coverage.expected_bars == 100
    assert partition.coverage.ratio == pytest.approx(0.98)

    registration_path = _dataset(tmp_path / "lower", missing=3)
    lower = load_partition(load_registration(registration_path), "NAS100", "warmup")
    assert lower.coverage.valid_bars == 97
    assert lower.coverage.ratio == pytest.approx(0.97)


def test_load_warmup_never_opens_final_part(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    registration = load_registration(_dataset(tmp_path))
    final_path = tmp_path / "dataset-1" / "NAS100" / "holdout" / "bars.csv"
    original_open = Path.open
    opened: list[Path] = []

    def tracking_open(path: Path, *args, **kwargs):
        if path == final_path:
            opened.append(path)
        return original_open(path, *args, **kwargs)

    monkeypatch.setattr(Path, "open", tracking_open)
    load_partition(registration, "NAS100", "warmup")
    assert opened == []


def test_registration_asset_name_cannot_escape_package(tmp_path: Path) -> None:
    path = _dataset(tmp_path)
    raw = json.loads(path.read_text(encoding="utf-8"))
    raw["assets"]["../outside"] = raw["assets"].pop("NAS100")
    path.write_text(json.dumps(raw), encoding="utf-8")
    with pytest.raises(InvalidDataset, match="asset name"):
        load_registration(path)


def test_cache_inventory_has_no_database_write(tmp_path: Path) -> None:
    db = tmp_path / "snapshot.sqlite"
    with sqlite3.connect(db) as connection:
        connection.execute("CREATE TABLE ict_bars(symbol TEXT, timeframe TEXT, timestamp TEXT)")
        connection.executemany("INSERT INTO ict_bars VALUES (?, 'H4', ?)", [
            ("NAS100", "2025-01-01T00:00:00"), ("NAS100", "2025-01-01T04:00:00"),
            ("NAS100.s", "2025-01-02T00:00:00"), ("XAUUSD", "2025-01-03T00:00:00")])
    before = hashlib.sha256(db.read_bytes()).hexdigest()

    inventory = cache_inventory(db)

    assert {(row.symbol, row.timeframe, row.count) for row in inventory} == {
        ("NAS100", "H4", 2), ("NAS100.s", "H4", 1), ("XAUUSD", "H4", 1)}
    assert hashlib.sha256(db.read_bytes()).hexdigest() == before
    assert not list(tmp_path.glob("snapshot.sqlite-*"))
