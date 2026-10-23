"""Tests: COT Disaggregated (managed money), Trends/Velocity, daily persistence job.

No network access in tests: CFTC datasets are exercised against recorded
payload shapes and injected fakes.
"""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

import api.enrichment_service as enrichment_service
from api.main import app
from core.protocols import ProviderError
from data import history as history_store

client = TestClient(app)
UTC = timezone.utc


# --- Disaggregated adapter -------------------------------------------------------

def _disagg_rows():
    """Recorded shape from the live Disaggregated Futures-Only dataset."""
    rows = []
    for index in range(3):
        rows.append({
            "cftc_contract_market_code": "088691",
            "market_and_exchange_names": "GOLD - COMMODITY EXCHANGE INC.",
            "report_date_as_yyyy_mm_dd": f"2026-08-{26 - index:02d}",
            "open_interest_all": "415196",
            "prod_merc_positions_long": "17444",
            "swap_positions_long_all": "17798",
            "m_money_positions_long_all": str(149721 + index * 500),
            "m_money_positions_short_all": "12950",
            "m_money_positions_spread": "27264",
            "other_rept_positions_long": "110764",
        })
    return rows


def test_disagg_adapter_requires_mapping():
    adapter = enrichment_service.DisaggregatedCotAdapter()
    with pytest.raises(ProviderError) as excinfo:
        adapter.fetch("NOTMAPPED")
    assert excinfo.value.code == "unmapped_symbol"


def test_disagg_adapter_parses_recorded_payload():
    adapter = enrichment_service.DisaggregatedCotAdapter()
    with patch("providers.cot.urllib.request.urlopen") as fake_open:
        fake_open.return_value.__enter__.return_value.read.return_value = json.dumps(_disagg_rows()).encode()
        payload = adapter.fetch("XAUUSD", report_count=3)
    assert payload["source"] == "CFTC Disaggregated Futures-Only"
    assert payload["reports"][0]["managed_money_long"] == 149721
    assert payload["reports"][0]["net_managed_money"] == 136771  # 149721 - 12950
    assert payload["reports"][0]["managed_money_spread"] == 27264  # kept separate
    assert payload["reports"][0]["mm_long_share_pct"] == pytest.approx(36.06, abs=0.05)


def test_disagg_adapter_flags_schema_changes():
    adapter = enrichment_service.DisaggregatedCotAdapter()
    with patch("providers.cot.urllib.request.urlopen") as fake_open:
        fake_open.return_value.__enter__.return_value.read.return_value = json.dumps([{"oops": 1}]).encode()
        with pytest.raises(ProviderError) as excinfo:
            adapter.fetch("XAUUSD")
    assert excinfo.value.code == "schema_error"


# --- Disaggregated service ---------------------------------------------------------

def test_disagg_service_serves_labeled_fixture(monkeypatch):
    monkeypatch.setattr(enrichment_service, "_DISAGG", None)
    monkeypatch.setattr(enrichment_service, "_DISAGG_PROBE_OK", False)
    payload = enrichment_service.get_cot_disaggregated("XAUUSD", report_count=8)
    assert payload["status"] == "fixture"
    assert payload["mapping_confirmed"] is False
    assert payload["source"] == "CFTC Disaggregated Futures-Only"
    assert len(payload["reports"]) == 8


def test_disagg_service_uses_adapter_when_available(monkeypatch):
    class FakeAdapter:
        def fetch(self, symbol, report_count):
            return {"symbol": symbol, "cftc_code": "088691", "contract_name": "GOLD",
                    "source": "CFTC Disaggregated Futures-Only", "retrieved_at": "2026-09-09T00:00:00+00:00",
                    "reports": [{"report_date": "2026-09-01", "contract": "GOLD", "cftc_code": "088691",
                                 "open_interest": 415196, "managed_money_long": 149721, "managed_money_short": 12950,
                                 "managed_money_spread": 27264, "net_managed_money": 136771, "net_change_pct": None,
                                 "mm_long_share_pct": 36.06, "producer_long": 17444, "swap_long": 17798,
                                 "other_long": 110764}]}

    monkeypatch.setattr(enrichment_service, "_disagg_adapter", lambda: FakeAdapter())
    payload = enrichment_service.get_cot_disaggregated("XAUUSD")
    assert payload["status"] == "live"
    assert payload["mapping_confirmed"] is True


def test_disagg_endpoint_rejects_unmapped_symbol():
    # A catalog instrument the CFTC report does not cover is refused, not
    # silently paired with a related contract.
    assert client.get("/api/cot/US30/disaggregated").status_code == 404
    assert client.get("/api/cot/NOTACONTRACT/disaggregated").status_code == 404


def test_disagg_endpoint_contract():
    monkeypatch_target = "api.enrichment_service._DISAGG_PROBE_OK"
    with patch(monkeypatch_target, False):
        response = client.get("/api/cot/XAUUSD/disaggregated?report_count=6")
    assert response.status_code == 200
    body = response.json()
    assert body["source"] == "CFTC Disaggregated Futures-Only"
    assert len(body["reports"]) == 6
    for report in body["reports"]:
        assert report["managed_money_spread"] >= 0


# --- Trends / Velocity --------------------------------------------------------------

def test_cot_trends_derives_extremes_and_wow(monkeypatch):
    monkeypatch.setattr(enrichment_service, "_DISAGG", None)
    monkeypatch.setattr(enrichment_service, "_DISAGG_PROBE_OK", False)
    trends = enrichment_service.get_cot_trends("XAUUSD", report_count=10)
    assert trends["status"] == "fixture"
    assert trends["net_latest"] == trends["series"][0]["net_managed_money"]
    assert trends["net_wow_delta"] == trends["series"][0]["net_managed_money"] - trends["series"][1]["net_managed_money"]
    assert trends["net_range"] == trends["net_max"] - trends["net_min"]
    assert trends["trend_direction"] in {"rising", "falling", "unknown"}


