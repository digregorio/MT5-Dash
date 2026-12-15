"""Bootstrap HT uniforme em blocos NY (plano G1-G3, Task 7).

Estimador primario HT por ano e bloco de semanas-calendario NY:

    T*_y = (1/N_y) * sum_b S_y,J_b      (B_y sorteios uniformes com reposicao)
    T*   = sum_y (N_y/N) * T*_y         (replicas ligadas pelo mesmo indice)

``N_y`` e o denominador original fixo do ano (nunca o reamostrado).
Geradores independentes por ano, um unico fluxo por ano (sem reseed entre
replicas). PPS e apenas sensibilidade descritiva: nunca alimenta gate.

Nulo: observacoes centradas pela media GLOBAL da particao (todos os anos
do dict) antes das somas por bloco; ``p=(1+#)/(reps+1)`` (10001 no padrao).
IC95: quantis lineares 0.025/0.975 do HT nao-centrado, sem multiplicidade.

Flags bloqueiam o gate (``p_calc=None``, ``gate_p=1``, ``ci=None``):
``B<2`` insufficient, ``2<=B<=12`` small (heranca: pior estado entre anos,
insufficient prevalece sobre small), e ``degenerate_variance`` combinada
somente quando todos os anos sao degenerados -- um unico ano degenerado
nao degenera o combinado.
"""
from __future__ import annotations

import hashlib
import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from numbers import Real
from types import MappingProxyType
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import numpy as np

from services.research.contracts import ResearchError

__all__ = [
    "Block",
    "BootstrapOutcome",
    "DEFAULT_REPS",
    "SEED_PURPOSES",
    "build_seed_key",
    "ci95",
    "derive_seed",
    "form_blocks",
    "ht_replicates",
    "make_generator",
    "null_test",
    "pps_replicates",
]

DEFAULT_REPS = 10000
SEED_PURPOSES = frozenset({"null_p", "ci", "ci_net_2026"})
_FLAG_NAMES = ("insufficient_blocks", "small_block_count", "degenerate_variance")


# ---------------------------------------------------------------------------
# Seeds
# ---------------------------------------------------------------------------

def derive_seed(key: str) -> tuple[int, bytes, str]:
    """Valida a chave ASCII de 6 campos e deriva (seed, digest, ascii).

    Formato: ``namespace|asset|partition|statistic_id|block_weeks|purpose``
    (exatamente 6 campos/5 separadores, logo nenhum ``|`` interno),
    ``purpose`` no enum, ``block_weeks`` decimal sem zero a esquerda e
    ``statistic_id`` com exatamente 4 subcomponentes por ``_``.
    Seed = primeiros 16 bytes do SHA-256, big-endian unsigned.
    """
    code = "invalid_bootstrap_seed"
    if not isinstance(key, str) or not key:
        raise ResearchError(code, "seed key must be a non-empty string")
    try:
        raw = key.encode("ascii")
    except UnicodeEncodeError as exc:
        raise ResearchError(code, "seed key must be ASCII") from exc
    if any(ch.isspace() for ch in key):
        raise ResearchError(code, "seed key must not contain whitespace")
    parts = key.split("|")
    if len(parts) != 6:
        raise ResearchError(
            code, f"seed key must have exactly 6 fields, got {len(parts)}"
        )
    if any(part == "" for part in parts):
        raise ResearchError(code, "seed key fields must be non-empty")
    _namespace, _asset, _partition, statistic_id, block_weeks, purpose = parts
    for _field_name, _field_value in (("namespace", _namespace), ("partition", _partition)):
        if (
            len(_field_value) > 1
            and _field_value.startswith("0")
            and _field_value.isascii()
            and _field_value.isdigit()
        ):
            raise ResearchError(code, f"{_field_name} must not have a leading zero")
    if purpose not in SEED_PURPOSES:
        raise ResearchError(code, f"purpose must be one of {sorted(SEED_PURPOSES)}")
    if not (block_weeks.isascii() and block_weeks.isdigit()):
        raise ResearchError(code, "block_weeks must be a decimal integer")
    if len(block_weeks) > 1 and block_weeks.startswith("0"):
        raise ResearchError(code, "block_weeks must not have a leading zero")
    if len(block_weeks) > 18:
        raise ResearchError(code, "block_weeks must not have more than 18 digits")
    if int(block_weeks) < 1:
        raise ResearchError(code, "block_weeks must be >= 1")
    sub = statistic_id.split("_")
    if len(sub) != 4 or any(part == "" for part in sub):
        raise ResearchError(
            code, "statistic_id must have exactly 4 non-empty '_' subcomponents"
        )
    digest = hashlib.sha256(raw).digest()
    seed = int.from_bytes(digest[:16], "big", signed=False)
    return seed, digest, key


