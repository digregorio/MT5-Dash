"""An allowlisted SDK double makes every non-read operation fail closed."""
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import datetime, timezone
from pathlib import Path
import threading
from types import SimpleNamespace

import pytest

from services.research.contracts import ResearchError
from services.research.providers.mt5 import MT5HistoricalProvider
from .helpers import START, descriptor, request


class SDK:
    TIMEFRAME_M5, TIMEFRAME_M15, TIMEFRAME_H1, TIMEFRAME_H4 = 5, 15, 60, 240
    SYMBOL_CHART_MODE_BID, SYMBOL_CHART_MODE_LAST = 0, 1

    def __init__(self, executable, data):
        self.calls = []
        self.terminal = SimpleNamespace(path=str(executable.parent), data_path=str(data))
        self.account = SimpleNamespace(server='Broker')
        self.rows = []
        self.init_ok = True
        self.info = SimpleNamespace(point=.01, trade_tick_size=.01, digits=2, chart_mode=0)

    def record(self, name, *args):
        self.calls.append((name, threading.get_ident(), args))

    def initialize(self, *args, **kwargs):
        self.record('initialize', *args)
        assert not kwargs, 'No account, password or terminal config permitted'
        return self.init_ok

    def terminal_info(self):
        self.record('terminal_info')
        return self.terminal

    def account_info(self):
        self.record('account_info')
        return self.account

    def symbol_select(self, symbol, enabled):
        self.record('symbol_select', symbol, enabled)
        return True

    def copy_rates_range(self, *args):
        self.record('copy_rates_range', *args)
        return self.rows

    def symbol_info(self, symbol):
        self.record('symbol_info', symbol)
        return self.info

    def last_error(self):
        self.record('last_error')
        return (-1, 'fixture unavailable')

    def shutdown(self):
        self.record('shutdown')

    def __getattr__(self, name):
        raise AssertionError('non-allowlisted SDK operation: ' + name)


@pytest.fixture
def case(tmp_path):
    exe = tmp_path / 'research' / 'terminal64.exe'
    exe.parent.mkdir()
    exe.touch()
    data = tmp_path / 'research-data'
    data.mkdir()
    live = tmp_path / 'operational'
    live.mkdir()
    live_exe = live / 'terminal64.exe'
    live_exe.touch()
    terminal = dict(executable=str(exe), expected_data_directory=str(data),
                    forbidden_executables=[str(live_exe)], forbidden_data_directories=[str(live)],
                    exclusive_research_ack=True, policy_exception_reference='fixture:not-real-approval',
                    provisioning_approval_reference='fixture:not-real-provisioning')
    sdk = SDK(exe, data)
    return SimpleNamespace(terminal=terminal, sdk=sdk, live=live, live_exe=live_exe)


def provider(case, **overrides):
    return MT5HistoricalProvider({**case.terminal, **overrides}, descriptor().source, sdk=case.sdk)


def names(case):
    return [name for name, _, _ in case.sdk.calls]


def test_missing_policy_exception_never_initializes(case):
    with pytest.raises(ResearchError, match='policy_exception_required'):
        provider(case, policy_exception_reference='').connect(allow_mt5=True)
    assert names(case) == []


def test_missing_provisioning_never_initializes(case):
    with pytest.raises(ResearchError, match='provisioning_required'):
        provider(case, provisioning_approval_reference=None).connect(allow_mt5=True)
    assert names(case) == []


def test_allow_flag_and_exclusive_ack_are_mandatory_before_sdk_calls(case):
    with pytest.raises(ResearchError, match='mt5_not_allowed'):
        provider(case).connect(allow_mt5=False)
    with pytest.raises(ResearchError, match='exclusive_research_required'):
        provider(case, exclusive_research_ack=False).connect(allow_mt5=True)
    assert names(case) == []


def test_rejects_operational_terminal_alias_before_symbol_select(case):
    alias = case.live_exe.parent / '..' / case.live_exe.parent.name / 'TERMINAL64.EXE'
    with pytest.raises(ResearchError, match='unsafe_terminal'):
        provider(case, executable=str(alias)).connect(allow_mt5=True)
    assert names(case) == []


