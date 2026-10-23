"""Contract tests for the independent, read-only market-intelligence API."""
from datetime import datetime, timezone

from fastapi.testclient import TestClient

import api.scorecard_service as scorecard_service
from api.catalog import ASSETS, ASSET_CLASSES
from api.main import app
from api.schemas import DataHealthResponse, HealthResponse, health_status

client = TestClient(app)


def test_catalog_is_unique_and_covers_all_classes():
    symbols = [asset["symbol"] for asset in ASSETS]
    assert len(symbols) == 66
    assert len(symbols) == len(set(symbols))
    assert {asset["asset_class"] for asset in ASSETS} == set(ASSET_CLASSES)


def test_health_declares_read_only_and_catalog_count():
    response = client.get("/health")
    assert response.status_code == 200
    payload = response.json()
    assert payload["read_only"] is True
    assert payload["catalog_count"] == len(ASSETS)


# The launcher polls /health until it answers, so a payload that fails its own
# response model does not look like a contract bug to the user: it looks like
# "API failed to become ready" and the whole app refuses to start.
def test_health_payload_satisfies_its_own_contract():
    response = client.get("/health")
    assert response.status_code == 200
    parsed = HealthResponse.model_validate(response.json())
    assert parsed.ok is True
    assert set(parsed.providers) == {
        "catalog", "market_data", "macro", "consensus_calendar", "release_store",
        "crowd_sentiment", "positioning", "seasonality",
    }


def test_health_reports_the_release_store_timestamp_outside_the_status_map(monkeypatch):
    """The store's last write is a timestamp, so it cannot live in `providers`.

    `providers` is a map of HealthStatus values; putting an ISO timestamp in it
    made /health return 500 on every call once the release store had data.
    """
    written_at = datetime(2026, 9, 15, 1, 57, 1, tzinfo=timezone.utc)
    monkeypatch.setattr("providers.investing_calendar.store_updated_at", lambda: written_at)

    response = client.get("/health")
    assert response.status_code == 200
    parsed = HealthResponse.model_validate(response.json())
    assert parsed.providers["release_store"] == "live"
    assert parsed.release_store_updated_at == written_at


def test_health_survives_an_empty_release_store_and_unavailable_feeds(monkeypatch):
    """Feeds describe coverage in their own words; none may break the contract.

    "empty" and "unavailable" are not HealthStatus literals. Leaking either one
    into the payload turned a degraded provider into a dead readiness probe.
    """
    monkeypatch.setattr("providers.investing_calendar.store_updated_at", lambda: None)
    monkeypatch.setattr(
        scorecard_service, "calendar_provider_status",
        lambda: {"status": "unavailable", "reason": "rate_limited"},
    )
    monkeypatch.setattr(
        scorecard_service, "crowd_provider_status",
        lambda: {"status": "unavailable", "reason": "rate_limited"},
    )

    response = client.get("/health")
    assert response.status_code == 200
    parsed = HealthResponse.model_validate(response.json())
    assert parsed.providers["release_store"] == "missing"
    assert parsed.providers["consensus_calendar"] == "missing"
    assert parsed.providers["crowd_sentiment"] == "missing"
    assert parsed.release_store_updated_at is None


def test_data_health_stays_valid_when_feeds_are_unavailable(monkeypatch):
    monkeypatch.setattr("providers.investing_calendar.store_updated_at", lambda: None)
    monkeypatch.setattr(
        scorecard_service, "calendar_provider_status",
        lambda: {"status": "unavailable", "reason": "rate_limited"},
    )
    monkeypatch.setattr(
        scorecard_service, "crowd_provider_status",
        lambda: {"status": "unavailable", "reason": "rate_limited"},
    )

    response = client.get("/api/data-health")
    assert response.status_code == 200
    parsed = DataHealthResponse.model_validate(response.json())
    statuses = {item.status for item in parsed.items}
    assert "unavailable" not in statuses


def test_health_status_maps_provider_vocabulary_onto_the_contract():
    assert health_status("live") == "live"
    assert health_status("empty") == "missing"
    assert health_status("unavailable") == "missing"
    assert health_status(None) == "missing"


def test_instrument_search_and_class_filter():
    response = client.get("/api/instruments", params={"q": "oil", "asset_class": "commodities"})
    assert response.status_code == 200
    assert [item["symbol"] for item in response.json()["items"]] == ["USOIL", "UKOIL"]


def test_scanner_returns_the_full_catalog():
    response = client.get("/api/scanner", params={"limit": 100})
    assert response.status_code == 200
    payload = response.json()
    assert payload["catalog_count"] == len(ASSETS)
    assert payload["total_matches"] == len(ASSETS)
    assert len(payload["items"]) == len(ASSETS)


def test_scanner_and_detail_share_cached_quote_without_writing(monkeypatch):
    from api import market_data_service
    from core.protocols import ProviderRecord

    instant = datetime.now(timezone.utc)
    record = ProviderRecord(timestamp=instant, open=2000, high=2010, low=1990, close=2005, volume=1)
    cached = {"records": [record], "source": "test-provider", "provider_symbol": "GOLD",
              "observed_at": instant, "retrieved_at": instant, "warnings": [], "timeframe": "1D"}
    monkeypatch.setattr(market_data_service, "cached_snapshot", lambda symbol, capability, timeframe="1D", points=90: cached if symbol == "XAUUSD" else None)
    monkeypatch.setattr(market_data_service, "fetch_live_snapshot", lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("GET fetched provider")))
    scan = client.get("/api/scanner", params={"q": "XAUUSD"})
    detail = client.get("/api/assets/XAUUSD/overview")
    assert scan.status_code == detail.status_code == 200
    assert scan.json()["items"][0]["last_price"] == detail.json()["quote"]["last_price"]
    assert scan.json()["items"][0]["quote_quality"] == "live"
    assert detail.json()["score_quality"] == "fixture"


def test_every_catalog_asset_has_read_only_analysis():
    for asset in ASSETS:
        symbol = asset["symbol"]
        overview = client.get(f"/api/assets/{symbol}/overview")
        chart = client.get(f"/api/assets/{symbol}/chart", params={"points": 20})
        assert overview.status_code == 200
        assert overview.json()["instrument"]["symbol"] == symbol
        assert overview.json()["score"]["model_version"] == "edgefinder-v0"
        assert chart.status_code == 200
        assert len(chart.json()["bars"]) == 20


def test_unknown_asset_is_rejected():
    response = client.get("/api/assets/UNKNOWN/overview")
    assert response.status_code == 404


def test_api_has_no_execution_or_mutation_routes():
    paths = {route.path for route in app.routes}
    assert not any(any(word in path.lower() for word in ("command", "order", "trade", "execute")) for path in paths)
    for route in app.routes:
        if route.path.startswith("/api/"):
            assert route.methods <= {"GET", "POST"}


# The allowed POSTs write a local cache/store file and never trading state: the
# release-store refresh trigger, plus the two Others pages' generation triggers
# (they fill ``data/store/ai_news``). The set is pinned, so a new POST cannot
# appear without a decision.
ALLOWED_POST_PATHS = {
    "/api/releases/update",
    "/api/others/ai-news/generate",
    "/api/others/geopolitical-risk/generate",
}


def test_api_post_routes_are_refresh_only():
    post_paths = {
        route.path for route in app.routes
        if route.path.startswith("/api/") and "POST" in route.methods
    }
    assert post_paths == ALLOWED_POST_PATHS
