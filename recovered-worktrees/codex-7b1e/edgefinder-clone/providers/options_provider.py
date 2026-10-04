"""Options adapters — Tradier (keyed) and Yahoo Finance (keyless).

Tradier (Phase 7b, the licensed path) translates the canonical PCR request into
its market-data REST calls:

1. ``GET /markets/options/expirations`` — nearest expiration ≥ today;
2. ``GET /markets/options/chains`` — full chain for that expiry;
3. per-contract day ``volume`` is summed over ``option_type`` (call/put).

Isolated vendor code: failures raise documented ProviderError codes; no raw
vendor payload reaches the API or UI (ARCHITECTURE.md §4, §8). The sandbox
environment serves delayed data and is labeled accordingly — it must never be
presented as ``live``. ``YahooOptionsAdapter`` is the keyless fallback and is
always labeled ``delayed`` (public quotes).
"""
from __future__ import annotations

import http.cookiejar
import json
import logging
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from threading import Lock

from core.protocols import ProviderError

logger = logging.getLogger(__name__)
UTC = timezone.utc

_BASE_URLS = {"live": "https://api.tradier.com/v1", "sandbox": "https://sandbox.tradier.com/v1"}


class RateLimiter:
    """Token-bucket pacing shared with the Twelve Data adapter pattern."""

    def __init__(self, max_calls: int, period_seconds: float, blocking: bool = False) -> None:
        self.max_calls = max_calls
        self.period = period_seconds
        self.blocking = blocking
        self._timestamps: list[float] = []
        self._lock = Lock()

    def acquire(self, blocking: bool | None = None) -> float:
        should_block = self.blocking if blocking is None else blocking
        with self._lock:
            now = time.monotonic()
            self._timestamps = [ts for ts in self._timestamps if now - ts < self.period]
            if len(self._timestamps) >= self.max_calls:
                wait = self.period - (now - self._timestamps[0])
                if not should_block:
                    raise ProviderError("rate_limited", f"retry after {max(0.0, wait):.3f}s")
                if wait > 0:
                    time.sleep(wait)
            self._timestamps.append(time.monotonic())
            return time.monotonic()


