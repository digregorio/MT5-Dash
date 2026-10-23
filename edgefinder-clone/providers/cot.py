"""CFTC Commitments of Traders adapter (Phase 5 positioning source).

Uses the CFTC Public Reporting Environment's free Socrata API:
https://publicreporting.cftc.gov/ — Legacy Futures-Only report, dataset
``6dca-aqww``. Public US government data: no key, no licensing fee, weekly
cadence (positions as of Tuesday, published Friday ~15:30 ET).

Normalization rules (docs/DATA_SPEC.md):
- report_date (the CFTC week date) is the observation timestamp;
- managed-money net = managed_money_long - managed_money_short (derived);
- contract identity is explicit: the canonical symbol maps to a CFTC
  contract-market code through the same mapping table discipline as prices.
"""
from __future__ import annotations

import json
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone

from core.protocols import ProviderError

UTC = timezone.utc

_RESOURCE = "6dca-aqww"  # CFTC Legacy Futures-Only (Socrata dataset id)
_DISAGG_RESOURCE = "72hh-3qpy"  # CFTC Disaggregated Futures-Only (managed money)
_BASE_URL = f"https://publicreporting.cftc.gov/resource/{_RESOURCE}.json"
_DISAGG_BASE_URL = f"https://publicreporting.cftc.gov/resource/{_DISAGG_RESOURCE}.json"
DISAGG_REPORT_NAME = "CFTC Disaggregated Futures-Only"

# Canonical symbol -> CFTC contract market code. Explicit, namespaced, and
# never guessed: an unmapped symbol raises instead of returning a sibling
# contract (ARCHITECTURE_RULES: mapping before comparing).
CFTC_CONTRACT_MAP = {
    # -- metals ---------------------------------------------------------------
    "XAUUSD": "088691",     # GOLD - COMMODITY EXCHANGE INC.
    "XAGUSD": "084691",     # SILVER - COMMODITY EXCHANGE INC.
    # 085691 stopped being reported in 1989; "COPPER- #1" is the live contract.
    "COPPER": "085692",
    # -- energy ---------------------------------------------------------------
    "USOIL": "067651",      # WTI-PHYSICAL - NEW YORK MERCANTILE EXCHANGE
    "UKOIL": "06765T",      # BRENT LAST DAY - NEW YORK MERCANTILE EXCHANGE
    "NATGAS": "023651",     # NAT GAS NYME (renamed from NATURAL GAS)
    # -- grains ---------------------------------------------------------------
    "CORN": "002602",       # CORN - CHICAGO BOARD OF TRADE
    "WHEAT": "001602",      # WHEAT-SRW - CHICAGO BOARD OF TRADE
    # -- FX (CME currency futures) --------------------------------------------
    "EURUSD": "099741",     # EURO FX
    "GBPUSD": "096742",     # BRITISH POUND
    "USDJPY": "097741",     # JAPANESE YEN
    "AUDUSD": "232741",     # AUSTRALIAN DOLLAR
    "USDCAD": "090741",     # CANADIAN DOLLAR
    "USDCHF": "092741",     # SWISS FRANC
    "NZDUSD": "112741",     # NZ DOLLAR
    # -- crypto (CME) ---------------------------------------------------------
    "BTCUSD": "133741",     # BITCOIN
    "ETHUSD": "146021",     # ETHER CASH SETTLED
    # -- indices (CME / CBOE / ICE) -------------------------------------------
    # The ICE US Dollar Index futures are CFTC-reported (verified against the
    # live Legacy Futures-Only dataset); the reference's US-DOLLAR card reads
    # this contract (72.45% long share on the Sep 11 print).
    "DXY": "098662",        # USD INDEX - ICE FUTURES U.S.
    "US500": "13874A",      # E-MINI S&P 500
    "NAS100": "209742",     # NASDAQ-100 (MINI)
    "RUSSELL": "239742",    # RUSSELL 2000 E-MINI - CME (verified vs REFERENCE_COT_INSTRUMENTS 239742 Legacy)
    "VIX": "1170E1",        # VIX FUTURES - CBOE FUTURES EXCHANGE
    # -- rates (CBOT Treasury futures) ----------------------------------------
    "US10Y": "043602",      # UST 10Y NOTE
    "US02Y": "042601",      # UST 2Y NOTE
}

