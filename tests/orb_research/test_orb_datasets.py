"""Task 2 (plano G1-G3): leitura/auditoria TSV MT5 -- so sintetico (tmp_path).

Header exato com colchetes; timestamps declarados UTC+0 de abertura M1;
data ``%Y.%m.%d`` e hora ``%H:%M``/``%H:%M:%S`` sem arredondamento.
``audit_csv`` conta duplicata/gap/OHLC ruim/segundos sem cair; ``iter_csv_bars``
levanta em linha malformada com o numero da linha (decisao documentada em
``services/orb_research/datasets.py``).
"""
from __future__ import annotations

import hashlib
from pathlib import Path

import pytest

from services.orb_research.datasets import (
    HighLowBar,
    audit_csv,
    iter_csv_bars,
    iter_csv_high_low,
    sha256_file,
)
from services.research.contracts import ResearchError

HEADER = "<DATE>\t<TIME>\t<OPEN>\t<HIGH>\t<LOW>\t<CLOSE>\t<TICKVOL>\t<VOL>\t<SPREAD>"
HEADER_NO_BRACKETS = "DATE\tTIME\tOPEN\tHIGH\tLOW\tCLOSE\tTICKVOL\tVOL\tSPREAD"

# 2024.01.02 14:30 UTC = 09:30 EST de inverno (1704205800); +60s por minuto.
EPOCH_1430 = 1704205800
EPOCH_1431 = 1704205860
EPOCH_1432 = 1704205920
EPOCH_1433 = 1704205980


def _line(
    date_s: str = "2024.01.02",
    time_s: str = "14:30",
    open_s: str = "100",
    high_s: str = "101",
    low_s: str = "99",
    close_s: str = "100.5",
    tickvol_s: str = "10",
    vol_s: str = "0",
    spread_s: str = "2",
) -> str:
    return "\t".join(
        (date_s, time_s, open_s, high_s, low_s, close_s, tickvol_s, vol_s, spread_s)
    )


def _write_tsv(tmp_path: Path, rows: list[str], header: str = HEADER) -> Path:
    path = tmp_path / "synthetic_orb_1m.tsv"
    path.write_text("\n".join((header, *rows)) + "\n", encoding="utf-8")
    return path


def test_iter_csv_bars_parses_exact_epochs_and_fields(tmp_path):
    path = _write_tsv(
        tmp_path,
        [
            _line(time_s="14:30", open_s="100", high_s="101", low_s="99",
                  close_s="100.5", tickvol_s="10", vol_s="0", spread_s="2"),
            _line(time_s="14:31", open_s="100.5", high_s="102", low_s="100",
                  close_s="101.5", tickvol_s="11", vol_s="3", spread_s="2.5"),
            _line(time_s="14:32"),
        ],
    )
    bars = list(iter_csv_bars(path))
    assert [bar.epoch_utc for bar in bars] == [EPOCH_1430, EPOCH_1431, EPOCH_1432]
    first = bars[0]
    assert (first.open, first.high, first.low, first.close) == (100.0, 101.0, 99.0, 100.5)
    assert first.tick_volume == 10
    assert first.real_volume == 0
    assert first.spread_points == 2.0
    assert bars[1].tick_volume == 11
    assert bars[1].real_volume == 3
    assert bars[1].spread_points == 2.5


def test_iter_csv_bars_accepts_seconds_zero_and_does_not_round_seconds(tmp_path):
    path = _write_tsv(
        tmp_path,
        [
            _line(time_s="14:30:00"),
            _line(time_s="14:31:30"),
        ],
    )
    bars = list(iter_csv_bars(path))
    # HH:MM:SS com segundos 00 = mesmo epoch; 14:31:30 preserva os 30s exatos.
    assert [bar.epoch_utc for bar in bars] == [EPOCH_1430, EPOCH_1431 + 30]


def test_audit_csv_clean_file(tmp_path):
    path = _write_tsv(
        tmp_path,
        [_line(time_s="14:30"), _line(time_s="14:31"), _line(time_s="14:32")],
    )
    audit = audit_csv(path)
    assert audit.header_ok is True
    assert audit.rows == 3
    assert audit.first_epoch == EPOCH_1430
    assert audit.last_epoch == EPOCH_1432
    assert audit.monotonic is True
    assert audit.duplicate_epochs == 0
    assert audit.gap_gt_60s == 0
    assert audit.max_gap_seconds == 60
    assert audit.bad_ohlc == 0
    assert audit.unaligned_seconds == 0
    assert audit.size == path.stat().st_size
    assert audit.sha256 == hashlib.sha256(path.read_bytes()).hexdigest()


def test_audit_csv_counts_duplicates_without_raising(tmp_path):
    path = _write_tsv(
        tmp_path,
        [_line(time_s="14:30"), _line(time_s="14:30"), _line(time_s="14:31")],
    )
    audit = audit_csv(path)
    assert audit.rows == 3
    assert audit.duplicate_epochs == 1
    assert audit.monotonic is False
    assert audit.first_epoch == EPOCH_1430
    assert audit.last_epoch == EPOCH_1431
    assert audit.bad_ohlc == 0


def test_audit_csv_counts_gap_gt_60s_without_raising(tmp_path):
    path = _write_tsv(tmp_path, [_line(time_s="14:30"), _line(time_s="14:32")])
    audit = audit_csv(path)
    assert audit.rows == 2
    assert audit.gap_gt_60s == 1
    assert audit.max_gap_seconds == 120
    assert audit.monotonic is True
    assert audit.duplicate_epochs == 0


