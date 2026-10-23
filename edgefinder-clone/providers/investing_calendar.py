"""Investing.com release miner — the consensus source for the Asset Scorecard.

Investing.com's occurrences endpoint carries the full publication history of
every indicator: per release, the market consensus (forecast), the actual
print, and the previous value — exactly the triple the Scorecard's Forecast /
Actual / Surprise columns need, with years of depth instead of the ForexFactory
feed's one-week window.

Access path (probed, not assumed)
---------------------------------
``endpoints.investing.com/pd-instruments/v1/calendars/economic/events/<id>/
occurrences`` answers plain HTTPS with a browser User-Agent (verified live for
CPI, event 733: ~100 occurrences per page including ``actual``, ``forecast``,
``previous``, ``reference_period``, ``unit``); without one it answers 403. The
gate is rate-sensitive, so requests are paced (~2s) with backoff on 429/403/5xx
and the sweep stays in small batches. Event identity comes from the sibling
metadata endpoint (``long_name``/``short_name``) — no HTML parsing, no browser.

Persistence
-----------
Raw payloads land in ``data/cache/investing_raw/<EVENT>.json`` (append-merge,
regenerable), parsed releases in ``data/store/releases/<KEY>.json``. Merges are
idempotent by ``occurrence_id``; a fixture row never overwrites a live row.
"""
from __future__ import annotations

import json
import logging
import os
from datetime import date, datetime, timezone
from pathlib import Path
from threading import Lock
from typing import Any

logger = logging.getLogger(__name__)
UTC = timezone.utc

ROOT = Path(__file__).resolve().parent.parent
RAW_DIR = Path(os.getenv("STORE_DIR", "data/cache/investing_raw"))
RELEASES_DIR = Path(os.getenv("STORE_DIR", "data/store")) / "releases"

# The frozen snapshot the suite reads (``scripts/snapshot_release_store.py``):
# the store is live and untracked and every sweep revises prints (D-27) — the
# revised JP CPI ``previous`` of 23/10 moved eleven pinned Top Setups cells
# between two runs of the same suite. The FXSSI-book pattern: ``freeze_releases``
# points every read at a versioned copy (``conftest.py``), and a write aimed at
# that copy is refused instead of silently corrupting the fixture.
_FROZEN_DIR: Path | None = None


def freeze_releases(snapshot_dir: Path) -> None:
    """Make every read serve the frozen snapshot (hermetic tests).

    A test that needs to merge rows points ``RELEASES_DIR`` at a scratch dir
    first (``tests/test_release_store.py``).
    """
    global RELEASES_DIR, _FROZEN_DIR
    RELEASES_DIR = Path(snapshot_dir)
    _FROZEN_DIR = RELEASES_DIR
    _RELEASES_CACHE.clear()

# Event ids verified against investing.com's own public URLs (the slug part of
# /economic-calendar/<slug>-<id>). US releases only: the reference Scorecard's
# macro rows are the United States set.
#
# Each spec also declares what the captured event must *be*: `subject` (any of
# these words must appear in the event's own name) and `variant` (the release
# basis the Scorecard row reads). The id alone is not identity — see
# `verify_event_name`.
EVENT_IDS: dict[str, dict[str, Any]] = {
    # scorecard label -> investing.com event identity + unit + expected identity
    "CPI YoY": {"id": 733, "slug": "cpi", "unit": "%",
                "variant": "yoy", "subject": ("ipc", "cpi", "inflacao", "inflation")},
    # 238 is "PPI MoM" (values ~0.0–0.4%, name marker "(Mensal)"/MoM). The
    # Scorecard row is year-over-year — the reference print shows 5.40% / 5.30%
    # / +0.10%, which is event 734 ("Anual"/YoY) exactly. Mining 238 put a
    # month-over-month reading under a year-over-year label, and the 6-hourly
    # refresh re-mined it forever because nothing checked the event's name.
    "PPI YoY": {"id": 734, "slug": "ppi", "unit": "%",
                "variant": "yoy", "subject": ("produtor", "producer price", "ppi")},
    "GDP Growth QoQ": {"id": 375, "slug": "gdp-q-q", "unit": "%",
                "variant": "qoq", "subject": ("pib", "gdp")},
    "Manufacturing PMIS": {"id": 173, "slug": "ism-manufacturing-pmi", "unit": "",
                "variant": "level", "subject": ("industrial", "manufacturing")},
    "Services PMIS": {"id": 176, "slug": "ism-non-manufacturing-pmi", "unit": "",
                "variant": "level", "subject": ("nao-manufatura", "non-manufacturing", "services")},
    "Retail Sales MoM": {"id": 256, "slug": "retail-sales", "unit": "%",
                "variant": "mom", "subject": ("varejo", "retail sales")},
    "Consumer Confidence": {"id": 48, "slug": "cb-consumer-confidence", "unit": "",
                "variant": "level", "subject": ("consumidor", "consumer confidence", "cb")},
    "Non-Farm Payroll": {"id": 227, "slug": "nonfarm-payrolls", "unit": "k",
                "variant": "level", "subject": ("payroll",)},
    "Unemployment Rate %": {"id": 300, "slug": "unemployment-rate", "unit": "%",
                "variant": "level", "subject": ("desemprego", "unemployment")},
    "Weekly Jobless Claims": {"id": 294, "slug": "initial-jobless-claims", "unit": "k",
                "variant": "level", "subject": ("seguro-desemprego", "jobless", "claims")},
    "ADP Employment Change": {"id": 1, "slug": "adp-nonfarm-employment-change", "unit": "k",
                "variant": "level", "subject": ("adp",)},
    "JOLTS Job Openings": {"id": 1057, "slug": "jolts-job-openings", "unit": "k",
                "variant": "level", "subject": ("jolts",)},
    "Interest Rates (Fed Funds)": {"id": 168, "slug": "interest-rate-decision", "unit": "%",
                "variant": "level", "subject": ("fed", "fundos", "interest rate")},
    # 905 is the *core* PCE price index, and that is what the reference row
    # shows: the print's "PCE YoY" reads 3.30% (30/07/2026), the core series,
    # while headline PCEPI YoY is 3.70%. The label keeps the print's wording.
    "PCE YoY": {"id": 905, "slug": "core-pce-price-index", "unit": "%",
                "variant": "yoy", "subject": ("pce", "consumo pessoal")},
}

# Release-basis vocabulary. Titles arrive localized: the capture tries
# br.investing.com first (Portuguese) and falls back to www.investing.com
# (English), so both wordings are accepted for the same event.
_VARIANT_MARKERS: dict[str, tuple[str, ...]] = {
    "yoy": ("yoy", "y/y", "anual", "year-over-year", "year over year"),
    "mom": ("mom", "m/m", "mensal", "month-over-month", "month over month"),
    "qoq": ("qoq", "q/q", "trimestral", "quarter-over-quarter", "quarter over quarter"),
}


def _indicator_spec(key: str) -> dict[str, Any] | None:
    """The identity spec for a store key — US scorecard or regional heatmap."""
    spec = EVENT_IDS.get(key)
    if spec is not None:
        return spec
    return _REGION_EVENT_BY_KEY.get(key)


def _fold(text: str) -> str:
    """Case-fold + strip accents so 'Austrália' matches 'australi' and
    'Inflação' matches 'inflacao' — the PT titles differ only by diacritics."""
    import unicodedata

    return "".join(
        ch for ch in unicodedata.normalize("NFD", text) if unicodedata.category(ch) != "Mn"
    ).lower()


