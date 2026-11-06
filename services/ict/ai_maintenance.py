"""Explicit maintenance for retired ICT AI model-race rows.

Usage: ``py -3.14 -m services.ict.ai_maintenance --retire-abandoned``.
"""
from __future__ import annotations

import argparse

import config
from services.storage.sqlite_store import get_store


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Maintain explicit retired ICT AI arms")
    parser.add_argument("--retire-abandoned", action="store_true",
                        help="delete only config.ICT_AI_RETIRED_MODELS and normalize Drex 'guardar'")
    args = parser.parse_args(argv)
    if not args.retire_abandoned:
        parser.error("pass --retire-abandoned to make a change")
    result = get_store().retire_ai_review_models(config.ICT_AI_RETIRED_MODELS)
    print(f"Retired AI reviews deleted: {result['deleted']}; Drex verdicts normalized: {result['normalized_guardar']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
