"""Leitura e auditoria dos TSV MT5 do laboratorio ORB (plano G1-G3, Task 2).

Formato (spec secao 4 / export real): delimitador ``\\t``, encoding
``utf-8-sig``, header **exato com colchetes**::

    <DATE>\\t<TIME>\\t<OPEN>\\t<HIGH>\\t<LOW>\\t<CLOSE>\\t<TICKVOL>\\t<VOL>\\t<SPREAD>

Data ``%Y.%m.%d``; hora ``%H:%M`` ou ``%H:%M:%S``. Os timestamps sao
declarados UTC+0 de **abertura M1** e convertidos para epoch sem
arredondamento (``segundos != 00`` sao preservados no epoch; a mera
declaracao nao autentica o relogio -- ``declared_only``, Global Constraints).

Contrato iter vs. audit (decisao da Task 2, documentada e testada):

- ``iter_csv_bars`` e fail-closed: header errado ou qualquer linha
  malformada (estrutural: colunas/data/hora/numeros; ou semantica:
  ``OrbBar`` invalida, ex. OHLC incoerente) levanta ``ResearchError``
  com o numero da linha fisica (``invalid_csv_header`` na linha 1,
  ``invalid_csv_row`` nas demais).
- ``audit_csv`` e auditoria tolerante: le as linhas cruas e **conta**
  em vez de propagar o erro de ``OrbBar`` -- duplicatas, gaps >60s,
  ``bad_ohlc`` (linha numericamente parseavel mas rejeitada por
  ``OrbBar``), segundos nao-zero (``unaligned_seconds``) e header
  errado (``header_ok=False``, ``rows=0``: sem header confiavel as
  colunas nao sao interpretadas) sao registrados no ``CsvAudit`` sem
  levantar. Linhas estruturalmente inparseaveis (colunas/data/hora/
  numero ilegivel, sem epoch utilizavel) seguem levantando
  ``invalid_csv_row`` com a linha, nas duas vias.
"""
from __future__ import annotations

import hashlib
import math
import re
from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

from services.orb_research.clock import ny_datetime
from services.orb_research.contracts import OrbBar
from services.research.contracts import ResearchError

__all__ = [
    "EXPECTED_HEADER",
    "CsvAudit",
    "HighLowBar",
    "iter_csv_bars",
    "iter_csv_high_low",
    "audit_csv",
    "sha256_file",
]

EXPECTED_HEADER = (
    "<DATE>\t<TIME>\t<OPEN>\t<HIGH>\t<LOW>\t<CLOSE>\t<TICKVOL>\t<VOL>\t<SPREAD>"
)

_DATE_RE = re.compile(r"^\d{4}\.\d{2}\.\d{2}$")
_TIME_RE = re.compile(r"^\d{2}:\d{2}(:\d{2})?$")


@dataclass(frozen=True)
class CsvAudit:
    """Resultado da auditoria de um TSV (campos do plano, Task 2).

    ``duplicate_epochs`` conta linhas (apos a primeira) cujo epoch ja
    foi visto; ``gap_gt_60s``/``max_gap_seconds`` usam deltas entre
    epochs consecutivos **na ordem do arquivo**; ``monotonic`` exige
    epochs estritamente crescentes; ``first_epoch``/``last_epoch`` sao
    os epochs da primeira/ultima linha de dados (``None`` se nao ha
    linhas interpretaveis -- arquivo so com header ou header invalido).
    """

    sha256: str
    size: int
    rows: int
    first_epoch: int | None
    last_epoch: int | None
    monotonic: bool
    duplicate_epochs: int
    gap_gt_60s: int
    max_gap_seconds: int
    bad_ohlc: int
    unaligned_seconds: int
    header_ok: bool
    bad_ohlc_ny_dates: dict[str, int] = field(default_factory=dict)


@dataclass(frozen=True)
class HighLowBar:
    """Barra minima para E0: epoch + high/low (o oraculo ignora open/close).

    Existe para reproduzir o oraculo mesmo quando open/close do export sao
    incoerentes com high/low; essas linhas nunca entram na execucao G2.
    High/low sao preservados verbatim, inclusive quando ``low > high``: o
    oraculo AEI-004 le os campos brutos e nao valida essa coerencia, e o
    replay E0 precisa observar exatamente o mesmo conteudo. A auditoria
    registra as datas NY afetadas para que G2 as exclua por inteiro.
    """

    epoch_utc: int
    high: float
    low: float

    def __post_init__(self) -> None:
        if not isinstance(self.epoch_utc, int) or isinstance(self.epoch_utc, bool):
            raise ResearchError(
                "invalid_orb_bar",
                f"epoch_utc must be int, got {self.epoch_utc!r}",
            )
        for name, value in (("high", self.high), ("low", self.low)):
            if (
                not isinstance(value, (int, float))
                or isinstance(value, bool)
                or not math.isfinite(float(value))
                or float(value) <= 0
            ):
                raise ResearchError(
                    "invalid_orb_bar",
                    f"{name} must be finite > 0, got {value!r}",
                )
        # Sem checagem low <= high: valores brutos sao preservados para o
        # replay E0. A coerencia OHLC e auditada separadamente (``bad_ohlc``)
        # e tratada pela exclusao da sessao NY, nunca por reparo de preco.


