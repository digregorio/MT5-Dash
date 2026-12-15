"""Adapters ORB proprios (Task 6): NAO implementam ``ResearchAdapter``.

O protocolo de ``services/research`` exige ``SeriesKey`` M5+; M1 nao cabe
la. A interface publica e propria: ``OrbReversalAdapter.classify`` +
``to_canonical_dict`` + ``OrbAdapterResult``.
"""
from services.orb_research.adapters.orb_reversal import (
    OrbAdapterResult,
    OrbReversalAdapter,
    to_canonical_dict,
)

__all__ = [
    "OrbAdapterResult",
    "OrbReversalAdapter",
    "to_canonical_dict",
]
