"""ICT alert worker contract tests (fake bridge, no MT5)."""
from __future__ import annotations

import ast
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import config
import pytest
from services.ict import alert_worker as aw
from services.storage.sqlite_store import SQLiteStore

import importlib.util as _ilu

_spec = _ilu.spec_from_file_location("_ict_engine_tests", Path(__file__).with_name("test_ict_engine.py"))
_engine_tests = _ilu.module_from_spec(_spec)
_spec.loader.exec_module(_engine_tests)
_bullish_setup_series = _engine_tests._bullish_setup_series


def _shadow_cycle(path, monkeypatch, *, enabled, decision='kept', mode='shadow', action='NO_GO',
                  failure=None, catchup=False):
    import builtins
    import copy
    import services.dema_supertrend_indicators as indicators
    import services.dst_shadow_capture as shadow
    from services.ai import drex_adapter
    from services.dema_supertrend_tracker import DemaSupertrendTracker
    from services.storage.dst_shadow_store import DstShadowStore
    from test_dst_shadow_filters import bars

    path.mkdir(exist_ok=True)
    data = bars(702)
    sigs = indicators.signal_series(data)
    for i in (700, 701):
        sigs[i].update(entry_armed=True, trend=1 if i == 700 else -1,
                       plan={'stop': 150 if i == 700 else 200}, flipped_on_last_bar=True)
    if decision == 'rejected':
        sigs[699]['flipped_on_last_bar'] = True
        sigs[698]['flipped_on_last_bar'] = True
    if decision == 'unknown':
        data[5]['open'] = 200
    if catchup:
        data.append(bars(703)[-1])
        sigs.append(dict(sigs[-1], time=data[-1]['time'], entry_armed=False))
    monkeypatch.setattr(indicators, 'signal_series', lambda b, **k: sigs[:len(b)])
    monkeypatch.setattr(config, 'DST_SHADOW_FILTERS_ENABLED', enabled)
    archive_path = path / 'shadow.sqlite'
    monkeypatch.setattr(config, 'DST_SHADOW_DB_PATH', archive_path)
    monkeypatch.setattr(config, 'DST_DREX_RISK_GATE', True)
    monkeypatch.setattr(config, 'DST_DREX_RISK_GATE_MODE', mode)
    calls = []

    def gate(*args, **kwargs):
        calls.append(copy.deepcopy((args, kwargs)))
        return dict(action=action, status='ok', reasons=['fixture'])

    monkeypatch.setattr(drex_adapter, 'dst_risk_gate', gate)
    bridge = FakeBridge(data, data[-1]['time'])
    worker, store, notifier = _worker(path, bridge, _contracts(path, status='unavailable'), monkeypatch)
    worker.server_offset_hours = 2
    alerts = []
    worker._alert = lambda *a, **k: alerts.append((a, k))
    worker._dst_market_context = lambda *a: {}
    worker._dst_tracker = DemaSupertrendTracker(store)
    worker._dst_tracker.last_bar['EURUSD|M15'] = data[699]['time']
    worker._dst_tracker._persist()
    monkeypatch.setattr(store, 'list_bars', lambda symbol, *a, **k: data if symbol == 'EURUSD' else [])

    def fail(*args, **kwargs):
        raise OSError('injected')

    if failure == 'import':
        real_import = builtins.__import__

        def guarded_import(name, *args, **kwargs):
            if name == 'services.dst_shadow_capture':
                raise ImportError('injected')
            return real_import(name, *args, **kwargs)

        monkeypatch.setattr(builtins, '__import__', guarded_import)
    elif failure in ('init', 'features', 'write', 'checkpoint'):
        target, attr = {'init': (shadow, 'load_manifest'), 'features': (shadow, 'feature_series'),
                        'write': (DstShadowStore, 'append_batch'), 'checkpoint': (shadow, 'checkpoint')}[failure]
        monkeypatch.setattr(target, attr, fail)
    elif failure == 'annotate':
        annotate = worker._dst_tracker.annotate
        monkeypatch.setattr(worker._dst_tracker, 'annotate',
                            lambda trade, **kw: fail() if 'shadow_filter' in kw else annotate(trade, **kw))
    worker._dema_supertrend_alerts()
    rows = DstShadowStore(archive_path, readonly=True).read_records('observation') if archive_path.exists() else []
    trades = [{k: v for k, v in t.items() if k != 'shadow_filter'} for t in store.dst_history(limit=100)['items']]
    return dict(trades=trades, alerts=alerts, notifications=notifier.sent, seen=set(store.get_value('dst_last_signal', {})),
                drex_calls=calls, get_rates_count=sum(a == 'GET_RATES' for a, _ in bridge.commands), rows=rows,
                worker=worker, store=store, data=data, archive=archive_path)