def verify_event_name(key: str, name: str | None) -> tuple[bool, str]:
    """Does this event's own name match the indicator the key claims to be?

    The occurrences endpoint answers for whatever id it is handed, so a wrong id
    produces a perfectly well-formed payload of the wrong indicator — the failure
    mode that served "PPI MoM" values under the "PPI YoY" label, refreshed every
    cycle. The event's own name is the only evidence available in the capture, so
    it is checked before anything is stored or served.

    Returns ``(True, "")`` or ``(False, reason)``. Titles are matched
    case-insensitively against the spec's ``subject`` words and its ``variant``;
    a name carrying another variant's marker is rejected (a MoM release can never
    answer a YoY row), and one carrying no marker at all is rejected when the row
    expects a variant.
    """
    spec = _indicator_spec(key)
    if spec is None:
        return False, f"{key!r} is not a mapped indicator"
    text = _fold(str(name or "").strip())
    if not text:
        return False, "the source reported no event name"
    # Regional discipline: a capture naming another region must never answer a
    # key whose spec is regional (an "Australia CPI" title under the US key is
    # cross-contamination, and the reverse). US-keyed specs are the reference
    # Scorecard set: the historical titles name the US explicitly ("United
    # States …", "EUA …"), so a foreign-country title is refused for them too —
    # except where the historical title itself does not name a country (e.g.
    # the ISM/ADP/Fed rows print without one); those keep the subject-only rule.
    region = spec.get("region") or "US"
    markers = _REGION_COUNTRY_MARKERS.get(region, ())
    if region == "US":
        foreign = any(
            marker in text
            for r, ms in _REGION_COUNTRY_MARKERS.items()
            for marker in ms
        )
        if foreign:
            return False, f"name {name!r} names a non-US region; it cannot fill the US {key!r} row"
    elif markers and not any(marker in text for marker in markers):
        return False, f"name {name!r} does not name the {region} region"
    subjects = spec.get("subject", ())
    if subjects and not any(marker in text for marker in subjects):
        return False, f"name {name!r} does not look like {key} (expected one of {', '.join(subjects)})"
    variant = spec.get("variant", "level")
    # A positive contradiction is the strongest evidence, and the most useful
    # message: report it before falling back to "no marker at all".
    for other, markers in _VARIANT_MARKERS.items():
        if other == variant:
            continue
        hit = next((marker for marker in markers if marker in text), None)
        if hit:
            return False, f"name {name!r} is a {other} release, not {variant} ({hit!r})"
    if variant != "level" and not any(marker in text for marker in _VARIANT_MARKERS[variant]):
        return False, (
            f"name {name!r} carries no {variant} marker "
            f"(expected {'/'.join(_VARIANT_MARKERS[variant])})"
        )
    return True, ""

# One store key per event (also the releases/<KEY>.json filename).
STORE_KEYS: dict[int, str] = {spec["id"]: key for key, spec in EVENT_IDS.items()}

# The reference Scorecard joins a currency pair's local rows by the row they
# describe — "GDP vs. forecast" compares whatever GDP release each leg
# publishes. Regional keys therefore carry a `family`: the US row label their
# release stands in for, set only when the key's own label would not join
# (a quarterly Retail Sales answering the monthly row, a YoY GDP answering the
# QoQ row). Without it, a country that publishes a different variant of the
# same indicator silently cast no vote, which is what left JPY retail sales out
# of every AUDJPY row. Default: the key minus its region prefix.

