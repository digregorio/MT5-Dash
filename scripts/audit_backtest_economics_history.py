"""Read-only inventory of non-USD backtest history since 2025-12-25.

Only explicit files below the supplied audit root are inspected. The default
root is this worktree; production paths from config/environment are never used.
"""
from __future__ import annotations

import argparse
from collections import Counter
from contextlib import closing
from datetime import date, datetime
import json
from pathlib import Path
import sqlite3
from typing import Any, Iterable, Mapping


CUTOFF = "2025-12-25"
_EXCLUDED = {"legacy_unverified", "blocked", "failed", "error"}
_SQLITE_SUFFIXES = {".db", ".sqlite", ".sqlite3"}


class _NoBacktestHistory(ValueError):
    pass


def _field(run: Mapping[str, Any], name: str) -> Any:
    if name in run:
        return run[name]
    for nested_name in ("result", "report"):
        nested = run.get(nested_name)
        if isinstance(nested, Mapping) and name in nested:
            return nested[name]
    return None


def _created_date(value: Any) -> date | None:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        return datetime.fromisoformat(value.strip().replace("Z", "+00:00")).date()
    except ValueError:
        return None


def _profit_currency(run: Mapping[str, Any]) -> str | None:
    containers = [run]
    for name in ("symbol_info_snapshot", "economics_snapshot"):
        snapshot = _field(run, name)
        if isinstance(snapshot, Mapping):
            containers.insert(0, snapshot)
    for container in containers:
        for name in ("currency_profit", "profit_currency"):
            value = container.get(name)
            if isinstance(value, str) and value.strip():
                return value.strip().upper()
    # Six-letter FX/metal/crypto symbols carry an explicit quote currency.
    # Indices and suffixed symbols remain unknown instead of being guessed.
    symbol = str(_field(run, "symbol") or "").strip().upper()
    if len(symbol) == 6 and symbol.isalpha():
        return symbol[-3:]
    return None


def _unit(run: Mapping[str, Any]) -> str:
    value = _field(run, "unit")
    if value is not None and str(value).strip():
        return str(value).strip()
    # BacktestReportService's JSON schema predates explicit units but declares
    # its monetary aggregate. Other envelopes retain the matrix's R default.
    return "money" if "total_pnl_usd" in run else "R"


def _classification(run: Mapping[str, Any], unit: str) -> str:
    basis = _field(run, "economics_basis")
    if basis in {"blocked", "legacy_unverified"}:
        return basis
    if _field(run, "status") == "failed":
        return "failed"
    if _field(run, "error"):
        return "error"
    if unit == "R":
        return "R"
    if basis == "verified_metadata":
        return "verified_metadata"
    return "legacy_unverified"


def audit_runs(runs: Iterable[Mapping[str, Any]], *, since: str = CUTOFF) -> dict[str, Any]:
    """Classify in-scope runs without changing the input records.

    The cutoff is inclusive. Non-USD means observed profit currency, or the
    explicit quote of a six-letter symbol; unknown currencies are limitations.
    """
    cutoff = date.fromisoformat(since)
    audited: list[dict[str, Any]] = []
    counts: Counter[str] = Counter()
    exclusions: Counter[str] = Counter()
    limits: Counter[str] = Counter()
    total_scanned = 0

    for run in runs:
        total_scanned += 1
        created_at = _field(run, "created_at")
        created = _created_date(created_at)
        if created is None:
            limits["invalid_or_missing_created_at"] += 1
            continue
        if created < cutoff:
            continue
        currency = _profit_currency(run)
        if currency is None:
            limits["unknown_profit_currency"] += 1
            continue
        if currency == "USD":
            continue

        unit = _unit(run)
        classification = _classification(run, unit)
        excluded = classification in _EXCLUDED
        item = {
            "run_id": str(_field(run, "run_id") or _field(run, "id") or ""),
            "symbol": str(_field(run, "symbol") or ""),
            "created_at": str(created_at),
            "unit": unit,
            "profit_currency": currency,
            "classification": classification,
            "excluded": excluded,
        }
        source = run.get("_audit_source")
        if source:
            item["source"] = source
        for name in ("economics_basis", "status", "error"):
            value = _field(run, name)
            if value is not None:
                item[name] = value
        audited.append(item)
        counts[classification] += 1
        if excluded:
            exclusions[classification] += 1

    return {
        "since": since,
        "total_scanned": total_scanned,
        "total_in_scope": len(audited),
        "counts": dict(counts),
        "exclusions": dict(exclusions),
        "limits": dict(limits),
        "runs": audited,
        "conflicts": [],
    }


