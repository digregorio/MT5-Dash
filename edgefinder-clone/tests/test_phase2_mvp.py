"""Phase 2 MVP acceptance tests for API-backed filters and chart behavior."""
from datetime import timedelta

from fastapi.testclient import TestClient

from api.main import app

client = TestClient(app)


def test_scanner_min_score_and_asset_class_filters_are_applied_server_side():
    response = client.get("/api/scanner", params={"asset_class": "commodities", "min_score": 2, "limit": 100})
    assert response.status_code == 200
    payload = response.json()
    assert payload["total_matches"] == len(payload["items"])
    assert all(item["instrument"]["asset_class"] == "commodities" for item in payload["items"])
    assert all(item["score"] >= 2 for item in payload["items"])


def test_chart_timeframe_changes_observation_spacing():
    one_hour = client.get("/api/assets/USOIL/chart", params={"timeframe": "1H", "points": 20}).json()["bars"]
    four_hour = client.get("/api/assets/USOIL/chart", params={"timeframe": "4H", "points": 20}).json()["bars"]
    one_hour_delta = __import__("datetime").datetime.fromisoformat(one_hour[1]["timestamp"]) - __import__("datetime").datetime.fromisoformat(one_hour[0]["timestamp"])
    four_hour_delta = __import__("datetime").datetime.fromisoformat(four_hour[1]["timestamp"]) - __import__("datetime").datetime.fromisoformat(four_hour[0]["timestamp"])
    assert one_hour_delta == timedelta(hours=1)
    assert four_hour_delta == timedelta(hours=4)


def test_calendar_uses_stable_event_ids_and_supports_filters():
    payload = client.get("/api/calendar", params={"currency": "USD", "impact": "high"}).json()
    assert payload["items"]
    assert all(item["currency"] == "USD" and item["impact"] == "high" for item in payload["items"])
    assert len({item["event_id"] for item in payload["items"]}) == len(payload["items"])