# Catalog symbols with no CFTC commitment report at all. These are absent from
# the source, not unmapped: verified against the live Legacy Futures-Only
# dataset. Keep the list explicit so "No data" is explainable rather than
# looking like an unfinished mapping.
NO_CFTC_REPORT = (
    "US30",      # no Dow Jones Industrial Average contract in the legacy report
    "GER40",     # Eurex index: not a CFTC-reported US market
    "UK100",     # ICE index: not CFTC-reported
    "JPN225",    # the report carries NIKKEI STOCK AVERAGE YEN DENOM, a yen contract;
                 # the catalog's JPN225 is the index itself — see the board list
    "SPY", "QQQ", "GLD", "TLT",
    "AAPL", "MSFT", "NVDA", "TSLA", "AMZN", "META",
)

# ---------------------------------------------------------------------------
# Reference COT board
# ---------------------------------------------------------------------------
# The reference dashboard's COT pages list a fixed set of instruments that is
# *not* the price catalog: COT reports are per futures contract, so "Gold" and
# "XAUUSD" are the same market but "USD" is the ICE dollar index, "SPX" is the
# e-mini S&P, "US10T" is the 10-year note, and so on. Names below are the ones
# the reference prints.
#
# Every code was verified against the live Legacy Futures-Only report: the
# 2026-09-01 week reproduces the reference snapshot's Long, Short and Open
# Interest cells *exactly* (e.g. Gold 260,485 / 32,361 / 415K; DJIA x $5
# 26,546 / 9,218 / 86,927) — so this is reverse-engineered, not guessed.
REFERENCE_COT_INSTRUMENTS: tuple[tuple[str, str], ...] = (
    ("NZD", "112741"),        # NZ DOLLAR
    ("NASDAQ", "209742"),     # NASDAQ MINI
    ("SILVER", "084691"),     # SILVER - COMMODITY EXCHANGE INC.
    ("DOW", "124603"),        # DJIA x $5 - CHICAGO BOARD OF TRADE
    ("CAD", "090741"),        # CANADIAN DOLLAR
    ("EUR", "099741"),        # EURO FX
    ("AUD", "232741"),        # AUSTRALIAN DOLLAR
    ("PLATINUM", "076651"),   # PLATINUM - NYMEX
    ("USOil", "067651"),      # WTI-PHYSICAL - NYMEX
    ("US10T", "043602"),      # UST 10Y NOTE - CBOT
    ("Gold", "088691"),       # GOLD - COMMODITY EXCHANGE INC.
    ("ZAR", "122741"),        # SO AFRICAN RAND
    # The reference's SPX row is the *Consolidated* S&P 500 contract, not the
    # e-mini: the 2026-10-13 print (long 224,888 / short 367,597 / OI 1,948,056)
    # is 13874+ cell for cell, while 13874A reads 224,804 / 365,799 / 1,931,607.
    # The price catalog's US500 stays on 13874A — different question, and the
    # contract test asserts the two never drift into each other.
    ("SPX", "13874+"),        # S&P 500 CONSOLIDATED - CME
    ("NATGAS", "023651"),     # NAT GAS NYME
    ("COPPER", "085692"),     # COPPER- #1
    ("CHF", "092741"),        # SWISS FRANC
    ("ETHEREUM", "146021"),   # ETHER CASH SETTLED
    ("GBP", "096742"),        # BRITISH POUND
    ("BTC", "133741"),        # BITCOIN - CME
    ("USD", "098662"),        # USD INDEX - ICE FUTURES U.S.
    ("NIKKEI", "240743"),     # NIKKEI STOCK AVERAGE YEN DENOM
    ("RUSSELL", "239742"),    # RUSSELL E-MINI
    ("JPY", "097741"),        # JAPANESE YEN
)

REFERENCE_COT_NAMES: tuple[str, ...] = tuple(name for name, _ in REFERENCE_COT_INSTRUMENTS)
REFERENCE_COT_CODES: dict[str, str] = dict(REFERENCE_COT_INSTRUMENTS)

_PROBE_TIMEOUT_SECONDS = 10


def publication_stamp(published: str | None) -> str | None:
    """The publication Friday at the reference's 16:10:31 ET stamp.

    CFTC positions are as of Tuesday; the report lands the following Friday.
    The reference pages print that Friday at 4:10:31 PM Eastern, so the clone
    carries the same instant (with its UTC offset) instead of a bare date.
    """
    if not published:
        return None
    try:
        day = datetime.strptime(str(published)[:10], "%Y-%m-%d")
    except ValueError:
        return None
    stamp = day.replace(
        hour=PUBLICATION_HOUR_ET,
        minute=PUBLICATION_MINUTE_ET,
        second=PUBLICATION_SECOND_ET,
        tzinfo=_eastern(),
    )
    return stamp.isoformat()


