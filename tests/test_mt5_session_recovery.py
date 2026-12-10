"""Session recovery uses the real service/owner with only the native MT5 mocked.

No terminal, credential file, order, service restart or operational data is used.
"""
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace as NS
import threading
import time

import pytest

import services.circuit_breaker as breakers
import services.mt5_service as module


class NativeSession:
    """External bridge fake: restart breaks IPC until initialize runs again."""

    def __init__(self):
        self.up = True
        self.init_ok = True
        self.account_ok = True
        self.positions_ok = True
        self.calls = []
        self.init_params = []
        self.error = (-10004, "simulated IPC unavailable")
        self.account = NS(login=123, balance=1000., equity=1010., margin=10.,
                          margin_free=1000., margin_level=10100., profit=10.,
                          credit=0., currency="USD", server="test-demo",
                          leverage=100, name="Test account")
        self.positions = (NS(ticket=7, identifier=70, symbol="TEST", type=0,
                             volume=1., price_open=100., price_current=101.,
                             profit=10., swap=0., comment="", sl=90., tp=120.,
                             time=1700000000, time_update=1700000100, magic=0),)
        self.symbols = (NS(name="TEST", description="Test symbol", digits=2, visible=True),)

    def record(self, name):
        self.calls.append((name, threading.get_ident()))

    def initialize(self, **params):
        self.record("initialize")
        self.init_params.append(params)
        self.up = self.init_ok
        return self.up

    def shutdown(self):
        self.record("shutdown")
        self.up = False

    def account_info(self):
        self.record("account_info")
        return self.account if self.up and self.account_ok else None

    def positions_get(self, **kwargs):
        self.record("positions_get")
        return self.positions if self.up and self.positions_ok else None

    def symbol_info(self, symbol):
        self.record("symbol_info")
        # Foreign currency exercises the native profit projections as well.
        return NS(currency_profit="EUR", visible=True, trade_tick_size=.01,
                  trade_tick_value=1., trade_tick_value_profit=1.,
                  trade_tick_value_loss=1., digits=2)

    def symbols_get(self):
        self.record("symbols_get")
        return self.symbols if self.up else None

    def order_calc_profit(self, kind, symbol, volume, opened, closed):
        self.record("order_calc_profit")
        return (closed - opened) * volume * 10

    def last_error(self):
        self.record("last_error")
        return self.error


@pytest.fixture
def session(monkeypatch):
    native = NativeSession()
    for name in ("initialize", "shutdown", "account_info", "positions_get",
                 "symbol_info", "symbols_get", "order_calc_profit", "last_error"):
        monkeypatch.setattr(module.mt5, name, getattr(native, name))

    def forbidden(*args, **kwargs):
        raise AssertionError("Unexpected native MT5 access in recovery tests")

    for name in ("order_send", "order_check", "terminal_info",
                 "copy_rates_from_pos", "symbol_info_tick", "symbol_select"):
        monkeypatch.setattr(module.mt5, name, forbidden)
    cb = breakers.CircuitBreaker(name="session-test")
    monkeypatch.setattr(breakers, "get_mt5_circuit_breaker", lambda: cb)
    clock = [1000.]
    monkeypatch.setattr(module, "time", NS(time=time.time, sleep=time.sleep,
                                          monotonic=lambda: clock[0]))
    service = module.MT5Service()
    yield service, native, clock, cb
    service._mt5_owner_stop.set()
    service._mt5_queue.put(None)
    service._mt5_owner_thread.join(3)
    assert not service._mt5_owner_thread.is_alive()


PARAMS = {"path": "C:/test/terminal64.exe", "login": 123,
          "password": "fake-only-secret", "server": "test-demo"}


@pytest.mark.parametrize("failed_read", ["account", "positions"])
def test_restart_invalidates_session_and_recovers_with_saved_parameters(session, failed_read):
    service, native, _, _ = session
    assert service.initialize(**PARAMS)[0]
    service._cache_ttl = 0
    assert service.get_account_info()["login"] == 123
    assert service.get_positions(force_refresh=True).ticket.tolist() == [7]
    native.up = False

    if failed_read == "account":
        assert service.get_account_info() is None
    else:
        assert service.get_positions(force_refresh=True).empty
        assert not service.last_positions_snapshot_valid

    assert not service.connected
    status = service.connection_status()
    assert status["last_error"]["code"] == -10004
    assert "IPC unavailable" in status["last_error"]["message"]
    # The next read owns one handshake; it must not default to another account.
    assert service.get_account_info()["account_key"].endswith(":123:test-demo")
    assert service.get_positions(force_refresh=True).ticket.tolist() == [7]
    assert service.last_positions_snapshot_valid
    assert service.connected
    assert native.init_params == [PARAMS, PARAMS]


