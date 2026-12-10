"""Explicit read-only SDK boundary. Importing this module never imports MT5.

Safety acknowledgements are records of external approvals, not a mechanism
that proves isolation or grants permission. Real use remains a human G5 gate.
"""
from datetime import datetime, timezone
import math
from pathlib import Path
import threading

from ..contracts import Bar, FetchResult, InstrumentSpec, ResearchError, TIMEFRAME_SECONDS, TimeRange, immutable
from ..identity import paths_overlap

_FIELDS = frozenset({'executable', 'expected_data_directory', 'forbidden_executables',
                     'forbidden_data_directories', 'exclusive_research_ack',
                     'policy_exception_reference', 'provisioning_approval_reference'})

# SDK connection state is backend-global, not provider-local. The retained
# owner also keeps the backend alive, so an active key cannot be recycled.
_BACKEND_LEASES = {}
_LEASE_LOCK = threading.Lock()


def _path(value):
    if not isinstance(value, (str, Path)) or not str(value).strip():
        raise ResearchError('unsafe_terminal', 'explicit absolute terminal paths required')
    path = Path(value)
    if not path.is_absolute():
        raise ResearchError('unsafe_terminal', 'relative terminal paths are not permitted')
    return path.resolve()


def _same(a, b):
    return paths_overlap(a, b) and paths_overlap(b, a)


