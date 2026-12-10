"""Dry-run by default; opt-in, read-only MT5 economics collection."""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from services.mt5_economics import collect_economics, validate_report


FORENSICS_ROOT = Path(__file__).resolve().parents[1] / "docs" / "forensics"
DEFAULT_CANDIDATES = (
    "USDJPY", "EURJPY", "EURCHF", "EURUSD", "GBPUSD", "AUDUSD", "XAUUSD",
    "JP225", "JPN225", "HK50", "GER40", "UK100", "AUS200", "US30", "US100",
    "US500", "EU50", "FRA40", "SWI20", "USOIL", "WTI", "SILVER", "BTCUSD", "ETHUSD",
)


def _load_mt5_adapter():
    import MetaTrader5 as mt5  # lazy import: never reached by dry-run
    return mt5


def _output_directory(value):
    root = Path(FORENSICS_ROOT).resolve()
    output = Path(value).resolve()
    try:
        output.relative_to(root)
    except ValueError:
        return None
    return output


def main(argv=None, adapter_factory=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--collect", action="store_true", help="actually call the read-only MT5 adapter")
    parser.add_argument("--account", type=int, help="required login for the authorized account")
    parser.add_argument("--symbols", help="comma-separated subset of the default candidate matrix")
    parser.add_argument("--out", default=str(FORENSICS_ROOT), help="output directory inside docs/forensics")
    args = parser.parse_args(argv)

    if not args.collect:
        print("DRY-RUN: no MT5 import, session or file write")
        print("Candidates:", ",".join(DEFAULT_CANDIDATES))
        return 0
    if args.account is None:
        parser.error("--account is required with --collect")

    output = _output_directory(args.out)
    if output is None:
        print("Output must resolve inside docs/forensics")
        return 2

    candidates = tuple(item.strip() for item in args.symbols.split(",") if item.strip()) if args.symbols else DEFAULT_CANDIDATES
    try:
        adapter = adapter_factory() if adapter_factory is not None else _load_mt5_adapter()
        if not adapter.initialize():
            return 1
        collected_utc = datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")
        script_sha256 = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
        report = collect_economics(
            adapter,
            account_login=args.account,
            candidates=candidates,
            collected_utc=collected_utc,
            script_sha256=script_sha256,
        )
    except ImportError:
        print("MetaTrader5 is unavailable")
        return 1
    except (ValueError, PermissionError) as exc:
        print(str(exc))
        return 2

    try:
        validate_report(report)
    except (TypeError, ValueError) as exc:
        print(f"Schema validation failed: {exc}")
        return 4

    output.mkdir(parents=True, exist_ok=True)
    server = re.sub(r"[^A-Za-z0-9]+", "-", report["account"]["server"]).strip("-").lower() or "unknown"
    path = output / f"{collected_utc[:10]}-mt5-economics-{server}.json"
    path.write_text(json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    counts = {}
    for record in report["records"]:
        counts[record["status"]] = counts.get(record["status"], 0) + 1
    print(f"Wrote {path}; status={counts}; not_measured={len(report['not_measured'])}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
