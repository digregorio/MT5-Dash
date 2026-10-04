"""
strength.py — "Forex Scorecard" simplificado: força relativa de cada moeda
calculada a partir da variação percentual diária contra uma cesta de pares,
usando a Frankfurter API (dados do BCE, gratuita, sem chave).

Limitação importante: Frankfurter só tem granularidade DIÁRIA (fechamento
do BCE). Isso é suficiente para um scorecard de contexto macro/swing, mas
não substitui dados intraday para entradas SMC/ICT — para isso, seria
necessário puxar candles de um provedor com granularidade menor (ex.: seu
provedor MT4/MT5, Twelve Data ou Alpha Vantage, ambos com free tier restrito).
"""

from __future__ import annotations

import requests
from datetime import date, timedelta

FRANKFURTER_URL = "https://api.frankfurter.dev/v2/rates"

MAJORS = ["EUR", "USD", "GBP", "JPY", "AUD", "CAD", "CHF", "NZD"]


def _get_rates(day: str, base: str = "USD") -> dict[str, float]:
    resp = requests.get(FRANKFURTER_URL, params={"base": base, "date": day}, timeout=15)
    resp.raise_for_status()
    data = resp.json()
    # formato: {"base": "USD", "date": "...", "rates": {"EUR": ..., ...}}
    return data.get("rates", {})


def compute_currency_strength(lookback_days: int = 1) -> dict[str, float]:
    """
    Calcula um score simples de força relativa: para cada moeda da cesta,
    soma a variação percentual dela contra todas as outras moedas da cesta
    no período. Score positivo = moeda relativamente mais forte no período.
    """
    today = date.today()
    d1 = (today - timedelta(days=lookback_days)).isoformat()
    d0 = today.isoformat()

    rates_start = _get_rates(d1, base="USD")
    rates_end = _get_rates(d0, base="USD")

    # inclui USD explicitamente (Frankfurter omite a moeda-base da resposta)
    rates_start["USD"] = 1.0
    rates_end["USD"] = 1.0

    pct_change_vs_usd = {}
    for ccy in MAJORS:
        if ccy in rates_start and ccy in rates_end and rates_start[ccy] != 0:
            # rates são "1 USD = X CCY", então USD mais forte = X sobe.
            # Para força da moeda CCY, invertemos o sinal da variação.
            change = (rates_end[ccy] - rates_start[ccy]) / rates_start[ccy]
            pct_change_vs_usd[ccy] = -change if ccy != "USD" else 0.0

    # USD: média negativa das variações das outras moedas vs. USD
    other = [v for k, v in pct_change_vs_usd.items() if k != "USD"]
    pct_change_vs_usd["USD"] = -sum(other) / len(other) if other else 0.0

    return dict(sorted(pct_change_vs_usd.items(), key=lambda kv: kv[1], reverse=True))


if __name__ == "__main__":
    scores = compute_currency_strength(lookback_days=1)
    print("Forex Scorecard (variação % 1 dia, base USD via Frankfurter/ECB):")
    for ccy, score in scores.items():
        print(f"  {ccy}: {score:+.3%}")
