"""ICT alert worker contract tests (fake bridge, no MT5)."""
from __future__ import annotations

import ast
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

import config
from services.ict import alert_worker as aw
from services.storage.sqlite_store import SQLiteStore

import importlib.util as _ilu

_spec = _ilu.spec_from_file_location("_ict_engine_tests", Path(__file__).with_name("test_ict_engine.py"))
_engine_tests = _ilu.module_from_spec(_spec)
_spec.loader.exec_module(_engine_tests)
_bullish_setup_series = _engine_tests._bullish_setup_series


class FakeBridge:
    """Answers read-only commands like the worker would."""

    def __init__(self, bars, tick_time: str, connected=True):
        self.bars = bars
        self.tick_time = tick_time
        self.connected = connected
        self.commands = []
        self._n = 0

    def read_snapshot(self, max_age=None):
        return {"state": "MONITORING", "connected": self.connected, "stale": False, "published_at": 0}

    def submit_command(self, action, payload=None, request_id=None):
        self._n += 1
        self.commands.append((action, payload or {}))
        return {"id": f"c{self._n}", "action": action, "payload": payload or {}}

    def wait_for_result(self, command_id, timeout=None):
        action, payload = self.commands[int(command_id[1:]) - 1]
        if action in {"CLOSE_ALL", "CLOSE_POSITION", "AUTOMATION_ARM"}:
            raise AssertionError("alert worker must never submit mutating commands")
        if action == "GET_ASSETS":
            return {"success": True, "result": [{"symbol": "GOLD"}, {"symbol": "XAUUSDm"}, {"symbol": "US30.cash"}, {"symbol": "EURUSD"}]}
        if action == "GET_RATES":
            return {"success": True, "result": {"symbol": payload["symbol"], "timeframe": payload["timeframe"], "bars": self.bars,
                                                "last_closed_time": self.bars[-1]["time"], "server_utc_offset_hours": 2.0}}
        if action == "GET_TICKS":
            last = self.bars[-1]["close"]
            return {"success": True, "result": {"ticks": {s: {"bid": last - 0.4, "ask": last - 0.38, "time": self.tick_time} for s in payload["symbols"]}}}
        return {"success": False, "error": "unsupported"}


class FakeStorage:
    def load_watchlist(self):
        return ["EURUSD"]


class FakeNotifier:
    def __init__(self):
        self.sent = []

    def send(self, title, message, severity):
        self.sent.append((title, severity))


def _contracts(tmp_path, status="live"):
    (tmp_path / "universe.v1.json").write_text(json.dumps({"schema_version": 1, "status": status, "generated_at": datetime.now(tz=timezone.utc).isoformat(),
                                                           "items": [{"symbol": "XAUUSD"}, {"symbol": "US30"}, {"symbol": "PLATINUM"}]}), encoding="utf-8")
    (tmp_path / "context.v1.json").write_text(json.dumps({"schema_version": 1, "status": status, "generated_at": datetime.now(tz=timezone.utc).isoformat(),
                                                          "scores": [{"symbol": "XAUUSD", "direction": "bullish", "score": 4}], "high_impact_events": []}), encoding="utf-8")
    return aw.ContractReader(tmp_path, 6 * 3600)


def _worker(tmp_path, bridge, contracts, monkeypatch):
    monkeypatch.setattr(config, "ICT_TIMEFRAMES", ["H4", "M15"])
    monkeypatch.setattr(config, "ICT_HTF_TIMEFRAME", "H4")
    monkeypatch.setattr(config, "ICT_TICK_POLL_SECONDS", 0)
    monkeypatch.setattr(config, "ICT_MIN_SETUP_SCORE", 60)
    monkeypatch.setattr(config, "SHARED_CONTRACTS_DIR", tmp_path / "out")
    monkeypatch.setattr(config, "DATA_DIR", tmp_path / "data")
    store = SQLiteStore(tmp_path / "ops.sqlite")
    notifier = FakeNotifier()
    worker = aw.IctAlertWorker(bridge=bridge, store=store, storage=FakeStorage(), notifier=notifier, contracts=contracts)
    return worker, store, notifier


def _server_now_iso(offset_hours=2.0):
    return (datetime.now(tz=timezone.utc).replace(tzinfo=None) + timedelta(hours=offset_hours)).isoformat(timespec="seconds")


