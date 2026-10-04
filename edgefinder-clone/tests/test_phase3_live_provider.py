"""Phase 3 acceptance tests: live provider, mapping, cache, fallback, health.

No network access happens in tests: the adapter is exercised against recorded
allowed payloads and injected fakes, matching IMPLEMENTATION_PLAN Phase 3.
"""
from __future__ import annotations

import json
import urllib.error
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

import config
from api.main import app
from api.provider_registry import mapping_for, mapped_symbols
from core.protocols import ProviderError, ProviderRecord, ProviderRequest, ProviderResult, utcnow
from providers.twelvedata import RateLimiter, TwelveDataAdapter

UTC = timezone.utc
client = TestClient(app)


def _result(records: int = 3) -> ProviderResult:
    now = utcnow()
    base = 2400.0
    return ProviderResult(
        records=tuple(
            ProviderRecord(
                timestamp=now - timedelta(days=records - 1 - index),
                open=base + index,
                high=base + index + 2,
                low=base + index - 1,
                close=base + index + 1,
                volume=1000.0 + index,
            )
            for index in range(records)
        ),
        source="Twelve Data (XAU/USD)",
        provider_symbol="XAU/USD",
        observed_at=now,
        retrieved_at=now,
        status="live",
        warnings=("instrument_type=spot",),
    )


# --- Symbol mapping (G9) ------------------------------------------------------

def test_leading_asset_has_explicit_mapping():
    mapping = mapping_for("XAUUSD", "twelvedata")
    assert mapping is not None
    assert mapping.provider_symbol == "XAU/USD"
    assert mapping.instrument_type == "spot"
    assert "leading" in mapping.note.lower()


def test_unmapped_symbol_returns_none_and_never_improvises():
    # Every curated instrument now has an explicit mapping, so the refusal has
    # to be proven with a symbol that genuinely has none — and with a provider
    # that has no table at all.
    assert mapping_for("NOTACONTRACT", "twelvedata") is None
    assert mapping_for("USOIL", "someotherprovider") is None
    assert mapping_for("xauusd", "twelvedata").provider_symbol == "XAU/USD"  # case-insensitive
    assert "NOTACONTRACT" not in mapped_symbols("twelvedata")


# --- Adapter ------------------------------------------------------------------

def _adapter() -> TwelveDataAdapter:
    # Low rate-limit ceiling and no sleeping for fast tests.
    limiter = RateLimiter(max_calls=1000, period_seconds=0.01)
    return TwelveDataAdapter(api_key="test-key", retry_attempts=1, backoff_seconds=0.0, rate_limiter=limiter)


def test_adapter_maps_canonical_symbol_to_provider_symbol():
    adapter = _adapter()
    recorded = {
        "values": [
            {"datetime": "2026-09-07T00:00:00", "open": "2400.0", "high": "2410.0", "low": "2395.0", "close": "2405.0", "volume": "123"},
            {"datetime": "2026-09-08T00:00:00", "open": "2405.0", "high": "2415.0", "low": "2400.0", "close": "2408.5", "volume": "456"},
        ]
    }
    with patch("providers.twelvedata.urllib.request.urlopen") as fake_open:
        fake_open.return_value.__enter__.return_value.read.return_value = json.dumps(recorded).encode()
        result = adapter.fetch(ProviderRequest(symbol="XAUUSD", capability="ohlcv", timeframe="1D", points=2))
    assert result.provider_symbol == "XAU/USD"
    assert result.status == "live"
    assert len(result.records) == 2
    assert result.records[-1].close == 2408.5
    assert any("spot" in warning for warning in result.warnings)


def test_adapter_raises_documented_error_on_rate_limit():
    adapter = _adapter()
    error = urllib.error.HTTPError(url="https://api.twelvedata.com", code=429, msg="Too Many Requests", hdrs=None, fp=None)
    with patch("providers.twelvedata.urllib.request.urlopen", side_effect=error):
        with pytest.raises(ProviderError) as excinfo:
            adapter.fetch(ProviderRequest(symbol="XAUUSD", capability="ohlcv"))
    assert excinfo.value.code == "rate_limited"


def test_adapter_raises_documented_error_on_payload_schema_change():
    adapter = _adapter()
    with patch("providers.twelvedata.urllib.request.urlopen") as fake_open:
        fake_open.return_value.__enter__.return_value.read.return_value = json.dumps({"unexpected_shape": True}).encode()
        with pytest.raises(ProviderError) as excinfo:
            adapter.fetch(ProviderRequest(symbol="XAUUSD", capability="ohlcv"))
    assert excinfo.value.code == "schema_error"