# ---------------------------------------------------------------------------
# Regional economic-heatmap events (US/AU/CN/EU/JP/UK)
# ---------------------------------------------------------------------------
# The reference Economic Heatmap pages read the same investing.com calendar,
# one indicator set per country. Store keys are region-prefixed (AU CPI YoY
# lives at releases/AU_CPI_YoY.json) so a country release never collides with
# the US store behind the Scorecard rows. Every id below was verified against
# investing.com's own public event URL; `subject` words keep the identity gate
# working at capture time exactly like the US set. Retail Sales keeps the
# variant the reference page prints (AU/EU/UK = MoM; CN/JP = YoY); Japan adds
# Household Spending; China's GDP row is the YoY print.
REGION_EVENT_IDS: dict[str, dict[str, dict[str, Any]]] = {
    # NZ/CA/CH carry the CPI YoY row only (the CPI year-x-year page needs all
    # eight countries: USD NZD JPY GBP EUR CHF CAD AUD); the full heatmap set
    # above covers AU/CN/EU/JP/UK where the reference heatmap pages exist.
    # NZ/CA/CH carry the same headline set as AU/CN/EU/JP/UK: the CPI YoY row the
    # CPI year-x-year page needs plus the growth, jobs and inflation rows a
    # Scorecard reads. Ids come from investing.com's event catalog (probe tool:
    # _invest_catalog.cjs), each verifying against its own event title.
    "NZ": {
        "NZ CPI YoY": {"id": 1063, "slug": "new-zealand-consumer-price-index-(cpi)-yoy", "unit": "%", "variant": "yoy", "subject": ("ipc", "cpi", "inflacao", "consumer price", "precos ao consumidor")},
        "NZ GDP Growth QoQ": {"id": 125, "slug": "gdp", "unit": "%", "variant": "qoq", "subject": ("pib", "gdp", "domestic product")},
        "NZ Manufacturing PMIS": {"id": 338, "slug": "business-nz-pmi", "unit": "", "variant": "level", "subject": ("purchasing managers", "pmi", "business nz")},
        "NZ Services PMIS": {"id": 910, "slug": "services-pmi", "unit": "", "variant": "level", "subject": ("services", "servicos", "performance of services")},
        "NZ Retail Sales QoQ": {"id": 257, "slug": "retail-sales", "family": "Retail Sales MoM", "unit": "%", "variant": "qoq", "subject": ("varejo", "retail sales")},
        "NZ PPI Output QoQ": {"id": 247, "slug": "ppi-output", "family": "PPI YoY", "unit": "%", "variant": "qoq", "subject": ("producer price", "ppi", "precos ao produtor")},
        "NZ Employment Change QoQ": {"id": 93, "slug": "employment-change", "family": "Non-Farm Payroll", "unit": "k", "variant": "qoq", "subject": ("employment change", "variacao no emprego", "emprego", "employ")},
        "NZ Unemployment Rate %": {"id": 295, "slug": "unemployment-rate", "unit": "%", "variant": "level", "subject": ("desemprego", "unemployment")},
        "NZ Interest Rates (RBNZ)": {"id": 167, "slug": "interest-rate-decision", "unit": "%", "variant": "level", "subject": ("rbnz", "reserve bank of new zealand", "interest rate", "taxa de juros")},
    },
    "CA": {
        "CA CPI YoY": {"id": 741, "slug": "cpi", "unit": "%", "variant": "yoy", "subject": ("ipc", "cpi", "inflacao", "consumer price", "precos ao consumidor")},
        "CA GDP Growth MoM": {"id": 123, "slug": "gdp", "family": "GDP Growth QoQ", "unit": "%", "variant": "mom", "subject": ("pib", "gdp", "domestic product")},
        "CA Manufacturing PMIS": {"id": 1029, "slug": "manufacturing-pmi", "unit": "", "variant": "level", "subject": ("manufacturing", "pmi")},
        "CA Retail Sales MoM": {"id": 260, "slug": "retail-sales", "unit": "%", "variant": "mom", "subject": ("varejo", "retail sales")},
        "CA PPI YoY": {"id": 742, "slug": "ippi", "unit": "%", "variant": "yoy", "subject": ("industrial product", "ippi", "producer price")},
        "CA Employment Change": {"id": 95, "slug": "employment-change", "family": "Non-Farm Payroll", "unit": "k", "variant": "level", "subject": ("employment change", "variacao no emprego", "emprego", "employ")},
        "CA Unemployment Rate %": {"id": 301, "slug": "unemployment-rate", "unit": "%", "variant": "level", "subject": ("desemprego", "unemployment")},
        "CA Interest Rates (BoC)": {"id": 166, "slug": "interest-rate-decision", "unit": "%", "variant": "level", "subject": ("boc", "bank of canada", "interest rate", "taxa de juros")},
    },
    "CH": {
        "CH CPI YoY": {"id": 956, "slug": "switzerland-consumer-price-index-(cpi)-yoy", "unit": "%", "variant": "yoy", "subject": ("ipc", "cpi", "inflacao", "consumer price", "precos ao consumidor")},
        "CH GDP Growth QoQ": {"id": 122, "slug": "swiss-gdp", "unit": "%", "variant": "qoq", "subject": ("pib", "gdp", "domestic product")},
        "CH Manufacturing PMIS": {"id": 278, "slug": "procure.ch-pmi", "unit": "", "variant": "level", "subject": ("manufacturing", "pmi", "procure")},
        "CH Retail Sales YoY": {"id": 259, "slug": "retail-sales", "family": "Retail Sales MoM", "unit": "%", "variant": "yoy", "subject": ("varejo", "retail sales")},
        "CH PPI YoY": {"id": 960, "slug": "swiss-ppi", "unit": "%", "variant": "yoy", "subject": ("producer price", "ppi", "precos ao produtor")},
        "CH Unemployment Rate %": {"id": 296, "slug": "unemployment-rate-sa", "unit": "%", "variant": "level", "subject": ("desemprego", "unemployment")},
        # investing.com keeps the SNB decision under its legacy PT title ("Taxa
        # Interbancária de Juros LIBOR") while the occurrences are the current
        # policy rate (0.00% through Q2 2026, next print 24 Sep 2026), so the
        # legacy wording is accepted alongside the SNB's own name.
        "CH Interest Rates (SNB)": {"id": 169, "slug": "interest-rate-decision", "unit": "%", "variant": "level", "subject": ("snb", "swiss national bank", "interest rate", "taxa de juros", "taxa interbancaria")},
    },
    "AU": {
        "AU GDP Growth QoQ": {"id": 124, "slug": "australia-gross-domestic-product-(gdp)-qoq", "unit": "%", "variant": "qoq", "subject": ("pib", "gdp", "domestic product")},
        "AU Manufacturing PMIS": {"id": 1838, "slug": "judo-bank-australia-manufacturing-purchasing-managers-index-(pmi)", "unit": "", "variant": "level", "subject": ("manufacturing", "pmi")},
        "AU Services PMIS": {"id": 1839, "slug": "judo-bank-australia-services-purchasing-managers-index-(pmi)", "unit": "", "variant": "level", "subject": ("services", "pmi")},
        "AU CPI YoY": {"id": 1011, "slug": "australia-consumer-price-index-(cpi)-yoy", "unit": "%", "variant": "yoy", "subject": ("ipc", "cpi", "inflacao", "consumer price")},
        "AU PPI YoY": {"id": 1164, "slug": "australia-producer-price-index-(ppi)-yoy", "unit": "%", "variant": "yoy", "subject": ("ppi", "producer price", "precos ao produtor")},
        "AU Unemployment Rate %": {"id": 302, "slug": "unemployment-rate", "unit": "%", "variant": "level", "subject": ("desemprego", "unemployment")},
        "AU Interest Rates (RBA)": {"id": 171, "slug": "interest-rate-decision", "unit": "%", "variant": "level", "subject": ("rba", "reserve bank", "interest rate", "taxa de juros")},
        "AU Retail Sales MoM": {"id": 262, "slug": "retail-sales", "unit": "%", "variant": "mom", "subject": ("varejo", "retail sales")},
    },
    "CN": {
        "CN GDP Growth YoY": {"id": 461, "slug": "china-gross-domestic-product-(gdp)-yoy", "family": "GDP Growth QoQ", "unit": "%", "variant": "yoy", "subject": ("pib", "gdp", "domestic product")},
        "CN Manufacturing PMIS": {"id": 594, "slug": "china-manufacturing-purchasing-managers-index-(pmi)", "unit": "", "variant": "level", "subject": ("manufacturing", "pmi")},
        "CN Services PMIS": {"id": 831, "slug": "china-non-manufacturing-purchasing-managers-index-(pmi)", "unit": "", "variant": "level", "subject": ("non-manufacturing", "nao-manufatura", "services")},
        "CN Retail Sales YoY": {"id": 465, "slug": "chinese-retail-sales", "family": "Retail Sales MoM", "unit": "%", "variant": "yoy", "subject": ("varejo", "retail sales")},
        "CN CPI YoY": {"id": 459, "slug": "china-consumer-price-index-(cpi)-yoy", "unit": "%", "variant": "yoy", "subject": ("ipc", "cpi", "inflacao", "consumer price")},
        "CN PPI YoY": {"id": 464, "slug": "chinese-ppi", "unit": "%", "variant": "yoy", "subject": ("ppi", "producer price", "precos ao produtor")},
        "CN Unemployment Rate %": {"id": 1793, "slug": "chinese-unemployment-rate", "unit": "%", "variant": "level", "subject": ("desemprego", "unemployment")},
    },
    "EU": {
        "EU GDP Growth QoQ": {"id": 120, "slug": "european-gross-domestic-product-(gdp)-qoq", "unit": "%", "variant": "qoq", "subject": ("pib", "gdp", "domestic product")},
        "EU Manufacturing PMIS": {"id": 201, "slug": "european-manufacturing-purchasing-managers-index-(pmi)", "unit": "", "variant": "level", "subject": ("manufacturing", "pmi")},
        "EU Services PMIS": {"id": 272, "slug": "european-services-purchasing-managers-index-(pmi)", "unit": "", "variant": "level", "subject": ("services", "pmi")},
        "EU Retail Sales MoM": {"id": 255, "slug": "retail-sales", "unit": "%", "variant": "mom", "subject": ("varejo", "retail sales")},
        "EU CPI YoY": {"id": 68, "slug": "european-consumer-price-index-(cpi)-yoy", "unit": "%", "variant": "yoy", "subject": ("ipc", "cpi", "inflacao", "consumer price")},
        "EU PPI YoY": {"id": 935, "slug": "ppi", "unit": "%", "variant": "yoy", "subject": ("ppi", "producer price", "precos ao produtor")},
        "EU Unemployment Rate %": {"id": 299, "slug": "unemployment-rate", "unit": "%", "variant": "level", "subject": ("desemprego", "unemployment")},
        "EU Interest Rates (ECB)": {"id": 164, "slug": "interest-rate-decision", "unit": "%", "variant": "level", "subject": ("ecb", "banco central europeu", "interest rate", "taxa de juros")},
    },
    "JP": {
        "JP GDP Growth QoQ": {"id": 119, "slug": "japan-gross-domestic-product-(gdp)-qoq", "unit": "%", "variant": "qoq", "subject": ("pib", "gdp", "domestic product")},
        "JP Manufacturing PMIS": {"id": 202, "slug": "japan-manufacturing-purchasing-managers-index-(pmi)", "unit": "", "variant": "level", "subject": ("manufacturing", "pmi")},
        "JP Services PMIS": {"id": 1912, "slug": "services-pmi", "unit": "", "variant": "level", "subject": ("services", "pmi")},
        "JP Retail Sales YoY": {"id": 261, "slug": "retail-sales", "family": "Retail Sales MoM", "unit": "%", "variant": "yoy", "subject": ("varejo", "retail sales")},
        "JP CPI YoY": {"id": 992, "slug": "japan-national-consumer-price-index-(cpi)-yoy", "unit": "%", "variant": "yoy", "subject": ("ipc", "cpi", "inflacao", "consumer price")},
        "JP PPI YoY": {"id": 35, "slug": "ppi", "unit": "%", "variant": "yoy", "subject": ("ppi", "producer price", "corporate goods", "bens corporativos", "cgpi")},
        "JP Household Spending YoY": {"id": 361, "slug": "household-spending", "unit": "%", "variant": "yoy", "subject": ("household", "consumo familiar", "gasto")},
        "JP Unemployment Rate %": {"id": 298, "slug": "unemployment-rate", "unit": "%", "variant": "level", "subject": ("desemprego", "unemployment")},
        "JP Interest Rates (BoJ)": {"id": 165, "slug": "interest-rate-decision", "unit": "%", "variant": "level", "subject": (
            "boj", "bank of japan", "banco do japão", "banco do japao", "interest rate", "taxa de juros")},
    },
    "UK": {
        "UK GDP Growth QoQ": {"id": 121, "slug": "united-kingdom-gross-domestic-product-(gdp)-qoq", "unit": "%", "variant": "qoq", "subject": ("pib", "gdp", "domestic product")},
        "UK Manufacturing PMIS": {"id": 204, "slug": "united-kingdom-manufacturing-purchasing-managers-index-(pmi)", "unit": "", "variant": "level", "subject": ("manufacturing", "pmi")},
        "UK Services PMIS": {"id": 274, "slug": "united-kingdom-services-purchasing-managers-index-(pmi)", "unit": "", "variant": "level", "subject": ("services", "pmi")},
        "UK Retail Sales MoM": {"id": 258, "slug": "retail-sales", "unit": "%", "variant": "mom", "subject": ("varejo", "retail sales")},
        "UK CPI YoY": {"id": 67, "slug": "united-kingdom-consumer-price-index-(cpi)-yoy", "unit": "%", "variant": "yoy", "subject": ("ipc", "cpi", "inflacao", "consumer price")},
        "UK PPI YoY": {"id": 730, "slug": "ppi-output", "unit": "%", "variant": "yoy", "subject": ("ppi", "producer price", "output", "precos ao produtor", "ipp", "produtos acabados")},
        "UK Unemployment Rate %": {"id": 297, "slug": "unemployment-rate", "unit": "%", "variant": "level", "subject": ("desemprego", "unemployment")},
        "UK Interest Rates (BoE)": {"id": 170, "slug": "interest-rate-decision", "unit": "%", "variant": "level", "subject": (
            "boe", "bank of england", "banco da inglaterra", "interest rate", "juros", "taxa de juros")},
    },
}

