"""Replay E0 em tres vias (plano G1-G3, Task 4).

Compara, sem executar nenhum oraculo real nos testes, tres fontes das
linhas E0 sinteticas/preservadas:

1. artefatos preservados (``daily_event_rows.csv`` + ``report.json``),
2. reexecucao do script-oraculo (via ``run_oracle_reexec``, subprocess sem
   shell; nos testes um oraculo falso sintetico),
3. linhas novas (``E0Row.to_dict()`` de ``events`` ou dicts equivalentes).

Precedencia fixa de ``three_way_replay``: reexec != preservado (linhas OU
agregados do report) => ``oracle_unreconciled`` (prevalece mesmo se o novo
tambem divergir); senao novo != reexec/preservado => ``mismatch``; iguais
=> ``matched``; artefato ausente => ``unavailable``.

Comparacao: datas/estados/flags/contagens exatos; floats com tolerancia
absoluta (padrao ``1e-12``) apenas float x float (int x float e exato).
``compare_reports`` exclui apenas no nivel raiz as chaves volateis nomeadas
em ``VOLATILE_REPORT_KEYS`` (``generated_utc``/``outputs`` do topo) e aceita
normalizacao/sufixo relativo-absoluto somente em ``files[i].source_path``;
qualquer outra diferenca, inclusive aninhada, e divergencia.
"""
from __future__ import annotations

import csv
import json
import math
import ntpath
import subprocess
import sys
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path

__all__ = [
    "ORACLE_TIMEOUT_SECONDS",
    "VOLATILE_REPORT_KEYS",
    "DiffReport",
    "ReplayReport",
    "run_oracle_reexec",
    "parse_daily_rows",
    "compare_rows",
    "compare_reports",
    "three_way_replay",
]

# Exportacoes reais de ~8 milhoes de linhas levam varios minutos no
# pandas; 300s e curto demais para a reexecucao integral.
ORACLE_TIMEOUT_SECONDS = 1800

# Chaves volateis do topo do report.json do oraculo (C1): SOMENTE estas,
# SOMENTE no nivel raiz. Nada aninhado e excluido (ex.: summaries.X.timestamp
# divergente e divergencia, nao volatil).
VOLATILE_REPORT_KEYS = frozenset({"generated_utc", "outputs"})

_MISSING = object()


@dataclass(frozen=True)
class DiffReport:
    """Resultado de uma comparacao: lista de diferencas (vazia = igual)."""

    differences: tuple[str, ...] = ()

    @property
    def equal(self) -> bool:
        return not self.differences

    @property
    def is_equal(self) -> bool:
        return self.equal


@dataclass(frozen=True)
class ReplayReport:
    """Tres vias do replay E0 (plano T4).

    ``preserved_vs_reexec`` combina linhas e agregados do report;
    ``preserved_vs_new``/``new_vs_reexec`` comparam as linhas. Diff nao
    computavel por artefato ausente e ``None`` (status ``unavailable``).
    """

    preserved_vs_reexec: DiffReport | None = None
    preserved_vs_new: DiffReport | None = None
    new_vs_reexec: DiffReport | None = None
    status: str = "unavailable"
    missing_artifacts: tuple[str, ...] = ()


def run_oracle_reexec(oracle_path, data_dir, out_dir, timeout=ORACLE_TIMEOUT_SECONDS):
    """Reexecuta o script-oraculo AEI-004 e devolve ``(report, rows)``.

    ``subprocess.run([sys.executable, oracle, "--data-dir", ..., "--output-dir",
    ...], check=True, timeout=...)`` sem shell. Le
    ``daily_event_rows.csv``/``report.json`` de ``out_dir`` apos a execucao.
    """
    oracle = str(oracle_path)
    subprocess.run(
        [
            sys.executable,
            oracle,
            "--data-dir",
            str(data_dir),
            "--output-dir",
            str(out_dir),
        ],
        check=True,
        timeout=timeout,
    )
    out = Path(out_dir)
    with open(out / "report.json", encoding="utf-8") as handle:
        report = json.load(handle)
    rows = parse_daily_rows(out / "daily_event_rows.csv")
    return report, rows


def _parse_scalar(text):
    """Converte um campo CSV: vazio->None, True/False->bool, int->float->str."""
    if text is None or text == "":
        return None
    if text == "True":
        return True
    if text == "False":
        return False
    try:
        return int(text)
    except ValueError:
        pass
    try:
        return float(text)
    except ValueError:
        return text


def parse_daily_rows(path) -> list[dict]:
    """Le ``daily_event_rows.csv`` convertendo tipos (int, depois float, str)."""
    with open(path, newline="", encoding="utf-8-sig") as handle:
        reader = csv.DictReader(handle)
        return [
            {key: _parse_scalar(value) for key, value in raw.items() if key is not None}
            for raw in reader
        ]