@pytest.mark.parametrize("changed", ["login", "server"])
def test_implicit_recovery_refuses_a_different_account_and_resumes_original(session, changed):
    service, native, clock, _ = session
    assert service.initialize()[0]
    service._cache_ttl = 0
    native.up = False
    assert service.get_account_info() is None
    original = getattr(native.account, changed)
    setattr(native.account, changed, 999 if changed == "login" else "other-live")

    assert service.get_account_info() is None
    assert not service.connected
    assert service.get_positions(force_refresh=True).empty
    assert not service.last_positions_snapshot_valid
    assert service.connection_status()["last_error"]["operation"] == "account_identity"
    assert native.init_params == [{}, {}]

    setattr(native.account, changed, original)
    clock[0] += service.connection_status()["retry_in_seconds"]
    assert service.get_account_info()["login"] == 123
    assert service.get_positions(force_refresh=True).ticket.tolist() == [7]
    assert service.connected and service.last_positions_snapshot_valid


@pytest.mark.parametrize("positions", [(), (NS(ticket=99, symbol="TEST"),)])
def test_watch_rejects_other_identity_before_any_protection_mutation(
        session, recovery_runtime, monkeypatch, positions):
    from services.automation_watch import AutomationWatch
    service, native, _, _ = session
    control = recovery_runtime.automation
    control.replace_plan({"enabled": True, "take_profit_enabled": True,
                          "take_profit_value": 100., "operation_started": True})
    control.arm(True, service.get_automation_sample())
    saved = control.repository.path.read_bytes()
    effects = []
    for name in ("install_aggregate_take_profit", "remove_aggregate_take_profit",
                 "execute_automation_close"):
        monkeypatch.setattr(service, name, lambda *a, _name=name, **kw: effects.append(_name))
    native.account = NS(**{**vars(native.account), "login": 999, "server": "other-live"})
    native.positions = positions

    AutomationWatch(service, control).cycle()

    assert effects == []
    assert control.runtime.last_error == "account_changed_rearm_required"
    assert control.runtime.account_key == "test-demo:123"
    assert control.runtime.armed
    assert control.repository.path.read_bytes() == saved


def test_invalid_account_cannot_validate_old_positions_cache(session):
    service, native, _, _ = session
    assert service.initialize(**PARAMS)[0]
    assert not service.get_positions().empty
    service._cache_ttl = 0
    service._positions_cache_ttl = 60
    native.up = native.init_ok = False

    assert service.get_account_info() is None
    assert service.get_positions().empty
    assert not service.last_positions_snapshot_valid
    assert not service.connected


@pytest.mark.parametrize("missing", ["account_ok", "positions_ok"])
def test_handshake_requires_both_authoritative_reads(session, missing):
    service, native, _, _ = session
    setattr(native, missing, False)
    success, message = service.initialize(**PARAMS)
    assert not success
    assert not service.connected
    assert "-10004" in message


def test_concurrent_readers_share_failed_attempt_and_later_recovery(session):
    service, native, clock, _ = session
    assert service.initialize(**PARAMS)[0]
    service._cache_ttl = 0
    native.up = native.init_ok = False
    assert service.get_account_info() is None
    owner = service._mt5_owner_thread

    with ThreadPoolExecutor(max_workers=6) as pool:
        frames = list(pool.map(lambda _: service.get_positions(force_refresh=True), range(12)))

    assert all(frame.empty for frame in frames)
    assert not service.connected
    assert len(native.init_params) == 2  # initial + one shared retry
    retry = service.connection_status()["retry_in_seconds"]
    assert retry > 0
    native.init_ok = True
    clock[0] += retry
    with ThreadPoolExecutor(max_workers=6) as pool:
        accounts = list(pool.map(lambda _: service.get_account_info(), range(12)))
    assert all(account and account["login"] == 123 for account in accounts)
    assert len(native.init_params) == 3
    assert service._mt5_owner_thread is owner
    assert {ident for _, ident in native.calls} == {owner.ident}


