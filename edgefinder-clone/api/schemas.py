"""Strict, provider-neutral contracts for the read-only market-intelligence API.

Provider adapters and fixtures must normalize into these models before data reaches
an endpoint or the frontend.  The contracts intentionally retain provenance on
every observed, normalized, and derived record.
"""
from __future__ import annotations

from datetime import datetime
from typing import Any, Literal, cast, get_args

from pydantic import BaseModel, ConfigDict, Field, model_validator

DataStatus = Literal["live", "delayed", "stale", "missing", "error", "disabled", "fixture", "partial"]
HealthStatus = Literal[
    "healthy", "live", "delayed", "fixture", "partial", "stale", "missing", "error", "disabled"
]
AssetClass = Literal["commodities", "forex", "indices", "rates", "crypto", "equities", "etfs"]
InstrumentType = Literal[
    "broker_cfd", "cfd_or_reference", "spot", "future", "continuous_future", "equity",
    "etf", "index", "rate", "crypto", "reference",
]
Direction = Literal[
    "strongly_constructive", "constructive", "mixed", "unfavorable",
    "strongly_unfavorable", "insufficient_data",
]
FactorRole = Literal["directional", "direction_neutral"]
DataClass = Literal["observed", "normalized", "derived"]


HEALTH_STATUS_VALUES = frozenset(get_args(HealthStatus))


def health_status(value: str | None, *, fallback: HealthStatus = "missing") -> HealthStatus:
    """Map a provider's own vocabulary onto the health contract.

    Feeds describe their coverage in their own words — ``empty`` for a store with
    no writes yet, ``unavailable`` for a feed that could not be read. Those words
    are not ``HealthStatus`` literals, and a single non-literal value anywhere in
    a health payload fails response validation, turning the readiness probe into
    a 500. The launcher waits on ``/health``, so that failure presents as
    "API failed to become ready" even though the API is up. Unrecognized values
    are reported as ``fallback`` (data we do not have) instead of raising.
    """
    return cast(HealthStatus, value) if value in HEALTH_STATUS_VALUES else fallback


class ContractModel(BaseModel):
    """Reject accidental provider-specific fields at contract boundaries."""

    # protected_namespaces=() permits the domain field `model_version` without
    # colliding with Pydantic's `model_` protected namespace (warning otherwise).
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True, protected_namespaces=())


class Provenance(ContractModel):
    """Metadata required to interpret the freshness and origin of a value."""

    source: str = Field(min_length=1)
    provider_symbol: str | None = None
    observed_at: datetime | None = None
    retrieved_at: datetime
    timezone: str = Field(min_length=1)
    status: DataStatus
    freshness_seconds: int | None = Field(default=None, ge=0)
    is_delayed: bool = False
    is_stale: bool = False
    quality_flags: list[str] = Field(default_factory=list)
    license_scope: str = Field(default="internal-display", min_length=1)
    data_class: DataClass = "observed"

    @model_validator(mode="after")
    def validate_state_flags(self) -> "Provenance":
        if self.status == "stale" and not self.is_stale:
            raise ValueError("stale records must set is_stale=true")
        if self.status in {"missing", "error", "disabled"} and self.observed_at is not None:
            raise ValueError(f"{self.status} records cannot claim an observed_at timestamp")
        if self.status in {"live", "delayed", "fixture"} and self.observed_at is None:
            raise ValueError(f"{self.status} records require observed_at")
        if self.status == "delayed" and not self.is_delayed:
            raise ValueError("delayed records must set is_delayed=true")
        return self


class Instrument(ContractModel):
    id: str = Field(min_length=1)
    symbol: str = Field(min_length=1)
    name: str = Field(min_length=1)
    asset_class: AssetClass
    subclass: str = Field(min_length=1)
    sector: str = Field(min_length=1)
    instrument_type: InstrumentType
    currency: str = Field(min_length=1)
    provider_symbols: dict[str, str] = Field(default_factory=dict)
    base_currency: str | None = None
    quote_currency: str | None = None
    # Kept for backwards-compatible construction; provider_symbols is canonical.
    provider_symbol: str | None = None
    contract_month: str | None = None
    expiry_at: datetime | None = None
    tick_size: float | None = Field(default=None, gt=0)
    price_precision: int = Field(default=2, ge=0, le=12)
    session_calendar: str = Field(default="provider-defined", min_length=1)
    # Other names that mean this same instrument (US30 → DOW, DJI, DJIA, …), so a
    # caller can see every spelling the API accepts. See api/aliases.py.
    aliases: list[str] = Field(default_factory=list)
    coverage: list[str] = Field(default_factory=list)
    optional_modules: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def validate_mapping(self) -> "Instrument":
        if not self.provider_symbols and self.provider_symbol is None:
            raise ValueError("instrument needs an explicit provider symbol mapping")
        return self


class Quote(Provenance):
    instrument_id: str
    bid: float | None = None
    ask: float | None = None
    last_price: float | None = None
    midpoint: float | None = None
    spread: float | None = None
    day_open: float | None = None
    day_high: float | None = None
    day_low: float | None = None
    previous_close: float | None = None
    change: float | None = None
    change_pct: float | None = None
    currency: str = Field(min_length=1)
    market_state: str = Field(min_length=1)


class Bar(Provenance):
    instrument_id: str
    timeframe: str = Field(min_length=1)
    timestamp: datetime
    open: float
    high: float
    low: float
    close: float
    volume: float | None = None
    volume_type: str | None = None
    bar_close_at: datetime | None = None

    @model_validator(mode="after")
    def validate_price_range(self) -> "Bar":
        if self.high < self.low:
            raise ValueError("bar high cannot be below low")
        if self.open < self.low or self.open > self.high:
            raise ValueError("bar open must be within low/high range")
        if self.close < self.low or self.close > self.high:
            raise ValueError("bar close must be within low/high range")
        return self


class MacroObservation(Provenance):
    series_id: str = Field(min_length=1)
    label: str = Field(min_length=1)
    value: float | None = None
    unit: str = Field(min_length=1)
    period: str = Field(min_length=1)
    release_at: datetime | None = None
    revision_at: datetime | None = None
    change: float | None = None
    country: str | None = None
    frequency: str = Field(min_length=1)


class EconomicEvent(Provenance):
    event_id: str = Field(min_length=1)
    title: str = Field(min_length=1)
    country: str | None = None
    currency: str | None = None
    impact: Literal["low", "medium", "high", "unknown"]
    scheduled_at: datetime
    actual: float | str | None = None
    forecast: float | str | None = None
    previous: float | str | None = None
    revision: float | str | None = None


class FactorObservation(Provenance):
    key: str = Field(min_length=1)
    label: str = Field(min_length=1)
    instrument_id: str
    raw_value: float | str | None = None
    raw_unit: str | None = None
    normalized_value: float | None = Field(default=None, ge=-1, le=1)
    direction: str = Field(min_length=1)
    direction_role: FactorRole = "directional"
    weight: float = Field(gt=0, le=1)
    contribution: float | None = None
    confidence: float | None = Field(default=None, ge=0, le=1)
    calculation_version: str = Field(min_length=1)
    quality: str = Field(min_length=1)
    inputs: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def validate_factor_state(self) -> "FactorObservation":
        unavailable = self.status in {"missing", "stale", "error", "disabled"} or self.normalized_value is None
        if unavailable and self.contribution is not None:
            raise ValueError("unavailable factors cannot have a contribution")
        if self.direction_role == "direction_neutral" and self.contribution is not None:
            raise ValueError("direction-neutral factors cannot contribute directionally")
        if self.status in {"missing", "stale", "error", "disabled"} and self.quality not in {"missing", "stale", "error", "disabled"}:
            raise ValueError("factor quality must explain its unavailable status")
        return self


class ScoreExclusion(ContractModel):
    key: str = Field(min_length=1)
    reason: str = Field(min_length=1)
    weight: float = Field(gt=0, le=1)
    status: DataStatus | None = None


class ScoreSnapshot(ContractModel):
    instrument_id: str = Field(min_length=1)
    score: float | None = Field(default=None, ge=-10, le=10)
    scale: tuple[float, float] = (-10, 10)
    direction: Direction
    factors: list[FactorObservation] = Field(default_factory=list)
    exclusions: list[ScoreExclusion] = Field(default_factory=list)
    completeness: float = Field(ge=0, le=1)
    model_version: str = Field(min_length=1)
    calculated_at: datetime
    warnings: list[str] = Field(default_factory=list)
    conflict: bool = False
    conflict_label: str | None = None
    strongest_positive_key: str | None = None
    strongest_negative_key: str | None = None
    dispersion: float | None = Field(default=None, ge=0, le=2)

    @model_validator(mode="after")
    def validate_score_state(self) -> "ScoreSnapshot":
        if self.conflict and not self.conflict_label:
            raise ValueError("conflicting scores require a conflict_label")
        if self.score is None and self.direction != "insufficient_data":
            raise ValueError("nullable scores must use insufficient_data direction")
        if self.score is not None and self.direction == "insufficient_data":
            raise ValueError("insufficient_data direction cannot have a score")
        if self.score is not None:
            expected = sum((factor.contribution or 0) for factor in self.factors)
            # Contributions are rounded for display; allow a cent of accumulated error.
            if abs(expected - self.score) > 0.05 and self.factors:
                raise ValueError("score must equal the sum of factor contributions")
        return self


class ProviderHealth(ContractModel):
    name: str = Field(min_length=1)
    capability: str = Field(min_length=1)
    status: HealthStatus
    last_success_at: datetime | None = None
    observed_at: datetime | None = None
    latency_ms: int | None = Field(default=None, ge=0)
    stale_after_seconds: int | None = Field(default=None, ge=0)
    records: int = Field(default=0, ge=0)
    error_code: str | None = None
    error_message: str | None = None
    retry_at: datetime | None = None


class ApiEnvelope(ContractModel):
    request_id: str = Field(min_length=1)
    generated_at: datetime


class HealthResponse(ApiEnvelope):
    ok: bool
    read_only: Literal[True]
    catalog_source: str
    catalog_count: int = Field(ge=0)
    # Every value in `providers` is a status, so anything that is not a status
    # (the release store's last write, for instance) belongs at the top level.
    providers: dict[str, HealthStatus]
    release_store_updated_at: datetime | None = None
    market_coverage: dict[str, Any] | None = None
    refresh_worker: dict[str, Any] = Field(default_factory=dict)


class DataHealthResponse(ApiEnvelope):
    items: list[ProviderHealth]
    storage_errors: dict[str, str] = Field(default_factory=dict)
    # Release staleness (3.1): per-key freshness vs cadence; optional with defaults for back-compat.
    release_staleness: list[dict[str, Any]] = Field(default_factory=list)
    release_staleness_summary: dict[str, Any] | None = None


class ReleaseStatusResponse(ApiEnvelope):
    """Dedicated release-store status: sweep clock + per-key staleness + worker health."""

    release_store_updated_at: datetime | None = None
    last_full_sweep_at: datetime | None = None
    last_regional_sweep_at: datetime | None = None
    refresh_worker: dict[str, Any] = Field(default_factory=dict)
    staleness: list[dict[str, Any]] = Field(default_factory=list)
    summary: dict[str, Any] = Field(default_factory=dict)


