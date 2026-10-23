"""The Economic Data service: captured page + store overlay, never rewritten.

The parity file locks the fixtures. This one locks the page contract:
the index covers all 25 snapshots, every slug is served, unknown slugs are 404,
the captured table survives a newer store print unchanged, and the
reconciliation reports ``match`` / ``revised`` from the printed values rather
than from the column order.
"""
from __future__ import annotations

import copy

import pytest
from fastapi.testclient import TestClient

from api import economic_data_service as service
from api.main import app

AS_OF = "2026-10-21"


@pytest.fixture(scope="module")
def client():
    return TestClient(app)


def test_the_index_serves_all_twenty_five_pages_in_six_sections(client):
    body = client.get("/api/economic-data").json()
    assert body["counts"] == {
        "pages": 25, "with_table": 20, "cross_section": 1,
        "notes_only": 3, "placeholders": 5,
    }
    assert [section["section"] for section in body["sections"]] == list(service.SECTION_ORDER)
    slugs = [page["slug"] for page in body["pages"]]
    assert len(slugs) == len(set(slugs)) == 25
    assert all(section["pages"] for section in body["sections"])


def test_every_page_route_answers_and_unknown_slugs_are_404(client):
    for slug in service._slugs():
        response = client.get(f"/api/economic-data/{slug}", params={"as_of": AS_OF})
        assert response.status_code == 200, slug
        body = response.json()
        assert body["slug"] == slug
        assert body["captured"]["source_page"].endswith(".html")
        assert body["coverage"]["rows"] >= 0
    assert client.get("/api/economic-data/not-a-page").status_code == 404


def test_nfp_reconciles_its_last_print_with_the_store(client):
    body = client.get("/api/economic-data/nfp", params={"as_of": AS_OF}).json()
    reconciliation = body["reconciliation"]
    assert reconciliation["status"] == "match"
    assert reconciliation["captured_date"] == "Oct 2, 2026"
    assert reconciliation["live_date"] == "2026-10-02"
    assert [(field["field"], field["printed"], field["live"]) for field in reconciliation["fields"]] == [
        ("actual", "29k", 29), ("forecast", "89k", 89),
    ]


def test_the_ppi_row_is_matched_by_value_not_by_column_order(client):
    """The export prints forecast before actual; a column-order match would call it a revision."""
    body = client.get("/api/economic-data/ppi", params={"as_of": AS_OF}).json()
    fields = {field["field"]: field for field in body["reconciliation"]["fields"]}
    assert fields["actual"]["printed"] == "6.30%"
    assert fields["actual"]["live"] == 6.3
    assert fields["forecast"]["printed"] == "5.30%"
    assert body["reconciliation"]["status"] == "match"


def test_a_single_series_page_compares_its_latest_printed_value(client):
    body = client.get("/api/economic-data/interest-rates", params={"as_of": AS_OF}).json()
    assert body["table"]["columns"] == ["Interest rate"]
    assert body["table"]["headline"] is None
    assert body["reconciliation"]["status"] == "match"
    assert body["reconciliation"]["fields"] == [{
        "field": "Interest rate", "printed": "4%", "live": 4.0, "match": True,
    }]


def test_the_captured_table_is_never_rewritten_by_a_revised_store_print(monkeypatch):
    original = service._published

    def revised(key, as_of):
        rows = copy.deepcopy(original(key, as_of))
        if key == "Non-Farm Payroll":
            for row in rows:
                if service._row_date(row) == "2026-10-02":
                    row["actual"] = 31
        return rows

    monkeypatch.setattr(service, "_published", revised)
    body = service.get_page("nfp", as_of=AS_OF)
    assert body["table"]["rows"][-1]["values"] == ["29k", "89k"]
    assert body["reconciliation"]["status"] == "revised"
    fields = {field["field"]: field for field in body["reconciliation"]["fields"]}
    assert fields["actual"] == {
        "field": "actual", "printed": "29k", "live": 31, "match": False}


