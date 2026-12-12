"""Immutable, versioned contracts shared by offline research components.

This module deliberately has no dependency on trading configuration or storage.
Economic/strategy behavior belongs to later, separately approved components.
"""
from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, fields, field, is_dataclass
import hashlib
import json
from functools import lru_cache
from pathlib import Path
from types import MappingProxyType, UnionType
from typing import Any, Literal, Protocol, TypeAlias, Union, get_args, get_origin, get_type_hints

JSONValue: TypeAlias = Union[None, bool, int, float, str, list['JSONValue'], dict[str, 'JSONValue']]
Config: TypeAlias = Mapping[str, JSONValue]
UTCSecond: TypeAlias = int
Timeframe: TypeAlias = Literal['M5', 'M15', 'H1', 'H4']
ICTClockMode: TypeAlias = Literal['native_input_parity', 'historical_verified']
CostMode: TypeAlias = Literal['net_scenarios', 'gross_only']
TIMEFRAME_SECONDS = MappingProxyType({'M5': 300, 'M15': 900, 'H1': 3600, 'H4': 14400})


class ResearchError(Exception):
    def __init__(self, code: str, message: str = '', details: Config | None = None):
        self.code = code
        self.message = message
        self.details = immutable(details or {})
        super().__init__(f'{code}: {message}')


def immutable(value):
    if isinstance(value, Mapping):
        return MappingProxyType({k: immutable(v) for k, v in value.items()})
    if isinstance(value, (list, tuple)):
        return tuple(immutable(v) for v in value)
    return value


