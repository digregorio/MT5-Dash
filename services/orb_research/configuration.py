"""Loader estrito do TOML do ORB (``schema_version=1``, via ``tomllib``).

Fail-closed: chave desconhecida (topo, secao ou cenario de custo), tipo
errado, valor fora dos enums/faixas ou ``schema_version != 1`` levantam
``ResearchError('invalid_orb_config')``. Secoes/keys ausentes assumem os
defaults do protocolo congelado (plano Task 1, linha do TOML v1); a
exigencia dos 6 ativos e do registry (``OrbRegistry.from_config``), nao
deste loader -- assim config sintetica parcial pode ser rejeitada pelo
registry com o motivo correto.
"""
from __future__ import annotations

import math
import re
import tomllib
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from types import MappingProxyType

from services.orb_research.contracts import DocumentedCostScenario
from services.research.contracts import ResearchError

__all__ = ["OrbConfig", "load_orb_config"]

_TIME_RE = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")
_TOP_LEVEL_KEYS = {
    "schema_version", "windows", "bootstrap", "calibration", "thresholds",
    "hypothetical_grades", "documented_costs", "assets",
}
_COST_KEYS = {
    "scenario_id", "asset_id", "provenance", "unit", "period_start", "period_end",
    "applies_to", "spread_rt_r", "slippage_side_r", "commission_rt_r", "financing_r",
}


class _InvalidOrbConfig(ResearchError):
    def __init__(self, message: str):
        super().__init__("invalid_orb_config", message)


def _fail(message: str) -> None:
    raise _InvalidOrbConfig(message)


@dataclass(frozen=True)
class OrbConfig:
    schema_version: int = 1
    pre_start: str = "08:12"
    pre_end: str = "09:12"
    or15_start: str = "09:30"
    or15_end: str = "09:45"
    buffer_fraction: float = 0.01
    cutoff: str = "10:30"
    horizon: str = "15:59"
    block_weeks: int = 4
    replicas: int = 10000
    seed_namespace: int = 4004
    calibration_ext: int = 5000
    calibration_int: int = 2000
    ci_thresholds: tuple[float, float] = (0.93, 0.97)
    type1_thresholds: tuple[float, float] = (0.03, 0.07)
    alpha: float = 0.05
    hypothetical_r_grades: tuple[float, ...] = (0.0, 0.05, 0.10, 0.20)
    hypothetical_percent_range_grades: tuple[float, ...] = (0.0, 0.0005, 0.001, 0.0025, 0.005)
    documented_costs: tuple[DocumentedCostScenario, ...] = ()
    assets: Mapping[str, str] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(self, "assets", MappingProxyType(dict(self.assets)))
        object.__setattr__(self, "documented_costs", tuple(self.documented_costs))
        object.__setattr__(self, "ci_thresholds", tuple(self.ci_thresholds))
        object.__setattr__(self, "type1_thresholds", tuple(self.type1_thresholds))
        object.__setattr__(self, "hypothetical_r_grades", tuple(self.hypothetical_r_grades))
        object.__setattr__(
            self,
            "hypothetical_percent_range_grades",
            tuple(self.hypothetical_percent_range_grades),
        )


def _section(data: Mapping, name: str, allowed: set[str]) -> dict:
    raw = data.get(name, {})
    if not isinstance(raw, dict):
        _fail(f"[{name}] must be a table")
    unknown = set(raw) - allowed
    if unknown:
        _fail(f"unknown key(s) in [{name}]: {', '.join(sorted(unknown))}")
    return raw


def _time_field(section: dict, key: str, default: str, section_name: str) -> str:
    value = section.get(key, default)
    if not isinstance(value, str) or not _TIME_RE.match(value):
        _fail(f"[{section_name}].{key} must be HH:MM, got {value!r}")
    return value


def _int_field(section: dict, key: str, default: int, section_name: str) -> int:
    value = section.get(key, default)
    if type(value) is not int or value <= 0:
        _fail(f"[{section_name}].{key} must be a positive int, got {value!r}")
    return value


def _number(value: object) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    number = float(value)
    return number if math.isfinite(number) else None


def _threshold_pair(section: dict, key: str, default: tuple[float, float]) -> tuple[float, float]:
    raw = section.get(key, list(default))
    if not isinstance(raw, (list, tuple)) or len(raw) != 2:
        _fail(f"[thresholds].{key} must be a [low, high] pair")
    low, high = _number(raw[0]), _number(raw[1])
    if low is None or high is None or not (0.0 <= low < high <= 1.0):
        _fail(f"[thresholds].{key} must satisfy 0 <= low < high <= 1, got {raw!r}")
    return (low, high)


def _grade_tuple(section: dict, key: str, default: tuple[float, ...]) -> tuple[float, ...]:
    raw = section.get(key, list(default))
    if not isinstance(raw, (list, tuple)):
        _fail(f"[hypothetical_grades].{key} must be a list of numbers")
    grades = tuple(_number(item) for item in raw)
    if any(grade is None or grade < 0 for grade in grades):
        _fail(f"[hypothetical_grades].{key} must contain finite numbers >= 0, got {raw!r}")
    return grades  # type: ignore[return-value]


