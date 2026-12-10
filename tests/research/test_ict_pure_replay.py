"""Extraction gate: catches implicit operational dependencies and replay drift."""
import ast
from datetime import datetime, timedelta
import importlib
import importlib.util
from pathlib import Path
import subprocess
import sys

import pytest

from .ict_fixture import ict_input, ict_config


def pure():
    assert importlib.util.find_spec('services.ict.replay'), 'pure replay is absent'
    return importlib.import_module('services.ict.replay')


def test_pure_replay_matches_pre_extraction_nonempty_algorithm(ict_input, ict_config):
    # Immutable approved parent supplies an independent characterization oracle.
    # Execute ONLY the three pure definitions, never its operational imports/CLI.
    from services.ict import engine, ideas
    from services.research.clock import ICTClockPolicy
    import bisect
    import time
    from typing import Any, Callable, Optional
    result = subprocess.run(['git', 'show', '0f714ff:services/ict/backfill.py'],
                            capture_output=True, text=True, check=True)
    tree = ast.parse(result.stdout)
    tree.body = [node for node in tree.body if isinstance(node, ast.FunctionDef)
                 and node.name in ('_close', '_freeze_causal_context', 'replay_symbol')]
    namespace = dict(engine=engine, ideas=ideas, bisect=bisect, time=time,
                     datetime=datetime, timedelta=timedelta, Any=Any, Callable=Callable,
                     Optional=Optional, TF_ORDER={'H4': 0, 'H1': 1, 'M15': 2, 'M5': 3})
    exec(compile(tree, '<approved-pre-extraction-replay>', 'exec'), namespace)
    s = ict_input.series['M15']
    clock = ICTClockPolicy(s.clock, 'native_input_parity', calendar=s.calendar)
    rows = [dict(time=clock.to_engine(b.open_time_utc).isoformat(), open=b.open,
                 high=b.high, low=b.low, close=b.close, volume=b.tick_volume) for b in s.bars]
    kwargs = dict(canonical='EXPLICIT-CANONICAL', timeframes=['M15'], htf='M15',
                  window=40, engine_config=engine.DEFAULT_CONFIG, min_score=0,
                  min_rr_confirmed=1.0, offset_for=clock.offset_for_engine, include_context=True)
    expected = namespace['replay_symbol']('TEST', {'M15': rows}, [], **kwargs)
    actual = pure().replay_symbol('TEST', {'M15': rows}, [], **kwargs)
    assert expected['ideas'], 'characterization cannot be vacuous'
    assert {k: v for k, v in actual.items() if k != 'seconds'} == {
        k: v for k, v in expected.items() if k != 'seconds'}


def test_pure_replay_import_and_context_run_have_no_operational_access(tmp_path):
    pure()
    code = r'''
import importlib.abc, sys
sys.path.insert(0, sys.argv[1])
class Block(importlib.abc.MetaPathFinder):
    def find_spec(self, fullname, path=None, target=None):
        if (fullname in ('config', 'MetaTrader5') or fullname.startswith(('api.', 'services.storage.', 'services.ai.', 'services.operational_', 'services.backtest.')) or 'worker' in fullname or 'training' in fullname):
            raise RuntimeError('forbidden import: ' + fullname)
sys.meta_path.insert(0, Block())
def audit(event, args):
    if event == 'open':
        p = str(args[0]).replace('\\', '/').lower()
        if '/.env' in p or p.startswith('.env') or p.endswith(('.db', '.sqlite')) or '/data/' in p or '/models/' in p:
            raise RuntimeError('operational file: ' + p)
    if event in ('socket.connect', 'subprocess.Popen', 'os.system'):
        raise RuntimeError(event)
sys.addaudithook(audit)
from services.ict.replay import replay_symbol
from datetime import datetime, timedelta
bars = [dict(time=(datetime(2026, 1, 1) + timedelta(minutes=15*i)).isoformat(), open=100, high=101, low=99, close=100, volume=100) for i in range(45)]
result = replay_symbol('TEST', {'M15': bars}, canonical='TEST', offset_for=lambda t: 0, timeframes=['M15'], htf='M15', window=40, include_context=True)
assert result['analyses'] == 6
assert 'config' not in sys.modules
assert 'services.storage.sqlite_store' not in sys.modules
print('isolated replay passed')
'''
    result = subprocess.run([sys.executable, '-B', '-c', code, str(Path(__file__).resolve().parents[2])],
                            cwd=tmp_path, capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    assert 'isolated replay passed' in result.stdout


def test_legacy_wrapper_retains_implicit_defaults(monkeypatch):
    module = pure()
    from services.ict import backfill
    import config
    # The fallback remains lazy at call time, including subsequent config changes.
    seen = []
    def capture(*args, **kwargs):
        seen.append((kwargs['canonical'], kwargs['offset_for'](datetime(2026, 1, 1))))
        return {'ideas': []}
    monkeypatch.setattr(module, 'replay_symbol', capture)
    monkeypatch.setattr(config, 'MT5_SERVER_UTC_OFFSET_HOURS', 7)
    backfill.replay_symbol('TEST', {})
    monkeypatch.setattr(config, 'MT5_SERVER_UTC_OFFSET_HOURS', 8)
    backfill.replay_symbol('TEST', {}, canonical='EXPLICIT', offset_for=lambda t: 0)
    assert seen == [('TEST', 7.0), ('EXPLICIT', 0)]
