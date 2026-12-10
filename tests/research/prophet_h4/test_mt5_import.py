import csv
import hashlib
import json
from datetime import date, datetime, timedelta, timezone

import pytest

from services.research.prophet_h4 import mt5_import
from services.research.prophet_h4 import __main__ as cli
from services.research.prophet_h4 import artifacts
from services.research.prophet_h4.datasets import load_partition, load_registration
from services.research.prophet_h4.series import build_origins


@pytest.mark.parametrize(("wall", "utc"), [
    ("2026-03-06T16:00:00", "2026-03-06T14:00:00+00:00"),
    ("2026-03-09T16:00:00", "2026-03-09T13:00:00+00:00"),
    ("2026-11-02T16:00:00", "2026-11-02T14:00:00+00:00"),
])
def test_server_clock_tracks_us_dst(wall, utc):
    assert mt5_import.pepperstone_utc(datetime.fromisoformat(wall)).isoformat() == utc


def test_holiday_cutoff_clips_last_bucket_without_creating_another():
    friday = date(2026, 4, 3)
    end = date(2026, 4, 4)
    slots = mt5_import.calendar_slots("NAS100", friday, end, {"2026-04-03": "16:15"})
    assert len(slots) == 5
    assert slots[-1].open_at.isoformat() == "2026-04-03T13:00:00+00:00"
    assert slots[-1].close_at.isoformat() == "2026-04-03T13:15:00+00:00"
    assert len(mt5_import.calendar_slots("NAS100", friday, end, {"2026-04-03": "20:00"})) == 5
    assert mt5_import.calendar_slots("XAUUSD", friday, end, {"2026-04-03": None}) == ()


def _digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _rehash(snapshot):
    sums = snapshot / "SHA256SUMS.txt"
    sums.write_text("".join(f"{_digest(path)}  {path.name}\n" for path in sorted(snapshot.iterdir())
                            if path != sums), encoding="utf-8")


@pytest.fixture
def packet(tmp_path):
    snapshot = tmp_path / "snapshot"
    snapshot.mkdir()
    start = datetime(2025, 11, 17, tzinfo=timezone.utc)
    end = datetime(2026, 11, 30, tzinfo=timezone.utc)
    assets = {}
    for symbol in ("XAUUSD", "NAS100"):
        path = snapshot / f"{symbol}.csv"
        assets[symbol] = {"broker_symbol": symbol, "csv_path": path.name, "observed_bars": 3}
        with path.open("w", encoding="utf-8", newline="") as stream:
            writer = csv.writer(stream)
            writer.writerow(["open_at_utc", "close_at_utc", "open", "high", "low", "close",
                             "tick_volume", "spread", "real_volume"])
            # Monday server midnight is outside the UTC window. Keep the next
            # open and the pre-holdout boundary open; all other slots stay missing.
            rows = [start, start + timedelta(hours=4), datetime(2026, 8, 10, tzinfo=timezone.utc)]
            for wall in rows:
                writer.writerow([wall.isoformat(), (wall + timedelta(hours=4)).isoformat(),
                                 100, 105, 95, 101, 10, 2, 0])
    metadata = {"snapshot_id": "fixture", "captured_at_utc": "2026-12-05T10:00:00+00:00",
                "window_start_utc_inclusive": start.isoformat(), "window_end_utc_exclusive": end.isoformat(),
                "timeframe": "H4", "time_basis": "MT5 rates epoch converted to UTC; API date range supplied in UTC",
                "broker_identity": {"broker": "Pepperstone", "evidence": "fixture only"}, "assets": assets}
    (snapshot / "snapshot_metadata.json").write_text(json.dumps(metadata), encoding="utf-8")
    _rehash(snapshot)
    calendar_path = tmp_path / "calendar.json"
    calendar = {"calendar_version": "fixture-v1", "calendar_kind": "reviewed_quote_sessions",
                "regular_source": "fixture only",
                "monthly_sources": {f"{year}-{month:02d}": "fixture only"
                                    for year, months in ((2025, range(11, 13)), (2026, range(1, 12)))
                                    for month in months}, "assets": {symbol: {
                                        "overrides": {}, "price_basis": "Bid",
                                        "review_evidence": {
                                            "source_uid": "pepperstone-mt5:fixture", "broker_symbol": symbol,
                                            "clock": "fixture only", "quote_schedule": "fixture only",
                                            "price_basis": "fixture only",
                                        },
                                    } for symbol in assets}}
    return snapshot, calendar_path, calendar, tmp_path / "output"


