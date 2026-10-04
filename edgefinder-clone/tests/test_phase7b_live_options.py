"""Phase 7b: live options provider (Tradier) — hermetic contract tests.

No network access happens here: the adapter is exercised against canned JSON
payloads and the service path against injected doubles of the adapter and the
PCR store. conftest blanks OPTIONS_API_KEY before config import, so the
fixture-first behavior is validated too.
"""
from __future__ import annotations

import json
from datetime import datetime, timezone

import pytest

import api.options_service as options_service
from data import history as history_store
from core.protocols import ProviderError
from providers.options_provider import TradierOptionsAdapter

UTC = timezone.utc


# --- Adapter -------------------------------------------------------------------

class _FakeResponse:
    def __init__(self, payload: bytes) -> None:
        self._payload = payload

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def read(self) -> bytes:
        return self._payload


def _chain_payload() -> dict:
    return {
        "options": {
            "option": [
                {"option_type": "call", "volume": 1200, "strike": 100},
                {"option_type": "put", "volume": 700, "strike": 100},
                {"option_type": "call", "volume": 800, "strike": 105},
                {"option_type": "put", "volume": 300, "strike": 105},
            ]
        }
    }


def _expirations_payload() -> dict:
    return {"expirations": {"date": ["2020-01-01", "2030-01-01"]}}


def test_adapter_sums_call_and_put_volumes(monkeypatch):
    payloads = [_expirations_payload(), _chain_payload()]
    adapter = TradierOptionsAdapter(api_key="test-key", environment="live", rate_limiter=__import__("providers.options_provider", fromlist=["RateLimiter"]).RateLimiter(1000, 1))

    def fake_get(path, params=None):
        return payloads.pop(0)

    monkeypatch.setattr(adapter, "_get", fake_get)
    point = adapter.daily_put_call_volume("SPY", as_of=datetime(2026, 9, 10, tzinfo=UTC))
    assert point["put_volume"] == 1000
    assert point["call_volume"] == 2000
    assert point["status"] == "live"
    assert point["expiry"] == "2030-01-01"
    assert point["date"] == "2026-09-10"


def test_adapter_sandbox_is_delayed(monkeypatch):
    payloads = [_expirations_payload(), _chain_payload()]
    adapter = TradierOptionsAdapter(api_key="test-key", environment="sandbox", rate_limiter=__import__("providers.options_provider", fromlist=["RateLimiter"]).RateLimiter(1000, 1))

    def fake_get(path, params=None):
        return payloads.pop(0)

    monkeypatch.setattr(adapter, "_get", fake_get)
    point = adapter.daily_put_call_volume("SPY", as_of=datetime(2026, 9, 10, tzinfo=UTC))
    assert point["status"] == "delayed"
    assert point["environment"] == "sandbox"


def test_adapter_empty_chain_raises_documented_error(monkeypatch):
    adapter = TradierOptionsAdapter(api_key="test-key", environment="live", rate_limiter=__import__("providers.options_provider", fromlist=["RateLimiter"]).RateLimiter(1000, 1))

    def fake_get(path, params=None):
        if "expirations" in path:
            return _expirations_payload()
        return {"options": {"option": []}}

    monkeypatch.setattr(adapter, "_get", fake_get)
    with pytest.raises(ProviderError) as excinfo:
        adapter.daily_put_call_volume("SPY", as_of=datetime(2026, 9, 10, tzinfo=UTC))
    assert excinfo.value.code == "empty_result"


def test_adapter_missing_key_rejected():
    with pytest.raises(ProviderError) as excinfo:
        TradierOptionsAdapter(api_key="", environment="live")
    assert excinfo.value.code == "missing_api_key"


# --- Service live path ---------------------------------------------------------

@pytest.fixture()
def isolated_store(tmp_path, monkeypatch):
    monkeypatch.setattr(history_store, "_PCR_DIR", tmp_path / "pcr_history")
    return tmp_path / "pcr_history"


def _wire_live_adapter(monkeypatch, status: str = "live", proxies: dict | None = None):
    class _StubAdapter:
        name = "tradier"

        def __init__(self):
            self._environment = "sandbox" if status == "delayed" else "live"

        def daily_put_call_volume(self, proxy, as_of=None):
            return {
                "date": datetime.now(tz=UTC).date().isoformat(),
                "put_volume": 4500,
                "call_volume": 9000,
                "expiry": "2030-01-01",
                "environment": self._environment,
                "status": status,
            }

    adapter = _StubAdapter()
    monkeypatch.setattr(options_service, "_adapter", lambda: adapter)
    monkeypatch.setattr(options_service.config, "OPTIONS_PROXY_MAP", proxies or {"XAUUSD": "GLD"})
    return adapter


def test_live_store_serves_live_status(isolated_store, monkeypatch):
    _wire_live_adapter(monkeypatch)
    options_service.reset_options_state()
    today = datetime.now(tz=UTC).date().isoformat()
    # Seed four prior sessions so today's point completes a 5-session window.
    for offset in range(1, 5):
        from datetime import timedelta

        day = (datetime.now(tz=UTC) - timedelta(days=offset)).date().isoformat()
        history_store.save_pcr_point("XAUUSD", {"date": day, "put_volume": 4000 + offset, "call_volume": 9000, "status": "live"}, source="provider")
    from jobs.persist_daily import _persist_pcr
    monkeypatch.setattr(options_service.config, "OPTIONS_API_KEY", "test-key")
    _persist_pcr("XAUUSD")
    payload = options_service.get_put_call_ratio("XAUUSD")
    assert payload["status"] == "live"
    # The reference-calibrated pages name both legs of the series: the live
    # collection and the stored calibration it extends.
    assert "live collection" in payload["source"]
    assert payload["provider"]["name"] == "tradier"
    assert payload["series"][-1]["date"] == today
    assert payload["series"][-1]["pcr_5d_ma"] is not None
    assert payload["series"][-1]["sentiment_zone"] == "neutral"  # 0.5 between 0.39/0.65
    assert not any(w.startswith("history_building") for w in payload["warnings"])


