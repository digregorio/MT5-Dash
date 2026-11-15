from pathlib import Path
import config

from services.ict import engine
from services.ict.alert_worker import IctAlertWorker

import importlib.util as _ilu

# Reuse the shared engine fixtures (same pattern as tests/test_zones_export.py).
_spec = _ilu.spec_from_file_location("_ict_engine_tests", Path(__file__).with_name("test_ict_engine.py"))
_engine_tests = _ilu.module_from_spec(_spec)
_spec.loader.exec_module(_engine_tests)
_bullish_setup_series = _engine_tests._bullish_setup_series

# Helper fake classes to avoid heavy dependencies
class FakeBridge:
    def read_snapshot(self, **kwargs):
        return {"worker_alive": True, "connected": True, "state": "MONITORING"}

class FakeStore:
    def __init__(self):
        self.data = {}
    def get_value(self, key, default=None):
        return self.data.get(key, default)
    def set_value(self, key, value):
        self.data[key] = value
        return value
    def list_ideas(self, **kwargs):
        return []
    def known_setup_ids(self, source):
        return set()

class FakeNotifier:
    def status(self):
        return None

class FakeTracker:
    def __init__(self):
        self.min_score = 0
        self.notify_score = 0
        self.notify_exp_r = 0
        self.min_rr_confirmed = 0
    def summary(self):
        return []

class FakeProtectionManager:
    def status(self):
        return {}

class FakeContractReader:
    pass


def test_min_setup_score_removed():
    assert not hasattr(config, "ICT_MIN_SETUP_SCORE")


def test_readme_does_not_document_min_setup_score():
    readme_text = Path("README.md").read_text(encoding="utf-8")
    assert "ICT_MIN_SETUP_SCORE" not in readme_text


def test_env_example_does_not_document_min_setup_score():
    env_example = Path(".env.example").read_text(encoding="utf-8")
    assert "ICT_MIN_SETUP_SCORE" not in env_example


def test_publish_status_without_min_setup_score():
    # Assemble a minimal worker with fake deps
    worker = IctAlertWorker(
        bridge=FakeBridge(),
        store=FakeStore(),
        storage=None,
        notifier=FakeNotifier(),
        contracts=FakeContractReader()
    )
    # Replace tracker and protection manager with lightweight fakes
    worker.tracker = FakeTracker()
    worker.prot_mgr = FakeProtectionManager()
    # Ensure no exception
    worker.publish_status("RUNNING")
    # Verify stored status config does not reference min_setup_score
    stored = worker.store.data.get("ict_worker_status")
    assert stored is not None
    assert "min_setup_score" not in stored.get("config", {})


def test_engine_publishes_score_max_attainable():
    """B2 (Fase 0.2): setups publish the honest ceiling (90) next to the score."""
    bars = _bullish_setup_series(True)
    result = engine.analyze_symbol("XAUUSD", {"M15": bars, "H4": bars}, htf="H4")
    setups = [s for r in result["timeframes"].values() for s in r.get("setups", [])]
    assert setups, "the bullish fixture must still produce setups"
    for setup in setups:
        assert setup["score_max_attainable"] == 90
        # The numeric behavior of the score itself is untouched.
        breakdown_max = sum(r["max"] for r in setup["score_breakdown"])
        assert setup["score"] <= breakdown_max

