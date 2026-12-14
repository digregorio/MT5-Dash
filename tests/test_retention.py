"""Retention contract (Phase 4): 7 days for alerts/commands_audit only.

- ICT_RETENTION_DAYS default is 7; 0/invalid falls back to 7 with a visible
  ERROR (never silently to 90).
- prune_retention never runs VACUUM and never touches snapshots.
- IDEA_* alert keys stay deduplicated even after their row is pruned
  (alert_keys_seen), while recurring non-IDEA alerts may fire again.
- Every configured cooldown stays below the retention window, so
  last_alert_at cooldowns cannot be cut short by the prune.
"""
import logging
import os
import time
from datetime import datetime, timedelta

import config
from services.ict import alert_worker
from services.storage.sqlite_store import SQLiteStore


def _iso(days_ago: float) -> str:
    return (datetime.now() - timedelta(days=days_ago)).isoformat(timespec="seconds")


def _alert(store, key, type_, days_ago=0.0):
    return store.append_alert({
        "alert_key": key, "type": type_, "severity": "info", "symbol": "XAUUSD",
        "created_at": _iso(days_ago),
    })


# ---------------------------------------------------------------- retention days

def test_retention_days_defaults_and_fallbacks(monkeypatch, caplog):
    monkeypatch.setattr(config, "ICT_RETENTION_DAYS", 7, raising=False)
    assert alert_worker.retention_days() == 7
    monkeypatch.setattr(config, "ICT_RETENTION_DAYS", 30, raising=False)
    assert alert_worker.retention_days() == 30
    monkeypatch.delattr(config, "ICT_RETENTION_DAYS", raising=False)
    assert alert_worker.retention_days() == 7
    monkeypatch.setattr(config, "ICT_RETENTION_DAYS", 0, raising=False)
    with caplog.at_level(logging.ERROR):
        assert alert_worker.retention_days() == 7
    assert "ICT_RETENTION_DAYS" in caplog.text
    monkeypatch.setattr(config, "ICT_RETENTION_DAYS", "abc", raising=False)
    assert alert_worker.retention_days() == 7
    assert config.ICT_RETENTION_DAYS in (0, "abc")  # untouched module attr


def test_config_default_retention_is_seven_days():
    assert alert_worker.retention_days() == 7
    assert config.ICT_RETENTION_DAYS == 7


# ---------------------------------------------------------------- prune behavior

def test_prune_deletes_only_expired_alerts_and_audit_never_snapshots(tmp_path, monkeypatch):
    import services.storage.sqlite_store as sqlite_module

    store = SQLiteStore(tmp_path / "ops.sqlite")
    _alert(store, "old", "PRICE_X", days_ago=8)
    _alert(store, "new", "PRICE_Y", days_ago=6)
    store._write(
        "INSERT INTO commands_audit(action, created_at, payload) VALUES (?,?,?)",
        ("CLOSE_ALL", _iso(8), "{}"),
    )
    store._write(
        "INSERT INTO commands_audit(action, created_at, payload) VALUES (?,?,?)",
        ("CLOSE_ALL", _iso(6), "{}"),
    )
    for i in range(3):
        store.append_snapshot({"timestamp": _iso(30), "profit": i, "positions": []})
    before = store._rows("SELECT COUNT(*) AS n FROM snapshots")[0]["n"]

    # Spy on connections to prove no VACUUM runs during the prune.
    statements = []
    real_connect = store._connect

    class SpyConn:
        def __init__(self, conn):
            self._conn = conn

        def execute(self, sql, params=()):
            statements.append(sql)
            return self._conn.execute(sql, params)

        def close(self):
            self._conn.close()

        def __getattr__(self, name):
            return getattr(self._conn, name)

    monkeypatch.setattr(store, "_connect", lambda: SpyConn(real_connect()))
    out = store.prune_retention(days=7)

    assert out["alerts"] == 1 and out["commands_audit"] == 1
    assert store.last_alert_at("old") is None
    assert store.last_alert_at("new") is not None
    assert store._rows("SELECT COUNT(*) AS n FROM snapshots")[0]["n"] == before
    assert not any(sql.strip().upper().startswith("VACUUM") for sql in statements)


def test_prune_removes_only_expired_jsonl(tmp_path, monkeypatch):
    import config as cfg

    ict_dir = tmp_path / "ict"
    ict_dir.mkdir()
    old = ict_dir / "alerts-20260101.v1.jsonl"
    new = ict_dir / "alerts-20261210.v1.jsonl"
    old.write_text("{}\n", encoding="utf-8")
    new.write_text("{}\n", encoding="utf-8")
    now = time.time()
    os.utime(old, (now - 8 * 86400, now - 8 * 86400))
    os.utime(new, (now - 6 * 86400, now - 6 * 86400))
    monkeypatch.setattr(cfg, "DATA_DIR", tmp_path, raising=False)

    store = SQLiteStore(tmp_path / "ops.sqlite")
    store.prune_retention(days=7)
    assert not old.exists()
    assert new.exists()