def _deduplicate_summary(summary: Mapping[str, Any]) -> dict[str, Any]:
    """Deduplicate matching states and fail closed on run_id conflicts."""
    groups: list[list[dict[str, Any]]] = []
    by_identity: dict[str, list[dict[str, Any]]] = {}
    for item in summary["runs"]:
        identity = item["run_id"]
        if identity and identity in by_identity:
            by_identity[identity].append(item)
            continue
        group = [item]
        groups.append(group)
        if identity:
            by_identity[identity] = group

    runs: list[dict[str, Any]] = []
    conflicts: list[dict[str, Any]] = []
    for copies in groups:
        states = {(copy["classification"], copy["unit"]) for copy in copies}
        if len(states) > 1:
            detail_fields = (
                "source", "unit", "classification", "economics_basis",
                "status", "error", "excluded",
            )
            conflicts.append({
                "run_id": copies[0]["run_id"],
                "reason": "classification_or_unit_mismatch",
                "excluded": True,
                "copies": [
                    {name: copy[name] for name in detail_fields if name in copy}
                    for copy in copies
                ],
            })
            continue
        representative = dict(copies[0])
        if len(copies) > 1:
            representative["duplicate_count"] = len(copies)
            sources = [copy["source"] for copy in copies if copy.get("source")]
            if sources:
                representative["sources"] = sources
        runs.append(representative)

    counts: Counter[str] = Counter(run["classification"] for run in runs)
    exclusions: Counter[str] = Counter(
        run["classification"] for run in runs if run["excluded"]
    )
    if conflicts:
        counts["conflicting_run_id"] = len(conflicts)
        exclusions["conflicting_run_id"] = len(conflicts)
    limits = dict(summary["limits"])
    if conflicts:
        limits["conflicting_run_ids"] = len(conflicts)
    return {
        **summary,
        "total_in_scope": len(runs) + len(conflicts),
        "counts": dict(counts),
        "exclusions": dict(exclusions),
        "limits": limits,
        "runs": runs,
        "conflicts": conflicts,
    }


def _json_runs(path: Path) -> list[dict[str, Any]]:
    document = json.loads(path.read_text(encoding="utf-8"))
    if isinstance(document, dict) and isinstance(document.get("runs"), list):
        records = document["runs"]
    elif isinstance(document, list):
        records = document
    elif (isinstance(document, dict)
          and document.get("symbol")
          and document.get("created_at")
          and (document.get("run_id") or document.get("id"))):
        records = [document]
    else:
        raise _NoBacktestHistory("JSON does not contain backtest runs")
    return [dict(record) for record in records if isinstance(record, Mapping)]


def _sqlite_runs(path: Path) -> list[dict[str, Any]]:
    uri = f"{path.resolve().as_uri()}?mode=ro"
    with closing(sqlite3.connect(uri, uri=True)) as connection:
        connection.execute("PRAGMA query_only=ON")
        tables = {
            row[0] for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            )
        }
        if "backtest_runs" not in tables and "kv" not in tables:
            raise _NoBacktestHistory("SQLite has no backtest tables")

        records: list[dict[str, Any]] = []
        if "backtest_runs" in tables:
            for (payload,) in connection.execute("SELECT payload FROM backtest_runs"):
                record = json.loads(payload)
                if isinstance(record, dict):
                    records.append(record)
        if "kv" in tables:
            rows = list(connection.execute(
                "SELECT key, value FROM kv WHERE key LIKE 'backtest_run:%'"
            ))
            if "backtest_runs" not in tables and not rows:
                raise _NoBacktestHistory("SQLite kv has no backtest runs")
            for key, payload in rows:
                record = json.loads(payload)
                if not isinstance(record, dict):
                    continue
                record = dict(record)
                record.setdefault("run_id", key.split(":", 1)[1])
                records.append(record)
        return records


def _relative(path: Path, root: Path) -> str:
    return path.relative_to(root).as_posix()


def audit_available_history(root: Path | str, *, since: str = CUTOFF) -> dict[str, Any]:
    """Audit conventional history files below *root*, never production state."""
    root = Path(root).resolve()
    data = root / "data"
    sqlite_paths = sorted(
        path for path in data.rglob("*")
        if path.is_file() and path.suffix.lower() in _SQLITE_SUFFIXES
    ) if data.is_dir() else []
    json_paths = sorted(
        (data / "backtest_reports").glob("*.json")
    ) if (data / "backtest_reports").is_dir() else []
    candidates = [*(("sqlite", path) for path in sqlite_paths),
                  *(("json", path) for path in json_paths)]

    if not candidates:
        summary = audit_runs([], since=since)
        summary.update({
            "total_scanned": None,
            "total_in_scope": None,
            "counts": {},
            "exclusions": {},
            "limits": {"no_sources": 1},
            "sources": [],
        })
        return summary

    records: list[dict[str, Any]] = []
    sources: list[dict[str, Any]] = []
    source_limits: Counter[str] = Counter()
    loaded_sources = 0
    for kind, path in candidates:
        source = {"path": _relative(path, root), "format": kind}
        try:
            loaded = _sqlite_runs(path) if kind == "sqlite" else _json_runs(path)
        except _NoBacktestHistory:
            source["status"] = "unavailable"
            source_limits["sources_without_backtest_history"] += 1
        except (OSError, ValueError, sqlite3.Error) as exc:
            source["status"] = "error"
            source["error"] = str(exc)
            source_limits["unreadable_sources"] += 1
        else:
            source["status"] = "ok"
            source["records"] = len(loaded)
            for record in loaded:
                records.append({**record, "_audit_source": source["path"]})
            loaded_sources += 1
        sources.append(source)

    if loaded_sources == 0:
        summary = audit_runs([], since=since)
        summary.update({
            "total_scanned": None,
            "total_in_scope": None,
            "counts": {},
            "exclusions": {},
            "limits": dict(source_limits),
        })
    else:
        # Classify every copy before deduplication: source order must never
        # conceal a conflicting economic state or unit.
        summary = _deduplicate_summary(audit_runs(records, since=since))
        for code, count in source_limits.items():
            summary["limits"][code] = summary["limits"].get(code, 0) + count
    summary["sources"] = sources
    return summary


