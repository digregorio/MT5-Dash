"""
aggregator.py — Junta COT, sentimento, calendário econômico e forex
scorecard num único snapshot JSON, no espírito do dashboard do EdgeFinder.

Uso:
    python aggregator.py > snapshot.json

Cada bloco é isolado em try/except: se uma fonte falhar (rate limit, mudança
de HTML, falta de credencial), o restante do snapshot ainda é gerado.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone

import cot
import economic_calendar as ecal
import sentiment
import strength


def build_snapshot() -> dict:
    snapshot: dict = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "cot": {},
        "sentiment": {},
        "economic_calendar": {},
        "forex_scorecard": {},
        "errors": [],
    }

    # --- COT ---
    for key in ("GOLD", "EUR", "US500"):
        try:
            if key in ("EUR", "US500"):
                data = cot.get_latest_tff(key)
            else:
                snap = cot.get_latest_legacy(key)
                data = snap.__dict__ if snap else None
            snapshot["cot"][key] = data
        except Exception as exc:  # noqa: BLE001
            snapshot["errors"].append(f"cot:{key}: {exc}")

    # --- Sentimento (Myfxbook requer credenciais; ver sentiment.py) ---
    try:
        client = sentiment.MyfxbookClient()
        readings = client.get_outlook()
        snapshot["sentiment"]["myfxbook"] = [r.__dict__ for r in readings]
    except Exception as exc:  # noqa: BLE001
        snapshot["errors"].append(f"sentiment:myfxbook: {exc}")

    # --- Calendário econômico ---
    try:
        events = ecal.get_week_events(min_impact="High")
        snapshot["economic_calendar"]["high_impact_this_week"] = [e.__dict__ for e in events]
        snapshot["economic_calendar"]["heatmap"] = ecal.build_heatmap(ecal.get_week_events())
    except Exception as exc:  # noqa: BLE001
        snapshot["errors"].append(f"economic_calendar: {exc}")

    # --- Forex Scorecard ---
    try:
        snapshot["forex_scorecard"] = strength.compute_currency_strength(lookback_days=1)
    except Exception as exc:  # noqa: BLE001
        snapshot["errors"].append(f"forex_scorecard: {exc}")

    return snapshot


if __name__ == "__main__":
    print(json.dumps(build_snapshot(), indent=2, ensure_ascii=False, default=str))
