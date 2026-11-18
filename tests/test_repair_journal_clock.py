"""Rebase legacy trade-journal clocks onto one basis.

Fixture arithmetic (HOST = UTC+1, broker = UTC+2):

* legacy ``entry.time`` was ``fromtimestamp(server epoch)`` = server + host,
  so server ``03:12:17`` was stored as ``04:12:17``;
* a snapshot ``exit.time`` was ``datetime.now()`` = plain host clock, so server
  ``03:42:17`` was stored as ``02:42:17``;
* a deal ``exit.time`` was already the server clock (``03:42:17`` unchanged).

Legacy records therefore carried ``exit.time < entry.time`` even though the
trade was 30 minutes long.
"""
from __future__ import annotations

import copy
import json

import pytest

from scripts.repair_journal_clock import repair_file, repair_payload

SERVER_OFFSET = 2.0
HOST_OFFSET = 1.0

# True instants behind the default fixture.
ENTRY_SERVER = "2026-11-04T03:12:17"
ENTRY_UTC = "2026-11-04T01:12:17"
EXIT_SERVER = "2026-11-04T03:42:17"
EXIT_UTC = "2026-11-04T01:42:17"


def _legacy_record(
    *,
    trade_id="position:1001",
    entry_time="2026-11-04T04:12:17",   # server 03:12 + host 1h
    exit_time="2026-11-04T02:42:17",    # host clock -> server 03:42
    created_at="2026-11-04T02:12:17",
    deal_based=False,
    status="closed",
):
    """One pre-migration record, in the exact legacy shape."""
    exit_block = {
        "time": exit_time,
        "price": 4010.0,
        "volume": 0,
        "reason": 0,
        "order": 1,
        "ticket": 900,
        "comment": "",
        "deal_count": 1 if deal_based else 0,
    }
    if deal_based:
        exit_block["deals"] = [{
            "ticket": 900, "order": 1, "position_id": 1001, "time": exit_time,
            "type": 1, "entry": 1, "reason": 0, "volume": 1.0, "price": 4010.0,
            "profit": 10.0, "commission": 0.0, "swap": 0.0, "fee": 0.0,
            "symbol": "XAUUSD", "comment": "", "magic": 0,
        }]
    return {
        "schema_version": 1,
        "trade_id": trade_id,
        "position_id": 1001,
        "ticket": 1001,
        "status": status,
        "symbol": "XAUUSD",
        "direction": "Buy",
        "entry_session": "london",
        "entry_killzone": "london_kz",
        "source": {"magic": 0, "comment": "", "strategy": None},
        "entry": {
            "time": entry_time,
            "price": 4000.0,
            "volume": 1.0,
            "stop_loss": 0.0,
            "take_profit": 0.0,
            "reason": None,
        },
        "exit": exit_block if status == "closed" else None,
        "account_identity": "PEPPERSTONEBS:1:Broker-Live",
        "result": {"outcome": "WIN", "net_profit": 10.0},
        "extremes": {},
        "time_in_state": {"last_observation_at": created_at},
        "observations": [{"at": created_at, "price": 4000.0}],
        "events": [
            {"type": "opened", "at": created_at},
            {"type": "closed", "at": exit_time},
        ] if status == "closed" else [{"type": "opened", "at": created_at}],
        "analysis": {"holding_time_seconds": 0.0},
        "created_at": created_at,
        "updated_at": created_at,
        "exit_session": "asia",
        "outcome": "WIN",
        "net_profit": 10.0,
        "entry_time": entry_time,
        "exit_time": exit_time if status == "closed" else None,
        "duration_seconds": 0.0,
    }


def _payload(*records):
    return {"schema_version": 1, "updated_at": "2026-11-16T03:49:48", "trades": list(records)}


def test_opening_deals_preserve_server_timestamp_but_do_not_prove_exit():
    legacy = _legacy_record(deal_based=True, exit_time=ENTRY_SERVER)
    legacy["exit"]["deals"][0]["entry"] = 0
    repaired, _ = _migrate(_payload(legacy))
    record = repaired["trades"][0]
    assert record["exit"]["time"] == ENTRY_SERVER
    assert record["exit"]["time_source"] == "migrated_unverified_deal"
    assert record["duration_source"] == "unverified"
    assert record["analysis"]["close_data_warning"] == "no_closing_deal"
    assert record["exit"]["deals"] == legacy["exit"]["deals"]


