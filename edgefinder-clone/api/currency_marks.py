"""Per-currency macro marks — the Top Setups backbone (rules R1–R4).

Reverse-engineered from ``pages/Top Setups.html`` (snapshot 2026-10-20, frozen
in ``fixtures/contracts/v1/top_setups_reference.json``); evidence per rule in
``docs/TOP_SETUPS_DIVERGENCE_PLAN.md`` §4. The reference's macro columns are
built from **one mark per currency economy** (the eight currency-index rows are
that backbone) and derived per instrument:

* **R1 — FX pair**: ``clamp(base − quote, −2, +2)``. Measured exact on 343 of
  392 macro cells of the snapshot (87.5%); the residual cells (mPMI, Cnsmr
  Conf, PPI, PCE) are where the reference differences the underlying surprise
  *values* rather than the rounded marks — which is why ``raw_mark`` works at
  value level here (surprise against the release's own typical scale).
* **R2 — USD-quoted asset**: the US mark times the asset's exposure sign
  (``scorecard_service._macro_direction``): safe havens flip everything,
  dollar assets nothing, risk/industrial assets flip the inflation rows only.
  Measured exact (14/14 columns) on GOLD, SILVER, US10T, USOIL, NATGAS,
  COPPER, PLATINUM, BITCOIN, ETHEREUM, DOW, SPX500, NASDAQ and RUSSELL.
* **R3 — foreign equity index**: its own economy's mark times the equity sign
  (activity +1, inflation −1 — the same sign set R2 gives risk assets), and
  ``+0`` on every release its economy does not publish — never a borrowed US
  reading. Measured: DAX reproduces the rule 14/14 from the euro-area marks.
* **R4 — no release on a leg is ``+0``, not missing**: the reference prints a
  mark in every cell; a cross with no dollar leg prints ``+0`` on
  NFP/Claims/ADP/JOLTS and a USD pair answers those rows from the dollar leg
  (EURUSD NFP = 0 − (−1) = +1). This falls out of R1 with a zero default.

A mark is always an ``int`` on the reference's −2…+2 scale: 0 means the
reference's printed ``+0`` (in-line reading or no release on that leg). The
only ``None`` this module returns is *outside* the cells — the basis note
always says which evidence produced the mark.
"""
from __future__ import annotations

from typing import Any

# Column key -> the macro row label it reads (kept in step with
# scorecard_service.TOP_SETUP_MACRO_LABEL; the tests assert they agree).
COLUMN_LABELS: dict[str, str] = {
    "gdp": "GDP Growth QoQ",
    "mpmi": "Manufacturing PMIS",
    "spmi": "Services PMIS",
    "retail": "Retail Sales MoM",
    "cnsmr": "Consumer Confidence",
    "cpi": "CPI YoY",
    "ppi": "PPI YoY",
    "pce": "PCE YoY",
    "rates": "2 Yr Yield (21 day SMA)",
    "nfp": "Non-Farm Payroll",
    "urate": "Unemployment Rate %",
    "claims": "Weekly Jobless Claims",
    "adp": "ADP Employment Change",
    "jolts": "JOLTS Job Openings",
}

# The Inflation group — the rows risk/industrial assets read against the grain
# (rule R2's 4-of-14 flip) and the rows an equity index discounts (R3).
INFLATION_LABELS = frozenset({"CPI YoY", "PPI YoY", "PCE YoY", "2 Yr Yield (21 day SMA)"})

# Indicators whose economic direction is inverse to the raw surprise: a rise in
# claims/unemployment is a weaker labour market. The inversion is intrinsic to
# the row (before any per-asset rule), exactly as the scorecard applies it.
INVERSE_LABELS = frozenset({"Weekly Jobless Claims", "Unemployment Rate %"})

# Releases only the United States publishes: every non-US instrument prints
# +0 on these (rules R3/R4), and a USD pair answers them from its dollar leg.
US_ONLY_LABELS = frozenset({
    "Non-Farm Payroll", "Weekly Jobless Claims", "ADP Employment Change",
    "JOLTS Job Openings", "PCE YoY",
})

