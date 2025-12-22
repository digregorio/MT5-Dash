"""Positions service.

Encapsulates non-UI logic for the Positions tab:
- Get available symbols with open positions
- Get filtered positions DataFrame

This keeps Streamlit tabs mostly responsible for rendering.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

import pandas as pd


@dataclass(frozen=True)
class PositionsFilters:
    symbol: Optional[str] = None
    position_type: Optional[str] = None
    profitable_only: Optional[bool] = None


class PositionsService:
    def __init__(self, position_manager):
        self.position_manager = position_manager

    def get_available_symbols(self) -> list[str]:
        return self.position_manager.get_available_symbols()

    def get_positions(self, filters: PositionsFilters) -> pd.DataFrame:
        return self.position_manager.get_filtered_positions(
            symbol=filters.symbol,
            position_type=filters.position_type,
            profitable_only=filters.profitable_only,
        )