def test_repeated_failures_back_off_exponentially_with_bounded_delay(session):
    service, native, clock, _ = session
    native.init_ok = False
    for attempts, delay in enumerate([2., 4., 8., 16., 30., 30.], start=1):
        assert service.get_account_info() is None
        status = service.connection_status()
        assert status["attempts"] == attempts
        assert status["retry_in_seconds"] == delay
        for _ in range(3):
            assert service.get_positions(force_refresh=True).empty
            assert not service.last_positions_snapshot_valid
        assert len(native.init_params) == attempts
        clock[0] += delay


def test_position_economics_and_projections_stay_on_owner(session):
    service, native, _, _ = session
    assert service.initialize(**PARAMS)[0]
    native.calls.clear()
    frame = service.get_positions(force_refresh=True)
    assert frame.ticket.tolist() == [7]
    assert frame.iloc[0].account_sensitivity_profit == pytest.approx(10.)
    assert "order_calc_profit" in [name for name, _ in native.calls]
    assert {ident for _, ident in native.calls} == {service._mt5_owner_thread.ident}


def test_native_diagnostic_is_captured_next_to_failed_read(session):
    service, native, _, _ = session
    assert service.initialize(**PARAMS)[0]
    native.calls.clear()
    native.up = False
    assert service.get_positions(force_refresh=True).empty
    names = [name for name, _ in native.calls]
    assert names[:2] == ["positions_get", "last_error"]
    native.error = (1, "overwritten by another call")
    assert service.connection_status()["last_error"]["code"] == -10004


def test_valid_empty_positions_remain_flat_without_reconnect_storm(session):
    service, native, _, _ = session
    native.positions = ()
    native.account.margin = native.account.profit = 0.
    assert service.initialize(**PARAMS)[0]
    for _ in range(3):
        assert service.get_positions(force_refresh=True).empty
        assert service.last_positions_snapshot_valid
        assert service.get_account_info()["profit"] == 0.
    assert service.connected
    assert len(native.init_params) == 1


def test_timeout_invalidates_without_creating_another_owner(session, monkeypatch):
    service, native, _, _ = session
    assert service.initialize(**PARAMS)[0]
    service._cache_ttl = 0
    entered, release = threading.Event(), threading.Event()

    def blocked_account():
        native.record("account_info")
        entered.set()
        assert release.wait(3)
        return native.account

    monkeypatch.setattr(module.mt5, "account_info", blocked_account)
    runner = service._run_with_timeout

    def short_wait(func, *args, **kwargs):
        return runner(func, *args, **{**kwargs, "timeout": .15})

    monkeypatch.setattr(service, "_run_with_timeout", short_wait)
    owner = service._mt5_owner_thread
    try:
        assert service.get_account_info() is None
        assert entered.is_set()
        assert not service.connected
        assert service.get_positions(force_refresh=True).empty
        assert not service.last_positions_snapshot_valid
    finally:
        release.set()
        runner(lambda: True, timeout=2.)
    assert service._mt5_owner_thread is owner
    assert len(native.init_params) == 1


def test_open_circuit_does_not_bypass_backpressure_to_reinitialize(session):
    service, native, _, cb = session
    assert service.initialize(**PARAMS)[0]
    service._cache_ttl = 0
    cb.force_open()
    assert service.get_account_info() is None
    assert not service.connected
    assert service.get_positions(force_refresh=True).empty
    assert not service.last_positions_snapshot_valid
    assert len(native.init_params) == 1


@pytest.mark.parametrize("reader", ["positions", "account", "symbols", "initialize"])
def test_session_backoff_cannot_close_half_open_circuit_without_native_probe(
        session, monkeypatch, reader):
    service, native, clock, cb = session
    monkeypatch.setattr(breakers, "time", NS(time=lambda: clock[0]))
    cb._recovery_timeout = 10.
    native.init_ok = False
    for delay in (2., 4., 8., 16.):
        assert service.get_account_info() is None
        clock[0] += delay
    assert service.get_account_info() is None  # now at the 30 s session backoff

    def unrelated_native_failure():
        raise RuntimeError("simulated independent native failure")

    for _ in range(3):
        service.run_serialized(unrelated_native_failure)
    assert cb.state is breakers.CircuitState.OPEN
    clock[0] += 10.
    assert cb.state is breakers.CircuitState.HALF_OPEN
    assert service.connection_status()["retry_in_seconds"] == 20.
    calls = list(native.calls)
    successes = cb.get_stats().total_successes

    if reader == "positions":
        assert service.get_positions(force_refresh=True).empty
        assert not service.last_positions_snapshot_valid
    elif reader == "account":
        assert service.get_account_info() is None
    elif reader == "symbols":
        with pytest.raises(RuntimeError, match="symbols_get"):
            service.get_symbols()
    else:
        assert not service.initialize()[0]

    assert native.calls == calls
    assert cb.state is breakers.CircuitState.HALF_OPEN
    assert cb.get_stats().total_successes == successes
    native.init_ok = True
    clock[0] += 20.
    assert service.get_positions(force_refresh=True).ticket.tolist() == [7]
    assert service.last_positions_snapshot_valid and service.connected
    assert cb.state is breakers.CircuitState.CLOSED


