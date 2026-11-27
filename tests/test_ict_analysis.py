"""Phase 3 harness: lookahead + walk-forward stability (services.ict.analysis)."""
from __future__ import annotations

import importlib.util
from datetime import datetime, timedelta, timezone
from pathlib import Path

from services.ict.analysis import engine_extract, lookahead_report, walk_forward_report  # noqa: E402

_spec = importlib.util.spec_from_file_location("_ict_engine_tests", Path(__file__).with_name("test_ict_engine.py"))
_engine_tests = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_engine_tests)
_bullish_setup_series = _engine_tests._bullish_setup_series


def test_lookahead_ok_on_causal_engine():
    """The real engine on closed bars: extending the window must not change what was detected.
    P1-09: without HTF bias nothing is compared -> insufficient_data (never false-green)."""
    from hyperopt_fixture import replay_fixture
    extract = engine_extract("TEST", "M15", config=None, htf_bars=replay_fixture()["TEST"]["H4"], htf="H4")
    report = lookahead_report(replay_fixture()["TEST"]["M15"], extract, horizon=3)
    assert report["ok"] is True
    assert report["mismatches"] == []
    assert report["cuts_checked"] > 0
    assert report["compared"] > 0


def test_lookahead_real_path_compares_with_htf_bias():
    """The production path (HTF bars supplied → bias derived from them) must also
    produce setups — a gate that compares 0 setups validates nothing (review #1)."""
    from hyperopt_fixture import replay_fixture
    fx = replay_fixture()["TEST"]
    extract = engine_extract("TEST", "M15", config=None, htf_bars=fx["H4"], htf="H4")
    report = lookahead_report(fx["M15"], extract, horizon=3)
    assert report["compared"] > 0, "a vacuous gate (compared=0) validates nothing"
    assert report["ok"] is True


def test_lookahead_bites_on_injected_leak():
    """A feature that reads bars after as_of must be flagged — proof the harness detects leaks."""
    bars = _bullish_setup_series(True)

    def leaky(window, as_of):
        idx = next((i for i, b in enumerate(window) if b.get("time") == as_of), None)
        if idx is None:
            return []
        ahead = window[idx + 1: idx + 4]
        return [{"setup_id": "leak", "features": {"future_low": min((b["low"] for b in ahead), default=None)}}]

    report = lookahead_report(bars, leaky, horizon=3)
    assert report["ok"] is False
    assert report["mismatches"], "the leak must appear in the mismatch list"
    assert any("future_low" in m.get("keys", []) for m in report["mismatches"])


def test_lookahead_skips_short_cuts():
    """Cuts below min_bars are skipped without crashing."""
    bars = _bullish_setup_series(True)
    report = lookahead_report(bars, lambda w, a: [], min_bars=30, horizon=2)
    # P1-09: comparing nothing is insufficient data, not a green check.
    assert report["ok"] is False and report.get("reason") == "insufficient_data"
    assert report["cuts_checked"] > 0


def _seq(*segments):
    """Build idea rows from (outcome, n, disp) segments in chronological order."""
    rows = []
    t = datetime(2026, 9, 1, 10, 0, tzinfo=timezone.utc)
    for outcome, n, disp in segments:
        for _ in range(n):
            rows.append({"detected_at": t.isoformat(), "outcome": outcome,
                         "result_r": 2.0 if outcome == "alvo" else -1.0,
                         "score": 80, "timeframe": "M15", "confluent": [],
                         "features": {"rr": 3.0, "disp": disp}})
            t += timedelta(hours=1)
    return rows


def test_walk_forward_stable_on_separable_rows():
    rows = _seq(("alvo", 30, True), ("stop", 100, False), ("alvo", 30, True), ("stop", 30, False))
    report = walk_forward_report(rows, kind="m5", min_train=30, step=10, tolerance=0.15)
    assert report["folds"]
    assert report["stable"] is True
    assert report["oos_brier"] is not None and report["insample_brier"] is not None


def test_walk_forward_unstable_on_regime_flip():
    """Model trained on a loss-dominated prefix (low p) meets an all-win tail → OOS collapses."""
    rows = _seq(("stop", 90, True), ("alvo", 70, True))
    report = walk_forward_report(rows, kind="m5", min_train=30, step=10, tolerance=0.15)
    assert report["folds"]
    assert report["stable"] is False


def test_walk_forward_needs_min_rows():
    report = walk_forward_report(_seq(("alvo", 5, True), ("stop", 3, False)), kind="m5", min_train=30, step=10)
    assert report["folds"] == [] and report["stable"] is False
    assert report.get("reason") == "few_rows"


def test_walk_forward_limit_kind_uses_limit_outcome():
    """kind='limit' must label rows by limit_outcome, not outcome (Brier truth)."""
    rows = [
        {"detected_at": (datetime(2026, 9, 1, 10, 0, tzinfo=timezone.utc) + timedelta(hours=i)).isoformat(),
         "outcome": "stop", "limit_outcome": "alvo", "result_r": -1.0, "limit_r": 2.0,
         "score": 80, "timeframe": "M15", "confluent": [], "features": {"rr": 3.0, "disp": True}}
        for i in range(130)
    ]
    report = walk_forward_report(rows, kind="limit", min_train=30, step=10, tolerance=0.15)
    assert report["folds"]
    # The model predicts P(limit alvo)≈1 and the limit labels ARE alvo → low OOS brier.
    assert report["oos_brier"] is not None
    assert report["oos_brier"] < 0.5   # wrong key (outcome=stop) would give OOS ≈ 1.0


def test_drex_state_only_stamps_metadata():
    from services.ai import drex_state
    state = {"symbol": "XAUUSD", "timeframe": "M15", "features": {"rr": 4.0}}
    original = dict(state)
    stamped = drex_state.stamp_state(state)
    assert state == original
    added = {k for k in stamped if k not in original}
    changed = {k for k in original if stamped[k] != original[k]}
    assert added <= {"as_of", "state_schema_version"} and not changed
    again = drex_state.stamp_state(stamped)
    assert again["as_of"] == stamped["as_of"]