class InstrumentListResponse(ApiEnvelope):
    items: list[Instrument]
    count: int = Field(ge=0)
    total_catalog_count: int = Field(ge=0)
    asset_classes: list[str]
    inventory_source: str


class SymbolResolutionResponse(ApiEnvelope):
    """Answer to "what is this instrument called?" — the alias table, exposed.

    ``resolved`` is the canonical catalog symbol, or null when the name is not a
    catalog instrument. ``known`` is true for the names that are recognized but
    deliberately resolve to nothing (``GC`` futures, an ETF stand-in), so a
    caller can tell "unknown name" apart from "known, out of scope".
    """

    query: str = Field(min_length=1)
    resolved: str | None = None
    canonical_name: str | None = None
    known: bool
    accepted_names: list[str] = Field(default_factory=list)
    explanation: str = Field(min_length=1)


class ScannerRow(ContractModel):
    instrument: Instrument
    last_price: float | None = None
    change_pct: float | None = None
    score: float | None = Field(default=None, ge=-10, le=10)
    direction: Direction
    completeness: float = Field(ge=0, le=1)
    quality: str
    quote_quality: str | None = None
    score_quality: str | None = None
    quote_observed_at: datetime | None = None
    factor_summary: dict[str, float | None] = Field(default_factory=dict)


class ScannerResponse(ApiEnvelope):
    items: list[ScannerRow]
    count: int = Field(ge=0)
    total_matches: int = Field(ge=0)
    model_version: str
    catalog_count: int = Field(ge=0)


class AssetOverviewResponse(ApiEnvelope):
    instrument: Instrument
    quote: Quote
    score: ScoreSnapshot
    quality: str
    quote_quality: str | None = None
    score_quality: str | None = None
    returns: dict[str, float | None]
    macro_context: dict[str, Any]
    modules: dict[str, dict[str, Any]]


class ChartResponse(ApiEnvelope):
    symbol: str
    timeframe: str
    bars: list[Bar]
    source: str
    status: DataStatus
    overlays: dict[str, float | None] = Field(default_factory=dict)


class IndicatorBar(ContractModel):
    date: str = Field(min_length=1)
    open: float
    high: float
    low: float
    close: float
    volume: float | None = None
    score: float | None = Field(default=None, ge=-10, le=10)
    moving_averages: dict[str, float | None] = Field(default_factory=dict)


class IndicatorScorePoint(ContractModel):
    date: str = Field(min_length=1)
    score: float = Field(ge=-10, le=10)
    bias: str = Field(min_length=1)
    reference_score: float | None = None
    score_source: Literal["reference", "composite"] | None = None


class IndicatorFlip(ContractModel):
    date: str = Field(min_length=1)
    threshold: float
    direction: Literal["bullish", "bearish"]
    previous_score: float = Field(ge=-10, le=10)
    score: float = Field(ge=-10, le=10)


class IndicatorResponse(ApiEnvelope):
    symbol: str = Field(min_length=1)
    name: str = Field(min_length=1)
    range: str = Field(min_length=1)
    bars: list[IndicatorBar]
    moving_averages: list[int]
    score_series: list[IndicatorScorePoint]
    flips: list[IndicatorFlip]
    latest_score: float | None = Field(default=None, ge=-10, le=10)
    latest_bias: str | None = None
    score_source: Literal["reference", "composite"] | None = None
    latest_close: float
    updated_at: datetime
    source: str = Field(min_length=1)
    status: DataStatus
    coverage: dict[str, Any]
    method_note: str = Field(min_length=1)


class TradePlanBar(ContractModel):
    date: str = Field(min_length=1)
    open: float
    high: float
    low: float
    close: float
    trend_close: float | None = None
    trend_plus: float | None = None
    trend_minus: float | None = None


class TradeEntryZone(ContractModel):
    min: float
    max: float
    midpoint: float


class TradePlanResponse(ApiEnvelope):
    symbol: str = Field(min_length=1)
    name: str = Field(min_length=1)
    technical_bias: Literal["Bullish", "Bearish", "Neutral"]
    setup_available: bool
    entry_zone: TradeEntryZone | None = None
    stop_idea: float | None = None
    target_idea: float | None = None
    reward_risk: float | None = Field(default=None, ge=0)
    atr: float | None = Field(default=None, ge=0)
    latest_close: float
    precision: int = Field(ge=0, le=8)
    sessions: int = Field(ge=1)
    bars: list[TradePlanBar]
    as_of: str = Field(min_length=1)
    source: str = Field(min_length=1)
    status: DataStatus
    inputs: dict[str, Any]
    method_note: str = Field(min_length=1)
    not_advice_note: str = Field(min_length=1)


class FactorsResponse(ApiEnvelope):
    symbol: str
    model_version: str
    items: list[FactorObservation]
    exclusions: list[ScoreExclusion]


class CalendarResponse(ApiEnvelope):
    items: list[EconomicEvent]
    source: str
    window: str


class MacroOverviewResponse(ApiEnvelope):
    regime: dict[str, Any]
    observations: list[MacroObservation]


class MacroSeriesRecord(ContractModel):
    timestamp: datetime
    value: float
    unit: str
    release_at: datetime | None = None
    is_revision: bool = False


class MacroSeries(ContractModel):
    series_id: str = Field(min_length=1)
    label: str = Field(min_length=1)
    unit: str = Field(min_length=1)
    frequency: str = Field(min_length=1)
    source: str = Field(min_length=1)
    provider_symbol: str | None = None
    observed_at: datetime
    retrieved_at: datetime
    timezone: str = Field(min_length=1)
    status: DataStatus
    is_stale: bool = False
    is_delayed: bool = False
    freshness_seconds: int | None = Field(default=None, ge=0)
    quality_flags: list[str] = Field(default_factory=list)
    license_scope: str = Field(default="internal-display", min_length=1)
    data_class: DataClass = "observed"
    records: list[MacroSeriesRecord]
    warnings: list[str] = Field(default_factory=list)


class MacroSeriesResponse(ApiEnvelope):
    series: MacroSeries


class HeatmapCell(ContractModel):
    period: str = Field(min_length=1)
    value: float
    normalized: float = Field(ge=-1, le=1)
    actual: str | None = None
    forecast: str | None = None
    previous: str | None = None
    is_revision: bool = False
    status: DataStatus


class HeatmapRow(ContractModel):
    series_id: str = Field(min_length=1)
    label: str = Field(min_length=1)
    unit: str = Field(min_length=1)
    source: str = Field(min_length=1)
    status: DataStatus
    observed_at: datetime
    retrieved_at: datetime
    cells: list[HeatmapCell]


class EconomicHeatmapResponse(ApiEnvelope):
    region: str = Field(min_length=1)
    window: str = Field(min_length=1)
    periods: list[str]
    rows: list[HeatmapRow]
    coverage_note: str | None = None
    consensus_note: str = Field(min_length=1)


# --- Economic Heatmaps: the reference release-impact model ---------------------

ImpactDirection = Literal["Bullish", "Bearish", "Neutral"]


class HeatmapReleaseRow(ContractModel):
    """One printed row plus the newest store reading of the same release."""

    rank: int = Field(ge=1)
    indicator: str = Field(min_length=1)
    weight: str | None = None
    date: str | None = None
    date_iso: str | None = None
    surprise: str | None = None
    actual: str | None = None
    forecast: str | None = None
    previous: str | None = None
    surprise_value: float | None = None
    actual_value: float | None = None
    forecast_value: float | None = None
    previous_value: float | None = None
    usd_impact: ImpactDirection
    stocks_impact: ImpactDirection
    key: str | None = None
    unit: str | None = None
    source: Literal["release store", "reference"]
    status: Literal["match", "revised", "vintage", "newer", "missing", "unmapped", "empty"]
    vintage_days: int | None = None
    live: dict[str, Any] | None = None
    divergences: list[dict[str, Any]]


class HeatmapImpact(ContractModel):
    rank: int = Field(ge=1)
    indicator: str | None = None
    usd: ImpactDirection
    stocks: ImpactDirection
    computed_usd: ImpactDirection | None = None
    computed_stocks: ImpactDirection | None = None
    verified: bool
    source: Literal["computed", "reference"]


class HeatmapGauge(ContractModel):
    label: str = Field(min_length=1)
    value: float = Field(ge=0, le=100)
    printed: float | None = None
    source: Literal["reference"]
    table_beats: int = Field(ge=0)
    table_rows: int = Field(ge=0)
    table_value: float | None = Field(default=None, ge=0, le=100)
    matches_table: bool


class HeatmapScore(ContractModel):
    symbol: str = Field(min_length=1)
    value: float
    source: Literal["reference"]


class EconomicHeatmapReleasesResponse(ApiEnvelope):
    region: str = Field(min_length=1)
    source_page: str = Field(min_length=1)
    title: str = Field(min_length=1)
    snapshot: str = Field(min_length=1)
    captured_at: str | None = None
    as_of: str = Field(min_length=10)
    status: DataStatus
    currency: str = Field(min_length=3, max_length=3)
    impact_column: str = Field(min_length=3, max_length=3)
    description: str = Field(min_length=1)
    rows: list[HeatmapReleaseRow]
    impacts: list[HeatmapImpact]
    gauges: list[HeatmapGauge]
    scores: list[HeatmapScore]
    coverage: dict[str, Any]
    reconciliation: dict[str, Any]
    method_note: str = Field(min_length=1)
    source: str = Field(min_length=1)


# --- CPI year-x-year (prints/NEW prints/CPI_yearxyear*.png) --------------------

class CpiSeriesPoint(ContractModel):
    """One month of the CPI chart: published bar, forecast line and the target."""

    month: str = Field(min_length=7)          # '2026-09'
    label: str = Field(min_length=1)          # 'Sep 2026'
    cpi: float | None = None                  # bar (carried forward between releases)
    cpi_forecast: float | None = None         # red line
    target_inflation_rate: float | None = None  # dashed line
    released: bool
    release_date: str | None = None
    reference_period: str | None = None


class CpiCountry(ContractModel):
    currency: str = Field(min_length=3, max_length=3)
    name: str = Field(min_length=1)
    target: float | None = None


class CpiCountriesResponse(ApiEnvelope):
    countries: list[CpiCountry]


class CpiYearXYearResponse(ApiEnvelope):
    currency: str = Field(min_length=3, max_length=3)
    name: str = Field(min_length=1)
    target_inflation_rate: float | None = None
    series: list[CpiSeriesPoint]
    status: DataStatus
    source: str = Field(min_length=1)
    last_release_date: str | None = None
    last_release_value: float | None = None
    range: dict[str, str] | None = None


# --- Phase 5 wave 3: trade ideas and scenario backtests ------------------------

class TradeIdeaCondition(ContractModel):
    factor: str = Field(min_length=1)
    requirement: str = Field(min_length=1)
    current: str = Field(min_length=1)
    met: bool


class TradeIdeaResponse(ApiEnvelope):
    symbol: str = Field(min_length=1)
    generated_at: datetime
    status: DataStatus
    idea_state: str = Field(min_length=1)
    direction: str = Field(min_length=1)
    headline: str = Field(min_length=1)
    conditions: list[TradeIdeaCondition]
    context: dict[str, Any]
    not_advice_note: str = Field(min_length=1)