# The one leg where a US-only row is not US-only (D-55): the reference prints
# the Japanese Household Spending YoY under "PCE YoY" — the 08/10 print reads
# −3.1% actual vs −3.5% forecast on JP-YEN and NIKKEI, which is that release,
# not a US one. The leg reads the local store row; the evidence names the
# series it was read from ("JP Household Spending YoY"), never "PCE". Every
# other economy keeps printing +0 on that column.
JP_PCE_SUBSTITUTION = {"JPY": {"PCE YoY": "Household Spending YoY"}}


def _substituted_label(currency: str, label: str) -> str | None:
    """The local series this leg reads under a US-only label, if one exists."""
    return JP_PCE_SUBSTITUTION.get(currency, {}).get(label)

# The reference's "Interest Rates" column reads the local rate's DIRECTION:
# rising = hawkish = +1 for that currency, falling = dovish = −1, unchanged =
# +0. The US states it as a sentence over the 2yr yield ("The 2yr yield is
# rising (hawkish)"); every other economy publishes a policy-rate level in the
# same heatmap store, whose move against the previous release carries the same
# direction.
VELOCITY_LABEL = "2 Yr Yield (21 day SMA)"
RATE_ROW_PREFIX = "Interest Rates"

# Typical surprise scale per label, in the row's own unit. The scale turns a
# release surprise into a z-like number so every column can be read the same
# way; the constants travel with the payload instead of being implied.
TYPICAL_SURPRISE: dict[str, float] = {
    "GDP Growth QoQ": 0.20,        # %
    "Manufacturing PMIS": 1.00,    # index points
    "Services PMIS": 1.00,         # index points
    "Retail Sales MoM": 0.30,      # %
    "Consumer Confidence": 3.00,   # index points
    "CPI YoY": 0.15,               # %
    "PPI YoY": 0.30,               # %
    "PCE YoY": 0.15,               # %
    "Non-Farm Payroll": 50.0,      # k
    "Unemployment Rate %": 0.10,   # %
    "Weekly Jobless Claims": 12.0, # k
    "ADP Employment Change": 40.0, # k
    "JOLTS Job Openings": 0.25,    # M
    "2 Yr Yield (21 day SMA)": 0.15,  # % (change basis)
}
# **No invented band.** The reference's own +0 is not "a small surprise" — it
# is "no surprise information": the consensus equals the actual, or the economy
# does not publish that release. The reference's eight currency-index rows
# prove it cell by cell — every one of their zeros is a store row whose
# consensus equals its actual (JP mPMI 54.1 vs 54.1, EU CPI 3.8 vs 3.8) or a
# release the economy does not publish, while every genuine miss is graded ±1
# (the US services PMI missing by 0.2 index points is −1, not +0). A second,
# invented threshold in σ units silenced exactly those cells.
DEAD_BAND_SIGMA = 0.0
# A single economy's mark never exceeds ±1 (see ``raw_mark``); the ±2 the
# reference prints belongs to the FX pair differential, not to a lone release.
LARGE_BAND_SIGMA = 1.5

# Foreign equity indices: display symbol -> the local currency whose releases
# the row reads (rule R3). CHINA50 has no approved CNY region in the store, so
# its local rows stay +0 with that reason instead of borrowing US readings.
FOREIGN_INDEX_CURRENCY: dict[str, str | None] = {
    "UK100": "GBP",
    "GER40": "EUR",
    "JPN225": "JPY",
    "CHINA50": None,
}


def _clamp(value: int, low: int = -2, high: int = 2) -> int:
    return max(low, min(high, value))


def _legs(asset: dict[str, Any]) -> tuple[str, str | None]:
    """Base/quote currency exposure from the record's own fields (R1 input)."""
    if asset.get("asset_class") == "forex":
        symbol = str(asset["symbol"]).upper()
        return symbol[:3], symbol[3:]
    return str(asset.get("base_currency") or "USD").upper(), None


def _is_rate_level_row(row: dict[str, Any]) -> bool:
    """Is this the economy's policy-rate row (a level, not a surprise)?"""
    name = str(row.get("family") or row.get("label") or "")
    return name.startswith(RATE_ROW_PREFIX)


