"""
economic_calendar.py — Calendário econômico via feed JSON semi-oficial que o
próprio ForexFactory disponibiliza para EAs/indicadores de MT4/MT5.

Endpoint (gratuito, sem chave, mas com rate limit — não faça polling a cada
poucos segundos; uma vez por hora é mais que suficiente):
    https://nfs.faireconomy.media/ff_calendar_thisweek.json

Também existem variantes .csv / .xml / .ics no mesmo host, caso prefira.
Se o host aplicar "Request Denied" por excesso de chamadas, é o rate limit —
espere e reduza a frequência.
"""

from __future__ import annotations

import requests
from dataclasses import dataclass
from datetime import datetime
from typing import Optional

CALENDAR_URL = "https://nfs.faireconomy.media/ff_calendar_thisweek.json"

HEADERS = {
    "User-Agent": "Mozilla/5.0 (compatible; hermes-research/0.1; pessoal)"
}


@dataclass
class EconomicEvent:
    title: str
    country: str
    date: str
    impact: str
    forecast: str
    previous: str
    actual: Optional[str] = None


def get_week_events(min_impact: Optional[str] = None) -> list[EconomicEvent]:
    """
    min_impact: filtra por 'High', 'Medium' ou 'Low' (compara exatamente
    com o campo 'impact' retornado pela API). Deixe None para trazer tudo.
    """
    resp = requests.get(CALENDAR_URL, headers=HEADERS, timeout=20)
    resp.raise_for_status()
    raw = resp.json()

    events = []
    for item in raw:
        impact = item.get("impact", "")
        if min_impact and impact.lower() != min_impact.lower():
            continue
        events.append(
            EconomicEvent(
                title=item.get("title", ""),
                country=item.get("country", ""),
                date=item.get("date", ""),
                impact=impact,
                forecast=item.get("forecast", ""),
                previous=item.get("previous", ""),
                actual=item.get("actual"),
            )
        )
    return events


def build_heatmap(events: list[EconomicEvent]) -> dict[str, dict[str, int]]:
    """
    Agrega os eventos da semana num "heatmap" simples: moeda x nível de
    impacto -> contagem de eventos. É um substituto funcional do Economic
    Heatmap do EdgeFinder, ainda que bem mais simples.
    """
    heatmap: dict[str, dict[str, int]] = {}
    for ev in events:
        by_country = heatmap.setdefault(ev.country, {"High": 0, "Medium": 0, "Low": 0})
        if ev.impact in by_country:
            by_country[ev.impact] += 1
    return heatmap


if __name__ == "__main__":
    evs = get_week_events(min_impact="High")
    for e in evs:
        print(f"{e.date} | {e.country} | {e.title} (prev={e.previous}, fcst={e.forecast})")
    print("\nHeatmap (contagem por país/impacto):")
    for country, counts in build_heatmap(get_week_events()).items():
        print(country, counts)