@pytest.mark.parametrize("reader", ["account", "positions"])
def test_cached_session_data_is_not_a_half_open_native_probe(session, monkeypatch, reader):
    service, native, clock, cb = session
    assert service.initialize(**PARAMS)[0]
    assert service.get_account_info()["login"] == 123
    assert not service.get_positions().empty
    service._cache_ttl = service._positions_cache_ttl = 60.
    monkeypatch.setattr(breakers, "time", NS(time=lambda: clock[0]))
    cb._recovery_timeout = 10.

    def native_failure():
        raise RuntimeError("simulated independent native failure")

    for _ in range(3):
        service.run_serialized(native_failure)
    clock[0] += 10.
    assert cb.state is breakers.CircuitState.HALF_OPEN
    calls = list(native.calls)
    if reader == "account":
        assert service.get_account_info()["login"] == 123
    else:
        assert service.get_positions().ticket.tolist() == [7]
        assert service.last_positions_snapshot_valid
    assert native.calls == calls
    assert cb.state is breakers.CircuitState.HALF_OPEN

    assert service.get_positions(force_refresh=True).ticket.tolist() == [7]
    assert cb.state is breakers.CircuitState.CLOSED


def test_late_initialize_cannot_validate_timed_out_attempt(session, monkeypatch):
    service, native, clock, _ = session
    entered, release = threading.Event(), threading.Event()
    initialize = native.initialize

    def slow_initialize(**params):
        entered.set()
        assert release.wait(3)
        return initialize(**params)

    monkeypatch.setattr(module.mt5, "initialize", slow_initialize)
    runner = service._run_with_timeout
    monkeypatch.setattr(service, "_run_with_timeout",
                        lambda func, *a, **kw: runner(func, *a, **{**kw, "timeout": .15}))
    owner = service._mt5_owner_thread
    try:
        assert not service.initialize(**PARAMS)[0]
        assert entered.is_set()
        assert not service.connected
    finally:
        release.set()
        runner(lambda: True, timeout=2.)
    assert not service.connected  # late successful native handshake is revoked
    clock[0] += service.connection_status()["retry_in_seconds"]
    assert service.initialize()[0]
    assert service._mt5_owner_thread is owner
    assert native.init_params == [PARAMS, PARAMS]


@pytest.mark.parametrize("stage,empty", [("positions_get", False), ("positions_get", True),
                                        ("symbol_info", False), ("account_info", False)])
def test_expired_acquisition_cannot_reconnect_return_or_cache_late_data(
        session, monkeypatch, stage, empty):
    service, native, _, _ = session
    assert service.initialize(**PARAMS)[0]
    service._cache_ttl = 0
    if empty:
        native.positions = ()
    entered, release = threading.Event(), threading.Event()
    read = getattr(native, stage)

    def blocked_read(*args, **kwargs):
        captured = read(*args, **kwargs)
        entered.set()
        assert release.wait(3)
        return captured

    monkeypatch.setattr(module.mt5, stage, blocked_read)
    runner = service._run_with_timeout
    monkeypatch.setattr(service, "_run_with_timeout",
                        lambda func, *a, **kw: runner(func, *a, **{**kw, "timeout": .15}))
    try:
        if stage == "account_info":
            assert service.get_account_info() is None
        else:
            assert service.get_positions(force_refresh=True).empty
            assert not service.last_positions_snapshot_valid
        assert entered.is_set() and not service.connected
        native.positions = ()
    finally:
        release.set()
        runner(lambda: True, timeout=2.)

    assert len(native.init_params) == 1  # revoked work never initiates recovery
    assert not service.connected
    assert service._positions_cache is None
    assert service._account_info_cache is None
    assert service.get_positions(force_refresh=True).empty
    assert service.last_positions_snapshot_valid  # fresh confirmed-flat acquisition
    assert len(native.init_params) == 2


