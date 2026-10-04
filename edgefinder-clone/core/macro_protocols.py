"""Macroeconomic series and economic-calendar adapter contracts (Phase 4).

Macro providers (e.g. FRED) normalize into these dataclasses; no vendor
payload may leak past this layer (ARCHITECTURE.md §4). Observations retain
release/revision provenance so the UI can distinguish actual, forecast,
previous, and revised values without look-ahead.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime


@dataclass(frozen=True)
class MacroRequest:
    """Request for one macro series with an explicit lookback."""

    series_id: str
    points: int = 120          # observations requested from the provider
    as_of: datetime | None = None  # vintage cutoff; None = latest data


@dataclass(frozen=True)
class MacroObservation:
    """One point of a macro series with release/revision provenance."""

    series_id: str
    timestamp: datetime        # observation period (e.g. month start or day)
    value: float
    unit: str                  # "%", "index", "thousands", ...
    release_at: datetime | None = None   # when the provider first published it
    revised_at: datetime | None = None   # latest revision timestamp, if any
    is_revision: bool = False


@dataclass(frozen=True)
class MacroResult:
    """Provider-neutral macro envelope with provenance."""

    series_id: str
    label: str
    unit: str
    frequency: str             # "daily" | "weekly" | "monthly"
    records: tuple[MacroObservation, ...]   # ascending by timestamp
    source: str
    observed_at: datetime
    retrieved_at: datetime
    status: str                # "live" | "delayed"
    warnings: tuple[str, ...] = field(default_factory=tuple)


@dataclass(frozen=True)
class CalendarEvent:
    """Provider-neutral economic-calendar event."""

    event_id: str
    title: str
    country: str
    currency: str
    impact: str                # "high" | "medium" | "low" | "unknown"
    scheduled_at: datetime
    actual: str | None = None
    forecast: str | None = None
    previous: str | None = None
    retrieved_at: datetime | None = None


@dataclass(frozen=True)
class CalendarResult:
    """Provider-neutral calendar envelope with provenance."""

    events: tuple[CalendarEvent, ...]
    source: str
    retrieved_at: datetime
    window: str                # e.g. "next_7_days"
    status: str                # "live" | "delayed"
    warnings: tuple[str, ...] = field(default_factory=tuple)