def _prepare(packet):
    snapshot, calendar, payload, output = packet
    calendar.write_text(json.dumps(payload), encoding="utf-8")
    return mt5_import.prepare_mt5(snapshot, calendar, output, code_sha256="1" * 64,
                                  lock_sha256="2" * 64, protocol_sha256="3" * 64)


def test_observed_preparation_uses_serialized_utc_without_calendar(packet, tmp_path):
    snapshot, _, _, _ = packet
    output = tmp_path / "observed"
    info = mt5_import.prepare_mt5_observed(
        snapshot, output, code_sha256="1" * 64, lock_sha256="2" * 64,
        protocol_sha256="3" * 64,
    )

    registration = load_registration(output / "preregistration.json")
    assert registration.mode == "observational"
    assert info["assets"]["XAUUSD"]["observed_rows"] == 3
    assert info["assets"]["XAUUSD"]["ambiguous_transitions"] == 1
    warmup = load_partition(registration, "XAUUSD", "warmup")
    assert warmup.slots[0].open_at.isoformat() == "2025-11-17T00:00:00+00:00"
    assert warmup.coverage.expected_bars == 2
    assert warmup.coverage.valid_bars == 2
    assert warmup.sequence_mode == "observed"


def test_observed_preparation_keeps_assets_independent(packet, tmp_path):
    snapshot, _, _, _ = packet
    raw = snapshot / "XAUUSD.csv"
    raw.write_text(raw.read_text(encoding="utf-8").replace("2025-11-17T04:00", "2025-11-17T05:00"),
                   encoding="utf-8")
    _rehash(snapshot)

    info = mt5_import.prepare_mt5_observed(
        snapshot, tmp_path / "observed", code_sha256="1" * 64,
        lock_sha256="2" * 64, protocol_sha256="3" * 64,
    )

    assert info["assets"]["XAUUSD"]["status"] == "canonical_input_prepared"
    assert info["assets"]["XAUUSD"]["ambiguous_transitions"] == 2
    assert info["assets"]["NAS100"]["status"] == "canonical_input_prepared"


def test_observed_preparation_rejects_one_file_reused_for_two_assets(packet, tmp_path):
    snapshot = packet[0]
    metadata_path = snapshot / "snapshot_metadata.json"
    metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
    metadata["assets"]["NAS100"]["csv_path"] = metadata["assets"]["XAUUSD"]["csv_path"]
    metadata_path.write_text(json.dumps(metadata), encoding="utf-8")
    _rehash(snapshot)

    info = mt5_import.prepare_mt5_observed(
        snapshot, tmp_path / "observed", code_sha256="1" * 64,
        lock_sha256="2" * 64, protocol_sha256="3" * 64,
    )

    assert info["assets"]["XAUUSD"]["status"] == "insufficient_data"
    assert info["assets"]["NAS100"]["status"] == "insufficient_data"


def test_preparation_matches_independent_calendar_and_keeps_gaps(packet):
    info = _prepare(packet)
    output = packet[-1]
    document = json.loads((output / "preregistration.json").read_text(encoding="utf-8"))
    assert document["calendar_reconciliation_sha256"] == _digest(output / "calendar_reconciliation.json")
    reg = load_registration(output / "preregistration.json")
    warmup = load_partition(reg, "XAUUSD", "warmup")
    assert len(warmup.bars) == 1
    assert warmup.bars[0].open_at.isoformat() == "2025-11-17T02:00:00+00:00"
    assert warmup.bars[0].available_at == warmup.bars[0].close_at
    assert warmup.coverage.expected_bars == 779
    assert warmup.coverage.ratio == 1 / 779
    assert info["assets"]["XAUUSD"]["boundary_excluded_opens_utc"] == [
        "2025-11-16T22:00:00+00:00", "2026-08-09T21:00:00+00:00",
    ]
    assert not load_partition(reg, "XAUUSD", "holdout").bars


def test_unmatched_bar_blocks_only_its_own_asset(packet):
    packet[2]["assets"]["XAUUSD"]["overrides"]["2025-11-17"] = "04:00"
    info = _prepare(packet)
    reg = load_registration(packet[-1] / "preregistration.json")
    assert "unexpected_snapshot_opens" in reg.assets["XAUUSD"]
    assert info["assets"]["XAUUSD"]["unexpected_opens_utc"] == ["2025-11-17T02:00:00+00:00"]
    assert not (packet[-1] / "XAUUSD").exists()
    assert (packet[-1] / "NAS100" / "holdout" / "bars.csv").exists()


