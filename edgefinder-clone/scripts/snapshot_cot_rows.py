"""Freeze the CFTC rows behind the reference snapshot for the parity test.

The parity test must not touch the network, but it also must not invent numbers:
this script stores the real CFTC Legacy Futures-Only rows the reference snapshot
describes (report 2026-10-13 back 20 weeks) so
``tests/test_cot_reference_parity.py`` can recompute the pages from source data
and still run offline.
"""
from __future__ import annotations

import json
from pathlib import Path

from providers.cot import CotAdapter, REFERENCE_COT_CODES

TARGET = Path(__file__).resolve().parents[1] / "fixtures" / "cot_reference" / "cftc_rows.json"
WEEKS = 20


def main() -> int:
    series = CotAdapter(retry_attempts=3).fetch_series(list(REFERENCE_COT_CODES.values()), weeks=WEEKS)
    payload = {
        "source": "CFTC Legacy Futures-Only (6dca-aqww), noncommercial positions",
        "weeks": WEEKS,
        "fetched_for": "2026-10-13 report (the reference snapshot's week)",
        "by_code": {
            code: [
                {
                    "report_date": row["report_date"],
                    "contract": row["contract"],
                    "open_interest": row["open_interest"],
                    "noncommercial_long": row["noncommercial_long"],
                    "noncommercial_short": row["noncommercial_short"],
                    "noncommercial_net": row["noncommercial_net"],
                    "commercial_long": row["commercial_long"],
                    "retrieved_at": row["retrieved_at"],
                }
                for row in rows
            ]
            for code, rows in series.items()
        },
    }
    TARGET.write_text(json.dumps(payload, indent=1), encoding="utf-8")
    print(f"wrote {TARGET} ({sum(len(rows) for rows in series.values())} rows)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