# A unified id -> (region, key) view so the capture pipeline can address a
# regional event with the same code path as a US one.
_REGION_EVENT_BY_ID: dict[int, tuple[str, str]] = {
    spec["id"]: (region, key)
    for region, events in REGION_EVENT_IDS.items()
    for key, spec in events.items()
}

# key -> spec view (identity gate + store reads for regional events).
_REGION_EVENT_BY_KEY: dict[str, dict[str, Any]] = {
    key: {**spec, "region": region}
    for region, events in REGION_EVENT_IDS.items()
    for key, spec in events.items()
}

# Currency -> heatmap region, the read-side join for asset scorecards: a
# cross like AUDJPY maps its legs to the AU/JP heatmap stores instead of
# inheriting US rows.
_CURRENCY_TO_REGION: dict[str, str] = {
    "USD": "US", "AUD": "AU", "JPY": "JP", "EUR": "EU", "GBP": "UK",
    "NZD": "NZ", "CAD": "CA", "CHF": "CH",
}

# Words that must appear in a regional event's own title for the capture to be
# accepted under that region's keys. investing.com titles name the country
# ('Australia …', 'China …', 'Eurozone …', 'Japan …', 'United Kingdom …'), so
# this is cheap, positive evidence — and it blocks the cross-region leak where
# an Australian release would fill the US CPI row.
_REGION_COUNTRY_MARKERS: dict[str, tuple[str, ...]] = {
    # Matches EN (Australia) and PT (Austrália) titles: the accented stem shares
    # the unaccented prefix 'australi'.
    "AU": ("australi", "aussie", "judo bank", "rba"),
    "CN": ("china", "chinese", "chine"),
    "EU": ("euro", "ecb", "bce", "banco central europeu", "zona euro"),
    "JP": ("japan", "japao", "japon", "boj"),
    "UK": ("kingdom", "u.k.", "uk ", "british", "boe", "inglaterra", "reino unido"),
    "NZ": ("new zealand", "nova zelandia", "nz-"),
    "CA": ("canada", "boc", "bank of canada"),
    "CH": ("switzerland", "suica", "swiss", "snb"),
}


def all_heatmap_event_specs() -> list[dict[str, Any]]:
    """Every heatmap event spec (US + regional) as flat capture entries."""
    specs: list[dict[str, Any]] = []
    for key, spec in EVENT_IDS.items():
        specs.append({"region": "US", "key": key, **spec})
    for region, events in REGION_EVENT_IDS.items():
        for key, spec in events.items():
            specs.append({"region": region, "key": key, **spec})
    return specs

_UNIT_BY_EVENT: dict[int, str] = {spec["id"]: spec["unit"] for spec in EVENT_IDS.values()}

# The br.investing.com domain reports reference periods in Portuguese month
# names; the scorecard and its fixtures are English. Normalized at parse time.
_PT_TO_EN_MONTHS = {
    "jan": "Jan", "fev": "Feb", "mar": "Mar", "abr": "Apr", "mai": "May", "jun": "Jun",
    "jul": "Jul", "ago": "Aug", "set": "Sep", "out": "Oct", "nov": "Nov", "dez": "Dec",
}


def normalize_reference_period(raw: str | None) -> str:
    """Portuguese month abbreviations -> English; unknown values pass through."""
    text = str(raw or "").strip()
    return _PT_TO_EN_MONTHS.get(text.lower(), text)


