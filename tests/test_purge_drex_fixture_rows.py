import json
import sqlite3
from pathlib import Path

from services.storage.sqlite_store import SQLiteStore

from scripts.purge_drex_fixture_rows import purge


def _seed(tmp_path, *, fixture_rows, real_rows):
    db_path = tmp_path / "ops.sqlite"
    store = SQLiteStore(db_path)
    for index in range(fixture_rows + real_rows):
        idea_id = "id-1" if index < fixture_rows else f"real-{index}"
        store.insert_drex_decision({
            "idea_id": idea_id,
            "symbol": "XAUUSD",
            "timeframe": "M15",
            "call_kind": "review",
            "state": {"symbol": "XAUUSD"},
            "questions": {"verdict": {"type": "choice"}},
            "answers": {"verdict": {"choice": "comprar"}},
            "probabilities": {"verdict": {"comprar": 1.0}},
            "request_id": f"request-{index}",
            "as_of": "2026-11-07T12:00:00+00:00",
            "model": "drex-max-finance",
            "verdict": "comprar",
            "conviction": "alta",
        })
    return db_path


def _count(db_path):
    with sqlite3.connect(db_path) as conn:
        return conn.execute("SELECT COUNT(*) FROM drex_decisions").fetchone()[0]


def test_dry_run_reports_and_deletes_nothing(tmp_path):
    db = _seed(tmp_path, fixture_rows=3, real_rows=2)
    report = purge(db, tmp_path / "out")
    assert report == {"matched": 3, "deleted": 0, "export": None}
    assert _count(db) == 5


def test_apply_exports_then_deletes_only_fixture_rows(tmp_path):
    db = _seed(tmp_path, fixture_rows=3, real_rows=2)
    report = purge(db, tmp_path / "out", apply=True)
    assert report["matched"] == 3 and report["deleted"] == 3
    exported = json.loads(Path(report["export"]).read_text(encoding="utf-8"))
    assert len(exported) == 3 and all(r["idea_id"] == "id-1" for r in exported)
    assert _count(db) == 2
