"""Phase 4 acceptance tests: macro series, heatmap, calendar, provider errors.

No network access happens in tests: FRED is exercised against recorded
payloads and injected fakes; the API is validated in labeled-fixture mode.
"""
from __future__ import annotations

import json
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

import api.macro_service as macro_service
from api.main import app
from core.macro_protocols import MacroObservation, MacroRequest, MacroResult
from core.protocols import ProviderError, utcnow
from providers.fred import SERIES_CATALOG, FredAdapter

client = TestClient(app)

UTC = __import__("datetime").timezone.utc


def _macro_result(series_id: str = "DGS10", points: int = 3) -> MacroResult:
    meta = SERIES_CATALOG[series_id]
    now = utcnow()
    records = tuple(
        MacroObservation(
            series_id=series_id,
            timestamp=__import__("datetime").datetime(2026, 9, 1 + index, tzinfo=UTC),
            value=4.0 + index * 0.1,
            unit=meta["unit"],
            release_at=__import__("datetime").datetime(2026, 9, 2 + index, tzinfo=UTC),
        )
        for index in range(points)
    )
    return MacroResult(
        series_id=series_id,
        label=meta["label"],
        unit=meta["unit"],
        frequency=meta["frequency"],
        records=records,
        source=f"FRED ({series_id})",
        observed_at=records[-1].timestamp,
        retrieved_at=now,
        status="live",
    )


# --- FRED adapter ---------------------------------------------------------------

def test_adapter_requires_api_key():
    with pytest.raises(ProviderError) as excinfo:
        FredAdapter(api_key="")
    assert excinfo.value.code == "missing_api_key"


def test_adapter_refuses_series_outside_approved_catalog():
    adapter = FredAdapter(api_key="test-key")
    with pytest.raises(ProviderError) as excinfo:
        adapter.fetch(MacroRequest(series_id="GDP_NOT_APPROVED"))
    assert excinfo.value.code == "invalid_series"


def test_adapter_parses_observations_and_skips_missing_values():
    adapter = FredAdapter(api_key="test-key")
    payload = {"observations": [
        {"date": "2026-09-01", "value": "4.08"},
        {"date": "2026-09-02", "value": "."},  # FRED missing marker
        {"date": "2026-09-03", "value": "4.10"},
    ]}
    with patch("providers.fred.urllib.request.urlopen") as fake_open:
        fake_open.return_value.__enter__.return_value.read.return_value = json.dumps(payload).encode()
        result = adapter.fetch(MacroRequest(series_id="DGS10"))
    assert result.status == "live"
    assert len(result.records) == 2
    assert result.records[-1].value == 4.10
    assert result.records[-1].timestamp.tzinfo is not None


def test_adapter_raises_documented_error_on_malformed_payload():
    adapter = FredAdapter(api_key="test-key")
    with patch("providers.fred.urllib.request.urlopen") as fake_open:
        fake_open.return_value.__enter__.return_value.read.return_value = json.dumps({"unexpected": True}).encode()
        with pytest.raises(ProviderError) as excinfo:
            adapter.fetch(MacroRequest(series_id="DGS10"))
    assert excinfo.value.code == "schema_error"


# --- Service: fixture fallback and rendering ------------------------------------

def test_service_serves_labeled_fixture_without_key(monkeypatch):
    monkeypatch.setattr(macro_service, "_FRED", None)
    monkeypatch.setattr(macro_service.config, "FRED_API_KEY", "")
    series = macro_service.get_series("DGS10", points=30)
    assert series["status"] == "fixture"
    assert any("fixture" in flag for flag in series["quality_flags"])
    assert len(series["records"]) == 30


def test_service_uses_provider_result_when_available(monkeypatch):
    fake = type("FakeFred", (), {"fetch": staticmethod(lambda request: _macro_result())})()
    monkeypatch.setattr(macro_service, "_fred", lambda: fake)
    series = macro_service.get_series("DGS10", points=3)
    assert series["status"] == "live"
    assert series["source"] == "FRED (DGS10)"
    assert series["records"][-1]["value"] == 4.2


