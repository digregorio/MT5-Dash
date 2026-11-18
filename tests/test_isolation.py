import urllib.request
from pathlib import Path

import pytest

import config

PRODUCTION_DATABASE = (Path(config.DATA_DIR) / "ops.sqlite").resolve()


def test_default_store_is_not_the_production_database():
    from services.storage.sqlite_store import get_store
    assert Path(get_store().path).resolve() != PRODUCTION_DATABASE
    assert Path(get_store().path).resolve() != (Path(config.DATA_DIR) / "ops.sqlite").resolve()


def test_each_test_gets_a_fresh_default_store(tmp_path):
    from services.storage.sqlite_store import get_store
    assert Path(get_store().path).resolve().is_relative_to(tmp_path.resolve())


def test_network_is_blocked_by_default():
    with pytest.raises(RuntimeError, match="network blocked in tests"):
        urllib.request.urlopen("http://127.0.0.1:9", timeout=1)
