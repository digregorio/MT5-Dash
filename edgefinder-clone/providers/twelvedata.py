"""Twelve Data adapter — first live provider (Phase 3).

Isolated vendor code: translates ProviderRequest into Twelve Data REST calls and
normalizes payloads into ProviderResult. Failures raise documented ProviderError
codes; no raw vendor payload reaches the API or UI (ARCHITECTURE.md §4, §8).
"""
from __future__ import annotations

import json
import logging
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone

from api.provider_registry import mapping_for
from core.protocols import (
    ProviderError,
    ProviderRecord,
    ProviderRequest,
    ProviderResult,
    utcnow,
)

logger = logging.getLogger(__name__)
UTC = timezone.utc

TIMEFRAME_MAP = {"15M": "15min", "1H": "1h", "4H": "4h", "1D": "1day"}
_BASE_URL = "https://api.twelvedata.com"


class RateLimiter:
    """Token-bucket pacing for the free tier (8 credits/min).

    E1-final: ``acquire(blocking=True)`` sleeps (background jobs);
    ``blocking=False`` raises ProviderError("rate_limited") instead of
    sleeping inside a FastAPI request thread — the caller then serves
    last-good/fixture with a retry hint.
    """

    def __init__(self, max_calls: int, period_seconds: float) -> None:
        self.max_calls = max_calls
        self.period = period_seconds
        self._timestamps: list[float] = []

    def wait_time(self) -> float:
        now = time.monotonic()
        self._timestamps = [ts for ts in self._timestamps if now - ts < self.period]
        if len(self._timestamps) >= self.max_calls:
            return max(0.0, self.period - (now - self._timestamps[0]))
        return 0.0

    def acquire(self, blocking: bool = True) -> float:
        from core.protocols import ProviderError as _ProviderError
        wait = self.wait_time()
        if wait > 0:
            if not blocking:
                raise _ProviderError("rate_limited",
                                     f"Client-side pacing: retry after {wait:.0f}s (free-tier budget)")
            time.sleep(wait)
        self._timestamps.append(time.monotonic())
        return time.monotonic()


