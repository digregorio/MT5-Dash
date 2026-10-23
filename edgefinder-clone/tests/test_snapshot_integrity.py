"""The versioned snapshots hold the data the pins read; this guards their integrity.

Five congelamentos back the suite (``conftest``): the FXSSI book, the options
books, the release store (``fixtures/releases_reference/store``), the CFTC
report week (``fixtures/cot_reference/cftc_rows.json``) and the store snapshot
(``fixtures/store_reference``, ``scripts/snapshot_stores.py``). Each one is a
measured freeze: re-snapshotting changes what the suite measures and is a
dated, deliberate change (item 6 of the register's protocol). These tests are
the cheap guard that a truncated copy or a botched cut cannot slip in between
two re-snapshots -- they check the snapshots' own contract (coverage, depth,
the capture cut, manifest truth), not the numbers computed from them, which is
what the family tests pin.

No provider is reached: everything here reads fixtures from disk.
"""
from __future__ import annotations

import json
from pathlib import Path

from api import enrichment_service
from providers import investing_calendar

ROOT = Path(__file__).resolve().parents[1]
RELEASES = ROOT / "fixtures" / "releases_reference" / "store"
CFTC = ROOT / "fixtures" / "cot_reference" / "cftc_rows.json"
STORES = ROOT / "fixtures" / "store_reference"
# The session the captures describe. The pins read ``before=`` strictly, so a
# snapshot bar at or after this date is a bar the print could not have seen.
CUT = "2026-10-22"
# The deep files a pinned measurement reads in full (REF-57's occurrence
# counts over ~20 years); everything else keeps its series tail only.
DEEP_FULL = {"AAPL", "EURUSD", "SPY", "VIX", "VIXCLS", "XAUUSD"}


def _read(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


# --- the release store snapshot (23/10) ---------------------------------------


def test_the_release_snapshot_covers_every_key_the_freeze_maps() -> None:
    keys = sorted(set(investing_calendar.STORE_KEYS.values()))
    missing = [key for key in keys if not (RELEASES / f"{key}.json").exists()]
    assert missing == []
    for key in keys:
        payload = _read(RELEASES / f"{key}.json")
        assert payload["count"] == len(payload["releases"]) >= 1


def test_the_release_snapshot_keeps_the_2019_window() -> None:
    """A copy truncated to the recent tail loses the captured tables' base.

    The snapshot holds every print since 2019-01-01 plus the 24 newest of each
    key (6,307 rows when recorded); the captured tables quote 13-111 rows of
    history per page, all of which live in that window.
    """
    total = 0
    earliest = "9999-12-31"
    for path in sorted(RELEASES.glob("*.json")):
        rows = _read(path)["releases"]
        total += len(rows)
        earliest = min(earliest, min(row["occurrence_time"][:10] for row in rows))
    assert earliest <= "2019-12-31"
    assert total >= 6000


# --- the CFTC report week ------------------------------------------------------


def test_the_cftc_snapshot_is_the_reference_report_week() -> None:
    """One report week back 20+ weeks, newest first: the reference's own vintage."""
    by_code = _read(CFTC)["by_code"]
    assert len(by_code) >= 20
    # A Δ needs a previous week, so every code carries at least two reports.
    assert min(len(rows) for rows in by_code.values()) >= 2
    newest = max(row["report_date"] for rows in by_code.values() for row in rows)
    assert newest == "2026-10-13"
    covered = {
        symbol for symbol, code in enrichment_service.CFTC_CONTRACT_MAP.items()
        if code in by_code
    }
    # Every AS/TS card that pins a COT mark must come from the snapshot, not
    # from the store or the keyless fetch the freeze exists to stop.
    assert len(covered) >= 18


# --- the store snapshot ---------------------------------------------------------


def test_the_store_snapshot_matches_its_manifest() -> None:
    manifest = _read(STORES / "manifest.json")
    assert manifest["cut"] == CUT
    for name, entry in manifest["stores"].items():
        if name == "top_setups":
            assert (STORES / "top_setups.json").exists()
            continue
        files = list((STORES / name).glob("*"))
        assert len(files) == entry["files"], name
        assert files, name


def test_no_snapshot_bar_is_at_or_after_the_cut() -> None:
    for name in ("daily_bars", "scenario_bars"):
        for path in sorted((STORES / name).glob("*.json")):
            payload = _read(path)
            bars = payload["bars"]
            late = [bar for bar in bars if str(bar.get("date") or "")[:10] >= CUT]
            assert late == [], f"{name}/{path.name}"
            if "count" in payload:
                assert payload["count"] == len(bars), f"{name}/{path.name}"


def test_the_daily_snapshot_keeps_the_seasonality_depth() -> None:
    """The seasonality mark averages the current month over every stored year.

    ``MAX_STORED_DAILY_BARS`` is ~10 years of trading days because the
    reference's seasonality row is a 10-year average; a shallow copy would
    re-base the mark the AS/TS cells pin. 2,000 bars is the floor that still
    reaches ``_SEASONALITY_MIN_YEARS`` occurrences of any month with margin.
    """
    shallow = {
        path.stem: len(_read(path)["bars"])
        for path in sorted((STORES / "daily_bars").glob("*.json"))
        if len(_read(path)["bars"]) < 2000
    }
    assert shallow == {}


def test_the_deep_snapshot_keeps_full_depth_only_where_pins_measure() -> None:
    deep = {
        path.stem: len(_read(path).get("bars") or [])
        for path in sorted((STORES / "scenario_bars").glob("*.json"))
    }
    # REF-57's occurrence counts read the merged ~20-year series of these two.
    assert deep["SPY"] >= 3000
    assert deep["VIXCLS"] >= 3000
    over_tail = {stem for stem, rows in deep.items() if rows > 40}
    assert over_tail <= DEEP_FULL


def test_the_score_history_copy_is_the_jsonl_append_format() -> None:
    """The score history is append-only JSONL; a pretty-printed copy is corrupt."""
    files = sorted((STORES / "score_history").glob("*"))
    assert files
    for path in files:
        assert path.suffix == ".jsonl", path.name
        lines = [line for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
        assert lines, path.name
        for line in lines:
            json.loads(line)