def test_rejects_operational_executable_hardlink(case):
    exe = Path(case.terminal['executable'])
    exe.unlink()
    exe.hardlink_to(case.live_exe)
    with pytest.raises(ResearchError, match='unsafe_terminal'):
        provider(case).connect(allow_mt5=True)
    assert names(case) == []


def test_rejects_operational_data_alias_before_initialize(case):
    with pytest.raises(ResearchError, match='unsafe_terminal'):
        provider(case, expected_data_directory=str(case.live / '..' / case.live.name)).connect(allow_mt5=True)
    assert names(case) == []


def test_volume_root_exclusion_blocks_sdk_before_initialize(case):
    root = str(Path(case.terminal['executable']).anchor)
    with pytest.raises(ResearchError, match='unsafe_terminal'):
        provider(case, forbidden_data_directories=[root]).connect(allow_mt5=True)
    assert names(case) == []


def test_wrong_runtime_directory_is_detected_only_after_initialize(case):
    case.sdk.terminal.data_path = str(case.live)
    p = provider(case)
    with pytest.raises(ResearchError, match='unsafe_terminal'):
        p.connect(allow_mt5=True)
    assert names(case).count('initialize') == 1
    assert 'symbol_select' not in names(case)
    assert names(case)[-1] == 'shutdown'
    p.close()
    assert names(case).count('shutdown') == 1


def test_server_mismatch_is_not_silently_rebound(case):
    case.sdk.account.server = 'Different'
    with pytest.raises(ResearchError, match='source_server_mismatch'):
        provider(case).connect(allow_mt5=True)
    assert 'symbol_select' not in names(case)


def test_utc_half_open_request_uses_inclusive_api_end(case):
    req = request(end=START + 86400)
    row = dict(time=START, open=100., high=101., low=99., close=100., tick_volume=1, spread=0, real_volume=0)
    case.sdk.rows = [row, {**row, 'time': req.requested.end}, {**row, 'time': req.requested.end - 299}]
    p = provider(case)
    p.connect(allow_mt5=True)
    result = p.fetch(req)
    api_call = next(args for name, _, args in case.sdk.calls if name == 'copy_rates_range')
    assert api_call[2].isoformat() == '2020-01-01T00:00:00+00:00'
    assert api_call[3].isoformat() == '2020-01-01T23:59:59+00:00'
    assert tuple(b.open_time_utc for b in result.bars) == (START,)
    assert result.bars[0].source_time_raw == START
    assert result.bars[0].spread_points == 0
    assert result.source_metadata['filtered_not_closed'] == 1
    assert set(thread for _, thread, _ in case.sdk.calls) == {threading.get_ident()}
    p.close()


def test_none_captures_last_error_immediately_and_empty_is_not_error(case):
    p = provider(case)
    p.connect(allow_mt5=True)
    case.sdk.rows = None
    result = p.fetch(request())
    assert result.error_code == 'mt5:-1'
    assert result.error_message == 'fixture unavailable'
    assert names(case)[-2:] == ['copy_rates_range', 'last_error']
    case.sdk.rows = []
    result = p.fetch(request())
    assert result.bars == () and result.error_code is None
    p.close()


def test_wrong_thread_never_calls_sdk(case):
    p = provider(case)
    p.connect(allow_mt5=True)
    before = len(case.sdk.calls)
    with ThreadPoolExecutor(1) as executor:
        with pytest.raises(ResearchError, match='wrong_provider_thread'):
            executor.submit(p.fetch, request()).result()
    assert len(case.sdk.calls) == before
    p.close()


def test_shutdown_only_owned_connection_and_failed_init_error_is_immediate(case):
    p = provider(case)
    p.close()
    assert names(case) == []
    case.sdk.init_ok = False
    with pytest.raises(ResearchError, match='mt5_initialize_failed'):
        p.connect(allow_mt5=True)
    p.close()
    assert names(case) == ['initialize', 'last_error']


def test_unknown_metadata_is_preserved_not_guessed(case):
    case.sdk.info = SimpleNamespace()
    p = provider(case)
    p.connect(allow_mt5=True)
    info = p.metadata('GOLD')
    assert info.point_size is info.tick_size is info.digits is None
    assert info.price_basis == 'unknown'
    assert info.historical_assumption is None
    assert info.effective_range.start == info.metadata_asof
    p.close()