def _documented_costs(raw: object) -> tuple[DocumentedCostScenario, ...]:
    if raw is None:
        return ()
    if not isinstance(raw, list):
        _fail("documented_costs must be a list of tables")
    scenarios: list[DocumentedCostScenario] = []
    for entry in raw:
        if not isinstance(entry, dict) or set(entry) != _COST_KEYS:
            _fail(f"documented_costs entry must have exactly the keys {sorted(_COST_KEYS)}")
        for text_key in ("scenario_id", "asset_id", "provenance", "period_start", "period_end"):
            if not isinstance(entry[text_key], str) or not entry[text_key]:
                _fail(f"documented_costs.{text_key} must be a non-empty string")
        if entry["unit"] not in ("R", "percent_range"):
            _fail(f"documented_costs.unit must be 'R' or 'percent_range', got {entry['unit']!r}")
        applies_to = entry["applies_to"]
        if not isinstance(applies_to, list) or any(not isinstance(item, str) for item in applies_to):
            _fail("documented_costs.applies_to must be a list of strings")
        rates: dict[str, float] = {}
        for rate_key in ("spread_rt_r", "slippage_side_r", "commission_rt_r", "financing_r"):
            rate = _number(entry[rate_key])
            if rate is None or rate < 0:
                _fail(f"documented_costs.{rate_key} must be finite >= 0, got {entry[rate_key]!r}")
            rates[rate_key] = rate
        try:
            scenarios.append(
                DocumentedCostScenario(
                    scenario_id=entry["scenario_id"],
                    asset_id=entry["asset_id"],
                    provenance=entry["provenance"],
                    unit=entry["unit"],
                    period_start=entry["period_start"],
                    period_end=entry["period_end"],
                    applies_to=tuple(applies_to),
                    **rates,
                )
            )
        except ResearchError as exc:
            _fail(f"invalid documented_costs entry: {exc}")
    return tuple(scenarios)


def _assets(raw: object) -> dict[str, str]:
    if raw is None:
        return {}
    if not isinstance(raw, dict) or any(
        not isinstance(key, str) or not isinstance(value, str) or not value
        for key, value in raw.items()
    ):
        _fail("[assets] must map non-empty symbol strings to stem strings")
    return dict(raw)


def load_orb_config(path: str | Path) -> OrbConfig:
    """Carrega e valida estritamente o TOML do ORB em ``path``."""
    try:
        with open(path, "rb") as handle:
            data = tomllib.load(handle)
    except tomllib.TOMLDecodeError as exc:
        raise _InvalidOrbConfig(f"invalid TOML: {exc}") from exc
    if not isinstance(data, dict):
        _fail("top level must be a TOML table")
    unknown = set(data) - _TOP_LEVEL_KEYS
    if unknown:
        _fail(f"unknown top-level key(s): {', '.join(sorted(unknown))}")
    schema_version = data.get("schema_version")
    if type(schema_version) is not int or schema_version != 1:
        _fail(f"schema_version must be int 1, got {schema_version!r}")

    windows = _section(
        data, "windows",
        {"pre_start", "pre_end", "or15_start", "or15_end", "buffer_fraction", "cutoff", "horizon"},
    )
    buffer_fraction = _number(windows.get("buffer_fraction", 0.01))
    if buffer_fraction is None or buffer_fraction < 0:
        _fail(f"[windows].buffer_fraction must be finite >= 0, got {windows.get('buffer_fraction')!r}")
    pre_start = _time_field(windows, "pre_start", "08:12", "windows")
    pre_end = _time_field(windows, "pre_end", "09:12", "windows")
    or15_start = _time_field(windows, "or15_start", "09:30", "windows")
    or15_end = _time_field(windows, "or15_end", "09:45", "windows")
    if not (pre_start < pre_end and or15_start < or15_end):
        _fail("[windows] starts must be before their ends")

    bootstrap = _section(data, "bootstrap", {"block_weeks", "replicas", "seed_namespace"})
    calibration = _section(data, "calibration", {"ext", "int"})
    thresholds = _section(data, "thresholds", {"ci", "type1", "alpha"})
    alpha = _number(thresholds.get("alpha", 0.05))
    if alpha is None or not (0.0 < alpha < 1.0):
        _fail(f"[thresholds].alpha must be in (0, 1), got {thresholds.get('alpha')!r}")
    grades = _section(data, "hypothetical_grades", {"r", "percent_range"})

    return OrbConfig(
        schema_version=schema_version,
        pre_start=pre_start,
        pre_end=pre_end,
        or15_start=or15_start,
        or15_end=or15_end,
        buffer_fraction=buffer_fraction,
        cutoff=_time_field(windows, "cutoff", "10:30", "windows"),
        horizon=_time_field(windows, "horizon", "15:59", "windows"),
        block_weeks=_int_field(bootstrap, "block_weeks", 4, "bootstrap"),
        replicas=_int_field(bootstrap, "replicas", 10000, "bootstrap"),
        seed_namespace=_int_field(bootstrap, "seed_namespace", 4004, "bootstrap"),
        calibration_ext=_int_field(calibration, "ext", 5000, "calibration"),
        calibration_int=_int_field(calibration, "int", 2000, "calibration"),
        ci_thresholds=_threshold_pair(thresholds, "ci", (0.93, 0.97)),
        type1_thresholds=_threshold_pair(thresholds, "type1", (0.03, 0.07)),
        alpha=alpha,
        hypothetical_r_grades=_grade_tuple(grades, "r", (0.0, 0.05, 0.10, 0.20)),
        hypothetical_percent_range_grades=_grade_tuple(
            grades, "percent_range", (0.0, 0.0005, 0.001, 0.0025, 0.005)
        ),
        documented_costs=_documented_costs(data.get("documented_costs")),
        assets=_assets(data.get("assets")),
    )