class TwelveDataAdapter:
    name = "twelvedata"
    capabilities = frozenset({"quote", "ohlcv"})

    def __init__(self, api_key: str, timeout_seconds: float = 10.0,
                 retry_attempts: int = 2, backoff_seconds: float = 0.5,
                 rate_limiter: RateLimiter | None = None) -> None:
        if not api_key:
            raise ProviderError("missing_api_key", "MARKET_DATA_API_KEY is required")
        self._api_key = api_key
        self._timeout = timeout_seconds
        self._retry_attempts = retry_attempts
        self._backoff = backoff_seconds
        self._limiter = rate_limiter or RateLimiter(max_calls=7, period_seconds=60.0)

    # -- internals ---------------------------------------------------------

    def _get(self, params: dict[str, str], blocking: bool = True) -> dict:
        query = urllib.parse.urlencode({**params, "apikey": self._api_key})
        url = f"{_BASE_URL}/time_series?{query}"
        last_error: ProviderError | None = None
        for attempt in range(self._retry_attempts + 1):
            self._limiter.acquire(blocking=blocking)
            try:
                with urllib.request.urlopen(url, timeout=self._timeout) as response:
                    return json.loads(response.read().decode("utf-8"))
            except urllib.error.HTTPError as exc:
                if exc.code == 429:
                    # Rate-limit failures are not retried: pacing is client-side.
                    raise ProviderError("rate_limited", "Provider returned 429; free-tier credit exhausted") from exc
                last_error = ProviderError("http_error", f"Provider HTTP status {exc.code}")
            except (urllib.error.URLError, TimeoutError, OSError) as exc:
                last_error = ProviderError("network_error", "Provider unreachable or timed out")
            except ValueError as exc:
                # Malformed JSON is not worth retrying.
                raise ProviderError("schema_error", "Provider returned malformed JSON") from exc
            # Failed attempt: back off exponentially before the next try.
            if attempt < self._retry_attempts:
                time.sleep(self._backoff * (2 ** attempt))
        raise last_error or ProviderError("network_error", "Provider request failed")

    def fetch(self, request: ProviderRequest, blocking: bool = True) -> ProviderResult:
        if request.capability not in self.capabilities:
            raise ProviderError("unsupported_capability", f"Capability '{request.capability}' is not supported")
        mapping = mapping_for(request.symbol, self.name)
        if mapping is None:
            raise ProviderError(
                "unmapped_symbol",
                f"Symbol '{request.symbol}' has no explicit {self.name} mapping; refusing to improvise",
            )
        interval = TIMEFRAME_MAP.get(request.timeframe.upper())
        if interval is None:
            raise ProviderError("unsupported_timeframe", f"Timeframe '{request.timeframe}' is not supported")

        payload = self._get({
            "symbol": mapping.provider_symbol,
            "interval": interval,
            "outputsize": str(max(1, min(request.points, 5000))),
            "order": "ASC",
            # The API defaults to the *exchange* timezone (≈UTC+10 wall clock
            # mis-tagged onto the labels for XAU/USD); without this every 4H
            # label arrives ~10h ahead of the fetch and freshness math lies.
            "timezone": "UTC",
        }, blocking=blocking)

        values = payload.get("values")
        if values is None:
            # Twelve Data signals errors inside HTTP 200 via a "code" field.
            code = str(payload.get("code", ""))
            if code == "429":
                raise ProviderError("rate_limited", "Provider reported credit exhaustion")
            raise ProviderError("schema_error", f"Provider rejected the request (code {code or 'unknown'})")

        records: list[ProviderRecord] = []
        for row in values:
            try:
                # Twelve Data returns naive UTC timestamps for FX/metals; the
                # canonical boundary contract is tz-aware UTC (ARCHITECTURE.md §4).
                parsed_ts = datetime.fromisoformat(row["datetime"])
                if parsed_ts.tzinfo is None:
                    parsed_ts = parsed_ts.replace(tzinfo=UTC)
                records.append(ProviderRecord(
                    timestamp=parsed_ts,
                    open=float(row["open"]),
                    high=float(row["high"]),
                    low=float(row["low"]),
                    close=float(row["close"]),
                    volume=float(row["volume"]) if row.get("volume") not in (None, "") else None,
                ))
            except (KeyError, TypeError, ValueError) as exc:
                raise ProviderError("schema_error", "Provider payload did not match the expected bar schema") from exc
        if not records:
            raise ProviderError("schema_error", "Provider returned no bars")

        last_close = records[-1].close
        first_close = records[0].close
        status = "live" if last_close > 0 else "delayed"
        retrieved = utcnow()
        warnings = [f"instrument_type={mapping.instrument_type}"]
        if mapping.note:
            warnings.append(mapping.note)
        # Provider bar labels have arrived hours AHEAD of the fetch (a
        # zone-mislabeled series, not a clock this process controls). Never
        # rewrite the labels — downstream math is order-based and unaffected —
        # but record the skew so freshness logic and audits can see it, and so
        # no consumer mistakes a label for a retrieval time.
        skew_hours = (records[-1].timestamp - retrieved).total_seconds() / 3600
        if skew_hours > 1:
            warnings.append(f"label_skew_hours={skew_hours:.1f}")
            logger.warning("provider bar labels %.1fh ahead of fetch (symbol=%s); treating as zone-mislabeled, not future data",
                           skew_hours, request.symbol)
        return ProviderResult(
            records=tuple(records),
            source=f"Twelve Data ({mapping.provider_symbol})",
            provider_symbol=mapping.provider_symbol,
            observed_at=records[-1].timestamp,
            retrieved_at=retrieved,
            status=status,
            warnings=tuple(warnings),
        )