def test_utc_cut_does_not_skip_a_scheduled_bucket_when_building_labels(packet):
    raw = packet[0] / "XAUUSD.csv"
    # Friday's last bucket and Monday's first two buckets in server time.
    # Monday 00:00 server opens Sunday 21:00Z and crosses the warmup cut.
    with raw.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(["open_at_utc", "open", "high", "low", "close"])
        for wall in ("2026-05-15T20:00", "2026-05-18T00:00", "2026-05-18T04:00"):
            writer.writerow([wall + ":00+00:00", 100, 105, 95, 101])
    _rehash(packet[0])

    _prepare(packet)
    reg = load_registration(packet[-1] / "preregistration.json")
    warmup = load_partition(reg, "XAUUSD", "warmup")
    development = load_partition(reg, "XAUUSD", "development")
    assert warmup.coverage.valid_bars == development.coverage.valid_bars == 1
    assert development.coverage.expected_bars == 359
    ledger = build_origins((warmup, development), "development")
    target_open = datetime(2026, 5, 18, 1, tzinfo=timezone.utc)
    assert ledger.outcomes[target_open] is None


def test_missing_month_cannot_publish_canonical_prices(packet):
    del packet[2]["monthly_sources"]["2026-11"]
    info = _prepare(packet)
    reg = load_registration(packet[-1] / "preregistration.json")
    assert info["missing_documented_months"] == ["2026-11"]
    assert all("calendar_months_not_documented" in value for value in reg.assets.values())
    assert not list(packet[-1].rglob("bars.csv"))


def test_missing_price_basis_and_calendar_review_fail_closed(packet):
    packet[2]["assets"]["XAUUSD"]["review_evidence"] = "UNVERIFIED"
    packet[2]["assets"]["NAS100"]["price_basis"] = "UNKNOWN"
    info = _prepare(packet)
    assert info["assets"]["XAUUSD"]["blockers"] == ["calendar_review_missing"]
    assert info["assets"]["NAS100"]["blockers"] == ["price_basis_unverified"]
    assert not list(packet[-1].rglob("bars.csv"))


def test_public_trading_hours_cannot_be_promoted_by_filling_review_fields(packet):
    packet[2]["calendar_kind"] = "public_trading_sessions"
    info = _prepare(packet)
    assert all("calendar_not_reviewed_quote_sessions" in item["blockers"] for item in info["assets"].values())
    assert not list(packet[-1].rglob("bars.csv"))


def test_review_is_for_exact_snapshot_series(packet):
    packet[2]["assets"]["XAUUSD"]["review_evidence"]["source_uid"] = "pepperstone-mt5:other"
    assert _prepare(packet)["assets"]["XAUUSD"]["blockers"] == ["calendar_review_missing"]
    assert not (packet[-1] / "XAUUSD").exists()


@pytest.mark.parametrize("hardlink", [False, True])
def test_distinct_series_cannot_reuse_a_source_file(packet, hardlink):
    metadata = packet[0] / "snapshot_metadata.json"
    payload = json.loads(metadata.read_text(encoding="utf-8"))
    if hardlink:
        (packet[0] / "alias.csv").hardlink_to(packet[0] / "XAUUSD.csv")
        payload["assets"]["NAS100"]["csv_path"] = "alias.csv"
    else:
        payload["assets"]["NAS100"]["csv_path"] = "XAUUSD.csv"
    metadata.write_text(json.dumps(payload), encoding="utf-8")
    _rehash(packet[0])

    info = _prepare(packet)

    assert all(item["blockers"] == ["snapshot_file_shared_by_assets"] for item in info["assets"].values())
    assert not list(packet[-1].rglob("bars.csv"))


def test_shifted_54_week_window_is_not_the_frozen_experiment(packet):
    metadata = packet[0] / "snapshot_metadata.json"
    payload = json.loads(metadata.read_text(encoding="utf-8"))
    payload["window_start_utc_inclusive"] = "2025-11-10T00:00:00+00:00"
    payload["window_end_utc_exclusive"] = "2026-11-23T00:00:00+00:00"
    metadata.write_text(json.dumps(payload), encoding="utf-8")
    _rehash(packet[0])

    with pytest.raises(ValueError, match="frozen UTC cuts"):
        _prepare(packet)
    assert not packet[-1].exists()


def test_off_grid_open_blocks_only_its_own_asset(packet):
    raw = packet[0] / "XAUUSD.csv"
    raw.write_text(raw.read_text(encoding="utf-8").replace("2025-11-17T04:00", "2025-11-17T05:00"),
                   encoding="utf-8")
    _rehash(packet[0])
    info = _prepare(packet)
    assert info["assets"]["XAUUSD"]["blockers"][0] == "invalid_snapshot_calendar_rows"
    assert info["assets"]["NAS100"]["status"] == "canonical_input_prepared"


