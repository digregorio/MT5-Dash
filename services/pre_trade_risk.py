"""Pré-trade risk determinístico (nunca via LLM).

Purom, sem I/O e sem `MetaTrader5`: o worker operacional chama antes de
armar proteções (`AUTOMATION_ARM` / `AUTOMATION_PLAN_REPLACE`). Comandos de
fechamento (`CLOSE_*`) NUNCA passam por aqui — o kill-switch tem de
funcionar sempre, mesmo com risco estourado.

Limites via `config.PRE_TRADE_MAX_POSITIONS` (0 = desligado) e
`PRE_TRADE_MAX_DD_PCT` (0 = desligado). Checks só disparam quando os dados
existem; amostra ausente não vira negação aqui (o armamento já exige amostra
fresca em `automation_control`).

Base do drawdown: a equity **sacável** (ex-crédito) contra o pico da operação
em curso (`peak_equity`). Sem pico confiável — conta flat ou ciclo encerrado —
a referência cai para o saldo atual, que com a conta flat dá exatamente 0%.
Medir só contra o saldo atual explode quando o saldo encolhe: com saldo 3.08,
-1.55 flutuante já viraria 50% e o gate ficaria impossível de satisfazer.
"""
from __future__ import annotations

from typing import Any, Optional


def _num(value: Any) -> Optional[float]:
    try:
        out = float(value)
    except (TypeError, ValueError):
        return None
    return out


def withdrawable_equity(sample: Any) -> Optional[float]:
    """Equity ex-crédito da amostra — a mesma base usada em todo o sistema."""
    if not isinstance(sample, dict):
        return None
    value = _num(sample.get("withdrawable_equity"))
    if value is not None:
        return value
    equity = _num(sample.get("equity"))
    if equity is None:
        return None
    return equity - (_num(sample.get("credit")) or 0.0)


def reference_base(sample: Any, peak_equity: Any = None) -> Optional[float]:
    """Base contra a qual o drawdown é medido (pico da operação ou saldo)."""
    peak = _num(peak_equity)
    if peak is not None and peak > 0:
        return peak
    if not isinstance(sample, dict):
        return None
    balance = _num(sample.get("balance"))
    return balance if balance is not None and balance > 0 else None


def drawdown_pct(reference: Any, equity: Any) -> Optional[float]:
    """Queda percentual de ``equity`` contra ``reference`` (só quando > 0)."""
    ref, eq = _num(reference), _num(equity)
    if ref is None or eq is None or ref <= 0:
        return None
    return (ref - eq) / ref * 100.0


def peak_drawdown_pct(sample: Any, peak_equity: Any = None) -> Optional[float]:
    """Drawdown da equity sacável contra a base de referência, nunca negativo."""
    equity = withdrawable_equity(sample)
    if equity is None:
        return None
    base = reference_base(sample, peak_equity)
    if base is None:
        return None
    return max(0.0, drawdown_pct(base, equity) or 0.0)


def check_arm(
    sample: Optional[dict[str, Any]],
    *,
    max_positions: int = 0,
    max_dd_pct: float = 0.0,
    peak_equity: Any = None,
) -> list[str]:
    """Motivos para RECUSAR o armamento (vazio = liberado)."""
    issues: list[str] = []
    if not isinstance(sample, dict):
        return issues  # ausência de amostra é tratada pelo armamento, não aqui
    count = sample.get("positions_count")
    if max_positions and type(count) is int and count > int(max_positions):
        issues.append(f"exposure {count} positions > limit {int(max_positions)}")
    dd = peak_drawdown_pct(sample, peak_equity)
    if max_dd_pct and dd is not None and dd > float(max_dd_pct):
        base = reference_base(sample, peak_equity)
        issues.append(
            f"drawdown {dd:.2f}% > limit {float(max_dd_pct):.2f}% (base {base:.2f})")
    return issues


def check(sample: Optional[dict[str, Any]], limits: Optional[dict[str, Any]] = None) -> list[str]:
    """Atalho tolerante: limites ausentes/nulos = desligados."""
    limits = limits or {}
    return check_arm(
        sample,
        max_positions=int(limits.get("max_positions") or 0),
        max_dd_pct=float(limits.get("max_dd_pct") or 0.0),
        peak_equity=limits.get("peak_equity"),
    )
