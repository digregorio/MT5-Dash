"""Idempotent snapshot importer (zero-loss recovery, Phase 3 / T3.5).

Imports snapshot rows from another ops.sqlite into a destination store,
deduplicated by (timestamp, canonical payload sha256). Dry-run is the
default: nothing is written unless --apply is given. Re-running an import
never duplicates rows.

Usage:
    py -3.14 tools/import_snapshots.py <source.sqlite> [--apply]
"""
import argparse
import hashlib
import sqlite3
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from services.storage.sqlite_store import SQLiteStore, _dumps, _loads


def _canonical_sha(payload_text: str) -> str:
    return hashlib.sha256(_dumps(_loads(payload_text)).encode("utf-8")).hexdigest()


def import_snapshots(source: Path, dest: SQLiteStore, dry_run: bool = True) -> dict:
    src = sqlite3.connect(f"file:{source}?mode=ro", uri=True)
    try:
        rows = src.execute("SELECT id, timestamp, payload FROM snapshots ORDER BY id").fetchall()
    finally:
        src.close()

    existing_rows = dest._rows("SELECT id, timestamp, payload FROM snapshots")
    existing = {(r["timestamp"], _canonical_sha(r["payload"])) for r in existing_rows}
    existing_ids = {r["id"] for r in existing_rows}

    inserted = 0
    duplicates = 0
    id_conflicts = 0
    corrupt = 0
    for row_id, timestamp, payload_text in rows:
        snap = _loads(payload_text)
        if snap is None:
            corrupt += 1
            continue
        key = (timestamp, _canonical_sha(payload_text))
        if key in existing:
            duplicates += 1
            continue
        if row_id in existing_ids:
            id_conflicts += 1
            continue
        existing.add(key)
        existing_ids.add(row_id)
        if not dry_run:
            # Preserve the source id: curve reads order by id DESC, so
            # appending recovered history with fresh ids would plot old
            # points at the recent end.
            account = snap.get("account") or {}
            symbols = ",".join(sorted({
                str(p.get("symbol")) for p in snap.get("positions", [])
                if isinstance(p, dict) and p.get("symbol")
            }))
            dest._write(
                "INSERT INTO snapshots(id, timestamp, account_key, profit, equity, balance, symbols, payload) VALUES (?,?,?,?,?,?,?,?)",
                (row_id, snap.get("timestamp"), account.get("account_key"), snap.get("profit"),
                 snap.get("equity"), snap.get("balance"), symbols, _dumps(snap)),
            )
            inserted += 1
    return {
        "source_rows": len(rows),
        "inserted": inserted,
        "would_insert": (len(rows) - duplicates - id_conflicts - corrupt) if dry_run else inserted,
        "skipped_duplicates": duplicates,
        "skipped_id_conflicts": id_conflicts,
        "skipped_corrupt": corrupt,
        "dry_run": dry_run,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("--dest", type=Path, default=Path("data/ops.sqlite"))
    parser.add_argument("--apply", action="store_true", help="write (default is dry-run)")
    args = parser.parse_args()
    dest = SQLiteStore(args.dest)
    result = import_snapshots(args.source, dest, dry_run=not args.apply)
    print(result)


if __name__ == "__main__":
    main()