def published_date(report_date: str) -> str | None:
    """The Friday the report was published, the date the reference pages show.

    CFTC positions are as of Tuesday (``report_date``); the report lands the
    following Friday. The reference COT Data History table labels its rows with
    that publication date (report 2026-09-08 → row "Sep 11, 2026"), so the
    derived value travels with every row instead of each consumer re-guessing
    the +3-day rule.
    """
    try:
        as_of = datetime.strptime(str(report_date)[:10], "%Y-%m-%d")
    except ValueError:
        return None
    # Tuesday (weekday 1) + 3 days = Friday (weekday 4).
    return (as_of + timedelta(days=(4 - as_of.weekday()) % 7 or 7)).strftime("%Y-%m-%d")


def utcnow() -> datetime:
    return datetime.now(tz=UTC)


# The reference pages stamp the data with their ETL refresh, which lands 40
# minutes after the CFTC's own 15:30 ET release on the publication Friday.
# Verified on the snapshot: "2026-10-16 4:10:31" plus the "64:30:46" countdown
# to "Oct 23 20:10 UTC" is exactly 16:10 America/New_York.
PUBLICATION_HOUR_ET = 16
PUBLICATION_MINUTE_ET = 10
PUBLICATION_SECOND_ET = 31


def _eastern() -> "ZoneInfo":
    try:
        from zoneinfo import ZoneInfo

        return ZoneInfo("America/New_York")
    except Exception:  # pragma: no cover - tzdata missing on a bare Windows box
        return UTC  # type: ignore[return-value]


def probe_cot_availability(contract_code: str, timeout: int = _PROBE_TIMEOUT_SECONDS) -> dict:
    """One cheap request to verify the CFTC endpoint serves the mapped contract."""
    return _probe_dataset(_BASE_URL, contract_code, timeout)


def probe_disaggregated_availability(contract_code: str, timeout: int = _PROBE_TIMEOUT_SECONDS) -> dict:
    """One cheap request to verify the Disaggregated dataset serves the contract."""
    return _probe_dataset(_DISAGG_BASE_URL, contract_code, timeout)


def _probe_dataset(base_url: str, contract_code: str, timeout: int) -> dict:
    query = urllib.parse.urlencode({
        "$select": "cftc_contract_market_code,report_date_as_yyyy_mm_dd",
        "cftc_contract_market_code": contract_code,
        "$order": "report_date_as_yyyy_mm_dd DESC",
        "$limit": 1,
    })
    with urllib.request.urlopen(f"{base_url}?{query}", timeout=timeout) as response:
        payload = json.loads(response.read().decode("utf-8"))
    return payload[0] if payload else {}


def fill_net_change_pct(reports: list[dict], net_key: str) -> None:
    """Fill ``net_change_pct`` as the week-over-week net move, in percent.

    CFTC serves rows newest-first and both adapters keep that order, so a row's
    previous week is ``reports[index + 1]``. Measuring each row against its
    *newer* neighbour (what a running ``reports[-1]`` does) inverts the whole
    series, so the figures are filled once the list is parsed: the newest row
    carries the move and only the oldest row is left null.

    This is the *net-contract* metric. The reference COT table's "Net Change %"
    column is a different number — the move of the long share of the book, in
    percentage points — derived in ``api/cot_service`` and
    ``api/scorecard_service`` (``change_pct``).
    """
    for index, report in enumerate(reports):
        previous = reports[index + 1] if index + 1 < len(reports) else None
        current_net = report.get(net_key)
        previous_net = previous.get(net_key) if previous else None
        report["net_change_pct"] = (
            round((current_net - previous_net) / abs(previous_net) * 100, 2)
            if current_net is not None and previous_net
            else None
        )


