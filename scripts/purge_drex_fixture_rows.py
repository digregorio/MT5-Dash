"""Export and optionally remove Drex fixture decisions from operations SQLite."""
from __future__ import annotations

import argparse
from datetime import datetime
import json
from pathlib import Path
import sqlite3
import sys


FIXTURE_IDEA_ID = "id-1"


def purge(db_path: Path, export_dir: Path, *, apply: bool = False) -> dict:
    """Report fixture rows; when applying, export all columns before deleting."""
    db_path = Path(db_path)
    export_dir = Path(export_dir)
    with sqlite3.connect(db_path) as conn:
        conn.row_factory = sqlite3.Row
        conn.execute("BEGIN")
        rows = conn.execute(
            "SELECT * FROM drex_decisions WHERE idea_id = ?",
            (FIXTURE_IDEA_ID,),
        ).fetchall()
        report = {"matched": len(rows), "deleted": 0, "export": None}
        if apply:
            export_path = export_dir / f"drex_fixture_rows_{datetime.now():%Y%m%d-%H%M%S}.json"
            export_dir.mkdir(parents=True, exist_ok=True)
            export_path.write_text(
                json.dumps([dict(row) for row in rows], ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
            deleted = conn.execute(
                "DELETE FROM drex_decisions WHERE idea_id = ?",
                (FIXTURE_IDEA_ID,),
            ).rowcount
            report.update(deleted=deleted, export=str(export_path))
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true", help="export and delete fixture rows")
    args = parser.parse_args()
    from config import DATA_DIR

    print(json.dumps(purge(DATA_DIR / "ops.sqlite", DATA_DIR / "forensic", apply=args.apply)))


if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
    main()
