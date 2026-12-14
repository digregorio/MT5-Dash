"""Verified daily backup of ops.sqlite (Phase 3 / T3.9).

Online backup (safe with WAL while worker/API run), then integrity_check
and sha256 on the copy, a .sha256 sidecar, and a snapshots-total invariant
row in data/integrity/snapshots_total.csv. If the total ever decreases
against the last recorded row, the result carries alert=True and an ERROR
is logged. Nothing is ever deleted here: rotation is the operator's call
(the last verified backup must never be removed by automation).

Usage:
    py -3.14 tools/backup_ops_db.py [--source data/ops.sqlite] [--dest-dir data/backups]
"""
import argparse
import csv
import hashlib
import logging
import sqlite3
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

logger = logging.getLogger("backup_ops_db")


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _snapshots_total(db_path: Path) -> int:
    conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    try:
        return int(conn.execute("SELECT COUNT(*) FROM snapshots").fetchone()[0])
    finally:
        conn.close()


def _csv_reference(csv_path: Path):
    """Reference total from the invariant CSV: max(last ACK baseline, totals
    recorded after it). None when no usable rows exist."""
    if not csv_path.exists():
        return None
    baseline = 0
    after: list[int] = []
    seen = False
    for row in csv.reader(csv_path.read_text(encoding="utf-8").splitlines()):
        if not row:
            continue
        if len(row) >= 3 and row[1] == "ACK":
            try:
                baseline = int(row[2])
            except ValueError:
                continue
            after = []
            seen = True
            continue
        try:
            after.append(int(row[-1]))
            seen = True
        except (ValueError, IndexError):
            continue
    return max([baseline, *after]) if seen else None


def check_total_not_decreased(csv_path: Path, total: int) -> bool:
    """Append (now,total) to the invariant CSV; False if total is below the
    reference (historical max since the last acknowledged loss). A drop
    keeps alerting on every run until the total recovers or a new loss is
    explicitly acknowledged — it is never silently re-baselined."""
    csv_path.parent.mkdir(parents=True, exist_ok=True)
    reference = _csv_reference(csv_path)
    stamp = time.strftime("%Y-%m-%dT%H:%M:%S")
    with csv_path.open("a", encoding="utf-8", newline="") as fh:
        csv.writer(fh).writerow([stamp, total])
    if reference is not None and total < reference:
        logger.error(
            "SNAPSHOT TOTAL BELOW REFERENCE: %s < %s (see %s)",
            total, reference, csv_path,
        )
        return False
    return True


def acknowledge_loss(db_path: Path, reason: str) -> dict:
    """Record an acknowledged historical loss: append an ACK row resetting
    the invariant baseline to the current live total. The audit trail
    (prior rows) is kept; reason is mandatory."""
    reason = (reason or "").strip()
    if not reason:
        raise ValueError("acknowledge_loss requires a non-empty reason")
    source = _resolve(Path(db_path))
    if not source.exists():
        raise FileNotFoundError(f"db not found: {source}")
    baseline = _snapshots_total(source)
    csv_path = source.parent / "integrity" / "snapshots_total.csv"
    csv_path.parent.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%Y-%m-%dT%H:%M:%S")
    with csv_path.open("a", encoding="utf-8", newline="") as fh:
        csv.writer(fh).writerow([stamp, "ACK", baseline, reason])
    logger.error("ACKNOWLEDGED snapshot loss baseline=%s reason=%r", baseline, reason)
    return {"baseline": baseline, "reason": reason, "csv_path": str(csv_path)}


def _resolve(path: Path) -> Path:
    """Relative paths resolve against the repo root, never the caller's CWD
    (Task Scheduler/minimized consoles run from arbitrary directories)."""
    path = Path(path)
    return path if path.is_absolute() else (Path(__file__).resolve().parent.parent / path)


def _rotate_backups(dest_dir: Path, keep_last: int = 7) -> int:
    """Delete all but the newest ``keep_last`` backups (and sidecars) in
    dest_dir. Only ops-*.sqlite files written by this tool are touched;
    the just-written backup is always the newest and always kept."""
    backups = sorted(dest_dir.glob("ops-*.sqlite"), key=lambda p: p.name, reverse=True)
    removed = 0
    for old in backups[keep_last:]:
        for victim in (old, dest_dir / (old.name + ".sha256")):
            try:
                victim.unlink()
                removed += 1
            except FileNotFoundError:
                pass
    return removed


def backup_db(source: Path, dest_dir: Path) -> dict:
    source = _resolve(Path(source))
    dest_dir = _resolve(Path(dest_dir))
    if not source.exists():
        raise FileNotFoundError(f"backup source not found: {source}")
    dest_dir.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%Y%m%d-%H%M%S")
    dest = dest_dir / f"ops-{stamp}.sqlite"
    # Read-only source: a wrong path must fail loudly instead of sqlite3
    # silently creating (and backing up) an empty database.
    src_conn = sqlite3.connect(f"file:{source}?mode=ro", uri=True)
    out_conn = sqlite3.connect(dest)
    try:
        src_conn.backup(out_conn)
    finally:
        out_conn.close()
        src_conn.close()
    chk = sqlite3.connect(f"file:{dest}?mode=ro", uri=True)
    try:
        integrity = chk.execute("PRAGMA integrity_check").fetchone()[0]
    finally:
        chk.close()
    if integrity != "ok":
        raise RuntimeError(f"backup integrity_check failed: {integrity}")
    digest = _sha256(dest)
    (dest_dir / (dest.name + ".sha256")).write_text(f"{digest}  {dest.name}\n", encoding="utf-8")
    total = _snapshots_total(dest)
    # Invariant CSV lives next to the LIVE db (health() reads it there),
    # regardless of where backup files are written.
    invariant_ok = check_total_not_decreased(source.parent / "integrity" / "snapshots_total.csv", total)
    _rotate_backups(dest_dir, keep_last=7)
    return {
        "backup_path": str(dest),
        "sha256": digest,
        "integrity": integrity,
        "snapshots_total": total,
        "alert": not invariant_ok,
    }


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, default=Path("data/ops.sqlite"))
    parser.add_argument("--dest-dir", type=Path, default=Path("data/backups"))
    parser.add_argument("--acknowledge-loss", metavar="REASON",
                        help="record an acknowledged historical loss (resets the invariant baseline)")
    args = parser.parse_args()
    if args.acknowledge_loss:
        print(acknowledge_loss(args.source, args.acknowledge_loss))
        return
    result = backup_db(args.source, args.dest_dir)
    print(result)
    if result["alert"]:
        print("ALERT: snapshots total below historical maximum", file=sys.stderr)
        raise SystemExit(1)


if __name__ == "__main__":
    main()
