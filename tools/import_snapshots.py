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

    inserted = 0
    duplicates = 0
    reallocated = 0
    corrupt = 0
    virtual_keys: set = set()
    virtual_ids: set = set()
    max_row = dest._rows("SELECT COALESCE(MAX(id), 0) AS m FROM snapshots")
    dest_max = int(max_row[0]["m"]) if max_row else 0
    source_max = int(rows[-1][0]) if rows else 0
    # Allocate reallocated ids above BOTH lineages' maxima, so a reallocation
    # can never occupy the next source id and cascade.
    next_free_id = max(dest_max, source_max) + 1
    for row_id, timestamp, payload_text in rows:
        snap = _loads(payload_text)
        if snap is None:
            corrupt += 1
            continue
        # Per-timestamp dedupe query: never loads the whole destination
        # payload set into memory (it grows without bound under keep=0).
        key = (timestamp, _canonical_sha(payload_text))
        if key in virtual_keys:
            duplicates += 1
            continue
        same_ts = dest._rows(
            "SELECT payload FROM snapshots WHERE timestamp = ?", (timestamp,)
        )
        if any(_canonical_sha(r["payload"]) == key[1] for r in same_ts):
            duplicates += 1
            continue
        id_taken = row_id in virtual_ids or bool(
            dest._rows("SELECT 1 FROM snapshots WHERE id = ?", (row_id,))
        )
        virtual_keys.add(key)
        if id_taken:
            # Zero-loss: a conflicting id with different content is
            # reallocated a fresh id above the destination maximum (never
            # silently dropped, and never cascading into the next source
            # ids). Its curve position follows the new id — acceptable for
            # foreign-lineage sources; same-lineage recovery preserves ids.
            allocated = next_free_id
            next_free_id += 1
            virtual_ids.add(allocated)
            reallocated += 1
        else:
            allocated = row_id
            virtual_ids.add(allocated)
        if not dry_run:
            account = snap.get("account") or {}
            symbols = ",".join(sorted({
                str(p.get("symbol")) for p in snap.get("positions", [])
                if isinstance(p, dict) and p.get("symbol")
            }))
            dest._write(
                "INSERT INTO snapshots(id, timestamp, account_key, profit, equity, balance, symbols, payload) VALUES (?,?,?,?,?,?,?,?)",
                (allocated, snap.get("timestamp"), account.get("account_key"), snap.get("profit"),
                 snap.get("equity"), snap.get("balance"), symbols, _dumps(snap)),
            )
            inserted += 1
    return {
        "source_rows": len(rows),
        "inserted": inserted,
        "would_insert": (len(rows) - duplicates - corrupt) if dry_run else inserted,
        "reallocated_ids": reallocated,
        "skipped_duplicates": duplicates,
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