def raw_mark(row: dict[str, Any] | None, label: str) -> int:
    """One economy's own −1/0/+1 mark, from the release's value (rule R1's unit).

    The basis is the release surprise when the row carries one (actual against
    the consensus of that same event) and the move against the previous release
    otherwise — the payload's own ``mark_basis_kind`` decides. The statement row
    (2yr yield) votes its direction. A row with no reading at all prints 0: the
    reference's ``+0``.

    **One economy never prints ±2.** The reference's own 25 single-economy rows
    (the eight currency indexes plus the seventeen USD-quoted and foreign-index
    rows) carry **zero** ±2 cells in the fourteen macro columns — every one of
    their 350 macro cells is −1, 0 or +1. The ±2 the reference does print lives
    only in the FX pairs, and there it is the *differential* of two ±1 legs
    (``clamp(base − quote)``). A single economy that printed ±2 would inflate
    every pair it feeds (a ±2 leg would make the pair's differential jump by 2
    instead of 1), so the magnitude tier stops at ±1 and the pair cell does the
    rest.

    A policy-rate row is a **level**, not a surprise: the consensus for a rate
    decision is the rate itself, so "actual − forecast" is structurally zero
    and says nothing. What the reference's Interest Rates column grades is the
    **direction** of the rate — rising (hawkish) is +1, falling (dovish) −1,
    unchanged +0 — so the row's move against the previous release is read
    directly, with no band.
    """
    if not row:
        return 0
    direction = row.get("statement_direction")
    if direction is not None:
        return {"rising": 1, "falling": -1, "flat": 0}.get(direction, 0)
    if _is_rate_level_row(row):
        change = row.get("change_vs_previous")
        try:
            change = float(change) if change is not None else None
        except (TypeError, ValueError):
            change = None
        if change is None:
            return 0
        return 1 if change > 0 else -1 if change < 0 else 0
    basis = row.get("surprise") if row.get("mark_basis_kind") == "surprise" else None
    if basis is None:
        basis = row.get("change_vs_previous")
    if basis is None:
        # The row exists but carries no numeric reading: the reference's +0.
        return 0
    try:
        value = float(basis)
    except (TypeError, ValueError):
        return 0
    sigma = TYPICAL_SURPRISE.get(label) or 1.0
    z = value / sigma
    magnitude = 0 if abs(z) < DEAD_BAND_SIGMA else 1
    mark = magnitude if z > 0 else -magnitude if z < 0 else 0
    return mark * (-1 if label in INVERSE_LABELS else 1)


def _us_rows_by_label(us_rows: Any) -> dict[str, dict[str, Any]]:
    if isinstance(us_rows, dict):
        return us_rows
    return {row.get("label"): row for row in (us_rows or []) if row.get("label")}


_FIXTURE_CURRENCY_CACHE: dict[str, dict[str, dict[str, Any]]] = {}


def _fixture_currency_rows(currency: str) -> dict[str, dict[str, Any]]:
    """Labeled development rows for one economy, memoized per currency."""
    cached = _FIXTURE_CURRENCY_CACHE.get(currency)
    if cached is not None:
        return cached
    from api import scorecard_service as service
    rows: dict[str, dict[str, Any]] = {}
    for group in ("eco_growth", "jobs_market", "inflation"):
        for fixture_row in service._fixture_macro_group(group, {"symbol": currency})["rows"]:
            rows.setdefault(fixture_row.get("label"), fixture_row)
    _FIXTURE_CURRENCY_CACHE[currency] = rows
    return rows


