"""Coverage contracts: every catalog asset is priceable, and honestly so.

Hermetic — no network. These tests pin the invariants that make "the same
assets on every tab" true: a mapping for each catalog instrument, an explicit
and self-describing stand-in whenever the provider will not serve the
instrument itself, sign inversion only where the stand-in moves opposite, and a
persistence sweep that actually covers what it claims to.
"""
from __future__ import annotations

import json
from datetime import date, timedelta

import pytest

import config
from api import scorecard_service as service
from api.catalog import ASSETS
from api.provider_registry import (
    PROXIED_SYMBOLS,
    mapping_for,
    mapped_symbols,
    signal_inversion_for,
)
from api.provider_registry import SymbolMapping
from data import history as history_store
from data import store
from jobs import persist_daily
from providers.cot import CFTC_CONTRACT_MAP, NO_CFTC_REPORT

PROVIDER = "twelvedata"
CATALOG = [asset["symbol"] for asset in ASSETS]


# --- mapping coverage --------------------------------------------------------


def test_every_catalog_instrument_has_an_explicit_mapping():
    mapped = mapped_symbols(PROVIDER)
    assert set(CATALOG) <= mapped, sorted(set(CATALOG) - mapped)
    # And the table holds nothing the catalog cannot show.
    assert mapped == set(CATALOG)


def test_every_mapping_is_self_describing():
    for symbol in CATALOG:
        mapping = mapping_for(symbol, PROVIDER)
        assert isinstance(mapping, SymbolMapping)
        assert mapping.provider_symbol, symbol
        assert mapping.instrument_type, symbol
        if mapping.is_proxy:
            # A stand-in must name what it stands in for, and say so to the user.
            assert len(mapping.proxy_of) > 10, symbol
            assert mapping.proxy_of in mapping.provenance(), symbol
        else:
            assert mapping.provenance().startswith(mapping.provider_symbol)


def test_sign_inversion_is_declared_only_for_bond_price_proxies():
    inverted = {symbol for symbol in PROXIED_SYMBOLS if signal_inversion_for(symbol, PROVIDER)}
    # Treasury *yields* move opposite to the bond ETFs that stand in for them.
    assert inverted == {"US10Y", "US02Y"}
    for symbol in inverted:
        mapping = mapping_for(symbol, PROVIDER)
        assert mapping is not None and mapping.is_proxy
        assert "opposite" in mapping.provenance()


def test_no_cftc_report_list_is_disjoint_from_the_contract_map():
    """A symbol cannot be both mapped and listed as having no report."""
    overlap = set(NO_CFTC_REPORT) & set(CFTC_CONTRACT_MAP)
    assert not overlap, sorted(overlap)
    for symbol in NO_CFTC_REPORT:
        assert symbol in CATALOG, symbol
    for symbol, code in CFTC_CONTRACT_MAP.items():
        assert symbol in CATALOG, symbol
        assert code and code.strip() == code


# --- trend reading under a proxy --------------------------------------------


def _rising_daily_sample(*_args, **_kwargs):
    start = date(2026, 1, 1)
    rows = [(f"{start}T00:00:00+00:00", 100.0 + index) for index in range(60)]
    from datetime import datetime

    return {"rows": [(datetime.fromisoformat(stamp), close) for stamp, close in rows], "source": "provider"}


def test_yield_proxy_inverts_the_trend_and_others_do_not(monkeypatch):
    monkeypatch.setattr(service.history_store, "daily_sample", _rising_daily_sample)
    # Same rising series for both: SPY stands in for US500 directly, TLT stands
    # in for the 10-year yield in reverse (a bond rally is a yield fall).
    equity = service._technical_signal({"symbol": "US500"})
    yield_ = service._technical_signal({"symbol": "US10Y"})
    assert equity["normalized_value"] > 0
    assert yield_["normalized_value"] < 0
    assert equity["proxy"] and "SPY" in equity["proxy"]
    assert yield_["proxy"] and "sign inverted" in yield_["proxy"]
    assert "Priced via" in yield_["method"]


def test_direct_instrument_carries_no_proxy_provenance(monkeypatch):
    monkeypatch.setattr(service.history_store, "daily_sample", _rising_daily_sample)
    reading = service._technical_signal({"symbol": "XAUUSD"})
    assert reading["proxy"] is None
    assert "proxy" not in str(reading["source"]).lower()


# --- last-good cache timeframe ----------------------------------------------