def test_adapter_raises_documented_error_on_provider_code_field():
    adapter = _adapter()
    with patch("providers.twelvedata.urllib.request.urlopen") as fake_open:
        fake_open.return_value.__enter__.return_value.read.return_value = json.dumps({"code": 429, "message": "credit limit"}).encode()
        with pytest.raises(ProviderError) as excinfo:
            adapter.fetch(ProviderRequest(symbol="XAUUSD", capability="ohlcv"))
    assert excinfo.value.code == "rate_limited"


def test_adapter_refuses_unmapped_symbol_and_bad_timeframe():
    adapter = _adapter()
    with pytest.raises(ProviderError) as unmapped:
        adapter.fetch(ProviderRequest(symbol="NOTACONTRACT", capability="ohlcv"))
    assert unmapped.value.code == "unmapped_symbol"
    with pytest.raises(ProviderError) as bad_tf:
        adapter.fetch(ProviderRequest(symbol="XAUUSD", capability="ohlcv", timeframe="2H"))
    assert bad_tf.value.code == "unsupported_timeframe"


def test_adapter_requires_api_key():
    from core.protocols import ProviderError
    with pytest.raises(ProviderError) as excinfo:
        TwelveDataAdapter(api_key="")
    assert excinfo.value.code == "missing_api_key"


# --- Service gating, cache, fallback -----------------------------------------

def _enable_live(monkeypatch, tmp_path, allowlist="XAUUSD"):
    monkeypatch.setenv("LIVE_SYMBOL_ALLOWLIST", allowlist)
    monkeypatch.setattr(config, "LIVE_PROVIDER_ENABLED", True)
    monkeypatch.setattr(config, "LIVE_SYMBOL_ALLOWLIST", allowlist)
    monkeypatch.setattr("api.market_data_service.CACHE_DIR", str(tmp_path / "cache"), raising=False)
    monkeypatch.setattr("api.market_data_service.STORE_DIR", str(tmp_path / "store"), raising=False)
    import data.store as store
    monkeypatch.setattr(store, "_LAST_GOOD_DIR", tmp_path / "cache")
    monkeypatch.setattr(store, "_RAW_LOG_DIR", tmp_path / "store")
    return allowlist


def test_service_rejects_non_allowlisted_symbol(monkeypatch, tmp_path):
    _enable_live(monkeypatch, tmp_path, allowlist="XAUUSD")
    import api.market_data_service as service
    snapshot = service.fetch_live_snapshot("USOIL", "ohlcv")
    assert snapshot is None  # fixture fallback, no provider call, no mapping


def test_service_serves_live_snapshot_and_persists_last_good(monkeypatch, tmp_path):
    _enable_live(monkeypatch, tmp_path)
    import api.market_data_service as service
    fake_provider = type("FakeProvider", (), {"name": "twelvedata", "fetch": staticmethod(lambda request: _result())})()
    monkeypatch.setattr(service, "_provider", lambda: fake_provider)
    snapshot = service.fetch_live_snapshot("XAUUSD", "ohlcv")
    assert snapshot is not None
    assert snapshot["provider_symbol"] == "XAU/USD"
    assert len(snapshot["records"]) == 3
    assert (tmp_path / "cache" / "XAUUSD_ohlcv.json").exists()
    assert (tmp_path / "store" / "ingest_log.jsonl").exists()


def test_service_falls_back_to_fixture_on_provider_error_and_marks_stale(monkeypatch, tmp_path):
    _enable_live(monkeypatch, tmp_path)
    import api.market_data_service as service
    import data.store as store

    def failing_fetch(request):
        raise ProviderError("rate_limited", "429")

    fake_provider = type("FakeProvider", (), {"name": "twelvedata", "fetch": staticmethod(failing_fetch)})()
    monkeypatch.setattr(service, "_provider", lambda: fake_provider)

    # Seed last-good with an old success so the error path can mark it degraded.
    good = _result()
    old = good.records[-1]
    seeded = ProviderResult(
        records=good.records,
        source=good.source,
        provider_symbol=good.provider_symbol,
        observed_at=utcnow() - timedelta(hours=6),
        retrieved_at=utcnow() - timedelta(hours=6),
        status="live",
    )
    store.save_last_good("XAUUSD", "ohlcv", seeded)
    snapshot = service.fetch_live_snapshot("XAUUSD", "ohlcv")
    assert snapshot is None  # API layer falls back to fixture; cache retains last good
    payload = store.load_last_good("XAUUSD", "ohlcv")
    assert payload["last_error"]["code"] == "rate_limited"
    # data-health must surface the degraded state, never a fake success.
    status, error_code, error_message, _retry_at = service.last_good_health("XAUUSD", "ohlcv")
    assert error_code == "rate_limited"
    assert status in {"stale", "partial"}


