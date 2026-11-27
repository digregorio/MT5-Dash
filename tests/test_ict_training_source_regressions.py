"""Operational calibration cannot learn twice from a live/replay realization."""
from services.ict import calibration
from services.ict.alert_worker import train_models
from services.storage.sqlite_store import SQLiteStore


def realization(source, *, suffix="", outcome="alvo"):
    return {"idea_id": f"{source}:same-close{suffix}", "setup_id": "same-close", "source": source,
            "symbol": "GOLD", "canonical_symbol": "XAUUSD", "timeframe": "M15", "direction": "long",
            "score": 85, "detected_at": "2026-11-27T12:00:00", "resolved_at": "2026-11-27T13:00:00",
            "state": outcome, "outcome": outcome, "result_r": 2.0 if outcome == "alvo" else -1.0,
            "trade": {"rr": 2.0, "exit_time": "2026-11-27T13:00:00"},
            "limit_outcome": outcome, "limit_r": 2.0 if outcome == "alvo" else -1.0,
            "limit_trade": {"rr": 2.0, "at": "2026-11-27T13:00:00"}, "features": {"rr": 2.0}}


def test_duplicate_live_replay_realization_counts_once_in_operational_models(tmp_path):
    store = SQLiteStore(tmp_path / "sources.sqlite")
    store.upsert_ideas([realization("live"), realization("replay")])
    models = train_models(store)
    assert models["m5"]["n"] == models["limit"]["n"] == 1
    for kind in ("m5", "limit"):
        assert models[kind]["groups"]["*|*"]["n"] == 1
        assert models["replay"][kind]["n"] == 1
    # Additional replay versions cannot increase the live population.
    store.upsert_ideas([realization("replay", suffix="-rerun", outcome="stop")])
    refreshed = train_models(store)
    assert refreshed["m5"]["n"] == refreshed["limit"]["n"] == 1
    assert refreshed["replay"]["m5"]["n"] == refreshed["replay"]["limit"]["n"] == 2
    assert store.get_value("ict_calibration_models") == refreshed


def test_replay_retrain_preserves_metrics_but_cannot_supply_operational_model(tmp_path):
    store = SQLiteStore(tmp_path / "replay.sqlite")
    # Existing deterministic synthetic fixture has genuine out-of-sample skill.
    from test_ict_calibration import _sample
    rows = [{**row, "source": "replay", "state": row["limit_outcome"], "symbol": "GOLD"}
            for row in _sample(900)]
    store.upsert_ideas(rows)
    assert calibration.train(store.ideas_for_training(sources=("replay",)), kind="limit")["ship"] is True
    models = train_models(store)
    assert models["m5"]["n"] == models["limit"]["n"] == 0
    replay = models["replay"]
    assert replay["descriptive"] is True and replay["source"] == "replay"
    assert replay["n"] == 900 and replay["ship"] is False
    assert replay["limit"]["n"] == 900
    assert replay["limit"]["validation"]["oos_n"] > 0
    assert replay["limit"]["validation"]["skill"] > 0.02
    for kind in ("m5", "limit"):
        assert replay[kind]["ship"] is False and replay[kind]["gate_ready"] is False
        assert replay[kind]["descriptive"] is True
    assert calibration.best_model(models) is models["limit"]
    assert calibration.best_model({"replay": replay}) is None
    # Even ship-looking extra research data must be ignored by the consumer.
    assert calibration.best_model({"replay": {"ship": True}, "descriptive": {"ship": True}}) is None


def test_tester_default_retrain_reports_replay_without_promoting_it(tmp_path):
    from services.ict import tester
    store = SQLiteStore(tmp_path / "tester.sqlite")
    store.upsert_ideas([realization("live")])
    report = tester.run_cycle(store, symbols=["GOLD"],
                              replay=lambda symbol: {"ideas": [realization("replay", outcome="stop")]})
    assert report["error"] is None
    assert report["replayed"] == "GOLD" and report["ideas"] == 1
    assert report["calibration"]["replay"] == {"n": 1, "ship": False}
    assert report["calibration"]["m5"] == {"n": 1, "ship": False}
    models = store.get_value("ict_calibration_models")
    assert models["limit"]["groups"]["*|*"]["wins"] == 1
    assert models["replay"]["limit"]["groups"]["*|*"]["wins"] == 0
    assert models["replay"]["limit"]["descriptive"] is True