def _as_row_dict(row) -> dict:
    if hasattr(row, "to_dict"):
        return dict(row.to_dict())
    if isinstance(row, Mapping):
        return dict(row)
    raise TypeError(f"unsupported row type: {type(row).__name__}")


def _normalize_scalar(value):
    """Normaliza representacoes CSV vs. objetos (bool/None) para comparacao."""
    if value is _MISSING:
        return None
    if value is None:
        return None
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        if value == "":
            return None
        if value == "True":
            return True
        if value == "False":
            return False
        return value
    return value


def _scalars_equal(a, b, tol: float) -> bool:
    a = _normalize_scalar(a)
    b = _normalize_scalar(b)
    if a is None or b is None:
        return a is None and b is None
    if isinstance(a, bool) or isinstance(b, bool):
        return isinstance(a, bool) and isinstance(b, bool) and a == b
    a_num = isinstance(a, (int, float)) and not isinstance(a, bool)
    b_num = isinstance(b, (int, float)) and not isinstance(b, bool)
    if a_num and b_num:
        if type(a) is int and type(b) is int:
            return a == b
        if isinstance(a, float) and isinstance(b, float):
            # Minor (i): tolerancia SOMENTE float x float.
            if math.isnan(a) or math.isnan(b):
                return math.isnan(a) and math.isnan(b)
            return abs(a - b) <= tol
        # int x float misto: igualdade exata, sem tolerancia.
        return float(a) == float(b)
    return a == b


def _row_key(row: dict, index: int):
    asset = row.get("asset")
    date = row.get("session_date")
    if asset is not None or date is not None:
        return ("" if asset is None else str(asset), "" if date is None else str(date))
    return (f"__index_{index}",)


def compare_rows(a: Iterable, b: Iterable, tol: float = 1e-12) -> DiffReport:
    """Compara linhas E0 por chave (asset, session_date).

    Datas, estados (``trigger``), flags booleanas e contagens inteiras sao
    exatos; floats usam tolerancia absoluta ``tol``. Aceita dicts ou objetos
    com ``to_dict()`` (ex.: ``E0Row``).
    """
    rows_a = [_as_row_dict(r) for r in a]
    rows_b = [_as_row_dict(r) for r in b]
    map_a = {_row_key(r, i): r for i, r in enumerate(rows_a)}
    map_b = {_row_key(r, i): r for i, r in enumerate(rows_b)}
    differences: list[str] = []
    # Minor (ii): chave duplicada nao pode colapsar silenciosamente no dict.
    if len(map_a) != len(rows_a):
        differences.append(
            f"rows: duplicate keys in first ({len(rows_a)} rows, {len(map_a)} distinct keys)"
        )
    if len(map_b) != len(rows_b):
        differences.append(
            f"rows: duplicate keys in second ({len(rows_b)} rows, {len(map_b)} distinct keys)"
        )
    for key in sorted(set(map_a) | set(map_b)):
        label = "/".join(part for part in key if part and not part.startswith("__"))
        prefix = label or str(key)
        if key not in map_a:
            differences.append(f"rows[{prefix}]: only in second")
            continue
        if key not in map_b:
            differences.append(f"rows[{prefix}]: only in first")
            continue
        ra, rb = map_a[key], map_b[key]
        for field in sorted(set(ra) | set(rb)):
            va = ra.get(field, _MISSING)
            vb = rb.get(field, _MISSING)
            if not _scalars_equal(va, vb, tol):
                differences.append(
                    f"rows[{prefix}].{field}: {va!r} != {vb!r}"
                )
    return DiffReport(tuple(differences))


def _strip_volatile(value):
    # C1: remove SOMENTE no nivel raiz, sem recursao. Chaves aninhadas com o
    # mesmo nome (ex.: summaries.X.timestamp/outputs) permanecem e divergem.
    if isinstance(value, dict):
        return {k: v for k, v in value.items() if k not in VOLATILE_REPORT_KEYS}
    return value


def _source_paths_equal(a, b) -> bool:
    if not isinstance(a, str) or not isinstance(b, str):
        return False
    left = ntpath.normcase(ntpath.normpath(a))
    right = ntpath.normcase(ntpath.normpath(b))
    if left == right:
        return True
    left_absolute = ntpath.isabs(left)
    right_absolute = ntpath.isabs(right)
    if left_absolute == right_absolute:
        return False
    absolute, relative = (left, right) if left_absolute else (right, left)
    return absolute.endswith(ntpath.sep + relative)


