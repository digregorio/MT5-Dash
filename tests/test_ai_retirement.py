"""Selective, explicit removal; old writers cannot recreate deleted arms."""
import json
import os
import sqlite3
import subprocess
import sys
from datetime import datetime, timedelta, timezone

import pytest

import config
from services.ai import settings
from services.ict.ai_maintenance import main
from services.ict.ai_reviewer import AiReviewer
from services.storage.sqlite_store import SQLiteStore

REMOVED = ("stepfun-ai/step-5-preview", "moonshotai/kimi-k3.1-pro")
# ICT central arms: Drex alone since MiniMax was removed on 2026-12-09.
ACTIVE = ("drex-max-finance",)
KEPT = (*ACTIVE, "historical-other")
# Generic chat default (trade-history insights, outside the ICT central).
GENERIC_CHAT_DEFAULT = "minimaxai/minimax-m3.1-flash"


def seed(tmp_path):
    store = SQLiteStore(tmp_path / "retirement.sqlite")
    store.upsert_ideas([{"idea_id": "keep-idea", "source": "live", "state": "armada", "score": 80,
                         "symbol": "EURUSD", "timeframe": "M15", "direction": "long"}])
    for model in (*REMOVED, *KEPT):
        store.insert_ai_review({"idea_id": "keep-idea", "input_hash": "h", "model": model,
                                "status": "valid", "verdict": "guardar", "prompt_version": "v2"})
    return store


@pytest.mark.parametrize("override", ["", ",".join((*REMOVED, *ACTIVE))])
def test_defaults_and_stale_overrides_cannot_activate_removed_models(override):
    env = {**os.environ, "ICT_AI_MODELS": override or ",".join(ACTIVE),
           "METATRADER_DASH_AI_MODEL": REMOVED[0]}
    if not override:
        env.pop("ICT_AI_MODELS")
    code = ("import config, json; from services.ai import settings; "
            "from services.ict.ai_reviewer import AiReviewer; "
            "print(json.dumps([AiReviewer().models(), settings.model(), config.AI_MODEL]))")
    active, default, alias = json.loads(subprocess.check_output([sys.executable, "-c", code], env=env, text=True))
    assert active == list(ACTIVE)
    assert default == alias == GENERIC_CHAT_DEFAULT


def test_retirement_is_selective_idempotent_and_not_automatic(tmp_path):
    store = seed(tmp_path)
    ideas = store.list_ideas()
    store = SQLiteStore(store.path)
    assert len(store.latest_ai_reviews()) == 4  # reopening/migration never purges
    result = store.retire_ai_review_models(REMOVED, normalize_verdicts=False)
    assert result["deleted"] == 2
    assert result["normalized_guardar"] == 0
    assert store.list_ideas() == ideas
    assert {r["model"] for r in store.latest_ai_reviews()} == set(KEPT)
    assert all(r["verdict"] == "guardar" for r in store.latest_ai_reviews())
    assert store.retire_ai_review_models(REMOVED, normalize_verdicts=False)["deleted"] == 0


def test_dry_run_preserves_all_rows(tmp_path):
    store = seed(tmp_path)
    before = store.latest_ai_reviews()
    result = store.retire_ai_review_models(REMOVED, normalize_verdicts=False, dry_run=True)
    assert result["deleted"] == 2
    assert store.latest_ai_reviews() == before
    # Dry-run must not tombstone: the old writer still works until application.
    store.insert_ai_review({"idea_id": "another", "input_hash": "h2", "model": REMOVED[0], "prompt_version": "v2", "status": "valid", "source": "worker"})
    assert len(store.latest_ai_reviews()) == 5


def test_tombstone_rejects_old_writer(tmp_path):
    store = seed(tmp_path)
    store.retire_ai_review_models(REMOVED, normalize_verdicts=False)
    with sqlite3.connect(store.path) as conn:
        with pytest.raises(sqlite3.IntegrityError, match="removed model"):
            conn.execute("INSERT INTO ict_ai_reviews(review_id,idea_id,input_hash,model,created_at,prompt_version,status) VALUES (?,?,?,?,?,?,?)",
                         ("stale-writer", "keep-idea", "h2", REMOVED[0], "2026-12-01", "v2", "valid"))
        with pytest.raises(sqlite3.IntegrityError, match="removed model"):
            conn.execute("UPDATE ict_ai_reviews SET model=? WHERE model=?", (REMOVED[1], KEPT[0]))
    assert {r["model"] for r in store.latest_ai_reviews()} == set(KEPT)


def test_removed_on_demand_never_reaches_transport(tmp_path):
    reviewer = AiReviewer(SQLiteStore(tmp_path / "ondemand.sqlite"))
    result = reviewer.review_idea({"idea_id": "i"}, model=REMOVED[0])
    assert result["status"] == "removed_model"
    with pytest.raises(ValueError, match="removed model"):
        settings.provider_for(REMOVED[1])


def test_cli_selects_only_authorized_models_and_dry_run(tmp_path, monkeypatch, capsys):
    store = seed(tmp_path)
    monkeypatch.setattr("services.ict.ai_maintenance.get_store", lambda: store)
    assert main(["--remove-underperformers", "--dry-run"]) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["deleted"] == 2
    assert len(store.latest_ai_reviews()) == 4
    assert main(["--remove-underperformers"]) == 0
    assert {r["model"] for r in store.latest_ai_reviews()} == set(KEPT)
    assert all(r["verdict"] == "guardar" for r in store.latest_ai_reviews())


