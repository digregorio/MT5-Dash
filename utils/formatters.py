"""Data formatting utilities"""
from typing import Union
import pandas as pd


def format_currency(value: float, currency: str = "USD") -> str:
    """Format value as currency"""
    if currency == "USD":
        return f"${value:,.2f}"
    elif currency == "EUR":
        return f"€{value:,.2f}"
    elif currency == "GBP":
        return f"£{value:,.2f}"
    else:
        return f"{value:,.2f} {currency}"


def format_percentage(value: float, decimals: int = 2) -> str:
    """Format value as percentage"""
    return f"{value:.{decimals}f}%"


def format_number(value: Union[int, float], decimals: int = 2) -> str:
    """Format number with commas and decimals"""
    if isinstance(value, int):
        return f"{value:,}"
    return f"{value:,.{decimals}f}"


def format_profit(value: float, currency: str = "USD") -> str:
    """Format profit with color indication (positive/negative)"""
    formatted = format_currency(value, currency)
    if value > 0:
        return f"+{formatted}"
    elif value < 0:
        return formatted
    else:
        return formatted


