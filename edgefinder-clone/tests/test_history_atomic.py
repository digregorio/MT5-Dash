"""Atomic, concurrent, and corruption-isolating tests for the durable store."""
import json
import threading
from concurrent.futures import ThreadPoolExecutor

import pytest

from data import history as history_store


@pytest.fixture
def isolated_store(tmp_path, monkeypatch):
    monkeypatch.setattr(history_store, "_HISTORY_DIR", tmp_path / "score_history")
    monkeypatch.setattr(history_store, "_DAILY_DIR", tmp_path / "daily_bars")
    monkeypatch.setattr(history_store, "_PCR_DIR", tmp_path / "pcr_history")
    monkeypatch.setattr(history_store, "_CACHE_LOCK", threading.Lock())
    monkeypatch.setattr(history_store, "_PAYLOAD_CACHE", {})
    monkeypatch.setattr(history_store, "_SAMPLE_CACHE", {})
    monkeypatch.setattr(history_store, "_PCR_CACHE", {})
    history_store.reset_daily_caches()
    return tmp_path


def _write_corrupt(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def test_save_daily_bars_atomic_no_tmp_orphans_on_success(tmp_path, isolated_store):
    monkeypatch_tmp = tmp_path
    history_store.save_daily_bars("XAUUSD", [{"date": "2026-09-01", "close": 1.0}], source="provider")
    tmps = list((tmp_path / "daily_bars").parent.glob("*.tmp")) + list((tmp_path / "daily_bars").glob("*.tmp"))
    assert tmps == []


def test_save_daily_bars_atomic_recovers_corrupt_file(tmp_path, isolated_store):
    ddir = tmp_path / "daily_bars"
    path = ddir / "XAUUSD.json"
    _write_corrupt(path, "{bad json")
    with pytest.raises(ValueError, match="unreadable"):
        history_store.save_daily_bars("XAUUSD", [{"date": "2026-09-02", "close": 2.0}], source="provider")
    assert path.read_text(encoding="utf-8") == "{bad json"


def test_save_pcr_point_live_row_wins_over_fixture(tmp_path, isolated_store):
    pdir = tmp_path / "pcr_history"
    history_store.save_pcr_point("XAUUSD", {"date": "2026-09-01", "put_volume": 5, "call_volume": 9}, source="provider")
    history_store.save_pcr_point("XAUUSD", {"date": "2026-09-01", "put_volume": 1, "call_volume": 1}, source="fixture")
    rows = json.loads((pdir / "XAUUSD.json").read_text())["series"]
    assert rows[0]["put_volume"] == 5


def test_concurrent_save_pcr_points_all_survive(tmp_path, isolated_store):
    pdir = tmp_path / "pcr_history"
    days = [f"2026-09-{d:02d}" for d in range(1, 21)]
    with ThreadPoolExecutor(max_workers=8) as pool:
        list(pool.map(
            lambda day: history_store.save_pcr_point("XAUUSD", {"date": day, "put_volume": 1, "call_volume": 1}, source="provider"),
            days,
        ))
    rows = json.loads((pdir / "XAUUSD.json").read_text())["series"]
    assert len(rows) == 20
    assert {row["date"] for row in rows} == set(days)