@pytest.fixture
def maintenance(tmp_path, monkeypatch):
    store = seed(tmp_path)
    store.upsert_ideas([{"idea_id": "resolved-keep", "source": "live", "state": "alvo",
        "symbol": "EURUSD", "timeframe": "M15", "outcome": "alvo", "result_r": 2.125}])
    store.insert_drex_decision({"id": "preserved-decision", "model": ACTIVE[0], "state": {"price": 1.25},
        "answers": {"verdict": "operar"}, "idea_id": "keep-idea"})
    monkeypatch.setattr("services.ict.ai_maintenance.get_store", lambda: store)
    monkeypatch.setattr(config, "DATA_DIR", tmp_path / "data")
    monkeypatch.chdir(tmp_path)
    (tmp_path / "data" / "ict").mkdir(parents=True)
    (tmp_path / "logs").mkdir()
    return store


def mixed_report():
    now = datetime.now(timezone.utc)
    return {"generated_at": (now + timedelta(seconds=1)).isoformat(),
            "window": {"since": (now - timedelta(days=7)).isoformat(), "days": 7},
            "ideas_detected": 17, "ideas_resolved": 8,
            "groups": {"all": {"m5": {"exp_r": 1.125, "n": 8}}},
            "ai": {"reviews": 5, "by_version": {"v2": {"total": 5}}}, "week": "2026-W49"}


def test_mixed_report_market_section_is_unchanged(maintenance, tmp_path):
    store = maintenance
    report = mixed_report()
    path = tmp_path / "data/ict/weekly-report-2026-W49.json"
    path.write_text(json.dumps(report), encoding="utf-8")
    store.set_value("ict_weekly_report", report)
    ideas_before = store.list_ideas()
    decisions_before = store.list_drex_decisions()
    main(["--remove-underperformers"])
    updated = json.loads(path.read_text(encoding="utf-8"))
    assert {k: v for k, v in updated.items() if k != "ai"} == {k: v for k, v in report.items() if k != "ai"}
    assert updated["ai"]["reviews"] == 2
    assert updated["ai"]["by_version"]["v2"]["total"] == 2
    assert store.get_value("ict_weekly_report") == updated
    assert store.list_ideas() == ideas_before
    assert store.list_drex_decisions() == decisions_before


def test_log_pruning_preserves_peer_lines(maintenance, tmp_path):
    path = tmp_path / "logs/ict_ai.log"
    keep = b"2026-12-01 10:00:00 INFO minimaxai/minimax-m3.1-flash ok\r\n2026-12-01 10:01:00 INFO drex-max-finance ok\r\n"
    removed = b"2026-12-01 09:00:00 ERROR stepfun-ai/step-5-preview timeout\r\n  traceback removed\r\n"
    path.write_bytes(removed + keep)
    main(["--remove-underperformers"])
    assert path.read_bytes() == keep


def test_unknown_report_schema_is_not_destroyed(maintenance, tmp_path, capsys):
    path = tmp_path / "data/ict/weekly-report-unknown.json"
    original = json.dumps({"unknown": REMOVED[1], "market": {"price": 100}}).encode()
    path.write_bytes(original)
    main(["--remove-underperformers"])
    result = json.loads(capsys.readouterr().out)
    assert path.read_bytes() == original
    assert any("weekly-report-unknown.json" in x["path"] for x in result["unhandled"])


def test_cleanup_does_not_create_backup(maintenance, tmp_path):
    path = tmp_path / "logs/ict_ai.log"
    path.write_text(REMOVED[1] + "\nminimaxai/minimax-m3.1-flash kept\n", encoding="utf-8")
    before = {p.relative_to(tmp_path) for p in tmp_path.rglob("*") if p.is_file()}
    main(["--remove-underperformers"])
    assert REMOVED[1] not in path.read_text(encoding="utf-8")
    assert {p.relative_to(tmp_path) for p in tmp_path.rglob("*") if p.is_file()} == before


def test_purged_status_cannot_reintroduce_removed_models(maintenance):
    store = maintenance
    store.set_value("ict_ai_reviewer_status", {"models": list(REMOVED), "breaker": {REMOVED[0]: {"open": True}}})
    main(["--remove-underperformers"])
    from services.ict.ai_command import observation
    status = observation(store)["reviewer"]
    assert not any(model in json.dumps(status) for model in REMOVED)
    assert status["models"] == list(ACTIVE)


def test_derived_dry_run_and_repeated_cleanup_are_non_destructive(maintenance, tmp_path, capsys):
    path = tmp_path / "logs/ict_ai.log"
    original = (REMOVED[0] + "\npeer kept\n").encode()
    path.write_bytes(original)
    main(["--remove-underperformers", "--dry-run"])
    assert path.read_bytes() == original
    main(["--remove-underperformers"])
    after = path.read_bytes()
    capsys.readouterr()
    main(["--remove-underperformers"])
    result = json.loads(capsys.readouterr().out)
    assert path.read_bytes() == after == b"peer kept\n"
    assert result["deleted"] == 0