def test_reconfiguration_revokes_entire_inflight_positions_acquisition(session, monkeypatch):
    service, native, _, cb = session
    assert service.initialize(**PARAMS)[0]
    entered, release = threading.Event(), threading.Event()

    def blocked_positions(**kwargs):
        captured = native.positions
        entered.set()
        assert release.wait(3)
        return captured

    monkeypatch.setattr(module.mt5, "positions_get", blocked_positions)
    with ThreadPoolExecutor(max_workers=1) as pool:
        pending = pool.submit(lambda: (service.get_positions(force_refresh=True),
                                       service.last_positions_snapshot_valid))
        try:
            assert entered.wait(2)
            cb.force_open()
            assert not service.initialize(**{**PARAMS, "password": "replacement-fake"})[0]
            native.positions = ()
        finally:
            release.set()
        frame, valid = pending.result(timeout=3)

    assert frame.empty and not valid
    assert len(native.init_params) == 1
    assert not service.connected
    assert service._positions_cache is None


def test_circuit_open_at_boot_does_not_forget_configured_parameters(session):
    service, native, _, cb = session
    cb.force_open()
    assert not service.initialize(**PARAMS)[0]
    assert native.init_params == []
    cb.reset()
    assert service.get_account_info()["login"] == 123
    assert native.init_params == [PARAMS]


def test_other_threads_recovery_does_not_validate_failed_frame(session):
    service, native, _, _ = session
    assert service.initialize(**PARAMS)[0]
    native.up = False
    assert service.get_positions(force_refresh=True).empty
    assert not service.last_positions_snapshot_valid
    with ThreadPoolExecutor(max_workers=1) as pool:
        frame, valid = pool.submit(lambda: (service.get_positions(force_refresh=True),
                                           service.last_positions_snapshot_valid)).result()
    assert frame.ticket.tolist() == [7] and valid
    assert not service.last_positions_snapshot_valid


def test_get_assets_reports_native_failure_instead_of_success_with_empty_list(session):
    from services.operational_runtime import OperationalRuntime
    service, native, _, _ = session
    assert service.initialize(**PARAMS)[0]
    runtime = object.__new__(OperationalRuntime)
    runtime.running, runtime.mt5 = True, service
    native.symbols = None
    native.calls.clear()

    with pytest.raises(RuntimeError, match=r"symbols_get.*-10004"):
        runtime.execute_command("GET_ASSETS")

    assert not service.connected
    names = [name for name, _ in native.calls]
    assert names[:2] == ["symbols_get", "last_error"]
    assert {ident for _, ident in native.calls} == {service._mt5_owner_thread.ident}
    native.symbols = (NS(name="TEST", digits=2, visible=True),)
    assert runtime.execute_command("GET_ASSETS")[0]["symbol"] == "TEST"
    assert len(native.init_params) == 2


def test_get_assets_keeps_genuine_empty_catalog_distinct_from_failure(session):
    from services.operational_runtime import OperationalRuntime
    service, native, _, _ = session
    assert service.initialize(**PARAMS)[0]
    runtime = object.__new__(OperationalRuntime)
    runtime.running, runtime.mt5 = True, service
    native.symbols = ()
    assert runtime.execute_command("GET_ASSETS") == []
    assert service.connected
    assert len(native.init_params) == 1


def test_closed_market_history_or_missing_bars_does_not_trigger_reconnect(session, monkeypatch):
    from services.operational_runtime import OperationalRuntime
    service, native, _, _ = session
    assert service.initialize(**PARAMS)[0]
    runtime = object.__new__(OperationalRuntime)
    runtime.running, runtime.mt5 = True, service
    monkeypatch.setattr(service, "get_server_utc_offset_hours", lambda symbol: None)
    bars = [{"time": stamp, "open": 100., "high": 102., "low": 99.,
             "close": 101., "tick_volume": 10, "spread": 2}
            for stamp in [1700000000, 1700000900]]
    monkeypatch.setattr(module.mt5, "copy_rates_from_pos", lambda *args: bars)
    response = runtime.execute_command("GET_RATES", {"symbol": "TEST", "timeframe": "M15"})
    assert response["count"] == 1  # old closed bars remain usable
    assert service.connected
    runtime._rates_cache.clear()
    monkeypatch.setattr(module.mt5, "copy_rates_from_pos", lambda *args: None)
    with pytest.raises(KeyError, match="No rates"):
        runtime.execute_command("GET_RATES", {"symbol": "TEST", "timeframe": "M15"})
    assert service.connected
    assert len(native.init_params) == 1