def _migrate(payload, *, apply=True, host=HOST_OFFSET, server=SERVER_OFFSET):
    return repair_payload(
        payload,
        apply=apply,
        server_offset_hours=server,
        host_offset_hours=host,
    )


# ------------------------------------------------------------------ dry run
def test_dry_run_reports_the_damage_and_leaves_the_payload_untouched():
    payload = _payload(_legacy_record())
    before = copy.deepcopy(payload)

    returned, report = _migrate(payload, apply=False)

    assert payload == before
    assert returned == before
    assert report == {
        "records": 1,
        "inverted_before": 1,
        "inverted_after": 1,
        "would_repair": 1,
        "repaired": 0,
        "clamped": 0,
        "skipped": 0,
        "backup_key": None,
    }


# --------------------------------------------------------------- the rebuild
def test_entry_and_exit_land_on_the_server_clock_with_a_utc_companion():
    payload = _payload(_legacy_record())

    repaired, report = _migrate(payload)
    record = repaired["trades"][0]

    assert record["entry"]["time"] == ENTRY_SERVER
    assert record["entry"]["time_utc"] == ENTRY_UTC + "+00:00"
    assert record["entry"]["time_source"] == "migrated"
    assert record["entry"]["server_utc_offset_hours"] == SERVER_OFFSET
    # The snapshot close was a host timestamp, so it takes the server shift.
    assert record["exit"]["time"] == EXIT_SERVER
    assert record["exit"]["time_utc"] == EXIT_UTC + "+00:00"
    assert record["exit"]["time_source"] == "migrated_snapshot"
    assert record["entry_time_utc"] == ENTRY_UTC + "+00:00"
    assert record["exit_time_utc"] == EXIT_UTC + "+00:00"
    assert record["duration_seconds"] == pytest.approx(1800.0)
    assert record["duration_source"] == "estimated"
    assert record["analysis"]["holding_time_seconds"] == pytest.approx(1800.0)
    assert report["repaired"] == 1
    assert report["clamped"] == 0
    assert report["inverted_before"] == 1
    assert report["inverted_after"] == 0


def test_a_deal_based_exit_is_already_server_clock_and_is_not_shifted_again():
    payload = _payload(_legacy_record(exit_time=EXIT_SERVER, deal_based=True))

    repaired, _ = _migrate(payload)
    record = repaired["trades"][0]

    assert record["exit"]["time"] == EXIT_SERVER
    assert record["exit"]["time_utc"] == EXIT_UTC + "+00:00"
    assert record["exit"]["time_source"] == "migrated_deal"
    assert record["duration_seconds"] == pytest.approx(1800.0)
    assert record["duration_source"] == "deals"


def test_a_deal_exit_before_the_entry_preserves_evidence_and_flags_duration():
    payload = _payload(_legacy_record(exit_time="2026-11-04T01:00:00", deal_based=True))

    repaired, report = _migrate(payload)
    record = repaired["trades"][0]

    assert record["exit"]["time"] == "2026-11-04T01:00:00"
    assert record["exit"]["time_utc"] == "2026-11-03T23:00:00+00:00"
    assert record["analysis"]["clock_warning"] == "exit_before_entry"
    assert record["duration_seconds"] == 0.0
    assert report["clamped"] == 1
    assert report["inverted_after"] == 1


def test_session_labels_are_recomputed_from_the_recovered_server_clock():
    # Host 09:30 -> server 08:30, the gap between the Asia close (08:00) and the
    # London open (09:00): off_hours, no killzone. Host 14:00 -> server 13:00.
    payload = _payload(_legacy_record(
        entry_time="2026-11-04T09:30:00",
        created_at="2026-11-04T07:30:00",
        exit_time="2026-11-04T12:00:00",
    ))

    repaired, _ = _migrate(payload)
    record = repaired["trades"][0]

    assert record["entry"]["time"] == "2026-11-04T08:30:00"
    assert record["entry_session"] == "off_hours"
    assert record["entry_killzone"] is None
    assert record["exit"]["time"] == "2026-11-04T13:00:00"
    assert record["exit_session"] == "london"


