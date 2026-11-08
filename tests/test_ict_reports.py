"""Fase 4(c)/5: daily summary, automatic weekly report and the prompt A/B test."""
from __future__ import annotations

from datetime import datetime, timezone

import pytest

import config
from services.ict import reports
from services.ict.prompts import review_v1, review_v1b
from services.storage.sqlite_store import SQLiteStore


def _idea(idea_id, *, state="alvo", result_r=2.0, tf="M15", tier="watch", score=60):
    import datetime as _dt
    now = _dt.datetime.now().isoformat(timespec="seconds")
    return {"idea_id": idea_id, "source": "live", "symbol": "XAUUSD", "canonical_symbol": "XAUUSD",
            "timeframe": tf, "direction": "long", "state": state, "tracking": False, "score": score,
            "tier": tier, "detected_at": now, "resolved_at": now if state in ("alvo", "stop", "tempo", "cancelada") else None,
            "outcome": state if state in ("alvo", "stop", "tempo", "cancelada") else None,
            "result_r": result_r, "trade": {"rr": 2.0}, "limit_outcome": state, "limit_r": result_r}


def test_daily_summary_counts_and_highlights():
    resolved = [_idea("a"), _idea("b", state="stop", result_r=-1.0, score=80),
                _idea("c", state="armada")]
    summary = reports.daily_summary(resolved)
    assert summary["resolved"] == 2
    assert summary["by_state"] == {"alvo": 1, "stop": 1}
    assert summary["m5"]["wins"] == 1 and summary["m5"]["losses"] == 1
    assert summary["highlights"] == ["XAUUSD M15 long +2.0R"]
    lines = reports.summary_notification_lines(summary)
    assert len(lines) == 2 and "resolvida" in lines[0]


def test_weekly_report_groups_and_ai_stats(tmp_path):
    store = SQLiteStore(tmp_path / "ops.sqlite")
    store.upsert_ideas([_idea("a"), _idea("b", state="stop", result_r=-1.0, tf="H4", score=75),
                        _idea("c", state="armada")])
    for i, (version, status) in enumerate([("ict-review-v1", "valid"), ("ict-review-v1b", "invalid"),
                                           ("ict-review-v1b", "valid")]):
        store.insert_ai_review({"idea_id": "a", "input_hash": f"h{i}", "prompt_version": version,
                                "status": status, "model": "m", "tokens": 100 + i, "latency_ms": 1000 + i})
    report = reports.weekly_report(store)
    assert report["ideas_resolved"] == 2 and report["ideas_detected"] == 3
    all_m5 = report["groups"]["all"]["m5"]
    assert all_m5["wins"] == 1 and all_m5["losses"] == 1 and all_m5["exp_r"] == 0.5
    assert report["groups"]["tf=H4"]["m5"]["losses"] == 1
    assert report["groups"]["tier=watch"]["m5"]["wins"] == 1
    ai = report["ai"]["by_version"]
    assert ai["ict-review-v1"]["valid"] == 1 and ai["ict-review-v1"]["invalid_rate"] == 0.0
    assert ai["ict-review-v1b"]["total"] == 2 and ai["ict-review-v1b"]["invalid"] == 1
    lines = reports.weekly_notification_lines(report)
    assert len(lines) == 2


def _reviewer(monkeypatch):
    import services.ict.ai_reviewer as ar
    monkeypatch.setattr(config, "ICT_AI_PROMPT_AB", True)
    monkeypatch.setattr(config, "ICT_AI_MODELS", ["deepseek-v4.1"])   # single model: A/B active
    return ar.AiReviewer(store=SQLiteStore(":memory:"))


def test_prompt_ab_is_deterministic_and_both_variants_work(monkeypatch):
    reviewer = _reviewer(monkeypatch)
    arms = {reviewer.prompt_for({"idea_id": f"id-{i}"}).VERSION for i in range(40)}
    assert arms == {review_v1.VERSION, review_v1b.VERSION}
    idea = {"idea_id": "x", "symbol": "XAUUSD", "timeframe": "M15"}
    for prompt in (review_v1, review_v1b):
        messages = prompt.messages_for({"levels": {}})
        assert messages[0]["role"] == "system" and messages[1]["role"] == "user"
        retry = prompt.retry_message(idea, ["campo ausente"])
        assert retry[-1]["role"] == "user"
    # same idea always the same arm
    assert reviewer.prompt_for(idea) is reviewer.prompt_for(dict(idea))


