"""Repair unverified journal closures from account-scoped MT5 history; stop the writer before --apply."""
import argparse
from copy import deepcopy
from datetime import datetime
import json
import os
from pathlib import Path
import sys
import uuid

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from scripts.repair_journal_clock import FileLock


def reconcile_payload(payload, history):
    result = deepcopy(payload)
    indexed = {r["trade_id"]: r for r in history}
    report = {"repaired": 0, "unresolved": []}
    for row in result.get("trades", []):
        if row.get("status") != "closed" or (row.get("analysis") or {}).get("close_data_warning") != "no_closing_deal":
            continue
        h = indexed.get(row["trade_id"], {})
        source = h.get("source")
        origin = source.get("origin") if isinstance(source, dict) else source
        if origin != "mt5_history" or not h.get("historical") or h.get("deal_count", 0) < 2 or not h.get("exit_time_utc"):
            report["unresolved"].append(row["trade_id"])
            continue
        duration = (datetime.fromisoformat(h["exit_time_utc"]) - datetime.fromisoformat(h["entry_time_utc"])).total_seconds()
        if duration < 0:
            report["unresolved"].append(row["trade_id"])
            continue
        row["reconciliation"] = {"at": datetime.now().isoformat(), "source": "mt5_history",
                                 "previous_exit": deepcopy(row.get("exit")), "previous_result": deepcopy(row.get("result")),
                                 "previous_events": deepcopy(row.get("events", []))}
        row["exit"] = {"time": h["exit_time"], "time_utc": h["exit_time_utc"], "time_source": "mt5_history",
                       "price": h.get("exit_price"), "reason": h.get("exit_reason"), "deal_count": h["deal_count"],
                       "server_utc_offset_hours": h.get("server_utc_offset_hours")}
        row["entry"]["time_utc"] = h["entry_time_utc"]
        row["result"] = {**row.get("result", {}), **{k: h.get(k) for k in ("outcome", "net_profit", "gross_profit", "swap", "commission", "fee")},
                         "data_source": "mt5_history"}
        row.update({k: h.get(k) for k in ("exit_time", "exit_time_utc", "entry_time_utc", "net_profit", "outcome", "exit_session")})
        row["duration_seconds"] = duration
        row["duration_source"] = "mt5_history"
        row["analysis"].update({"holding_time_seconds": duration, "close_data_warning": None})
        if h.get("entry_price") is not None and h.get("exit_price") is not None:
            row["analysis"]["entry_to_exit_price_change"] = h["exit_price"] - h["entry_price"]
        for event in row.get("events", []):
            if event.get("type") == "closed":
                event.update(at=h["exit_time"], net_profit=h["net_profit"], outcome=h["outcome"], data_source="mt5_history")
        row["updated_at"] = datetime.now().isoformat()
        report["repaired"] += 1
    return result, report


def main():
    from config import DATA_DIR
    from services.storage.sqlite_store import SQLiteStore
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    path = Path(DATA_DIR) / "trade_journal.json"
    history = SQLiteStore().list_trades(limit=1000000)
    with FileLock(path, timeout=5):
        original = path.read_bytes()
        repaired, report = reconcile_payload(json.loads(original), history)
        if args.apply and report["repaired"]:
            backup = path.with_name(f"trade_journal_history_backup_{datetime.now():%Y%m%d-%H%M%S-%f}.json")
            with backup.open("xb") as handle:
                handle.write(original)
                handle.flush()
                os.fsync(handle.fileno())
            temporary = path.with_name(f"{path.name}.{uuid.uuid4().hex}.tmp")
            try:
                with temporary.open("x", encoding="utf-8") as handle:
                    json.dump(repaired, handle, ensure_ascii=False, indent=2)
                    handle.flush()
                    os.fsync(handle.fileno())
                os.replace(temporary, path)
            finally:
                temporary.unlink(missing_ok=True)
            report["backup"] = str(backup)
    print(json.dumps(report))


if __name__ == "__main__":
    main()
