"""CPI Year x Year: the eight-country page's contract tests (prints/NEW prints/CPI_yearxyear*.png)."""
from __future__ import annotations

from fastapi.testclient import TestClient

from api.main import app

client = TestClient(app)

# The eight reference prints, one per country.
REFERENCE_COUNTRIES = {"USD", "NZD", "JPY", "GBP", "EUR", "CHF", "CAD", "AUD"}


def test_country_selector_offers_every_reference_country():
    response = client.get("/api/cpi/countries")
    assert response.status_code == 200
    currencies = {row["currency"] for row in response.json()["countries"]}
    assert currencies == REFERENCE_COUNTRIES


def test_every_country_serves_a_monthly_series_with_target_and_forecast():
    for currency in sorted(REFERENCE_COUNTRIES):
        response = client.get(f"/api/cpi/{currency}/year-x-year")
        assert response.status_code == 200, currency
        body = response.json()
        assert body["currency"] == currency
        series = body["series"]
        assert series, currency
        # Monthly step series from Jan 2025 to Oct 2026 inclusive = 22 points.
        assert series[0]["month"] == "2025-01" and series[-1]["month"] == "2026-10"
        assert len(series) == 22
        # The reference prints a 2% target on every one of the eight charts.
        assert body["target_inflation_rate"] == 2.0
        for point in series:
            assert point["target_inflation_rate"] == 2.0
            # Between two releases the last reading is carried forward, so a
            # published bar always exists after the first release.
            if point["released"]:
                assert point["cpi"] is not None
        assert body["last_release_value"] is not None


def test_unknown_currency_is_a_404_not_a_guess():
    response = client.get("/api/cpi/XXX/year-x-year")
    assert response.status_code == 404


def test_series_month_labels_are_human_readable():
    series = client.get("/api/cpi/USD/year-x-year").json()["series"]
    assert series[0]["label"] == "Jan 2025"
    assert series[-1]["label"] == "Oct 2026"