class CotAdapter:
    """Fetches legacy futures-only COT rows for a mapped contract."""

    def __init__(self, timeout_seconds: int = 10, retry_attempts: int = 2, backoff_seconds: float = 0.5) -> None:
        self.timeout_seconds = timeout_seconds
        self.retry_attempts = max(0, retry_attempts)
        self.backoff_seconds = backoff_seconds

    def fetch(self, canonical_symbol: str, report_count: int = 26) -> dict:
        """Return normalized COT reports for the symbol, newest first.

        Legacy report semantics (confirmed against the live dataset):
        noncommercial = speculative/leveraged positioning, commercial =
        producer/merchant hedging. Managed-money categories live only in the
        Disaggregated report and are deliberately NOT attributed here.
        """
        contract_code = CFTC_CONTRACT_MAP.get(canonical_symbol.upper())
        if contract_code is None:
            raise ProviderError("unmapped_symbol", f"No CFTC contract mapping for '{canonical_symbol}'")
        report_count = max(1, min(int(report_count), 260))
        query = urllib.parse.urlencode({
            "$select": (
                "cftc_contract_market_code,market_and_exchange_names,"
                "report_date_as_yyyy_mm_dd,open_interest_all,"
                "comm_positions_long_all,noncomm_positions_long_all,noncomm_positions_short_all"
            ),
            "cftc_contract_market_code": contract_code,
            "$order": "report_date_as_yyyy_mm_dd DESC",
            "$limit": report_count,
        })
        payload = self._get(f"{_BASE_URL}?{query}")
        if not isinstance(payload, list):
            raise ProviderError("schema_error", "CFTC response is not a JSON array")
        reports: list[dict] = []
        for row in payload:
            try:
                noncomm_long = int(float(row["noncomm_positions_long_all"]))
                noncomm_short = int(float(row["noncomm_positions_short_all"]))
                net = noncomm_long - noncomm_short
                reports.append({
                    "report_date": str(row["report_date_as_yyyy_mm_dd"])[:10],
                    "contract": str(row["market_and_exchange_names"]),
                    "cftc_code": str(row["cftc_contract_market_code"]),
                    "open_interest": int(float(row["open_interest_all"])),
                    "noncommercial_long": noncomm_long,
                    "noncommercial_short": noncomm_short,
                    "commercial_long": int(float(row["comm_positions_long_all"])),
                    "net_noncommercial": net,
                })
            except (KeyError, TypeError, ValueError) as exc:
                raise ProviderError("schema_error", f"CFTC row missing/invalid field: {exc}") from exc
        if not reports:
            raise ProviderError("empty_result", "CFTC returned no reports for the mapped contract")
        fill_net_change_pct(reports, "net_noncommercial")
        return {
            "symbol": canonical_symbol.upper(),
            "cftc_code": contract_code,
            "contract_name": reports[0]["contract"],
            "retrieved_at": utcnow().isoformat(),
            "reports": reports,
        }

    def fetch_series(self, codes: list[str], weeks: int = 13) -> dict[str, list[dict]]:
        """Bulk multi-contract fetch: one CFTC round-trip for a whole board.

        The board pages (Latest COT Report, COT Velocity, COT Trends) compare
        every contract at once. Requesting them one by one would be 23 HTTP
        calls per render; a single `in (...)` query ordered newest-first covers
        the same weeks for all of them (``weeks`` rows per contract).
        """
        wanted = sorted({str(code) for code in codes if code})
        if not wanted:
            return {}
        weeks = max(1, min(int(weeks), 260))
        in_list = ",".join(f"'{code}'" for code in wanted)
        query = urllib.parse.urlencode({
            "$select": (
                "cftc_contract_market_code,market_and_exchange_names,"
                "report_date_as_yyyy_mm_dd,open_interest_all,"
                "comm_positions_long_all,comm_positions_short_all,"
                "noncomm_positions_long_all,noncomm_positions_short_all"
            ),
            "$where": f"cftc_contract_market_code in ({in_list})",
            "$order": "report_date_as_yyyy_mm_dd DESC",
            "$limit": str(len(wanted) * (weeks + 2)),
        })
        payload = self._get(f"{_BASE_URL}?{query}")
        if not isinstance(payload, list):
            raise ProviderError("schema_error", "CFTC response is not a JSON array")
        series: dict[str, list[dict]] = {code: [] for code in wanted}
        for row in payload:
            try:
                code = str(row["cftc_contract_market_code"])
                if code not in series:
                    continue
                noncomm_long = int(float(row["noncomm_positions_long_all"]))
                noncomm_short = int(float(row["noncomm_positions_short_all"]))
                series[code].append({
                    "report_date": str(row["report_date_as_yyyy_mm_dd"])[:10],
                    "contract": str(row["market_and_exchange_names"]),
                    "open_interest": int(float(row["open_interest_all"])),
                    "noncommercial_long": noncomm_long,
                    "noncommercial_short": noncomm_short,
                    "noncommercial_net": noncomm_long - noncomm_short,
                    "commercial_long": int(float(row.get("comm_positions_long_all") or 0)),
                    "retrieved_at": utcnow().isoformat(),
                })
            except (KeyError, TypeError, ValueError) as exc:
                raise ProviderError("schema_error", f"CFTC row missing/invalid field: {exc}") from exc
        for code in series:
            series[code].sort(key=lambda item: item["report_date"], reverse=True)
            del series[code][weeks:]
        return series

    def _get(self, url: str) -> list:
        last_error: ProviderError | None = None
        for attempt in range(self.retry_attempts + 1):
            try:
                with urllib.request.urlopen(url, timeout=self.timeout_seconds) as response:
                    body = response.read().decode("utf-8")
                return json.loads(body)
            except urllib.error.HTTPError as exc:
                code = "rate_limited" if exc.code == 429 else "http_error"
                last_error = ProviderError(code, f"CFTC HTTP {exc.code}")
            except (urllib.error.URLError, TimeoutError) as exc:
                last_error = ProviderError("network_error", str(exc.reason if hasattr(exc, "reason") else exc))
            except json.JSONDecodeError as exc:
                last_error = ProviderError("schema_error", f"CFTC payload is not JSON: {exc}")
            if attempt < self.retry_attempts:
                import time

                time.sleep(self.backoff_seconds * (attempt + 1))
        raise last_error if last_error else ProviderError("network_error", "unknown CFTC failure")