@pytest.mark.parametrize('decision', ['kept', 'rejected', 'unknown'])
def test_dst_shadow_kept_rejected_unknown_preserve_alerts(tmp_path, monkeypatch, decision):
    with monkeypatch.context() as mp:
        disabled = _shadow_cycle(tmp_path / 'disabled', mp, enabled=False, decision=decision)
    enabled = _shadow_cycle(tmp_path / 'enabled', monkeypatch, enabled=True, decision=decision)
    for key in ('trades', 'alerts', 'notifications', 'seen', 'drex_calls', 'get_rates_count'):
        assert enabled[key] == disabled[key]
    assert enabled['rows'][-1]['payload']['decisions']['combined'] == decision
    assert disabled['rows'] == []


@pytest.mark.parametrize('failure', ['init', 'import', 'features', 'write', 'annotate', 'checkpoint'])
def test_dst_shadow_failure_does_not_skip_close_or_signal_alert(tmp_path, monkeypatch, failure):
    result = _shadow_cycle(tmp_path, monkeypatch, enabled=True, failure=failure)
    assert {a[0] for a, _ in result['alerts']} == {'DST_TRADE_CLOSED', 'DST_SIGNAL'}
    assert len(result['trades']) == 2


def test_dst_shadow_multiple_catchup_entries(tmp_path, monkeypatch):
    result = _shadow_cycle(tmp_path, monkeypatch, enabled=True, catchup=True)
    assert [r['payload']['entry_time'] for r in result['rows']] == [b['time'] for b in result['data'][700:702]]
    assert [a[0] for a, _ in result['alerts']] == ['DST_TRADE_CLOSED']


def test_dst_shadow_restart_does_not_duplicate_observations(tmp_path, monkeypatch):
    from services.storage.dst_shadow_store import DstShadowStore

    result = _shadow_cycle(tmp_path, monkeypatch, enabled=True)
    restarted, _, _ = _worker(tmp_path, result['worker'].bridge, result['worker'].contracts, monkeypatch)
    restarted.server_offset_hours = 2
    monkeypatch.setattr(restarted.store, 'list_bars', lambda symbol, *a, **k: result['data'] if symbol == 'EURUSD' else [])
    restarted._dema_supertrend_alerts()
    archive = DstShadowStore(result['archive'], readonly=True)
    assert len(archive.read_records('observation')) == 2
    assert len(archive.read_records('batch')) == 1


@pytest.mark.parametrize('action,alerts', [('GO', 2), ('NO_GO', 1)])
def test_existing_drex_enforce_unchanged(tmp_path, monkeypatch, action, alerts):
    result = _shadow_cycle(tmp_path, monkeypatch, enabled=True, mode='enforce', action=action)
    assert len(result['alerts']) == alerts
    assert len(result['rows']) == 2


def test_dst_shadow_disabled_does_not_import_capture(tmp_path, monkeypatch):
    result = _shadow_cycle(tmp_path, monkeypatch, enabled=False, failure='import')
    assert not result['archive'].exists()
    assert len(result['alerts']) == 2


