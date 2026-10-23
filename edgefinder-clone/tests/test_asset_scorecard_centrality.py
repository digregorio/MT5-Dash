"""The Asset Scorecard prints the release each macro mark was read from.

Two rows can share a label and not a value: "CPI YoY" is the euro-area HICP on
a EUR leg (3.8% on 22/10) and the US CPI on a USD leg (3.7%). The reference's
own Asset Scorecard prints each asset's economy — EURO and DAX the euro-area
releases, SPX500 and GOLD the US ones, NIKKEI the Japanese, UK100 the British —
and 0 on the US-only releases (NFP, claims, ADP, JOLTS, PCE) of a non-US
economy. The clone's Top Setups cell reads exactly one branch per instrument
(``currency_marks.macro_cell``); its evidence travels with the cell
(``cell_evidence``) and the pack prints that evidence, so the value beside a
chip is the release the chip was computed from — on every page that shows it.

Hermetic: conftest keeps the suite in fixture mode (no FRED key), so the US
rows and the regional rows are whatever this machine's store/fixture holds; the
assertions compare the pack with the same source functions, never with numbers
copied from the store.
"""
from __future__ import annotations

from datetime import date

from fastapi.testclient import TestClient

from api import currency_marks, fx_scorecard_service, scorecard_service
from api.main import app

client = TestClient(app)
KEY_OF = {label: key for key, label in currency_marks.COLUMN_LABELS.items()}


def _pack_and_row(symbol: str) -> tuple[dict, dict]:
    pack = client.get(f"/api/assets/{symbol}/scorecard-pack").json()
    row = scorecard_service.edgefinder_row(symbol)
    assert row is not None, symbol
    return pack, row


def _rows(pack: dict) -> dict[str, dict]:
    return {item["label"]: item for item in pack["macro_groups"]["rows"]}


def test_cell_legs_follow_the_macro_cell_branches() -> None:
    table = scorecard_service.edgefinder_table()
    for row in table["rows"]:
        evidence = row["cells"]["cpi"]["evidence"]
        roles = [leg["role"] for leg in evidence]
        if row["asset_class"] == "currency_index":
            assert roles == ["own"], row["symbol"]
        elif row["asset_class"] == "forex":
            assert roles == ["base", "quote"], row["symbol"]
            assert [leg["currency"] for leg in evidence] == [row["symbol"][:3], row["symbol"][3:]]
        elif row["symbol"] in currency_marks.FOREIGN_INDEX_CURRENCY:
            assert roles == ["local"], row["symbol"]
        else:
            assert roles == ["us"] and evidence[0]["region"] == "US", row["symbol"]


def test_a_foreign_index_prints_its_own_economy_not_the_us_release() -> None:
    pack, row = _pack_and_row("GER40")
    rows = _rows(pack)
    eu = scorecard_service._cached_local_context("EUR").get("rows") or {}
    us = scorecard_service._shared_us_block()[1]
    for label in ("CPI YoY", "PPI YoY", "GDP Growth QoQ", "Unemployment Rate %"):
        printed = rows[label]
        assert printed["region"] == "EU", label
        if eu.get(label) is not None:
            assert printed["actual"] == eu[label]["actual"] and printed["series"] == eu[label]["store_key"], label
            if us[label].get("actual") != eu[label]["actual"]:
                assert printed["actual"] != us[label]["actual"], label
        else:
            assert printed["standalone_empty"] is True, label
        assert printed["edgefinder_mark"] == row["cells"][KEY_OF[label]]["value"], label
    for label in ("Non-Farm Payroll", "Weekly Jobless Claims", "ADP Employment Change", "JOLTS Job Openings", "PCE YoY"):
        printed = rows[label]
        # A US-only release prints the empty row (0 · 0 · 0 · 0) and the reason.
        assert (printed["actual"], printed["forecast"], printed["date"]) == (0, 0, "0"), label
        assert printed["standalone_empty"] is True and "US release" in printed["source"], label
        assert printed["edgefinder_mark"] == 0, label


def test_a_us_asset_prints_the_us_release() -> None:
    pack, _row = _pack_and_row("US500")
    rows = _rows(pack)
    us = scorecard_service._shared_us_block()[1]
    for label in ("CPI YoY", "Non-Farm Payroll", "GDP Growth QoQ"):
        assert rows[label]["region"] == "US", label
        assert rows[label]["actual"] == us[label]["actual"], label
        assert [leg["role"] for leg in rows[label]["legs"]] == ["us"], label


def test_a_pair_carries_both_legs_and_prints_the_one_that_moved_the_chip() -> None:
    pack, row = _pack_and_row("EURUSD")
    rows = _rows(pack)
    eu = scorecard_service._cached_local_context("EUR").get("rows") or {}
    us = scorecard_service._shared_us_block()[1]
    cpi = rows["CPI YoY"]
    legs = {leg["role"]: leg for leg in cpi["legs"]}
    assert (legs["base"]["region"], legs["quote"]["region"]) == ("EU", "US")
    assert legs["quote"]["actual"] == us["CPI YoY"]["actual"]
    if eu.get("CPI YoY") is not None:
        assert legs["base"]["actual"] == eu["CPI YoY"]["actual"]
        # The printed value is the euro-area leg, named as such.
        assert (cpi["region"], cpi["actual"]) == ("EU", eu["CPI YoY"]["actual"])
    assert cpi["edgefinder_mark"] == row["cells"]["cpi"]["value"]
    # NFP: the euro area publishes none, so the chip moved on the dollar leg and
    # the row prints that leg — labelled US, never presented as euro-area data.
    nfp = rows["Non-Farm Payroll"]
    nfp_legs = {leg["role"]: leg for leg in nfp["legs"]}
    assert nfp_legs["base"]["status"] == "not_published"
    if nfp_legs["quote"]["status"] == "live":
        assert (nfp["region"], nfp["actual"]) == ("US", us["Non-Farm Payroll"]["actual"])