@pytest.fixture
def recovery_runtime(session, tmp_path, monkeypatch):
    from services.automation_control import AutomationControl
    from services.automation_repository import AutomationRepository
    from services.operational_bridge import OperationalBridge
    from services.operational_runtime import OperationalRuntime
    import services.data_storage as storage_module

    monkeypatch.setattr(storage_module, "DATA_DIR", tmp_path)
    monkeypatch.setattr(storage_module, "OPERATION_CYCLE_FILE", tmp_path / "cycle.json")
    service, _, _, _ = session
    assert service.initialize(**PARAMS)[0]
    service._cache_ttl = 0
    automation = AutomationControl(AutomationRepository(tmp_path / "protection.json"))
    automation.replace_plan({"enabled": True, "stop_loss_enabled": True,
                             "stop_loss_value": -100., "operation_started": True})
    runtime = OperationalRuntime(
        storage=storage_module.DataStorage(), mt5=service, positions=None,
        automation=automation,
        alerts=NS(enable_sound=False, get_sound_settings=lambda: {}, get_alert_history=lambda: []),
        journal=NS(summaries=lambda limit: [], statistics=lambda: {}),
        bridge=OperationalBridge(tmp_path / "bridge"),
    )
    runtime.running, runtime.state = True, "MONITORING"
    return runtime


@pytest.mark.parametrize("publication", ["poll", "status"])
def test_runtime_publishes_session_diagnosis_without_connection_parameters(
        session, recovery_runtime, publication):
    import json
    service, native, _, _ = session
    runtime = recovery_runtime
    runtime.poll_once()
    native.up = native.init_ok = False
    runtime.poll_once()
    if publication == "status":
        runtime._publish_status()
    payload = runtime.bridge.read_snapshot(max_age=None)

    diagnosis = payload["mt5_connection"]
    assert diagnosis["connected"] is False
    assert diagnosis["state"] == "backoff"
    assert diagnosis["attempts"] == 2
    assert diagnosis["consecutive_failures"] == 1
    assert diagnosis["retry_in_seconds"] > 0
    assert diagnosis["last_error"]["code"] == -10004
    assert diagnosis["last_error"]["operation"] == "initialize"
    serialized = json.dumps(diagnosis)
    for confidential in ("password", PARAMS["password"], PARAMS["path"], PARAMS["server"]):
        assert confidential not in serialized
    assert not payload["valid"] and payload["stale_data"]


@pytest.mark.parametrize("failed_read", ["account", "positions"])
def test_runtime_retains_last_good_and_protection_until_authoritative_recovery(
        session, recovery_runtime, failed_read):
    service, native, clock, _ = session
    runtime = recovery_runtime
    good = runtime.poll_once()
    assert good["valid"] and good["positions"][0]["ticket"] == 7
    saved_plan = runtime.automation.repository.path.read_bytes()
    revision = runtime.automation.revision
    if failed_read == "account":
        native.account_ok = False
    else:
        native.positions_ok = False
    native.init_ok = False

    for _ in range(2):
        degraded = runtime.poll_once()
        runtime._reconcile_on_boot()
        assert degraded["state"] == "DEGRADED"
        assert degraded["valid"] is False and degraded["stale_data"] is True
        assert degraded["account"] == good["account"]
        assert degraded["positions"] == good["positions"]
        assert degraded["operation_cycle"]["cycle_id"] == good["operation_cycle"]["cycle_id"]
        assert runtime.automation.repository.path.read_bytes() == saved_plan
        assert runtime.automation.revision == revision

    native.init_ok = native.account_ok = native.positions_ok = True
    native.account.equity, native.account.profit = 1020., 20.
    native.positions[0].profit = 20.
    clock[0] += service.connection_status()["retry_in_seconds"]
    recovered = runtime.poll_once()

    assert recovered["valid"] is True and recovered["stale_data"] is False
    assert recovered["state"] == "MONITORING" and recovered["error"] is None
    assert recovered["account"]["equity"] == 1020.
    assert recovered["positions"][0]["profit"] == 20.
    assert recovered["mt5_connection"]["state"] == "connected"
    assert recovered["mt5_connection"]["retry_in_seconds"] == 0
    assert recovered["operation_cycle"]["cycle_id"] == good["operation_cycle"]["cycle_id"]
    assert runtime.automation.repository.path.read_bytes() == saved_plan
    assert runtime.automation.revision == revision
