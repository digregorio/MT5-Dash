'''Freeze ``data/store`` (minus the release store) as the suite's basis.

The release store has its own snapshot (``snapshot_release_store.py``); this is
its counterpart for the remaining stores the pinned tests read: the daily bars
(AS/TS/Top Setups marks, market coverage, market heatmap), the deep scenario
tails (data centrality, updates log), the score history (the indicator's stored
signal), and the PCR / CFTC / crowd stores behind the optionality and updates
cards. All of them live under ``data/store``, which is git-ignored and written
by the live worker, so a checkout without the store ran the pinned modules on
different data -- or not at all (their gates skipped).

Everything is cut at the capture session (``before=2026-10-22`` in the pins):
bars from that date on were written after -- or during -- the captures and must
never move a pin (D-04, section 8 of the register). The cut is ``date < CUT``
because the pins read ``before=`` strictly.

Run with ``py scripts/snapshot_stores.py`` from the repository root. The deep
scenario store is snapshotted tail-only (its centrality pins read the series
end; the backtests pin the captured pages, not the store); the daily bars keep
their full depth because the seasonality mark averages the current month
across every stored year -- that depth is product behaviour
(``MAX_STORED_DAILY_BARS``, 'Current month 10yr seasonality'), not padding.
'''
from __future__ import annotations

import json
import sys
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
STORE = ROOT / 'data' / 'store'
TARGET = ROOT / 'fixtures' / 'store_reference'
# The session the captures describe -- identical to the pins' CAPTURE_CUTOFF.
CUT = date(2026, 10, 22)
# The deep series the centrality pins read is the series END (last bar date,
# uniqueness), but the REF-57 occurrence counts need the archive's depth: the
# deep files hold the pre-central sessions and ``deep_series`` merges them with
# the daily store, so a 12-month-return row counts occurrences across ~20
# years. Full depth therefore for every symbol a pinned measurement reads
# (REF-57: SPY + VIXCLS; the centrality trio; the updates log: AAPL), and the
# last 40 sessions for the rest -- nothing pinned reads their depth.
DEEP_TAIL = 40
DEEP_FULL = ('SPY', 'VIX', 'VIXCLS', 'AAPL', 'XAUUSD', 'EURUSD')


def _row_count(payload: dict) -> int:
    for key in ('releases', 'reports', 'rows', 'observations', 'bars', 'entries', 'series'):
        value = payload.get(key)
        if isinstance(value, list):
            return len(value)
    return 0


def _copy_tree(source: Path, target: Path) -> tuple[int, int]:
    '''Verbatim copy of a store directory: (files, rows).

    JSON payloads are pretty-printed like the release snapshot; the score
    history is append-only JSONL (one record per line), which is copied byte
    for byte — parsing it would change the format its reader appends to.'''
    files = rows = 0
    target.mkdir(parents=True, exist_ok=True)
    for path in sorted(list(source.glob('*.json')) + list(source.glob('*.jsonl'))):
        if path.suffix == '.jsonl':
            (target / path.name).write_bytes(path.read_bytes())
            rows += sum(1 for line in path.read_text(encoding='utf-8').splitlines() if line.strip())
        else:
            payload = json.loads(path.read_text(encoding='utf-8'))
            (target / path.name).write_text(
                json.dumps(payload, ensure_ascii=False, indent=1) + '\n', encoding='utf-8'
            )
            rows += _row_count(payload) if isinstance(payload, dict) else 0
        files += 1
    return files, rows


def _snapshot_bars(source: Path, target: Path, *, tail: int | None = None,
                   full: tuple[str, ...] = ()) -> tuple[int, int]:
    '''Bars kept verbatim below the cut: (files, bars). ``tail`` keeps the last N
    except for the ``full`` stems, which keep their whole depth.'''
    files = bars = 0
    for path in sorted(source.glob('*.json')):
        payload = json.loads(path.read_text(encoding='utf-8'))
        kept = [
            bar for bar in payload.get('bars') or []
            if str(bar.get('date') or '')[:10] < CUT.isoformat()
        ]
        if tail is not None and path.stem not in full:
            kept = kept[-tail:]
        out = {**payload, 'bars': kept}
        if 'count' in payload:
            out['count'] = len(kept)
        target.mkdir(parents=True, exist_ok=True)
        (target / path.name).write_text(
            json.dumps(out, ensure_ascii=False, separators=(',', ':')) + '\n', encoding='utf-8'
        )
        files += 1
        bars += len(kept)
    return files, bars


def main() -> int:
    if not (STORE / 'daily_bars').exists():
        print(f'no store at {STORE} -- run the app first', file=sys.stderr)
        return 1
    TARGET.mkdir(parents=True, exist_ok=True)

    manifest: dict[str, dict] = {}
    files, rows = _snapshot_bars(STORE / 'daily_bars', TARGET / 'daily_bars')
    manifest['daily_bars'] = {'files': files, 'rows': rows}
    files, rows = _snapshot_bars(STORE / 'scenario_bars', TARGET / 'scenario_bars',
                                 tail=DEEP_TAIL, full=DEEP_FULL)
    manifest['scenario_bars'] = {
        'files': files, 'rows': rows, 'tail': DEEP_TAIL, 'full_depth': sorted(DEEP_FULL),
    }
    for name in ('score_history', 'pcr_history', 'cot_history', 'crowd_history'):
        source = STORE / name
        if source.exists():
            files, rows = _copy_tree(source, TARGET / name)
            manifest[name] = {'files': files, 'rows': rows}
    persisted = STORE / 'top_setups.json'
    if persisted.exists():
        (TARGET / 'top_setups.json').write_bytes(persisted.read_bytes())
        manifest['top_setups'] = {'files': 1, 'rows': 0}

    manifest_path = TARGET / 'manifest.json'
    manifest_path.write_text(
        json.dumps(
            {
                'cut': CUT.isoformat(),
                'cut_rule': 'bars with date < cut (the pins before= is strict)',
                'stores': manifest,
            },
            ensure_ascii=False,
            indent=1,
        )
        + '\n',
        encoding='utf-8',
    )
    total = sum(entry.get('rows', 0) for entry in manifest.values())
    print(f'snapshot -> {TARGET.relative_to(ROOT)} ({total} rows across {len(manifest)} stores)')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
