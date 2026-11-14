import os
import urllib.request

import pytest

import services.storage.sqlite_store as sqlite_store


@pytest.fixture(autouse=True)
def _isolated_ops_store(tmp_path, monkeypatch):
    monkeypatch.setenv("OPS_SQLITE_PATH", str(tmp_path / "ops.sqlite"))
    monkeypatch.setattr(sqlite_store, "_DEFAULT", None)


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