class DisaggregatedCotAdapter:
    """Fetches the CFTC Disaggregated Futures-Only report (managed money).

    Separate adapter, separate provenance label: the Disaggregated report and
    the Legacy report use different participant taxonomies and must never be
    merged silently (docs/DECISIONS.md — positioning source).
    """

    name = "cftc_disaggregated"

    def __init__(self, timeout_seconds: int = 10, retry_attempts: int = 2, backoff_seconds: float = 0.5) -> None:
        self.timeout_seconds = timeout_seconds
        self.retry_attempts = max(0, retry_attempts)
        self.backoff_seconds = backoff_seconds

    def fetch(self, canonical_symbol: str, report_count: int = 26) -> dict:
        """Return Disaggregated reports (managed money focus), newest first.

        m_money_positions_spread is the CFTC's own spread category and is kept
        separate — it is NOT folded into long or short.
        """
        contract_code = CFTC_CONTRACT_MAP.get(canonical_symbol.upper())
        if contract_code is None:
            raise ProviderError("unmapped_symbol", f"No CFTC contract mapping for '{canonical_symbol}'")
        report_count = max(1, min(int(report_count), 260))
        query = urllib.parse.urlencode({
            "$select": (
                "cftc_contract_market_code,market_and_exchange_names,"
                "report_date_as_yyyy_mm_dd,open_interest_all,"
                "prod_merc_positions_long,prod_merc_positions_short,"
                "swap_positions_long_all,swap__positions_short_all,"
                "m_money_positions_long_all,m_money_positions_short_all,m_money_positions_spread,"
                "other_rept_positions_long,other_rept_positions_short"
            ),
            "cftc_contract_market_code": contract_code,
            "$order": "report_date_as_yyyy_mm_dd DESC",
            "$limit": report_count,
        })
        payload = self._get(f"{_DISAGG_BASE_URL}?{query}")
        if not isinstance(payload, list):
            raise ProviderError("schema_error", "CFTC response is not a JSON array")
        reports: list[dict] = []
        for row in payload:
            try:
                mm_long = int(float(row["m_money_positions_long_all"]))
                mm_short = int(float(row["m_money_positions_short_all"]))
                net = mm_long - mm_short
                open_interest = int(float(row["open_interest_all"]))
                reports.append({
                    "report_date": str(row["report_date_as_yyyy_mm_dd"])[:10],
                    "contract": str(row["market_and_exchange_names"]),
                    "cftc_code": str(row["cftc_contract_market_code"]),
                    "open_interest": open_interest,
                    "managed_money_long": mm_long,
                    "managed_money_short": mm_short,
                    "managed_money_spread": int(float(row["m_money_positions_spread"] or 0)),
                    "net_managed_money": net,
                    "mm_long_share_pct": round(mm_long / open_interest * 100, 2) if open_interest else None,
                    "producer_long": int(float(row["prod_merc_positions_long"] or 0)),
                    "swap_long": int(float(row["swap_positions_long_all"] or 0)),
                    "other_long": int(float(row["other_rept_positions_long"] or 0)),
                })
            except (KeyError, TypeError, ValueError) as exc:
                raise ProviderError("schema_error", f"Disaggregated row missing/invalid field: {exc}") from exc
        if not reports:
            raise ProviderError("empty_result", "CFTC returned no Disaggregated reports for the mapped contract")
        fill_net_change_pct(reports, "net_managed_money")
        return {
            "symbol": canonical_symbol.upper(),
            "cftc_code": contract_code,
            "contract_name": reports[0]["contract"],
            "source": DISAGG_REPORT_NAME,
            "retrieved_at": utcnow().isoformat(),
            "reports": reports,
        }

    def _get(self, url: str) -> list:
        # Same failure taxonomy as the Legacy adapter; no retry on 429 semantics.
        return CotAdapter(
            timeout_seconds=self.timeout_seconds,
            retry_attempts=self.retry_attempts,
            backoff_seconds=self.backoff_seconds,
        )._get(url)
