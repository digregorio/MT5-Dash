"""Release persistence job — keeps the investing.com release store current.

Idempotent, offline-friendly, CLI-only (no scheduler daemon):
  py -m jobs.persist_releases             # refresh every mapped indicator
  py -m jobs.persist_releases --only "CPI YoY,PPI YoY"
  py -m jobs.persist_releases --status    # print store coverage and exit

Data path: headless Chrome (page-context capture of investing.com's own
occurrences API — see providers/investing_calendar.py). Events run in small
paced batches so the anti-bot gate is never burst-hit; every capture merges
into data/store/releases/<KEY>.json by (occurrence_time, occurrence_id), so
re-running is always safe and partial success accumulates.
"""
from __future__ import annotations

import argparse
import json
import logging
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

from providers.investing_calendar import EVENT_IDS, all_indicator_specs, load_releases, update_releases

logger = logging.getLogger("persist_releases")
UTC = timezone.utc


def _store_dir() -> Path:
    return Path(os.getenv("STORE_DIR", "data/store")) / "releases"


def coverage() -> dict:
    """Per-indicator store coverage: rows, newest release, its age in days."""
    rows = []
    for key in EVENT_IDS:
        payload = load_releases(key)
        if not payload or not payload["releases"]:
            rows.append({"key": key, "count": 0, "newest": None, "age_days": None})
            continue
        releases = payload["releases"]
        newest = releases[-1]
        age_days = None
        try:
            moment = datetime.fromisoformat(newest["occurrence_time"])
            age_days = round((datetime.now(tz=UTC) - moment).total_seconds() / 86400, 1)
        except (KeyError, ValueError):
            pass
        rows.append({"key": key, "count": len(releases), "newest": newest["occurrence_time"], "age_days": age_days})
    return {"indicators": len(rows), "empty": sum(1 for row in rows if row["count"] == 0), "rows": rows}


def _append_job_log(summary: dict) -> None:
    # 3.3 structured per-key log: reason/keys/mode passthrough; tolerant to CLI call without them.
    reason = summary.get("reason")
    keys = summary.get("keys")
    # normalize keys to list[str] when present
    if keys is not None and not isinstance(keys, list):
        try:
            keys = list(keys)
        except Exception:
            keys = None
    entry: dict[str, object] = {
        "provider": "persist_releases_job",
        "symbol": "macro_releases",
        "capability": "economic_calendar,consensus,forecast",
        "source": "investing.com",
        "record_count": sum(item.get("fetched", 0) for item in summary.get("events", []) if item.get("ok")),
        "stored_rows": sum(item.get("releases", 0) for item in summary.get("events", []) if item.get("ok")),
        "status": "live" if summary.get("ok") else "unavailable",
        "retrieved_at": datetime.now(tz=UTC).isoformat(),
        "observed_at": datetime.now(tz=UTC).isoformat(),
        "warnings": [f"failed:{item['key']}:{item.get('reason')}" for item in summary.get("events", []) if not item.get("ok")],
        "requested": summary.get("requested"),
        "ok": summary.get("ok"),
        "failed": summary.get("failed"),
    }
    if reason is not None:
        entry["reason"] = reason
        entry["mode"] = reason  # alias for log search
    if keys is not None:
        entry["keys"] = keys
    # future regional sweep may pass these; carry through if present
    for extra_key in ("stale_keys", "post_due_keys"):
        if extra_key in summary:
            entry[extra_key] = summary[extra_key]
    log_dir = Path(os.getenv("STORE_DIR", "data/store"))
    log_dir.mkdir(parents=True, exist_ok=True)
    with (log_dir / "ingest_log.jsonl").open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(entry, default=str) + "\n")


def main(argv: list[str] | None = None) -> int:
    # Configured here, not at import: the API imports this module for its
    # refresh worker, and a library must never install root handlers.
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    parser = argparse.ArgumentParser(description="Refresh the investing.com release store")
    parser.add_argument("--only", default="", help="Comma-separated scorecard labels (default: all)")
    parser.add_argument("--status", action="store_true", help="Print store coverage and exit")
    args = parser.parse_args(argv)

    if args.status:
        print(json.dumps(coverage(), indent=2))
        return 0

    keys = [part.strip() for part in args.only.split(",") if part.strip()] or None
    # Validate against every mapped store key (14 US + 64 regional), not just
    # the US set: refreshing one regional key must not require sweeping all 78
    # (D-55). update_releases already accepts either set.
    known = all_indicator_specs()
    unknown = [key for key in (keys or []) if key not in known]
    if unknown:
        parser.error(f"unknown indicator(s): {', '.join(unknown)}; known: {', '.join(known)}")

    summary = update_releases(keys)
    _append_job_log(summary)
    for item in summary["events"]:
        if item.get("ok"):
            logger.info("[OK] %s fetched=%s stored=%s", item["key"], item.get("fetched"), item.get("releases"))
        else:
            logger.warning("[SKIP] %s %s", item["key"], item.get("reason"))
    logger.info("done: %s ok, %s failed of %s", summary["ok"], summary["failed"], summary["requested"])
    return 0 if summary["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