def _leg_row(currency: str, label: str, us_rows: dict[str, dict[str, Any]]) -> dict[str, Any] | None:
    """The release row one currency reads for this label, or None (rule R4)."""
    if currency == "USD":
        return us_rows.get(label)
    substitution = _substituted_label(currency, label)
    if label in US_ONLY_LABELS and substitution is None:
        # NFP/Claims/ADP/JOLTS/PCE are US releases by definition of the
        # reference's columns: every other economy prints +0 there — the rule
        # the snapshot holds for all 22 non-USD crosses and four foreign
        # indices (88/88 and 16/16 cells).
        return None
    from api import scorecard_service as service  # lazy: tests monkeypatch its helpers
    rows = (service._cached_local_context(currency).get("rows") or {})
    row = rows.get(substitution or label)
    if row is not None:
        return row
    if substitution is not None:
        # The stand-in series is the only evidence this cell accepts: a missing
        # local release prints +0, never the US fixture row behind the label.
        return None
    if label == VELOCITY_LABEL:
        # The reference's "Interest Rates" column is the *local* rate's
        # direction. The US states it as a sentence about the 2yr yield; every
        # other economy publishes its policy rate under "Interest Rates (…)"
        # in the same heatmap store, and that row is the cell's evidence. The
        # US-only label ("2 Yr Yield (21 day SMA)") never exists locally, so
        # without this the column printed +0 on all seven foreign economies
        # while the reference printed a direction on six of them.
        for family, candidate in rows.items():
            if str(family).startswith(RATE_ROW_PREFIX):
                return candidate
    if not service.macro_service.macro_provider_enabled():
        # Development fixture: the store is empty and no provider is configured,
        # so the fixture rows the rest of the app shows stand in for the local
        # releases — labeled "Development macro fixture", never silently.
        return _fixture_currency_rows(currency).get(label)
    return None


def currency_mark(currency: str, label: str, us_rows: Any) -> tuple[int, str]:
    """One backbone mark for one currency, with the basis that produced it."""
    by_label = _us_rows_by_label(us_rows)
    row = _leg_row(currency, label, by_label)
    if row is None:
        if currency != "USD" and label in US_ONLY_LABELS:
            return 0, f"{label} is a US release — {currency} prints +0"
        return 0, f"no {currency} release on record for this row"
    mark = raw_mark(row, label)
    basis = row.get("mark_basis_kind") or "statement" if row.get("statement_direction") is not None else "no reading"
    return mark, f"{currency} release ({basis}: {row.get('actual', 'n/a')}{row.get('unit') or ''} vs {row.get('forecast', 'n/a')})"


def pair_cell(base_mark: int, quote_mark: int) -> int:
    """Rule R1: base-minus-quote differential on the −2…+2 scale."""
    return _clamp(base_mark - quote_mark)


def equity_sign(label: str) -> int:
    """Rule R3's exposure sign: equities ride growth and discount inflation."""
    return -1 if label in INFLATION_LABELS else 1


def foreign_index_cell(currency: str | None, label: str, us_rows: Any) -> tuple[int, str]:
    """Rule R3: the local economy's mark with equity signs; +0 on US-only rows."""
    if currency is None or (label in US_ONLY_LABELS and _substituted_label(currency, label) is None):
        return 0, f"{label} is not a local release for this market — prints +0"
    mark, basis = currency_mark(currency, label, us_rows)
    return mark * equity_sign(label), f"{currency} local release ({basis}) read with the equity exposure sign"


def macro_cell(asset: dict[str, Any], label: str, us_rows: Any, direction: dict[str, Any]) -> tuple[int, str]:
    """The Top Setups macro cell for one instrument row (rules R1–R4)."""
    klass = str(asset.get("asset_class") or "")
    base, quote = _legs(asset)
    display = str(asset.get("display_name") or asset["symbol"])

    if klass == "currency_index":
        # The backbone row itself: its own economy's mark, unflipped.
        mark, basis = currency_mark(base, label, us_rows)
        return mark, f"{label}: {basis}"

    if quote is not None:
        # Rule R1/R4: base-minus-quote differential; a leg with no release
        # contributes +0 (the dollar leg answering a cross is this rule too).
        base_mark, base_basis = currency_mark(base, label, us_rows)
        quote_mark, quote_basis = currency_mark(quote, label, us_rows)
        mark = pair_cell(base_mark, quote_mark)
        return mark, (
            f"{label}: base-minus-quote differential {base} {base_mark:+d} − {quote} {quote_mark:+d} "
            f"= {mark:+d} ({base}: {base_basis}; {quote}: {quote_basis})"
        )

    if display in FOREIGN_INDEX_CURRENCY or str(asset.get("symbol")) in FOREIGN_INDEX_CURRENCY:
        mark, basis = foreign_index_cell(
            FOREIGN_INDEX_CURRENCY.get(display) or FOREIGN_INDEX_CURRENCY.get(str(asset.get("symbol"))),
            label, us_rows,
        )
        return mark, f"{label}: {basis}"

    # Rule R2: the US reading with this asset's exposure signs.
    us_mark, basis = currency_mark("USD", label, us_rows)
    sign = direction["inflation"] if label in INFLATION_LABELS else direction["activity"]
    return us_mark * sign, (
        f"{label}: US release ({basis}) read with this asset's exposure sign "
        f"({direction['basis']}, {sign:+d})"
    )


