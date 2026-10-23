"""Render the Economic Data pages as the browser does.

The parity tests check the decoded fixtures; this one checks the markup a user
sees: 25 section cards on the index, the captured headline/table, the live store
panel and the reconciliation on a matched page, the 10-currency cross-section,
and a declared gap (not an empty page) for a chart-only snapshot.  It runs the
real JSX through Vite's SSR loader (``scripts/render_economic_data.mjs``).
"""
from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "render_economic_data.mjs"
AS_OF = "2026-10-21"
RENDERED = ("nfp", "cpi", "interest-rates", "global-housing-prices", "credit-spreads", "adp",
            "gdp-growth-forecast")


@pytest.fixture(scope="module")
def rendered(tmp_path_factory):
    node = shutil.which("node")
    assert node, "node is required to render the React pages (frontend toolchain missing)"
    from api import economic_data_service as service

    directory = tmp_path_factory.mktemp("econ_payloads")
    (directory / "index.json").write_text(json.dumps(service.index()), encoding="utf-8")
    for slug in RENDERED:
        payload = service.get_page(slug, as_of=AS_OF)
        (directory / f"{slug.replace('-', '_')}.json").write_text(
            json.dumps(payload), encoding="utf-8")
    completed = subprocess.run(
        [node, str(SCRIPT), str(directory)],
        cwd=ROOT, capture_output=True, text=True, encoding="utf-8", timeout=180,
    )
    assert completed.returncode == 0, completed.stderr
    return json.loads(completed.stdout.strip().splitlines()[-1])


def test_the_index_lists_every_page_in_six_sections(rendered):
    index = rendered["index"]
    assert index["indexCards"] == 25
    assert index["loading"] is False
    for section in ("Economic Growth Data", "Inflation Data", "Labor Market Data",
                    "Interest Rates Data", "US Housing Data", "Market Spreads"):
        assert section in index["text"], section


def test_a_matched_page_renders_capture_live_series_and_reconciliation(rendered):
    nfp = rendered["nfp"]
    assert nfp["loading"] is False
    assert nfp["reconciliation"] is True
    assert nfp["storePanels"] == 1
    assert nfp["tables"] == 3
    assert nfp["headlineCards"] == 5  # 3 printed columns + captured row + store latest
    # The table keeps the snapshot's order and shows its latest 14 rows; the
    # oldest 256k row is behind “show all”, so assert on the visible tail.
    assert "29k" in nfp["text"] and "89k" in nfp["text"]
    assert "Store latest · 2026-10-02" in nfp["text"]
    assert "Matches the store" in nfp["text"]
    # The snapshot's printed wall clock (22:49:10) must not shift with the
    # viewer's timezone.
    assert "on Oct 21, 2026, 10:49 PM" in nfp["text"]


def test_the_cpi_page_shows_the_target_only_month_and_the_latest_print(rendered):
    text = rendered["cpi"]["text"]
    assert "3.7%" in text and "3.6%" in text
    assert "Target Inflation Rate" in text
    # The unpublished month is still rendered with only its target value.
    assert "Nov 2026" in text and "0.02" in text
    assert "Captured table" in text


def test_a_single_series_page_renders_its_reconciliation_without_a_headline(rendered):
    rates = rendered["interest-rates"]
    assert rates["headlineCards"] == 0
    assert rates["reconciliation"] is True
    assert "Interest rate" in rates["text"]
    assert "4%" in rates["text"]


def test_the_housing_cross_section_renders_all_ten_currencies(rendered):
    housing = rendered["global-housing-prices"]
    assert housing["tables"] == 1
    assert housing["rows"] == 11  # header + 10 currencies
    for currency in ("AUD", "CAD", "CHF", "CHY", "GBP", "GER", "JPY", "NZD", "USD", "ZAR"):
        assert currency in housing["text"]


def test_a_chart_only_page_declares_the_gap_instead_of_rendering_nothing(rendered):
    spreads = rendered["credit-spreads"]
    assert spreads["bytes"] > 800
    assert "Not reproduced" in spreads["text"]
    assert "the chart drawing is not reconstructed" in spreads["text"]
    # The published values now render as the captured table (REF-53): the
    # latest rows of the 252-row series are the ones on screen.
    assert "Captured table" in spreads["text"]
    assert "76.83" in spreads["text"] and "78.57" in spreads["text"]


def test_adp_renders_without_the_neighbouring_nfp_dates(rendered):
    adp = rendered["adp"]
    assert adp["reconciliation"] is True
    assert "Jan 10, 2025" not in adp["text"]
    assert "90K" in adp["text"] and "73k" in adp["text"]
    assert "reference prints “coming soon”" in adp["text"]


def test_a_drawing_only_page_renders_its_decoded_chart_values(rendered):
    forecast = rendered["gdp-growth-forecast"]
    assert forecast["loading"] is False
    assert forecast["tables"] == 1  # one decoded chart, one table
    assert forecast["rows"] == 6  # header + five quarters
    assert "Decoded chart values" in forecast["text"]
    assert "Q3, 2027" in forecast["text"]
    assert "2.2" in forecast["text"] and "2.8" in forecast["text"]
    assert "Not reproduced" in forecast["text"]