def build_seed_key(namespace, asset, partition, statistic_id, block_weeks, purpose) -> str:
    """Monta e valida a chave de seed (4004|asset|partition|statistic|k|purpose)."""
    key = f"{namespace}|{asset}|{partition}|{statistic_id}|{block_weeks}|{purpose}"
    derive_seed(key)  # valida; levanta ResearchError('invalid_bootstrap_seed')
    return key


def make_generator(key: str) -> np.random.Generator:
    """``Generator(PCG64DXSM(seed))`` derivado da chave (sem reseed depois)."""
    seed, _digest, _ascii = derive_seed(key)
    return np.random.Generator(np.random.PCG64DXSM(seed))


# ---------------------------------------------------------------------------
# Blocos
# ---------------------------------------------------------------------------

def _finite_float(value: object, code: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (Real, np.integer, np.floating)):
        raise ResearchError(code, f"value must be a finite number, got {value!r}")
    out = float(value)
    if not math.isfinite(out):
        raise ResearchError(code, f"value must be finite, got {value!r}")
    return out


@dataclass(frozen=True)
class Block:
    """Um bloco de observacoes (tipicamente k semanas NY consecutivas)."""

    values: tuple[float, ...]
    year: int | None = None
    week_mondays: tuple[date, ...] = ()

    def __post_init__(self) -> None:
        code = "invalid_bootstrap_blocks"
        if isinstance(self.values, (str, bytes)):
            raise ResearchError(code, "block values must be a sequence of numbers")
        try:
            values = tuple(_finite_float(v, code) for v in self.values)
        except TypeError as exc:
            raise ResearchError(code, "block values must be iterable numbers") from exc
        if not values:
            raise ResearchError(code, "block must have at least one observation")
        if self.year is not None and (isinstance(self.year, bool) or not isinstance(self.year, (int, np.integer))):
            raise ResearchError(code, "block year must be int or None")
        if self.year is not None:
            object.__setattr__(self, "year", int(self.year))
        mondays: list[date] = []
        for item in self.week_mondays:
            day = item.date() if isinstance(item, datetime) else item
            if not isinstance(day, date) or day.weekday() != 0:
                raise ResearchError(code, "week_mondays must be Monday dates")
            mondays.append(day)
        object.__setattr__(self, "values", values)
        object.__setattr__(self, "week_mondays", tuple(mondays))

    @property
    def n(self) -> int:
        return len(self.values)

    @property
    def total(self) -> float:
        return math.fsum(self.values)


def _ny_zone() -> ZoneInfo:
    try:
        return ZoneInfo("America/New_York")
    except (ZoneInfoNotFoundError, ValueError) as exc:
        raise ResearchError(
            "tzdata_missing",
            "zoneinfo database for America/New_York unavailable; "
            "install the tzdata package (no pytz fallback)",
        ) from exc


def _coerce_ny_date(value: object) -> date:
    code = "invalid_bootstrap_blocks"
    if isinstance(value, datetime):
        if value.tzinfo is None:
            return value.date()  # data de calendario NY ja declarada pelo chamador
        return value.astimezone(_ny_zone()).date()
    if isinstance(value, date):
        return value
    if isinstance(value, str) and value.strip() == value and value:
        try:
            return date.fromisoformat(value)
        except ValueError:
            try:
                parsed = datetime.fromisoformat(value)
            except ValueError as exc:
                raise ResearchError(code, f"invalid ISO date {value!r}") from exc
            if parsed.tzinfo is not None:
                return parsed.astimezone(_ny_zone()).date()
            return parsed.date()
    raise ResearchError(code, f"observation date must be date/datetime/ISO str, got {value!r}")


