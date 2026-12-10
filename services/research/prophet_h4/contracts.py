"""Typed input contracts shared by the offline Prophet H4 pipeline."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Literal


class InvalidDataset(ValueError):
    """The input package is malformed, ambiguous, or has changed since registration."""


class InsufficientData(ValueError):
    """A valid dataset does not contain enough eligible observations."""


@dataclass(frozen=True)
class SeriesKey:
    source_uid: str
    broker_symbol: str
    timeframe: str


@dataclass(frozen=True)
class Bar:
    open_at: datetime
    close_at: datetime
    available_at: datetime
    open: float
    high: float
    low: float
    close: float


@dataclass(frozen=True)
class Slot:
    open_at: datetime
    close_at: datetime


@dataclass(frozen=True)
class Split:
    name: str
    start: datetime
    end: datetime


@dataclass(frozen=True)
class SeriesSpec:
    key: SeriesKey
    availability_mode: Literal["observed", "reconstructed_as_of"]
    identity_evidence: str
    clock_evidence: str
    price_basis: str
    calendar_version: str
    slots_sha256: str
    partitions: dict[str, dict[str, object]]
    root: str


@dataclass(frozen=True)
class Registration:
    path: str
    mode: Literal["diagnostic", "confirmatory", "observational"]
    protocol_version: str
    assets: dict[str, SeriesSpec | str]
    splits: tuple[Split, ...]
    code_sha256: str
    lock_sha256: str


@dataclass(frozen=True)
class Coverage:
    expected_bars: int
    observed_bars: int
    valid_bars: int
    ratio: float
    exclusions: tuple[str, ...] = ()


@dataclass(frozen=True)
class Partition:
    key: SeriesKey
    split: Split
    slots: tuple[Slot, ...]
    bars: tuple[Bar, ...]
    coverage: Coverage
    # Calendar-only barriers: never counted as eligible bars in this partition.
    boundary_slots: tuple[Slot, ...] = ()
    sequence_mode: Literal["scheduled", "observed"] = "scheduled"


@dataclass(frozen=True)
class CacheCount:
    symbol: str
    timeframe: str
    count: int
    first_timestamp: str | None
    last_timestamp: str | None
