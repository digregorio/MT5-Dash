"""Read-only reconciliation across analytical and operational evidence."""
from datetime import datetime
import json
from pathlib import Path


def recover_dst_alerts(store, dst, jsonl_path):
    """Reconstruct ledger evidence, never replay desktop notifications."""
    recovered = 0
    path = Path(jsonl_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    existing = {a.get("alert_key"): a for a in store.list_alerts(limit=1000000)}
    file_keys = set()
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            try:
                file_keys.add(json.loads(line).get("alert_key"))
            except ValueError:
                continue
    for trade in dst:
        if trade.get("exit_price") is None or trade.get("excluded"):
            continue
        zone_id = f"dst-close:{trade['id']}"
        key = f"{trade.get('symbol')}|{trade.get('timeframe')}|{zone_id}|DST_TRADE_CLOSED|"
        if key in existing:
            # Complete the mirror if an earlier run stopped after the SQLite write.
            if existing[key].get("reconstructed") and key not in file_keys:
                with path.open("a", encoding="utf-8") as handle:
                    handle.write(json.dumps(existing[key], ensure_ascii=False) + "\n")
                file_keys.add(key)
            continue
        alert = {"schema_version": 1, "alert_key": key, "type": "DST_TRADE_CLOSED", "zone_id": zone_id,
                 "symbol": trade.get("symbol"), "timeframe": trade.get("timeframe"), "severity": "info",
                 "created_at": datetime.now().isoformat(), "event_at": trade.get("exit_time"),
                 "message": f"Fechamento DST recuperado do ledger: {trade['id']}",
                 "reconstructed": True, "pushed": False, "source": "dst_ledger_reconciliation", "trade": trade}
        if store.append_alert(alert, cooldown_seconds=0):
            recovered += 1
            existing[key] = alert
            if key not in file_keys:
                with path.open("a", encoding="utf-8") as handle:
                    handle.write(json.dumps(alert, ensure_ascii=False) + "\n")
                file_keys.add(key)
    return recovered


def reconcile(*, ideas, dst, journal, trades, alerts, jsonl_alerts):
    # Operational alarms are SQLite-only by contract, outside the ICT mirror.
    keys = {a.get("alert_key") for a in alerts if a.get("alert_key") and a.get("type") != "DATA_DIVERGENCE"}
    file_keys = [a["alert_key"] for a in jsonl_alerts if a.get("alert_key")]
    dst_alerts = {str(a.get("zone_id") or "").removeprefix("dst-close:") for a in alerts if a.get("type") == "DST_TRADE_CLOSED"}
    idea_alerts = {a.get("idea_id") for a in alerts if a.get("type") in {"IDEA_TARGET", "IDEA_STOP", "IDEA_TIMEOUT"}}
    history_ids = {r.get("trade_id") for r in trades}
    report = {
        "generated_at": datetime.now().isoformat(),
        "missing_dst_alerts": sorted(str(r["id"]) for r in dst if r.get("exit_price") is not None and not r.get("excluded") and r["id"] not in dst_alerts),
        "missing_idea_alerts": sorted(str(r["idea_id"]) for r in ideas if r.get("state") in {"alvo", "stop", "tempo"} and r["idea_id"] not in idea_alerts),
        "missing_history": sorted(str(r["trade_id"]) for r in journal if r.get("status") == "closed" and r["trade_id"] not in history_ids),
        "jsonl_only": sorted(set(file_keys) - keys), "sqlite_only": sorted(keys - set(file_keys)),
        "jsonl_duplicate_keys": len(file_keys) - len(set(file_keys)),
        "counts": {"ideas": len(ideas), "dst": len(dst), "journal": len(journal), "trades": len(trades), "alerts": len(alerts)},
    }
    report["status"] = "divergent" if any(report[k] for k in ("missing_dst_alerts", "missing_idea_alerts", "missing_history", "jsonl_only", "sqlite_only")) else "ok"
    return report