class BacktestOutcome(ContractModel):
    label: str = Field(min_length=1)
    horizon_bars: int = Field(ge=1)
    hit_rate_pct: float | None = None
    median_outcome_pct: float | None = None
    best_outcome_pct: float | None = None
    worst_outcome_pct: float | None = None
    observations: int = Field(ge=0)


class BacktestResponse(ApiEnvelope):
    symbol: str = Field(min_length=1)
    scenario: str = Field(min_length=1)
    generated_at: datetime
    status: DataStatus
    sample_size: int = Field(ge=0)
    sample_window: str = Field(min_length=1)
    outcomes: list[BacktestOutcome]
    methodology_note: str = Field(min_length=1)
    limitations: list[str]


# --- Scenario Backtests (the reference's matrix page) ----------------------------

class BacktestHorizons(ContractModel):
    """Average forward return per reference column, in percent (None = no data)."""

    model_config = ConfigDict(populate_by_name=True)

    day_1: float | None = Field(default=None, alias="1d")
    week_1: float | None = Field(default=None, alias="1w")
    month_1: float | None = Field(default=None, alias="1m")
    month_6: float | None = Field(default=None, alias="6m")
    month_12: float | None = Field(default=None, alias="12m")


ReferenceStatus = Literal["match", "differs", "not-printed", "unverified", "unavailable"]


class BacktestReferenceRow(ContractModel):
    """The value the reference prints for this row, kept for auditing.

    ``source='capture'`` means the value was extracted from the saved export;
    ``source='print'`` is a transcription whose image is not in the tree, so it
    is labelled ``unverified`` and never counted as captured parity.
    """

    occurrences: int = Field(ge=0)
    horizons: BacktestHorizons
    printed_occurrences: str | None = None
    printed_horizons: dict[str, str | None] = Field(default_factory=dict)
    source: Literal["capture", "print"] = "capture"


class ScenarioCapture(ContractModel):
    """The captured export the printed columns come from."""

    title: str = Field(min_length=1)
    file: str
    captured_at: str | None = None
    captured_at_note: str = ""
    as_of: str | None = None
    as_of_note: str = ""
    symbol: str = ""
    printed_headers: list[str]
    printed_rows: int = Field(ge=0)
    note: str = ""


class ScenarioBacktestRow(ContractModel):
    key: str = Field(min_length=1)
    scenario: str = Field(min_length=1)
    category: str = Field(min_length=1)
    source: str = Field(min_length=1)
    status: DataStatus
    note: str = ""
    occurrences: int | None = Field(default=None, ge=0)
    horizons: BacktestHorizons
    observations: dict[str, int] = Field(default_factory=dict)
    triggers_including_incomplete: int | None = Field(default=None, ge=0)
    reference: BacktestReferenceRow | None = None
    reference_status: ReferenceStatus = "not-printed"
    reference_delta_occurrences: int | None = None
    reference_delta_horizons: dict[str, float | None] = Field(default_factory=dict)
    reference_matches: bool | None = None
    divergence_note: str | None = None


class ScenarioCategory(ContractModel):
    key: str = Field(min_length=1)
    label: str = Field(min_length=1)
    count: int = Field(ge=0)


class BacktestParity(ContractModel):
    """Captured-row parity.  ``matched`` is strict (count + all five averages);
    ``occurrences_matched`` is the weaker count-only agreement that pins the
    trigger definition when the reference's sample ends on another session."""

    compared: int = Field(ge=0)
    matched: int = Field(ge=0)
    occurrences_matched: int = Field(default=0, ge=0)
    divergent: int = Field(ge=0)
    unavailable: int = Field(ge=0)
    not_printed: int = Field(default=0, ge=0)
    unverified: int = Field(default=0, ge=0)
    matched_rows: list[str]
    occurrence_matched_rows: list[str] = Field(default_factory=list)
    divergent_rows: list[str]
    not_printed_rows: list[str] = Field(default_factory=list)


class ScenarioBacktestsResponse(ApiEnvelope):
    """One instrument's scenario matrix, in the reference's row order."""

    symbol: str = Field(min_length=1)
    page_symbol: str = Field(min_length=1)
    series_symbol: str = Field(min_length=1)
    proxy_note: str = ""
    status: DataStatus
    sample_window: str = Field(min_length=1)
    sample_bars: int = Field(ge=0)
    sample_source: str = Field(min_length=1)
    sample_detail: str = ""
    capture: ScenarioCapture | None = None
    categories: list[ScenarioCategory]
    rows: list[ScenarioBacktestRow]
    all_row_keys: list[str]
    parity: BacktestParity
    methodology_note: str = Field(min_length=1)
    limitations: list[str]


class ScenarioSymbolOption(ContractModel):
    symbol: str = Field(min_length=1)
    page_symbol: str = Field(min_length=1)
    series_symbol: str = Field(min_length=1)


class ScenarioSymbolsResponse(ApiEnvelope):
    options: list[ScenarioSymbolOption]


class MethodologyResponse(ApiEnvelope):
    models: list[dict[str, Any]]
    factors: list[dict[str, Any]]
    disclaimer: str


# --- Phase 5: history, seasonality, positioning, derived views -----------------

class ScoreHistoryPoint(ContractModel):
    calculated_at: datetime
    # The edgefinder-v0 composite (legacy context score, −10…+10).
    score: float | None = Field(default=None, ge=-10, le=10)
    # The EdgeFinder score the Top Setups table printed when the snapshot was
    # taken (Σ of its 18 marks): the series every "EdgeFinder score" chart plots.
    reference_score: float | None = None


class ScoreHistoryResponse(ApiEnvelope):
    symbol: str = Field(min_length=1)
    model_version: str = Field(min_length=1)
    status: DataStatus
    retrieved_at: datetime
    points: list[ScoreHistoryPoint]
    # One point per session (the last snapshot of each UTC day) of the
    # EdgeFinder score — the bars of the scorecards' "score over time" charts.
    daily: list[dict[str, Any]] = Field(default_factory=list)
    score_basis: str | None = None


class UpdatesLogResponse(ApiEnvelope):
    status: DataStatus
    total_entries: int = Field(ge=0)
    retrieved_at: datetime
    entries: list[dict[str, Any]]


class SeasonalityMonth(ContractModel):
    month: str = Field(min_length=1)
    avg_return_pct: float | None = None
    win_rate: int | None = Field(default=None, ge=0, le=100)
    sample_size: int = Field(ge=0)


class SeasonalityResponse(ApiEnvelope):
    symbol: str = Field(min_length=1)
    years_used: int = Field(ge=0)
    source_detail: str = Field(min_length=1)
    status: DataStatus
    retrieved_at: datetime
    strongest_month: SeasonalityMonth | None = None
    months: list[SeasonalityMonth]
    method_note: str = Field(min_length=1)


class CotReport(ContractModel):
    report_date: str = Field(min_length=1)
    contract: str = Field(min_length=1)
    cftc_code: str = Field(min_length=1)
    open_interest: int = Field(ge=0)
    noncommercial_long: int = Field(ge=0)
    noncommercial_short: int = Field(ge=0)
    commercial_long: int = Field(ge=0)
    net_noncommercial: int
    net_change_pct: float | None = None


class CotHistoryResponse(ApiEnvelope):
    symbol: str = Field(min_length=1)
    cftc_code: str = Field(min_length=1)
    contract_name: str = Field(min_length=1)
    retrieved_at: datetime
    status: DataStatus
    mapping_confirmed: bool
    mapping_note: str | None = None
    license_scope: str = Field(min_length=1)
    reports: list[CotReport]


class DisaggregatedCotReport(ContractModel):
    report_date: str = Field(min_length=1)
    contract: str = Field(min_length=1)
    cftc_code: str = Field(min_length=1)
    open_interest: int = Field(ge=0)
    managed_money_long: int = Field(ge=0)
    managed_money_short: int = Field(ge=0)
    managed_money_spread: int = Field(ge=0)
    net_managed_money: int
    net_change_pct: float | None = None
    mm_long_share_pct: float | None = None
    producer_long: int = Field(ge=0)
    swap_long: int = Field(ge=0)
    other_long: int = Field(ge=0)


class CotDisaggregatedResponse(ApiEnvelope):
    symbol: str = Field(min_length=1)
    cftc_code: str = Field(min_length=1)
    contract_name: str = Field(min_length=1)
    source: str = Field(min_length=1)
    retrieved_at: datetime
    status: DataStatus
    mapping_confirmed: bool
    mapping_note: str | None = None
    license_scope: str = Field(min_length=1)
    reports: list[DisaggregatedCotReport]


class CotTrendPoint(ContractModel):
    report_date: str = Field(min_length=1)
    net_managed_money: int


class CotTrendsResponse(ApiEnvelope):
    symbol: str = Field(min_length=1)
    status: DataStatus
    source: str = Field(min_length=1)
    retrieved_at: datetime
    report_date: str = Field(min_length=1)
    net_latest: int
    net_wow_delta: int | None = None
    net_wow_delta_pct: float | None = None
    net_avg_8w: int
    net_max: int
    net_min: int
    net_range: int
    trend_direction: str = Field(min_length=1)
    series: list[CotTrendPoint]
    derivation_note: str = Field(min_length=1)


class CotVelocityPoint(ContractModel):
    report_date: str = Field(min_length=1)
    delta: int


class CotVelocityResponse(ApiEnvelope):
    symbol: str = Field(min_length=1)
    status: DataStatus
    source: str = Field(min_length=1)
    retrieved_at: datetime
    report_date: str = Field(min_length=1)
    latest_weekly_delta: int
    smoothed_4w_delta: int
    velocity_direction: str = Field(min_length=1)
    max_abs_weekly_delta: int
    series: list[CotVelocityPoint]
    derivation_note: str = Field(min_length=1)


class EnrichmentCell(ContractModel):
    period: str = Field(min_length=1)
    value: float
    normalized: float = Field(ge=-1, le=1)


class EnrichmentRow(ContractModel):
    series_id: str = Field(min_length=1)
    label: str = Field(min_length=1)
    unit: str = Field(min_length=1)
    cells: list[EnrichmentCell]


class MarketHeatmapResponse(ApiEnvelope):
    symbol: str = Field(min_length=1)
    window: str = Field(min_length=1)
    status: DataStatus
    retrieved_at: datetime
    momentum_rows: list[EnrichmentRow]
    volatility_rows: list[EnrichmentRow]
    derivation_note: str = Field(min_length=1)


# --- Technical Scanners (captured cross-sectional pages) -----------------------

class TechnicalScannerRow(ContractModel):
    """One printed momentum row plus its live overlay."""

    asset: str = Field(min_length=1)
    symbol: str | None = None
    volatility: str = Field(min_length=1)
    avg_move: str = Field(min_length=1)
    avg_move_pct: float | None = None
    sma: dict[str, str]
    fills: dict[str, str] = Field(default_factory=dict)
    live: dict[str, Any] | None = None
    cells: dict[str, str] = Field(default_factory=dict)
    reference_status: Literal["match", "differs", "missing"]


class TechnicalMomentumParity(ContractModel):
    rows: int = Field(ge=0)
    compared: int = Field(ge=0)
    missing: int = Field(ge=0)
    avg_move: dict[str, int]
    sma: dict[str, dict[str, int]]
    cells_compared: int = Field(ge=0)
    cells_matched: int = Field(ge=0)


