"""Instrument-name aliases: one market under every name a platform gives it.

Hermetic — no network. Guards the problem this table exists to solve: a name
that fails to resolve is indistinguishable from a broken data source, so a
naming mismatch used to look exactly like missing data.
"""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

from fastapi.testclient import TestClient

from api import aliases
from api.main import app, find_asset

client = TestClient(app)
REPO_ROOT = Path(__file__).resolve().parents[1]


# --- the table itself ----------------------------------------------------------


def test_no_alias_means_two_instruments():
    # One name resolving to two symbols would silently serve the wrong price.
    assert aliases.alias_collisions() == {}


def test_every_reference_page_name_is_recognized():
    missing = [name for name in aliases.REFERENCE_PAGE_NAMES if not aliases.is_known_name(name)]
    assert missing == []


def test_platform_names_resolve_to_the_catalog_instrument():
    # The exact confusions that motivated the table.
    expected = {
        "Dow Jones": "US30",
        "DOW": "US30",
        "DJI": "US30",
        "DJIA": "US30",
        "Dow Jones Industrial Average": "US30",
        "NASDAQ": "NAS100",
        "Nasdaq 100": "NAS100",
        "US100": "NAS100",
        "NDX": "NAS100",
        "SPX500": "US500",
        "S&P 500": "US500",
        "DAX": "GER40",
        "NIKKEI": "JPN225",
        "FTSE": "UK100",
        "GOLD": "XAUUSD",
        "SILVER": "XAGUSD",
        "WTI": "USOIL",
        "BRENT": "UKOIL",
    }
    for name, canonical in expected.items():
        assert aliases.resolve(name) == canonical, name


def test_matching_ignores_case_spaces_and_separators():
    for name in ("us30", "US 30", "us-30", "US_30", "US30"):
        assert aliases.resolve(name) == "US30", name


def test_broker_suffix_is_stripped_only_when_the_remainder_resolves():
    assert aliases.resolve("XAUUSDm") == "XAUUSD"
    assert aliases.resolve("US30.cash") == "US30"
    assert aliases.resolve("NAS100.pro") == "NAS100"
    assert aliases.resolve("SPX500.mini") == "US500"
    # An unknown base must never be rewritten into a known instrument.
    assert aliases.resolve("ZQXm") is None
    assert not aliases.is_known_name("ZQXm")


def test_distinct_instruments_never_alias_onto_a_similar_one():
    # Futures and ETF stand-ins sit next to a catalog instrument and must not be
    # merged into it: the right label would carry the wrong market's price.
    for ticker in ("GC", "SI", "CL", "ES", "NQ", "YM", "6E", "DX", "DIA", "SLV", "USO"):
        assert aliases.resolve(ticker) is None, ticker
        assert aliases.is_known_name(ticker), ticker
    assert "COMEX" in aliases.describe("GC")


def test_describe_explains_an_unknown_name():
    assert "not a known instrument name" in aliases.describe("QQZZX")


def test_generated_documentation_is_in_sync_with_the_module():
    """The committed doc is generated — drift means someone edited the wrong file."""
    current = (REPO_ROOT / "docs" / "SYMBOL_ALIASES.md").read_text(encoding="utf-8")
    regenerated = subprocess.run(
        [sys.executable, "-m", "api.aliases"],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=True,
    ).stdout
    assert current == regenerated


# --- API integration -----------------------------------------------------------


def test_every_catalog_instrument_carries_its_aliases():
    from api.catalog import ASSETS

    catalog = {asset["symbol"] for asset in ASSETS}
    assert catalog <= set(aliases.CATALOG_ALIASES)
    for asset in ASSETS:
        assert asset["aliases"] == list(aliases.aliases_for(asset["symbol"])[1:]), asset["symbol"]
        assert asset["symbol"] not in asset["aliases"]


def test_find_asset_accepts_any_accepted_name():
    canonical = find_asset("US30")
    for name in ("Dow Jones", "DOW", "DJI", "DJIA", "us-30", "US30.cash"):
        assert find_asset(name)["symbol"] == canonical["symbol"], name


def test_endpoint_resolves_a_platform_name_and_explains_it():
    response = client.get("/api/instruments/resolve", params={"name": "Dow Jones"})
    assert response.status_code == 200
    body = response.json()
    assert body["resolved"] == "US30"
    assert body["known"] is True
    assert body["canonical_name"] == "Dow Jones Industrial Average"
    assert "US30" in body["explanation"]
    assert "DJI" in body["accepted_names"]


def test_endpoint_distinguishes_out_of_scope_from_unknown():
    out_of_scope = client.get("/api/instruments/resolve", params={"name": "GC"}).json()
    assert out_of_scope["resolved"] is None
    assert out_of_scope["known"] is True
    assert "COMEX" in out_of_scope["explanation"]

    unknown = client.get("/api/instruments/resolve", params={"name": "QQZZX"}).json()
    assert unknown["resolved"] is None
    assert unknown["known"] is False


def test_endpoint_rejects_an_empty_name():
    assert client.get("/api/instruments/resolve", params={"name": ""}).status_code == 422


def test_a_canonical_lookup_resolves_to_itself():
    for canonical in ("XAUUSD", "NAS100", "BTCUSD"):
        assert aliases.resolve(canonical) == canonical


def test_instruments_search_finds_an_asset_by_platform_name():
    body = client.get("/api/instruments", params={"q": "dow"}).json()
    symbols = {item["symbol"] for item in body["items"]}
    assert "US30" in symbols, symbols

    body = client.get("/api/instruments", params={"q": "cable"}).json()
    assert {item["symbol"] for item in body["items"]} == {"GBPUSD"}


def test_report_rows_carry_their_aliases_so_a_search_by_name_finds_them():
    """The Top Setups table's own filter searches these, so they must be present."""
    from api.scorecard_service import get_top_setups

    rows = {row["symbol"]: row for row in get_top_setups()["rows"]}
    assert rows
    for symbol, row in rows.items():
        assert row["aliases"] == list(aliases.aliases_for(symbol)[1:]), symbol
    # "dow" must find US30 through an alias, which is what the table's filter does.
    dow = rows["US30"]
    assert any("dow" in alias.lower() for alias in dow["aliases"])
    assert any("nasdaq" in alias.lower() for alias in rows["NAS100"]["aliases"])


def test_an_out_of_scope_name_is_rejected_with_a_reason():
    response = client.get("/api/assets/GC/overview")
    assert response.status_code == 404
    assert "COMEX" in response.json()["detail"]


def test_a_report_page_accepts_a_platform_name_in_the_path():
    # The whole point: a caller spelling it "Dow Jones" reaches the same data.
    by_symbol = client.get("/api/assets/US30/overview")
    by_name = client.get("/api/assets/Dow%20Jones/overview")
    assert by_symbol.status_code == by_name.status_code == 200
    assert by_symbol.json()["instrument"]["symbol"] == by_name.json()["instrument"]["symbol"] == "US30"
