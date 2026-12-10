"""Run the entire third-strategy research path with operational effects forbidden."""
import hashlib
import importlib.abc
import socket
import sys

from .runner_fixture import frozen_case
from .test_runner import api


def test_execution_has_no_operational_imports_or_store_writes(tmp_path,monkeypatch):
    r=api()
    spec,ds,registry=frozen_case(tmp_path)
    operational=tmp_path/'ops.sqlite'
    operational.write_bytes(b'operational-store-sentinel-not-a-research-store')
    before=hashlib.sha256(operational.read_bytes()).hexdigest()
    class Forbidden(importlib.abc.MetaPathFinder):
        def find_spec(self,fullname,path=None,target=None):
            if fullname in ('config','MetaTrader5') or fullname.startswith(('services.runtime','services.ai','services.ict.store','services.execution')):
                raise AssertionError('operational import '+fullname)
    def no_effect(*args,**kwargs):
        raise AssertionError('external effect prohibited')
    hook=Forbidden()
    monkeypatch.setattr(socket,'create_connection',no_effect)
    monkeypatch.setattr(socket.socket,'connect',no_effect)
    sys.meta_path.insert(0,hook)
    try:
        result=r.run_research(spec,ds,registry)
    finally:
        sys.meta_path.remove(hook)
    assert result.status=='complete'
    assert hashlib.sha256(operational.read_bytes()).hexdigest()==before