class TechnicalMomentumResponse(ApiEnvelope):
    title: str = Field(min_length=1)
    header: str = ""
    source: str = Field(min_length=1)
    captured_at: str = Field(min_length=1)
    printed_headers: list[str]
    header_note: str = ""
    columns: list[str]
    state_colors: dict[str, str] = Field(default_factory=dict)
    rows: list[TechnicalScannerRow]
    parity: TechnicalMomentumParity
    methodology_note: str = Field(min_length=1)
    limitations: list[str]


class TechnicalVolatilityBar(ContractModel):
    index: int = Field(ge=0)
    value: float
    label: str | None = None
    symbol: str | None = None
    live: dict[str, Any] | None = None
    delta: float | None = None
    status: Literal["match", "differs", "missing", "not-labelled"]


class TechnicalVolatilityParity(ContractModel):
    bars: int = Field(ge=0)
    labelled: int = Field(ge=0)
    unlabelled: int = Field(ge=0)
    compared: int = Field(ge=0)
    matched: int = Field(ge=0)
    missing: int = Field(ge=0)
    rank_correlation: float | None = None


class TechnicalVolatilityResponse(ApiEnvelope):
    title: str = Field(min_length=1)
    header: str = ""
    source: str = Field(min_length=1)
    captured_at: str = Field(min_length=1)
    series_label: str = Field(min_length=1)
    axis: dict[str, Any]
    thresholds: dict[str, Any]
    bars: list[TechnicalVolatilityBar]
    parity: TechnicalVolatilityParity
    distribution: dict[str, int | float]
    methodology_note: str = Field(min_length=1)
    limitations: list[str]


class RealYieldPoint(ContractModel):
    period: str = Field(min_length=1)
    nominal: float
    breakeven: float
    real_yield: float


class RealYieldResponse(ApiEnvelope):
    series_id: str = Field(min_length=1)
    label: str = Field(min_length=1)
    unit: str = Field(min_length=1)
    status: DataStatus
    retrieved_at: datetime
    derived_from: list[str]
    points: list[RealYieldPoint]
    method_note: str = Field(min_length=1)


class CarryRow(ContractModel):
    symbol: str = Field(min_length=1)
    name: str = Field(min_length=1)
    policy_rate_pct: float
    us_rate_pct: float
    carry_pct: float
    direction: str = Field(min_length=1)
    vol_note: str | None = None
    vol_20d_pct: float | None = None
    vol_source: str | None = None
    carry_per_vol: float | None = None
    status: DataStatus
    score_context: float | None = Field(default=None, ge=-10, le=10)


class CarryScannerResponse(ApiEnvelope):
    status: DataStatus
    retrieved_at: datetime
    rows: list[CarryRow]
    method_note: str = Field(min_length=1)
    vol_realized_live: int = 0


class VolatilityRegimeRow(ContractModel):
    symbol: str = Field(min_length=1)
    name: str | None = None
    asset_class: str | None = None
    vol_20d_pct: float
    vol_60d_pct: float | None = None
    vol_source: str = Field(min_length=1)
    vol_ratio_20_60: float | None = None
    regime: str = Field(min_length=1)


class VolatilityRegimeResponse(ApiEnvelope):
    status: DataStatus
    retrieved_at: datetime
    rows: list[VolatilityRegimeRow]
    total: int = Field(ge=0)
    live_rows: int = Field(ge=0)
    method_note: str = Field(min_length=1)


class CorrelationPair(ContractModel):
    related_symbol: str = Field(min_length=1)
    name: str = Field(min_length=1)
    sample_size: int = Field(ge=0)
    correlation: float | None = Field(default=None, ge=-1, le=1)
    source: str = Field(min_length=1)
    missing_reason: str | None = None


class CorrelationsResponse(ApiEnvelope):
    symbol: str = Field(min_length=1)
    window: str = Field(min_length=1)
    status: DataStatus
    retrieved_at: datetime
    sample_start: str = Field(min_length=1)
    sample_end: str = Field(min_length=1)
    pairs: list[CorrelationPair]
    method_note: str = Field(min_length=1)


class SentimentThresholds(ContractModel):
    high_put_volume: float = Field(default=0.65, gt=0)
    high_call_volume: float = Field(default=0.39, gt=0)


class PutCallRatioPoint(ContractModel):
    date: str = Field(min_length=1)
    # Volumes are null for the reference-calibrated sessions: the reference page
    # publishes its 5-day average, not the daily volumes, and a missing volume is
    # never invented. Sessions collected live carry the measured pair.
    put_volume: int | None = Field(default=None, ge=0)
    call_volume: int | None = Field(default=None, gt=0)
    pcr_raw: float | None = Field(default=None, ge=0)
    # Null until the 5-session window fills: a partial window is never averaged.
    pcr_5d_ma: float | None = Field(default=None, ge=0)
    sentiment_zone: Literal["bearish", "bullish", "neutral"] | None = None


class PutCallRatioResponse(ApiEnvelope):
    symbol: str = Field(min_length=1)
    underlying_symbol: str = Field(min_length=1)
    underlying_type: str = Field(min_length=1)
    status: DataStatus
    retrieved_at: datetime
    thresholds: SentimentThresholds
    series: list[PutCallRatioPoint]
    current_sentiment: Literal["bearish", "bullish", "neutral", "insufficient_data"]
    latest_pcr_5d_ma: float | None = Field(default=None, ge=0)
    # The reference console's own label for the instrument ("GOLD" for XAUUSD).
    console_symbol: str | None = None
    reference_window: list[str] | None = None
    # Where the two threshold lines come from: a captured calibration for this
    # symbol, or the reference's own levels used provisionally.
    thresholds_basis: str | None = None
    provider: dict[str, Any] | None = None
    warnings: list[str] = Field(default_factory=list)
    source: str = Field(min_length=1)
    method_note: str = Field(min_length=1)


class NetOptionsVolumePoint(ContractModel):
    """One session of the Net Options Volume page (call − put volume spread)."""

    date: str = Field(min_length=1)
    # (call − put) / (call + put): +1 all calls, −1 all puts.
    net_volume_spread: float = Field(ge=-1, le=1)
    zone: Literal["bearish", "bullish", "neutral"]
    put_volume: int | None = Field(default=None, ge=0)
    call_volume: int | None = Field(default=None, gt=0)


class NetOptionsVolumeResponse(ApiEnvelope):
    """Net Options Volume (Call-Put Volume Spread) page payload."""

    symbol: str = Field(min_length=1)
    console_symbol: str | None = None
    underlying_symbol: str = Field(min_length=1)
    underlying_type: str = Field(min_length=1)
    status: DataStatus
    retrieved_at: datetime
    series: list[NetOptionsVolumePoint]
    latest: NetOptionsVolumePoint
    latest_net_volume_spread: float = Field(ge=-1, le=1)
    live_sessions: int = Field(ge=0)
    note: str = Field(min_length=1)
    source: str = Field(min_length=1)
    method_note: str = Field(min_length=1)


class NetOptionsPositioning(ContractModel):
    underlying_symbol: str = Field(min_length=1)
    window: str = Field(min_length=1)
    put_volume: int = Field(ge=0)
    call_volume: int = Field(ge=0)
    put_share_pct: float | None = Field(default=None, ge=0, le=100)
    call_share_pct: float | None = Field(default=None, ge=0, le=100)
    net_pcr: float | None = Field(default=None, ge=0)
    pcr_5d_ma: float | None = Field(default=None, ge=0)
    sentiment_zone: Literal["bearish", "bullish", "neutral"] | None = None
    thresholds: SentimentThresholds
    latest_date: str = Field(min_length=1)
    derivation_note: str = Field(min_length=1)


class OptionsPositioningResponse(ApiEnvelope):
    symbol: str = Field(min_length=1)
    status: DataStatus
    retrieved_at: datetime
    source: str = Field(min_length=1)
    positioning: NetOptionsPositioning
    method_note: str = Field(min_length=1)


class WallStrike(ContractModel):
    """One strike of the proxy's chain, calls and puts kept apart."""

    strike: float = Field(gt=0)
    call_oi: int = Field(ge=0)
    put_oi: int = Field(ge=0)
    call_volume: int = Field(ge=0)
    put_volume: int = Field(ge=0)


class WallLevel(ContractModel):
    """A ranked strike on one side of spot (the wall is the first of them)."""

    strike: float = Field(gt=0)
    open_interest: int = Field(ge=0)
    volume: int = Field(ge=0)
    # Signed distance from spot, in percent (negative below, positive above).
    distance_pct: float | None = None


class CapturedWallLevel(ContractModel):
    """One wall of the reference capture (the export prints no volume column)."""

    strike: float = Field(gt=0)
    open_interest: int = Field(ge=0)


class CapturedWallCurveRow(ContractModel):
    """One strike of the capture's open-interest curve (accessibility table)."""

    strike: float = Field(gt=0)
    call_oi: int = Field(ge=0)
    put_oi: int = Field(ge=0)
    # The export's two "Current Price" columns, verbatim: the drawn price
    # line's values, 0 across the curve except where the capture draws its jump.
    current_price: tuple[int, int] = (0, 0)


class CapturedWallsBook(ContractModel):
    """The frozen Put & Call Walls page served beside the live chain (D-09).

    Evidence, never a calibration: the live book stays the chain's own.
    """

    source_page: str = Field(min_length=1)
    snapshot: str = Field(min_length=1)
    symbol: str = Field(min_length=1)
    call_walls: list[CapturedWallLevel]
    put_walls: list[CapturedWallLevel]
    curve: list[CapturedWallCurveRow]
    note: str = Field(min_length=1)


class PutCallWallsResponse(ApiEnvelope):
    """Put & Call Walls page: per-strike open interest around spot."""

    symbol: str = Field(min_length=1)
    console_symbol: str | None = None
    underlying_symbol: str = Field(min_length=1)
    underlying_type: str = Field(min_length=1)
    status: DataStatus
    retrieved_at: datetime
    # Populated whenever the book is empty, so the page can say why.
    status_note: str | None = None
    spot: float | None = Field(default=None, gt=0)
    spot_source: str | None = None
    window_pct: float = Field(gt=0)
    expirations: int = Field(ge=0)
    strikes: list[WallStrike]
    put_wall: WallLevel | None = None
    call_wall: WallLevel | None = None
    put_levels: list[WallLevel]
    call_levels: list[WallLevel]
    total_put_oi: int = Field(ge=0)
    total_call_oi: int = Field(ge=0)
    put_call_oi_ratio: float | None = Field(default=None, ge=0)
    # The frozen reference capture (SPY, 21/10), when the symbol has one. It
    # rides beside the live book and never fills it (D-09).
    capture: CapturedWallsBook | None = None
    source: str = Field(min_length=1)
    method_note: str = Field(min_length=1)
    warnings: list[str] = Field(default_factory=list)


class OptionsCoverageResponse(ApiEnvelope):
    covered_symbols: list[str]
    status: DataStatus
    note: str = Field(min_length=1)


