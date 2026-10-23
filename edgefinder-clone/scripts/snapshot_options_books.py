"""Freeze one put/call book per options proxy for the live harnesses.

The listed-options crowd of the 31 ``config.OPTIONS_PROXY_MAP`` symbols reads
the worker's collected chain volumes (``data/store/pcr_history``), and the
worker merges the chain's intraday point into that store: two harness runs an
hour apart could flip one crowd cell (D-12, D-45). This script freezes the
stored books into ``fixtures/crowd_reference/options_books.json``;
``api.options_service.freeze_options_books`` serves that snapshot to the live
harnesses (``scripts/tools/top_setups_diff.py --live``,
``scripts/audit_asset_scorecard_parity.py``), so a measured count only moves
when the code moves — the same discipline as
``scripts/snapshot_fxssi_book.py`` for the retail book.

Usage::

    py scripts/snapshot_options_books.py            # write the fixture
    py scripts/snapshot_options_books.py --print    # stdout only
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import config  # noqa: E402
from data import history as history_store  # noqa: E402

OUT = ROOT / "fixtures" / "crowd_reference" / "options_books.json"

# The row fields the crowd path reads; collection metadata (expirations, the
# proxy's environment) stays out so the snapshot is a pure book.
_ROW_FIELDS = ("date", "put_volume", "call_volume", "status")


def _symbols() -> list[str]:
    """Every symbol that can serve an options book: the proxy map plus whatever
    the store collected under a calibrated name (XAUUSD, USOIL, SPY, GLD)."""
    stored = {path.stem.upper() for path in (ROOT / "data" / "store" / "pcr_history").glob("*.json")}
    return sorted({*config.OPTIONS_PROXY_MAP, *stored})


def build() -> dict:
    books = {}
    for symbol in _symbols():
        rows = history_store.load_pcr_series(symbol)
        if not rows:
            continue
        books[symbol] = {
            "proxy": config.OPTIONS_PROXY_MAP.get(symbol, symbol),
            "rows": [{field: row.get(field) for field in _ROW_FIELDS} for row in rows],
        }
    if not books:
        raise SystemExit("the pcr store holds no book to freeze")
    return {
        "contract": "crowd-options-books/v1",
        "captured_at": datetime.now(tz=timezone.utc).isoformat(),
        "source": "data/store/pcr_history (the worker's collected option-chain put/call volumes)",
        "books": books,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--print", action="store_true", help="stdout only; do not write the fixture")
    args = parser.parse_args()
    payload = build()
    text = json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
    if args.print:
        print(text)
        return 0
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(text, encoding="utf-8")
    rows = sum(len(entry["rows"]) for entry in payload["books"].values())
    print(f"wrote {OUT.relative_to(ROOT)}: {len(payload['books'])} books, {rows} sessions")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