# ---------------------------------------------------------------- IDEA dedupe

def test_idea_key_stays_deduplicated_after_prune(tmp_path):
    store = SQLiteStore(tmp_path / "ops.sqlite")
    assert _alert(store, "idea:1:IDEA_ARMED", "IDEA_ARMED") is True
    assert _alert(store, "idea:1:IDEA_ARMED", "IDEA_ARMED") is False
    # Age the row past retention and prune it away.
    store._write("UPDATE alerts SET created_at = ? WHERE alert_key = ?",
                 (_iso(8), "idea:1:IDEA_ARMED"))
    store.prune_retention(days=7)
    assert store.last_alert_at("idea:1:IDEA_ARMED") is None
    # Re-emission of the same transition must still be ignored.
    assert _alert(store, "idea:1:IDEA_ARMED", "IDEA_ARMED") is False


def test_non_idea_alert_may_recur_after_prune(tmp_path):
    store = SQLiteStore(tmp_path / "ops.sqlite")
    assert _alert(store, "price:1", "PRICE_X") is True
    store._write("UPDATE alerts SET created_at = ? WHERE alert_key = ?",
                 (_iso(8), "price:1"))
    store.prune_retention(days=7)
    assert _alert(store, "price:1", "PRICE_X") is True


def test_config_import_survives_invalid_retention_env():
    """I1: a typo in ICT_RETENTION_DAYS must not crash import config."""
    import subprocess
    import sys
    from pathlib import Path

    env = {**os.environ, "ICT_RETENTION_DAYS": "abc"}
    result = subprocess.run(
        [sys.executable, "-c", "import config; print(config.ICT_RETENTION_DAYS)"],
        capture_output=True, text=True, env=env,
        cwd=str(Path(__file__).resolve().parent.parent), timeout=60,
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "7"


def test_idea_batch_maintains_seen_keys(tmp_path):
    """I2: commit_idea_batch (the production IDEA path) must consult and
    maintain alert_keys_seen inside its transaction."""
    store = SQLiteStore(tmp_path / "ops.sqlite")
    idea = {
        "idea_id": "S1", "source": "live", "symbol": "GOLD", "canonical_symbol": "XAUUSD",
        "timeframe": "H1", "direction": "long", "state": "confirmada", "tracking": True,
        "detected_at": "2026-10-20T10:00:00", "entry_price": 100.0, "stop": 90.0, "tp": 120.0,
    }
    pair = (
        {"alert_key": "k1", "type": "IDEA_CONFIRMED", "symbol": "GOLD"},
        {"id": "S1:t1", "idea_id": "S1", "transition_key": "t1", "state": "confirmada", "status": "pending"},
    )
    assert store.commit_idea_batch(idea, [pair]) is True
    assert store._rows("SELECT COUNT(*) AS n FROM alert_keys_seen WHERE alert_key='k1'")[0]["n"] == 1
    # Age + prune the alert row and clear the outbox (archival), then the same
    # transition re-emitted must still be suppressed by the seen key.
    store._write("UPDATE alerts SET created_at = ? WHERE alert_key = 'k1'", (_iso(8),))
    store.prune_retention(days=7)
    store._write("DELETE FROM ict_outbox")
    assert store.last_alert_at("k1") is None
    alert2 = ({"alert_key": "k1", "type": "IDEA_CONFIRMED", "symbol": "GOLD"},
              {"id": "S1:t1b", "idea_id": "S1", "transition_key": "t1", "state": "confirmada", "status": "pending"})
    assert store.commit_idea_batch(idea, [alert2]) is True
    assert store.last_alert_at("k1") is None
    assert store._rows("SELECT COUNT(*) AS n FROM ict_outbox")[0]["n"] == 0


def test_append_alert_does_not_burn_key_when_insert_fails(tmp_path, monkeypatch):
    """I3: if the alerts insert fails, the IDEA key must not be consumed."""
    store = SQLiteStore(tmp_path / "ops.sqlite")
    real_write = store._write

    def failing(sql, params=()):
        if sql.startswith("INSERT OR IGNORE INTO alerts"):
            raise OSError("disk gone")
        return real_write(sql, params)

    monkeypatch.setattr(store, "_write", failing)
    with __import__("pytest").raises(OSError):
        store.append_alert({"alert_key": "k9", "type": "IDEA_ARMED", "symbol": "XAUUSD"})
    assert store._rows("SELECT COUNT(*) AS n FROM alert_keys_seen WHERE alert_key='k9'")[0]["n"] == 0


# ---------------------------------------------------------------- cooldowns

def test_all_cooldowns_fit_inside_retention_window():
    window = alert_worker.retention_days() * 86400
    offenders = []
    for name in dir(config):
        if "COOLDOWN" not in name:
            continue
        value = getattr(config, name)
        if isinstance(value, int) and value >= window:
            offenders.append(f"{name}={value}")
    assert not offenders, f"cooldowns exceeding retention window: {offenders}"