class ScorecardMacroRow(ContractModel):
    label: str = Field(min_length=1)
    series_id: str | None = None
    group: str = Field(min_length=1)
    # "numbers" (default) or "statement": the reference prints the 2yr-yield row
    # as a sentence ("The 2yr yield is rising (hawkish)") where the value columns
    # sit, and its numeric fields stay on the row only as provenance.
    display: Literal["numbers", "statement"] = "numbers"
    statement: str | None = None
    statement_direction: Literal["rising", "falling", "flat"] | None = None
    date: str | None = None
    # Period as the series reports it (Aug 2026 / Q2 2026 / Sep 05) plus how old
    # the observation is, so a monthly FRED stamp is never shown as "Sep 01"
    # like a current reading.
    period_label: str | None = None
    period: str | None = None
    frequency: str | None = None
    age_days: int | None = Field(default=None, ge=0)
    is_stale: bool = False
    unit: str = ""
    actual: float | None = None
    forecast: float | None = None
    previous: float | None = None
    # Surprise is strictly actual − forecast (null without a consensus source).
    surprise: float | None = None
    # What the Bullish/Bearish mark is actually computed from.
    change_vs_previous: float | None = None
    mark_basis: float | None = None
    sentiment: Literal["Bullish", "Bearish", "Neutral"] | None = None
    # The reference's own mark for this row on this asset: the surprise's
    # direction seen *for the asset* (±1), and the direction that was applied
    # (+1 direct, −1 inverse). None = the row does not vote (no consensus, or a
    # market-observed row with no release behind it).
    reference_mark: int | None = Field(default=None, ge=-1, le=1)
    mark_direction: int | None = Field(default=None, ge=-1, le=1)
    asset_macro_basis: str | None = None
    date_color: str = Field(min_length=1)
    status: DataStatus
    source: str = Field(min_length=1)
    # Release-calendar block: consensus (and actual, once published) for the
    # event this row maps to, already converted to the row's unit.
    consensus: dict[str, Any] | None = None
    # Why Forecast / Surprise are empty, in words.
    forecast_note: str | None = None
    surprise_reason: str | None = None
    # "same_release" when Forecast and Actual describe one event, "next_release"
    # when the consensus belongs to an event that has not been published yet.
    forecast_basis: Literal["same_release", "next_release"] | None = None
    mark_basis_kind: Literal["surprise", "change_vs_previous"] | None = None
    # The reference's trailing "*": "new data is expected in the next few days".
    # True when the release store carries a scheduled occurrence of this row's
    # indicator within the next week (GOLD's Retail Sales MoM, due 2026-09-16).
    pending: bool = False
    next_release: str | None = None
    # Forex-Scorecard cards / Top-Setups matrix rule (base-minus-quote
    # differential, dollar-leg fallback) carried beside the standalone vote:
    # those two pages' own prints show the differential, the Asset Scorecard's
    # shows the base region's standalone release.
    fx_card_mark: int | None = Field(default=None, ge=-2, le=2)
    fx_card_sentiment: Literal["Bullish", "Bearish", "Neutral"] | None = None
    # The same row's cell in the asset's Top Setups row (the mark the Top
    # Setups table, the Forex Scorecard and the Asset Scorecard chip print).
    edgefinder_mark: int | None = Field(default=None, ge=-2, le=2)
    edgefinder_sentiment: Literal["Bullish", "Bearish", "Neutral"] | None = None
    # True on a FX pair's empty row (US-only label or no current base-region
    # release): the table prints 0 · 0 · 0 · 0 with a Neutral chip, no vote.
    standalone_empty: bool = False
    # The economy and series the printed release belongs to (EU · "EU CPI YoY",
    # US · "FRED (CPIAUCSL)"), and every leg behind the Top Setups cell — the
    # quote leg of a pair included — so the value beside the chip is the
    # release the chip was computed from.
    region: str | None = None
    series: str | None = None
    legs: list[dict[str, Any]] | None = None


class MacroGroupVerdict(ContractModel):
    """Section chip of one macro group (Economic growth / Inflation / Jobs)."""

    group: str = Field(min_length=1)
    label: str = Field(min_length=1)
    mark_sum: int
    decisive_rows: int = Field(ge=0)
    # Mean mark of the rows that voted — carried next to the sum so the chip can
    # be audited either way.
    average: float = 0.0
    verdict: str = Field(min_length=1)
    method: str = Field(min_length=1)


class MacroScope(ContractModel):
    base_currency: str = Field(min_length=3, max_length=3)
    quote_currency: str | None = Field(default=None, min_length=3, max_length=3)
    legs: list[dict[str, str]] = Field(default_factory=list)
    unsupported_currencies: list[str] = Field(default_factory=list)
    status: Literal["available", "partial", "missing"]
    note: str = Field(min_length=1)
    contexts: dict[str, dict[str, Any]] = Field(default_factory=dict)


class MacroGroups(ContractModel):
    status: DataStatus
    rows: list[ScorecardMacroRow]
    # One verdict per group, computed from the same per-asset marks the rows
    # carry — the reference's own group formula is not documented, so the method
    # travels with the number instead of being implied.
    groups: list[MacroGroupVerdict] = Field(default_factory=list)
    # Why the marks point the way they do for this asset (dollar / safe_haven /
    # industrial_commodity / risk_asset / no_documented_rule).
    direction_basis: str | None = None
    macro_scope: MacroScope | None = None


class ReleaseRecord(ContractModel):
    """One stored macro release (actual/forecast/previous of a single event)."""

    occurrence_id: int | None = None
    event_id: int | None = None
    occurrence_time: str = Field(min_length=1)
    date: str = Field(min_length=1)
    reference_period: str | None = None
    actual: float | None = None
    forecast: float | None = None
    previous: float | None = None
    unit: str = ""
    preliminary: bool = False
    actual_to_forecast: str | None = None
    revised_to_previous: str | None = None
    status: Literal["live", "fixture"]


class ReleaseStoreResponse(ApiEnvelope):
    """Audit view of the durable release store (per-indicator coverage)."""

    indicators: list[dict[str, Any]]
    generated_note: str = Field(min_length=1)


class ReleaseStoreIndicatorResponse(ApiEnvelope):
    """Full release history for one indicator (audit + charting inputs)."""

    key: str = Field(min_length=1)
    event_id: int | None = None
    source: str = Field(min_length=1)
    updated_at: str | None = None
    count: int = Field(ge=0)
    releases: list[ReleaseRecord]


class ReleaseUpdateResponse(ApiEnvelope):
    """Outcome of a miner refresh cycle (paced capture + merge)."""

    requested: int = Field(ge=0)
    ok: int = Field(ge=0)
    failed: int = Field(ge=0)
    events: list[dict[str, Any]]
    status: str | None = None
    job_id: str | None = None


class Verdict(ContractModel):
    verdict: str = Field(min_length=1)
    verdict_index: int | None = Field(default=None, ge=0, le=4)


class ScoreSplit(ContractModel):
    neutral: int = Field(ge=0)
    bullish: int = Field(ge=0)
    bearish: int = Field(ge=0)
    total: float | None = None
    # Reference widget component numbers (Technical / Sentiment / Macroeconomc),
    # sums of the ±1 marks of the readings the page itself displays.
    technical: float | None = None
    sentiment: float | None = None
    eco: float | None = None
    # Same number as `eco`, under the reference widget's own name.
    macro: float | None = None
    # Per-reading votes behind the three sums, so any section number can be
    # audited down to the reading that produced it.
    marks: dict[str, Any] | None = None
    # Reference legs that could not cast a mark (a 4H trend with no 4H bars, a
    # macro section with no consensus yet) — named, never silently zeroed.
    missing_legs: list[str] = Field(default_factory=list)
    reference_scale: tuple[int, int] = (-12, 12)
    composite_score: float | None = None
    model_version: str = Field(min_length=1)
    completeness: float = Field(ge=0, le=1)
    verdict: Verdict
    # Which inputs were live and which were missing, so coverage is auditable.
    coverage: dict[str, Any] | None = None
    inputs: dict[str, Any] | None = None
    # "top_setups_row" when the sections above are the asset's Top Setups row
    # (the same record every page prints); "pack_reference_marks" otherwise.
    score_source: str | None = None


class BuysSellRow(ContractModel):
    report_date: str = Field(min_length=1)
    net_noncommercial: float
    wow_delta: float | None = None


cotPackStatus = DataStatus


class CotPack(ContractModel):
    status: cotPackStatus
    mapping_confirmed: bool
    # Long%/Short% split the non-commercial book and sum to 100%.
    long_share_pct: float | None = Field(default=None, ge=0, le=100)
    short_share_pct: float | None = Field(default=None, ge=0, le=100)
    # Different denominator: the *two-sided* non-commercial book over the
    # *one-sided* open interest. Every contract has a long and a short side, so
    # this legitimately runs up to 200% (crypto books sit near 160–175%); the
    # long/short shares above are the ones that sum to 100%.
    open_interest_share_pct: float | None = Field(default=None, ge=0, le=200)
    net_noncommercial: float | None = None
    # The reference card's Change %: movement in the long share of the book, in
    # percentage points. The net-contract move is a different number and is named.
    change_pct: float | None = None
    change_pct_note: str | None = None
    net_change_pct: float | None = None
    previous_long_share_pct: float | None = None
    contract: str | None = None
    # Which symbol's CFTC report answered this card, and why it is not the
    # symbol itself (a cross has no contract of its own, so it reads the base
    # currency's report — see api/scorecard_service._cot_contract_symbol).
    contract_symbol: str | None = None
    basis: str | None = None
    # report_date = the Tuesday the data describes; published_at = the Friday CFTC
    # releases it, which is the date the reference card prints.
    report_date: str | None = None
    published_at: str | None = None
    buys_sells: list[BuysSellRow]
    source: str = Field(min_length=1)


class TechnicalSignal(ContractModel):
    """The "4H / Daily Chart Trend" widget: daily SMA(3) against SMA(14)."""

    signal: str | None = None
    # Direction only (−1 / 0 / +1): the reference grades a crossover, not a
    # magnitude. The distance between the averages travels as ``spread_pct``.
    normalized_value: float | None = Field(default=None, ge=-1, le=1)
    status: DataStatus
    source: str = Field(min_length=1)
    method: str | None = None
    # Set when the bars came from a named stand-in instrument rather than the
    # instrument itself (e.g. an index priced through its ETF).
    proxy: str | None = None
    sma_fast: float | None = None
    sma_slow: float | None = None
    spread_pct: float | None = None
    bars: int | None = Field(default=None, ge=0)
    as_of: str | None = None
    # The row's 4H leg, scored separately: the reference's technical section
    # counts the 4H chart trend *and* the daily one behind the single
    # "4H / Daily Chart Trend" row it prints.
    four_hour: "FourHourTrend | None" = None


class FourHourTrend(ContractModel):
    """The 4H leg of "4H / Daily Chart Trend": SMA(3) vs SMA(14) on 4H closes."""

    signal: str | None = None
    normalized_value: float | None = Field(default=None, ge=-1, le=1)
    status: DataStatus
    source: str = Field(min_length=1)
    bars: int | None = Field(default=None, ge=0)
    as_of: str | None = None
    spread_pct: float | None = None


