"""Per-symbol / per-setup performance over resolved ideas (services.ict.performance)."""
from __future__ import annotations

from services.ict.ideas import outcome_stats
from services.ict.performance import group_stats, performance_report


def _row(idea_id: str, *, canonical_symbol="XAUUSD", timeframe="M15", outcome="alvo", result_r=2.0,
         resolved_at="2026-11-01T10:00:00", zone_kind="OB", pool_class="htf", detected_at=None):
    return {"idea_id": idea_id, "source": "live", "canonical_symbol": canonical_symbol, "symbol": canonical_symbol,
            "timeframe": timeframe, "detected_at": detected_at or resolved_at, "resolved_at": resolved_at,
            "outcome": outcome, "result_r": result_r, "features": {"zone_kind": zone_kind, "pool_class": pool_class}}


def test_group_stats_reconciles_with_outcome_stats():
    """Per-group stats must equal outcome_stats over that group's rows (track-record parity)."""
    rows = [
        _row("a", outcome="alvo", result_r=2.0, resolved_at="2026-11-01T10:00:00"),
        _row("b", outcome="stop", result_r=-1.0, resolved_at="2026-11-02T10:00:00"),
        _row("c", canonical_symbol="US30", outcome="alvo", result_r=1.5, resolved_at="2026-11-03T10:00:00"),
    ]
    by_symbol = group_stats(rows, lambda r: r["canonical_symbol"])
    xau = next(e for e in by_symbol if e["label"] == "XAUUSD")
    us = next(e for e in by_symbol if e["label"] == "US30")
    assert xau["n"] == 2 and xau["wins"] == 1 and xau["losses"] == 1
    assert xau["exp_r"] == round((2.0 - 1.0) / 2, 3)
    assert xau["win_rate"] == 0.5
    assert us["n"] == 1 and us["win_rate"] == 1.0
    # Same numbers the aggregate report produces for those rows:
    assert xau["n"] == outcome_stats([r for r in rows if r["canonical_symbol"] == "XAUUSD"])["n"]
    assert xau["exp_r"] == outcome_stats([r for r in rows if r["canonical_symbol"] == "XAUUSD"])["exp_r"]


def test_win_streak_counts_consecutive_latest_wins():
    rows = [
        _row("a", outcome="alvo", result_r=2.0, resolved_at="2026-11-01T10:00:00"),
        _row("b", outcome="alvo", result_r=1.0, resolved_at="2026-11-02T10:00:00"),
        _row("c", outcome="stop", result_r=-1.0, resolved_at="2026-11-03T10:00:00"),
    ]
    entry = group_stats(rows, lambda r: r["canonical_symbol"])[0]
    assert entry["win_streak"] == 0 and entry["last_outcome"] == "stop"
    rows2 = [
        _row("a", outcome="stop", result_r=-1.0, resolved_at="2026-11-01T10:00:00"),
        _row("b", outcome="alvo", result_r=1.0, resolved_at="2026-11-02T10:00:00"),
        _row("c", outcome="alvo", result_r=2.0, resolved_at="2026-11-03T10:00:00"),
    ]
    entry2 = group_stats(rows2, lambda r: r["canonical_symbol"])[0]
    assert entry2["win_streak"] == 2 and entry2["last_outcome"] == "alvo"


def test_performance_report_groups_by_symbol_zone_and_pool():
    rows = [
        _row("a", canonical_symbol="XAUUSD", zone_kind="OB", pool_class="htf"),
        _row("b", canonical_symbol="XAUUSD", zone_kind="FVG", pool_class="session"),
        _row("c", canonical_symbol="US30", zone_kind="OB", pool_class="htf"),
    ]
    report = performance_report(rows)
    assert {e["label"] for e in report["by_symbol"]} == {"XAUUSD", "US30"}
    assert {e["label"] for e in report["by_zone_kind"]} == {"OB", "FVG"}
    assert {e["label"] for e in report["by_pool_class"]} == {"htf", "session"}
    assert next(e for e in report["by_zone_kind"] if e["label"] == "OB")["n"] == 2
    assert sum(e["n"] for e in report["by_symbol"]) == 3


def test_report_sorted_by_exp_r_descending():
    rows = [
        _row("neg", canonical_symbol="NEG", outcome="stop", result_r=-1.0, resolved_at="2026-11-01T10:00:00"),
        _row("pos", canonical_symbol="POS", outcome="alvo", result_r=3.0, resolved_at="2026-11-02T10:00:00"),
        _row("mid", canonical_symbol="MID", outcome="alvo", result_r=1.0, resolved_at="2026-11-03T10:00:00"),
    ]
    labels = [e["label"] for e in performance_report(rows)["by_symbol"]]
    assert labels == ["POS", "MID", "NEG"]


def test_empty_rows_yield_empty_report():
    report = performance_report([])
    assert report == {"by_symbol": [], "by_zone_kind": [], "by_pool_class": []}


def test_unresolved_rows_are_ignored():
    rows = [_row("a", outcome=None, result_r=None), _row("b", outcome="alvo", result_r=1.0)]
    by_symbol = performance_report(rows)["by_symbol"]
    assert len(by_symbol) == 1 and by_symbol[0]["n"] == 1


def test_chrono_order_handles_mixed_tz_formats():
    """String sort breaks when naive (server time) and aware rows mix: order by instant.

    naive "2026-11-01T09:00:00" at server +2 == 07:00Z; aware "2026-11-01T08:00:00+00:00"
    == 08:00Z. True order: alvo (07:00Z) then stop (08:00Z) → streak 0, last "stop".
    A lexicographic sort would place the aware row first → streak 1, last "alvo".
    """
    from services.ict.protections import _parse_ts
    rows = [
        _row("a", outcome="alvo", result_r=1.0, resolved_at="2026-11-01T09:00:00"),        # 07:00Z (server +2)
        _row("b", outcome="stop", result_r=-1.0, resolved_at="2026-11-01T08:00:00+00:00"),  # 08:00Z
    ]
    assert _parse_ts(rows[0]["resolved_at"]) < _parse_ts(rows[1]["resolved_at"])  # precondition
    entry = group_stats(rows, lambda r: r["canonical_symbol"])[0]
    assert entry["win_streak"] == 0 and entry["last_outcome"] == "stop"


def test_zero_n_groups_are_dropped():
    """Groups with only unresolved rows must not appear (parity with track-record's _stats_by)."""
    rows = [
        _row("a", outcome=None, result_r=None, zone_kind="FVG"),   # unresolved → n=0 group
        _row("b", outcome="alvo", result_r=1.0, zone_kind="OB"),
    ]
    report = performance_report(rows)
    assert [e["label"] for e in report["by_zone_kind"]] == ["OB"]