def _is_files_source_path(path: str) -> bool:
    suffix = "].source_path"
    return (
        path.startswith("files[")
        and path.endswith(suffix)
        and path[len("files[") : -len(suffix)].isdigit()
    )


def _diff_values(path: str, a, b, tol: float, out: list[str]) -> None:
    if _is_files_source_path(path) and _source_paths_equal(a, b):
        return
    if isinstance(a, dict) and isinstance(b, dict):
        for key in sorted(set(a) | set(b)):
            sub = f"{path}.{key}" if path else str(key)
            if key not in a:
                out.append(f"{sub}: only in second")
            elif key not in b:
                out.append(f"{sub}: only in first")
            else:
                _diff_values(sub, a[key], b[key], tol, out)
        return
    if isinstance(a, list) and isinstance(b, list):
        if len(a) != len(b):
            out.append(f"{path}: length {len(a)} != {len(b)}")
            return
        for i, (va, vb) in enumerate(zip(a, b)):
            _diff_values(f"{path}[{i}]", va, vb, tol, out)
        return
    if not _scalars_equal(a, b, tol):
        out.append(f"{path}: {a!r} != {b!r}")


def compare_reports(a, b, tol: float = 1e-12) -> DiffReport:
    """Compara reports do oraculo (agregados/summaries e demais campos).

    Exclui apenas no nivel raiz as chaves em ``VOLATILE_REPORT_KEYS``
    (``generated_utc`` e ``outputs`` produzidos pelo oraculo no topo), sem
    recursao. Apenas ``files[i].source_path`` aceita slash/case/normalizacao
    e sufixo entre um caminho relativo e um absoluto. Ints exatos; int x
    float exato; float x float com tolerancia absoluta ``tol``.
    """
    stripped_a = _strip_volatile(a)
    stripped_b = _strip_volatile(b)
    differences: list[str] = []
    _diff_values("", stripped_a, stripped_b, tol, differences)
    return DiffReport(tuple(differences))


def _merge(left: DiffReport, right: DiffReport) -> DiffReport:
    return DiffReport(left.differences + right.differences)


def three_way_replay(preserved_dir, reexec_out, new_rows) -> ReplayReport:
    """Replay E0 em tres vias com precedencia fixa (ver docstring do modulo).

    ``reexec_out`` pode ser um diretorio com
    ``daily_event_rows.csv``/``report.json`` ou a tupla ``(report, rows)``
    devolvida por ``run_oracle_reexec``. ``new_rows`` aceita dicts ou
    ``E0Row`` (via ``to_dict()``).
    """
    preserved_dir = Path(preserved_dir)
    missing: list[str] = []

    preserved_rows_path = preserved_dir / "daily_event_rows.csv"
    preserved_report_path = preserved_dir / "report.json"
    if not preserved_rows_path.exists():
        missing.append(str(preserved_rows_path))
    if not preserved_report_path.exists():
        missing.append(str(preserved_report_path))

    reexec_rows: list[dict] | None = None
    reexec_report = None
    if isinstance(reexec_out, tuple) and len(reexec_out) == 2:
        reexec_report, reexec_raw = reexec_out
        reexec_rows = [_as_row_dict(r) for r in reexec_raw]
    else:
        out_dir = Path(reexec_out)
        rows_path = out_dir / "daily_event_rows.csv"
        report_path = out_dir / "report.json"
        if not rows_path.exists():
            missing.append(str(rows_path))
        if not report_path.exists():
            missing.append(str(report_path))
        if rows_path.exists() and report_path.exists():
            reexec_rows = parse_daily_rows(rows_path)
            with open(report_path, encoding="utf-8") as handle:
                reexec_report = json.load(handle)

    if missing:
        return ReplayReport(status="unavailable", missing_artifacts=tuple(missing))

    preserved_rows = parse_daily_rows(preserved_rows_path)
    with open(preserved_report_path, encoding="utf-8") as handle:
        preserved_report = json.load(handle)
    new = [_as_row_dict(r) for r in new_rows]

    preserved_vs_reexec = _merge(
        compare_rows(preserved_rows, reexec_rows),
        compare_reports(preserved_report, reexec_report),
    )
    preserved_vs_new = compare_rows(preserved_rows, new)
    new_vs_reexec = compare_rows(new, reexec_rows)

    # Precedencia: oracle_unreconciled prevalece sobre mismatch do novo.
    if not preserved_vs_reexec.equal:
        status = "oracle_unreconciled"
    elif not new_vs_reexec.equal or not preserved_vs_new.equal:
        status = "mismatch"
    else:
        status = "matched"
    return ReplayReport(
        preserved_vs_reexec=preserved_vs_reexec,
        preserved_vs_new=preserved_vs_new,
        new_vs_reexec=new_vs_reexec,
        status=status,
    )
