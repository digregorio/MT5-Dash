"""FRED adapter — first macro provider (Phase 4).

Translates MacroRequest into FRED /series/observations calls and normalizes
into MacroResult. Failures raise documented ProviderError codes; no raw vendor
payload reaches the API or UI (ARCHITECTURE.md §4).
"""
from __future__ import annotations

import json
import logging
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone, timedelta

from core.macro_protocols import MacroObservation, MacroRequest, MacroResult
from core.protocols import ProviderError, utcnow

logger = logging.getLogger(__name__)
UTC = timezone.utc

_BASE_URL = "https://api.stlouisfed.org/fred/series/observations"
# FRED caps a page at 100,000 observations; the macro pages ask for tens. The
# ceiling exists so a caller cannot walk the whole database in one call, but a
# daily series studied over 20 years needs ~5,000 rows.
MAX_OBSERVATIONS = 12000

SERIES_CATALOG: dict[str, dict[str, str]] = {
    "DGS10": {"label": "US 10Y Treasury yield", "unit": "%", "frequency": "daily"},
    "DGS2": {"label": "US 2Y Treasury yield", "unit": "%", "frequency": "daily"},
    "T10YIE": {"label": "US 10Y breakeven inflation", "unit": "%", "frequency": "daily"},
    "DCOILWTICO": {"label": "WTI crude spot price", "unit": "USD/bbl", "frequency": "daily"},
    # CBOE VIX index close. The price provider on this plan serves only the VIXY
    # futures ETF — a different instrument with its own roll decay — so the VIX
    # level/change scenarios on the Scenario Backtests page read the index here.
    # A daily series needed 20 years deep (≈5,000 observations), hence the
    # observation ceiling below rather than the ~4 years the old cap allowed.
    "VIXCLS": {"label": "CBOE VIX index close", "unit": "index", "frequency": "daily"},
    "FEDFUNDS": {"label": "Effective federal funds rate", "unit": "%", "frequency": "monthly"},
    # NOT on FRED (probed: NAPM, NAPMPMI, MANPMI, SPUSMPMI, NAPMNONMFG, NMFCTRIRSA,
    # SPUSMSMI, ADPTOTNUSME all return invalid_series). The ISM PMI and the ADP
    # release have no free FRED equivalent; the scorecard takes their consensus
    # and actual from the calendar feed instead and marks the row as such.
    # Asset-Scorecard reference rows (Phase 7b): headline indicators matching
    # the reference dashboard's macro tables. Index-level series (CPI/PPI/PCE,
    # GDP, retail sales, payrolls) are transformed to YoY/MoM/QoQ/diff in the
    # scorecard service; FRED serves the underlying level.
    "UNRATE": {"label": "US unemployment rate", "unit": "%", "frequency": "monthly"},
    "ICSA": {"label": "US initial jobless claims", "unit": "k", "frequency": "weekly"},
    "JTSJOL": {"label": "US job openings (JOLTS)", "unit": "k", "frequency": "monthly"},
    "PAYEMS": {"label": "US nonfarm payrolls", "unit": "k", "frequency": "monthly"},
    "GDPC1": {"label": "US real GDP", "unit": "index", "frequency": "quarterly"},
    "RSAFSNA": {"label": "US retail sales (advance)", "unit": "USD mn", "frequency": "monthly"},
    "PCEPI": {"label": "US PCE price index", "unit": "index", "frequency": "monthly"},
    # CPI/PPI headline readings: the *index levels*, transformed to YoY by the
    # scorecard. CPIAUCSL and PPIFIS are current monthly series; the previously
    # used FPCPITOTLZGUSA (World Bank annual) and PPIACO (all commodities) were
    # stale/off-target — see docs/DATA_AUDIT_SCORECARD.md §1.
    "CPIAUCSL": {"label": "US CPI (urban consumers)", "unit": "index", "frequency": "monthly"},
    "PPIFIS": {"label": "US PPI final demand", "unit": "index", "frequency": "monthly"},
    # U. Michigan consumer sentiment: current monthly replacement for the OECD
    # CSCICP03USM665S series, which stopped publishing in Jan 2024.
    "UMCSENT": {"label": "US consumer sentiment (U. Michigan)", "unit": "index", "frequency": "monthly"},
    # International set (Phase 5 wave 3, multi-region heatmaps). Availability
    # per series was probed against the live FRED API before inclusion; CPI
    # series for some regions lag (OECD sources) and the heatmap labels that.
    "AUSCPIALLQINMEI": {"label": "Australia CPI (OECD)", "unit": "index", "frequency": "monthly"},
    "IRLTLT01AUM156N": {"label": "Australia 10Y long-term yield", "unit": "%", "frequency": "monthly"},
    "IR3TIB01AUM156N": {"label": "Australia 3M interbank rate", "unit": "%", "frequency": "monthly"},
    "CCUSMA02AUM618N": {"label": "AUD/USD exchange rate", "unit": "rate", "frequency": "monthly"},
    "CHNCPIALLMINMEI": {"label": "China CPI (OECD)", "unit": "index", "frequency": "monthly"},
    "IR3TIB01CNM156N": {"label": "China 3M interbank rate", "unit": "%", "frequency": "monthly"},
    "CCUSMA02CNM618N": {"label": "CNY/USD exchange rate", "unit": "rate", "frequency": "monthly"},
    "CP0000EZ19M086NEST": {"label": "Euro area HICP", "unit": "index", "frequency": "monthly"},
    "IRLTLT01EZM156N": {"label": "Euro area 10Y long-term yield", "unit": "%", "frequency": "monthly"},
    "IR3TIB01EZM156N": {"label": "Euro area 3M interbank rate", "unit": "%", "frequency": "monthly"},
    "JPNCPIALLMINMEI": {"label": "Japan CPI (OECD)", "unit": "index", "frequency": "monthly"},
    "IRLTLT01JPM156N": {"label": "Japan 10Y long-term yield", "unit": "%", "frequency": "monthly"},
    "IR3TIB01JPM156N": {"label": "Japan 3M interbank rate", "unit": "%", "frequency": "monthly"},
    "CCUSMA02JPM618N": {"label": "JPY/USD exchange rate", "unit": "rate", "frequency": "monthly"},
    "GBRCPIALLMINMEI": {"label": "United Kingdom CPI (OECD)", "unit": "index", "frequency": "monthly"},
    "IRLTLT01GBM156N": {"label": "United Kingdom 10Y long-term yield", "unit": "%", "frequency": "monthly"},
    "IR3TIB01GBM156N": {"label": "United Kingdom 3M interbank rate", "unit": "%", "frequency": "monthly"},
}


