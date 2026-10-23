"""Freeze the release store behind the suite's pinned measurements.

The release store is live and untracked (``data/`` is gitignored) and every
sweep revises prints: the sweep of 23/10 03:10 UTC revised the ``previous`` of
the JP CPI and added the 22/10 print, moving eleven JPY cells of the pinned Top
Setups table between two runs of the same suite (D-27). The suite therefore
reads a versioned snapshot of the store instead of the moving original — the
FXSSI-book pattern (``scripts/snapshot_fxssi_book.py``): ``conftest`` calls
``providers.investing_calendar.freeze_releases`` on
``fixtures/releases_reference/store/``.

Each key's payload is copied verbatim — the event identity and the store's own
``updated_at`` stamps are measurements themselves (the Data Updates Log reads
them) — with one cut: occurrences older than ``--since`` are dropped. The
newest ``--tail`` rows of every key survive the cut whatever their date, so a
retired series still answers its own staleness
(``scorecard_service._row_staleness``), and undated rows survive because no
clock can classify them. Every reader window is shallower than the cut (the
Economic Data pages take the last 24 prints), so the copy answers the pinned
suite exactly as the full history does.

Re-run only as a measured change (register note): this snapshot IS the
measurement basis of the pinned suite.

Usage:
    py scripts/snapshot_release_store.py                     # since 2019-01-01
    py scripts/snapshot_release_store.py --since 2015-01-01  # a deeper cut
"""
from __future__ import annotations

import argparse
import json
import shutil
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from providers import investing_calendar as inv  # noqa: E402 - needs ROOT on sys.path

OUT_DIR = ROOT / "fixtures" / "releases_reference" / "store"
MANIFEST = ROOT / "fixtures" / "releases_reference" / "snapshot.json"


def _row_day(row: dict) -> str:
    return str(row.get("occurrence_time") or row.get("date") or "")[:10]


def _kept(rows: list[dict], since: str, tail: int) -> list[dict]:
    first_kept = len(rows) - tail
    return [
        row for index, row in enumerate(rows)
        if index >= first_kept or not _row_day(row) or _row_day(row) >= since
    ]


def snapshot(since: str, tail: int) -> dict:
    if OUT_DIR.exists():
        shutil.rmtree(OUT_DIR)
    OUT_DIR.mkdir(parents=True)
    files = rows_kept = rows_dropped = 0
    for path in sorted(inv.RELEASES_DIR.glob("*.json")):
        payload = json.loads(path.read_text(encoding="utf-8"))
        rows = payload.get("releases") or []
        kept = _kept(rows, since, tail)
        (OUT_DIR / path.name).write_text(
            json.dumps({**payload, "count": len(kept), "releases": kept},
                       ensure_ascii=False, indent=1) + "\n",
            encoding="utf-8",
        )
        files += 1
        rows_kept += len(kept)
        rows_dropped += len(rows) - len(kept)
    return {
        "source": "data/store/releases (live release store, untracked)",
        "taken_at": datetime.now(tz=timezone.utc).isoformat(),
        "since": since,
        "tail": tail,
        "files": files,
        "rows_kept": rows_kept,
        "rows_dropped": rows_dropped,
        "note": (
            "Verbatim per key (event identity and updated_at stamps preserved); "
            "only occurrences older than `since` are dropped, except each key's "
            "newest `tail` rows and undated rows. Read by the suite through "
            "investing_calendar.freeze_releases (conftest); the harnesses that "
            "measure the live store do not read this snapshot."
        ),
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--since", default="2019-01-01",
                        help="drop occurrences older than this ISO date (default: 2019-01-01)")
    parser.add_argument("--tail", type=int, default=24,
                        help="newest rows of each key kept whatever their date (default: 24)")
    args = parser.parse_args()
    if not inv.RELEASES_DIR.exists():
        raise SystemExit(f"no release store at {inv.RELEASES_DIR}")
    manifest = snapshot(args.since, args.tail)
    MANIFEST.write_text(json.dumps(manifest, ensure_ascii=False, indent=1) + "\n",
                        encoding="utf-8")
    print(f"wrote {OUT_DIR.relative_to(ROOT)} ({manifest['files']} keys, "
          f"{manifest['rows_kept']} rows kept, {manifest['rows_dropped']} dropped, "
          f"since {args.since} + tail {args.tail})")
    print(f"wrote {MANIFEST.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