def test_the_close_event_follows_the_corrected_exit():
    payload = _payload(_legacy_record())

    repaired, _ = _migrate(payload)
    events = repaired["trades"][0]["events"]
    closed = next(item for item in events if item["type"] == "closed")

    assert closed["at"] == EXIT_SERVER


# -------------------------------------------------------------- idempotence
def test_a_record_written_by_the_current_writer_is_skipped():
    record = _legacy_record()
    record["entry"]["time_utc"] = ENTRY_UTC + "+00:00"
    record["entry"]["time_source"] = "epoch"
    record["exit"]["time_utc"] = EXIT_UTC + "+00:00"
    record["duration_source"] = "deals"
    payload = _payload(record)
    before = copy.deepcopy(payload)

    repaired, report = _migrate(payload)

    assert report["skipped"] == 1
    assert report["repaired"] == 0
    assert repaired["trades"][0] == before["trades"][0]


def test_running_the_migration_twice_changes_nothing_the_second_time():
    once, _ = _migrate(_payload(_legacy_record()))
    twice, report = _migrate(once)

    assert report["repaired"] == 0
    assert report["skipped"] == 1
    assert twice["trades"][0] == once["trades"][0]


# ------------------------------------------------------------ DST + open rows
def test_a_callable_host_offset_handles_a_dst_boundary_per_record():
    summer = _legacy_record(
        entry_time="2026-07-04T05:12:17",   # server 03:12 + host 2h
        created_at="2026-07-04T03:12:17",
        exit_time="2026-07-04T03:42:17",    # host clock; host == server in summer
    )
    winter = _legacy_record(
        trade_id="position:1002",
        entry_time="2026-11-04T04:12:17",   # server 03:12 + host 1h
        created_at="2026-11-04T02:12:17",
    )
    payload = _payload(summer, winter)

    def host_offset(local_dt):
        return 2.0 if local_dt.month in (6, 7, 8) else 1.0

    repaired, _ = _migrate(payload, host=host_offset)
    rows = repaired["trades"]

    assert rows[0]["entry"]["time"] == "2026-07-04T03:12:17"
    assert rows[0]["entry"]["time_utc"] == "2026-07-04T01:12:17+00:00"
    assert rows[0]["exit"]["time"] == "2026-07-04T03:42:17"
    assert rows[0]["duration_seconds"] == pytest.approx(1800.0)
    assert rows[1]["entry"]["time"] == ENTRY_SERVER
    assert rows[1]["entry_time_utc"] == ENTRY_UTC + "+00:00"


def test_an_open_record_keeps_its_entry_and_gets_a_utc_companion():
    payload = _payload(_legacy_record(status="open"))

    repaired, report = _migrate(payload)
    record = repaired["trades"][0]

    assert record["entry"]["time"] == ENTRY_SERVER
    assert record["entry"]["time_utc"] == ENTRY_UTC + "+00:00"
    assert record["exit"] is None
    assert record["duration_seconds"] is None
    assert report["repaired"] == 1


def test_a_record_without_an_entry_block_is_left_alone():
    broken = _legacy_record()
    broken["entry"] = None
    payload = _payload(broken)

    repaired, report = _migrate(payload)

    assert report["skipped"] == 1
    assert repaired["trades"][0]["entry"] is None


# --------------------------------------------------------------- host fields
def test_the_host_clock_fields_are_left_alone():
    payload = _payload(_legacy_record())

    repaired, _ = _migrate(payload)
    record = repaired["trades"][0]

    assert record["created_at"] == "2026-11-04T02:12:17"
    assert record["updated_at"] == "2026-11-04T02:12:17"
    assert record["observations"][0]["at"] == "2026-11-04T02:12:17"
    assert record["events"][0]["at"] == "2026-11-04T02:12:17"
    assert record["time_in_state"]["last_observation_at"] == "2026-11-04T02:12:17"


