"""Contratos imutaveis do laboratorio ORB-fade (plano G1-G3, Task 1).

Este modulo e deliberadamente independente de ``services/research`` alem de
reusar seus tipos de erro/serializacao: ``TIMEFRAME_SECONDS`` global (M5+)
**nao** e mutado aqui -- o ORB define o seu proprio
``ORB_TIMEFRAME_SECONDS`` para M1/M3. Nenhuma logica de execucao/avaliacao
vive aqui (isso e das tasks T3-T10); ``OrbExecutionRecord`` e apenas a
declaracao minima dos campos da Task 5.
"""
from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import dataclass, field
from types import MappingProxyType
from typing import Literal

from services.research.contracts import ResearchError

__all__ = [
    "ORB_TIMEFRAME_SECONDS",
    "ASSET_STEMS",
    "OrbBar",
    "OrbSeriesKey",
    "OrbExecutionRecord",
    "DocumentedCostScenario",
    "TemporalEvidence",
]

ORB_TIMEFRAME_SECONDS = MappingProxyType({"M1": 60, "M3": 180})

# Seis ativos separados (plano, Global Constraints): nunca ``US100`` e nunca
# pooling entre ativos. Chave: simbolo do export MT5; valor: stem do arquivo.
ASSET_STEMS: dict[str, str] = {
    "USATECHIDXUSD": "NAS100-equivalent-export",
    "USA500IDXUSD": "US500-equivalent-export",
    "USA30IDXUSD": "US30-equivalent-export",
    "XAUUSD": "XAUUSD",
    "GBPUSD": "GBPUSD",
    "BTCUSD": "BTCUSD",
}


def _is_number(value: object) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _validate_orb_bar_prices(open_: object, high: object, low: object, close: object) -> None:
    for name, price in (("open", open_), ("high", high), ("low", low), ("close", close)):
        if not _is_number(price) or not math.isfinite(float(price)) or float(price) <= 0:
            raise ResearchError(
                "invalid_orb_bar", f"{name} must be a finite number > 0, got {price!r}"
            )
    if not float(low) <= min(float(open_), float(close)) <= max(float(open_), float(close)) <= float(high):
        raise ResearchError(
            "invalid_orb_bar",
            "OHLC incoherent: requires low <= min(open, close) <= max(open, close) <= high",
        )


@dataclass(frozen=True)
class OrbBar:
    """Barra M1/M3 do ORB: epoch UTC de abertura (int) e OHLC estritamente validos."""

    epoch_utc: int
    open: float
    high: float
    low: float
    close: float
    tick_volume: int = 0
    real_volume: int = 0
    spread_points: float | None = None

    def __post_init__(self) -> None:
        if type(self.epoch_utc) is not int:
            raise ResearchError(
                "invalid_orb_bar", f"epoch_utc must be int, got {type(self.epoch_utc).__name__}"
            )
        _validate_orb_bar_prices(self.open, self.high, self.low, self.close)
        for name, volume in (("tick_volume", self.tick_volume), ("real_volume", self.real_volume)):
            if type(volume) is not int or volume < 0:
                raise ResearchError(
                    "invalid_orb_bar", f"{name} must be int >= 0, got {volume!r}"
                )
        if self.spread_points is not None and (
            not _is_number(self.spread_points)
            or not math.isfinite(float(self.spread_points))
            or float(self.spread_points) < 0
        ):
            raise ResearchError(
                "invalid_orb_bar",
                f"spread_points must be finite >= 0 or None, got {self.spread_points!r}",
            )

    @property
    def open_time_utc(self) -> int:
        """Alias de leitura alinhado ao ``Bar`` global (mesmo instante)."""
        return self.epoch_utc


@dataclass(frozen=True)
class OrbSeriesKey:
    source_uid: str
    broker_symbol: str
    timeframe: Literal["M1", "M3"]

    def __post_init__(self) -> None:
        if self.timeframe not in ORB_TIMEFRAME_SECONDS:
            raise ResearchError("unsupported_timeframe", str(self.timeframe))
        for name, value in (("source_uid", self.source_uid), ("broker_symbol", self.broker_symbol)):
            if not isinstance(value, str) or not value:
                raise ResearchError("invalid_orb_series_key", f"{name} must be a non-empty string")


