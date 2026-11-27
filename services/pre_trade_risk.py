"""Pré-trade risk determinístico (nunca via LLM).

Purom, sem I/O e sem `MetaTrader5`: o worker operacional chama antes de
armar proteções (`AUTOMATION_ARM` / `AUTOMATION_PLAN_REPLACE`). Comandos de
fechamento (`CLOSE_*`) NUNCA passam por aqui — o kill-switch tem de
funcionar sempre, mesmo com risco estourado.

Limites via `config.PRE_TRADE_MAX_POSITIONS` (0 = desligado) e
`PRE_TRADE_MAX_DD_PCT` (0 = desligado). Checks só disparam quando os dados
existem; amostra ausente não vira negação aqui (o armamento já exige amostra
fresca em `automation_control`).
"""
from __future__ import annotations

from typing import Any, Optional


def _num(value: Any) -> Optional[float]:
    try:
        out = float(value)
    except (TypeError, ValueError):
        return None
    return out


def drawdown_pct(balance: Any, equity: Any) -> Optional[float]:
    """(balance - equity) / balance * 100 (só quando balance > 0)."""
    bal, eq = _num(balance), _num(equity)
    if bal is None or eq is None or bal <= 0:
        return None
    return (bal - eq) / bal * 100.0


def check_arm(
    sample: Optional[dict[str, Any]],
    *,
    max_positions: int = 0,
    max_dd_pct: float = 0.0,
) -> list[str]:
    """Motivos para RECUSAR o armamento (vazio = liberado)."""
    issues: list[str] = []
    if not isinstance(sample, dict):
        return issues  # ausência de amostra é tratada pelo armamento, não aqui
    count = sample.get("positions_count")
    if max_positions and type(count) is int and count > int(max_positions):
        issues.append(f"exposure {count} positions > limit {int(max_positions)}")
    dd = drawdown_pct(sample.get("balance"), sample.get("equity"))
    if max_dd_pct and dd is not None and dd > float(max_dd_pct):
        issues.append(f"drawdown {dd:.2f}% > limit {float(max_dd_pct):.2f}%")
    return issues


def check(sample: Optional[dict[str, Any]], limits: Optional[dict[str, Any]] = None) -> list[str]:
    """Atalho tolerante: limites ausentes/nulos = desligados."""
    limits = limits or {}
    return check_arm(
        sample,
        max_positions=int(limits.get("max_positions") or 0),
        max_dd_pct=float(limits.get("max_dd_pct") or 0.0),
    )
