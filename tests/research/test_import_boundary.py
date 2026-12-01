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
