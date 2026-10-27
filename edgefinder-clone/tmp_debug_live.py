"""Temporary debug: reproduce test_scorecard_pack_live_mode_keeps_reference_structure and print rows."""
import os

os.environ["MARKET_DATA_API_KEY"] = ""
os.environ["FRED_API_KEY"] = ""
os.environ["SENTIMENT_API_KEY"] = ""
os.environ["OPTIONS_API_KEY"] = ""
os.environ["VYCEAI_API_KEY"] = ""
os.environ["OPTIONS_PROVIDER"] = "tradier"
os.environ["RELEASES_REFRESH_ON_STARTUP"] = "0"

import json
import tempfile
from pathlib import Path

import config
from providers import ai_commentary, sentiment as _sentiment

ai_commentary.STORE = Path(tempfile.mkdtemp(prefix="ai-news-tests-"))
_FROZEN_BOOK = json.loads(
    (Path(__file__).resolve() / ".." / "fixtures" / "crowd_reference" / "fxssi_book.json").resolve().read_text(encoding="utf-8")
)
_sentiment.freeze_adapters(_FROZEN_BOOK)
config.MARKET_DATA_API_KEY = None
config.LIVE_PROVIDER_ENABLED = False
config.FRED_API_KEY = None
config.OPTIONS_API_KEY = None
config.OPTIONS_PROVIDER = "tradier"
config.VYCEAI_API_KEY = None

from fastapi.testclient import TestClient

from api.main import app
import api.scorecard_service as service

service.macro_service.macro_provider_enabled = lambda: True
service._calendar_events = lambda: []
service.investing_releases.consensus_for_label = lambda label, unit: None


def fake_consensus(label, unit):
    print("[call] consensus_for_label", label)
    return None


def fake_get_series(series_id, points=2):
    print("[call] get_series", series_id, points)
    if series_id in {"UNRATE"}:
        raise KeyError(series_id)
    count = max(2, points)
    return {"records": [{"timestamp": f"2026-08-{day:02d}T00:00:00Z", "value": 4.0 + index * 0.005}
                        for index, day in enumerate(range(21 - count + 1, 22))],
            "status": "live", "source": "FRED"}


real_live_rows = service._live_reference_macro_rows


def spy_live_rows():
    print("[call] _live_reference_macro_rows")
    return real_live_rows()


service.macro_service.get_series = fake_get_series
service.investing_releases.consensus_for_label = fake_consensus
service._live_reference_macro_rows = spy_live_rows

client = TestClient(app)
response = client.get("/api/assets/XAUUSD/scorecard-pack")
print("status_code:", response.status_code)
groups = response.json()["macro_groups"]
print("groups status:", groups["status"])
for row in groups["rows"]:
    print(f"{row['label']!r:35} status={row['status']!r:12} actual={row.get('actual')!r:12} series={row.get('series_id')!r}")