def _coerce_observation(obs: object) -> tuple[date, float]:
    code = "invalid_bootstrap_blocks"
    date_value: object = None
    raw_value: object = None
    if isinstance(obs, Mapping):
        for name in ("ny_date", "date", "day", "datetime"):
            if name in obs:
                date_value = obs[name]
                break
        for name in ("value", "observation", "obs", "r", "gross_r"):
            if name in obs:
                raw_value = obs[name]
                break
        if date_value is None or raw_value is None:
            raise ResearchError(code, "observation mapping needs a date and a value")
    elif isinstance(obs, (tuple, list)) and len(obs) == 2:
        date_value, raw_value = obs
    else:
        for name in ("ny_date", "date", "day"):
            if hasattr(obs, name):
                date_value = getattr(obs, name)
                break
        for name in ("value", "observation", "obs", "r", "gross_r"):
            if hasattr(obs, name):
                raw_value = getattr(obs, name)
                break
        if date_value is None or raw_value is None:
            raise ResearchError(
                code, "observation must be (date, value), mapping, or dated object"
            )
    return _coerce_ny_date(date_value), _finite_float(raw_value, code)


def form_blocks(observations, block_weeks: int = 4) -> dict[int, list[Block]]:
    """Agrupa observacoes em blocos de k semanas-calendario NY por ano.

    Cada observacao e ``(ny_date, value)`` (date/datetime/ISO; datetime
    ciente e convertido para America/New_York via zoneinfo). A semana e a
    segunda-feira NY da data. Dentro de cada ano, as segundas distintas em
    ordem cronologica sao cortadas em grupos de ``block_weeks``; o residual
    curto final e mantido (sem circularidade, padding ou descarte) e blocos
    nunca cruzam anos -- o agrupamento reinicia a cada ano.
    """
    code = "invalid_bootstrap_blocks"
    if isinstance(block_weeks, bool) or not isinstance(block_weeks, (int, np.integer)):
        raise ResearchError(code, "block_weeks must be int >= 1")
    k = int(block_weeks)
    if k < 1:
        raise ResearchError(code, "block_weeks must be int >= 1")
    coerced: list[tuple[date, int, float]] = []
    for index, obs in enumerate(observations):
        day, value = _coerce_observation(obs)
        coerced.append((day, index, value))
    coerced.sort(key=lambda item: (item[0], item[1]))

    by_year: dict[int, list[tuple[date, float]]] = {}
    for day, _index, value in coerced:
        by_year.setdefault(day.year, []).append((day, value))

    result: dict[int, list[Block]] = {}
    for year in sorted(by_year):
        items = by_year[year]
        week_values: dict[date, list[float]] = {}
        mondays: list[date] = []
        for day, value in items:
            monday = day - timedelta(days=day.weekday())
            if monday not in week_values:
                week_values[monday] = []
                mondays.append(monday)
            week_values[monday].append(value)
        blocks: list[Block] = []
        for start in range(0, len(mondays), k):
            chunk = tuple(mondays[start:start + k])
            values = [v for monday in chunk for v in week_values[monday]]
            blocks.append(Block(values=tuple(values), year=year, week_mondays=chunk))
        result[year] = blocks
    return result


# ---------------------------------------------------------------------------
# Normalizacao de entradas (blocos / draws / chaves de seed)
# ---------------------------------------------------------------------------

def _coerce_year(value: object, code: str) -> int:
    if isinstance(value, bool):
        raise ResearchError(code, "year keys must be ints")
    if isinstance(value, (int, np.integer)):
        return int(value)
    if isinstance(value, str) and value.isascii():
        digits = value[1:] if value.startswith("-") else value
        if digits.isdigit():
            if len(digits) > 18:
                raise ResearchError(code, "year must not have more than 18 digits")
            return int(value)
    raise ResearchError(code, f"year key must be int, got {value!r}")


def _block_values(block: object, year: int) -> tuple[float, ...]:
    code = "invalid_bootstrap_blocks"
    if isinstance(block, Block):
        if block.year is not None and block.year != year:
            raise ResearchError(code, "block.year disagrees with blocks_by_year key")
        return block.values
    if isinstance(block, (Real, np.integer, np.floating)) and not isinstance(block, bool):
        return (_finite_float(block, code),)
    if isinstance(block, np.ndarray):
        if block.ndim != 1:
            raise ResearchError(code, "ndarray blocks must be 1-D")
        return tuple(_finite_float(v, code) for v in block.tolist())
    if isinstance(block, Sequence) and not isinstance(block, (str, bytes)):
        return tuple(_finite_float(v, code) for v in block)
    raise ResearchError(code, f"unsupported block {block!r}")