def sha256_file(path: str | Path) -> str:
    """SHA-256 hexdigest do conteudo bruto de ``path`` (leitura em blocos)."""
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(64 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _invalid_row(line_no: int, detail: str) -> ResearchError:
    return ResearchError("invalid_csv_row", f"line {line_no}: {detail}")


def _parse_epoch(date_s: str, time_s: str, line_no: int) -> tuple[int, int]:
    """Epoch UTC exato (sem arredondamento) e segundos da hora declarada."""
    if not _DATE_RE.match(date_s) or not _TIME_RE.match(time_s):
        raise _invalid_row(line_no, f"invalid date/time fields: {date_s!r} {time_s!r}")
    fmt = "%Y.%m.%d %H:%M:%S" if time_s.count(":") == 2 else "%Y.%m.%d %H:%M"
    try:
        parsed = datetime.strptime(f"{date_s} {time_s}", fmt)
    except ValueError as exc:
        raise _invalid_row(line_no, f"invalid date/time: {exc}") from exc
    moment = parsed.replace(tzinfo=timezone.utc)
    return int(moment.timestamp()), parsed.second


@dataclass(frozen=True)
class _RawRow:
    epoch_utc: int
    seconds: int
    open: float
    high: float
    low: float
    close: float
    tick_volume: int
    real_volume: int
    spread_points: float


def _parse_raw_row(line: str, line_no: int) -> _RawRow:
    """Parse estrutural de uma linha de dados (sem validar o OHLC)."""
    fields = [field.strip() for field in line.rstrip("\r\n").split("\t")]
    if len(fields) != 9:
        raise _invalid_row(
            line_no, f"expected 9 tab-separated fields, got {len(fields)}"
        )
    date_s, time_s, open_s, high_s, low_s, close_s, tickvol_s, vol_s, spread_s = fields
    epoch_utc, seconds = _parse_epoch(date_s, time_s, line_no)
    try:
        open_, high, low, close = (
            float(open_s),
            float(high_s),
            float(low_s),
            float(close_s),
        )
        tick_volume = int(tickvol_s)
        real_volume = int(vol_s)
        spread_points = float(spread_s)
    except ValueError as exc:
        raise _invalid_row(line_no, f"invalid numeric field: {exc}") from exc
    return _RawRow(
        epoch_utc=epoch_utc,
        seconds=seconds,
        open=open_,
        high=high,
        low=low,
        close=close,
        tick_volume=tick_volume,
        real_volume=real_volume,
        spread_points=spread_points,
    )


def _to_orb_bar(raw: _RawRow) -> OrbBar:
    return OrbBar(
        epoch_utc=raw.epoch_utc,
        open=raw.open,
        high=raw.high,
        low=raw.low,
        close=raw.close,
        tick_volume=raw.tick_volume,
        real_volume=raw.real_volume,
        spread_points=raw.spread_points,
    )


def _read_header(handle, path: str | Path) -> bool:
    first = handle.readline()
    if first.rstrip("\r\n") != EXPECTED_HEADER:
        raise ResearchError(
            "invalid_csv_header",
            f"line 1: expected header {EXPECTED_HEADER!r}, got "
            f"{first.rstrip(chr(13) + chr(10))!r} in {path}",
        )
    return True


def iter_csv_bars(
    path: str | Path,
    *,
    skip_invalid_ohlc: bool = False,
    invalid_sink: list | None = None,
) -> Iterator[OrbBar]:
    """Itera ``OrbBar`` do TSV MT5 em ``path``; fail-closed com linha.

    Header exato obrigatorio (linha 1); cada linha malformada --
    estrutural ou OHLC rejeitado por ``OrbBar`` -- levanta
    ``ResearchError('invalid_csv_row')`` citando a linha fisica.
    Linhas em branco sao ignoradas (mas contam na numeracao fisica).

    ``skip_invalid_ohlc=True`` existe somente para execucao G2 apos a
    auditoria: a linha incoerente e registrada em ``invalid_sink`` como
    ``(line_no, epoch_utc, detail)`` e omitida; o chamador deve excluir a
    sessao NY inteira e comprovar que a data estava no manifesto.
    """
    with open(path, encoding="utf-8-sig", newline="") as handle:
        _read_header(handle, path)
        for line_no, line in enumerate(handle, start=2):
            if not line.strip():
                continue
            raw = _parse_raw_row(line, line_no)
            try:
                yield _to_orb_bar(raw)
            except ResearchError as exc:
                detail = exc.message or str(exc)
                if skip_invalid_ohlc:
                    if invalid_sink is not None:
                        invalid_sink.append((line_no, raw.epoch_utc, detail))
                    continue
                raise _invalid_row(line_no, detail) from exc


def iter_csv_high_low(path: str | Path) -> Iterator[HighLowBar]:
    """Itera high/low do TSV mesmo com open/close incoerentes (replay E0).

    O oraculo AEI-004 usa somente ``<HIGH>``/``<LOW>``; esta via reproduz
    exatamente o que ele observa. High/low precisam ser finitos e positivos,
    mas ``low > high`` e aceito verbatim: e uma incoerencia do export que a
    auditoria registra e G2 exclui na sessao NY inteira, sem reparar precos.
    """
    with open(path, encoding="utf-8-sig", newline="") as handle:
        _read_header(handle, path)
        for line_no, line in enumerate(handle, start=2):
            if not line.strip():
                continue
            raw = _parse_raw_row(line, line_no)
            try:
                yield HighLowBar(epoch_utc=raw.epoch_utc, high=raw.high, low=raw.low)
            except ResearchError as exc:
                raise _invalid_row(line_no, exc.message or str(exc)) from exc


def audit_csv(path: str | Path) -> CsvAudit:
    """Audita o TSV sem cair nas inconsistencias contabeis (ver docstring).

    Conta duplicatas/gaps/bad_ohlc/segundos nao-zero e reporta
    ``header_ok=False`` (com ``rows=0``) para header sem colchetes;
    linhas estruturalmente inparseaveis levantam ``invalid_csv_row``
    com a linha fisica, como em ``iter_csv_bars``.
    """
    digest = sha256_file(path)
    size = Path(path).stat().st_size
    rows = 0
    first_epoch: int | None = None
    last_epoch: int | None = None
    previous_epoch: int | None = None
    monotonic = True
    duplicate_epochs = 0
    gap_gt_60s = 0
    max_gap_seconds = 0
    bad_ohlc = 0
    bad_ohlc_ny_dates: dict[str, int] = {}
    unaligned_seconds = 0
    seen_epochs: set[int] = set()

    with open(path, encoding="utf-8-sig", newline="") as handle:
        header_line = handle.readline()
        if header_line.rstrip("\r\n") != EXPECTED_HEADER:
            return CsvAudit(
                sha256=digest,
                size=size,
                rows=0,
                first_epoch=None,
                last_epoch=None,
                monotonic=True,
                duplicate_epochs=0,
                gap_gt_60s=0,
                max_gap_seconds=0,
                bad_ohlc=0,
                unaligned_seconds=0,
                header_ok=False,
            )
        for line_no, line in enumerate(handle, start=2):
            if not line.strip():
                continue
            raw = _parse_raw_row(line, line_no)
            rows += 1
            if first_epoch is None:
                first_epoch = raw.epoch_utc
            last_epoch = raw.epoch_utc
            if raw.epoch_utc in seen_epochs:
                duplicate_epochs += 1
            seen_epochs.add(raw.epoch_utc)
            if previous_epoch is not None:
                delta = raw.epoch_utc - previous_epoch
                if delta <= 0:
                    monotonic = False
                if delta > 60:
                    gap_gt_60s += 1
                if delta > max_gap_seconds:
                    max_gap_seconds = delta
            previous_epoch = raw.epoch_utc
            if raw.seconds != 0:
                unaligned_seconds += 1
            try:
                _to_orb_bar(raw)
            except ResearchError:
                # Auditoria: OHLC/volume/spread rejeitado por OrbBar conta
                # como bad_ohlc em vez de propagar (ver docstring do modulo).
                bad_ohlc += 1
                ny_date = ny_datetime(raw.epoch_utc).date().isoformat()
                bad_ohlc_ny_dates[ny_date] = bad_ohlc_ny_dates.get(ny_date, 0) + 1

    return CsvAudit(
        sha256=digest,
        size=size,
        rows=rows,
        first_epoch=first_epoch,
        last_epoch=last_epoch,
        monotonic=monotonic,
        duplicate_epochs=duplicate_epochs,
        gap_gt_60s=gap_gt_60s,
        max_gap_seconds=max_gap_seconds,
        bad_ohlc=bad_ohlc,
        unaligned_seconds=unaligned_seconds,
        header_ok=True,
        bad_ohlc_ny_dates=dict(sorted(bad_ohlc_ny_dates.items())),
    )