class MT5HistoricalProvider:
    def __init__(self, terminal, source, *, sdk=None):
        if set(terminal) - _FIELDS:
            raise ResearchError('unknown_terminal_fields', 'only declared terminal fields are allowed')
        self.terminal, self.source = immutable(terminal), source
        self._sdk, self._owner, self._owns = sdk, None, False

    def connect(self, *, allow_mt5):
        if allow_mt5 is not True:
            raise ResearchError('mt5_not_allowed')
        if self.terminal.get('exclusive_research_ack') is not True:
            raise ResearchError('exclusive_research_required')
        if not isinstance(self.terminal.get('policy_exception_reference'), str) or not self.terminal['policy_exception_reference'].strip():
            raise ResearchError('policy_exception_required')
        if not isinstance(self.terminal.get('provisioning_approval_reference'), str) or not self.terminal['provisioning_approval_reference'].strip():
            raise ResearchError('provisioning_required')
        if set(self.terminal) != _FIELDS:
            raise ResearchError('unsafe_terminal', 'all terminal fields must be explicit')
        if self._owns:
            self._check_owner()
            return
        exe, data = _path(self.terminal['executable']), _path(self.terminal['expected_data_directory'])
        forbidden_exes = self.terminal['forbidden_executables']
        forbidden_dirs = self.terminal['forbidden_data_directories']
        if (not isinstance(forbidden_exes, tuple) or not forbidden_exes
                or not isinstance(forbidden_dirs, tuple) or not forbidden_dirs):
            raise ResearchError('unsafe_terminal', 'explicit operational exclusions required')
        self._forbidden_exes = tuple(_path(p) for p in forbidden_exes)
        self._forbidden_dirs = tuple(_path(p) for p in forbidden_dirs)
        if (any(paths_overlap(exe, p) for p in self._forbidden_exes)
                or any(paths_overlap(data, p) or paths_overlap(exe, p) for p in self._forbidden_dirs)
                or not exe.is_file() or not data.is_dir()):
            raise ResearchError('unsafe_terminal', 'terminal paths fail explicit isolation checks')
        # This is deliberately after every preflight check. No auto-discovery.
        if self._sdk is None:
            try:
                import MetaTrader5
            except ImportError as exc:
                raise ResearchError('mt5_sdk_unavailable') from exc
            self._sdk = MetaTrader5
        with _LEASE_LOCK:
            if id(self._sdk) in _BACKEND_LEASES:
                raise ResearchError('mt5_backend_in_use')
            _BACKEND_LEASES[id(self._sdk)] = self
        self._owner = threading.get_ident()
        try:
            if not self._sdk.initialize(str(exe)):
                error = self._sdk.last_error()
                raise ResearchError('mt5_initialize_failed', str(error))
            self._owns = True
            info = self._sdk.terminal_info()
            if info is None:
                error = self._sdk.last_error()
                raise ResearchError('unsafe_terminal', str(error))
            runtime_path = _path(getattr(info, 'path', None))
            runtime_data = _path(getattr(info, 'data_path', None))
            if (not _same(runtime_path, exe.parent) or not _same(runtime_data, data)
                    or any(paths_overlap(runtime_data, p) or paths_overlap(runtime_path, p)
                           for p in self._forbidden_dirs)):
                raise ResearchError('unsafe_terminal', 'runtime terminal/directory differs from approved provisioning')
            account = self._sdk.account_info()
            if account is None:
                error = self._sdk.last_error()
                raise ResearchError('source_server_mismatch', str(error))
            if getattr(account, 'server', None) != self.source.broker_server:
                raise ResearchError('source_server_mismatch')
        except BaseException:
            if self._owns:
                self.close()
            else:
                self._owner = None
                self._release_backend()
            raise

    def _release_backend(self):
        with _LEASE_LOCK:
            if _BACKEND_LEASES.get(id(self._sdk)) is self:
                del _BACKEND_LEASES[id(self._sdk)]

    def _check_owner(self):
        if not self._owns:
            raise ResearchError('provider_not_connected')
        if threading.get_ident() != self._owner:
            raise ResearchError('wrong_provider_thread')

    def fetch(self, request):
        self._check_owner()
        if request.series.source_uid != self.source.source_uid:
            raise ResearchError('source_identity_mismatch')
        if not self._sdk.symbol_select(request.series.broker_symbol, True):
            error = self._sdk.last_error()
            return FetchResult((), f'mt5:{error[0]}', str(error[1]))
        timeframe = getattr(self._sdk, {'M5': 'TIMEFRAME_M5', 'M15': 'TIMEFRAME_M15',
                                      'H1': 'TIMEFRAME_H1', 'H4': 'TIMEFRAME_H4'}[request.series.timeframe])
        rows = self._sdk.copy_rates_range(request.series.broker_symbol, timeframe,
                datetime.fromtimestamp(request.requested.start, timezone.utc),
                datetime.fromtimestamp(request.requested.end - 1, timezone.utc))
        if rows is None:
            error = self._sdk.last_error()
            return FetchResult((), f'mt5:{error[0]}', str(error[1]))
        bars, not_closed, outside = [], 0, 0
        for row in rows:
            raw = int(row['time'])
            if not request.requested.start <= raw < request.requested.end:
                outside += 1
                continue
            if raw + TIMEFRAME_SECONDS[request.series.timeframe] > request.closed_at_utc:
                not_closed += 1
                continue
            bars.append(Bar(raw, float(row['open']), float(row['high']), float(row['low']), float(row['close']),
                            int(row['tick_volume']), float(row['spread']) if row['spread'] is not None else None,
                            int(row['real_volume']), raw))
        return FetchResult(tuple(bars), source_metadata={'filtered_not_closed': not_closed, 'filtered_outside': outside})

    def metadata(self, symbol):
        self._check_owner()
        info = self._sdk.symbol_info(symbol)
        if info is None:
            error = self._sdk.last_error()
            raise ResearchError('mt5_metadata_unavailable', str(error))
        def positive(name):
            value = getattr(info, name, None)
            return float(value) if isinstance(value, (int, float)) and math.isfinite(value) and value > 0 else None
        digits = getattr(info, 'digits', None)
        if type(digits) is not int or digits < 0:
            digits = None
        chart = getattr(info, 'chart_mode', None)
        basis = {0: 'bid', 1: 'last'}.get(chart, 'unknown')
        now = int(datetime.now(timezone.utc).timestamp())
        # This is a current observation, never an implicit historical regime.
        return InstrumentSpec(positive('point'), positive('trade_tick_size'), digits,
                              basis, now, None, TimeRange(now, now + 1))

    def close(self):
        if self._owns:
            self._check_owner()
            try:
                self._sdk.shutdown()
            finally:
                self._owns, self._owner = False, None
                self._release_backend()