def test_audit_csv_counts_bad_ohlc_without_raising(tmp_path):
    path = _write_tsv(
        tmp_path,
        [
            _line(time_s="14:30"),
            # high < low: OHLC incoerente -- audit conta, nao propaga OrbBar.
            _line(time_s="14:31", open_s="100", high_s="99", low_s="101", close_s="100"),
        ],
    )
    audit = audit_csv(path)
    assert audit.rows == 2
    assert audit.bad_ohlc == 1
    assert audit.first_epoch == EPOCH_1430
    assert audit.last_epoch == EPOCH_1431
    assert audit.monotonic is True


def test_audit_csv_counts_unaligned_seconds(tmp_path):
    path = _write_tsv(
        tmp_path,
        [
            _line(time_s="14:30:00"),
            _line(time_s="14:31:30"),
            _line(time_s="14:32"),
        ],
    )
    audit = audit_csv(path)
    assert audit.rows == 3
    assert audit.unaligned_seconds == 1
    assert audit.first_epoch == EPOCH_1430
    assert audit.last_epoch == EPOCH_1432
    assert audit.bad_ohlc == 0


def test_audit_csv_header_only(tmp_path):
    path = _write_tsv(tmp_path, [])
    audit = audit_csv(path)
    assert audit.header_ok is True
    assert audit.rows == 0
    assert audit.first_epoch is None
    assert audit.last_epoch is None
    assert audit.monotonic is True
    assert audit.max_gap_seconds == 0
    assert audit.bad_ohlc == 0


def test_header_without_brackets_fails_iter(tmp_path):
    path = _write_tsv(tmp_path, [_line()], header=HEADER_NO_BRACKETS)
    with pytest.raises(ResearchError) as excinfo:
        list(iter_csv_bars(path))
    assert excinfo.value.code == "invalid_csv_header"
    assert "line 1" in str(excinfo.value)


def test_audit_csv_header_without_brackets_reports_header_not_ok(tmp_path):
    path = _write_tsv(tmp_path, [_line()], header=HEADER_NO_BRACKETS)
    audit = audit_csv(path)
    assert audit.header_ok is False
    assert audit.rows == 0
    assert audit.first_epoch is None
    assert audit.last_epoch is None
    assert audit.sha256 == hashlib.sha256(path.read_bytes()).hexdigest()
    assert audit.size == path.stat().st_size


def test_iter_csv_bars_invalid_line_raises_with_line_number(tmp_path):
    path = _write_tsv(
        tmp_path,
        [
            _line(time_s="14:30"),
            _line(time_s="14:31", open_s="not-a-number"),
        ],
    )
    with pytest.raises(ResearchError) as excinfo:
        list(iter_csv_bars(path))
    assert excinfo.value.code == "invalid_csv_row"
    # Linha fisica 3: header=1, primeira barra=2, linha invalida=3.
    assert "line 3" in str(excinfo.value)


def test_iter_csv_bars_bad_ohlc_raises_with_line_number(tmp_path):
    path = _write_tsv(
        tmp_path,
        [
            _line(time_s="14:30"),
            _line(time_s="14:31", open_s="100", high_s="99", low_s="101", close_s="100"),
        ],
    )
    with pytest.raises(ResearchError) as excinfo:
        list(iter_csv_bars(path))
    assert excinfo.value.code == "invalid_csv_row"
    assert "line 3" in str(excinfo.value)


def test_iter_csv_high_low_preserves_inverted_high_low_verbatim(tmp_path):
    # GBPUSD 2024-10-10 tem linhas com low > high. O oraculo AEI-004 le
    # HIGH/LOW brutos e nao valida coerencia; o replay E0 precisa ver os
    # mesmos valores para reconciliar. A execucao G2 exclui a sessao NY
    # inteira por meio de invalid_ohlc_sessions.
    path = _write_tsv(
        tmp_path,
        [
            _line(time_s="14:30"),
            _line(time_s="14:31", open_s="100", high_s="99", low_s="101", close_s="100"),
        ],
    )
    bars = list(iter_csv_high_low(path))
    assert [bar.epoch_utc for bar in bars] == [EPOCH_1430, EPOCH_1431]
    assert (bars[1].high, bars[1].low) == (99.0, 101.0)


def test_iter_csv_high_low_rejects_non_finite_prices(tmp_path):
    path = _write_tsv(
        tmp_path,
        [_line(time_s="14:30", high_s="nan")],
    )
    with pytest.raises(ResearchError) as excinfo:
        list(iter_csv_high_low(path))
    assert excinfo.value.code == "invalid_csv_row"
    assert "line 2" in str(excinfo.value)


def test_iter_csv_bars_invalid_date_raises_with_line_number(tmp_path):
    path = _write_tsv(tmp_path, [_line(date_s="2024.13.02")])
    with pytest.raises(ResearchError) as excinfo:
        list(iter_csv_bars(path))
    assert excinfo.value.code == "invalid_csv_row"
    assert "line 2" in str(excinfo.value)


def test_sha256_file_matches_hashlib(tmp_path):
    path = _write_tsv(tmp_path, [_line()])
    assert sha256_file(path) == hashlib.sha256(path.read_bytes()).hexdigest()
    assert audit_csv(path).sha256 == sha256_file(path)
