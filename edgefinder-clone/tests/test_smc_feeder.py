"""Phase 8 intraday bar feed: merge semantics, fixture seeding, CLI sweep."""
from __future__ import annotations

import json

import pytest

import config
from jobs import smc_feeder


@pytest.fixture
def isolated_smc_store(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "STORE_DIR", str(tmp_path / "store"))
    monkeypatch.setattr(config, "EF_SMC_MODE", "fixture")
    return tmp_path / "store"


def _bar(ts: str, close: float) -> dict:
    return {"timestamp": ts, "open": close, "high": close, "low": close,
            "close": close, "volume": 1}


def test_save_merges_by_timestamp_and_never_shrinks(isolated_smc_store):
    smc_feeder.save_smc_bars("XAUUSD", "15M", [_bar("2026-10-01T00:00:00+00:00", 1.0),
                                               _bar("2026-10-01T00:15:00+00:00", 2.0)],
                             source="a", status="live")
    # A short incoming fetch (one new bar + one updated) must keep history.
    smc_feeder.save_smc_bars("XAUUSD", "15M", [_bar("2026-10-01T00:15:00+00:00", 9.0),
                                               _bar("2026-10-01T00:30:00+00:00", 3.0)],
                             source="b", status="live")
    payload = smc_feeder.load_smc_bars("XAUUSD", "15M")
    assert [row["close"] for row in payload["records"]] == [1.0, 9.0, 3.0]
    assert payload["record_count"] == 3
    # Atomic write: no temp orphans next to the payload.
    cell_dir = isolated_smc_store / "smc_bars" / "XAUUSD"
    assert list(cell_dir.glob("*.tmp")) == []


def test_load_returns_none_for_missing_or_corrupt(isolated_smc_store):
    assert smc_feeder.load_smc_bars("EURUSD", "1H") is None
    cell = isolated_smc_store / "smc_bars" / "EURUSD"
    cell.mkdir(parents=True)
    (cell / "1H.json").write_text("{bad json", encoding="utf-8")
    assert smc_feeder.load_smc_bars("EURUSD", "1H") is None


def test_fixture_sweep_seeds_every_configured_cell(isolated_smc_store, monkeypatch):
    monkeypatch.setattr(config, "INTRA_DAY_SYMBOLS", ["XAUUSD", "NAS100"])
    monkeypatch.setattr(config, "INTRA_DAY_TIMEFRAMES", ["15M", "4H"])
    result = smc_feeder.sweep()
    assert result == {"mode": "fixture", "stored": 4, "failed": 0,
                      "requested": 4}
    payload = smc_feeder.load_smc_bars("XAUUSD", "4H")
    assert payload["status"] == "fixture"
    assert payload["timeframe"] == "4H"
    assert payload["record_count"] >= 60
    # Bars ascend and carry OHLC.
    stamps = [row["timestamp"] for row in payload["records"]]
    assert stamps == sorted(stamps)
    assert all({"open", "high", "low", "close"} <= set(row) for row in payload["records"])


def test_sweep_collects_failures_without_aborting(isolated_smc_store, monkeypatch):
    monkeypatch.setattr(config, "INTRA_DAY_SYMBOLS", ["XAUUSD", "NOTAREAL"])
    result = smc_feeder.sweep(timeframes=["15M"])
    assert result["stored"] == 1
    assert result["failed"] == 1
    assert any("NOTAREAL" in err for err in result["errors"])
    assert smc_feeder.load_smc_bars("XAUUSD", "15M") is not None


def test_worker_registers_smc_job_when_enabled(monkeypatch):
    from jobs import refresh_worker

    monkeypatch.setattr(config, "INTRA_DAY_ENABLED", True)
    monkeypatch.setattr(config, "EF_SMC_MODE", "")
    jobs = {job.name: job for job in refresh_worker.build_jobs()}
    assert "smc-bars" in jobs
    assert jobs["smc-bars"].enabled
    monkeypatch.setattr(config, "INTRA_DAY_ENABLED", False)
    jobs = {job.name: job for job in refresh_worker.build_jobs()}
    assert not jobs["smc-bars"].enabled
