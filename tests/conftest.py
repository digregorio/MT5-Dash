import os
import sys
import types
import urllib.request

import pytest
import config

import services.storage.sqlite_store as sqlite_store


def _install_mt5_stub() -> None:
    """Allow the suite on hosts without MetaTrader5 (Linux CI).

    No-op when the real package imports (Windows host). Otherwise install a
    permissive stub so modules that only need the import to succeed load;
    tests monkeypatch the functions they actually exercise.
    """
    try:
        import MetaTrader5  # noqa: F401
        return
    except ImportError:
        pass

    class _Stub(types.ModuleType):
        def __getattr__(self, name):
            if name.isupper():
                return 0

            def _callable(*_args, **_kwargs):
                return 0

            return _callable

    sys.modules.setdefault("MetaTrader5", _Stub("MetaTrader5"))


_install_mt5_stub()


@pytest.fixture(autouse=True)
def _isolated_ops_store(tmp_path, monkeypatch):
    # Keep the SQLite test database separate from the data directory used by
    # JSONL and journal fixtures; the isolation contract checks this boundary.
    monkeypatch.setenv("OPS_SQLITE_PATH", str(tmp_path / "ops.sqlite"))
    monkeypatch.setattr(sqlite_store, "_DEFAULT", None)
    # Alert workers write JSONL through config independently of their SQLite store.
    monkeypatch.setattr(config, "DATA_DIR", str(tmp_path / "data"))


@pytest.fixture(autouse=True)
def _no_network(request, monkeypatch):
    if request.node.get_closest_marker("live_provider") and os.getenv("PROVIDER_SMOKE") == "1":
        return

    def blocked(*args, **kwargs):
        raise RuntimeError("network blocked in tests")

    monkeypatch.setattr(urllib.request, "urlopen", blocked)


def pytest_collection_modifyitems(config, items):
    if os.getenv("PROVIDER_SMOKE") == "1":
        return
    skip_live = pytest.mark.skip(reason="live provider smoke requires PROVIDER_SMOKE=1")
    for item in items:
        if item.get_closest_marker("live_provider"):
            item.add_marker(skip_live)