def to_jsonable(value):
    if is_dataclass(value):
        return {f.name: to_jsonable(getattr(value, f.name)) for f in fields(value)}
    if isinstance(value, Mapping):
        if any(not isinstance(k, str) for k in value):
            raise ResearchError('invalid_json', 'JSON keys must be strings')
        return {k: to_jsonable(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [to_jsonable(v) for v in value]
    if isinstance(value, Path):
        return str(value)
    return value


def canonical_json(value: JSONValue) -> str:
    try:
        return json.dumps(to_jsonable(value), ensure_ascii=False, sort_keys=True,
                          separators=(',', ':'), allow_nan=False)
    except (TypeError, ValueError) as exc:
        raise ResearchError('invalid_json', str(exc)) from exc


def fingerprint(value: JSONValue) -> str:
    return hashlib.sha256(canonical_json(value).encode('utf-8')).hexdigest()


def _decode(annotation, value):
    if value is None:
        return None
    origin, args = get_origin(annotation), get_args(annotation)
    if origin in (Union, UnionType):
        for candidate in args:
            if candidate is type(None):
                continue
            try:
                return _decode(candidate, value)
            except (TypeError, ValueError, ResearchError):
                continue
        raise ResearchError('invalid_schema', 'value does not match union')
    if origin is tuple:
        if len(args) == 2 and args[1] is Ellipsis:
            return tuple(_decode(args[0], item) for item in value)
        return tuple(_decode(t, item) for t, item in zip(args, value, strict=True))
    if origin in (dict, Mapping):
        return {k: _decode(args[1], v) for k, v in value.items()}
    if isinstance(annotation, type) and is_dataclass(annotation):
        return from_dict(annotation, value)
    if annotation is Path:
        return Path(value)
    if origin is Literal and value not in args:
        raise ResearchError('invalid_schema', 'value not in declared choices')
    return value


@lru_cache(maxsize=None)
def _model_hints(model):
    return get_type_hints(model)


def from_dict(model, value: Mapping):
    allowed = {f.name for f in fields(model)}
    unknown = set(value) - allowed
    if unknown:
        raise ResearchError('unknown_fields', ', '.join(sorted(unknown)))
    hints = _model_hints(model)
    try:
        return model(**{k: _decode(hints[k], v) for k, v in value.items()})
    except (TypeError, ValueError) as exc:
        raise ResearchError('invalid_schema', str(exc)) from exc


@dataclass(frozen=True, kw_only=True)
class Model:
    schema_version: int = 1

    def __post_init__(self):
        if type(self.schema_version) is not int or self.schema_version != 1:
            raise ResearchError('unsupported_schema', 'only schema 1 is supported')
        for f in fields(self):
            object.__setattr__(self, f.name, immutable(getattr(self, f.name)))


@dataclass(frozen=True)
class TimeRange(Model):
    start: int
    end: int

    def __post_init__(self):
        super().__post_init__()
        if type(self.start) is not int or type(self.end) is not int or self.start >= self.end:
            raise ResearchError('invalid_range', 'requires integer start < end')


@dataclass(frozen=True)
class EventTime(Model):
    lower_utc: int
    upper_utc: int

    def __post_init__(self):
        super().__post_init__()
        if (type(self.lower_utc) is not int or type(self.upper_utc) is not int
                or self.lower_utc > self.upper_utc):
            raise ResearchError('invalid_event', 'requires inclusive integer bounds')


@dataclass(frozen=True)
class SourceIdentity(Model):
    source_uid: str
    broker_server: str
    feed_label: str


@dataclass(frozen=True)
class InstrumentKey(Model):
    source_uid: str
    broker_symbol: str


@dataclass(frozen=True)
class SeriesKey(InstrumentKey):
    timeframe: Timeframe

    def __post_init__(self):
        super().__post_init__()
        if self.timeframe not in TIMEFRAME_SECONDS:
            raise ResearchError('unsupported_timeframe', str(self.timeframe))


@dataclass(frozen=True)
class Bar(Model):
    open_time_utc: int
    open: float
    high: float
    low: float
    close: float
    tick_volume: int
    spread_points: float | None
    real_volume: int
    source_time_raw: int


@dataclass(frozen=True)
class AssetClassEntry(Model):
    source_uid: str
    broker_symbol: str
    asset_class: str


@dataclass(frozen=True)
class AssetClassMap(Model):
    version: str
    entries: tuple[AssetClassEntry, ...]

    def lookup(self, source_uid: str, broker_symbol: str) -> str:
        return next((e.asset_class for e in self.entries
                     if (e.source_uid, e.broker_symbol) == (source_uid, broker_symbol)), 'unknown')


@dataclass(frozen=True)
class InstrumentSpec(Model):
    point_size: float | None
    tick_size: float | None
    digits: int | None
    price_basis: Literal['bid', 'last', 'unknown']
    metadata_asof: int
    historical_assumption: str | None
    effective_range: TimeRange


@dataclass(frozen=True)
class OffsetPeriod(Model):
    interval: TimeRange
    offset_seconds: int


@dataclass(frozen=True)
class ClockProfile(Model):
    profile_id: str
    source_epoch_basis: str
    broker_offset_schedule: tuple[OffsetPeriod, ...]
    tzdata_fingerprint: str
    evidence: tuple[str, ...]


@dataclass(frozen=True)
class WeeklyOpenInterval(Model):
    weekday: int
    start_second: int
    end_second: int

    def __post_init__(self):
        super().__post_init__()
        if not (0 <= self.weekday <= 6 and 0 <= self.start_second < self.end_second <= 86400):
            raise ResearchError('invalid_calendar', 'invalid weekday/session')


@dataclass(frozen=True)
class CalendarProfile(Model):
    profile_id: str
    weekly_open_intervals: tuple[WeeklyOpenInterval, ...]
    timezone: str
    dated_closures: tuple[TimeRange, ...]
    evidence: tuple[str, ...]


@dataclass(frozen=True)
class GapSegment(Model):
    interval: TimeRange
    kind: Literal['declared_closed', 'unexpected', 'unknown', 'not_closed', 'error']


@dataclass(frozen=True)
class CoverageReport(Model):
    key: SeriesKey
    requested: TimeRange
    closed_at_utc: int
    status: Literal['complete', 'partial', 'unknown', 'error']
    bars: int = 0
    first_utc: int | None = None
    last_utc: int | None = None
    duplicates: int = 0
    revisions: int = 0
    errors: tuple[str, ...] = ()
    gaps: tuple[GapSegment, ...] = ()
    reasons: tuple[str, ...] = ()


@dataclass(frozen=True)
class SourceDescriptor(Model):
    source: SourceIdentity
    instrument: InstrumentSpec
    clock: ClockProfile
    calendar: CalendarProfile
    aliases: Config
    asset_classes: AssetClassMap
    evidence: tuple[str, ...] = ()
    instrument_key: InstrumentKey | None = None

    @property
    def descriptor_hash(self) -> str:
        return fingerprint(self)


@dataclass(frozen=True)
class ChunkRequest(Model):
    chunk_id: str
    series: SeriesKey
    requested: TimeRange
    closed_at_utc: int
    policy_hash: str


@dataclass(frozen=True)
class FetchResult(Model):
    bars: tuple[Bar, ...]
    error_code: str | None = None
    error_message: str | None = None
    source_metadata: Config = field(default_factory=dict)


@dataclass(frozen=True)
class AttemptRecord(Model):
    chunk_id: str
    ordinal: int
    status: str
    error_code: str | None = None
    error_message: str | None = None
    received: int = 0
    accepted: int = 0
    diagnostics: Config = field(default_factory=dict)


@dataclass(frozen=True)
class ChunkAudit(Model):
    sequence: int
    request: ChunkRequest
    coverage: CoverageReport
    descriptor_hash: str


@dataclass(frozen=True)
class EffectiveSegment(Model):
    interval: TimeRange
    status: str
    reasons: tuple[str, ...]
    errors: tuple[str, ...] = ()


@dataclass(frozen=True)
class SeriesAudit(Model):
    key: SeriesKey
    requested: TimeRange
    watermark: int
    descriptors: tuple[SourceDescriptor, ...]
    checkpoints: tuple[ChunkAudit, ...]
    attempts: tuple[AttemptRecord, ...]
    unresolved_errors: tuple[str, ...]
    effective_segments: tuple[EffectiveSegment, ...]


@dataclass(frozen=True)
class AcquisitionSpec(Model):
    source: SourceIdentity
    series: tuple[SeriesKey, ...]
    requested: TimeRange
    closed_at_utc: int
    descriptors: tuple[SourceDescriptor, ...]
    refresh: bool = False
    m5_chunk_days: int = 7
    other_chunk_days: int = 30
    max_attempts: int = 3
    terminal: Config = field(default_factory=dict, repr=False)


@dataclass(frozen=True)
class AcquisitionResult(Model):
    status: str
    checkpoint_ids: tuple[str, ...]
    reports: tuple[CoverageReport, ...]
    errors: tuple[str, ...]
    planned: tuple[ChunkRequest, ...] = ()


@dataclass(frozen=True)
class DatasetSpec(Model):
    series: tuple[SeriesKey, ...]
    evaluation: TimeRange
    closed_at_utc: int
    context: TimeRange | None = None
    tail: TimeRange | None = None
    coverage_policy: str = 'require_complete'
    metadata: Config = field(default_factory=dict)

    @property
    def interval(self) -> TimeRange:
        return TimeRange(self.context.start if self.context else self.evaluation.start,
                         self.tail.end if self.tail else self.evaluation.end)


@dataclass(frozen=True)
class DatasetManifest(Model):
    dataset_id: str
    semantic: Config
    row_hashes: Config
    archive_watermark: int
    audits: tuple[SeriesAudit, ...]


@dataclass(frozen=True)
class DatasetHandle(Model):
    path: Path
    manifest: DatasetManifest


@dataclass(frozen=True)
class DataRequirements(Model):
    required: tuple[Timeframe, ...]
    optional: tuple[Timeframe, ...]
    min_context_bars: Mapping[str, int]
    context_seconds: int
    tail_seconds: int
    paths: tuple[str, ...]


@dataclass(frozen=True)
class SeriesData(Model):
    key: SeriesKey
    bars: tuple[Bar, ...]
    instrument: InstrumentSpec
    clock: ClockProfile
    calendar: CalendarProfile
    coverage: CoverageReport


@dataclass(frozen=True)
class AdapterInput(Model):
    instrument_key: InstrumentKey
    symbol: str
    variant_id: str
    series: Mapping[str, SeriesData]
    evaluation: TimeRange
    data_end_utc: int
    configurations: Config = field(default_factory=dict)
    aliases: Config = field(default_factory=dict)

    def __post_init__(self):
        super().__post_init__()
        expected = (self.instrument_key.source_uid, self.instrument_key.broker_symbol)
        if self.symbol != expected[1] or any(
                (s.key.source_uid, s.key.broker_symbol) != expected or tf != s.key.timeframe
                for tf, s in self.series.items()):
            raise ResearchError('instrument_mismatch', 'adapter input mixes physical instruments')


@dataclass(frozen=True)
class QualityScope(Model):
    job_id: str | None = None
    series: SeriesKey | None = None
    strategy_id: str | None = None
    variant_id: str | None = None
    path: str | None = None


@dataclass(frozen=True)
class QualityIssue(Model):
    code: str
    severity: Literal['blocking', 'warning']
    evidence: Config
    scope: QualityScope
    interval: TimeRange | None = None


@dataclass(frozen=True)
class ClockAssessment(Model):
    native_parity: Literal['pass', 'fail', 'not_tested']
    operational_parity: Literal['not_claimed']
    historical_fidelity: Literal['pass', 'unverified', 'unsupported']
    evidence: Config


@dataclass(frozen=True, kw_only=True)
class TradeRecord(Model):
    record_id: str
    opportunity_id: str
    strategy_id: str
    variant_id: str
    path: str
    series: SeriesKey
    direction: str
    decision_time_utc: int | None
    entry_time_utc: int | None
    exit_time_utc: int | None
    decision_event: EventTime | None
    entry_event: EventTime | None
    exit_event: EventTime | None
    entry: float | None
    initial_stop: float | None
    exit: float | None
    status: str
    native_status: str
    sample_status: str
    reason: str | None
    gross_r: float | None
    tags: Config = field(default_factory=dict)
    native_reference: str | None = None


@dataclass(frozen=True)
class AdapterResult(Model):
    records: tuple[TradeRecord, ...]
    diagnostics: Config
    counters: Mapping[str, int]
    quality: tuple[QualityIssue, ...]
    clock_assessment: ClockAssessment | None = None


@dataclass(frozen=True)
class CostRule(Model):
    rule_id: str
    series: SeriesKey
    effective_range: TimeRange
    scenario: str
    price_basis: str
    point_size: float
    spread_roundtrip_points: float
    slippage_side_points: float
    commission_roundtrip_points: float
    financing_points_per_day: float
    provenance: str


@dataclass(frozen=True)
class CostProfile(Model):
    version: str
    rules: tuple[CostRule, ...]
    evidence: Config = field(default_factory=dict)


@dataclass(frozen=True)
class ResolvedCostRule(Model):
    rule_id: str
    scenario: str
    policy: Literal['entry_locked']
    instrument_hash: str
    rates: Config


@dataclass(frozen=True)
class CostedTrade(Model):
    trade: TradeRecord
    scenario: str
    cost_r: float | None
    net_r: float | None
    cost_reason: str | None
    resolved_rule: ResolvedCostRule | None


@dataclass(frozen=True)
class JobCoverage(Model):
    job_id: str
    instrument: InstrumentKey
    dependencies: tuple[SeriesKey, ...]
    paths: tuple[str, ...]
    status: str
    causal_intervals: tuple[TimeRange, ...]


@dataclass(frozen=True)
class QualityIndex(Model):
    jobs: tuple[JobCoverage, ...]
    issues: tuple[QualityIssue, ...]


@dataclass(frozen=True)
class CohortSpec(Model):
    cohort_id: str
    strategy_id: str
    variant_id: str
    path: str
    series: tuple[SeriesKey, ...]
    causal_filters: Config


@dataclass(frozen=True)
class RecordPartitions(Model):
    development: tuple[CostedTrade, ...]
    holdout: tuple[CostedTrade, ...]
    purged: tuple[CostedTrade, ...]
    carry_in: tuple[CostedTrade, ...]
    censored: tuple[CostedTrade, ...]
    outside: tuple[CostedTrade, ...]
    reasons: Config


@dataclass(frozen=True)
class WeeklyBlocks(Model):
    weeks: tuple[int, ...]
    groups: Config
    ambiguous_record_ids: tuple[str, ...]


@dataclass(frozen=True)
class BootstrapResult(Model):
    intervals: Config
    indices: tuple[tuple[int, ...], ...]
    valid: Config
    invalid: Config
    reasons: Config


@dataclass(frozen=True)
class EvaluationProtocol(Model):
    development: TimeRange
    holdout: TimeRange
    embargo_seconds: int
    primary_series: tuple[SeriesKey, ...]
    seed: int = 20261201
    resamples: int = 2000
    min_valid_resample_fraction: float = 0.95
    min_closed: int = 100
    min_nonempty_weeks: int = 20
    week_assignment: Literal['entry_utc'] = 'entry_utc'
    cost_regime_policy: Literal['entry_locked'] = 'entry_locked'


@dataclass(frozen=True)
class VariantSpec(Model):
    variant_id: str
    parameters: Config


@dataclass(frozen=True)
class CodeBaseline(Model):
    commit: str
    source_manifest: Config
    approved_patch_hashes: tuple[str, ...]
    approval_reference: str
    # Empty is accepted only for legacy manifests with an unknown hash basis.
    # New manifests must declare their basis explicitly.
    hash_basis: str = ""


@dataclass(frozen=True)
class CodeFingerprint(Model):
    baseline: CodeBaseline
    sources: Config
    dependencies: Config
    resources: Config
    python_version: str


@dataclass(frozen=True, kw_only=True)
class RunSpec(Model):
    campaign_id: str
    dataset_id: str
    strategy_id: str
    variants: tuple[VariantSpec, ...]
    evaluation: TimeRange
    cost_mode: CostMode
    cost_profile: CostProfile | None
    cohorts: tuple[CohortSpec, ...]
    protocol: EvaluationProtocol
    memory_budget_mb: int
    code_baseline: CodeBaseline
    previous_campaigns: tuple[str, ...] = ()
    workers: int = 1
    seed: int = 20261201


@dataclass(frozen=True)
class JobResult(Model):
    fingerprint: str
    status: str
    records: tuple[CostedTrade, ...]
    diagnostics: Config
    quality: QualityIndex


@dataclass(frozen=True)
class RunResult(Model):
    fingerprint: str
    status: str
    jobs: tuple[JobResult, ...]
    quality: QualityIndex
    diagnostics: Config


@dataclass(frozen=True)
class MetricsReport(Model):
    groups: Config


@dataclass(frozen=True)
class EvaluationResult(Model):
    cohorts: Config


@dataclass(frozen=True)
class ArtifactPaths(Model):
    root: Path
    files: Mapping[str, str]


class CheckpointStore(Protocol):
    def load(self, job_fingerprint: str) -> JobResult | None: ...
    def save(self, job_fingerprint: str, result: JobResult) -> None: ...