def test_cached_snapshot_is_not_served_under_a_different_timeframe(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "_LAST_GOOD_DIR", tmp_path)
    payload = {
        "symbol": "XAUUSD",
        "capability": "ohlcv",
        "timeframe": "1D",
        "source": "Twelve Data (XAU/USD)",
        "provider_symbol": "XAU/USD",
        "observed_at": "2026-09-11T00:00:00+00:00",
        "retrieved_at": "2026-09-11T00:00:00+00:00",
        "warnings": [],
        "records": [{"timestamp": "2026-09-11T00:00:00+00:00", "open": 1, "high": 2, "low": 1, "close": 2, "volume": None}],
    }
    (tmp_path / "XAUUSD_ohlcv.json").write_text(json.dumps(payload), encoding="utf-8")
    from api import market_data_service as market

    assert market.cached_snapshot("XAUUSD", "ohlcv", timeframe="1D") is not None
    # A daily series must never answer a 4H request.
    assert market.cached_snapshot("XAUUSD", "ohlcv", timeframe="4H") is None


def test_legacy_cache_entries_without_a_timeframe_stay_usable():
    legacy = {"records": [{"close": 1}]}
    assert store.last_good_matches_timeframe(legacy, "1D") is True
    assert store.last_good_matches_timeframe(legacy, "4H") is False
    assert store.last_good_matches_timeframe({"timeframe": "1H", "records": []}, "1H") is True


# --- persistence sweep -------------------------------------------------------


def _write_bars(directory, symbol, rows, source, requested_points, updated_hours_ago: float = 0.0):
    from datetime import datetime, timezone

    directory.mkdir(parents=True, exist_ok=True)
    bars = [
        {"date": (date(2026, 9, 1) + timedelta(days=index)).isoformat(), "close": 100 + index}
        for index in range(rows)
    ]
    written = datetime.now(tz=timezone.utc) - timedelta(hours=updated_hours_ago)
    (directory / f"{symbol}.json").write_text(
        json.dumps({
            "symbol": symbol,
            "source": source,
            "requested_points": requested_points,
            "updated_at": written.isoformat(),
            "bars": bars,
        }),
        encoding="utf-8",
    )


def test_current_requires_provider_source_recent_bars_and_depth(tmp_path, monkeypatch):
    monkeypatch.setattr(history_store, "_DAILY_DIR", tmp_path)
    # Fixture seeds are never "current": the sweep exists to replace them.
    _write_bars(tmp_path, "FIXT", 40, "fixture_seed", 40)
    assert history_store.daily_bars_are_current("FIXT", 4, wanted_rows=800) is False
    # A shallow provider store whose fetch never asked for more is a real gap.
    _write_bars(tmp_path, "SHALLOW", 40, "provider", 40)
    assert history_store.daily_bars_are_current("SHALLOW", 4, wanted_rows=800) is False
    # Once the deep fetch has been attempted, fewer bars means the provider
    # simply has less history — it must not be refetched on every boot.
    _write_bars(tmp_path, "THIN", 300, "provider", 800)
    assert history_store.daily_bars_are_current("THIN", 4, wanted_rows=800) is True
    # Deep enough and recent enough.
    _write_bars(tmp_path, "DEEP", 800, "provider", 800)
    assert history_store.daily_bars_are_current("DEEP", 4, wanted_rows=800) is True
    # Deep enough but the newest bar is far in the past.
    _write_bars(tmp_path, "OLD", 800, "provider", 800)
    payload = json.loads((tmp_path / "OLD.json").read_text(encoding="utf-8"))
    first = date(2020, 1, 1)
    payload["bars"] = [
        {"date": (first + timedelta(days=index)).isoformat(), "close": 100}
        for index in range(800)
    ]
    (tmp_path / "OLD.json").write_text(json.dumps(payload), encoding="utf-8")
    assert history_store.daily_bars_are_current("OLD", 4, wanted_rows=800) is False


def test_persist_missing_skips_symbols_that_are_already_current(monkeypatch):
    """A restart must not spend provider credits on symbols already covered."""
    monkeypatch.setattr(history_store, "daily_bars_are_current", lambda *a, **k: True)
    monkeypatch.setattr(history_store, "stored_daily_bar_state", lambda symbol: {"rows": 800})
    monkeypatch.setattr(history_store, "hours_since_last_write", lambda symbol: 0.0)
    calls: list[str] = []

    def _boom(symbol, points=None):
        calls.append(symbol)
        raise AssertionError("must not fetch a current symbol")

    monkeypatch.setattr(persist_daily, "persist_bars", _boom)
    summary = persist_daily.persist_missing(symbols=["XAUUSD", "EURUSD"])
    assert calls == []
    assert summary["already_current"] == 2
    assert summary["refreshed"] == 0


