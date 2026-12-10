import subprocess
import sys

import pytest


@pytest.mark.parametrize("module", ["services.research", "services.research.contracts",
    "services.research.identity", "services.research.clock", "services.research.validation",
    "services.research.providers.base", "services.research.providers.mt5", "services.research.archive",
    "services.research.adapters.base", "services.research.acquisition", "services.research.datasets"])
def test_offline_import_does_not_load_mt5(module):
    code = '''
import importlib, importlib.abc, sys
class Block(importlib.abc.MetaPathFinder):
    def find_spec(self, fullname, path=None, target=None):
        if fullname == 'MetaTrader5' or fullname == 'config' or fullname.startswith(('api.', 'services.operational_', 'services.storage.', 'services.ai.', 'services.backtest.')) or 'worker' in fullname or 'training' in fullname:
            raise RuntimeError('forbidden import: ' + fullname)
sys.meta_path.insert(0, Block())
importlib.import_module(sys.argv[1])
'''
    result = subprocess.run([sys.executable, "-B", "-c", code, module], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr


def test_ict_import_has_no_operational_effects(tmp_path):
    """Pure extraction must remove definitions as well as operational effects."""
    import importlib.util
    from pathlib import Path
    assert importlib.util.find_spec('services.research.adapters.ict'), 'ICT adapter is absent'
    repository = Path(__file__).resolve().parents[2]
    code = r'''
import importlib, importlib.abc, json, os, pathlib, sqlite3, sys
sys.dont_write_bytecode = True
sys.path.insert(0, sys.argv[1])
class Block(importlib.abc.MetaPathFinder):
    def find_spec(self, fullname, path=None, target=None):
        if (fullname in ('MetaTrader5', 'config') or fullname.startswith(('api.', 'services.operational_', 'services.ai.', 'services.storage.', 'services.backtest.'))
            or 'worker' in fullname or 'training' in fullname):
            raise RuntimeError('forbidden import: ' + fullname)
sys.meta_path.insert(0, Block())
def deny(*args, **kwargs):
    raise RuntimeError('operational effect')
sqlite3.connect = deny
def audit(event, args):
    if event == 'open':
        p = str(args[0]).replace('\\', '/').lower()
        if '/.env' in p or p.startswith('.env') or p.endswith(('.sqlite', '.db')) or '/data/' in p or '/models/' in p:
            raise RuntimeError('operational file: ' + p)
    if event in ('socket.connect', 'subprocess.Popen', 'os.system'):
        raise RuntimeError(event)
sys.addaudithook(audit)
module = importlib.import_module('services.research.adapters.ict')
module.ICTAdapter().resolve_config({})
assert 'config' not in sys.modules
assert 'services.storage.sqlite_store' not in sys.modules
print(json.dumps({'config_absent': True, 'store_absent': True}))
'''
    result = subprocess.run([sys.executable, '-B', '-c', code, str(repository)],
                            cwd=tmp_path, capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    assert '"config_absent": true' in result.stdout
