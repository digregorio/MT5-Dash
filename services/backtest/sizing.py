"""Pure broker-volume validation and quantization."""
from decimal import Decimal, InvalidOperation, ROUND_CEILING, ROUND_FLOOR


def _decimal(value, name: str) -> Decimal:
    try:
        result = Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError) as exc:
        raise ValueError(f"{name} must be a finite number") from exc
    if not result.is_finite():
        raise ValueError(f"{name} must be a finite number")
    return result


def normalize_volume(volume: float, minimum: float, maximum: float, step: float) -> float:
    """Clamp a positive volume to the broker's zero-anchored step grid."""
    requested = _decimal(volume, "volume")
    minimum = _decimal(minimum, "volume_min")
    maximum = _decimal(maximum, "volume_max")
    step = _decimal(step, "volume_step")
    if requested <= 0:
        raise ValueError("volume must be greater than zero")
    if minimum <= 0 or maximum <= 0 or step <= 0:
        raise ValueError("volume_min, volume_max and volume_step must be greater than zero")
    if maximum < minimum:
        raise ValueError("volume_max must be greater than or equal to volume_min")

    first = (minimum / step).to_integral_value(rounding=ROUND_CEILING)
    last = (maximum / step).to_integral_value(rounding=ROUND_FLOOR)
    if first > last:
        raise ValueError("volume bounds contain no point of the broker step grid")

    candidate = min(max(requested, minimum), maximum)
    units = (candidate / step).to_integral_value(rounding=ROUND_FLOOR)
    units = max(units, first)
    normalized = units * step
    if normalized < minimum or normalized > maximum:
        raise ValueError("volume cannot be normalized inside the broker bounds")
    return float(normalized)