class FakeBridge:
    """Answers read-only commands like the worker would."""

    def __init__(self, bars, tick_time: str, connected=True, m5_bars=None):
        self.bars = bars
        self.m5_bars = m5_bars or []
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
            bars = self.m5_bars if payload["timeframe"] == "M5" else self.bars
            return {"success": True, "result": {"symbol": payload["symbol"], "timeframe": payload["timeframe"], "bars": bars,
                                                "last_closed_time": bars[-1]["time"] if bars else None, "server_utc_offset_hours": 2.0}}
        if action == "GET_TICKS":
            last = self.bars[-1]["close"]
            return {"success": True, "result": {"ticks": {s: {"bid": last - 0.4, "ask": last - 0.38, "time": self.tick_time} for s in payload["symbols"]}}}
        return {"success": False, "error": "unsupported"}


class FakeStorage:
    def load_watchlist(self):
        return ["EURUSD"]


class SuffixedAssetBridge(FakeBridge):
    """Another broker exposes the same instrument with a market-data suffix."""

    def wait_for_result(self, command_id, timeout=None):
        action, _ = self.commands[int(command_id[1:]) - 1]
        if action == "GET_ASSETS":
            return {"success": True, "result": [
                {"symbol": "XAUUSD.s"}, {"symbol": "EURUSD.s"},
                {"symbol": "US30.s"}, {"symbol": "JPN225.s"},
            ]}
        return super().wait_for_result(command_id, timeout=timeout)


class SuffixedStorage(FakeStorage):
    def load_watchlist(self):
        return ["XAUUSD", "EURUSD", "US30", "JPN225", "PLATINUM"]


class FakeNotifier:
    def __init__(self):
        self.sent = []

    def notify(self, kind, title, lines, *, tag=None, url=None):
        self.sent.append((kind, title))
        return {"sent": True, "reason": None}

    def status(self):
        return {"sent": len(self.sent)}


def _contracts(tmp_path, status="live"):
    (tmp_path / "universe.v1.json").write_text(json.dumps({"schema_version": 1, "status": status, "generated_at": datetime.now(tz=timezone.utc).isoformat(),
                                                           "items": [{"symbol": "XAUUSD"}, {"symbol": "US30"}, {"symbol": "PLATINUM"}]}), encoding="utf-8")
    (tmp_path / "context.v1.json").write_text(json.dumps({"schema_version": 1, "contract": "context", "status": status, "generated_at": datetime.now(tz=timezone.utc).isoformat(),
                                                          "scores": [{"symbol": "XAUUSD", "direction": "bullish", "score": 4}], "high_impact_events": []}), encoding="utf-8")
    return aw.ContractReader(tmp_path, 6 * 3600)


def _worker(tmp_path, bridge, contracts, monkeypatch):
    monkeypatch.setattr(config, "ICT_TIMEFRAMES", ["H4", "M15"])
    monkeypatch.setattr(config, "ICT_HTF_TIMEFRAME", "H4")
    monkeypatch.setattr(config, "ICT_TICK_POLL_SECONDS", 0)
    monkeypatch.setattr(config, "ICT_IDEA_MIN_SCORE", 55)
    monkeypatch.setattr(config, "ICT_NOTIFY_MIN_SCORE", 70)
    monkeypatch.setattr(config, "ICT_DAILY_SUMMARY", False)
    monkeypatch.setattr(config, "ICT_WEEKLY_REPORT", False)
    monkeypatch.setattr(config, "SHARED_CONTRACTS_DIR", tmp_path / "out")
    monkeypatch.setattr(config, "DATA_DIR", tmp_path / "data")
    store = SQLiteStore(tmp_path / "ops.sqlite")
    notifier = FakeNotifier()
    worker = aw.IctAlertWorker(bridge=bridge, store=store, storage=FakeStorage(), notifier=notifier, contracts=contracts)
    return worker, store, notifier


def _server_now_iso(offset_hours=2.0):
    return (datetime.now(tz=timezone.utc).replace(tzinfo=None) + timedelta(hours=offset_hours)).isoformat(timespec="seconds")


