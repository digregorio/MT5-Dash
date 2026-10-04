"""Provider contracts.

Adapters implement this contract and return provider-neutral records plus
provenance. No vendor payload may leak past this layer (ARCHITECTURE.md §4).
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Protocol, runtime_checkable

UTC = timezone.utc


def utcnow() -> datetime:
    return datetime.now(tz=UTC)


@dataclass(frozen=True)
class ProviderRequest:
    """Normalized request; adapters translate this into vendor calls."""

    symbol: str
    capability: str  # "quote" | "ohlcv"
    timeframe: str = "1D"
    points: int = 90


@dataclass(frozen=True)
class ProviderRecord:
    """A single provider-neutral observation (bar payload)."""

    timestamp: datetime
    open: float
    high: float
    low: float
    close: float
    volume: float | None


@dataclass(frozen=True)
class ProviderResult:
    """Provider-neutral envelope with provenance for cache and health layers."""

    records: tuple[ProviderRecord, ...]
    source: str
    provider_symbol: str
    observed_at: datetime
    retrieved_at: datetime
    status: str  # "live" | "delayed"
    warnings: tuple[str, ...] = field(default_factory=tuple)


class ProviderError(RuntimeError):
    """Raised on network/schema/rate-limit failures; never leaks payload details."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


@runtime_checkable
class MarketDataProvider(Protocol):
    """Contract every market-data adapter must satisfy (ARCHITECTURE.md §4)."""

    name: str
    capabilities: frozenset[str]

    def fetch(self, request: ProviderRequest) -> ProviderResult: ...