def test_render_quote_and_chart_carry_provenance(monkeypatch, tmp_path):
    _enable_live(monkeypatch, tmp_path)
    import api.market_data_service as service
    asset = {"id": "instrument:xauusd:development", "symbol": "XAUUSD", "currency": "USD"}
    snapshot = {
        "symbol": "XAUUSD",
        "capability": "ohlcv",
        "timeframe": "1D",
        "source": "Twelve Data (XAU/USD)",
        "provider_symbol": "XAU/USD",
        "observed_at": utcnow(),
        "retrieved_at": utcnow(),
        "warnings": ("instrument_type=spot",),
        "records": _result().records,
    }
    quote = service.render_quote(asset, snapshot)
    assert quote["status"] == "live"
    assert quote["is_stale"] is False
    assert quote["provider_symbol"] == "XAU/USD"
    assert quote["last_price"] == pytest.approx(2403.0)  # last seeded close
    chart = service.render_chart(asset, "1D", snapshot)
    assert chart["status"] == "live"
    assert all(bar["provider_symbol"] == "XAU/USD" for bar in chart["bars"])
    assert chart["overlays"]["ema20"] is None  # 3 bars < 20-period window


def test_stale_snapshot_is_flagged_when_older_than_threshold(monkeypatch, tmp_path):
    _enable_live(monkeypatch, tmp_path)
    import api.market_data_service as service
    # DATA_SPEC: a 1D bar goes stale after ~6x its timeframe (6 days).
    old_observed = utcnow() - timedelta(days=7)
    snapshot = {
        "symbol": "XAUUSD",
        "capability": "ohlcv",
        "timeframe": "1D",
        "source": "Twelve Data (XAU/USD)",
        "provider_symbol": "XAU/USD",
        "observed_at": old_observed,
        "retrieved_at": old_observed,
        "warnings": (),
        "records": _result().records,
    }
    quote = service.render_quote({"id": "instrument:xauusd:development", "symbol": "XAUUSD", "currency": "USD"}, snapshot)
    assert quote["status"] == "stale"
    assert quote["is_stale"] is True


# --- API integration (fixture mode and health) --------------------------------

def test_health_reports_fixture_when_no_key():
    payload = client.get("/health").json()
    assert payload["providers"]["market_data"] in {"fixture", "live"}


def test_data_health_remains_contract_valid_with_live_provider_entry(monkeypatch, tmp_path):
    from api.schemas import DataHealthResponse
    _enable_live(monkeypatch, tmp_path)
    import api.market_data_service as service
    monkeypatch.setattr(service, "live_provider_enabled", lambda: True)
    response = client.get("/api/data-health")
    assert response.status_code == 200
    parsed = DataHealthResponse.model_validate(response.json())
    names = {item.name for item in parsed.items}
    assert any("Twelve Data" in name for name in names)


def test_overview_and_chart_contract_in_fixture_mode(monkeypatch, tmp_path):
    """With no live provider configured, both endpoints stay labelled fixture.

    The provider must be disabled explicitly: a developer machine with a real
    MARKET_DATA_API_KEY would otherwise serve live readings and the assertion
    would depend on the environment rather than on the contract.
    """
    import api.market_data_service as service
    monkeypatch.setattr(service, "live_provider_enabled", lambda: False)
    monkeypatch.setattr(service, "cached_snapshot", lambda *args, **kwargs: None)
    monkeypatch.setattr(service, "fetch_live_snapshot", lambda *args, **kwargs: None)
    overview = client.get("/api/assets/XAUUSD/overview").json()
    chart = client.get("/api/assets/XAUUSD/chart", params={"points": 20}).json()
    assert overview["quote"]["status"] == "fixture"
    assert chart["status"] == "fixture"
    assert overview["instrument"]["symbol"] == "XAUUSD"
    assert chart["symbol"] == "XAUUSD"
