"""CLI report for the ICT hyperopt sweep (services.ict.hyperopt main)."""
from __future__ import annotations

import json

from services.ict import hyperopt
from services.storage.sqlite_store import SQLiteStore

from hyperopt_fixture import REPLAY_WINDOW, replay_fixture


def test_main_prints_report(tmp_path, monkeypatch, capsys):
    db = tmp_path / "ops.sqlite"
    store = SQLiteStore(db)
    fx = replay_fixture()["TEST"]
    store.upsert_bars("TEST", "M15", fx["M15"], keep=0)
    store.upsert_bars("TEST", "H4", fx["H4"], keep=0)
    store.upsert_bars("TEST", "M5", fx["M5"], keep=0)
    # keep the sweep tiny and fast for the test
    monkeypatch.setenv("ICT_HYPEROPT_SPACE", json.dumps({"displacement_atr": [1.5]}))

    rc = hyperopt.main(["--db", str(db), "--symbols", "TEST",
                        "--window", str(REPLAY_WINDOW), "--max-combos", "1", "--json"])
    out = capsys.readouterr().out
    assert rc == 0
    report = json.loads(out)
    assert report["best"] is not None
    assert report["best"]["params"] == {"displacement_atr": 1.5}
    assert report["best"]["objective"]["limit"]["n"] >= 1
    # The real path (H4 bars supplied) must be a REAL gate now, not vacuous (review #1).
    assert report["gate"] == "ok"