class SeasonalitySignal(ContractModel):
    """Reference 'Trend reading / Seasonality' widget — second signal line."""

    trend_reading: str | None = None
    trend_normalized: float | None = Field(default=None, ge=-1, le=1)
    trend_source: str | None = None
    trend_status: DataStatus | None = None
    seasonality_month: int | None = Field(default=None, ge=1, le=12)
    seasonality_signal: str | None = None
    seasonality_avg_return_pct: float | None = None
    seasonality_years: int | None = Field(default=None, ge=0)
    seasonality_years_required: int | None = Field(default=None, ge=0)
    seasonality_normalized: float | None = Field(default=None, ge=-1, le=1)
    status: DataStatus
    seasonality_status: DataStatus | None = None
    source: str = Field(min_length=1)
    seasonality_source: str | None = None


class TotalScore(ContractModel):
    # None only when no section could be scored at all (every reading missing).
    total: float | None = None
    scale: tuple[int, int]
    verdict: str = Field(min_length=1)
    verdict_index: int | None = Field(default=None, ge=0, le=4)
    verdict_labels: list[str]
    model_version: str = Field(min_length=1)


class SymbolSelector(ContractModel):
    label: str = Field(min_length=1)
    count: int = Field(ge=0)
    symbols: list[str]


class SummaryVerdictRow(ContractModel):
    """One ordered row of the reference summary-verdict widget (−12…+12)."""

    label: str = Field(min_length=1)
    value: int | None = Field(default=None, ge=-12, le=12)
    normalized_value: float | None = Field(default=None, ge=-1, le=1)
    status: DataStatus
    source: str | None = None
    verdict: str | None = None


class CrowdSentiment(ContractModel):
    """Reference 'Crowd sentiment signal' block: retail Long/Short and bias."""

    status: DataStatus
    symbol: str | None = None
    # The Retail Sentiment page row this reading is (None for a pair the page
    # does not list): one book per instrument on every page.
    page_symbol: str | None = None
    long_pct: float | None = Field(default=None, ge=0, le=100)
    short_pct: float | None = Field(default=None, ge=0, le=100)
    bias: Literal["Bullish", "Bearish", "Neutral"] | None = None
    # The Contrarian Signal stripe colour of the same rule (red / blue / grey).
    signal: Literal["red", "blue", "grey"] | None = None
    source_signal: str | None = None
    source: str = Field(min_length=1)
    observed_at: str | None = None
    method_note: str | None = None


class CountrySelector(ContractModel):
    label: str = Field(min_length=1)
    value: str = Field(min_length=1)
    count: int = Field(ge=0)


class SummaryVerdict(ContractModel):
    rows: list[SummaryVerdictRow]
    scale: tuple[int, int]
    country_selector: CountrySelector


class DateWidget(ContractModel):
    label: str = Field(min_length=1)
    value: str = Field(min_length=1)
    data_last_updated: str = Field(min_length=1)
    status: DataStatus


class ReferenceFxDecomposition(ContractModel):
    """FX Scorecard-only decomposition of the six card marks.

    `cot_gauge` is the pair's Institutional-Activity gauge (net non-commercial
    share rule), `sentiment` the crowd-only vote the FX card prints, `total`
    their sum with the technical and three macro group marks. Null outside a
    currency pair.
    """

    cot_gauge: int | None = Field(default=None, ge=-2, le=2)
    sentiment: int | None = Field(default=None, ge=-2, le=2)
    total: int | None = None
    # The comparison cards' own (differential) section sums: the matrix-rule
    # marks per macro group that the Forex Scorecard cards print.
    sections: dict[str, int | None] | None = None


class ScorecardPackResponse(ApiEnvelope):
    symbol: str = Field(min_length=1)
    name: str = Field(min_length=1)
    asset_class: str = Field(min_length=1)
    display_symbols: list[str]
    quote: dict[str, Any]
    symbol_selector: SymbolSelector
    date_widget: DateWidget
    macro_groups: MacroGroups
    score_split: ScoreSplit
    # The six card marks of the reference arithmetic (Technicals, Institutional
    # activity, Economic growth, Inflation, Jobs market, Crowd sentiment
    # signal), plus the pair-only decomposition. Small integers, not the ±12
    # normalised scale `summary_verdict` carries.
    reference_sections: dict[str, int | None] | None = None
    reference_fx: ReferenceFxDecomposition | None = None
    # The asset's Top Setups row (score, the three section sums, the 18 cells
    # and the readings behind them): the single record the Asset Scorecard
    # sections, the Forex Scorecard cards and the score history all print.
    # Null outside the 54-row Top Setups universe.
    edgefinder: dict[str, Any] | None = None
    # 60 dated sessions of the stored EdgeFinder score (gaps kept) — the Asset
    # Scorecard's "Score history" bars.
    score_history: dict[str, Any] | None = None
    # The Forex Scorecard canvas (six cards, sub-rows, leaderboard, score
    # history, realized volatility, targets), derived from `edgefinder` only.
    fx_scorecard: dict[str, Any] | None = None
    cot: CotPack
    crowd_sentiment: CrowdSentiment
    technical_signal: TechnicalSignal
    sources: dict[str, Any] | None = None
    seasonality_signal: SeasonalitySignal
    summary_verdict: SummaryVerdict
    total_score: TotalScore
    status: DataStatus
    retrieved_at: datetime
    method_note: str = Field(min_length=1)


class TopSetupCell(ContractModel):
    """One factor cell of the Top Setups ranking (−2…+2, or null for no data)."""

    value: int | None = Field(default=None, ge=-2, le=2)
    tone: Literal["bull", "bear", "neutral", "missing"]
    note: str = Field(min_length=1)
    # The votes a composite cell is made of (COT: net-share and weekly-move).
    components: dict[str, int | None] | None = None
    # Macro cells: the release(s) the mark was read from — one leg for a single
    # economy, base + quote for a pair — with region and series, so two rows
    # sharing a label (EU CPI, US CPI) are never confused.
    evidence: list[dict[str, Any]] | None = None


class TopSetupColumn(ContractModel):
    key: str = Field(min_length=1)
    label: str = Field(min_length=1)
    group: str = Field(min_length=1)


class TopSetupGroup(ContractModel):
    label: str = Field(min_length=1)
    span: int = Field(ge=1)


class TopSetupRow(ContractModel):
    symbol: str = Field(min_length=1)
    # The name the reference table prints (GOLD, DOW, US-DOLLAR …); the
    # canonical ``symbol`` stays the API identity. See api/top_setup_universe.
    display_name: str | None = None
    # The Category filter's bucket (FX, Currency Index, Index, Commodity,
    # Rate, Crypto) — the reference's own grouping.
    category: str | None = None
    name: str = Field(min_length=1)
    asset_class: str = Field(min_length=1)
    # Other names the same instrument goes by (US30 → DOW, DJI, DJIA, …), so the
    # table's own search box finds a row typed the way a platform spells it.
    aliases: list[str] = Field(default_factory=list)
    bias: str | None = None
    # The compact page's Score, and the three sums it is made of: the reference
    # arithmetic is Score = Technical + Sentiment + ECO (prints/TOPSETUPS-compact*.png).
    score: int | None = None
    technical_score: int | None = None
    sentiment_score: int | None = None
    eco_score: int | None = None
    # The macro block split into the Compact page's three columns; the three
    # add up to eco_score. Null when the macro marks are unavailable.
    growth_score: int | None = None
    inflation_score: int | None = None
    jobs_score: int | None = None
    # The Macro Only page's verdict: the five bands applied to eco_score alone.
    macro_bias: str | None = None
    # Score change against the previous session (the reference's "1 Day
    # Change" table). Null when no prior session snapshot exists — an unknown
    # change is never printed as zero.
    day_change: int | None = None
    cells: dict[str, TopSetupCell]
    # The readings the marks were computed from (crowd book, COT books, trend
    # and seasonality inputs, currency legs). Absent on tables persisted by an
    # older worker.
    inputs: dict[str, Any] | None = None
    macro_scope: MacroScope | None = None
    status: DataStatus


class TopSetupsResponse(ApiEnvelope):
    groups: list[TopSetupGroup]
    columns: list[TopSetupColumn]
    rows: list[TopSetupRow]
    count: int = Field(ge=0)
    catalog_count: int = Field(ge=0)
    model_version: str
    scale: list[int]
    mark_note: str = Field(min_length=1)
    sources: dict[str, str]
    macro_scope_note: str = Field(min_length=1)
    status: DataStatus
    # E1 pagination/cache (optional for back-compat).
    total: int = Field(default=0, ge=0)
    offset: int = Field(default=0, ge=0)
    limit: int = Field(default=0, ge=0)
    partial: bool = False
    cached: bool = False
    missing: list[dict[str, str]] = Field(default_factory=list)
    computed_at: datetime | None = None
    stale: bool = False


# --- Reference COT board (Latest COT Report / Velocity / Trends / History) -----

class CotBoardColumn(ContractModel):
    """One reference column plus the colour rule its cells follow.

    ``tone`` is the reverse-engineered rule, named rather than described so the
    canvas can reproduce the reference shading exactly instead of guessing an
    intensity per cell.
    """

    key: str = Field(min_length=1)
    label: str = Field(min_length=1)
    align: str = Field(min_length=1)
    tone: str = Field(min_length=1)
    scale_max: str | float | None = None
    unit: str | None = None


class CotBoardRow(ContractModel):
    symbol: str = Field(min_length=1)
    cftc_code: str | None = None
    contract: str | None = None
    status: DataStatus
    missing_reason: str | None = None
    report_date: str | None = None
    published_date: str | None = None
    long_contracts: int | None = None
    short_contracts: int | None = None
    delta_long: int | None = None
    delta_short: int | None = None
    long_pct: float | None = None
    short_pct: float | None = None
    net_pct_change: float | None = None
    net_pct_change_of_net: float | None = None
    net_position: int | None = None
    open_interest: int | None = None
    delta_open_interest: int | None = None


class CotBoardResponse(ApiEnvelope):
    page: str = Field(min_length=1)
    status: DataStatus
    source: str = Field(min_length=1)
    # The reference page's own heading and method paragraph; the canvas prints
    # them instead of inventing a subtitle.
    title: str | None = None
    note: str | None = None
    # 100 % stacked Long/Short bars above the table, ordered by long share (not
    # by Net % Change like the table). No contract-count axis: each bar is the
    # full plot height, split by long_pct / short_pct.
    chart: dict[str, Any] | None = None
    report_date: str | None = None
    last_update: str | None = None
    next_update: dict[str, Any]
    columns: list[CotBoardColumn]
    rows: list[CotBoardRow]
    coverage: dict[str, Any]


class CotVelocityPanelValue(ContractModel):
    symbol: str = Field(min_length=1)
    value: float


class CotVelocityPanel(ContractModel):
    key: str = Field(min_length=1)
    label: str = Field(min_length=1)
    # One colour per panel (weekly #ef6261, monthly #bdbdbd, quarterly #669df6)
    # and the tick ladder the reference draws, so the canvas never invents axes.
    color: str | None = None
    unit: str | None = None
    ticks: list[float] = []
    values: list[CotVelocityPanelValue]


class CotVelocityBoardResponse(ApiEnvelope):
    page: str = Field(min_length=1)
    status: DataStatus
    source: str = Field(min_length=1)
    title: str | None = None
    report_date: str | None = None
    last_update: str | None = None
    next_update: dict[str, Any]
    panels: list[CotVelocityPanel]
    rows: list[dict[str, Any]]


