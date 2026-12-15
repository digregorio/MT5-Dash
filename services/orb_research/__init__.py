"""Laboratorio ORB-fade offline (plano G1-G3): contratos, config e registry.

Exports explicitos minimos da Task 1; modulos de execucao/avaliacao entram
nas tasks seguintes sem alterar estes contratos.
"""
from services.orb_research.configuration import OrbConfig, load_orb_config
from services.orb_research.contracts import (
    ASSET_STEMS,
    ORB_TIMEFRAME_SECONDS,
    DocumentedCostScenario,
    OrbBar,
    OrbExecutionRecord,
    OrbSeriesKey,
    TemporalEvidence,
)
from services.orb_research.registry import OrbRegistry

__all__ = [
    "ORB_TIMEFRAME_SECONDS",
    "ASSET_STEMS",
    "OrbBar",
    "OrbSeriesKey",
    "OrbExecutionRecord",
    "DocumentedCostScenario",
    "TemporalEvidence",
    "OrbConfig",
    "load_orb_config",
    "OrbRegistry",
]
