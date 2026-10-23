"""Test suite guard: the tests must always run in fixture mode.

A developer machine may hold a real ``.env`` (live API key). Force the config
module into fixture mode after import so no test can reach the network;
phase-3 tests that need live mode enable it explicitly via monkeypatch with
fake adapters.
"""
from __future__ import annotations

import os

# Blank (not setdefault) so a key present in the OS environment itself is
# also defeated: dotenv never overrides existing variables, and config.py
# reads os.getenv at import. This guarantees fixture mode whether the real
# key comes from the user's environment variables or from .env.
os.environ["MARKET_DATA_API_KEY"] = ""
os.environ["FRED_API_KEY"] = ""
os.environ["SENTIMENT_API_KEY"] = ""
os.environ["OPTIONS_API_KEY"] = ""
# The AI pages (AI News Feed / Geopolitical Risk) call a paid model endpoint;
# a developer's real key must never make the suite reach the network.
os.environ["VYCEAI_API_KEY"] = ""
# The keyless options provider needs no key, so blanking OPTIONS_API_KEY is not
# enough to keep the suite offline: a developer's `.env` (or shell) may select it.
# Pin the provider to the keyed path, which the blanked key then disables.
os.environ["OPTIONS_PROVIDER"] = "tradier"

# Same reasoning for the live allowlist: config derives the default from the
# provider registry (every mapped symbol), but a stray LIVE_SYMBOL_ALLOWLIST
# exported in a developer's shell would silently narrow it and make coverage
# tests assert against one machine's environment. Tests that need a specific
# allowlist set it explicitly with monkeypatch.
os.environ.pop("LIVE_SYMBOL_ALLOWLIST", None)

# The release-refresh worker launches headless Chrome (an external process and
# a real network hit) — never acceptable inside a test run, regardless of the
# developer's machine settings.
os.environ["RELEASES_REFRESH_ON_STARTUP"] = "0"

import json  # noqa: E402
import tempfile  # noqa: E402
from pathlib import Path  # noqa: E402

import config  # noqa: E402  (must come after the env guard)
from providers import ai_commentary  # noqa: E402
from providers import sentiment as _sentiment  # noqa: E402

# The AI pages memoize their last run under data/store/ai_news. That file is
# produced by normal use, so a developer who ever clicked "Generate" would
# otherwise change the GET payloads these tests assert on.
ai_commentary.STORE = Path(tempfile.mkdtemp(prefix="ai-news-tests-"))

# FXSSI needs no key, so blanking credentials does not keep the crowd column
# offline: without this every run read whatever book the feed (or its 24 h
# disk copy) held, and a pinned Top Setups count moved by one cell between two
# runs of the same day. Every adapter serves the frozen book instead
# (``scripts/snapshot_fxssi_book.py``); a test that needs another book still
# monkeypatches ``crowd_service._live_readings`` or its own adapter.
_FROZEN_BOOK = json.loads(
    (Path(__file__).resolve().parent / "fixtures" / "crowd_reference" / "fxssi_book.json").read_text(encoding="utf-8")
)
_sentiment.freeze_adapters(_FROZEN_BOOK)

# The release store has no key to blank: every read goes to
# data/store/releases, which is live and untracked (data/ is gitignored), and a
# sweep revises prints (D-27) — the revised JP CPI ``previous`` of 23/10 moved
# eleven pinned Top Setups cells between two runs of the same suite. The suite
# reads the versioned snapshot instead (``scripts/snapshot_release_store.py``),
# the release-store counterpart of the two frozen books above. The harnesses
# that MEASURE the live store (``scripts/audit_asset_scorecard_parity.py``,
# ``scripts/tools/top_setups_diff.py --live``) do not call this freeze.
from providers import investing_calendar as _investing_calendar  # noqa: E402

_investing_calendar.freeze_releases(
    Path(__file__).resolve().parent / "fixtures" / "releases_reference" / "store"
)

# CFTC is keyless and public, so no blanked key keeps the suite offline: the
# probe and the fetch reached it every run, and the weekly report rolled the
# pinned fixture-mode counts (the 20/10 report landed 23/10 19:30 UTC and moved
# the AS cot marks and the Top Setups cot cells between two runs). The suite
# reads the reference's own report week instead
# (``fixtures/cot_reference/cftc_rows.json``, the 2026-10-13 report back 20
# weeks — ``scripts/snapshot_cot_rows.py``), the CFTC counterpart of the frozen
# books above. The harnesses that measure the live feed
# (``scripts/audit_asset_scorecard_parity.py``) do not call this freeze.
from api import cot_service as _cot_service  # noqa: E402
from api import enrichment_service as _enrichment_service  # noqa: E402

_COT_SNAPSHOT = json.loads(
    (Path(__file__).resolve().parent / "fixtures" / "cot_reference" / "cftc_rows.json").read_text(encoding="utf-8")
)
_enrichment_service.freeze_cot_history(_COT_SNAPSHOT)
_cot_service.freeze_cot_series(_COT_SNAPSHOT)

# The remaining stores have no key to blank either: the daily bars (the AS/TS/
# Top Setups marks, market coverage, the heatmaps), the deep scenario archive
# (the occurrence counts REF-57 pins), the score history (the indicator's
# stored signal) and the PCR / CFTC / crowd snapshots are all written by the
# live worker under data/store (git-ignored), so a checkout without that store
# skipped the pinned modules -- and this machine's worker moved them (the
# 24/10 broker-day bar reversed a trade-plan pin). The suite reads the
# versioned snapshot instead (``scripts/snapshot_stores.py``, cut at the
# captures' session like the release snapshot above). The harnesses that
# MEASURE the live store do not call this freeze.
from api import crowd_service as _crowd_service  # noqa: E402
from api import others_service as _others_service  # noqa: E402
from api import scenario_backtests_service as _scenario_service  # noqa: E402
from data import history as _history  # noqa: E402

_STORE_SNAPSHOT = Path(__file__).resolve().parent / "fixtures" / "store_reference"
_history._DAILY_DIR = _STORE_SNAPSHOT / "daily_bars"
_history._HISTORY_DIR = _STORE_SNAPSHOT / "score_history"
_history._PCR_DIR = _STORE_SNAPSHOT / "pcr_history"
_crowd_service._STORE_DIR = _STORE_SNAPSHOT / "crowd_history"
_others_service.STORE = _STORE_SNAPSHOT
_scenario_service._DEEP_DIR = _STORE_SNAPSHOT / "scenario_bars"

config.MARKET_DATA_API_KEY = None
config.LIVE_PROVIDER_ENABLED = False
config.FRED_API_KEY = None
config.OPTIONS_API_KEY = None
config.OPTIONS_PROVIDER = "tradier"
config.VYCEAI_API_KEY = None


import pytest  # noqa: E402


@pytest.fixture(autouse=True)
def _clear_provider_caches():
    """One test's COT/top-setups cache must not answer another test's question.

    The services memoize per process (a weekly dataset and a 1h table); a test
    that seeds a store or an adapter would otherwise inherit the previous
    test's payload and assert against the wrong status.
    """
    from api import enrichment_service, scorecard_service
    from providers.sentiment import shared_adapter

    with enrichment_service._COT_LOCK:
        enrichment_service._COT_CACHE.clear()
    scorecard_service._TOP_SETUPS_CACHE.clear()
    shared_adapter().reset()
    yield