def test_trend_windows_match_the_reference_rule():
    """The reference's "4H / Daily Chart Trend" is SMA(3) against SMA(14).

    Pinned as constants so a refactor cannot quietly change the reading: the
    matrix snapshot was used to verify the rule (GOLD's trend cell is negative
    where its SMA3/SMA14 spread is −1.06%).
    """
    assert service._TREND_FAST == 3
    assert service._TREND_SLOW == 14
    assert service._TREND_MIN_BARS == 14
    assert service._crossover_verdict(2.0, 1.0) == "Bullish"
    assert service._crossover_verdict(1.0, 2.0) == "Bearish"
    assert service._crossover_verdict(1.0, 1.0) == "Neutral"
    assert service._crossover_verdict(None, 1.0) is None
    assert service._sma([1, 2, 3, 4], 3) == pytest.approx(3.0)
    assert service._sma([1, 2], 3) is None


def test_persist_missing_defaults_to_the_whole_live_allowlist():
    allowed = {part.strip().upper() for part in config.LIVE_SYMBOL_ALLOWLIST.split(",") if part.strip()}
    assert set(CATALOG) <= allowed, sorted(set(CATALOG) - allowed)


def test_memoised_store_reads_never_serve_a_stale_version(tmp_path, monkeypatch):
    """The read cache is keyed on the file version, so a refresh is visible.

    This is the guard for the performance fix: without it the cache could hide a
    freshly persisted bar, and the trend would silently lag the market.
    """
    monkeypatch.setattr(history_store, "_DAILY_DIR", tmp_path)
    history_store.reset_daily_caches()
    _write_bars(tmp_path, "CACHED", 40, "provider", 800)
    first = history_store.daily_sample("CACHED", min_rows=30)
    assert first is not None and first["rows"][-1][1] == 139.0

    # A refresh writes a longer series ending higher: the next read must see it.
    _write_bars(tmp_path, "CACHED", 60, "provider", 800)
    second = history_store.daily_sample("CACHED", min_rows=30)
    assert second is not None
    assert len(second["rows"]) == 60
    assert second["rows"][-1][1] == 159.0
    assert second is not first
    history_store.reset_daily_caches()


def test_refresh_honours_the_cooldown_but_fills_real_gaps(monkeypatch, tmp_path):
    """A sweep refetches on schedule, and always for a gap — never in between."""
    monkeypatch.setattr(history_store, "_DAILY_DIR", tmp_path)
    depth = config.PERSIST_DAILY_POINTS  # the sweep asks for this much history
    _write_bars(tmp_path, "FRESH", depth, "provider", depth)  # written just now
    calls: list[str] = []

    def _record(symbol, points=None):
        calls.append(symbol)
        return {"symbol": symbol, "ok": True}

    monkeypatch.setattr(persist_daily, "persist_bars", _record)

    # Written moments ago and deep enough: covered by the cooldown.
    summary = persist_daily.persist_missing(symbols=["FRESH", "GAP"], max_age_days=3, cooldown_hours=8)
    assert calls == ["GAP"], calls  # GAP has no store at all
    assert summary["already_current"] == 1
    assert summary["refreshed"] == 1

    # Once the cooldown has elapsed, a covered symbol is refreshed again — this
    # is what keeps a daily-bar reading from drifting behind the market.
    calls.clear()
    _write_bars(tmp_path, "STALE_WRITE", depth, "provider", depth, updated_hours_ago=9)
    persist_daily.persist_missing(symbols=["STALE_WRITE"], max_age_days=3, cooldown_hours=8)
    assert calls == ["STALE_WRITE"]

    # Provenance we cannot date is treated as needing a refresh, not as covered.
    (tmp_path / "UNDATED.json").write_text(
        json.dumps({
            "symbol": "UNDATED",
            "source": "provider",
            "requested_points": 800,
            "bars": [
                {"date": (date(2026, 9, 1) + timedelta(days=index)).isoformat(), "close": 100}
                for index in range(800)
            ],
        }),
        encoding="utf-8",
    )
    calls.clear()
    persist_daily.persist_missing(symbols=["UNDATED"], max_age_days=3, cooldown_hours=8)
    assert calls == ["UNDATED"]


def test_technical_signal_never_reads_the_fixture_hash(monkeypatch):
    """With no stored bars the reading is missing, not a guessed verdict."""
    monkeypatch.setattr(service.history_store, "daily_sample", lambda *a, **k: None)
    for symbol in ("XAUUSD", "EURUSD", "US500"):
        reading = service._technical_signal({"symbol": symbol})
        assert reading["signal"] is None
        assert reading["status"] == "missing"
        assert pytest.approx(0.0) == (reading["normalized_value"] or 0.0)
