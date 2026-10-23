"""The parity register must cover every page and every cited divergence.

The real data locks live in the family-specific parity tests. This test keeps the
*index* honest: a new snapshot, a new frontend page, or a typo in a status code
would otherwise leave the register silently incomplete.
"""
from __future__ import annotations

import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CHECKER = ROOT / "scripts" / "check_parity_register.py"


def _load_checker():
    spec = importlib.util.spec_from_file_location("check_parity_register", CHECKER)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


def test_the_parity_register_covers_every_page_and_divergence():
    assert _load_checker().check() == []


def test_the_register_counts_the_current_corpus():
    checker = _load_checker()
    rows = checker._reference_rows(checker.REGISTER.read_text(encoding="utf-8"))

    assert len(rows) == 66
    assert len(checker._snapshot_pages()) == 66
    assert "scorecard" in checker._report_pages()
    assert "forex" in checker._report_pages()
    assert "retail-sentiment" in checker._report_pages()
    assert "eco-strength" in checker._report_pages()
    assert "carry" in checker._report_pages()
    assert "us-heatmap" in checker._report_pages()
    assert "economic-data" in checker._report_pages()
    assert "global-housing-prices" in checker._report_pages()
    assert "seasonality" in checker._report_pages()
    assert "momentum-heatmap" in checker._report_pages()
    assert "volatility-heatmap" in checker._report_pages()
    assert "backtests" in checker._report_pages()
    assert "market-heatmap" in checker._report_pages()
    assert "calendar" in checker._report_pages()
    assert "updates" in checker._report_pages()
    assert "geopolitical-risk" in checker._report_pages()
    assert "ai-news" in checker._report_pages()