@dataclass(frozen=True)
class OrbExecutionRecord:
    """Declaracao minima da Task 5 (execucao F0/F1/C0) -- sem logica aqui.

    Campos na ordem do plano: status/direcao, tempos/precos de entrada e
    saida, stop/alvo, ``gross_r``, motivo de saida, flags, largura do range,
    distancia de risco inicial e metricas MTM/MAE/MFE/DD. ``contract_id``,
    ``asset_id`` e ``ny_date`` (ISO) apenas identificam a oportunidade; a
    semantica completa (enums, causalidade intrabar) pertence a Task 5.
    """

    contract_id: str
    status: str
    asset_id: str | None = None
    ny_date: str | None = None
    direction: str | None = None
    entry_time_utc: int | None = None
    exit_time_utc: int | None = None
    entry_price: float | None = None
    initial_stop: float | None = None
    target: float | None = None
    gross_r: float | None = None
    exit_reason: str | None = None
    flags: Mapping[str, bool] = field(default_factory=dict)
    range_width: float | None = None
    initial_risk_distance: float | None = None
    mtm_points: tuple[float, ...] = ()
    mae_r: float | None = None
    mfe_r: float | None = None
    dd_mtm_r: float | None = None
    dd_adverse_intrabar_r: float | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "flags", MappingProxyType(dict(self.flags)))
        object.__setattr__(self, "mtm_points", tuple(self.mtm_points))


@dataclass(frozen=True)
class DocumentedCostScenario:
    """Custo documentado por ativo/periodo (plano Task 1).

    V1 aceita ``unit`` em ``{"R", "percent_range"}``; a ausencia de cenario
    para ativo/periodo significa ``net=null`` nas tasks posteriores (nunca
    um custo inventado). ``period_start``/``period_end`` sao datas ISO
    (``YYYY-MM-DD``), comparaveis lexicograficamente.
    """

    scenario_id: str
    asset_id: str
    provenance: str
    unit: Literal["R", "percent_range"]
    period_start: str
    period_end: str
    applies_to: tuple[str, ...]
    spread_rt_r: float
    slippage_side_r: float
    commission_rt_r: float
    financing_r: float

    def __post_init__(self) -> None:
        if self.unit not in ("R", "percent_range"):
            raise ResearchError("invalid_orb_cost_scenario", f"unsupported unit {self.unit!r}")
        if not isinstance(self.period_start, str) or not isinstance(self.period_end, str) \
                or self.period_start > self.period_end:
            raise ResearchError(
                "invalid_orb_cost_scenario", "period_start must be an ISO date <= period_end"
            )
        object.__setattr__(self, "applies_to", tuple(self.applies_to))
        for name in ("spread_rt_r", "slippage_side_r", "commission_rt_r", "financing_r"):
            rate = getattr(self, name)
            if not _is_number(rate) or not math.isfinite(float(rate)) or float(rate) < 0:
                raise ResearchError(
                    "invalid_orb_cost_scenario", f"{name} must be finite >= 0, got {rate!r}"
                )


@dataclass(frozen=True)
class TemporalEvidence:
    """Evidencia temporal A+B congelada na Task 1 (classificacao e da Task 10).

    Todos os campos tem defaults que declaram a **ausencia** do bundle A+B:
    sem documento/fonte independente, com ``discriminant="none"`` o status
    posterior so pode ser ``declared_only`` -- nunca verificado por omissao.
    """

    doc_hash: str | None = None
    doc_version: str | None = None
    declares_utc0_no_dst: bool = False
    time_is_m1_open: bool = False
    independent_source_id: str | None = None
    source_equivalence_predeclared: bool = False
    match_rate_offset_0: float | None = None
    match_rate_offset_minus1: float | None = None
    match_rate_offset_plus1: float | None = None
    denominator_bars: int | None = None
    years_used: tuple[int, ...] = ()
    min_dst_transitions_per_year: int | None = None
    anchored_assets: tuple[str, ...] = ()
    discriminant: Literal["identifiable_event", "content_alignment", "none"] = "none"
    material_superiority_offset: Literal[-1, 0, 1] | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "years_used", tuple(self.years_used))
        object.__setattr__(self, "anchored_assets", tuple(self.anchored_assets))
