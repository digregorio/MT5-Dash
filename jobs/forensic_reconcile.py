"""Daily reconciliation and incremental history synchronization via the owner bridge."""
import argparse
from datetime import datetime, timezone
import math
import json
from pathlib import Path
import time

from config import DATA_DIR
from services.data_storage import DataStorage
from services.forensic_reconciliation import reconcile
from services.operational_bridge import OperationalBridge
from services.trade_analytics_service import TradeAnalyticsService


def sync_days(metadata, *, now=None):
    try:
        if metadata.get("status") != "ok":
            return 3650
        completed = datetime.fromisoformat(metadata["completed_at"]).astimezone(timezone.utc)
        age = ((now or datetime.now(timezone.utc)) - completed).total_seconds() / 86400
        return min(7300, max(16, math.ceil(age) + 2))
    except (KeyError, ValueError, TypeError):
        return 3650


def run_once():
    storage = DataStorage()
    store = storage.sql
    bridge = OperationalBridge()
    command = bridge.submit_command("SYNC_HISTORY", {"days": sync_days(storage.load_history_sync_metadata() or {})})
    result = bridge.wait_for_result(command["id"], timeout=30)
    alerts = store.list_alerts(limit=1000000)
    jsonl = []
    files = list((Path(DATA_DIR) / "ict").glob("alerts*.jsonl"))
    errors = []
    for path in files:
        with path.open(encoding="utf-8") as handle:
            for line_number, line in enumerate(handle, 1):
                try:
                    jsonl.append(json.loads(line))
                except ValueError:
                    errors.append(f"{path.name}:{line_number}")
    count = store.dst_history(limit=1)["total"]
    report = reconcile(ideas=store.list_ideas(source="live", limit=1000000), dst=store.dst_history(limit=max(count, 1))["items"],
                       journal=storage.load_trade_journal().get("trades", []), trades=storage.load_historical_trades(),
                       alerts=alerts, jsonl_alerts=jsonl)
    report["sync_health"] = TradeAnalyticsService.sync_health(storage.load_history_sync_metadata())
    report["sync_command_success"] = bool(result and result.get("success"))
    report["malformed_jsonl"] = errors
    if errors or report["sync_health"]["stale"] or not report["sync_command_success"]:
        report["status"] = "divergent"
    store.set_value("forensic_reconciliation", report)
    if report["status"] != "ok":
        store.append_alert({"alert_key": f"forensic-reconciliation:{datetime.now().date()}", "type": "DATA_DIVERGENCE",
                            "severity": "warning", "symbol": "*", "created_at": datetime.now().isoformat(),
                            "message": "Divergências de persistência: consulte o relatório de reconciliação.",
                            "report_key": "forensic_reconciliation"}, cooldown_seconds=86400)
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--loop", action="store_true")
    args = parser.parse_args()
    while True:
        try:
            print(json.dumps(run_once(), ensure_ascii=False), flush=True)
        except Exception as exc:
            print(json.dumps({"status": "error", "error": str(exc)}), flush=True)
            if not args.loop:
                raise
        if not args.loop:
            return
        time.sleep(86400)


if __name__ == "__main__":
    main()