def test_cycle_maps_universe_persists_zones_setups_and_ideas(tmp_path, monkeypatch):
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
    setups = store.list_setups()
    assert setups and setups[0]["direction"] == "long"

    status = store.get_value("ict_worker_status")
    assert status["state"] == "RUNNING"
    assert status["universe"]["mapped"] == 3
    assert status["server_utc_offset_hours"] == 2.0 and status["engine_version"]
    assert "ideas" in status and "notifications" in status
    # Fase 0.1: o export periódico de zones.v1.json foi removido (~250MB/dia sem leitores).
    assert not (tmp_path / "out" / "zones.v1.json").exists()
    assert all(action in {"GET_ASSETS", "GET_RATES", "GET_TICKS"} for action, _ in bridge.commands)


def test_universe_resolves_watchlist_against_suffixed_broker_catalog(tmp_path, monkeypatch):
    bridge = SuffixedAssetBridge(_bullish_setup_series(True), tick_time=_server_now_iso())
    contracts = aw.ContractReader(tmp_path / "missing-contracts", 3600)
    worker, store, _ = _worker(tmp_path, bridge, contracts, monkeypatch)
    worker.storage = SuffixedStorage()

    worker.refresh_universe(force=True)

    assert worker.symbols == {
        "XAUUSD.s": "XAUUSD", "EURUSD.s": "EURUSD",
        "US30.s": "US30", "JPN225.s": "JPN225",
    }
    assert worker.mapping["PLATINUM"]["status"] == "unmapped"
    assert worker.universe_error is None
    health = {h["canonical_symbol"]: h for h in store.list_ict_health()}
    assert health["XAUUSD"]["symbol"] == "XAUUSD.s"


def test_universe_resolution_failure_preserves_previous_broker_names(tmp_path, monkeypatch):
    bridge = FakeBridge(_bullish_setup_series(True), tick_time=_server_now_iso())
    worker, store, _ = _worker(tmp_path, bridge, _contracts(tmp_path), monkeypatch)
    previous = {"OLD_XAUUSD": "XAUUSD"}
    worker.symbols = dict(previous)
    worker.mapping = {"XAUUSD": {"canonical_symbol": "XAUUSD", "broker_symbol": "OLD_XAUUSD", "status": "mapped", "candidates": ["OLD_XAUUSD"]}}
    worker._command = lambda action, payload, timeout=20.0: [] if action == "GET_ASSETS" else (_ for _ in ()).throw(AssertionError(action))

    worker.refresh_universe(force=True)

    assert worker.symbols == previous
    assert worker.universe_error is not None
    assert "universe_resolution_empty" in worker.universe_error


def test_stall_watchdog_notifies_when_no_progress_and_no_market_alert(tmp_path, monkeypatch):
    bridge = FakeBridge(_bullish_setup_series(True), tick_time=_server_now_iso())
    worker, store, notifier = _worker(tmp_path, bridge, _contracts(tmp_path), monkeypatch)
    worker.symbols = {"GOLD": "XAUUSD"}
    stale = worker.started_at - 7200
    worker._stall_last_progress_at = stale
    worker._stall_last_market_alert_at = stale

    assert worker.maybe_stall_watchdog() == "no_progress_no_alert"
    assert [kind for kind, _ in notifier.sent] == ["system_stall"]
    assert [a["type"] for a in store.list_alerts()] == ["SYSTEM_STALL"]
    assert worker._stall_active is True
    assert worker._stall_last_stall_alert_at > 0

    # A reminder is not a new desktop notification on the next cycle.
    assert worker.maybe_stall_watchdog() == "no_progress_no_alert"
    assert len(notifier.sent) == 1


def test_stall_watchdog_does_not_notify_for_quiet_market_with_progress(tmp_path, monkeypatch):
    bridge = FakeBridge(_bullish_setup_series(True), tick_time=_server_now_iso())
    worker, _, notifier = _worker(tmp_path, bridge, _contracts(tmp_path), monkeypatch)
    worker.symbols = {"GOLD": "XAUUSD"}
    worker._stall_last_progress_at = worker.started_at
    worker._stall_last_market_alert_at = worker.started_at - 20000

    assert worker.maybe_stall_watchdog() is None
    assert notifier.sent == []


