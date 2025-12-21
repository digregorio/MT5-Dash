"""Input validation utilities"""
from typing import Any


def validate_positive_number(value: Any) -> bool:
    """Validate that value is a positive number"""
    try:
        num = float(value)
        return num > 0
    except (ValueError, TypeError):
        return False


def validate_number(value: Any) -> bool:
    """Validate that value is a number"""
    try:
        float(value)
        return True
    except (ValueError, TypeError):
        return False


def validate_ticket(value: Any) -> bool:
    """Validate that value is a valid ticket (positive integer)"""
    try:
        ticket = int(value)
        return ticket > 0
    except (ValueError, TypeError):
        return False