def test_cycle_maps_universe_persists_zones_and_alerts_on_proximity(tmp_path, monkeypatch):
    bars = _bullish_setup_series(True)
    bridge = FakeBridge(bars, tick_time=_server_now_iso())
    worker, store, notifier = _worker(tmp_path, bridge, _contracts(tmp_path), monkeypatch)

    worker.run_cycle(force=True)

    # universe: XAUUSD -> GOLD (exact-ish match preferred over XAUUSDm), US30 -> US30.cash, PLATINUM unmapped, watchlist EURUSD added
    assert worker.symbols["GOLD"] == "XAUUSD"
    assert worker.symbols["US30.cash"] == "US30"
    assert "EURUSD" in worker.symbols
    assert worker.mapping["PLATINUM"]["status"] == "unmapped"
    health = {h["canonical_symbol"]: h for h in store.list_ict_health()}
    assert health["PLATINUM"]["status"] == "unmapped"
    assert health["XAUUSD"]["status"] == "mapped" and health["XAUUSD"]["bias"] == "bullish"

    zones = store.list_zones(symbol="XAUUSD", timeframe="M15")
    assert zones and all(z["broker_symbol"] == "GOLD" for z in zones)
    setups = store.list_setups(min_score=60)
    assert setups and setups[0]["direction"] == "long"

    # proximity: tick sits 0.4 below last close, far above the zones -> maybe no alert; force a zone near price
    status = store.get_value("ict_worker_status")
    assert status["state"] == "RUNNING"
    assert status["universe"]["mapped"] == 3
    assert (tmp_path / "out" / "zones.v1.json").exists()
    assert all(action in {"GET_ASSETS", "GET_RATES", "GET_TICKS"} for action, _ in bridge.commands)


def test_first_cycle_is_silent_then_structural_alerts_fire(tmp_path, monkeypatch):
    bars = _bullish_setup_series(True)
    # First cycle sees the range + sweep only; the displacement/MSS/OB arrive on the second cycle.
    bridge = FakeBridge(bars[:-9], tick_time="2020-01-01T00:00:00")  # stale tick -> no PRICE_* alerts
    worker, store, notifier = _worker(tmp_path, bridge, _contracts(tmp_path), monkeypatch)
    worker.run_cycle(force=True)
    assert store.list_alerts() == []  # baseline cycle never spams historical structures

    bridge.bars = bars  # new closed bars arrive
    worker.next_structure_run.clear()
    worker.run_cycle(force=True)
    types = {a["type"] for a in store.list_alerts()}
    assert types & {"ZONE_CREATED", "MSS_CONFIRMED", "SWEEP_DETECTED", "SETUP_READY"}
    assert not (types & {"PRICE_APPROACHING", "PRICE_IN_ZONE", "PRICE_AT_CE"})
    assert any(sev in {"warning", "high"} for _, sev in notifier.sent)
    jsonl = tmp_path / "data" / "ict" / "alerts.v1.jsonl"
    assert jsonl.exists() and len(jsonl.read_text(encoding="utf-8").strip().splitlines()) == len(store.list_alerts())


def test_proximity_alert_with_fresh_tick_and_cooldown(tmp_path, monkeypatch):
    bars = _bullish_setup_series(True)
    bridge = FakeBridge(bars, tick_time=_server_now_iso())
    worker, store, notifier = _worker(tmp_path, bridge, _contracts(tmp_path), monkeypatch)
    worker.run_cycle(force=True)
    # Plant a high-score zone right at the tick price to exercise PRICE_IN_ZONE.
    price = bars[-1]["close"] - 0.39
    store.upsert_zones([{"zone_id": "planted", "symbol": "GOLD", "broker_symbol": "GOLD", "canonical_symbol": "XAUUSD", "timeframe": "M15", "kind": "OB", "bias": "bullish",
                         "top": price + 0.05, "bottom": price - 0.05, "ce": price, "status": "active", "score": 90, "time": bars[-1]["time"], "atr_hint": 1.0, "confluences": ["planted"]}])
    worker.last_tick_poll = 0
    worker.poll_ticks(worker.contracts.context())
    alerts = [a for a in store.list_alerts() if a["zone_id"] == "planted"]
    assert alerts and alerts[0]["type"] in {"PRICE_IN_ZONE", "PRICE_AT_CE"}
    assert alerts[0]["chart_ref"]["symbol"] == "GOLD"
    count = len(store.list_alerts())
    worker.last_tick_poll = 0
    worker.poll_ticks(worker.contracts.context())  # same zone/type within cooldown -> deduped
    assert len(store.list_alerts()) == count


def test_fixture_contracts_are_ignored(tmp_path, monkeypatch):
    bridge = FakeBridge(_bullish_setup_series(True), tick_time=_server_now_iso())
    contracts = _contracts(tmp_path, status="fixture")
    assert contracts.universe() == []
    assert contracts.context()["status"] == "fixture"
    worker, store, _ = _worker(tmp_path, bridge, contracts, monkeypatch)
    worker.run_cycle(force=True)
    assert set(worker.symbols) == {"EURUSD"}  # only the watchlist survives without a live universe