def test_a_successful_cycle_does_not_keep_errors_from_an_earlier_outage(tmp_path, monkeypatch):
    bars = _bullish_setup_series(True)
    bridge = FakeBridge(bars, tick_time=_server_now_iso())
    worker, store, _ = _worker(tmp_path, bridge, _contracts(tmp_path), monkeypatch)
    worker.errors = ["universe: GET_ASSETS timed out"] * 5

    worker.run_cycle(force=True)

    status = store.get_value("ict_worker_status")
    assert status["state"] == "RUNNING"
    assert status["recent_errors"] == []


def test_setups_become_ideas_and_m5_is_read_only_near_the_zone(tmp_path, monkeypatch):
    bars = _bullish_setup_series(True)
    bridge = FakeBridge(bars, tick_time=_server_now_iso())
    worker, store, _ = _worker(tmp_path, bridge, _contracts(tmp_path), monkeypatch)
    # The synthetic bars are from March: the lifecycle clock must be too, or every idea is past its horizon.
    monkeypatch.setattr(aw, "server_now_from_offset", lambda _offset: datetime.fromisoformat(bars[-1]["time"]) + timedelta(minutes=40))
    store.upsert_bars("GOLD", "M15", bars, keep=0)
    t = bars[-1]["time"]
    last = bars[-1]["close"]

    def setup(sid, entry, symbol_offset=0.0):
        return {"setup_id": sid, "zone_id": f"z{sid}", "zone_kind": "OB", "bias": "bullish", "direction": "long", "score": 75, "tier": "A",
                "zone_bottom": entry - 0.3, "zone_top": entry, "symbol": "GOLD", "timeframe": "M15", "confluences": ["c"],
                "levels": {"entry_ref": entry, "stop": entry - 0.8, "target": entry + 3.3, "target_name": "EQH", "atr": 1.0},
                "created_bar_time": t, "detected_bar_time": t, "features": {"rr": 4.1}}

    worker._persist_timeframe("GOLD", "XAUUSD", "M15", _minimal_result([], [setup("far", last - 2.5)]), "bullish", bars)
    idea = store.get_idea("far")
    assert idea["state"] == "armada" and idea["symbol"] == "GOLD" and idea["canonical_symbol"] == "XAUUSD"
    assert [a["type"] for a in store.list_alerts()] == ["IDEA_ARMED"]

    bridge.commands.clear()
    worker.track_ideas()
    assert [a for a, _ in bridge.commands] == []               # 2.5 ATR above the zone: the M15 bars are enough

    worker._persist_timeframe("GOLD", "XAUUSD", "M15", _minimal_result([], [setup("near", last - 0.4)]), "bullish", bars)
    worker.next_m5_run.clear()
    worker.track_ideas()
    m5_calls = [p for a, p in bridge.commands if a == "GET_RATES"]
    assert m5_calls == [{"symbol": "GOLD", "timeframe": "M5", "count": 300}]
    assert set(worker.tracker.active) == {"far", "near"}       # both still followed
    worker.track_ideas()                                       # same M5 bar: not read again
    assert len([a for a, _ in bridge.commands if a == "GET_RATES"]) == 1
    worker.next_m5_run.clear()
    worker.track_ideas()                                       # next M5 close: a short refresh
    assert [p["count"] for a, p in bridge.commands if a == "GET_RATES"] == [300, 120]