def test_the_same_release_is_the_same_record_on_every_page() -> None:
    """EUR CPI on the EURUSD pack, the GER40 pack and the Top Setups EURUSD and
    GER40 cells is one store row; the US CPI on US500 and EURUSD's quote leg is
    the US row. Nothing re-reads a release under another economy's label."""
    table = scorecard_service.edgefinder_table()
    cells = {row["symbol"]: row["cells"]["cpi"]["evidence"] for row in table["rows"]}
    eurusd = {leg["role"]: leg for leg in cells["EURUSD"]}
    ger40 = cells["GER40"][0]
    us500 = cells["US500"][0]
    assert (eurusd["base"]["series"], eurusd["base"]["actual"]) == (ger40["series"], ger40["actual"])
    assert (eurusd["quote"]["series"], eurusd["quote"]["actual"]) == (us500["series"], us500["actual"])
    assert eurusd["base"]["region"] != eurusd["quote"]["region"]
    packs = {symbol: _rows(client.get(f"/api/assets/{symbol}/scorecard-pack").json())["CPI YoY"]
             for symbol in ("EURUSD", "GER40", "US500")}
    if ger40["status"] == "live":
        assert packs["GER40"]["actual"] == packs["EURUSD"]["actual"] == ger40["actual"]
    assert packs["US500"]["actual"] == us500["actual"]


def test_the_history_window_is_sixty_dated_sessions() -> None:
    pack, _row = _pack_and_row("XAUUSD")
    history = pack["score_history"]
    assert history["days"] == 60 and len(history["points"]) == 60
    table_day = fx_scorecard_service._day_of(scorecard_service.edgefinder_table().get("computed_at"))
    expected_last = date.fromordinal(table_day.toordinal() - 1).isoformat()
    assert history["points"][-1]["date"] == expected_last
    assert history["stored"] == sum(1 for point in history["points"] if point["score"] is not None)


def test_a_currency_index_opens_its_own_row_not_the_usd_pair() -> None:
    """EURO is not EURUSD: the reference prints the index as an asset of its own
    (the euro-area economy, the EUR book, 0 on the US-only rows). The route used
    to alias it to the pair and print the pair's score under the index's name."""
    table = scorecard_service.edgefinder_table()
    for display, pair in (("EURO", "EURUSD"), ("JP-YEN", "USDJPY")):
        pack = client.get(f"/api/assets/{display}/scorecard-pack").json()
        row = scorecard_service.edgefinder_row(display, table)
        assert pack["symbol"] == display and pack["asset_class"] == "currency_index"
        assert pack["edgefinder"]["score"] == row["score"] == pack["score_split"]["total"] == pack["total_score"]["total"]
        assert pack["fx_scorecard"] is None
        rows = _rows(pack)
        for label, key in KEY_OF.items():
            printed = rows[label]
            assert [leg["role"] for leg in printed["legs"]] == ["own"], (display, label)
            assert printed["edgefinder_mark"] == row["cells"][key]["value"], (display, label)
        for label in ("Non-Farm Payroll", "Weekly Jobless Claims", "ADP Employment Change", "JOLTS Job Openings"):
            assert rows[label]["standalone_empty"] is True and rows[label]["actual"] == 0, (display, label)
        # The pair keeps its own, separate row.
        assert scorecard_service.edgefinder_row(pair, table)["symbol"] == pair


def test_the_worker_writes_the_currency_index_history(monkeypatch) -> None:
    from jobs import persist_daily

    stored = {}
    monkeypatch.setattr(persist_daily.history_store, "append_score_snapshot_once",
                        lambda symbol, score, calculated_at, model_version="edgefinder-v0", reference_score=None:
                        stored.update(symbol=symbol, score=score, reference_score=reference_score))
    persist_daily._persist_score("EURO")
    assert stored == {"symbol": "EURO", "score": None,
                      "reference_score": scorecard_service.edgefinder_row("EURO")["score"]}


def test_the_heatmap_and_the_scorecards_print_one_record_per_release() -> None:
    """Every euro-area release the EU Economic Heatmap reads from the store is the
    record the EURO and DAX scorecards print for that row: same store key, same
    actual, forecast and date. Matching by store key, never by label, is what
    keeps "CPI YoY" (EU) apart from "CPI YoY" (US)."""
    heatmap = client.get("/api/economic-heatmap/eu/releases").json()
    by_key = {row["live"]["key"]: row["live"] for row in heatmap["rows"]
              if isinstance(row.get("live"), dict) and row["live"].get("key") and row["live"].get("actual") is not None}
    assert by_key, "the EU heatmap reads no release from the store on this machine"
    for symbol in ("EURO", "GER40"):
        printed = {row["series"]: row for row in _rows(client.get(f"/api/assets/{symbol}/scorecard-pack").json()).values()
                   if row.get("series")}
        shared = sorted(set(by_key) & set(printed))
        assert shared, symbol
        for key in shared:
            live, row = by_key[key], printed[key]
            assert (row["actual"], row["forecast"], row["period"]) == (live["actual"], live["forecast"], live["date"][:10]), (symbol, key)
            assert row["region"] == "EU", (symbol, key)