def _normalize_blocks(blocks_by_year) -> dict[int, list[tuple[float, ...]]]:
    code = "invalid_bootstrap_blocks"
    if not isinstance(blocks_by_year, Mapping) or not blocks_by_year:
        raise ResearchError(code, "blocks_by_year must be a non-empty mapping year -> blocks")
    out: dict[int, list[tuple[float, ...]]] = {}
    for raw_year, raw_blocks in blocks_by_year.items():
        year = _coerce_year(raw_year, code)
        if year in out:
            raise ResearchError(code, f"duplicated year {year}")
        if isinstance(raw_blocks, Block):
            raw_list = [raw_blocks]
        elif isinstance(raw_blocks, np.ndarray):
            if raw_blocks.ndim != 2:
                raise ResearchError(code, "ndarray blocks_by_year values must be 2-D")
            raw_list = list(raw_blocks)
        elif isinstance(raw_blocks, Sequence) and not isinstance(raw_blocks, (str, bytes)):
            raw_list = list(raw_blocks)
        else:
            raise ResearchError(code, "blocks_by_year values must be sequences of blocks")
        normalized = [_block_values(b, year) for b in raw_list]
        if any(not values for values in normalized):
            raise ResearchError(code, "block must have at least one observation")
        out[year] = normalized
    return {year: out[year] for year in sorted(out)}


def _validate_reps(reps: object) -> int:
    if isinstance(reps, bool) or not isinstance(reps, (int, np.integer)) or int(reps) < 1:
        raise ResearchError("invalid_bootstrap_replicates", "reps must be int >= 1")
    return int(reps)


def _normalize_draws(draws_override, years, reps, counts) -> dict[int, np.ndarray]:
    code = "invalid_bootstrap_draws"
    if isinstance(draws_override, Mapping):
        mapping = {_coerce_year(y, code): raw for y, raw in draws_override.items()}
    elif len(years) == 1 and isinstance(draws_override, (np.ndarray, list, tuple)):
        mapping = {years[0]: draws_override}
    else:
        raise ResearchError(
            code, "draws_override must be a mapping year -> draws (or one array for one year)"
        )
    if set(mapping) != set(years):
        raise ResearchError(code, "draws_override years must match blocks_by_year years")
    out: dict[int, np.ndarray] = {}
    for year in years:
        arr = np.asarray(mapping[year])
        expected = (reps, counts[year])
        if arr.shape != expected:
            raise ResearchError(code, f"draws for {year} must have shape {expected}, got {arr.shape}")
        if arr.dtype == bool or arr.dtype == object:
            raise ResearchError(code, "draws must be integers")
        if np.issubdtype(arr.dtype, np.integer):
            draws = arr.astype(np.int64)
        elif np.issubdtype(arr.dtype, np.floating):
            if not np.all(np.isfinite(arr)) or not np.all(arr == np.round(arr)):
                raise ResearchError(code, "draws must be integers")
            draws = arr.astype(np.int64)
        else:
            raise ResearchError(code, "draws must be integers")
        if draws.size and (int(draws.min()) < 0 or int(draws.max()) >= counts[year]):
            raise ResearchError(code, f"draws for {year} out of range [0,{counts[year]})")
        out[year] = draws
    return out


def _normalize_seed_keys(seed_keys, years) -> dict[int, str]:
    code = "invalid_bootstrap_seed"
    if isinstance(seed_keys, str):
        if len(years) != 1:
            raise ResearchError(code, "multi-year replicates need a seed key per year")
        return {years[0]: seed_keys}
    if isinstance(seed_keys, Mapping):
        out = {_coerce_year(y, code): k for y, k in seed_keys.items()}
        if set(out) != set(years):
            raise ResearchError(code, "seed_keys years must match blocks_by_year years")
        return out
    if isinstance(seed_keys, (list, tuple)) and len(seed_keys) == len(years):
        return dict(zip(years, seed_keys, strict=True))
    raise ResearchError(code, "seed_keys must be a per-year mapping (or one key for one year)")


def _validate_seed_keys_upfront(seed_keys, years) -> None:
    keys = _normalize_seed_keys(seed_keys, years)
    for key in keys.values():
        derive_seed(key)


def _summary(blocks_by_year):
    normalized = _normalize_blocks(blocks_by_year)
    years = sorted(normalized)
    counts = {y: len(normalized[y]) for y in years}
    sizes = {y: np.array([len(b) for b in normalized[y]], dtype=float) for y in years}
    n_by_year = {y: int(sizes[y].sum()) for y in years}
    sums = {
        y: np.array([math.fsum(b) for b in normalized[y]], dtype=float) for y in years
    }
    return normalized, years, counts, sizes, n_by_year, sums