def _render_markdown(summary: Mapping[str, Any]) -> str:
    total = summary["total_in_scope"]
    lines = [
        "# Inventário histórico G2 — economia de backtests",
        "",
        f"Recorte inclusivo: runs não-USD desde **{summary['since']}**.",
        "Auditoria somente de leitura; nenhum banco ou histórico foi alterado.",
        "",
        "## Resumo",
        "",
        f"- Runs examinados: **{summary['total_scanned'] if summary['total_scanned'] is not None else 'indisponível'}**.",
        f"- Runs não-USD no recorte: **{total if total is not None else 'indisponível'}**.",
        "- Runs em `R` permanecem separados; `blocked` e `legacy_unverified` são excluídos.",
        "- `verified_metadata` é preservado, nunca rebaixado retroativamente.",
        "",
        "## Fontes disponíveis na raiz auditada",
        "",
    ]
    if summary["sources"]:
        lines.extend(["| Fonte | Formato | Estado | Registros |", "|---|---|---|---:|"])
        for source in summary["sources"]:
            lines.append(
                f"| `{source['path']}` | {source['format']} | {source['status']} "
                f"| {source.get('records', '—')} |"
            )
    else:
        lines.append("Nenhuma fonte de histórico disponível; isso é um limite, não universo zero.")

    lines.extend(["", "## Classificações e exclusões", ""])
    if summary["counts"]:
        lines.extend(["| Classificação | Runs | Excluídos |", "|---|---:|---:|"])
        for classification, count in summary["counts"].items():
            lines.append(
                f"| `{classification}` | {count} "
                f"| {summary['exclusions'].get(classification, 0)} |"
            )
    elif total is None:
        lines.append("Contagens indisponíveis por ausência de fonte legível de histórico.")
    else:
        lines.append("Nenhum run não-USD no recorte das fontes legíveis.")

    lines.extend(["", "## Limites", ""])
    if summary["limits"]:
        for code, count in summary["limits"].items():
            lines.append(f"- `{code}`: {count}.")
    else:
        lines.append("Nenhum limite adicional detectado nas fontes examinadas.")

    lines.extend(["", "## Runs no recorte", ""])
    if summary["runs"]:
        lines.extend([
            "| Run | Símbolo | Criado em | Unidade | Moeda de lucro | Classificação | Excluído |",
            "|---|---|---|---|---|---|---|",
        ])
        for run in summary["runs"]:
            lines.append(
                f"| `{run['run_id']}` | {run['symbol']} | {run['created_at']} "
                f"| {run['unit']} | {run['profit_currency']} "
                f"| `{run['classification']}` | {'sim' if run['excluded'] else 'não'} |"
            )
    elif total is None:
        lines.append("Inventário de runs indisponível; não inferir zero.")
    else:
        lines.append("Nenhum run no recorte.")
    lines.append("")
    return "\n".join(lines)


def write_history_report(
    summary: Mapping[str, Any], root: Path | str, output: Path | str,
) -> Path:
    """Write an explicitly requested Markdown report below docs/forensics only."""
    root = Path(root).resolve()
    destination = Path(output)
    if not destination.is_absolute():
        destination = root / destination
    destination = destination.resolve()
    forensics = (root / "docs" / "forensics").resolve()
    if not destination.is_relative_to(forensics) or destination.suffix.lower() != ".md":
        raise ValueError("history report must be a Markdown file below docs/forensics")
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(_render_markdown(summary), encoding="utf-8")
    return destination


def main(argv: list[str] | None = None) -> int:
    default_root = Path(__file__).resolve().parent.parent
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=default_root,
                        help="audit root; defaults to this worktree")
    parser.add_argument("--since", default=CUTOFF, help="inclusive ISO date cutoff")
    parser.add_argument("--output", help="optional Markdown below docs/forensics/")
    args = parser.parse_args(argv)
    summary = audit_available_history(args.root, since=args.since)
    if args.output:
        destination = write_history_report(summary, args.root, args.output)
        summary["report"] = _relative(destination, Path(args.root).resolve())
    print(json.dumps(summary, ensure_ascii=False, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