def test_service_falls_back_to_fixture_on_provider_error(monkeypatch):
    def failing(request):
        raise ProviderError("network_error", "down")

    fake = type("FakeFred", (), {"fetch": staticmethod(failing)})()
    monkeypatch.setattr(macro_service, "_fred", lambda: fake)
    series = macro_service.get_series("DGS10", points=10)
    assert series["status"] == "fixture"


def test_macro_overview_derives_curve_without_lookahead(monkeypatch):
    monkeypatch.setattr(macro_service, "_FRED", None)
    monkeypatch.setattr(macro_service.config, "FRED_API_KEY", "")
    overview = macro_service.get_macro_overview()
    assert overview["regime"]["derived_from"] == ["DGS10", "DGS2"]
    assert -1.0 <= overview["regime"]["normalized_value"] <= 1.0
    assert len(overview["observations"]) == len(macro_service.US_HEATMAP_SERIES)


# --- Heatmap --------------------------------------------------------------------

def test_us_heatmap_shape_and_consensus_never_faked(monkeypatch):
    monkeypatch.setattr(macro_service, "_FRED", None)
    monkeypatch.setattr(macro_service.config, "FRED_API_KEY", "")
    heatmap = macro_service.get_us_heatmap(window=6)
    assert heatmap["region"] == "US"
    assert len(heatmap["rows"]) == len(macro_service.US_HEATMAP_SERIES)
    assert len(heatmap["periods"]) == 6
    for row in heatmap["rows"]:
        assert len(row["cells"]) == 6
        for cell in row["cells"]:
            assert -1.0 <= cell["normalized"] <= 1.0
            assert cell["forecast"] is None  # consensus is never faked
    assert "never faked" in heatmap["consensus_note"]


# --- API endpoints --------------------------------------------------------------

def test_macro_series_endpoint_serves_fixture_envelope():
    response = client.get("/api/macro/series/DGS10?points=15")
    assert response.status_code == 200
    series = response.json()["series"]
    assert series["series_id"] == "DGS10"
    assert series["status"] == "fixture"
    assert len(series["records"]) == 15


def test_macro_series_endpoint_rejects_unknown_series():
    response = client.get("/api/macro/series/NOT_A_SERIES")
    assert response.status_code == 404


def test_economic_heatmap_endpoint_regions():
    ok = client.get("/api/economic-heatmap/US?window=4")
    assert ok.status_code == 200
    assert ok.json()["region"] == "US"
    # Phase 5 wave 3: the approved multi-region set is served by the same contract.
    eu = client.get("/api/economic-heatmap/EU?window=4")
    assert eu.status_code == 200
    assert eu.json()["region"] == "EU"
    missing = client.get("/api/economic-heatmap/BR")
    assert missing.status_code == 404
    assert "US" in missing.json()["detail"]


def test_calendar_endpoint_keeps_contract_with_provenance():
    response = client.get("/api/calendar?currency=USD&impact=high")
    assert response.status_code == 200
    payload = response.json()
    # Live stores answer in this environment; an empty store falls back
    # to the labeled fixture — either way every item carries provenance.
    assert payload["source"]
    for event in payload["items"]:
        assert event["status"] in {"live", "fixture"}
        assert event["retrieved_at"]
        assert event["timezone"]
        assert event["observed_at"]


def test_calendar_falls_back_to_labeled_fixture(monkeypatch):
    monkeypatch.setattr(macro_service, "_live_calendar_events", lambda: ([], []))
    payload = macro_service.get_calendar(currency="all", impact="high")
    assert payload["status"] == "fixture"
    assert payload["source"] == "development_fixture"
    assert payload["items"]


def test_live_calendar_events_are_upcoming_with_provenance():
    events, origins = macro_service._live_calendar_events()
    assert events, "expected live calendar stores in this environment"
    now = __import__("datetime").datetime.now(tz=UTC)
    for event in events:
        when = __import__("datetime").datetime.fromisoformat(str(event["scheduled_at"]).replace("Z", "+00:00"))
        assert (when - now).total_seconds() >= -300
        assert event["retrieved_at"] and event["timezone"] and event["observed_at"]
        assert event["status"] == "live"