def test_the_payload_is_stamped_with_the_new_clock_schema():
    payload = _payload(_legacy_record())

    repaired, _ = _migrate(payload)

    assert repaired["schema_version"] == 1
    assert repaired["clock_schema_version"] == 2
    assert repaired["updated_at"] == "2026-11-16T03:49:48"


# ------------------------------------------------------------------- on disk
def test_apply_writes_a_backup_of_the_untouched_file(tmp_path):
    target = tmp_path / "trade_journal.json"
    original = _payload(_legacy_record())
    target.write_text(json.dumps(original), encoding="utf-8")

    report = repair_file(
        target, apply=True,
        server_offset_hours=SERVER_OFFSET, host_offset_hours=HOST_OFFSET,
    )

    backup = tmp_path / report["backup_key"]
    assert backup.exists()
    assert json.loads(backup.read_text(encoding="utf-8")) == original
    migrated = json.loads(target.read_text(encoding="utf-8"))
    assert migrated["trades"][0]["entry"]["time"] == ENTRY_SERVER
    assert migrated["clock_schema_version"] == 2


def test_dry_run_writes_nothing_at_all(tmp_path):
    target = tmp_path / "trade_journal.json"
    original = _payload(_legacy_record())
    target.write_text(json.dumps(original), encoding="utf-8")
    before = target.read_bytes()

    report = repair_file(
        target, apply=False,
        server_offset_hours=SERVER_OFFSET, host_offset_hours=HOST_OFFSET,
    )

    assert report["repaired"] == 0
    assert report["inverted_before"] == 1
    assert target.read_bytes() == before
    assert [p.name for p in tmp_path.iterdir()] == ["trade_journal.json"]


def test_cli_can_run_directly_without_pythonpath(tmp_path):
    import os
    from pathlib import Path
    import subprocess
    import sys

    target = tmp_path / "journal.json"
    target.write_text(json.dumps(_payload(_legacy_record())), encoding="utf-8")
    script = Path(__file__).resolve().parents[1] / "scripts/repair_journal_clock.py"
    env = {key: value for key, value in os.environ.items() if key != "PYTHONPATH"}
    result = subprocess.run(
        [sys.executable, str(script), "--path", str(target), "--host-offset", "1", "--server-offset", "2"],
        cwd=tmp_path, env=env, capture_output=True, text=True,
    )
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout)["would_repair"] == 1


def test_failed_offset_provider_aborts_without_writing(tmp_path):
    target = tmp_path / "journal.json"
    target.write_text(json.dumps(_payload(_legacy_record())), encoding="utf-8")
    original = target.read_bytes()

    def unavailable(moment):
        raise ValueError("offset unavailable")

    with pytest.raises(ValueError, match="offset unavailable"):
        repair_file(target, apply=True, host_offset_hours=unavailable)
    assert target.read_bytes() == original
    assert list(tmp_path.iterdir()) == [target]


def test_failed_atomic_replace_preserves_file_and_exact_backup(tmp_path, monkeypatch):
    import os

    target = tmp_path / "journal.json"
    target.write_text(json.dumps(_payload(_legacy_record()), indent=4), encoding="utf-8")
    original = target.read_bytes()

    def unavailable(source, destination):
        raise OSError("disk unavailable")

    monkeypatch.setattr(os, "replace", unavailable)
    with pytest.raises(OSError, match="disk unavailable"):
        repair_file(target, apply=True)
    assert target.read_bytes() == original
    backups = list(tmp_path.glob("journal_backup_*.json"))
    assert len(backups) == 1
    assert backups[0].read_bytes() == original
    assert not list(tmp_path.glob("*.tmp"))


def test_second_file_apply_is_noop_without_another_backup(tmp_path):
    target = tmp_path / "journal.json"
    target.write_text(json.dumps(_payload(_legacy_record())), encoding="utf-8")
    repair_file(target, apply=True)
    before = target.read_bytes()
    report = repair_file(target, apply=True)
    assert report["backup_key"] is None
    assert target.read_bytes() == before
    assert len(list(tmp_path.glob("journal_backup_*.json"))) == 1