def test_as_of_freezes_the_live_series_without_touching_the_capture(client):
    body = client.get("/api/economic-data/nfp", params={"as_of": "2026-03-01"}).json()
    assert all(point["date"] <= "2026-03-01" for point in body["live"]["points"])
    assert body["live"]["latest"]["date"] < "2026-03-01"
    assert body["table"]["rows"][-1]["values"] == ["29k", "89k"]
    assert body["table"]["rows"][0]["date"] == "Jan 10, 2025"


def test_the_undated_adp_page_gets_its_dates_from_the_store(client):
    body = client.get("/api/economic-data/adp", params={"as_of": AS_OF}).json()
    assert body["table"]["dated"] is False
    assert all(row["date"] is None for row in body["table"]["rows"])
    assert body["live"]["latest"]["date"] == "2026-09-30"
    assert body["reconciliation"]["status"] == "match"
    assert body["reconciliation"]["captured_date"] is None


def test_the_chart_only_pages_declare_what_is_not_reproduced(client):
    for slug in ("credit-spreads", "btc-gold-ratio", "yield-curve",
                 "gdp-growth-forecast", "balance-of-trade", "interest-rate-projections"):
        body = client.get(f"/api/economic-data/{slug}", params={"as_of": AS_OF}).json()
        assert body["not_reproduced"], slug
        assert body["status"] == "reference", slug
        assert body["notes"] or slug == "btc-gold-ratio", slug


def test_the_published_charts_serve_their_captured_tables_verbatim(client):
    """REF-48/53/54 (D-26): the served values are the accessibility tables.

    The capture's own numbers ride unchanged — the page never reformats or
    re-derives them — and the coverage counts the rows that were published.
    """
    import json
    from pathlib import Path

    root = Path(__file__).resolve().parents[1] / "fixtures" / "economic_data_reference"
    for slug in ("yield-curve", "btc-gold-ratio", "credit-spreads"):
        body = client.get(f"/api/economic-data/{slug}", params={"as_of": AS_OF}).json()
        fixture = json.loads((root / f"{slug}.json").read_text(encoding="utf-8"))
        assert body["table"]["rows"] == fixture["table"]["rows"], slug
        assert body["chart_tables"] == fixture["chart_tables"], slug
        assert body["coverage"]["rows"] == len(fixture["table"]["rows"]), slug


def test_the_drawing_only_pages_serve_their_decoded_svg_values(client):
    """REF-30/33/47 (D-26): where the export publishes no table, the geometry
    decoded from the chart is the served data — verbatim from the fixture,
    never re-derived on the way out."""
    import json
    from pathlib import Path

    root = Path(__file__).resolve().parents[1] / "fixtures" / "economic_data_reference"
    for slug in ("gdp-growth-forecast", "balance-of-trade", "interest-rate-projections"):
        body = client.get(f"/api/economic-data/{slug}", params={"as_of": AS_OF}).json()
        fixture = json.loads((root / f"{slug}.json").read_text(encoding="utf-8"))
        assert body["svg_charts"] == fixture["svg_charts"], slug
        assert body["table"] is None and body["cross_section"] is None, slug


def test_gdp_pce_and_ppi_label_the_forecast_column_first() -> None:
    """The three chart tables split the actual into Missed / Beat / As-expected
    columns that follow "Forecast", so the collapsed row is forecast first: the
    labels must say so, or the page prints the forecast as the actual (GDP's last
    row: Forecast 1.5% · Beat 2.2%; the store's release has actual 2.2)."""
    import json
    from pathlib import Path

    root = Path(__file__).resolve().parents[1] / "fixtures" / "economic_data_reference"
    expected = {"gdp-growth": (["Forecast", "Actual", "Referenced Quarter"], ["1.5%", "2.2%"]),
                "pce": (["PCE Forecast", "PCE", "Target Inflation Rate"], ["3.30%", "3.00%"]),
                "ppi": (["PPI Forecast", "PPI", "Target Inflation Rate"], ["5.30%", "6.30%"])}
    for slug, (columns, last_pair) in expected.items():
        table = json.loads((root / f"{slug}.json").read_text(encoding="utf-8"))["table"]
        assert table["columns"] == columns, slug
        assert table["rows"][-1]["values"][:2] == last_pair, slug
