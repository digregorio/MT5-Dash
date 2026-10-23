"""Cell-by-cell diff of the reference COT pages against the clone's API payload.

Run with ``PYTHONPATH=. py scripts/audit_cot_parity.py``. It prints a table of
every mismatch (reference cell vs computed cell) and a summary count, so parity
work has a measurable target instead of eyeballing screenshots.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EXTRACT = ROOT / "fixtures" / "cot_reference" / "pages.json"
CHARTS = ROOT / "fixtures" / "cot_reference" / "charts.json"

BOARD_COLUMNS = ["long_contracts", "short_contracts", "delta_long", "delta_short",
                 "long_pct", "short_pct", "net_pct_change", "net_position",
                 "open_interest", "delta_open_interest"]


def _num(text: str) -> float | None:
    text = text.replace(",", "").replace("%", "").replace("K", "000")
    try:
        return float(text)
    except ValueError:
        return None


def reference_board() -> dict[str, list[str]]:
    payload = json.loads(EXTRACT.read_text(encoding="utf-8"))
    page = next(p for p in payload["pages"] if "Latest COT Report" in p["file"])
    return {row[0]: row[1:] for row in page["rows"] if len(row) == 11}


def reference_history() -> list[list[str]]:
    payload = json.loads(EXTRACT.read_text(encoding="utf-8"))
    page = next(p for p in payload["pages"] if "COT Data History" in p["file"])
    return [row for row in page["rows"] if len(row) == 9]


def board_diff(board: dict[str, dict]) -> list[str]:
    problems = []
    reference = reference_board()
    for symbol, cells in reference.items():
        row = board.get(symbol)
        if row is None:
            problems.append(f"{symbol}: missing from clone")
            continue
        for key, cell in zip(BOARD_COLUMNS, cells):
            want = _num(cell)
            got = row.get(key)
            if want is None and got is None:
                continue
            if isinstance(got, (int, float)) and want is not None:
                if abs(got - want) > 0.5:
                    problems.append(f"{symbol}.{key}: reference {cell} vs clone {got}")
            elif got is None:
                problems.append(f"{symbol}.{key}: reference {cell} vs clone —")
    return problems


def velocity_diff(panels: list[dict]) -> list[str]:
    charts = json.loads(CHARTS.read_text(encoding="utf-8"))
    problems = []
    clone = {panel["key"]: {v["symbol"]: v["value"] for v in panel["values"]}
             for panel in panels}
    for ref, key in zip(charts["velocity"], ("weekly_change", "monthly_change", "quarterly_change")):
        for item in ref["values"]:
            got = clone.get(key, {}).get(item["symbol"])
            if got is None:
                problems.append(f"{key}.{item['symbol']}: reference {item['value']} vs clone —")
            elif abs(got - item["value"]) > 0.35:
                problems.append(f"{key}.{item['symbol']}: reference {item['value']} vs clone {got}")
    return problems


def main() -> int:
    from api import cot_service

    cot_service.reset_cot_board_state()
    board = {row["symbol"]: row for row in cot_service._board_rows()}
    problems = board_diff(board)
    print(f"board mismatches: {len(problems)}")
    for line in problems:
        print("  ", line)

    velocity = cot_service.get_cot_velocity()
    vproblems = velocity_diff(velocity["panels"])
    print(f"velocity mismatches: {len(vproblems)}")
    for line in vproblems:
        print("  ", line)

    history = cot_service.get_cot_history("USD")
    print(f"history rows: clone {history['weeks']} · reference chart 80, table 15 visible")
    print("history first point:", history["points"][0])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