def test_cot_velocity_weekly_deltas_and_smoothing(monkeypatch):
    monkeypatch.setattr(enrichment_service, "_DISAGG", None)
    monkeypatch.setattr(enrichment_service, "_DISAGG_PROBE_OK", False)
    velocity = enrichment_service.get_cot_velocity("XAUUSD", report_count=8)
    deltas = [point["delta"] for point in velocity["series"]]
    assert len(deltas) == 7  # 8 reports -> 7 weekly changes
    assert velocity["latest_weekly_delta"] == deltas[0]
    assert velocity["smoothed_4w_delta"] == round(sum(deltas[:4]) / 4)
    assert velocity["max_abs_weekly_delta"] == max(abs(delta) for delta in deltas)
    assert velocity["velocity_direction"] in {"accelerating_long", "accelerating_short", "decelerating"}


def test_trends_and_velocity_endpoints():
    ok = client.get("/api/cot/XAUUSD/trends")
    assert ok.status_code == 200
    assert "derivation_note" in ok.json()
    ok = client.get("/api/cot/XAUUSD/velocity")
    assert ok.status_code == 200
    assert ok.json()["smoothed_4w_delta"] is not None


# --- Daily persistence job -----------------------------------------------------------

def test_save_daily_bars_merges_and_labels_source(tmp_path, monkeypatch):
    monkeypatch.setattr(history_store, "_DAILY_DIR", tmp_path / "daily_bars")
    day = datetime(2026, 9, 1, tzinfo=UTC)
    bars = [{"date": (day + timedelta(days=index)).date().isoformat(), "open": 1, "high": 2, "low": 0.5, "close": 1.5, "volume": 10} for index in range(5)]
    assert history_store.save_daily_bars("XAUUSD", bars, source="provider") == 5
    updated = [bars[0] | {"close": 9.9}]
    history_store.save_daily_bars("XAUUSD", updated, source="provider")
    stored = history_store.load_daily_bars("XAUUSD")
    assert len(stored) == 5  # merged, not appended
    assert stored[0]["close"] == 9.9  # newer wins
    assert (tmp_path / "daily_bars" / "XAUUSD.json").exists()


def test_daily_sample_prefers_store_then_cache(tmp_path, monkeypatch):
    monkeypatch.setattr(history_store, "_DAILY_DIR", tmp_path / "daily_bars")
    monkeypatch.setattr("data.store._LAST_GOOD_DIR", tmp_path / "cache")  # isolate real cache
    assert history_store.daily_sample("XAUUSD") is None  # nothing stored
    day = datetime(2026, 9, 1, tzinfo=UTC)
    bars = [{"date": (day + timedelta(days=index)).date().isoformat(), "open": 1, "high": 2, "low": 0.5, "close": 1.5, "volume": 10} for index in range(35)]
    history_store.save_daily_bars("XAUUSD", bars, source="fixture_seed")
    sample = history_store.daily_sample("XAUUSD")
    assert sample is not None and len(sample["rows"]) == 35
    assert sample["source"] == "fixture_seed"  # label travels


def test_persist_job_run_fixture_seeds_store(tmp_path, monkeypatch):
    monkeypatch.setattr(history_store, "_DAILY_DIR", tmp_path / "daily_bars")
    monkeypatch.setattr(history_store, "_HISTORY_DIR", tmp_path / "score_history")
    # The COT snapshots and the ingest log are STORE_DIR-owned: redirect it too,
    # or every suite run regraves data/store/cot_history/*_XAUUSD.json and appends
    # a fixture_seed line to the real data/store/ingest_log.jsonl (one source of
    # truth: a test never writes the store the product reads).
    monkeypatch.setenv("STORE_DIR", str(tmp_path))
    monkeypatch.setattr(history_store, "_PCR_DIR", tmp_path / "pcr_history")
    import jobs.persist_daily as job

    summary = job.run("XAUUSD", points=40, fixture=True)
    assert summary["ok"] is True
    assert summary["source"] == "fixture_seed"
    assert summary["stored_rows"] == 40
    # The seed lands in the redirected store — including the COT snapshots and
    # the job log that used to escape into the real one.
    assert (tmp_path / "cot_history" / "legacy_XAUUSD.json").exists()
    assert (tmp_path / "cot_history" / "disaggregated_XAUUSD.json").exists()
    assert (tmp_path / "ingest_log.jsonl").exists()


def test_persist_job_skips_without_provider(tmp_path, monkeypatch):
    monkeypatch.setattr(history_store, "_DAILY_DIR", tmp_path / "daily_bars")
    import jobs.persist_daily as job

    summary = job.run("XAUUSD", points=30, fixture=False)  # no key in tests
    assert summary["ok"] is False
    assert summary["reason"] == "provider_disabled_or_failed"


def test_seasonality_status_follows_sample_source(tmp_path, monkeypatch):
    monkeypatch.setattr(history_store, "_DAILY_DIR", tmp_path / "daily_bars")
    day = datetime(2026, 8, 1, tzinfo=UTC)
    bars = [{"date": (day + timedelta(days=index)).date().isoformat(), "open": 2400, "high": 2410, "low": 2390, "close": 2400 + index, "volume": 100} for index in range(40)]
    history_store.save_daily_bars("XAUUSD", bars, source="fixture_seed")
    payload = enrichment_service.get_seasonality("XAUUSD")
    assert payload["status"] == "fixture"  # fixture_seed never earns 'live'
    assert "fixture_seed" in payload["source_detail"]