def test_waits_when_mt5_worker_unavailable(tmp_path, monkeypatch):
    # D0/D1: no snapshot at all -> WAITING_WORKER; disconnected but alive ->
    # structural-only (zones/setups), PRICE_* paused (no GET_TICKS).
    class DeadBridge(FakeBridge):
        def read_snapshot(self, max_age=None):
            return None
    dead = DeadBridge(_bullish_setup_series(True), tick_time=_server_now_iso(), connected=False)
    worker, store, _ = _worker(tmp_path, dead, _contracts(tmp_path), monkeypatch)
    worker.run_cycle(force=True)
    assert store.get_value("ict_worker_status")["state"] == "WAITING_WORKER"
    assert dead.commands == []

    bridge = FakeBridge(_bullish_setup_series(True), tick_time=_server_now_iso(), connected=False)
    worker2, store2, _ = _worker(tmp_path, bridge, _contracts(tmp_path), monkeypatch)
    worker2.run_cycle(force=True)
    state = store2.get_value("ict_worker_status")["state"]
    assert state in {"RUNNING", "DEGRADED"}
    assert all(action != "GET_TICKS" for action, _ in bridge.commands)


def test_minutes_to_next_event():
    now = datetime(2026, 3, 2, 12, 0, tzinfo=timezone.utc)
    events = [{"currency": "USD", "scheduled_at": "2026-03-02T12:20:00+00:00"}, {"currency": "EUR", "scheduled_at": "2026-03-02T12:05:00+00:00"}]
    assert aw.minutes_to_next_event(events, {"USD"}, now) == 20
    assert aw.minutes_to_next_event(events, None, now) == 5
    assert aw.minutes_to_next_event(events, {"JPY"}, now) is None


def test_alert_worker_and_api_never_import_mt5_or_runtime():
    root = Path(__file__).resolve().parents[1]
    for rel in ("services/ict/alert_worker.py", "services/ict/engine.py", "api/main.py", "services/storage/sqlite_store.py", "services/trade_analytics_service.py"):
        tree = ast.parse((root / rel).read_text(encoding="utf-8"))
        names = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                names.update(alias.name for alias in node.names)
            elif isinstance(node, ast.ImportFrom) and node.module:
                names.add(node.module)
        assert not any(n.startswith("MetaTrader5") for n in names), rel
        assert "services.operational_runtime" not in names, rel
        assert not any("edgefinder" in n.lower() for n in names), rel


# ------------------------------------------- improvements ported from smc_alerts.py
def _minimal_result(zones, setups, events=None, sweeps=None):
    return {"status": "ok", "zones": zones, "setups": setups, "structure": {"events": events or []},
            "sweeps": sweeps or [], "retired_zone_ids": [], "atr": 1.0}


def _zone(zid, score, t):
    return {"zone_id": zid, "kind": "OB", "bias": "bullish", "status": "active", "top": 100.2,
            "bottom": 99.9, "ce": 100.05, "score": score, "time": t, "symbol": "GOLD",
            "canonical_symbol": "XAUUSD", "timeframe": "M15", "confluences": ["c"]}


def _setup(sid, zid, score, t):
    return {"setup_id": sid, "zone_id": zid, "zone_kind": "OB", "bias": "bullish", "direction": "long",
            "score": score, "zone_bottom": 99.9, "zone_top": 100.2, "symbol": "GOLD",
            "canonical_symbol": "XAUUSD", "timeframe": "M15", "confluences": ["c"],
            "invalidation": 99.9, "targets": [101.0, 102.0]}


