"""Backfill legacy history identities transactionally; ambiguous rows stay untouched."""
import argparse
from datetime import datetime
import json
from pathlib import Path
import sqlite3
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))


def backfill(store, *, apply=False):
    report = {"candidates": 0, "migrated": 0, "unresolved": [], "conflicts": []}
    with sqlite3.connect(store.path, timeout=30) as conn:
        conn.execute("BEGIN IMMEDIATE" if apply else "BEGIN")
        for old_id, payload in conn.execute("SELECT trade_id,payload FROM trades").fetchall():
            row = json.loads(payload)
            account = (row.get("account") or {}).get("account_key")
            position = row.get("position_id")
            if not account or not position:
                report["unresolved"].append(old_id)
                continue
            canonical = f"{account}:position:{position}"
            if canonical == old_id:
                continue
            if conn.execute("SELECT 1 FROM trades WHERE trade_id=?", (canonical,)).fetchone():
                report["conflicts"].append(old_id)
                continue
            report["candidates"] += 1
            if apply:
                row["legacy_trade_id"] = old_id
                row["trade_id"] = canonical
                conn.execute("UPDATE trades SET trade_id=?,account_key=?,payload=? WHERE trade_id=?",
                             (canonical, account, json.dumps(row, ensure_ascii=False), old_id))
                report["migrated"] += 1
    return report


def main():
    from services.storage.sqlite_store import SQLiteStore
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    store = SQLiteStore()
    if args.apply:
        backup = store.path.with_name(f"ops_identity_backup_{datetime.now():%Y%m%d-%H%M%S-%f}.sqlite")
        with sqlite3.connect(store.path) as source, sqlite3.connect(backup) as target:
            source.backup(target)
    print(json.dumps(backfill(store, apply=args.apply)))


if __name__ == "__main__":
    main()