def test_m5_reads_pause_while_the_mt5_worker_is_behind_and_back_off_after_failures(tmp_path, monkeypatch):
    bars = _bullish_setup_series(True)
    bridge = FakeBridge(bars, tick_time=_server_now_iso())
    worker, store, _ = _worker(tmp_path, bridge, _contracts(tmp_path), monkeypatch)
    monkeypatch.setattr(aw, "server_now_from_offset", lambda _offset: datetime.fromisoformat(bars[-1]["time"]) + timedelta(minutes=40))
    store.upsert_bars("GOLD", "M15", bars, keep=0)
    last, t = bars[-1]["close"], bars[-1]["time"]
    worker._persist_timeframe("GOLD", "XAUUSD", "M15", _minimal_result([], [{
        "setup_id": "s1", "zone_id": "z1", "zone_kind": "OB", "bias": "bullish", "direction": "long", "score": 75, "tier": "A",
        "zone_bottom": last - 0.6, "zone_top": last - 0.3, "symbol": "GOLD", "timeframe": "M15", "confluences": [],
        "levels": {"entry_ref": last - 0.3, "stop": last - 1.0, "target": last + 3.0, "target_name": "EQH", "atr": 1.0},
            "created_bar_time": t, "detected_bar_time": t, "features": {"rr": 4.7}}]), "bullish", bars)
    bridge.commands.clear()
    monkeypatch.setattr(worker, "ticks_fresh", lambda: False)
    worker.track_ideas()
    assert bridge.commands == []                               # snapshot stale: no extra load on MT5

    monkeypatch.setattr(worker, "ticks_fresh", lambda: True)
    monkeypatch.setattr(worker, "_command", lambda *a, **k: (_ for _ in ()).throw(TimeoutError("GET_RATES timed out")))
    worker.next_m5_run.clear()
    worker.track_ideas()
    assert worker.m5_backoff["GOLD"] > __import__("time").time() + 600
    assert any("GOLD M5" in e for e in worker.errors)


def test_structural_events_feed_only_after_the_first_cycle_and_never_notify(tmp_path, monkeypatch):
    bars = _bullish_setup_series(True)
    bridge = FakeBridge(bars, tick_time="2020-01-01T00:00:00")
    worker, store, notifier = _worker(tmp_path, bridge, _contracts(tmp_path), monkeypatch)
    ev1 = {"time": bars[-6]["time"], "type": "CHOCH", "direction": "bullish", "price": 100.0, "swing_time": bars[-8]["time"], "index": 1}
    ev2 = {"time": bars[-3]["time"], "type": "BOS", "direction": "bullish", "price": 101.0, "swing_time": bars[-5]["time"], "index": 2}
    sw = {"time": bars[-4]["time"], "pool": "EQL", "pool_price": 99.0, "direction": "bullish", "major": True, "raid_bars": 2}
    worker._persist_timeframe("GOLD", "XAUUSD", "M15", _minimal_result([], [], events=[ev1]), "bullish", bars)
    assert store.list_alerts() == []                           # baseline cycle never replays history
    worker._persist_timeframe("GOLD", "XAUUSD", "M15", _minimal_result([], [], events=[ev1, ev2], sweeps=[sw]), "bullish", bars)
    types = [a["type"] for a in store.list_alerts()]
    assert types.count("MSS_CONFIRMED") == 1 and types.count("SWEEP_DETECTED") == 1
    assert notifier.sent == []
    jsonl = tmp_path / "data" / "ict" / "alerts.v1.jsonl"
    assert jsonl.exists() and len(jsonl.read_text(encoding="utf-8").strip().splitlines()) == len(store.list_alerts())


def test_no_zone_proximity_alerts_any_more(tmp_path, monkeypatch):
    bars = _bullish_setup_series(True)
    bridge = FakeBridge(bars, tick_time=_server_now_iso())
    worker, store, notifier = _worker(tmp_path, bridge, _contracts(tmp_path), monkeypatch)
    # Calendar alerts depend on the real clock (NY killzone windows); this test is
    # about zone-proximity alerts, so keep the calendar out of the notification set.
    worker._killzone_alerts = lambda *a, **k: None
    worker.run_cycle(force=True)
    worker.next_structure_run.clear()
    worker.run_cycle(force=True)
    types = {a["type"] for a in store.list_alerts()}
    assert not (types & {"PRICE_APPROACHING", "PRICE_IN_ZONE", "PRICE_AT_CE", "ZONE_CREATED", "SETUP_READY", "ZONE_INVALIDATED"})
    assert all(kind in {"armed", "in_zone", "confirmed", "target", "stop", "timeout", "cancelled"} for kind, _ in notifier.sent)


