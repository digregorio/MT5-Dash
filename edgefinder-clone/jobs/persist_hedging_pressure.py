"""Persist the CFTC legacy prints (both groups, long and short) used by the
Hedging Pressure study. Runs from ``jobs.refresh_worker``; the API only reads.

Usage::

    py -m jobs.persist_hedging_pressure            # commodity universe
    py -m jobs.persist_hedging_pressure --weeks 520
"""
from __future__ import annotations

import argparse
import logging

from api import enrichment_service, hedging_pressure_service as hp
from providers.cot import ProviderError

logger = logging.getLogger(__name__)


def run(weeks: int = hp.HISTORY_WEEKS) -> dict:
    if not enrichment_service.cot_provider_enabled():
        return {"skipped": "COT provider disabled", "stored": 0}
    stored, failed = 0, []
    for symbol in hp.COMMODITY_UNIVERSE:
        try:
            reports = hp.fetch_hp_reports(symbol, weeks=weeks)
            if reports:
                hp.persist_hp_reports(symbol, reports, source="cftc")
                stored += 1
        except (ProviderError, KeyError) as exc:
            failed.append(f"{symbol}:{exc}")
            logger.warning("hedging-pressure persist failed symbol=%s: %s", symbol, exc)
    hp.reset_state()
    return {"stored": stored, "failed": failed, "weeks": weeks}


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    parser = argparse.ArgumentParser(description="Persist COT prints for the Hedging Pressure study")
    parser.add_argument("--weeks", type=int, default=hp.HISTORY_WEEKS)
    args = parser.parse_args(argv)
    print(run(weeks=args.weeks))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