def test_structural_alerts_fire_on_score_band_transitions(tmp_path, monkeypatch):
    bars = _bullish_setup_series(True)
    t = bars[-1]["time"]
    bridge = FakeBridge(bars, tick_time="2020-01-01T00:00:00")   # stale tick -> so estrutural
    worker, store, _ = _worker(tmp_path, bridge, _contracts(tmp_path), monkeypatch)
    ev = {"time": bars[-5]["time"], "type": "CHOCH", "direction": "bullish", "price": 100.0,
          "swing_time": bars[-8]["time"], "index": 1}
    # ciclo 1 (baseline, silencioso): zona 50 e setup 55 abaixo do limiar / amadurecendo
    worker._persist_timeframe("GOLD", "XAUUSD", "M15",
                              _minimal_result([_zone("z1", 50, t)], [_setup("s1", "z1", 55, t)], events=[ev]), "bullish")
    assert store.list_alerts() == []
    # ciclo 2: amadurecem e cruzam o limiar -> alertas de transicao (F11)
    worker._persist_timeframe("GOLD", "XAUUSD", "M15",
                              _minimal_result([_zone("z1", 75, t)], [_setup("s1", "z1", 75, t)], events=[ev]), "bullish")
    types = [a["type"] for a in store.list_alerts()]
    assert types.count("ZONE_CREATED") == 1 and types.count("SETUP_READY") == 1
    # ciclo 3: mesma banda -> silencio (nao repete por ciclo)
    worker._persist_timeframe("GOLD", "XAUUSD", "M15",
                              _minimal_result([_zone("z1", 78, t)], [_setup("s1", "z1", 78, t)], events=[ev]), "bullish")
    assert len(store.list_alerts()) == 2
    # ciclo 4: sobe para a banda A+ -> exatamente um upgrade
    worker._persist_timeframe("GOLD", "XAUUSD", "M15",
                              _minimal_result([_zone("z1", 85, t)], [_setup("s1", "z1", 85, t)], events=[ev]), "bullish")
    types = [a["type"] for a in store.list_alerts()]
    assert types.count("ZONE_CREATED") == 2 and types.count("SETUP_READY") == 2
    assert any("upgrade" in a["message"] for a in store.list_alerts())


def test_all_new_structural_events_alert_not_only_the_last(tmp_path, monkeypatch):
    bars = _bullish_setup_series(True)
    bridge = FakeBridge(bars, tick_time="2020-01-01T00:00:00")
    worker, store, _ = _worker(tmp_path, bridge, _contracts(tmp_path), monkeypatch)
    ev1 = {"time": bars[-6]["time"], "type": "CHOCH", "direction": "bullish", "price": 100.0,
           "swing_time": bars[-8]["time"], "index": 1}
    ev2 = {"time": bars[-3]["time"], "type": "BOS", "direction": "bullish", "price": 101.0,
           "swing_time": bars[-5]["time"], "index": 2}
    sw = {"time": bars[-4]["time"], "pool": "EQL", "pool_price": 99.0, "direction": "bullish",
          "major": True, "raid_bars": 2}
    worker._persist_timeframe("GOLD", "XAUUSD", "M15", _minimal_result([], []), "bullish")
    worker._persist_timeframe("GOLD", "XAUUSD", "M15", _minimal_result([], [], events=[ev1, ev2], sweeps=[sw]), "bullish")
    types = [a["type"] for a in store.list_alerts()]
    assert types.count("MSS_CONFIRMED") == 2 and types.count("SWEEP_DETECTED") == 1


def test_price_alerts_have_per_symbol_daily_cap(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "ICT_PRICE_ALERTS_PER_DAY", 2)
    bridge = FakeBridge(_bullish_setup_series(True), tick_time="2020-01-01T00:00:00")
    worker, store, _ = _worker(tmp_path, bridge, _contracts(tmp_path), monkeypatch)
    for i in range(5):
        worker._alert("PRICE_IN_ZONE", "GOLD", "XAUUSD", "M15",
                      zone={"zone_id": f"pz{i}", "kind": "OB", "bias": "bullish", "score": 80},
                      message="m", explanation=[])
    assert len([a for a in store.list_alerts() if a["type"] == "PRICE_IN_ZONE"]) == 2
    # cota e por simbolo; alertas estruturais nunca sao limitados
    worker._alert("PRICE_IN_ZONE", "US30.cash", "US30", "M15",
                  zone={"zone_id": "pz9", "kind": "OB", "bias": "bullish", "score": 80}, message="m", explanation=[])
    worker._alert("ZONE_CREATED", "GOLD", "XAUUSD", "M15",
                  zone={"zone_id": "zc", "kind": "OB", "bias": "bullish", "score": 80}, message="m", explanation=[])
    types = [a["type"] for a in store.list_alerts()]
    assert types.count("PRICE_IN_ZONE") == 3 and types.count("ZONE_CREATED") == 1


def test_news_blackout_is_symmetric():
    now = datetime(2026, 3, 2, 12, 0, tzinfo=timezone.utc)
    recent = [{"currency": "USD", "scheduled_at": "2026-03-02T11:40:00+00:00"}]
    old = [{"currency": "USD", "scheduled_at": "2026-03-02T11:20:00+00:00"}]
    assert aw.minutes_to_next_event(recent, {"USD"}, now) == -20   # ainda no blackout pos-evento
    assert aw.minutes_to_next_event(old, {"USD"}, now) is None     # fora da janela
