"""Render the Asset Scorecard canvas from the API's own packs (Vite SSR).

The payload tests pin which release each macro row carries; this one pins what
the page prints: the economy of every release beside its label (EU on DAX's CPI,
US on SPX500's, EU·US on EURUSD's two-legged rows), the chip of the Top Setups
cell, the empty row of a US-only release on a non-US economy, and the 60-slot
score-history chart on the reference's ±12 bands.
"""
from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from api.main import app

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "render_asset_scorecard.mjs"
SYMBOLS = ("GER40", "US500", "EURUSD", "EURO")


@pytest.fixture(scope="module")
def rendered(tmp_path_factory):
    node = shutil.which("node")
    assert node, "node is required to render the React page (frontend toolchain missing)"
    client = TestClient(app)
    directory = tmp_path_factory.mktemp("asset_scorecard_packs")
    packs = {}
    for symbol in SYMBOLS:
        pack = client.get(f"/api/assets/{symbol}/scorecard-pack").json()
        packs[symbol] = pack
        (directory / f"{symbol}.json").write_text(json.dumps(pack), encoding="utf-8")
    completed = subprocess.run([node, str(SCRIPT), str(directory)], cwd=ROOT, capture_output=True,
                               text=True, encoding="utf-8", timeout=240)
    assert completed.returncode == 0, completed.stderr
    return {"pages": json.loads(completed.stdout), "packs": packs}


def _row(page: dict, label: str) -> dict:
    return next(row for row in page["rows"] if row["label"] == label)


def test_every_macro_row_names_the_economy_of_its_release(rendered) -> None:
    for symbol in SYMBOLS:
        page, pack = rendered["pages"][symbol], rendered["packs"][symbol]
        for row in pack["macro_groups"]["rows"]:
            printed = _row(page, row["label"])
            live = [leg for leg in row.get("legs") or [] if leg["status"] not in ("missing", "not_published")]
            expected = "·".join(leg["region"] for leg in live) if len(live) > 1 else row.get("region")
            assert printed["region"] == expected, (symbol, row["label"])
            if row.get("edgefinder_sentiment"):
                assert printed["chip"] == row["edgefinder_sentiment"], (symbol, row["label"])


def test_dax_prints_euro_area_releases_and_spx_the_us_ones(rendered) -> None:
    dax, spx = rendered["pages"]["GER40"], rendered["pages"]["US500"]
    assert _row(dax, "CPI YoY")["region"] == "EU" and _row(spx, "CPI YoY")["region"] == "US"
    dax_cpi = next(row for row in rendered["packs"]["GER40"]["macro_groups"]["rows"] if row["label"] == "CPI YoY")
    spx_cpi = next(row for row in rendered["packs"]["US500"]["macro_groups"]["rows"] if row["label"] == "CPI YoY")
    if dax_cpi["actual"] != spx_cpi["actual"]:
        assert _row(dax, "CPI YoY")["cells"][0] != _row(spx, "CPI YoY")["cells"][0]
    # A US-only release prints the empty row on a non-US economy (the
    # reference's literal 0 · 0 · 0 · 0).
    nfp = _row(dax, "Non-Farm Payroll")
    assert nfp["cells"][:4] == ["0", "0", "0", "0"], nfp


def test_a_pair_row_names_both_legs(rendered) -> None:
    cpi = _row(rendered["pages"]["EURUSD"], "CPI YoY")
    pack_cpi = next(row for row in rendered["packs"]["EURUSD"]["macro_groups"]["rows"] if row["label"] == "CPI YoY")
    live = [leg for leg in pack_cpi["legs"] if leg["status"] not in ("missing", "not_published")]
    if len(live) == 2:
        assert cpi["region"] == "EU·US"
        assert cpi["title"].count(" — ") == 2 and "EU —" in cpi["title"] and "US —" in cpi["title"]


def test_the_history_chart_is_sixty_slots_on_the_reference_bands(rendered) -> None:
    for symbol in SYMBOLS:
        page, pack = rendered["pages"][symbol], rendered["packs"][symbol]
        assert page["stored"] == [pack["score_history"]["stored"], 60], symbol
        assert len(page["bars"]) == pack["score_history"]["stored"], symbol
        # Bullish 4…7 and 7…12 in blue, Bearish mirrored in red (19 px per 3 points).
        assert sorted((band["fill"], round(band["top"], 2), round(band["height"], 2)) for band in page["bands"]) == sorted([
            ("#3f48cc", 52.17, 19.0), ("#3f48cc", 20.5, 31.67), ("#ee6262", 121.83, 19.0), ("#ee6262", 140.83, 31.67)])