def _parse_ts(raw: str) -> datetime:
    dt = datetime.fromisoformat(raw)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=UTC)
    return dt


class FredAdapter:
    name = "fred"
    capabilities = frozenset({"macro_series"})

    def __init__(self, api_key: str, timeout_seconds: float = 10.0,
                 retry_attempts: int = 2, backoff_seconds: float = 0.5) -> None:
        if not api_key:
            raise ProviderError("missing_api_key", "FRED_API_KEY is required")
        self._api_key = api_key
        self._timeout = timeout_seconds
        self._retry_attempts = retry_attempts
        self._backoff = backoff_seconds

    # -- internals ---------------------------------------------------------

    def _get(self, params: dict[str, str]) -> list[dict]:
        query = urllib.parse.urlencode({**params, "api_key": self._api_key, "file_type": "json"})
        url = f"{_BASE_URL}?{query}"
        last_error: ProviderError | None = None
        for attempt in range(self._retry_attempts + 1):
            try:
                with urllib.request.urlopen(url, timeout=self._timeout) as response:
                    payload = json.loads(response.read().decode("utf-8"))
                return payload["observations"]
            except urllib.error.HTTPError as exc:
                if exc.code == 400:
                    raise ProviderError("invalid_series", "Series rejected by FRED (HTTP 400)") from exc
                last_error = ProviderError("http_error", f"Provider HTTP status {exc.code}")
            except (urllib.error.URLError, TimeoutError, OSError):
                last_error = ProviderError("network_error", "Provider unreachable or timed out")
            except (ValueError, KeyError) as exc:
                raise ProviderError("schema_error", "Provider returned malformed payload") from exc
            if attempt < self._retry_attempts:
                time.sleep(self._backoff * (2 ** attempt))
        raise last_error or ProviderError("network_error", "Provider request failed")

    # -- public API --------------------------------------------------------

    def fetch(self, request: MacroRequest) -> MacroResult:
        if request.series_id not in SERIES_CATALOG:
            raise ProviderError(
                "invalid_series",
                f"Series '{request.series_id}' is not in the approved macro catalog",
            )
        meta = SERIES_CATALOG[request.series_id]
        params: dict[str, str] = {
            "series_id": request.series_id,
            "sort_order": "desc",
            "limit": str(max(1, min(request.points, MAX_OBSERVATIONS))),
        }
        if request.as_of is not None:
            # Vintage request: never serve data published after the cutoff.
            params["observation_end"] = request.as_of.date().isoformat()
        rows = self._get(params)

        records: list[MacroObservation] = []
        for row in rows:
            if row.get("value") in (".", "", None):  # FRED missing-data marker
                continue
            try:
                records.append(MacroObservation(
                    series_id=request.series_id,
                    timestamp=_parse_ts(row["date"]),
                    value=float(row["value"]),
                    unit=meta["unit"],
                    release_at=_parse_ts(row["date"]),
                ))
            except (KeyError, TypeError, ValueError) as exc:
                raise ProviderError("schema_error", "Observation did not match expected schema") from exc
        if not records:
            raise ProviderError("schema_error", "Series returned no usable observations")
        records.sort(key=lambda record: record.timestamp)
        last = records[-1]
        return MacroResult(
            series_id=request.series_id,
            label=meta["label"],
            unit=meta["unit"],
            frequency=meta["frequency"],
            records=tuple(records),
            source=f"FRED ({request.series_id})",
            observed_at=last.timestamp,
            retrieved_at=utcnow(),
            status="live",
            warnings=("fred.observation_date_is_release_date_estimate",),
        )