def _replicates(blocks_by_year, reps, seed_keys, draws_override, *, method: str) -> np.ndarray:
    reps = _validate_reps(reps)
    normalized, years, counts, sizes, n_by_year, sums = _summary(blocks_by_year)
    for year in years:
        if counts[year] < 1 or n_by_year[year] < 1:
            raise ResearchError(
                "invalid_bootstrap_blocks", f"year {year} has no blocks/observations"
            )
    total_n = sum(n_by_year.values())
    draws_map = None
    if draws_override is not None:
        draws_map = _normalize_draws(draws_override, years, reps, counts)
    else:
        keys = _normalize_seed_keys(seed_keys, years)

    combined = np.zeros(reps, dtype=float)
    for year in years:
        b = counts[year]
        if draws_map is not None:
            draws = draws_map[year]
        else:
            rng = make_generator(keys[year])  # gerador independente por ano
            if method == "pps":
                probs = sizes[year] / sizes[year].sum()
                draws = rng.choice(b, size=(reps, b), p=probs)
            else:
                draws = rng.integers(0, b, size=(reps, b))
        if method == "pps":
            # Sensibilidade: sorteio proporcional ao tamanho do bloco,
            # contribuicao = media do bloco sorteado (inverso de p_b * N_y).
            per_year = (sums[year] / sizes[year])[draws].sum(axis=1) / b
        else:
            per_year = sums[year][draws].sum(axis=1) / n_by_year[year]
        combined += (n_by_year[year] / total_n) * per_year
    return combined


def ht_replicates(blocks_by_year, reps: int = DEFAULT_REPS, seed_keys=None,
                  draws_override=None) -> np.ndarray:
    """Replicas HT uniformes: ``(1/N_y) sum S_y,J`` combinado por (N_y/N).

    ``blocks_by_year``: ``{year: [valores do bloco, ...]}`` (listas de floats,
    arrays 1-D ou ``Block``). ``seed_keys``: chave unica (um ano) ou mapping
    ano -> chave. ``draws_override``: mapping ano -> array ``(reps, B_y)``
    de indices (dispensa seed_keys; util em testes). Sem reseed entre
    replicas: um fluxo continuo por ano.
    """
    return _replicates(blocks_by_year, reps, seed_keys, draws_override, method="ht")


def pps_replicates(blocks_by_year, reps: int = DEFAULT_REPS, seed_keys=None,
                   draws_override=None) -> np.ndarray:
    """Replicas PPS -- SOMENTE sensibilidade descritiva, nunca gate.

    Sorteio com probabilidade proporcional ao tamanho (``n_b/N_y``) e
    contribuicao inversa (media do bloco sorteado), de modo que a
    esperanca sobre os sorteios e a media observada do ano.
    """
    return _replicates(blocks_by_year, reps, seed_keys, draws_override, method="pps")


# ---------------------------------------------------------------------------
# Outcome e flags
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class BootstrapOutcome:
    """Resultado de ``null_test``/``ci95`` com as tres flags de bloqueio."""

    p_calc: float | None = None
    gate_p: float | None = None
    ci: tuple[float, float] | None = None
    flags: Mapping[str, bool] = field(default_factory=dict)
    block_counts: Mapping[int, int] = field(default_factory=dict)
    n_by_year: Mapping[int, int] = field(default_factory=dict)
    reps: int = 0

    def __post_init__(self) -> None:
        flags = {name: bool(self.flags.get(name, False)) for name in _FLAG_NAMES}
        object.__setattr__(self, "flags", MappingProxyType(flags))
        object.__setattr__(
            self, "block_counts",
            MappingProxyType({int(k): int(v) for k, v in self.block_counts.items()}),
        )
        object.__setattr__(
            self, "n_by_year",
            MappingProxyType({int(k): int(v) for k, v in self.n_by_year.items()}),
        )
        if self.ci is not None:
            lo, hi = float(self.ci[0]), float(self.ci[1])
            object.__setattr__(self, "ci", (lo, hi))


def _block_count_flags(counts: dict[int, int]) -> tuple[bool, bool]:
    insufficient = any(b < 2 for b in counts.values())
    small = (not insufficient) and any(2 <= b <= 12 for b in counts.values())
    return insufficient, small