def test_invalid_warmup_ohlc_preserves_other_asset(packet):
    raw = packet[0] / "XAUUSD.csv"
    raw.write_text(raw.read_text(encoding="utf-8").replace(",105,", ",90,"), encoding="utf-8")
    _rehash(packet[0])
    info = _prepare(packet)
    assert info["assets"]["XAUUSD"]["blockers"] == ["canonical_development_input_invalid"]
    assert not (packet[-1] / "XAUUSD").exists()
    assert (packet[-1] / "NAS100" / "development" / "bars.csv").exists()


def test_develop_reports_timestamp_known_insufficient_holdout_without_price_reads(packet, tmp_path, monkeypatch):
    snapshot, calendar, payload, _ = packet
    calendar.write_text(json.dumps(payload), encoding="utf-8")
    root = tmp_path / "research"
    prepared = root / "imports" / "prepared"
    prepared.parent.mkdir(parents=True)
    monkeypatch.setattr(cli, "RESEARCH_ROOT", root)
    monkeypatch.setattr(artifacts, "RESEARCH_ROOT", root)
    mt5_import.prepare_mt5(snapshot, calendar, prepared, code_sha256=cli._code_sha256(),
                          lock_sha256=cli._sha_file(cli._LOCK_PATH), protocol_sha256=cli._sha_file(cli._PROTOCOL_PATH))
    monkeypatch.setattr(cli, "load_partition", lambda *args: pytest.fail("no price partitions should be loaded"))
    run = root / "runs" / "status"
    assert cli.main(["develop", "--registration", str(prepared / "preregistration.json"), "--run-dir", str(run)]) == 0
    assert "holdout_timestamp_minimum_not_met" in (run / "metrics.json").read_text(encoding="utf-8")


def test_conversion_uses_the_same_bytes_as_snapshot_hash(packet, monkeypatch):
    raw = packet[0] / "XAUUSD.csv"
    original_rows = mt5_import._snapshot_rows

    def replace_source(content):
        if isinstance(content, bytes) or content == raw:
            raw.write_text(raw.read_text(encoding="utf-8").replace(",105,", ",125,"), encoding="utf-8")
        return original_rows(content)

    monkeypatch.setattr(mt5_import, "_snapshot_rows", replace_source)
    _prepare(packet)
    reg = load_registration(packet[-1] / "preregistration.json")
    assert load_partition(reg, "XAUUSD", "warmup").bars[0].high == 105


@pytest.mark.parametrize("tampered", ["calendar_reconciliation.json", "calendar_evidence.json"])
def test_status_run_audit_checks_ingestion_chain(packet, tmp_path, monkeypatch, tampered):
    snapshot, calendar, payload, _ = packet
    payload["calendar_kind"] = "public_trading_sessions"
    calendar.write_text(json.dumps(payload), encoding="utf-8")
    root = tmp_path / "research"
    imports = root / "imports"
    imports.mkdir(parents=True)
    prepared = imports / "prepared"
    run = root / "runs" / "status"
    monkeypatch.setattr(cli, "RESEARCH_ROOT", root)
    monkeypatch.setattr(artifacts, "RESEARCH_ROOT", root)
    mt5_import.prepare_mt5(snapshot, calendar, prepared, code_sha256=cli._code_sha256(),
                          lock_sha256=cli._sha_file(cli._LOCK_PATH), protocol_sha256=cli._sha_file(cli._PROTOCOL_PATH))
    monkeypatch.setattr(cli, "load_partition", lambda *args: pytest.fail("no price partitions should be loaded"))

    assert cli.main(["develop", "--registration", str(prepared / "preregistration.json"), "--run-dir", str(run)]) == 0
    assert cli.main(["audit", "--run-dir", str(run)]) == 0
    (prepared / tampered).write_text("{}", encoding="utf-8")
    assert cli.main(["audit", "--run-dir", str(run)]) == 2


def test_changed_input_cannot_be_imported(packet):
    with (packet[0] / "XAUUSD.csv").open("a", encoding="utf-8") as stream:
        stream.write("changed\n")
    with pytest.raises(ValueError, match="digest"):
        _prepare(packet)
    assert not packet[-1].exists()


def test_preparation_never_overwrites_completed_package(packet):
    _prepare(packet)
    path = packet[-1] / "preregistration.json"
    original = _digest(path)
    with pytest.raises(FileExistsError):
        _prepare(packet)
    assert _digest(path) == original