def test_unknown_terminal_keys_including_credentials_are_rejected(case):
    with pytest.raises(ResearchError, match='unknown_terminal_fields'):
        provider(case, password='not-a-real-secret')
    assert names(case) == []


def test_unconnected_fetch_and_foreign_source_are_rejected(case):
    p = provider(case)
    with pytest.raises(ResearchError, match='provider_not_connected'):
        p.fetch(request())
    p.connect(allow_mt5=True)
    before = len(case.sdk.calls)
    with pytest.raises(ResearchError, match='source_identity_mismatch'):
        p.fetch(request(descriptor('Other')))
    assert len(case.sdk.calls) == before
    p.close()


def test_shared_sdk_refuses_second_provider_before_initialize_or_shutdown(case):
    a, b = provider(case), provider(case)
    a.connect(allow_mt5=True)
    try:
        with pytest.raises(ResearchError, match='mt5_backend_in_use'):
            b.connect(allow_mt5=True)
        b.close()
        assert names(case) == ['initialize', 'terminal_info', 'account_info']
        assert a.fetch(request()).bars == ()
    finally:
        b.close()
        a.close()
    b.connect(allow_mt5=True)
    b.close()
    assert names(case).count('initialize') == 2
    assert names(case).count('shutdown') == 2


def test_shared_sdk_lease_is_held_during_initialize_on_another_thread(case):
    entered, release = threading.Event(), threading.Event()
    initialize = case.sdk.initialize

    def blocking_initialize(*args):
        if not entered.is_set():
            entered.set()
            assert release.wait(10), 'test did not release initialization'
        return initialize(*args)

    case.sdk.initialize = blocking_initialize
    a, b = provider(case), provider(case)

    def own_backend():
        try:
            a.connect(allow_mt5=True)
            return a.fetch(request()).bars
        finally:
            a.close()

    with ThreadPoolExecutor(1) as executor:
        future = executor.submit(own_backend)
        try:
            assert entered.wait(10), 'owner did not enter initialization'
            with pytest.raises(ResearchError, match='mt5_backend_in_use'):
                b.connect(allow_mt5=True)
            b.close()
            assert names(case) == []
        finally:
            b.close()
            release.set()
            assert future.result(timeout=10) == ()
    assert names(case).count('initialize') == 1
    assert names(case).count('shutdown') == 1


@pytest.mark.parametrize('failure', ['initialize_false', 'initialize_raise', 'runtime_mismatch', 'shutdown_raise'])
def test_shared_sdk_lease_released_after_failure(case, failure):
    a, b = provider(case), provider(case)
    a.connect(allow_mt5=True)
    try:
        with pytest.raises(ResearchError, match='mt5_backend_in_use'):
            b.connect(allow_mt5=True)
    finally:
        b.close()
        a.close()

    def fail(*args):
        raise RuntimeError('fixture SDK failure')

    if failure == 'initialize_false':
        case.sdk.init_ok = False
        with pytest.raises(ResearchError, match='mt5_initialize_failed'):
            a.connect(allow_mt5=True)
        case.sdk.init_ok = True
    elif failure == 'initialize_raise':
        initialize = case.sdk.initialize
        case.sdk.initialize = fail
        with pytest.raises(RuntimeError, match='fixture SDK failure'):
            a.connect(allow_mt5=True)
        case.sdk.initialize = initialize
    elif failure == 'runtime_mismatch':
        case.sdk.terminal.data_path = str(case.live)
        with pytest.raises(ResearchError, match='unsafe_terminal'):
            a.connect(allow_mt5=True)
        case.sdk.terminal.data_path = case.terminal['expected_data_directory']
    else:
        a.connect(allow_mt5=True)
        shutdown = case.sdk.shutdown
        case.sdk.shutdown = fail
        with pytest.raises(RuntimeError, match='fixture SDK failure'):
            a.close()
        case.sdk.shutdown = shutdown
    before = len(case.sdk.calls)
    a.close()
    assert len(case.sdk.calls) == before
    b.connect(allow_mt5=True)
    try:
        assert b.fetch(request()).bars == ()
    finally:
        b.close()
