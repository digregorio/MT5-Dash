"""Explicit selective maintenance; run with --dry-run before application."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import re
import sqlite3
import tempfile

import config
from services.storage.sqlite_store import get_store


def _atomic_replace(path: Path, contents: bytes) -> None:
    """Stage only sanitized bytes beside the target, never an original backup."""
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp", delete=False) as f:
            temporary = Path(f.name)
            f.write(contents)
            f.flush()
            os.fsync(f.fileno())
        os.replace(temporary, path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def _report_without_removed(store, report: dict, names: list[str]) -> dict:
    """Rebuild known legacy AI aggregates in their original publication window."""
    if (not isinstance(report, dict) or not isinstance(report.get("window"), dict)
            or not isinstance(report.get("ai"), dict)
            or set(report["ai"]) - {"reviews", "by_version"}
            or "groups" not in report):
        raise ValueError("unknown weekly report schema; original retained")
    since = store._review_epoch(report["window"].get("since"))
    until = store._review_epoch(report.get("generated_at"))
    if since is None or until is None or since > until:
        raise ValueError("unknown publication window; original retained")
    marks = ",".join("?" for _ in names)
    with sqlite3.connect(store.path) as conn:
        conn.row_factory = sqlite3.Row
        rows = conn.execute(f"""SELECT COALESCE(prompt_version,'?') version, COUNT(*) total,
            SUM(status='valid') valid, SUM(status='invalid') invalid,
            SUM(status LIKE 'error%') failed, SUM(COALESCE(tokens,0)) tokens_total,
            AVG(CASE WHEN status='valid' THEN latency_ms END) latency_ms_avg
            FROM ict_ai_reviews WHERE created_at_epoch>=? AND created_at_epoch<=?
            AND lower(trim(model)) NOT IN ({marks}) GROUP BY COALESCE(prompt_version,'?')""",
            (since, until, *names)).fetchall()
    versions = {}
    for row in rows:
        stats = {key: row[key] for key in ("total", "valid", "invalid", "failed", "tokens_total")}
        stats["invalid_rate"] = round(row["invalid"] / row["total"], 4)
        stats["latency_ms_avg"] = round(row["latency_ms_avg"]) if row["latency_ms_avg"] is not None else None
        versions[row["version"]] = stats
    return {**report, "ai": {"reviews": sum(r["total"] for r in rows), "by_version": versions}}


def cleanup_derived(store, names: list[str], *, dry_run: bool) -> dict:
    """Touch only dedicated AI status/logs and the known AI part of reports."""
    result = {"derived": [], "unhandled": []}
    report_paths = sorted((Path(config.DATA_DIR) / "ict").glob("weekly-report-*.json"))
    reports = [(str(path), path) for path in report_paths]
    stored = store.get_value("ict_weekly_report", None)
    if stored is not None:
        reports.append(("kv:ict_weekly_report", None))
    for label, path in reports:
        try:
            original = path.read_bytes() if path is not None else None
            report = json.loads(original.decode("utf-8")) if path is not None else stored
            updated = _report_without_removed(store, report, names)
            changed = updated != report
            result["derived"].append({"path": label, "changed": changed,
                "reviews_before": report["ai"].get("reviews"), "reviews_after": updated["ai"]["reviews"]})
            if changed and not dry_run:
                if path is not None:
                    _atomic_replace(path, (json.dumps(updated, ensure_ascii=False) + "\n").encode("utf-8"))
                else:
                    store.set_value("ict_weekly_report", updated)
        except (ValueError, TypeError, KeyError, OSError) as exc:
            result["unhandled"].append({"path": label, "reason": str(exc)})
    # Status is a disposable worker snapshot, not review or market history.
    status = store.get_value("ict_ai_reviewer_status", None)
    reset = status is not None
    result["derived"].append({"path": "kv:ict_ai_reviewer_status", "changed": reset})
    if reset and not dry_run:
        store.set_value("ict_ai_reviewer_status", None)

    # Match complete authorized IDs, never a vendor prefix or an arbitrary word.
    removed = re.compile(rb"(?<![\w/.-])(?:" + b"|".join(re.escape(n.encode()) for n in names) + rb")(?![\w/.-])", re.I)
    for path in sorted(Path("logs").glob("ict_ai*.log*")):
        if not path.is_file():
            continue
        try:
            original = path.read_bytes()
            records = []
            for line in original.splitlines(keepends=True):
                if records and line[:1] in (b" ", b"\t"):
                    records[-1] += line
                else:
                    records.append(line)
            kept = [record for record in records if not removed.search(record)]
            updated = b"".join(kept)
            result["derived"].append({"path": str(path), "changed": updated != original,
                "records_before": len(records), "records_after": len(kept),
                "records_removed": len(records) - len(kept)})
            if updated != original and not dry_run:
                _atomic_replace(path, updated)
        except OSError as exc:
            result["unhandled"].append({"path": str(path), "reason": str(exc)})
    result["log_scope"] = "Only explicit authorized model IDs are attributable; anonymous peer records are retained."
    return result


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Maintain explicit retired ICT AI arms")
    actions = parser.add_mutually_exclusive_group(required=True)
    actions.add_argument("--retire-abandoned", action="store_true",
                        help="delete only config.ICT_AI_RETIRED_MODELS and normalize Drex 'guardar'")
    actions.add_argument("--remove-underperformers", action="store_true",
                         help="remove only the explicitly withdrawn models, without normalizing other history")
    parser.add_argument("--dry-run", action="store_true", help="inventory only; no deletions or tombstones")
    args = parser.parse_args(argv)
    names = config.ICT_AI_REMOVED_MODELS if args.remove_underperformers else config.ICT_AI_RETIRED_MODELS
    store = get_store()
    result = store.retire_ai_review_models(names, normalize_verdicts=not args.remove_underperformers,
                                          dry_run=args.dry_run)
    if args.remove_underperformers:
        result.update(cleanup_derived(store, list(names), dry_run=args.dry_run))
    print(json.dumps(result, ensure_ascii=True, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
