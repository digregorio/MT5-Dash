"""Custo por trade em R (Fase 4): E[R] bruto → E[R] líquido.

`outcome_stats`/`group_stats` relatam R bruto (sem spread/comissão/
slippage/swap). Este módulo estima o custo em unidades de R para relatar
`exp_r_net` ao lado, sem reescrever o histórico. O custo padrão é
`config.ICT_COST_R` (default 0.05R: spread + comissão + slippage de um
trade intraday típico); 0 o desliga e `exp_r_net == exp_r`.
"""
from __future__ import annotations


def cost_r(symbol: str | None = None, timeframe: str | None = None) -> float:
    try:
        import config
        return float(getattr(config, "ICT_COST_R", 0.05) or 0.0)
    except Exception:  # noqa: BLE001 - tabela de custo nunca quebra o relatório
        return 0.05


def net_r(gross_r: float | None, cost: float | None = None) -> float | None:
    if gross_r is None:
        return None
    return round(float(gross_r) - float(cost_r() if cost is None else cost), 3)
