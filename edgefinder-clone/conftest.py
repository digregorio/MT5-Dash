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

import config  # noqa: E402  (must come after the env guard)

config.MARKET_DATA_API_KEY = None
config.LIVE_PROVIDER_ENABLED = False
config.FRED_API_KEY = None
config.OPTIONS_API_KEY = None
config.OPTIONS_PROVIDER = "tradier"
