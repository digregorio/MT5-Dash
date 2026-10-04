"""Crowd sentiment adapter — retail positioning (FXSSI Current Ratio).

The reference dashboard publishes a "Crowd sentiment signal" block with
Long / Short shares and a Bullish / Bearish *bias* that votes in the Sentiment
section of the Asset Scorecard. ``bias`` is the **contrarian signal**: a
long-heavy book reads Bearish (fade the crowd), a short-heavy book Bullish —
exactly like the source page's own buy/sell flag, which travels alongside as
``source_signal`` for provenance.

Calibrated on the reference prints: 16/09/2026 shows the GOLD card **Bullish**
beside a ~90% short book, and 30/09/2026 prints Sentiment −1 = COT net +1,
weekly change −1, crowd −1 beside a 66% long book. Both agree only under the
contrarian reading, with a neutral band for a balanced book (the FX pages
print "Crowd is mixed" / Neutral for EURUSD and GBPAUD, whose books are within
10 p.p. of flat).

Sources
-------
* FXSSI ``https://fxssi.com/tools/current-ratio`` — no API, HTML parse. The
  markup is stable enough to parse by regex on the row widget; if FXSSI
  restructures the page the parse returns nothing (never a wrong number).
* Myfxbook ``get-community-outlook`` — official free API, needs a free account
  (``MYFXBOOK_EMAIL`` / ``MYFXBOOK_PASSWORD``). Used when credentials exist.

No credential is configured in this deployment, so FXSSI is the active source.
"""
from __future__ import annotations

import json
import logging
import os
import re
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Optional

from core.protocols import ProviderError
from providers.feed_cache import fetch_cached

logger = logging.getLogger(__name__)
UTC = timezone.utc

FXSSI_URL = "https://fxssi.com/tools/current-ratio"
MYFXBOOK_BASE = "https://www.myfxbook.com/api"
_USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)
_TIMEOUT_SECONDS = 20
_CACHE_TTL = timedelta(minutes=30)
# The source is an HTML page (~1 MB) with no API; poll at most every half hour
# and tolerate a day-old copy if it is unreachable.
_DISK_TTL_SECONDS = 1800.0
_DISK_STALE_GRACE_SECONDS = 86_400.0

# Threshold (in percentage points) above which the crowd is clearly one-sided.
# Below it the reading is reported as Neutral rather than being forced to pick.
_BIAS_THRESHOLD = 10.0

# Site symbol -> canonical symbol used by the catalog.
SYMBOL_MAP = {
    "XAUUSD": "XAUUSD",
    "XAGUSD": "XAGUSD",
    "EURUSD": "EURUSD",
    "GBPUSD": "GBPUSD",
    "USDJPY": "USDJPY",
    "AUDUSD": "AUDUSD",
    "USDCAD": "USDCAD",
    "USDCHF": "USDCHF",
    "NZDUSD": "NZDUSD",
    "EURJPY": "EURJPY",
    "GBPJPY": "GBPJPY",
    "AUDJPY": "AUDJPY",
    "EURAUD": "EURAUD",
    "EURGBP": "EURGBP",
    "EURCHF": "EURCHF",
    "GBPCHF": "GBPCHF",
    # Indices (Myfxbook community outlook only; FXSSI publishes no indices).
    # Aliases resolve to the same underlying: WS30/SP500/US2000/GER30/AUS200
    # are broker variants of the catalog instruments.
    "NAS100": "NAS100",
    "US30": "US30",
    "WS30": "US30",
    "US500": "US500",
    "SP500": "US500",
    "RUSSELL": "RUSSELL",
    "US2000": "RUSSELL",
    "GER40": "GER40",
    "GER30": "GER40",
    "UK100": "UK100",
    "JPN225": "JPN225",
    "AU200": "AU200",
    "AUS200": "AU200",
    "VIX": "VIX",
}

_ROW_RE = re.compile(
    r'<div class="symbol">([A-Z0-9]+)</div>\s*<div class="ratio">(.{0,1200}?)'
    r'<div class="signal (buy|sell|neutral)"></div>',
    re.S,
)
_LONG_RE = re.compile(r'ratio-bar-left"\s*style="width:\s*(\d+(?:\.\d+)?)%')
_SHORT_RE = re.compile(r'ratio-bar-right"\s*style="width:\s*(\d+(?:\.\d+)?)%')


@dataclass
class CrowdSentiment:
    symbol: str
    long_pct: float | None
    short_pct: float | None
    source_signal: str | None
    source: str
    observed_at: str

    @property
    def bias(self) -> str | None:
        """The contrarian signal of the book, with a neutral band for balance.

        A net-long crowd reads Bearish (fade the crowd), net-short Bullish —
        the same direction as the source page's own buy/sell flag. Neutral
        within 10 p.p. of flat (the reference's "Crowd is mixed", e.g. EURUSD
        52/48). The book itself stays visible in long_pct/short_pct; the
        source flag travels as ``source_signal`` for provenance.
        """
        if self.long_pct is None or self.short_pct is None:
            return None
        edge = self.long_pct - self.short_pct
        if edge >= _BIAS_THRESHOLD:
            return "Bearish"  # fade the net-long crowd
        if edge <= -_BIAS_THRESHOLD:
            return "Bullish"  # fade the net-short crowd
        return "Neutral"

    def as_dict(self) -> dict:
        return {
            "symbol": self.symbol,
            "long_pct": self.long_pct,
            "short_pct": self.short_pct,
            "bias": self.bias,
            "source_signal": self.source_signal,
            "source": self.source,
            "observed_at": self.observed_at,
            "method_note": (
                "Retail positioning share; the bias is the contrarian signal "
                "(net-long book reads Bearish), neutral within 10 p.p. of "
                "flat (the reference's \"Crowd is mixed\"). The source's own "
                "buy/sell flag travels as source_signal for provenance."
            ),
        }