class TradierOptionsAdapter:
    name = "tradier"
    capabilities = frozenset({"options_pcr"})

    def __init__(
        self,
        api_key: str,
        environment: str = "live",
        timeout_seconds: float = 10.0,
        retry_attempts: int = 2,
        backoff_seconds: float = 0.5,
        rate_limiter: RateLimiter | None = None,
    ) -> None:
        if not api_key:
            raise ProviderError("missing_api_key", "OPTIONS_API_KEY is required")
        if environment not in _BASE_URLS:
            raise ProviderError("invalid_environment", f"OPTIONS_ENV must be one of {sorted(_BASE_URLS)}")
        self._api_key = api_key
        self._environment = environment
        self._base_url = _BASE_URLS[environment]
        self._timeout = timeout_seconds
        self._retry_attempts = retry_attempts
        self._backoff = backoff_seconds
        self._limiter = rate_limiter or RateLimiter(max_calls=60, period_seconds=60.0, blocking=False)

    # -- internals ---------------------------------------------------------

    def _get(self, path: str, params: dict[str, str] | None = None) -> dict:
        query = f"?{urllib.parse.urlencode(params)}" if params else ""
        url = f"{self._base_url}{path}{query}"
        headers = {
            "Authorization": f"Bearer {self._api_key}",
            "Accept": "application/json",
        }
        last_error: ProviderError | None = None
        for attempt in range(self._retry_attempts + 1):
            self._limiter.acquire(blocking=False)
            try:
                request = urllib.request.Request(url, headers=headers, method="GET")
                with urllib.request.urlopen(request, timeout=self._timeout) as response:
                    return json.loads(response.read().decode("utf-8"))
            except urllib.error.HTTPError as exc:
                if exc.code == 429:
                    raise ProviderError("rate_limited", "Tradier returned HTTP 429") from exc
                if exc.code in (401, 403):
                    raise ProviderError("unauthorized", "Tradier rejected the API key") from exc
                if exc.code == 404:
                    raise ProviderError("not_found", f"Tradier has no data for {params}") from exc
                last_error = ProviderError("upstream_error", f"Tradier HTTP {exc.code}")
            except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as exc:
                last_error = ProviderError("network_error", f"Tradier unreachable: {exc}")
            if attempt < self._retry_attempts:
                time.sleep(self._backoff * (attempt + 1))
        raise last_error or ProviderError("upstream_error", "Tradier request failed")

    # -- public surface ----------------------------------------------------

    def _all_upcoming_expirations(self, proxy_symbol: str, today: datetime) -> list[str]:
        """All upcoming expiration dates for a symbol (sorted ascending)."""
        payload = self._get("/markets/options/expirations", {"symbol": proxy_symbol, "includeAllRoots": "true"})
        expirations = (payload.get("expirations") or {}).get("date") or []
        if isinstance(expirations, str):
            expirations = [expirations]
        return [date for date in expirations if date >= today.date().isoformat()]

    def _nearest_expiration(self, proxy_symbol: str, today: datetime) -> str:
        upcoming = self._all_upcoming_expirations(proxy_symbol, today)
        if not upcoming:
            raise ProviderError("empty_result", f"No upcoming expirations for {proxy_symbol}")
        return upcoming[0]

    def daily_put_call_volume(
        self,
        proxy_symbol: str,
        as_of: datetime | None = None,
        max_expirations: int = 1,
    ) -> dict:
        """Total day volume for calls vs puts across active expirations.

        Contract-level day ``volume`` fields are cumulative trading-day totals
        in Tradier's chain snapshot; summing calls vs puts yields the session
        PCR input. By default only the nearest active expiry is read
        (``max_expirations=1``), matching the reference print. Setting
        ``max_expirations>1`` aggregates the nearest N expirations to match the
        Yahoo adapter's ``all_active_expiries`` mode. Returns
        ``{date, put_volume, call_volume, expirations, environment, status}`` —
        status ``delayed`` on sandbox.
        """
        today = as_of or datetime.now(tz=UTC)
        expirations = self._all_upcoming_expirations(proxy_symbol, today)
        selected = expirations[:max_expirations] if max_expirations else expirations
        if not selected:
            raise ProviderError("empty_result", f"No upcoming expirations for {proxy_symbol}")
        put_volume = 0
        call_volume = 0
        for expiry in selected:
            try:
                payload = self._get("/markets/options/chains", {"symbol": proxy_symbol, "expiration": expiry, "greeks": "false"})
            except ProviderError as exc:
                if exc.code == "empty_result":
                    continue
                raise
            options = ((payload.get("options") or {}).get("option")) or []
            for option in options:
                volume = int(option.get("volume") or 0)
                if str(option.get("option_type", "")).lower() == "put":
                    put_volume += volume
                else:
                    call_volume += volume
        if put_volume + call_volume == 0:
            raise ProviderError("empty_result", f"Tradier chain volumes all zero for {proxy_symbol}")
        result = {
            "date": today.date().isoformat(),
            "put_volume": put_volume,
            "call_volume": call_volume,
            "expirations": len(selected),
            "environment": self._environment,
            "status": "delayed" if self._environment == "sandbox" else "live",
        }
        # Backward-compat: the nearest expiry date is carried alongside the
        # count when only one expiration is aggregated (the default).
        if len(selected) == 1:
            result["expiry"] = selected[0]
        return result

    def strike_open_interest(self, proxy_symbol: str, max_expirations: int = 4) -> dict:
        """Per-strike open interest across the nearest listed expirations.

        The walls view reads the *outstanding* book, not the session's traded
        volume: a wall is the strike where open contracts pile up. Returns
        ``{strikes, spot, expirations, environment, status}`` with one entry per
        strike, calls and puts summed separately.
        """
        today = datetime.now(tz=UTC)
        payload = self._get("/markets/options/expirations", {"symbol": proxy_symbol, "includeAllRoots": "true"})
        expirations = (payload.get("expirations") or {}).get("date") or []
        if isinstance(expirations, str):
            expirations = [expirations]
        upcoming = [date for date in expirations if date >= today.date().isoformat()][:max_expirations]
        if not upcoming:
            raise ProviderError("empty_result", f"No upcoming expirations for {proxy_symbol}")
        strikes: dict[float, dict[str, int]] = {}
        for expiry in upcoming:
            chain = self._get("/markets/options/chains", {"symbol": proxy_symbol, "expiration": expiry, "greeks": "false"})
            for option in ((chain.get("options") or {}).get("option")) or []:
                try:
                    strike = float(option.get("strike"))
                except (TypeError, ValueError):
                    continue
                bucket = strikes.setdefault(strike, {"call_oi": 0, "put_oi": 0, "call_volume": 0, "put_volume": 0})
                open_interest = int(option.get("open_interest") or 0)
                volume = int(option.get("volume") or 0)
                if str(option.get("option_type", "")).lower() == "put":
                    bucket["put_oi"] += open_interest
                    bucket["put_volume"] += volume
                else:
                    bucket["call_oi"] += open_interest
                    bucket["call_volume"] += volume
        if not strikes:
            raise ProviderError("empty_result", f"Tradier chain empty for {proxy_symbol}")
        return {
            "strikes": [{"strike": strike, **bucket} for strike, bucket in sorted(strikes.items())],
            "spot": self._spot(proxy_symbol),
            "expirations": len(upcoming),
            "environment": self._environment,
            "status": "delayed" if self._environment == "sandbox" else "live",
        }

    def _spot(self, proxy_symbol: str) -> float | None:
        """Underlying's last price, or None when the quote endpoint is silent."""
        try:
            payload = self._get("/markets/quotes", {"symbols": proxy_symbol})
        except ProviderError:
            return None
        quote = (payload.get("quotes") or {}).get("quote") or {}
        if isinstance(quote, list):
            quote = quote[0] if quote else {}
        for key in ("last", "close", "prevclose"):
            try:
                value = float(quote.get(key))
            except (TypeError, ValueError):
                continue
            if value > 0:
                return value
        return None

    def health_probe(self, proxy_symbol: str = "SPY") -> None:
        """Cheap availability probe; raises ProviderError when unusable."""
        self._nearest_expiration(proxy_symbol, datetime.now(tz=UTC))