def test_partial_window_ma_stays_null(isolated_store, monkeypatch):
    """A live-only symbol with one session has no 5-day average to plot."""
    _wire_live_adapter(monkeypatch, proxies={"US500": "SPY"})
    options_service.reset_options_state()
    from jobs.persist_daily import _persist_pcr
    monkeypatch.setattr(options_service.config, "OPTIONS_API_KEY", "test-key")
    _persist_pcr("US500")
    payload = options_service.get_put_call_ratio("US500")
    assert payload["status"] == "live"
    assert len(payload["series"]) == 1
    assert payload["series"][-1]["pcr_5d_ma"] is None
    # A single session still carries a zone: the book's own majority, until five
    # measured sessions let the threshold rule take over.
    assert payload["series"][-1]["sentiment_zone"] in {"bearish", "bullish", "neutral"}
    assert "history_building.5d_ma_pending" in payload["warnings"]


def test_calibrated_symbol_appends_live_session_after_the_window(isolated_store, monkeypatch):
    """XAUUSD keeps its calibration window and appends today's measured session."""
    _wire_live_adapter(monkeypatch)
    options_service.reset_options_state()
    from jobs.persist_daily import _persist_pcr
    monkeypatch.setattr(options_service.config, "OPTIONS_API_KEY", "test-key")
    _persist_pcr("XAUUSD")
    payload = options_service.get_put_call_ratio("XAUUSD")
    assert payload["status"] == "live"
    assert len(payload["series"]) == 37
    live_row = payload["series"][-1]
    assert live_row["date"] > "2026-09-15"
    assert live_row["put_volume"] and live_row["call_volume"]
    assert live_row["pcr_raw"] == round(live_row["put_volume"] / live_row["call_volume"], 4)


def test_sandbox_store_is_labeled_delayed(isolated_store, monkeypatch):
    _wire_live_adapter(monkeypatch, status="delayed")
    options_service.reset_options_state()
    from jobs.persist_daily import _persist_pcr
    monkeypatch.setattr(options_service.config, "OPTIONS_API_KEY", "test-key")
    _persist_pcr("XAUUSD")
    payload = options_service.get_put_call_ratio("XAUUSD")
    assert payload["status"] == "delayed"
    assert "provider.sandbox_delayed_data" in payload["warnings"]
    assert payload["provider"]["environment"] == "sandbox"


def test_live_enabled_with_empty_store_shows_labeled_fixture(isolated_store, monkeypatch):
    class _StubAdapter:
        name = "tradier"

        def __init__(self):
            self._environment = "live"

        def daily_put_call_volume(self, proxy, as_of=None):
            from core.protocols import ProviderError as PE

            raise PE("empty_result", "no chain")

    adapter = _StubAdapter()
    monkeypatch.setattr(options_service, "_adapter", lambda: adapter)
    options_service.reset_options_state()
    payload = options_service.get_put_call_ratio("XAUUSD")
    assert payload["status"] == "fixture"
    assert "live_provider_no_observations.showing_labeled_fixture" in payload["warnings"]


def test_fixture_mode_unchanged_without_key(isolated_store, monkeypatch):
    monkeypatch.setattr(options_service, "_adapter", lambda: None)
    payload = options_service.get_put_call_ratio("XAUUSD")
    assert payload["status"] == "fixture"
    assert payload["provider"] is None
    assert payload["warnings"] == []


def test_pcr_store_never_upgrades_live_to_fixture(isolated_store):
    today = datetime.now(tz=UTC).date().isoformat()
    history_store.save_pcr_point("XAUUSD", {"date": today, "put_volume": 5000, "call_volume": 10000, "status": "live"}, source="provider")
    history_store.save_pcr_point("XAUUSD", {"date": today, "put_volume": 1, "call_volume": 1, "status": "live"}, source="fixture")
    rows = history_store.load_pcr_series("XAUUSD")
    assert rows[-1]["put_volume"] == 5000  # fixture did not overwrite live
    assert len(rows) == 1


def test_positioning_live_path(isolated_store, monkeypatch):
    _wire_live_adapter(monkeypatch)
    options_service.reset_options_state()
    today = datetime.now(tz=UTC).date().isoformat()
    from datetime import timedelta

    for offset in range(0, 5):
        day = (datetime.now(tz=UTC) - timedelta(days=offset)).date().isoformat()
        history_store.save_pcr_point("XAUUSD", {"date": day, "put_volume": 4000, "call_volume": 9000, "status": "live"}, source="provider")
    payload = options_service.get_options_positioning("XAUUSD")
    assert payload["status"] == "live"
    assert payload["positioning"]["window"] == "last_5_sessions"
    assert abs(payload["positioning"]["net_pcr"] - 4000 / 9000) < 1e-3


def test_coverage_reflects_provider_state(isolated_store, monkeypatch):
    monkeypatch.setattr(options_service, "_adapter", lambda: None)
    assert options_service.get_options_coverage()["status"] == "fixture"
    _wire_live_adapter(monkeypatch)
    assert options_service.get_options_coverage()["status"] == "live"
