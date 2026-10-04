"""Smart Money Concepts - Shared Data Models"""
from dataclasses import dataclass, field
from typing import Optional, List
from datetime import datetime
from enum import IntEnum


class Bias(IntEnum):
    """Market bias enumeration"""
    BEARISH = -1
    NEUTRAL = 0
    BULLISH = 1


@dataclass
class Pivot:
    """Represents a pivot point (swing high/low).

    ``time`` stays ``None`` until a bar assigns it (audit D-03): structure
    timestamps always come from the bar, never from the wall clock.
    """
    price: float = 0.0
    last_price: float = 0.0
    time: Optional[datetime] = None
    bar_index: int = 0
    crossed: bool = False


@dataclass
class OrderBlock:
    """Represents an order block"""
    high: float = 0.0
    low: float = 0.0
    time: Optional[datetime] = None
    bias: Bias = Bias.NEUTRAL
    mitigated: bool = False
    is_internal: bool = False


@dataclass
class FairValueGap:
    """Represents a Fair Value Gap"""
    top: float = 0.0
    bottom: float = 0.0
    time: Optional[datetime] = None
    bias: Bias = Bias.NEUTRAL
    mitigated: bool = False


@dataclass
class Structure:
    """Represents a market structure break (BOS or CHoCH)"""
    type: str = ""  # "BOS" or "CHoCH"
    pivot: Optional[Pivot] = None
    time: Optional[datetime] = None
    is_internal: bool = False
    bias: Bias = Bias.NEUTRAL

    def __post_init__(self):
        if self.pivot is None:
            self.pivot = Pivot()


@dataclass
class EqualHighLow:
    """Represents Equal Highs or Equal Lows (liquidity pools)"""
    price: float = 0.0
    pivot1_time: Optional[datetime] = None
    pivot2_time: Optional[datetime] = None
    is_high: bool = True  # True for EQH, False for EQL
    swept: bool = False  # True if liquidity has been taken