# --- the evidence behind a cell ----------------------------------------------
#
# A macro mark is only as good as the release it was read from, and two rows
# with the same label are not the same datum: "CPI YoY" is the euro-area HICP on
# a EUR leg and the US CPI on a USD leg (3.8% and 3.7% on 22/10). The Asset
# Scorecard prints the release next to the mark, so it must print *the* release
# the mark was read from — the same branch of ``macro_cell``, the same row
# object — never the US row under a foreign asset's label.


def cell_legs(asset: dict[str, Any]) -> list[tuple[str, str | None]]:
    """The (role, currency) economies a macro cell of this instrument reads.

    The branches are ``macro_cell``'s own: a currency index reads its economy,
    a pair its base and quote, a foreign equity index its local economy (None
    when the store has no approved region for it), everything else the US.
    """
    klass = str(asset.get("asset_class") or "")
    base, quote = _legs(asset)
    if klass == "currency_index":
        return [("own", base)]
    if quote is not None:
        return [("base", base), ("quote", quote)]
    display = str(asset.get("display_name") or asset["symbol"])
    symbol = str(asset.get("symbol"))
    if display in FOREIGN_INDEX_CURRENCY or symbol in FOREIGN_INDEX_CURRENCY:
        return [("local", FOREIGN_INDEX_CURRENCY.get(display) or FOREIGN_INDEX_CURRENCY.get(symbol))]
    return [("us", "USD")]


def _region_of(currency: str | None) -> str | None:
    if currency is None:
        return None
    from api import scorecard_service as service  # lazy: avoids an import cycle
    return service._CURRENCY_REGION.get(currency)


def leg_evidence(role: str, currency: str | None, label: str, us_rows: Any) -> dict[str, Any]:
    """The one release a leg reads for ``label``, as the page prints it (or why none)."""
    region = _region_of(currency)
    base = {"role": role, "currency": currency, "region": region}
    if currency is None:
        return {**base, "status": "missing",
                "reason": "no approved regional release store for this market, so the row prints +0"}
    if currency != "USD" and label in US_ONLY_LABELS and _substituted_label(currency, label) is None:
        return {**base, "status": "not_published",
                "reason": f"{label} is a US release; {currency} publishes no equivalent, so the row prints +0"}
    row = _leg_row(currency, label, _us_rows_by_label(us_rows))
    if row is None:
        return {**base, "status": "missing", "reason": f"no current {currency} release on record for {label}"}
    statement = row.get("statement") if row.get("display") == "statement" else None
    return {
        **base,
        "status": "live" if row.get("status") in (None, "live") else row.get("status"),
        # The exact series, so two rows that share a label can never be taken
        # for one another ("EU CPI YoY" vs "FRED (CPIAUCSL)").
        "series": row.get("store_key") or row.get("series_id") or row.get("label"),
        "label": row.get("label"),
        "actual": row.get("actual"),
        "forecast": row.get("forecast"),
        "previous": row.get("previous"),
        "surprise": row.get("surprise"),
        "unit": row.get("unit") or "",
        "period": str(row.get("period") or "")[:10] or None,
        "source": row.get("source"),
        "statement": statement,
        "basis": row.get("mark_basis_kind") or ("statement" if statement else None),
        "mark": raw_mark(row, label),
    }


def cell_evidence(asset: dict[str, Any], label: str, us_rows: Any) -> list[dict[str, Any]]:
    """Every release behind one macro cell, in ``cell_legs`` order."""
    return [leg_evidence(role, currency, label, us_rows) for role, currency in cell_legs(asset)]