def _all_equal(values: np.ndarray) -> bool:
    return values.size >= 2 and bool(np.all(values == values[0]))


def _blocked(flags: dict[str, bool], counts, n_by_year, reps) -> BootstrapOutcome:
    return BootstrapOutcome(
        p_calc=None, gate_p=1.0, ci=None, flags=flags,
        block_counts=dict(counts), n_by_year=dict(n_by_year), reps=reps,
    )


def null_test(blocks_by_year, seed_keys=None, reps: int = DEFAULT_REPS,
              draws_override=None) -> BootstrapOutcome:
    """Teste do nulo com centering GLOBAL da particao (nunca por ano).

    ``p_calc = (1 + #{|T*| >= |Tobs|})/(reps+1)`` sobre as replicas
    centradas, com ``Tobs`` = media global observada (nao-centrada).
    Bloqueado (p=null, gate_p=1, ci=null) se insufficient/small/degenerado.
    """
    reps = _validate_reps(reps)
    normalized, years, counts, _sizes, n_by_year, _sums = _summary(blocks_by_year)
    if draws_override is None:
        _validate_seed_keys_upfront(seed_keys, years)
    total_n = sum(n_by_year.values())
    total_sum = math.fsum(math.fsum(b) for y in years for b in normalized[y])
    global_mean = total_sum / total_n if total_n else 0.0

    insufficient, small = _block_count_flags(counts)
    degenerate_per_year: dict[int, bool] = {}
    for year in years:
        centered_sums = np.array(
            [math.fsum(v - global_mean for v in block) for block in normalized[year]],
            dtype=float,
        )
        degenerate_per_year[year] = counts[year] >= 2 and _all_equal(centered_sums)
    degenerate = bool(years) and all(degenerate_per_year.values())
    flags = {
        "insufficient_blocks": insufficient,
        "small_block_count": small,
        "degenerate_variance": degenerate,
    }
    if any(flags.values()) or total_n < 1:
        flags["insufficient_blocks"] = flags["insufficient_blocks"] or total_n < 1
        return _blocked(flags, counts, n_by_year, reps)

    centered_blocks = {
        y: [tuple(v - global_mean for v in block) for block in normalized[y]]
        for y in years
    }
    replicates = ht_replicates(centered_blocks, reps=reps, seed_keys=seed_keys,
                               draws_override=draws_override)
    count = int(np.count_nonzero(np.abs(replicates) >= abs(global_mean)))
    p_calc = (1 + count) / (reps + 1)
    return BootstrapOutcome(
        p_calc=p_calc, gate_p=p_calc, ci=None, flags=flags,
        block_counts=dict(counts), n_by_year=dict(n_by_year), reps=reps,
    )


def ci95(blocks_by_year, seed_keys=None, reps: int = DEFAULT_REPS,
         draws_override=None) -> BootstrapOutcome:
    """IC95% HT nao-centrado: quantis lineares 0.025/0.975, sem multiplicidade.

    Sucesso: ``ci=(lo,hi)``, ``p_calc=None``, ``gate_p=None`` (IC nao produz
    p). Bloqueado por insufficient/small/degenerado: ``ci=None``,
    ``p_calc=None``, ``gate_p=1``.
    """
    reps = _validate_reps(reps)
    normalized, years, counts, _sizes, n_by_year, sums = _summary(blocks_by_year)
    if draws_override is None:
        _validate_seed_keys_upfront(seed_keys, years)
    total_n = sum(n_by_year.values())

    insufficient, small = _block_count_flags(counts)
    degenerate_per_year = {
        y: counts[y] >= 2 and _all_equal(sums[y]) for y in years
    }
    degenerate = bool(years) and all(degenerate_per_year.values())
    flags = {
        "insufficient_blocks": insufficient,
        "small_block_count": small,
        "degenerate_variance": degenerate,
    }
    if any(flags.values()) or total_n < 1:
        flags["insufficient_blocks"] = flags["insufficient_blocks"] or total_n < 1
        return _blocked(flags, counts, n_by_year, reps)

    replicates = ht_replicates(normalized, reps=reps, seed_keys=seed_keys,
                               draws_override=draws_override)
    lo, hi = np.quantile(replicates, [0.025, 0.975], method="linear")
    return BootstrapOutcome(
        p_calc=None, gate_p=None, ci=(float(lo), float(hi)), flags=flags,
        block_counts=dict(counts), n_by_year=dict(n_by_year), reps=reps,
    )