def _fetch(url: str, timeout: float = _TIMEOUT_SECONDS) -> str:
    request = urllib.request.Request(url, headers={"User-Agent": _USER_AGENT})
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return response.read().decode("utf-8", "replace")
    except (urllib.error.URLError, urllib.error.HTTPError, OSError) as exc:
        raise ProviderError("sentiment_unavailable", f"sentiment fetch failed: {exc}") from exc


def parse_fxssi(html: str, observed_at: str) -> dict[str, CrowdSentiment]:
    """Parse the Current Ratio table. Returns only rows it could read fully."""
    readings: dict[str, CrowdSentiment] = {}
    for site_symbol, body, signal in _ROW_RE.findall(html):
        canonical = SYMBOL_MAP.get(site_symbol.upper())
        if canonical is None:
            continue
        long_match = _LONG_RE.search(body)
        short_match = _SHORT_RE.search(body)
        if not long_match or not short_match:
            continue
        readings[canonical] = CrowdSentiment(
            symbol=canonical,
            long_pct=float(long_match.group(1)),
            short_pct=float(short_match.group(1)),
            source_signal=signal,
            source="FXSSI Current Ratio",
            observed_at=observed_at,
        )
    return readings


class CrowdSentimentAdapter:
    """FXSSI Current Ratio, cached; Myfxbook when credentials are configured."""

    name = "crowd_sentiment"

    def __init__(self, timeout: float = _TIMEOUT_SECONDS) -> None:
        self._timeout = timeout
        self._cached: tuple[datetime, dict[str, CrowdSentiment]] | None = None
        self._origin = "unknown"

    def readings(self, *, force: bool = False) -> dict[str, CrowdSentiment]:
        now = datetime.now(tz=UTC)
        if not force and self._cached is not None:
            stamp, cached = self._cached
            if now - stamp < _CACHE_TTL:
                return cached
        stamp = now.isoformat()
        myfxbook = self._myfxbook_readings(stamp)
        if myfxbook:
            parsed = myfxbook
        else:
            try:
                body, self._origin = fetch_cached(
                    "fxssi_current_ratio",
                    lambda: _fetch(FXSSI_URL, self._timeout),
                    _DISK_TTL_SECONDS,
                    _DISK_STALE_GRACE_SECONDS,
                )
            except ProviderError:
                raise
            parsed = parse_fxssi(body, stamp)
        if not parsed:
            raise ProviderError("sentiment_unavailable", "no crowd readings could be parsed")
        self._cached = (now, parsed)
        return parsed

    def reading_for(self, symbol: str) -> CrowdSentiment | None:
        try:
            return self.readings().get(symbol.upper())
        except ProviderError as exc:
            logger.warning("crowd sentiment unavailable: %s", exc.code)
            return None

    def status(self) -> dict:
        try:
            readings = self.readings()
        except ProviderError as exc:
            return {"status": "unavailable", "reason": exc.code}
        return {
            "status": "live",
            "source": next(iter(readings.values())).source,
            "origin": self._origin,
            "symbols": len(readings),
        }

    # --- Myfxbook (optional; needs a free account) ---------------------------
    def _myfxbook_readings(self, observed_at: str) -> dict[str, CrowdSentiment]:
        email = os.getenv("MYFXBOOK_EMAIL")
        password = os.getenv("MYFXBOOK_PASSWORD")
        if not email or not password:
            return {}
        try:
            session = self._myfxbook_session(email, password)
            if not session:
                return {}
            raw = _fetch(
                f"{MYFXBOOK_BASE}/get-community-outlook.json?"
                + urllib.parse.urlencode({"session": session}),
                self._timeout,
            )
            payload = json.loads(raw)
        except (ProviderError, ValueError) as exc:
            logger.warning("myfxbook sentiment failed: %s", exc)
            return {}
        readings: dict[str, CrowdSentiment] = {}
        for row in payload.get("symbols", []) if isinstance(payload, dict) else []:
            name = str(row.get("name", "")).replace("/", "").upper()
            canonical = SYMBOL_MAP.get(name)
            if canonical is None:
                continue
            long_pct = _as_float(row.get("longPercentage"))
            short_pct = _as_float(row.get("shortPercentage"))
            if long_pct is None or short_pct is None:
                continue
            # Myfxbook publishes 0/0 (and unanimous 100/0) for symbols with no
            # community positions: not a crowd, so never a signal.
            if long_pct + short_pct == 0 or sorted((long_pct, short_pct)) == [0, 100]:
                continue
            readings[canonical] = CrowdSentiment(
                symbol=canonical,
                long_pct=long_pct,
                short_pct=short_pct,
                source_signal=None,
                source="Myfxbook Community Outlook",
                observed_at=observed_at,
            )
        return readings

    def _myfxbook_session(self, email: str, password: str) -> str | None:
        raw = _fetch(
            f"{MYFXBOOK_BASE}/login.json?" + urllib.parse.urlencode({"email": email, "password": password}),
            self._timeout,
        )
        payload = json.loads(raw)
        if payload.get("error"):
            logger.warning("myfxbook login error: %s", payload.get("message"))
            return None
        return payload.get("session")


def _as_float(value: object) -> float | None:
    try:
        return float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None


if __name__ == "__main__":  # pragma: no cover - manual probe
    adapter = CrowdSentimentAdapter()
    print(json.dumps(adapter.status(), indent=2))
    for symbol, reading in sorted(adapter.readings().items()):
        print(reading.as_dict())