def test_killzone_boundaries_notify_once_and_survive_restart(tmp_path, monkeypatch):
    bridge = FakeBridge(_bullish_setup_series(True), tick_time=_server_now_iso())
    worker, store, notifier = _worker(tmp_path, bridge, _contracts(tmp_path), monkeypatch)

    # January: server UTC+2, so 08:30 server is New York 01:30 (London pre-open).
    pre_open = datetime(2026, 1, 15, 8, 30)
    opening = datetime(2026, 1, 15, 9, 0)
    closing = datetime(2026, 1, 15, 11, 30)
    for instant in (pre_open, opening, closing):
        worker._killzone_alerts(instant, 2.0)

    assert [kind for kind, _ in notifier.sent] == ["killzone", "killzone", "killzone"]
    assert [a["type"] for a in store.list_alerts()][::-1] == ["KILLZONE_PRE_OPEN", "KILLZONE_OPEN", "KILLZONE_CLOSING"]

    restarted = aw.IctAlertWorker(bridge=bridge, store=store, storage=FakeStorage(), notifier=notifier,
                                  contracts=_contracts(tmp_path))
    restarted._killzone_alerts(closing, 2.0)
    assert len(notifier.sent) == 3


def test_killzone_notifications_do_not_replay_stale_boundaries(tmp_path, monkeypatch):
    bridge = FakeBridge(_bullish_setup_series(True), tick_time=_server_now_iso())
    worker, store, notifier = _worker(tmp_path, bridge, _contracts(tmp_path), monkeypatch)

    # London opened at New York 02:00. At 02:10 the 3-minute delivery grace
    # has elapsed, so a newly started worker must remain silent.
    worker._killzone_alerts(datetime(2026, 1, 15, 9, 10), 2.0)
    assert notifier.sent == []
    assert not [a for a in store.list_alerts() if a["type"] == "KILLZONE_OPEN"]


def test_contract_future_generated_at_is_not_fresh(tmp_path):
    future = (datetime.now(tz=timezone.utc) + __import__("datetime").timedelta(days=365)).isoformat()
    (tmp_path / "universe.v1.json").write_text(json.dumps({"schema_version": 1, "status": "live", "generated_at": future, "symbols": ["XAUUSD"]}), encoding="utf-8")
    contracts = aw.ContractReader(tmp_path, 3600)
    assert contracts.universe() == []
    assert contracts._age({"generated_at": future}) is None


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
    # structural-only (zones/setups/ideas), live prices paused (no GET_TICKS).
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


def test_killzone_schedule_runs_while_mt5_worker_is_unavailable(tmp_path, monkeypatch):
    class DeadBridge(FakeBridge):
        def read_snapshot(self, max_age=None):
            return None

    bridge = DeadBridge(_bullish_setup_series(True), tick_time=_server_now_iso(), connected=False)
    worker, _, notifier = _worker(tmp_path, bridge, _contracts(tmp_path), monkeypatch)
    monkeypatch.setattr(aw, "server_now_from_offset", lambda _offset: datetime(2026, 1, 15, 8, 30))

    worker.run_cycle(force=True)

    assert [kind for kind, _ in notifier.sent] == ["killzone"]


def test_vp_diagnostic_runs_before_worker_ready_early_return(tmp_path, monkeypatch):
    class DeadBridge(FakeBridge):
        def read_snapshot(self, max_age=None):
            return None

    bridge = DeadBridge(_bullish_setup_series(True), tick_time=_server_now_iso(), connected=False)
    worker, store, _ = _worker(tmp_path, bridge, _contracts(tmp_path), monkeypatch)
    events = []
    monkeypatch.setattr(config, "ICT_VP_DIAGNOSTIC_ENABLED", True)

    def diagnostic(actual_store, *, max_seconds):
        events.append(("vp_diagnostic", actual_store, max_seconds))
        return {"status": "running"}

    monkeypatch.setattr(aw.vp_runner, "run_chunk", diagnostic)
    monkeypatch.setattr(worker, "worker_ready", lambda: events.append(("worker_ready",)) or False)

    worker.run_cycle()

    assert [event[0] for event in events[:2]] == ["vp_diagnostic", "worker_ready"]
    assert events[0][1] is store and events[0][2] == config.ICT_VP_DIAGNOSTIC_MAX_SECONDS
    assert store.get_value("ict_worker_status")["state"] == "WAITING_WORKER"
    assert bridge.commands == []