class CotTrendsBoardPoint(ContractModel):
    date: str = Field(min_length=1)
    # The Trends x-axis is a publication axis: the reference puts Jul 31 (the
    # Friday the 28/07 report was released) at the left edge, not Jul 28.
    published_date: str | None = None
    long_pct: float | None = None
    net: int | None = None


class CotTrendsContract(ContractModel):
    symbol: str = Field(min_length=1)
    status: DataStatus
    # The reference's own series colour, fixed per contract.
    color: str | None = None
    points: list[CotTrendsBoardPoint]


class CotTrendsBoardResponse(ApiEnvelope):
    page: str = Field(min_length=1)
    status: DataStatus
    source: str = Field(min_length=1)
    title: str | None = None
    metric: str = Field(min_length=1)
    weeks: int | None = None
    report_date: str | None = None
    last_update: str | None = None
    next_update: dict[str, Any]
    available: list[str]
    selected: list[str]
    contracts: list[CotTrendsContract]


class CotHistoryPoint(ContractModel):
    date: str = Field(min_length=1)
    published_date: str | None = None
    long_contracts: int
    short_contracts: int
    delta_long: int | None = None
    delta_short: int | None = None
    long_pct: float | None = None
    short_pct: float | None = None
    net_change: float | None = None
    open_interest: int
    net_position: int


class CotContractHistoryResponse(ApiEnvelope):
    page: str = Field(min_length=1)
    status: DataStatus
    source: str = Field(min_length=1)
    title: str | None = None
    symbol: str = Field(min_length=1)
    available: list[str]
    weeks: int = Field(ge=0)
    # The reference's period filter (Apr 1 2025 → Dec 31 2026) and the combo
    # chart's own axes/colours.
    window: dict[str, Any] | None = None
    chart: dict[str, Any] | None = None
    report_date: str | None = None
    last_update: str | None = None
    next_update: dict[str, Any]
    points: list[CotHistoryPoint]


# ---------------------------------------------------------------------------
# Hedging Pressure study (COT hedgers vs speculators, file 055)
# ---------------------------------------------------------------------------


class HedgingPressureRow(ContractModel):
    symbol: str = Field(min_length=1)
    status: Literal["ok", "missing"]
    reason: str | None = None
    report_date: str | None = None
    published_date: str | None = None
    hp_speculators: float | None = Field(default=None, ge=0, le=1)
    hp_hedgers: float | None = Field(default=None, ge=0, le=1)
    spec_long: int | None = None
    spec_short: int | None = None
    hedger_long: int | None = None
    hedger_short: int | None = None
    open_interest: int | None = None
    spec_rank: float | None = None
    hedger_rank: float | None = None
    side: Literal["long", "short", "flat"]
    weight: float
    data_status: DataStatus


class HedgingPressureBook(ContractModel):
    asof: str = Field(min_length=1)
    longs: list[str]
    shorts: list[str]
    flat: list[str]
    weights: dict[str, float]
    gross: float = Field(ge=0)
    dollar_neutral: bool
    reason: str | None = None
    newest_public_report: str | None = None
    causal: bool


class HedgingPressureKillSwitch(ContractModel):
    triggered: bool
    reasons: list[str]
    max_report_age_days: int = Field(ge=1)
    max_drawdown: float = Field(gt=0)


class HedgingPressureLeg(ContractModel):
    symbol: str = Field(min_length=1)
    weight: float
    entry_date: str = Field(min_length=1)
    entry_price: float
    exit_date: str = Field(min_length=1)
    exit_price: float
    leg_return: float
    contribution: float


class HedgingPressureFormation(ContractModel):
    asof: str = Field(min_length=1)
    longs: list[str]
    shorts: list[str]
    gross: float
    gross_return: float
    costs: float
    net_return: float
    legs: list[HedgingPressureLeg]
    flat: bool
    data_status: DataStatus


class HedgingPressureEquityPoint(ContractModel):
    asof: str = Field(min_length=1)
    equity: float
    drawdown: float


class HedgingPressureBacktest(ContractModel):
    hold_days: int = Field(ge=1)
    formation_step_days: int = Field(ge=1)
    cost_bps: float = Field(ge=0)
    formations: int = Field(ge=0)
    traded_formations: int = Field(ge=0)
    flat_formations: int = Field(ge=0)
    mean_net_return_per_hold: float
    hit_rate: float | None = None
    return_volatility_per_hold: float | None = None
    sharpe_like: float | None = None
    max_drawdown: float
    kill_switch_triggered_at: str | None = None
    equity_curve: list[HedgingPressureEquityPoint]
    recent: list[HedgingPressureFormation]
    price_proxy_note: str = Field(min_length=1)


class HedgingPressureCheck(ContractModel):
    question: str = Field(min_length=1)
    answer: str = Field(min_length=1)
    passed: bool | None = None


class HedgingPressureResponse(ApiEnvelope):
    study: str = Field(min_length=1)
    mechanism: str = Field(min_length=1)
    horizon: str = Field(min_length=1)
    field_map: dict[str, Any]
    universe: list[str]
    status: DataStatus
    retrieved_at: datetime
    license_scope: str = Field(min_length=1)
    book: HedgingPressureBook
    rows: list[HedgingPressureRow]
    kill_switch: HedgingPressureKillSwitch
    backtest: HedgingPressureBacktest | None = None
    pre_live_checks: list[HedgingPressureCheck]
    disclaimer: str = Field(min_length=1)


class HedgingPressureHistoryPoint(ContractModel):
    report_date: str = Field(min_length=1)
    published_date: str | None = None
    hp_speculators: float | None = None
    hp_hedgers: float | None = None
    spec_long: int | None = None
    spec_short: int | None = None
    hedger_long: int | None = None
    hedger_short: int | None = None
    open_interest: int | None = None


class HedgingPressureHistoryResponse(ApiEnvelope):
    symbol: str = Field(min_length=1)
    cftc_code: str = Field(min_length=1)
    status: DataStatus
    retrieved_at: datetime
    field_map: dict[str, Any]
    weeks: int = Field(ge=0)
    points: list[HedgingPressureHistoryPoint]
    in_commodity_universe: bool


# --- Crowd Sentiment pages: retail book + AAII survey --------------------------


class CrowdRetailRow(ContractModel):
    """One instrument of the Retail Sentiment board."""

    symbol: str = Field(min_length=1)
    category: Literal["Major Currency Pairs", "Metals", "Indices", "Commodities"]
    long_pct: float = Field(ge=0, le=100)
    short_pct: float = Field(ge=0, le=100)
    # The reference's Contrarian Signal stripe, recovered from the snapshot.
    signal: Literal["red", "grey", "blue"]
    bias: Literal["Bullish", "Bearish", "Neutral"]
    source: str = Field(min_length=1)
    observed_at: str = Field(min_length=1)


class CrowdRetailCoverage(ContractModel):
    rows: int = Field(ge=0)
    live: int = Field(ge=0)
    reference: int = Field(ge=0)
    live_source: str = Field(min_length=1)
    reference_snapshot: str = Field(min_length=1)
    live_symbols: list[str]
    unavailable: list[dict[str, str]]


class CrowdRetailSentimentResponse(ApiEnvelope):
    """Retail Sentiment page: the 100 % stacked book per instrument."""

    status: Literal["live", "reference"]
    title: str = Field(min_length=1)
    filter: str = Field(min_length=1)
    rows: list[CrowdRetailRow]
    signal_thresholds: dict[str, float]
    coverage: CrowdRetailCoverage
    warnings: list[str]
    note: str = Field(min_length=1)
    note_stamp: str = Field(min_length=1)
    geometry: dict[str, Any]
    source_note: str = Field(min_length=1)


class CrowdRetailHistoryPoint(ContractModel):
    date: str = Field(min_length=1)
    long_pct: float = Field(ge=0, le=100)
    short_pct: float = Field(ge=0, le=100)
    net_pct: float = Field(ge=-100, le=100)
    price: float | None = None
    price_source: str | None = None
    source: str | None = None


class CrowdRetailHistoryResponse(ApiEnvelope):
    """Retail Sent. History page: one session per point, with the price line."""

    status: Literal["live", "reference"]
    title: str = Field(min_length=1)
    symbol: str = Field(min_length=1)
    points: list[CrowdRetailHistoryPoint]
    sessions: int = Field(ge=0)
    seeded_from: str | None = None
    coverage: dict[str, int]
    symbols: list[str]
    geometry: dict[str, Any]
    legend: list[str]
    lower_legend: list[str]
    source_note: str = Field(min_length=1)


class CrowdAaiiWeek(ContractModel):
    week_start: str = Field(min_length=1)
    reported: str = Field(min_length=1)
    week: str | None = None
    bullish: float = Field(ge=0, le=100)
    neutral: float = Field(ge=0, le=100)
    bearish: float = Field(ge=0, le=100)
    spread: float | None = None


class CrowdAaiiCurrent(ContractModel):
    week_ending: str | None = None
    week_start: str | None = None
    bullish: float = Field(ge=0, le=100)
    neutral: float = Field(ge=0, le=100)
    bearish: float = Field(ge=0, le=100)
    spread: float | None = None
    averages: dict[str, float] | None = None


class CrowdAaiiResponse(ApiEnvelope):
    """AAII Sentiment page: the weekly survey shares."""

    status: DataStatus
    title: str = Field(min_length=1)
    description: str = Field(min_length=1)
    weeks: list[CrowdAaiiWeek]
    current: CrowdAaiiCurrent | None = None
    averages: dict[str, float]
    source: str = Field(min_length=1)
    origin: str | None = None
    retrieved_at: datetime | None = None
    method_note: str = Field(min_length=1)
    geometry: dict[str, Any]
    colour_legend: list[dict[str, str]]


# --- Macro Scanners (Eco Strength / Eco Surprise / Stock / Real Yield / Carry) --

class MacroFundamentalRow(ContractModel):
    currency: str = Field(min_length=1)
    indicator: str = Field(min_length=1)
    key: str = Field(min_length=1)
    actual: float
    score: int = Field(ge=0, le=25)


class MacroScoreRow(ContractModel):
    currency: str = Field(min_length=1)
    bias: str = Field(min_length=1)
    total: int = Field(ge=0, le=100)
    delta: int | None = None
    levels: dict[str, float | None]
    level_dates: dict[str, str | None]
    scores: dict[str, int]
    real_yield: float
    reference_total: int | None = Field(default=None, ge=0, le=100)
    reference_bias: str | None = None
    reference_levels: dict[str, float | None] | None = None
    reference_delta: int | None = None
    level_divergences: list[dict[str, Any]] | None = None


class MacroHistory(ContractModel):
    dates: list[str]
    series: dict[str, list[float | None]]


class EcoStrengthResponse(ApiEnvelope):
    status: DataStatus
    retrieved_at: datetime
    snapshot: str = Field(min_length=1)
    title: str = Field(min_length=1)
    description: str = Field(min_length=1)
    rows: list[MacroScoreRow]
    fundamental: list[MacroFundamentalRow]
    fundamental_total_rows: int = Field(ge=0)
    history: MacroHistory
    coverage: dict[str, Any]
    reconciliation: dict[str, Any]
    long_term_reference: list[dict[str, Any]]
    long_term_note: str = Field(min_length=1)
    method_note: str = Field(min_length=1)
    source: str = Field(min_length=1)