def test_prompt_ab_disabled_uses_v1(monkeypatch):
    reviewer = _reviewer(monkeypatch)
    monkeypatch.setattr(config, "ICT_AI_PROMPT_AB", False)
    assert reviewer.prompt_for({"idea_id": "x"}) is review_v1


@pytest.fixture()
def worker(tmp_path, monkeypatch):
    import importlib.util as _ilu
    from pathlib import Path as _Path
    _spec = _ilu.spec_from_file_location("_ict_worker_tests", _Path(__file__).with_name("test_ict_alert_worker.py"))
    _worker_tests = _ilu.module_from_spec(_spec)
    _spec.loader.exec_module(_worker_tests)
    import services.ict.alert_worker as aw
    FakeBridge, FakeNotifier = _worker_tests.FakeBridge, _worker_tests.FakeNotifier
    _bullish_setup_series, _contracts, _server_now_iso = (_worker_tests._bullish_setup_series,
                                                          _worker_tests._contracts, _worker_tests._server_now_iso)
    monkeypatch.setattr(config, "ICT_TIMEFRAMES", ["H4", "M15"])
    monkeypatch.setattr(config, "ICT_HTF_TIMEFRAME", "H4")
    monkeypatch.setattr(config, "ICT_TICK_POLL_SECONDS", 0)
    monkeypatch.setattr(config, "ICT_IDEA_MIN_SCORE", 55)
    monkeypatch.setattr(config, "ICT_NOTIFY_MIN_SCORE", 70)
    monkeypatch.setattr(config, "SHARED_CONTRACTS_DIR", tmp_path / "out")
    monkeypatch.setattr(config, "DATA_DIR", tmp_path / "data")
    monkeypatch.setattr(config, "ICT_DAILY_SUMMARY", True)
    monkeypatch.setattr(config, "ICT_WEEKLY_REPORT", True)
    monkeypatch.setattr(config, "ICT_DAILY_SUMMARY_HOUR", 0)   # any server hour passes
    store = SQLiteStore(tmp_path / "ops.sqlite")
    notifier = FakeNotifier()
    bars = _bullish_setup_series(True)
    bridge = FakeBridge({"GOLD": {"H4": bars, "M15": bars}}, tick_time=_server_now_iso())
    worker = aw.IctAlertWorker(bridge=bridge, store=store, storage=FakeStorageLike(),
                               notifier=notifier, contracts=_contracts(tmp_path))
    return worker, store, notifier, tmp_path


class FakeStorageLike:
    def load_watchlist(self):
        return ["EURUSD"]


def test_worker_daily_summary_publishes_once_per_day(worker, monkeypatch):
    worker_obj, store, notifier, tmp_path = worker
    store.upsert_ideas([_idea("a"), _idea("b", state="stop", result_r=-1.0, score=80)])
    worker_obj.maybe_daily_summary()
    summary = store.get_value("ict_daily_report")
    assert summary and summary["resolved"] == 2
    # The worker stamps the SERVER date (broker offset), not the machine's wall clock:
    # compare against the same clock or the assertion flips at the UTC+offset midnight.
    from services.trade_enrichment import server_now as _server_now
    assert store.get_value("ict_daily_summary_last") == _server_now(config.MT5_SERVER_UTC_OFFSET_HOURS).date().isoformat()
    assert ("summary", "ICT · resumo do dia") in [(k, t) for k, t, *_ in notifier.sent] or notifier.sent
    # second call the same day does not duplicate
    sent_before = len(notifier.sent)
    worker_obj.maybe_daily_summary()
    assert len(notifier.sent) == sent_before


def test_worker_weekly_report_publishes_on_monday(worker, monkeypatch):
    worker_obj, store, notifier, tmp_path = worker
    import datetime as _dt
    monday = next(d for i in range(7) for d in [_dt.date(2026, 10, 19) + _dt.timedelta(days=i)] if d.weekday() == 0)
    monkeypatch.setattr(worker_obj.__class__, "_server_hour", lambda self: (22, monday.isoformat()))
    store.upsert_ideas([_idea("a")])
    worker_obj.maybe_weekly_report()
    report = store.get_value("ict_weekly_report")
    assert report and report["ideas_resolved"] == 1
    files = list((tmp_path / "data" / "ict").glob("weekly-report-*.json"))
    assert files and store.get_value("ict_weekly_report_last")
    sent_before = len(notifier.sent)
    worker_obj.maybe_weekly_report()
    assert len(notifier.sent) == sent_before
