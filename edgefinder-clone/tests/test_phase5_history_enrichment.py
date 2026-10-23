"""Phase 5 acceptance tests: history, seasonality, COT, derived views.

No network access happens in tests: CFTC is exercised against recorded
payloads and injected fakes; services are validated in labeled-fixture mode.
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


# --- Score history store ---------------------------------------------------------

def test_append_score_snapshot_writes_jsonl(tmp_path, monkeypatch):
    monkeypatch.setattr(history_store, "_HISTORY_DIR", tmp_path / "score_history")
    history_store.append_score_snapshot("XAUUSD", 4.2, datetime(2026, 9, 7, 14, 30, tzinfo=UTC))
    history_store.append_score_snapshot("XAUUSD", 5.0, datetime(2026, 9, 8, 14, 30, tzinfo=UTC))
    entries = history_store.read_score_history("XAUUSD")
    assert [entry["score"] for entry in entries] == [4.2, 5.0]


def test_append_once_dedupes_same_day_same_score(tmp_path, monkeypatch):
    monkeypatch.setattr(history_store, "_HISTORY_DIR", tmp_path / "score_history")
    moment = datetime(2026, 9, 7, 14, 30, tzinfo=UTC)
    assert history_store.append_score_snapshot_once("XAUUSD", 4.2, moment) is True
    assert history_store.append_score_snapshot_once("XAUUSD", 4.2, moment + timedelta(hours=1)) is False
    assert history_store.append_score_snapshot_once("XAUUSD", 5.0, moment) is True  # score change wins
    assert len(history_store.read_score_history("XAUUSD")) == 2


def test_score_history_service_prefers_stored_snapshots(tmp_path, monkeypatch):
    monkeypatch.setattr(history_store, "_HISTORY_DIR", tmp_path / "score_history")
    history_store.append_score_snapshot("XAUUSD", 2.5, datetime(2026, 9, 6, tzinfo=UTC))
    history_store.append_score_snapshot("XAUUSD", 3.5, datetime(2026, 9, 7, tzinfo=UTC))
    payload = enrichment_service.get_score_history("XAUUSD", points=10)
    assert payload["status"] == "live"
    assert payload["points"][-1]["score"] == 3.5


def test_score_history_service_serves_labeled_demo_series(tmp_path, monkeypatch):
    monkeypatch.setattr(history_store, "_HISTORY_DIR", tmp_path / "score_history")
    payload = enrichment_service.get_score_history("XAUUSD", points=20)
    assert payload["status"] == "fixture"
    assert len(payload["points"]) == 20
    assert all(-10 <= point["score"] <= 10 for point in payload["points"])


# --- Updates log ------------------------------------------------------------------

def test_updates_log_reads_ingest_log_newest_first(tmp_path):
    log_dir = tmp_path / "store"
    log_dir.mkdir()
    rows = [{"provider": "twelvedata", "symbol": "XAUUSD", "capability": "ohlcv", "record_count": 30, "status": "live", "retrieved_at": "2026-09-07T14:30:00+00:00"}]
    (log_dir / "ingest_log.jsonl").write_text(json.dumps(rows[0]) + "\n", encoding="utf-8")
    entries = history_store.read_updates_log(limit=10, log_dir=log_dir)
    assert entries[0]["provider"] == "twelvedata"


def test_updates_log_endpoint_handles_empty_log():
    response = client.get("/api/updates-log?limit=5")
    assert response.status_code == 200
    payload = response.json()
    assert payload["status"] in {"live", "missing"}


# --- Seasonality ------------------------------------------------------------------

def test_seasonality_returns_twelve_months_and_strongest(tmp_path, monkeypatch):
    # Isolate from any real store (the persistence job may have run on this
    # machine) and from the provider cache: seasonality must serve the labeled
    # fixture sample when no genuine provider-sourced bars exist.
    monkeypatch.setattr("data.history._DAILY_DIR", tmp_path / "daily")
    monkeypatch.setattr("data.store._LAST_GOOD_DIR", tmp_path / "cache")
    payload = enrichment_service.get_seasonality("XAUUSD")
    assert payload["status"] == "fixture"  # no stored bars in the isolated store
    assert len(payload["months"]) == 12
    assert payload["strongest_month"] is not None
    assert payload["method_note"].startswith("Fixture sample")


def test_seasonality_unknown_symbol_raises():
    with pytest.raises(KeyError):
        enrichment_service.get_seasonality("NOPE")


def test_seasonality_endpoint_contract(monkeypatch):
    import pathlib

    tmp_path = pathlib.Path("nonexistent-store")
    monkeypatch.setattr("data.history._DAILY_DIR", tmp_path / "daily")
    monkeypatch.setattr("data.store._LAST_GOOD_DIR", pathlib.Path("nonexistent-cache"))
    response = client.get("/api/seasonality/XAUUSD")
    assert response.status_code == 200
    body = response.json()
    assert body["symbol"] == "XAUUSD"
    assert len(body["months"]) == 12
    assert body["status"] == "fixture"


# --- COT adapter -------------------------------------------------------------------

def _cot_rows():
    """Recorded payload shape from the live Legacy Futures-Only dataset."""
    rows = []
    for index in range(3):
        rows.append({
            "cftc_contract_market_code": "088691",
            "market_and_exchange_names": "GOLD - COMMODITY EXCHANGE INC.",
            "report_date_as_yyyy_mm_dd": f"2026-08-{26 - index:02d}",
            "open_interest_all": "500000",
            "comm_positions_long_all": "215000",
            "noncomm_positions_long_all": str(128000 + index * 1000),
            "noncomm_positions_short_all": "92000",
        })
    return rows


def test_cot_adapter_requires_mapping():
    adapter = enrichment_service.CotAdapter()
    with pytest.raises(ProviderError) as excinfo:
        adapter.fetch("NOTMAPPED")
    assert excinfo.value.code == "unmapped_symbol"


def test_cot_adapter_parses_recorded_payload():
    adapter = enrichment_service.CotAdapter()
    with patch("providers.cot.urllib.request.urlopen") as fake_open:
        fake_open.return_value.__enter__.return_value.read.return_value = json.dumps(_cot_rows()).encode()
        payload = adapter.fetch("XAUUSD", report_count=3)
    assert payload["cftc_code"] == "088691"
    assert payload["contract_name"] == "GOLD - COMMODITY EXCHANGE INC."
    assert payload["reports"][0]["net_noncommercial"] == 36000  # 128000 - 92000
    # Rows arrive newest-first, so the newest row is measured against the week
    # that *precedes* it (reports[1]), not against the row after it.
    assert payload["reports"][0]["net_change_pct"] == -2.7   # (36000 - 37000) / 37000
    assert payload["reports"][1]["net_change_pct"] == -2.63  # (37000 - 38000) / 38000
    assert payload["reports"][2]["net_change_pct"] is None   # oldest row has no previous


def test_cot_adapter_flags_schema_changes():
    adapter = enrichment_service.CotAdapter()
    with patch("providers.cot.urllib.request.urlopen") as fake_open:
        fake_open.return_value.__enter__.return_value.read.return_value = json.dumps([{"unexpected": "row"}]).encode()
        with pytest.raises(ProviderError) as excinfo:
            adapter.fetch("XAUUSD")
    assert excinfo.value.code == "schema_error"


# --- COT service --------------------------------------------------------------------

def test_cot_service_serves_labeled_fixture_on_provider_failure(monkeypatch):
    # The suite-level frozen COT book (D-53) answers before this chain; this
    # test drives the chain itself, so the freeze stands down for its scope.
    monkeypatch.setattr(enrichment_service, "_FROZEN_COT", None)
    monkeypatch.setattr(enrichment_service, "_COT", None)
    monkeypatch.setattr(enrichment_service, "_COT_PROBE_OK", False)  # offline mode
    # Provider *and* on-disk history unavailable: otherwise the stored print is
    # the honest answer and the fixture path is not reached at all.
    monkeypatch.setattr(enrichment_service, "_stored_cot_history", lambda *a, **k: None)
    payload = enrichment_service.get_cot_history("XAUUSD", report_count=8)
    assert payload["status"] == "fixture"
    assert payload["mapping_confirmed"] is False
    assert len(payload["reports"]) == 8


def test_cot_service_uses_adapter_when_available(monkeypatch):
    # Same as above: the frozen book must not answer for the adapter path.
    monkeypatch.setattr(enrichment_service, "_FROZEN_COT", None)

    class FakeAdapter:
        def fetch(self, symbol, report_count):
            return {
                "symbol": symbol, "cftc_code": "088691", "contract_name": "GOLD - COMMODITY EXCHANGE INC.",
                "retrieved_at": "2026-09-09T00:00:00+00:00", "reports": [],
            }

    monkeypatch.setattr(enrichment_service, "_cot_adapter", lambda: FakeAdapter())
    payload = enrichment_service.get_cot_history("XAUUSD", report_count=4)
    assert payload["status"] == "live"
    assert payload["mapping_confirmed"] is True
    assert payload["license_scope"] == "public-government-data"


def test_cot_endpoints_reject_unmapped_symbol():
    # US30 is a real catalog instrument, but the CFTC legacy report carries no
    # Dow Jones contract: the endpoint must say "unmapped" rather than borrow a
    # sibling contract, and an unknown symbol must be refused the same way.
    assert client.get("/api/cot/US30/history").status_code == 404
    assert client.get("/api/cot/US30/latest").status_code == 404
    assert client.get("/api/cot/NOTACONTRACT/history").status_code == 404


def test_cot_history_endpoint_contract():
    response = client.get("/api/cot/XAUUSD/history?report_count=6")
    assert response.status_code == 200
    body = response.json()
    assert body["symbol"] == "XAUUSD"
    assert len(body["reports"]) == 6
    for report in body["reports"]:
        assert report["cftc_code"] == "088691"


def test_cot_probe_gates_adapter(monkeypatch):
    enrichment_service.reset_cot_state()
    monkeypatch.setattr("providers.cot.probe_cot_availability", lambda code: {})
    assert enrichment_service._cot_adapter() is None  # empty probe -> offline
    enrichment_service.reset_cot_state()
    monkeypatch.setattr("providers.cot.probe_cot_availability", lambda code: {"cftc_contract_market_code": code})
    assert enrichment_service._cot_adapter() is not None
    enrichment_service.reset_cot_state()


# --- Derived heatmaps / real yield / carry -------------------------------------------

def test_market_heatmap_derives_momentum_and_volatility():
    payload = enrichment_service.get_market_heatmap("XAUUSD", points=90)
    assert payload["status"] == "fixture"
    assert len(payload["momentum_rows"]) == 2
    for row in payload["momentum_rows"] + payload["volatility_rows"]:
        for cell in row["cells"]:
            assert -1.0 <= cell["normalized"] <= 1.0
    assert payload["volatility_rows"][0]["cells"][0]["value"] > 0


def test_real_yield_pairs_only_complete_periods():
    payload = enrichment_service.get_real_yield_history(points=30)
    assert payload["status"] in {"fixture", "partial", "live"}
    for point in payload["points"]:
        assert abs((point["nominal"] - point["breakeven"]) - point["real_yield"]) < 0.001
    assert payload["derived_from"] == ["DGS10", "T10YIE"]


def test_real_yield_endpoint():
    response = client.get("/api/real-yield/US10Y?points=20")
    assert response.status_code == 200
    body = response.json()
    assert body["series_id"] == "REAL10Y_DERIVED"


def test_carry_scanner_sorts_by_carry_and_flags_fixture():
    payload = enrichment_service.get_carry_scanner()
    carries = [row["carry_pct"] for row in payload["rows"]]
    assert carries == sorted(carries)
    assert payload["status"] == "fixture"
    assert payload["rows"][0]["symbol"] == "GBPUSD"  # lowest carry (0.125)
    assert payload["rows"][-1]["carry_pct"] == max(carries)  # zero-yield assets (gold, CHF) top the list


def test_carry_endpoint():
    response = client.get("/api/carry-scanner")
    assert response.status_code == 200
    assert response.json()["status"] == "fixture"


def test_score_history_endpoint_returns_contract():
    response = client.get("/api/assets/XAUUSD/score-history?points=10")
    assert response.status_code == 200
    body = response.json()
    assert body["symbol"] == "XAUUSD"
    # The endpoint persists one real snapshot; on a fresh store that means a
    # single live point (demo fixture series only appears with no snapshots).
    assert body["status"] in {"live", "fixture"}
    assert 1 <= len(body["points"]) <= 10