class MacroSurpriseGauge(ContractModel):
    label: str = Field(min_length=1)
    value: float = Field(ge=0, le=100)
    printed: float | None = None
    source: str = Field(min_length=1)
    beats: int | None = Field(default=None, ge=0)
    releases: int | None = Field(default=None, ge=0)


class MacroSurpriseAverage(ContractModel):
    label: str = Field(min_length=1)
    value: float | None = Field(default=None, ge=0, le=100)
    printed: float | None = None
    source: str = Field(min_length=1)


class EcoSurpriseResponse(ApiEnvelope):
    status: DataStatus
    retrieved_at: datetime
    snapshot: str = Field(min_length=1)
    title: str = Field(min_length=1)
    description: str = Field(min_length=1)
    window_days: int = Field(ge=1)
    gauges: list[MacroSurpriseGauge]
    average: MacroSurpriseAverage
    ranking: list[MacroSurpriseGauge]
    history: MacroHistory
    coverage: dict[str, Any]
    global_note: str = Field(min_length=1)
    method_note: str = Field(min_length=1)
    source: str = Field(min_length=1)


class StockSurpriseGauge(ContractModel):
    symbol: str = Field(min_length=1)
    currency: str = Field(min_length=1)
    market: str = Field(min_length=1)
    value: float = Field(ge=0, le=100)
    printed: float | None = None
    source: str = Field(min_length=1)


class StockSurpriseResponse(ApiEnvelope):
    status: DataStatus
    retrieved_at: datetime
    snapshot: str = Field(min_length=1)
    title: str = Field(min_length=1)
    source_label: str = Field(min_length=1)
    gauges: list[StockSurpriseGauge]
    average: dict[str, Any]
    about: str = Field(min_length=1)
    average_note: str = Field(min_length=1)
    method_note: str = Field(min_length=1)
    source: str = Field(min_length=1)


class MacroRealYieldPoint(ContractModel):
    period: str = Field(min_length=1)
    label: str = Field(min_length=1)
    interest_rate: float | None = None
    cpi_yoy: float | None = None
    cpi_carried_forward: bool = False
    real_yield: float | None = None


class MacroRealYieldResponse(ApiEnvelope):
    status: DataStatus
    retrieved_at: datetime
    snapshot: str = Field(min_length=1)
    title: str = Field(min_length=1)
    points: list[MacroRealYieldPoint]
    complete_months: int = Field(ge=0)
    latest: MacroRealYieldPoint | None = None
    legend: list[str]
    method_note: str = Field(min_length=1)
    source: str = Field(min_length=1)


class MacroCarryRow(ContractModel):
    symbol: str = Field(min_length=1)
    base: str = Field(min_length=1)
    quote: str = Field(min_length=1)
    base_rate: float
    quote_rate: float
    divergence: float = Field(ge=0)
    direction: str = Field(min_length=1)
    rate_source: str = Field(min_length=1)


class MacroPolicyRate(ContractModel):
    currency: str = Field(min_length=1)
    rate: float
    source: str = Field(min_length=1)


class CarryTradeResponse(ApiEnvelope):
    status: DataStatus
    retrieved_at: datetime
    snapshot: str = Field(min_length=1)
    title: str = Field(min_length=1)
    rows: list[MacroCarryRow]
    missing_pairs: list[str]
    rates: list[MacroPolicyRate]
    explained: str = Field(min_length=1)
    broker_note: str = Field(min_length=1)
    method_note: str = Field(min_length=1)
    source: str = Field(min_length=1)


# --- Others (pages/others: heatmap, calendar, updates log, geo risk, AI news) ---


class OthersMarketCard(ContractModel):
    cell: int = Field(ge=0)
    grid: int = Field(ge=0)
    asset: str = Field(min_length=1)
    price: str = Field(min_length=1)
    price_value: float | None
    change: str = Field(min_length=1)
    change_value: float | None
    change_pct: str = Field(min_length=1)
    change_pct_value: float | None
    fill: str | None = None
    live: dict[str, Any] | None = None
    delta_pct: float | None = None
    reference_status: Literal["match", "differs", "missing"]
    live_tint: str | None = None


class OthersMarketParity(ContractModel):
    cards: int = Field(ge=0)
    compared: int = Field(ge=0)
    matched: int = Field(ge=0)
    missing: int = Field(ge=0)
    proxy: int = Field(ge=0)
    median_abs_delta_pct: float | None
    max_abs_delta_pct: float | None
    printed_max: float
    printed_min: float
    printed_up: int = Field(ge=0)
    printed_down: int = Field(ge=0)
    printed_flat: int = Field(ge=0)


class OthersMarketHeatmapResponse(ApiEnvelope):
    title: str = Field(min_length=1)
    header: str = ""
    section: str = Field(min_length=1)
    source: str = Field(min_length=1)
    captured_at: str = Field(min_length=1)
    status: DataStatus
    cards_total: int = Field(ge=0)
    grids: dict[str, Any]
    cards: list[OthersMarketCard]
    axis: dict[str, Any]
    sort: dict[str, str]
    filters: list[str]
    fills: list[str]
    fill_note: str = Field(min_length=1)
    alias_pairs: list[list[str]]
    alias_note: str = Field(min_length=1)
    parity: OthersMarketParity
    methodology_note: str = Field(min_length=1)
    limitations: list[str]


class OthersCalendarEvent(ContractModel):
    time: str | None = None
    currency: str | None = None
    event: str = Field(min_length=1)
    actual: str | None = None
    actual_tone: Literal["positive", "negative"] | None = None
    expected: str | None = None
    previous: str | None = None
    store_key: str | None = None
    store: dict[str, Any] | None = None
    cells: dict[str, bool | None]
    store_status: Literal["match", "differs", "scheduled", "store-pending", "not-in-store"]


class OthersCalendarDay(ContractModel):
    index: int = Field(ge=0)
    day: str = Field(min_length=1)
    date: str = Field(min_length=1)
    fill: str | None = None
    border: dict[str, Any]
    events: list[OthersCalendarEvent]


class OthersCalendarParity(ContractModel):
    days: int = Field(ge=0)
    events: int = Field(ge=0)
    mapped: int = Field(ge=0)
    match: int = Field(ge=0)
    differs: int = Field(ge=0)
    scheduled: int = Field(ge=0)
    store_pending: int = Field(ge=0)
    not_in_store: int = Field(ge=0)
    tone_positive: int = Field(ge=0)
    tone_negative: int = Field(ge=0)


class OthersCalendarResponse(ApiEnvelope):
    title: str = Field(min_length=1)
    header: str = ""
    section: str = Field(min_length=1)
    source: str = Field(min_length=1)
    captured_at: str = Field(min_length=1)
    status: DataStatus
    weekday_headers: list[str]
    date_range: str | None = None
    days_total: int = Field(ge=0)
    events_total: int = Field(ge=0)
    today: str | None = None
    day_note: str = Field(min_length=1)
    days: list[OthersCalendarDay]
    parity: OthersCalendarParity
    methodology_note: str = Field(min_length=1)
    limitations: list[str]


class OthersUpdateMetric(ContractModel):
    metric: str = Field(min_length=1)
    last_update: str = Field(min_length=1)
    frequency: str = Field(min_length=1)
    since: str = Field(min_length=1)
    until: str = Field(min_length=1)
    live: dict[str, Any] | None = None
    age_days: int | None = None
    status: Literal["ahead", "same-day", "behind", "stale", "missing"]


class OthersUpdateQuote(ContractModel):
    asset: str = Field(min_length=1)
    latest_quote: str = Field(min_length=1)
    price: str = Field(min_length=1)
    price_value: float | None
    live: dict[str, Any] | None = None


class OthersUpdatesParity(ContractModel):
    metrics: int = Field(ge=0)
    with_live_source: int = Field(ge=0)
    same_day: int = Field(ge=0)
    behind: int = Field(ge=0)
    stale: int = Field(ge=0)
    missing: int = Field(ge=0)
    quotes_shown: int = Field(ge=0)
    quotes_total: int = Field(ge=0)


class OthersUpdatesLogResponse(ApiEnvelope):
    title: str = Field(min_length=1)
    header: str = ""
    section: str = Field(min_length=1)
    source: str = Field(min_length=1)
    captured_at: str = Field(min_length=1)
    status: DataStatus
    log_columns: list[str]
    quote_columns: list[str]
    metrics: list[OthersUpdateMetric]
    quotes: list[OthersUpdateQuote]
    quotes_total: int = Field(ge=0)
    quotes_shown: int = Field(ge=0)
    provider_error_row: str | None = None
    provider_error_text: str | None = None
    note: str = Field(min_length=1)
    parity: OthersUpdatesParity
    methodology_note: str = Field(min_length=1)
    limitations: list[str]


class OthersGeoPoint(ContractModel):
    index: int = Field(ge=0)
    x: float
    y: float
    value: float


class OthersGeoDistribution(ContractModel):
    points: int = Field(ge=0)
    min: float
    max: float
    mean: float
    above_high_threshold: int = Field(ge=0)
    below_low_threshold: int = Field(ge=0)


class OthersGeoResponse(ApiEnvelope):
    title: str = Field(min_length=1)
    header: str = ""
    section: str = Field(min_length=1)
    source: str = Field(min_length=1)
    captured_at: str = Field(min_length=1)
    status: DataStatus
    series_label: str = Field(min_length=1)
    axis: dict[str, Any]
    thresholds: dict[str, int]
    date_range: str | None = None
    points_total: int = Field(ge=0)
    points: list[OthersGeoPoint]
    axis_labels: list[dict[str, Any]]
    label_note: str = Field(min_length=1)
    distribution: OthersGeoDistribution
    live: dict[str, Any] | None = None
    ai: dict[str, Any]
    methodology_note: str = Field(min_length=1)
    limitations: list[str]


class OthersAiNewsResponse(ApiEnvelope):
    title: str = Field(min_length=1)
    header: str = ""
    section: str = Field(min_length=1)
    source: str = Field(min_length=1)
    captured_at: str = Field(min_length=1)
    status: DataStatus
    summary_caption: str = Field(min_length=1)
    selected_asset: str = Field(min_length=1)
    selected_asset_count: int = Field(ge=0)
    data_last_updated: str | None = None
    asset_columns: list[str]
    news_columns: list[str]
    asset_headers_printed: list[str]
    news_headers_printed: list[str]
    asset_rows: list[dict[str, Any]]
    news_rows: list[dict[str, Any]]
    pagination: dict[str, int]
    generator_note: str = Field(min_length=1)
    ai: dict[str, Any]
    parity: dict[str, Any]
    methodology_note: str = Field(min_length=1)
    limitations: list[str]


class OthersAiRunResponse(ApiEnvelope):
    status: Literal["ai_generated"]
    provider: str = Field(min_length=1)
    model: str = Field(min_length=1)
    generated_at: datetime
    summary: str | None = None
    items: list[dict[str, Any]] | None = None
    requested: int | None = None
    score: int | None = None
    band: str | None = None
    rationale: str | None = None
    factors: list[str] | None = None