def test_vp_diagnostic_exception_cannot_break_market_alerts(tmp_path, monkeypatch):
    bars = _bullish_setup_series(True)
    bridge = FakeBridge(bars, tick_time=_server_now_iso())
    worker, store, _ = _worker(tmp_path, bridge, _contracts(tmp_path), monkeypatch)
    monkeypatch.setattr(config, "ICT_VP_DIAGNOSTIC_ENABLED", True)
    monkeypatch.setattr(aw.vp_runner, "run_chunk", lambda *_args, **_kwargs: (_ for _ in ()).throw(RuntimeError("VP failed")))

    worker.run_cycle(force=True)

    assert any(error.startswith("vp_diagnostic: VP failed") for error in worker.errors)
    assert store.list_zones(symbol="XAUUSD", timeframe="M15")
    assert store.list_setups()
    assert store.list_ideas(source=None)
    assert store.list_alerts()
    assert any(action == "GET_RATES" for action, _ in bridge.commands)


def test_minutes_to_next_event():
    now = datetime(2026, 3, 2, 12, 0, tzinfo=timezone.utc)
    events = [{"currency": "USD", "scheduled_at": "2026-03-02T12:20:00+00:00"}, {"currency": "EUR", "scheduled_at": "2026-03-02T12:05:00+00:00"}]
    assert aw.minutes_to_next_event(events, {"USD"}, now) == 20
    assert aw.minutes_to_next_event(events, None, now) == 5
    assert aw.minutes_to_next_event(events, {"JPY"}, now) is None


def test_next_close_delay_follows_the_server_clock():
    # 12:03:00 server time (UTC+2) -> the M5 bar closes at 12:05:00, checked 10 s later.
    epoch = datetime(2026, 10, 20, 10, 3, tzinfo=timezone.utc).timestamp()
    assert aw._next_close_delay(300, 2.0, epoch) == 130
    assert aw._next_close_delay(300, 2.0, epoch + 115) == 30   # never sooner than 30 s


def test_alert_worker_and_api_never_import_mt5_or_runtime():
    root = Path(__file__).resolve().parents[1]
    for rel in ("services/ict/alert_worker.py", "services/ict/engine.py", "services/ict/ideas.py", "services/ict/idea_tracker.py",
                "services/ict/calibration.py", "services/ict/notifier.py", "services/ict/backfill.py", "api/main.py",
                "services/storage/sqlite_store.py", "services/trade_analytics_service.py",
                "services/context/market_context.py"):
        tree = ast.parse((root / rel).read_text(encoding="utf-8"))
        names = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                names.update(alias.name for alias in node.names)
            elif isinstance(node, ast.ImportFrom) and node.module:
                names.add(node.module)
        assert not any(n.startswith("MetaTrader5") for n in names), rel
        assert not any(n.startswith("pandas") for n in names), rel
        assert "services.operational_runtime" not in names, rel
        assert not any("edgefinder" in n.lower() for n in names), rel


def _minimal_result(zones, setups, events=None, sweeps=None):
    return {"status": "ok", "zones": zones, "setups": setups, "structure": {"events": events or []},
            "sweeps": sweeps or [], "retired_zone_ids": [], "atr": 1.0}


def test_news_blackout_is_symmetric():
    now = datetime(2026, 3, 2, 12, 0, tzinfo=timezone.utc)
    recent = [{"currency": "USD", "scheduled_at": "2026-03-02T11:40:00+00:00"}]
    old = [{"currency": "USD", "scheduled_at": "2026-03-02T11:20:00+00:00"}]
    assert aw.minutes_to_next_event(recent, {"USD"}, now) == -20   # ainda no blackout pos-evento
    assert aw.minutes_to_next_event(old, {"USD"}, now) is None     # fora da janela