class YahooOptionsAdapter:
    """Keyless options-volume adapter (Yahoo Finance option chain).

    Yahoo's chain endpoint publishes, per contract, the running volume of the
    current session. Summing the call and put legs over every listed expiration
    gives the underlying's session totals — the input both reference pages are
    built on (GOLD is the GLD ETF chain, config.OPTIONS_PROXY_MAP).

    The endpoint needs the same cookie/crumb handshake a browser performs. The
    crumb is cached for the process; no API key is involved. Quotes (and the
    volumes derived from them) are delayed, so results are labeled ``delayed``
    and never ``live``.
    """

    name = "yahoo"
    capabilities = frozenset({"options_pcr"})
    environment = "public"

    def __init__(
        self,
        timeout_seconds: float = 15.0,
        max_expirations: int = 4,
        rate_limiter: RateLimiter | None = None,
        user_agent: str = (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
            "(KHTML, like Gecko) Chrome/139.0.0.0 Safari/537.36"
        ),
    ) -> None:
        self._timeout = timeout_seconds
        self._max_expirations = max(1, max_expirations)
        self._limiter = rate_limiter or RateLimiter(max_calls=60, period_seconds=60.0, blocking=False)
        self._user_agent = user_agent
        self._crumb: str | None = None
        self._opener = urllib.request.build_opener(
            urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar())
        )
        self._opener.addheaders = [("User-Agent", user_agent), ("Accept", "*/*")]

    # -- internals ---------------------------------------------------------

    def _open(self, url: str) -> dict:
        self._limiter.acquire()
        try:
            with self._opener.open(url, timeout=self._timeout) as response:
                return json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            if exc.code == 429:
                raise ProviderError("rate_limited", "Yahoo returned HTTP 429") from exc
            if exc.code in (401, 403):
                self._crumb = None
                raise ProviderError("unauthorized", f"Yahoo HTTP {exc.code} (crumb invalid)") from exc
            raise ProviderError("upstream_error", f"Yahoo HTTP {exc.code}") from exc
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as exc:
            raise ProviderError("network_error", f"Yahoo unreachable: {exc}") from exc

    def _token(self) -> str:
        """Cookie/crumb handshake; the crumb is reused for the whole process."""
        if self._crumb:
            return self._crumb
        self._limiter.acquire()
        try:  # seeds the consent cookie; a 404 is the expected answer
            self._opener.open("https://fc.yahoo.com/", timeout=self._timeout).read()
        except urllib.error.HTTPError:
            pass
        except (urllib.error.URLError, TimeoutError) as exc:
            raise ProviderError("network_error", f"Yahoo cookie endpoint unreachable: {exc}") from exc
        self._limiter.acquire()
        try:
            with self._opener.open(
                "https://query1.finance.yahoo.com/v1/test/getcrumb", timeout=self._timeout
            ) as response:
                crumb = response.read().decode("utf-8").strip()
        except (urllib.error.URLError, TimeoutError) as exc:
            raise ProviderError("network_error", f"Yahoo crumb unreachable: {exc}") from exc
        if not crumb or not crumb.isalnum():
            raise ProviderError("unauthorized", "Yahoo refused the crumb handshake")
        self._crumb = crumb
        return crumb

    def _chain(self, proxy_symbol: str, expiration: int | None = None) -> dict:
        for attempt in range(2):
            query = {"crumb": self._token()}
            if expiration is not None:
                query["date"] = str(expiration)
            url = (
                f"https://query1.finance.yahoo.com/v7/finance/options/"
                f"{urllib.parse.quote(proxy_symbol)}?{urllib.parse.urlencode(query)}"
            )
            try:
                payload = self._open(url)
                results = ((payload.get("optionChain") or {}).get("result") or [])
                if not results:
                    raise ProviderError("empty_result", f"Yahoo has no option chain for {proxy_symbol}")
                return results[0]
            except ProviderError as exc:
                if exc.code in ("unauthorized", "upstream_error") and attempt == 0:
                    self._crumb = None
                    continue
                raise

    # -- public surface ----------------------------------------------------

    def daily_put_call_volume(self, proxy_symbol: str, as_of: datetime | None = None) -> dict:
        """Session put vs call volume across the listed expirations.

        Returns ``{date, put_volume, call_volume, expirations, environment,
        status}``. Expirations beyond ``max_expirations`` are skipped (the
        furthest strikes trade almost nothing) and a failing expiry is skipped
        as long as at least one answers.
        """
        today = as_of or datetime.now(tz=UTC)
        first = self._chain(proxy_symbol)
        expirations = [int(item) for item in (first.get("expirationDates") or [])]
        if not expirations:
            raise ProviderError("empty_result", f"Yahoo lists no expirations for {proxy_symbol}")

        put_volume = 0
        call_volume = 0
        used = 0
        errors = 0
        for index, expiration in enumerate(expirations[: self._max_expirations]):
            try:
                block = first if index == 0 else self._chain(proxy_symbol, expiration)
            except ProviderError:
                errors += 1
                continue
            for chain in block.get("options") or []:
                for leg in chain.get("puts") or []:
                    put_volume += int(leg.get("volume") or 0)
                for leg in chain.get("calls") or []:
                    call_volume += int(leg.get("volume") or 0)
            used += 1
        if used == 0:
            raise ProviderError("empty_result", f"Yahoo chain unreadable for {proxy_symbol}")
        if put_volume + call_volume == 0:
            raise ProviderError("empty_result", f"Yahoo chain volumes all zero for {proxy_symbol}")
        return {
            "date": today.date().isoformat(),
            "put_volume": put_volume,
            "call_volume": call_volume,
            "expirations": used,
            "expirations_failed": errors,
            "proxy_symbol": proxy_symbol,
            "environment": self.environment,
            "status": "delayed",
        }

    def strike_open_interest(self, proxy_symbol: str, max_expirations: int = 4) -> dict:
        """Per-strike open interest across the nearest listed expirations.

        Same shape as the Tradier reader (``{strikes, spot, expirations,
        environment, status}``); Yahoo lists open interest per contract, and the
        chain block carries the underlying's own quote.
        """
        first = self._chain(proxy_symbol)
        expirations = [int(item) for item in (first.get("expirationDates") or [])][:max_expirations]
        if not expirations:
            raise ProviderError("empty_result", f"Yahoo lists no expirations for {proxy_symbol}")
        strikes: dict[float, dict[str, int]] = {}
        spot: float | None = None
        used = 0
        for index, expiration in enumerate(expirations):
            try:
                block = first if index == 0 else self._chain(proxy_symbol, expiration)
            except ProviderError:
                continue
            if spot is None:
                try:
                    price = float((block.get("quote") or {}).get("regularMarketPrice"))
                except (TypeError, ValueError):
                    price = None
                spot = price if price and price > 0 else None
            for chain in block.get("options") or []:
                for option_type, key in (("puts", "put"), ("calls", "call")):
                    for leg in chain.get(option_type) or []:
                        try:
                            strike = float(leg.get("strike"))
                        except (TypeError, ValueError):
                            continue
                        bucket = strikes.setdefault(strike, {"call_oi": 0, "put_oi": 0, "call_volume": 0, "put_volume": 0})
                        bucket[f"{key}_oi"] += int(leg.get("openInterest") or 0)
                        bucket[f"{key}_volume"] += int(leg.get("volume") or 0)
            used += 1
        if used == 0 or not strikes:
            raise ProviderError("empty_result", f"Yahoo chain unreadable for {proxy_symbol}")
        return {
            "strikes": [{"strike": strike, **bucket} for strike, bucket in sorted(strikes.items())],
            "spot": spot,
            "expirations": used,
            "environment": self.environment,
            "status": "delayed",
        }

    def health_probe(self, proxy_symbol: str = "SPY") -> None:
        """Cheap availability probe; raises ProviderError when unusable."""
        self._chain(proxy_symbol)