def parse_occurrences(payload: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Normalize the investing.com occurrence rows into release records.

    Contract (from the captured CPI payload): ``occurrence_id``, ISO
    ``occurrence_time``, ``reference_period`` (month name), numeric
    ``actual``/``forecast``/``previous`` (0 when the payload lacks them),
    ``unit``. Records without a timestamp are dropped — the one 1970-01-01 row
    in the payload is not a date, it is the payload's missing-time sentinel.
    Rows are returned oldest → newest by occurrence_time.
    """
    releases: list[dict[str, Any]] = []
    for row in payload or []:
        when = str(row.get("occurrence_time") or "")
        if not when or when.startswith("1970-01-01"):
            continue
        try:
            moment = datetime.fromisoformat(when.replace("Z", "+00:00"))
        except ValueError:
            continue
        event_id = row.get("event_id")
        releases.append({
            "occurrence_id": row.get("occurrence_id"),
            "event_id": event_id,
            "occurrence_time": moment.isoformat(),
            "date": moment.date().isoformat(),
            "reference_period": normalize_reference_period(row.get("reference_period")),
            "actual": row.get("actual"),
            "forecast": row.get("forecast"),
            "previous": row.get("previous"),
            "unit": row.get("unit") or _UNIT_BY_EVENT.get(event_id, ""),
            "preliminary": bool(row.get("preliminary")),
            "actual_to_forecast": row.get("actual_to_forecast"),
            "revised_to_previous": row.get("revised_to_previous"),
        })
    releases.sort(key=lambda item: (item["occurrence_time"], str(item.get("occurrence_id"))))
    return releases


def _raw_path(event_id: int) -> Path:
    return RAW_DIR / f"{event_id}.json"


def _store_path(key: str) -> Path:
    return RELEASES_DIR / f"{key}.json"


def _load_json(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None


def _merge_raw(event_id: int, rows: list[dict[str, Any]]) -> int:
    """Append-merge raw rows by occurrence_id (regenerable cache)."""
    path = _raw_path(event_id)
    payload = _load_json(path)
    existing: dict[Any, dict[str, Any]] = {}
    if isinstance(payload, dict) and isinstance(payload.get("occurrences"), list):
        for row in payload["occurrences"]:
            if isinstance(row, dict) and row.get("occurrence_id") is not None:
                existing[row["occurrence_id"]] = row
    added = 0
    for row in rows:
        oid = row.get("occurrence_id")
        if oid is not None and oid not in existing:
            existing[oid] = row
            added += 1
        elif oid is not None:
            existing[oid] = {**existing[oid], **row}  # newest revision wins
    merged = sorted(existing.values(), key=lambda row: str(row.get("occurrence_time") or ""))
    from data.history import _atomic_write_json
    _atomic_write_json(path, {
        "event_id": event_id,
        "updated_at": datetime.now(tz=UTC).isoformat(),
        "count": len(merged),
        "occurrences": merged,
    })
    return len(merged)


def _merge_releases(key: str, event_id: int, releases: list[dict[str, Any]],
                    default_status: str = "live", event_name: str | None = None) -> int:
    """Merge parsed releases into the durable store.

    Keyed by (occurrence_time, occurrence_id). The newest row's values win, so
    site revisions flow into the store on the next capture; a fixture row is
    never allowed to overwrite a live row (integrity rule shared with the
    daily-bar and COT stores).

    ``event_name`` is the source's own title for the captured event; it is
    stored with the payload so every reader (and the identity guard) can tell
    which event the numbers actually came from.
    """
    path = _store_path(key)
    if _FROZEN_DIR is not None and path.is_relative_to(_FROZEN_DIR):
        raise RuntimeError(
            f"refusing to write into the frozen release snapshot ({path}); "
            "point RELEASES_DIR at a scratch dir first"
        )
    payload = _load_json(path)
    existing: dict[tuple[str, str], dict[str, Any]] = {}
    if isinstance(payload, dict) and isinstance(payload.get("releases"), list):
        for row in payload["releases"]:
            raw_when = str(row.get("occurrence_time") or "")
            try:
                _m = datetime.fromisoformat(raw_when.replace("Z", "+00:00"))
                if _m.tzinfo is None:
                    _m = _m.replace(tzinfo=UTC)
                norm_when = _m.isoformat()
            except (ValueError, TypeError):
                norm_when = raw_when
            stamp = (norm_when, str(row.get("occurrence_id")))
            # Normalize stored row's occurrence_time in-place so Z/+00:00 duplicates collapse
            if norm_when != raw_when:
                row = {**row, "occurrence_time": norm_when}
            # If two rows normalized to same stamp, newest wins (keep last)
            existing[stamp] = row
    for row in releases:
        raw_when = str(row.get("occurrence_time") or "")
        try:
            _m = datetime.fromisoformat(raw_when.replace("Z", "+00:00"))
            if _m.tzinfo is None:
                _m = _m.replace(tzinfo=UTC)
            norm_when = _m.isoformat()
        except (ValueError, TypeError):
            norm_when = raw_when
        row_norm = {**row, "occurrence_time": norm_when} if norm_when != raw_when else row
        stamp = (norm_when, str(row_norm.get("occurrence_id")))
        incoming_status = row_norm.get("status") or default_status
        stored = existing.get(stamp)
        if stored is None:
            existing[stamp] = {**row_norm, "status": incoming_status}
        elif stored.get("status") == "live" and incoming_status != "live":
            continue  # a fixture row never overwrites a live row
        else:
            # Null-preserving merge: a partial capture with forecast=None must not
            # clobber a stored consensus (2.1). Only overwrite when incoming is non-None.
            merged_row = {**stored, **row_norm}
            for _field in ("actual", "forecast", "previous", "unit", "reference_period"):
                if row_norm.get(_field) is None and stored.get(_field) is not None:
                    merged_row[_field] = stored[_field]
            merged_row["status"] = "live" if incoming_status == "live" else stored.get("status", incoming_status)
            existing[stamp] = merged_row
    merged = sorted(existing.values(), key=lambda row: row["occurrence_time"])
    from data.history import _atomic_write_json
    _atomic_write_json(path, {
        "key": key,
        "event_id": event_id,
        "event_name": event_name or (payload or {}).get("event_name"),
        "source": "investing.com economic calendar (occurrences API)",
        "updated_at": datetime.now(tz=UTC).isoformat(),
        "count": len(merged),
        "releases": merged,
    })
    return len(merged)


def save_parsed_releases(key: str, event_id: int, releases: list[dict[str, Any]],
                         status: str = "live", event_name: str | None = None) -> int:
    """Public entry for tests/fixtures: parse-free store write with a status label."""
    merged = _merge_releases(key, event_id, releases, default_status=status, event_name=event_name)
    _RELEASES_CACHE.clear()  # written outside the reader's memoized signature
    return merged


def load_releases(key: str) -> dict[str, Any] | None:
    """The durable store payload for one indicator, or None when absent.

    Memoized by file version (mtime, size), the same pattern as the daily-bar
    store: a pack render reads ~14 release files, and without the memo the
    same JSON was parsed on every request. A capture that rewrites the file
    invalidates the entry immediately — no TTL, no stale window.
    """
    path = _store_path(key)
    try:
        signature = path.stat().st_mtime_ns, path.stat().st_size
    except OSError:
        signature = None
    cache_key = (str(RELEASES_DIR), key.upper())
    with _RELEASES_LOCK:
        cached = _RELEASES_CACHE.get(cache_key)
        if cached is not None and cached[0] == signature:
            return cached[1]
    payload = _load_json(path)
    if not (isinstance(payload, dict) and isinstance(payload.get("releases"), list)):
        payload = None
    with _RELEASES_LOCK:
        _RELEASES_CACHE[cache_key] = (signature, payload)
    return payload


_RELEASES_CACHE: dict[tuple[str, str], tuple[tuple[int, int] | None, dict[str, Any] | None]] = {}
_RELEASES_LOCK = Lock()


def store_updated_at() -> datetime | None:
    """Newest ``updated_at`` across the release store (None when empty).

    The refresh worker's freshness check: a store refreshed inside the cadence
    window must not be re-captured on every boot (each capture is a real
    browser session against an anti-bot gate).
    """
    newest: datetime | None = None
    for path in RELEASES_DIR.glob("*.json"):
        payload = _load_json(path)
        raw = payload.get("updated_at") if isinstance(payload, dict) else None
        if not raw:
            continue
        try:
            stamp = datetime.fromisoformat(str(raw))
        except ValueError:
            continue
        if newest is None or stamp > newest:
            newest = stamp
    return newest


def latest_release(key: str) -> dict[str, Any] | None:
    """The most recent stored release for a key (or None)."""
    payload = load_releases(key)
    if not payload or not payload["releases"]:
        return None
    return payload["releases"][-1]


def store_identity(key: str) -> tuple[bool, str]:
    """Is the stored payload for this key from the right event?

    Second half of the identity guard, at read time: a store written before the
    name was recorded (or by hand) is checked against the same expectation as a
    fresh capture, and a payload whose recorded event name contradicts the
    indicator is refused instead of served. Unknown identity (no name recorded,
    matching id) is accepted — the data on disk cannot be re-verified, and
    refusing it would blank the Scorecard for a store that is merely old.
    """
    payload = load_releases(key)
    if not payload:
        return False, "no stored releases"
    spec = _indicator_spec(key) or {}
    name = payload.get("event_name")
    if name:
        return verify_event_name(key, name)
    if payload.get("event_id") is not None and payload.get("event_id") != spec.get("id"):
        return False, (
            f"stored event id {payload['event_id']} does not match the mapping "
            f"for {key} ({spec.get('id')})"
        )
    return True, ""


def identity_report() -> list[dict[str, Any]]:
    """Per-key identity state of the store — the audit surface for /api/data-health.

    Makes a wrong mapping observable instead of quiet: the failure that produced
    "PPI MoM under a PPI YoY label" stayed invisible for a whole publishing cycle
    because nothing exposed which event the numbers came from.
    """
    report: list[dict[str, Any]] = []
    for key, spec in all_indicator_specs().items():
        payload = load_releases(key)
        if not payload:
            report.append({"key": key, "event_id": spec["id"], "region": spec.get("region", "US"), "event_name": None,
                           "stored": False, "ok": False, "reason": "store empty"})
            continue
        ok, reason = store_identity(key)
        report.append({"key": key, "event_id": spec["id"], "region": spec.get("region", "US"), "event_name": payload.get("event_name"),
                       "stored": True, "ok": ok, "reason": reason})
    return report


# --- 3.1 staleness surface (Phase 2/3 observability) -------------------------
# Same calibration as scorecard_service._release_cadence_days / _row_staleness:
# publication cadence = lower quartile of gaps (default 30d), retirement =
# max(120, 2.5*cadence). Import is avoided — this module is the store; the
# cadence math is pure-date and duplicated with a comment link.
_STALE_CADENCE_MULTIPLE = 2.5  # see api/scorecard_service.py:_STALE_CADENCE_MULTIPLE
_STALE_MIN_DAYS = 120.0        # see api/scorecard_service.py:_STALE_MIN_DAYS


def _release_cadence_days(dates: list[str]) -> float:
    """How often this indicator publishes, from its stored published dates.

    See api/scorecard_service._release_cadence_days — lower quartile of gaps
    0<gap<=400, default 30.0. Lower quartile keeps a row that went quiet from
    pushing the median up and masking retirement.
    """
    days = sorted({d for d in dates if d})
    try:
        gaps = sorted((date.fromisoformat(b) - date.fromisoformat(a)).days for a, b in zip(days, days[1:]))
    except (ValueError, TypeError):
        return 30.0
    gaps = [g for g in gaps if 0 < g <= 400]
    if not gaps:
        return 30.0
    return float(gaps[len(gaps) // 4])


def staleness_report(now: datetime | None = None, include_regional: bool = False) -> list[dict[str, Any]]:
    """Per-key staleness of the release store — for /api/data-health and /api/releases/status.

    Read-only, no I/O writes, no cache mutation beyond load_releases memo.
    Per key: updated_at/age_days (file freshness, vs RELEASES_STALENESS_DAYS),
    cadence_days/limit_days (publication retirement, vs scorecard calibration),
    status in {empty,current,stale,retired}, is_alert (age>2*cadence).
    Sorted age_days desc, empty last. include_regional=False keeps US-only
    (14 keys) for data-health compat.
    """
    if now is None:
        now = datetime.now(tz=UTC)
    elif now.tzinfo is None:
        now = now.replace(tzinfo=UTC)
    try:
        import config as _cfg  # lazy to avoid circular import at module load
        staleness_days = int(getattr(_cfg, "RELEASES_STALENESS_DAYS", 4))
    except Exception:
        staleness_days = 4
    report: list[dict[str, Any]] = []
    for key, spec in all_indicator_specs().items():
        region = spec.get("region", "US")
        if not include_regional and region != "US":
            continue
        payload = load_releases(key)
        if not payload or not isinstance(payload.get("releases"), list):
            # counters still needed for cadence calc -> empty
            report.append({
                "key": key, "event_id": spec["id"], "region": region,
                "event_name": None, "updated_at": None, "age_days": None,
                "cadence_days": 30.0, "limit_days": round(max(_STALE_MIN_DAYS, _STALE_CADENCE_MULTIPLE * 30.0), 1),
                "status": "empty", "is_alert": False, "reason": "store empty",
                "count": 0, "published_count": 0,
                "latest_published_date": None, "next_scheduled_time": None,
            })
            continue
        raw_updated = payload.get("updated_at")
        updated_at: datetime | None = None
        age_days: float | None = None
        if raw_updated:
            try:
                updated_at = datetime.fromisoformat(str(raw_updated).replace("Z", "+00:00"))
                if updated_at.tzinfo is None:
                    updated_at = updated_at.replace(tzinfo=UTC)
                age_days = (now - updated_at).total_seconds() / 86400
            except (ValueError, TypeError):
                updated_at = None
                age_days = None
        releases = payload.get("releases") or []
        published = [r for r in releases if r.get("actual") is not None]
        scheduled = [r for r in releases if r.get("actual") is None]
        cadence = _release_cadence_days([str(r.get("date") or "") for r in published])
        limit = round(max(_STALE_MIN_DAYS, _STALE_CADENCE_MULTIPLE * cadence), 1)
        latest_date = published[-1].get("date") if published else None
        next_sched = scheduled[-1].get("occurrence_time") if scheduled else None
        # publication retirement
        pub_age_days: int | None = None
        is_retired = False
        retire_reason: str | None = None
        if latest_date:
            try:
                pub_age_days = (now.date() - date.fromisoformat(str(latest_date))).days
                if pub_age_days > limit:
                    is_retired = True
                    retire_reason = (
                        f"newest published {pub_age_days}d old while row publishes ~{round(cadence)}d "
                        f"(retired at {limit}d)"
                    )
            except (ValueError, TypeError):
                pub_age_days = None
        # file staleness
        is_file_stale = age_days is not None and age_days > staleness_days
        # status priority: empty > retired > stale > current
        if is_retired:
            status = "retired"
            reason = retire_reason or "retired"
            is_alert = True
        elif is_file_stale:
            status = "stale"
            reason = f"updated_at {round(age_days or 0, 1)}d ago > staleness {staleness_days}d" if age_days is not None else "stale"
            # also alert when well beyond cadence
            is_alert = age_days is not None and cadence and age_days > 2 * cadence
            if is_alert:
                reason += f"; age > 2×cadence ({round(2*cadence)}d)"
        else:
            # also check published gap without being retired — still stale if ancient but under limit
            status = "current"
            reason = ""
            is_alert = False
            if age_days is not None and cadence and age_days > 2 * cadence:
                is_alert = True
                # keep status current but flag alert — caller logs warning
                reason = f"age {round(age_days,1)}d > 2×cadence ({round(2*cadence)}d)"
        report.append({
            "key": key, "event_id": spec["id"], "region": region,
            "event_name": payload.get("event_name"),
            "updated_at": updated_at.isoformat() if updated_at else None,
            "age_days": round(age_days, 2) if age_days is not None else None,
            "cadence_days": round(cadence, 1), "limit_days": limit,
            "status": status, "is_alert": bool(is_alert), "reason": reason,
            "count": len(releases), "published_count": len(published),
            "latest_published_date": latest_date, "next_scheduled_time": next_sched,
            "published_age_days": pub_age_days,
        })
    # sort: most stale first, empty (age None) last
    def _sort_key(r: dict[str, Any]) -> tuple[int, float]:
        ad = r.get("age_days")
        return (1, 0.0) if ad is None else (0, -float(ad))
    report.sort(key=_sort_key)
    return report


def all_indicator_specs() -> dict[str, dict[str, Any]]:
    """US scorecard + regional heatmap specs, keyed by store key.

    Regional specs carry their ``region`` so the data-health surface can group
    coverage by country; the US specs keep the Scorecard's flat shape.
    """
    merged: dict[str, dict[str, Any]] = {key: dict(spec) for key, spec in EVENT_IDS.items()}
    for key, spec in _REGION_EVENT_BY_KEY.items():
        merged[key] = dict(spec)
    return merged


def indicator_family(key: str) -> str:
    """The reference row a store key answers (its own label unless declared).

    Used by the Scorecard's base-vs-quote differential: two legs vote on the
    same reference row only when their families match, so a country publishing
    Retail Sales YoY still answers the Retail Sales row and a country without
    evidence casts no vote rather than borrowing the other leg's reading.
    """
    spec = _indicator_spec(key) or {}
    family = spec.get("family")
    if family:
        return str(family)
    return key.split(" ", 1)[1] if " " in key else key


def region_store_keys(region: str) -> list[str]:
    """Store keys mined for one heatmap region (AU/JP/CN/EU/UK), e.g. 'AU CPI YoY'.

    The read side of the unified store: the Scorecard's local macro context and
    any regional analysis enumerate releases through this instead of importing
    the internal spec dicts.
    """
    return list(REGION_EVENT_IDS.get(region, {}).keys())


def region_for_currency(currency: str) -> str | None:
    """Heatmap region behind a currency (AUD -> AU), None when not covered."""
    return _CURRENCY_TO_REGION.get(currency)


_DIRECT_API = "https://endpoints.investing.com/pd-instruments/v1/calendars/economic/events"
_DIRECT_UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
             "(KHTML, like Gecko) Chrome/131.0.0 Safari/537.36")
_DIRECT_PACE_SECONDS = 2.0
_DIRECT_TRIES = 3

# Provider hard cap: 80 req/min (user spec). Global throttle shared by every
# call to _direct_get_json so probes + worker + any thread never burst past it.
_DIRECT_RATE_LIMIT = 80
_DIRECT_RATE_WINDOW_SECONDS = 60.0
_DIRECT_RATE_TIMESTAMPS: Any = None  # collections.deque[float], lazy init to avoid import at module load
_DIRECT_RATE_LOCK = Lock()


def _direct_throttle() -> None:
    """Block until the rolling 80/60s window has room, then record this request.

    Shared by every thread calling _direct_get_json — worker, probe, API.
    Sleeps outside the lock so other waiters can drain the deque concurrently.
    """
    import collections
    import time as _time

    global _DIRECT_RATE_TIMESTAMPS
    if _DIRECT_RATE_TIMESTAMPS is None:
        _DIRECT_RATE_TIMESTAMPS = collections.deque()
    while True:
        with _DIRECT_RATE_LOCK:
            now = _time.monotonic()
            while _DIRECT_RATE_TIMESTAMPS and now - _DIRECT_RATE_TIMESTAMPS[0] >= _DIRECT_RATE_WINDOW_SECONDS:
                _DIRECT_RATE_TIMESTAMPS.popleft()
            if len(_DIRECT_RATE_TIMESTAMPS) < _DIRECT_RATE_LIMIT:
                _DIRECT_RATE_TIMESTAMPS.append(now)
                return
            wait = _DIRECT_RATE_WINDOW_SECONDS - (now - _DIRECT_RATE_TIMESTAMPS[0])
            if wait <= 0:
                continue
        _time.sleep(wait)


def _parse_retry_after(value: str | None) -> float | None:
    """Retry-After header -> seconds (capped 60s). Handles delta-seconds and HTTP-date."""
    if not value:
        return None
    text = str(value).strip()
    if not text:
        return None
    # delta-seconds
    try:
        secs = int(text)
        if secs >= 0:
            return float(min(secs, 60))
    except ValueError:
        pass
    # HTTP-date
    try:
        from email.utils import parsedate_to_datetime

        dt = parsedate_to_datetime(text)
        if dt is not None:
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=UTC)
            delta = (dt - datetime.now(tz=UTC)).total_seconds()
            if delta > 0:
                return float(min(delta, 60))
            return 0.0
    except Exception:
        pass
    return None


def _direct_get_json(url: str, timeout_seconds: int) -> tuple[dict[str, Any] | None, str | None]:
    """GET JSON with a browser UA, paced, tolerant to the rate gate.

    Returns (payload, None) or (None, reason). A 429/403/5xx sleeps with
    backoff and retries; anything else fails fast so one event never stalls
    the sweep past ``timeout_seconds`` in total.

    Global throttle: every request first passes through _direct_throttle (80/min
    rolling window, shared across threads). On 429/403 the server's Retry-After
    is honored when present (capped 60s).
    """
    import time as _time
    import urllib.error as _urlerror
    import urllib.request as _urlrequest

    reason: str | None = None
    for attempt in range(_DIRECT_TRIES):
        _direct_throttle()
        try:
            request = _urlrequest.Request(url, headers={"User-Agent": _DIRECT_UA})
            with _urlrequest.urlopen(request, timeout=min(timeout_seconds, 60)) as response:
                return json.loads(response.read().decode("utf-8")), None
        except _urlerror.HTTPError as exc:
            reason = f"http_{exc.code}"
            if exc.code in (429, 403, 500, 502, 503) and attempt + 1 < _DIRECT_TRIES:
                raw_retry = None
                try:
                    raw_retry = exc.headers.get("Retry-After") if hasattr(exc, "headers") and exc.headers else None
                except Exception:
                    raw_retry = None
                if raw_retry is None:
                    try:
                        raw_retry = exc.hdrs.get("Retry-After") if hasattr(exc, "hdrs") and exc.hdrs else None  # type: ignore[attr-defined]
                    except Exception:
                        raw_retry = None
                retry_secs = _parse_retry_after(raw_retry) if raw_retry else None
                if retry_secs is not None:
                    logger.warning("rate limited %s retry-after=%s", url, raw_retry, extra={"event_id": url})
                    _time.sleep(retry_secs)
                else:
                    _time.sleep(5 * (attempt + 1))
                continue
            return None, reason
        except Exception as exc:  # noqa: BLE001 - timeouts, DNS, malformed JSON
            reason = f"{type(exc).__name__}"
            if attempt + 1 < _DIRECT_TRIES:
                _time.sleep(5 * (attempt + 1))
                continue
            return None, reason
    return None, reason or "unknown"


def fetch_occurrences(event_specs: list[dict[str, Any]], timeout_seconds: int = 240) -> list[dict[str, Any]]:
    """Fetch occurrence history for the given events; returns per-event results.

    Each result: ``{event_id, ok, event_name?, occurrences? | reason?}``.
    Direct HTTPS against the occurrences endpoint (browser UA, paced); the
    event name for the identity gate comes from the metadata endpoint.
    """
    import time as _time

    if not event_specs:
        return []
    results: list[dict[str, Any]] = []
    for spec in event_specs:
        event_id = spec["id"]
        meta, meta_reason = _direct_get_json(f"{_DIRECT_API}/{event_id}", timeout_seconds)
        if not isinstance(meta, dict):
            results.append({"event_id": event_id, "ok": False, "reason": meta_reason or "no_metadata"})
            _time.sleep(_DIRECT_PACE_SECONDS)
            continue
        payload, occ_reason = _direct_get_json(f"{_DIRECT_API}/{event_id}/occurrences", timeout_seconds)
        if not isinstance(payload, dict) or not isinstance(payload.get("occurrences"), list):
            results.append({"event_id": event_id, "ok": False, "reason": occ_reason or "no_occurrences"})
            _time.sleep(_DIRECT_PACE_SECONDS)
            continue
        name = meta.get("long_name") or meta.get("short_name")
        results.append({"event_id": event_id, "ok": True, "event_name": name,
                        "occurrences": payload["occurrences"]})
        _time.sleep(_DIRECT_PACE_SECONDS)
    return results


def update_releases(keys: list[str] | None = None, timeout_seconds: int | None = None,
                    batch_size: int = 4, batch_pause_seconds: float = 8.0) -> dict[str, Any]:
    """Capture + merge the latest occurrences for the given keys (default: all).

    Runs in small paced batches: each event is one page load and the anti-bot
    gate rate-limits bursts, so 14 events in one subprocess both concentrate
    the block risk and stretch past any sane timeout. Batches keep every run
    short, let partial success accumulate in the store, and stay idempotent —
    safe to call on a schedule or from the API's refresh worker.
    """
    import time

    all_specs: dict[str, dict[str, Any]] = {
        **EVENT_IDS,
        **{k: {kk: vv for kk, vv in v.items() if kk != "region"} for k, v in _REGION_EVENT_BY_KEY.items()},
    }
    wanted = [(key, all_specs[key]) for key in (keys or list(all_specs)) if key in all_specs]
    if not wanted:
        return {"requested": 0, "ok": 0, "failed": 0, "events": []}
    timeout = timeout_seconds or (60 + batch_size * 45)
    summary: list[dict[str, Any]] = []
    ok_count = failed_count = 0
    for start in range(0, len(wanted), batch_size):
        batch = wanted[start:start + batch_size]
        specs = [{"id": spec["id"], "slug": spec["slug"]} for _, spec in batch]
        results = fetch_occurrences(specs, timeout_seconds=timeout)
        for (key, spec), result in zip(batch, results):
            if not result.get("ok"):
                failed_count += 1
                summary.append({"key": key, "event_id": spec["id"], "ok": False, "reason": result.get("reason", "unknown")})
                continue
            # Identity gate: the id is a pointer, the event's own name is the
            # evidence. A capture whose title does not describe this indicator is
            # refused *before* the store is touched, so a wrong mapping can never
            # overwrite — or keep refreshing — the row's data. The existing store
            # is left as it is and the reason is reported per event.
            name_ok, name_reason = verify_event_name(key, result.get("event_name"))
            if not name_ok:
                failed_count += 1
                logger.warning("investing capture rejected for %s (event %s): %s", key, spec["id"], name_reason)
                summary.append({
                    "key": key, "event_id": spec["id"], "ok": False,
                    "reason": f"event_identity_mismatch: {name_reason}",
                    "event_name": result.get("event_name"),
                })
                continue
            raw_rows = result.get("occurrences") or []
            merged_raw = _merge_raw(spec["id"], raw_rows)
            releases = parse_occurrences(raw_rows)
            stored = _merge_releases(key, spec["id"], releases, event_name=result.get("event_name"))
            ok_count += 1
            summary.append({
                "key": key, "event_id": spec["id"], "ok": True,
                "event_name": result.get("event_name"),
                "fetched": len(raw_rows), "raw_rows": merged_raw, "releases": stored,
            })
        if start + batch_size < len(wanted):
            time.sleep(batch_pause_seconds)
    return {"requested": len(wanted), "ok": ok_count, "failed": failed_count, "events": summary}


# --- Consensus service layer ----------------------------------------------------
# What the Scorecard consumes. Units mirror the calendar adapter's conventions:
# values are converted to the row's unit (k rows count in thousands, JOLTS is
# reported by the site in millions), so no caller re-derives any of it.


def _unit_factor(raw_unit: str | None) -> float:
    """The site's unit label -> multiplier to absolute units ('K' = 1000)."""
    unit = str(raw_unit or "").strip().upper()
    if unit == "K":
        return 1_000.0
    if unit == "M":
        return 1_000_000.0
    return 1.0


def _row_value(value: float | None, raw_unit: str | None, row_unit: str) -> float | None:
    """Convert a stored value into the row's unit, or None when incomparable.

    Same discipline as ``_consensus_value`` in the scorecard: a percentage never
    fills a count row and the reverse. Count rows (``k``) read in thousands.
    """
    if value is None:
        return None
    row_unit = (row_unit or "").strip()
    raw_unit = str(raw_unit or "").strip()
    if row_unit == "%":
        return round(value, 2) if raw_unit == "%" else None
    if row_unit == "M":
        # Millions row (the reference prints JOLTS as 7.27M): a percent can never
        # fill it, and the site's own M/K labels are converted to this scale.
        if raw_unit == "%":
            return None
        return round(value * _unit_factor(raw_unit) / 1_000_000, 2)
    if row_unit in {"k", ""}:
        if raw_unit == "%":
            return None
        absolute = value * _unit_factor(raw_unit)
        return round(absolute / 1_000, 2) if row_unit == "k" else round(absolute, 2)
    return round(value, 4)


def _published(row: dict[str, Any]) -> bool:
    return row.get("actual") is not None


def select_releases(key: str, limit: int | None = None,
                    published: bool | None = None) -> list[dict[str, Any]]:
    """Stored releases oldest → newest, optionally filtered and windowed."""
    payload = load_releases(key)
    if not payload:
        return []
    rows = payload["releases"]
    if published is True:
        rows = [row for row in rows if _published(row)]
    elif published is False:
        rows = [row for row in rows if not _published(row)]
    return rows[-limit:] if limit else rows


def consensus_for_label(label: str, row_unit: str = "") -> dict[str, Any] | None:
    """Row-ready consensus block for a Scorecard macro label, or None.

    Works for US scorecard keys and region-prefixed heatmap keys ("AU CPI YoY")
    alike — the store layout and the identity gate are the same.

    Shape-compatible with the ForexFactory ``consensus_for`` block so
    ``_macro_row`` needs no changes:

    * the newest **published** release answers Actual/Forecast/Previous/Surprise
      of one release (``released=True``, ``forecast_basis='same_release'``);
    * when the newest event row is still scheduled (no actual yet), its forecast
      travels as the upcoming consensus (``released=False``,
      ``forecast_basis='next_release'``) and Surprise stays null with a reason —
      never a cross-release mix.
    """
    spec = EVENT_IDS.get(label)
    if spec is None:
        return None
    identity_ok, identity_reason = store_identity(label)
    if not identity_ok:
        logger.warning("release store refused for %s: %s", label, identity_reason)
        return None
    rows = select_releases(label)
    if not rows:
        return None
    # Filter out orphan rows with event_id=None that were mis-mapped to this key.
    # The spec's event_id is the authoritative identity; any row whose event_id
    # is present and different is a mapping error. Rows with event_id=None are
    # accepted only if no row with the correct event_id exists.
    expected_id = spec.get("id")
    if expected_id is not None:
        matched = [row for row in rows if row.get("event_id") == expected_id]
        if matched:
            rows = matched
    published_rows = [row for row in rows if _published(row)]
    scheduled_rows = [row for row in rows if not _published(row)]
    block: dict[str, Any] = {
        "title": label,
        "impact": "high",
        "raw_unit": (rows[-1].get("unit") or spec["unit"]),
        "source": "investing.com economic calendar (occurrences history)",
        # The event the numbers came from, as the source titles it. Carried into
        # the payload so the row can be audited against its indicator without
        # re-reading the store.
        "source_event": (load_releases(label) or {}).get("event_name"),
        "source_event_id": spec["id"],
    }
    if published_rows:
        # The newest published release answers Actual/Forecast/Previous/Surprise
        # of one event — even when a newer event is already scheduled (the
        # scheduled row never displaces the last actual).
        newest = published_rows[-1]
        raw_unit = newest.get("unit") or spec["unit"]
        block["raw_unit"] = raw_unit
        block.update({
            "event_date": newest["occurrence_time"],
            "actual": _row_value(newest.get("actual"), raw_unit, row_unit),
            "forecast": _row_value(newest.get("forecast"), raw_unit, row_unit),
            "previous": _row_value(newest.get("previous"), raw_unit, row_unit),
            "released": True,
            "forecast_basis": "same_release",
            "reference_period": newest.get("reference_period") or None,
        })
        actual, forecast = block["actual"], block["forecast"]
        block["surprise"] = (
            round(actual - forecast, 4) if actual is not None and forecast is not None else None
        )
        block["surprise_reason"] = None if block["surprise"] is not None else "forecast missing in source"
        upcoming = scheduled_rows[-1] if scheduled_rows and scheduled_rows[-1]["occurrence_time"] > newest["occurrence_time"] else None
        if upcoming is not None:
            block["next_forecast"] = _row_value(upcoming.get("forecast"), raw_unit, row_unit)
            block["next_event_date"] = upcoming["occurrence_time"]
        return block
    newest = scheduled_rows[-1]
    raw_unit = newest.get("unit") or spec["unit"]
    block["raw_unit"] = raw_unit
    block.update({
        "event_date": newest["occurrence_time"],
        "actual": None,
        "forecast": _row_value(newest.get("forecast"), raw_unit, row_unit),
        "previous": _row_value(newest.get("previous"), raw_unit, row_unit),
        "released": False,
        "forecast_basis": "next_release",
        "reference_period": newest.get("reference_period") or None,
        "surprise": None,
        "surprise_reason": "release pending",
    })
    return block


if __name__ == "__main__":  # pragma: no cover - manual probe
    import sys

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    keys = sys.argv[1:] or None
    print(json.dumps(update_releases(keys), indent=2))
