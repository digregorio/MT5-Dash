"""Contrastes primarios (18), Holm global, ``ci_net_2026`` e gate (Task 9).

Somente sintetico/offline: nenhum CSV/export real e lido aqui; os records
e sessoes sao fabricados pelos testes/CLI. Reusa o bootstrap HT de
:mod:`services.orb_research.bootstrap` (``form_blocks``/``null_test``/
``ci95``) e o veredicto de calibracao de
:mod:`services.orb_research.calibration` (``CalibrationStatus``); nenhuma
inferencia nova e inventada neste modulo.

Decisoes congeladas aqui (o plano nomeia o campo, nao o detalhe):

- **Ativo**: simbolo do export (chave de ``ASSET_STEMS``, ex.
  ``USATECHIDXUSD``); ``US100`` e rejeitado. Para a chave de seed o ativo
  e mapeado ao stem (``NAS100-equivalent-export``) como nos goldens da
  Task 7; ativo fora do mapa usa a propria string.
- **Coorte elegivel**: ``OrbSession`` so entra se ``primary_common``
  (seg-sex, PRE+OR15 completos, 09:30-15:59 cheio, Task 3); datas soltas
  (``date``/ISO/datetime) sao aceitas como ja-filtradas pelo chamador.
  ``run_contrasts`` restringe ainda aos anos 2024-2026. Sessao elegivel
  sem posicao em um contrato contribui ``gross=0`` nesse contrato;
  record ausente tambem vale 0 (so o par 1:1 F1/espelhado e conferido:
  espelho presente sem fill F1 valido, ou fill F1 sem espelho quando o
  par inclui o espelho, e falha de integridade).
- **Integridade** (``paired_differences``): qualquer record do ativo na
  coorte com ``status`` ``invalid``/``open``/``unrated``/desconhecido,
  ``exit_reason="end"``, ``filled`` sem ``gross_r`` finito (unrated) ou
  sem ``exit_reason``, duplicado (contrato, data), ou record do par sem
  data valida => ``ResearchError('integrity_failure')`` e o contraste
  inteiro e invalido -- nunca zero silencioso. Records de outro ativo ou
  fora da coorte elegivel sao ignorados pelo contraste daquele ativo.
- **Seeds**: ``4004|asset_stem|{ano}|{statistic_id}|4|<purpose>``, uma
  chave por ano (geradores independentes por ano, como no bootstrap);
  ``statistic_id`` de contraste e ``f"{left}-{right}_gross_sl-first_ht"``
  e o de net e ``f"{contract}_net2026_r_ht"`` (4 subcomponentes por
  ``_``, templates da Task 8).
- **Nao calibrado**: nenhuma replica e rodada -- ``p_calc=None``,
  ``gate_p=1`` (apos o Holm), IC de gate ``None``, efeitos brutos
  publicados com ``status="uncalibrated_bootstrap"`` e nenhum candidato
  promovido. Nada e afrouxado. Calibrado mas bloqueado pelo bootstrap
  (``B<2``, ``2<=B<=12`` ou degenerado) => ``status="not_evaluable"``,
  ``p_calc=None``, ``gate_p=1`` na familia Holm.
- **Custos**: debito em R de um ``DocumentedCostScenario`` unit ``R`` =
  ``spread_rt_r + 2*slippage_side_r + commission_rt_r + financing_r``
  (slippage e por lado; os demais sao round-trip, nomes do contrato).
  Unit ``percent_range``: o mesmo total como fracao da amplitude do
  range, convertido por ``range_width / initial_risk_distance`` do
  record (ausente/invalido => ``integrity_failure``). O stress 2x dobra
  o debito total. Sem cenario documentado aplicavel (ativo/contrato/
  periodo) => ``net`` indefinido: ``ci_net_2026=None`` com motivo e gate
  economico falso; a grade hipotetica nunca alimenta Holm/`ci_net_2026`.
- **`ci_net_2026`**: observacoes por sessao elegivel de 2026 (net do
  candidato se fechado na sessao, senao 0), blocos HT de 4 semanas NY,
  purpose ``ci_net_2026``. So e publicado (``ci`` nao-nulo) com cenario
  documentado, calibracao dual aprovada e bootstrap nao bloqueado
  (``B_2026>=13`` incluso); o gate exige ainda limite inferior > 0. Com
  ``ci`` publicado mas limite <= 0 o campo fica visivel e o criterio do
  gate e falso.
- **`candidate_gate`**: exige cumulativamente aprovacoes explicitas de
  causalidade/cobertura/execucao (flags ``*_approved``), presenca
  explicita de ``calendar_unverified`` (flag do chamador ``True`` ou
  toda sessao ``OrbSession`` com o atributo ``True`` -- item M4: a flag
  e publicada, nao bloqueia sozinha, mas sua ausencia bloqueia),
  calibracao aprovada, net base documentado com cobertura de periodo
  para todos os trades da coorte, E[R] liquido > 0 no base e no stress
  2x, >=100 trades fechados em 2024-2026 no candidato isolado, >=30 em
  2026, trades em >=30 semanas distintas (segundas NY), ``ci_net_2026``
  conforme acima, mapeamento primario (PRE: 1 contraste; OR15: ambos,
  cada um ``status="calibrated"`` com ``p_calc`` nao-nulo, efeito > 0
  e ``gate_p`` de Holm < 0,05) e E[R] liquido por sessao
  > 0 em >=2 das janelas 2024/2025/2026. Qualquer item falso =>
  ``promoted=False`` com um motivo nomeado por criterio falso.
"""
from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from numbers import Integral, Real
from types import MappingProxyType
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import numpy as np

from services.orb_research.bootstrap import (
    DEFAULT_REPS,
    build_seed_key,
    ci95 as _bootstrap_ci95,
    form_blocks,
    null_test as _bootstrap_null_test,
    pps_replicates,
)
from services.orb_research.contracts import ASSET_STEMS
from services.orb_research.events import OrbSession
from services.orb_research.execution import CONTRACT_IDS
from services.research.contracts import ResearchError

__all__ = [
    "CONTRAST_STATUSES",
    "KNOWN_CONTRACT_IDS",
    "MIRROR_CONTRACT_ID",
    "PRIMARY_CONTRASTS",
    "CandidateGateResult",
    "CiNet2026Result",
    "ContrastResult",
    "candidate_gate",
    "ci_net_2026",
    "contrast_sensitivities",
    "holm_adjust",
    "paired_differences",
    "run_contrasts",
]

MIRROR_CONTRACT_ID = "MIRROR-F1-OR15"
KNOWN_CONTRACT_IDS = CONTRACT_IDS + (MIRROR_CONTRACT_ID,)
PRIMARY_CONTRASTS: tuple[tuple[str, str], ...] = (
    ("F1-PRE", "F0-PRE"),
    ("F1-OR15", "F0-OR15"),
    ("F1-OR15", MIRROR_CONTRACT_ID),
)
CONTRAST_STATUSES = ("calibrated", "uncalibrated_bootstrap", "not_evaluable")
_DEFAULT_YEARS = (2024, 2025, 2026)
_KNOWN_STATUSES = frozenset(
    {
        "filled",
        "cancelled",
        "no_signal",
        "expired",
        "ambiguous_first_break",
        "invalidated_opposite",
        "rejected_gap",
        "invalid",
        "open",
        "unrated",
    }
)
_FLAG_NAMES = ("insufficient_blocks", "small_block_count", "degenerate_variance")
_CODE = "invalid_orb_evaluation"
_INTEGRITY = "integrity_failure"


# ---------------------------------------------------------------------------
# Validacao / coercoes
# ---------------------------------------------------------------------------

def _validate_asset(asset: object) -> str:
    if not isinstance(asset, str) or not asset:
        raise ResearchError(_CODE, f"asset must be a non-empty string, got {asset!r}")
    if asset == "US100":
        raise ResearchError(_CODE, "US100 is forbidden; use the six ASSET_STEMS symbols")
    return asset


def _validate_contract(contract_id: object, *, allowed=KNOWN_CONTRACT_IDS) -> str:
    if contract_id not in allowed:
        raise ResearchError(
            _CODE, f"unknown contract_id {contract_id!r}; expected one of {tuple(allowed)}"
        )
    return str(contract_id)


def _validate_reps(reps: object) -> int:
    if isinstance(reps, bool) or not isinstance(reps, Integral) or int(reps) < 1:
        raise ResearchError("invalid_bootstrap_replicates", "reps must be int >= 1")
    return int(reps)


def _validate_years(years: object) -> tuple[int, ...]:
    if isinstance(years, (str, bytes)) or not isinstance(years, (tuple, list)) or not years:
        raise ResearchError(_CODE, "years must be a non-empty tuple/list of ints")
    out: list[int] = []
    for year in years:
        if isinstance(year, bool) or not isinstance(year, Integral):
            raise ResearchError(_CODE, f"year must be int, got {year!r}")
        out.append(int(year))
    if len(set(out)) != len(out):
        raise ResearchError(_CODE, "years must not contain duplicates")
    return tuple(out)


def _ny_zone() -> ZoneInfo:
    try:
        return ZoneInfo("America/New_York")
    except (ZoneInfoNotFoundError, ValueError) as exc:
        raise ResearchError(
            "tzdata_missing",
            "zoneinfo database for America/New_York unavailable; "
            "install the tzdata package (no pytz fallback)",
        ) from exc


def _coerce_day(value: object) -> date | None:
    if isinstance(value, datetime):
        if value.tzinfo is not None:
            return value.astimezone(_ny_zone()).date()
        return value.date()
    if isinstance(value, date):
        return value
    if isinstance(value, str) and value.strip() == value and value:
        try:
            return date.fromisoformat(value)
        except ValueError:
            return None
    return None


def _is_finite_number(value: object) -> bool:
    return (
        isinstance(value, Real)
        and not isinstance(value, bool)
        and math.isfinite(float(value))
    )


def _is_calibrated(calibration_status: object) -> bool:
    if calibration_status is None:
        return False
    if isinstance(calibration_status, bool):
        return calibration_status
    if isinstance(calibration_status, str):
        return calibration_status == "calibrated"
    calibrated = getattr(calibration_status, "calibrated", None)
    if isinstance(calibrated, bool):
        return calibrated
    status = getattr(calibration_status, "status", None)
    if isinstance(status, str):
        return status == "calibrated"
    raise ResearchError(
        _CODE,
        "calibration_status must be a CalibrationStatus/Report, bool, 'calibrated' "
        "or 'uncalibrated_bootstrap'",
    )


def _materialize_records(records) -> list:
    if records is None or isinstance(records, (str, bytes, Mapping)):
        raise ResearchError(_CODE, "records must be an iterable of OrbExecutionRecord")
    return list(records)


def _sessions_for_asset(sessions, asset: str):
    """Extrai as sessoes do ativo (mapping asset->sessoes ou iteravel comum)."""
    if isinstance(sessions, Mapping):
        if asset not in sessions:
            raise ResearchError(_CODE, f"sessions mapping has no asset {asset!r}")
        return list(sessions[asset])
    if sessions is None or isinstance(sessions, (str, bytes)):
        raise ResearchError(_CODE, "sessions must be an iterable of sessions/dates")
    return list(sessions)


def _eligible_sessions(sessions, asset: str, years: tuple[int, ...] | None) -> dict[date, object]:
    """Mapa data -> sessao elegivel (OrbSession primary_common ou data solta)."""
    items = _sessions_for_asset(sessions, asset)
    out: dict[date, object] = {}
    for item in items:
        if isinstance(item, OrbSession) or (
            hasattr(item, "ny_date") and hasattr(item, "primary_common")
        ):
            day = _coerce_day(getattr(item, "ny_date"))
            if day is None:
                raise ResearchError(_CODE, f"session with invalid ny_date: {item!r}")
            eligible = bool(item.primary_common)
        else:
            day = _coerce_day(item)
            if day is None:
                raise ResearchError(
                    _CODE, f"session must be OrbSession/date/ISO str, got {item!r}"
                )
            eligible = True
        if years is not None and day.year not in years:
            continue
        if not eligible:
            continue
        if day in out:
            raise ResearchError(_CODE, f"duplicated eligible session date {day.isoformat()}")
        out[day] = item
    return {day: out[day] for day in sorted(out)}


def _seed_asset(asset: str) -> str:
    return ASSET_STEMS.get(asset, asset)


def _seed_keys(asset, statistic_id, purpose, seed_namespace, block_weeks, years):
    return {
        year: build_seed_key(
            seed_namespace, _seed_asset(asset), str(year), statistic_id, block_weeks, purpose
        )
        for year in years
    }


def _count_flags(blocks_by_year) -> dict[str, bool]:
    counts = [len(blocks) for blocks in blocks_by_year.values()]
    insufficient = (not counts) or any(b < 2 for b in counts)
    small = (not insufficient) and any(2 <= b <= 12 for b in counts)
    return {
        "insufficient_blocks": insufficient,
        "small_block_count": small,
        "degenerate_variance": False,
    }


def _descriptive_block_flags(blocks_by_year, *, scheme: str) -> dict[str, bool]:
    """Flags na unidade reamostrada: somas HT ou medias de bloco PPS."""
    flags = _count_flags(blocks_by_year)
    degenerate_by_year = {}
    for year, blocks in blocks_by_year.items():
        sums = [math.fsum(block.values) for block in blocks]
        values = (
            sums
            if scheme == "ht"
            else [total / len(block.values) for total, block in zip(sums, blocks, strict=True)]
        )
        degenerate_by_year[year] = len(values) >= 2 and all(v == values[0] for v in values)
    flags["degenerate_variance"] = bool(degenerate_by_year) and all(
        degenerate_by_year.values()
    )
    return flags


def _freeze_flags(flags) -> Mapping[str, bool]:
    return MappingProxyType({name: bool(dict(flags).get(name, False)) for name in _FLAG_NAMES})


def _freeze_block_counts(counts) -> Mapping[int, int]:
    return MappingProxyType({int(k): int(v) for k, v in dict(counts).items()})


# ---------------------------------------------------------------------------
# Holm global
# ---------------------------------------------------------------------------

def holm_adjust(p_values) -> list[float]:
    """Ajuste de Holm global (step-down) alinhado a ordem de entrada.

    ``None`` entra na familia como ``1.0`` (hipotese nao-avaliavel:
    ``p_calc=None`` => ``gate_p=1``). Valores devem ser reais finitos em
    ``[0, 1]``. O procedimento e equivariante a permutacao: permutar a
    entrada permuta a saida junto, e empates recebem o mesmo valor
    ajustado (maximo cumulativo).
    """
    if p_values is None or isinstance(p_values, (str, bytes, Mapping)):
        raise ResearchError(_CODE, "p_values must be a sequence of floats/None")
    values: list[float] = []
    for value in p_values:
        if value is None:
            values.append(1.0)
            continue
        if not _is_finite_number(value) or not 0.0 <= float(value) <= 1.0:
            raise ResearchError(
                "invalid_orb_p_value", f"p-value must be finite in [0, 1] or None, got {value!r}"
            )
        values.append(float(value))
    m = len(values)
    if m == 0:
        return []
    order = sorted(range(m), key=lambda i: values[i])
    adjusted = [0.0] * m
    running = 0.0
    for rank, index in enumerate(order):
        running = max(running, (m - rank) * values[index])
        adjusted[index] = min(1.0, running)
    return adjusted


# ---------------------------------------------------------------------------
# Resultados
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class ContrastResult:
    """Um contraste primario pareado (gross R/sessao, ``sl_first``)."""

    asset: str
    left: str
    right: str
    effect: float | None = None
    n_sessions: int = 0
    p_calc: float | None = None
    gate_p: float = 1.0
    ci95: tuple[float, float] | None = None
    status: str = "not_evaluable"
    flags: Mapping[str, bool] = field(default_factory=dict)
    block_counts: Mapping[int, int] = field(default_factory=dict)
    reps: int = 0

    def __post_init__(self) -> None:
        _validate_asset(self.asset)
        _validate_contract(self.left)
        _validate_contract(self.right)
        if self.left == self.right:
            raise ResearchError(_CODE, "left and right contracts must differ")
        if self.status not in CONTRAST_STATUSES:
            raise ResearchError(_CODE, f"invalid contrast status {self.status!r}")
        object.__setattr__(self, "effect", None if self.effect is None else float(self.effect))
        if self.effect is not None and not _is_finite_number(self.effect):
            raise ResearchError(_CODE, "effect must be finite or None")
        if isinstance(self.n_sessions, bool) or not isinstance(self.n_sessions, Integral) \
                or int(self.n_sessions) < 0:
            raise ResearchError(_CODE, "n_sessions must be int >= 0")
        object.__setattr__(self, "n_sessions", int(self.n_sessions))
        if self.p_calc is not None:
            if not _is_finite_number(self.p_calc) or not 0.0 <= float(self.p_calc) <= 1.0:
                raise ResearchError(_CODE, "p_calc must be finite in [0, 1] or None")
            object.__setattr__(self, "p_calc", float(self.p_calc))
        if not _is_finite_number(self.gate_p) or not 0.0 <= float(self.gate_p) <= 1.0:
            raise ResearchError(_CODE, "gate_p must be finite in [0, 1]")
        object.__setattr__(self, "gate_p", float(self.gate_p))
        if self.ci95 is not None:
            lo, hi = float(self.ci95[0]), float(self.ci95[1])
            if not (math.isfinite(lo) and math.isfinite(hi)) or lo > hi:
                raise ResearchError(_CODE, "ci95 must be a finite (lo, hi) with lo <= hi")
            object.__setattr__(self, "ci95", (lo, hi))
        if self.status == "calibrated" and (self.p_calc is None or self.ci95 is None):
            raise ResearchError(_CODE, "calibrated contrast requires p_calc and ci95")
        if self.status != "calibrated" and (self.p_calc is not None or self.ci95 is not None):
            raise ResearchError(
                _CODE, "uncalibrated/not_evaluable contrast must have p_calc and ci95 null"
            )
        if self.status == "uncalibrated_bootstrap" and float(self.gate_p) != 1.0:
            raise ResearchError(
                _CODE,
                "uncalibrated_bootstrap contrast requires gate_p=1.0 with p_calc/ci95 "
                "null; a fabricated gate_p (e.g. 0.001) is not a calibrated result "
                "and must not promote",
            )
        object.__setattr__(self, "flags", _freeze_flags(self.flags))
        object.__setattr__(self, "block_counts", _freeze_block_counts(self.block_counts))

    @property
    def statistic_id(self) -> str:
        return f"{self.left}-{self.right}_gross_sl-first_ht"

    @property
    def evaluable(self) -> bool:
        return self.status == "calibrated" and self.p_calc is not None

    @property
    def favorable(self) -> bool:
        """Efeito bruto positivo e ``gate_p`` de Holm < 0,05."""
        return (
            self.effect is not None
            and self.effect > 0
            and _is_finite_number(self.gate_p)
            and float(self.gate_p) < 0.05
        )


@dataclass(frozen=True)
class CiNet2026Result:
    """IC95% liquido por sessao de 2026 de um candidato (purpose ``ci_net_2026``)."""

    asset: str
    contract_id: str
    ci: tuple[float, float] | None = None
    flags: Mapping[str, bool] = field(default_factory=dict)
    block_counts: Mapping[int, int] = field(default_factory=dict)
    b_2026: int | None = None
    n_sessions: int = 0
    reasons: tuple[str, ...] = ()
    status: str = "null"

    def __post_init__(self) -> None:
        _validate_asset(self.asset)
        _validate_contract(self.contract_id, allowed=CONTRACT_IDS)
        if self.status not in ("available", "null"):
            raise ResearchError(_CODE, f"invalid ci_net_2026 status {self.status!r}")
        if self.ci is not None:
            lo, hi = float(self.ci[0]), float(self.ci[1])
            if not (math.isfinite(lo) and math.isfinite(hi)) or lo > hi:
                raise ResearchError(_CODE, "ci must be a finite (lo, hi) with lo <= hi")
            object.__setattr__(self, "ci", (lo, hi))
        if self.status == "available" and self.ci is None:
            raise ResearchError(_CODE, "available ci_net_2026 requires a ci")
        if self.status == "null" and self.ci is not None:
            raise ResearchError(_CODE, "null ci_net_2026 must have ci=None")
        object.__setattr__(self, "flags", _freeze_flags(self.flags))
        object.__setattr__(self, "block_counts", _freeze_block_counts(self.block_counts))
        object.__setattr__(self, "reasons", tuple(str(r) for r in self.reasons))

    @property
    def statistic_id(self) -> str:
        return f"{self.contract_id}_net2026_r_ht"

    @property
    def lower_positive(self) -> bool:
        return self.ci is not None and self.ci[0] > 0


@dataclass(frozen=True)
class CandidateGateResult:
    """Veredicto cumulativo do gate de candidato (``promoted`` so com tudo)."""

    asset: str
    contract_id: str
    promoted: bool = False
    criteria: Mapping[str, bool] = field(default_factory=dict)
    reasons: tuple[str, ...] = ()
    closed_trades_out_dev: int = 0
    closed_trades_2026: int = 0
    distinct_weeks: int = 0
    net_base_mean: float | None = None
    net_stress_mean: float | None = None
    windows_positive: int = 0
    net_per_session_by_year: Mapping[int, float | None] = field(default_factory=dict)
    ci_net_2026: tuple[float, float] | None = None
    ci_net_2026_flags: Mapping[str, bool] = field(default_factory=dict)
    b_2026: int | None = None
    status: str = "uncalibrated_bootstrap"

    def __post_init__(self) -> None:
        _validate_asset(self.asset)
        _validate_contract(self.contract_id)
        criteria = {str(k): bool(v) for k, v in dict(self.criteria).items()}
        if not criteria:
            # Sem criterios declarados, promoted=False e o unico estado valido.
            if bool(self.promoted):
                raise ResearchError(
                    _CODE,
                    "promoted=True requires a non-empty criteria mapping; "
                    "promoted must equal the conjunction of all criteria",
                )
        elif bool(self.promoted) != all(criteria.values()):
            raise ResearchError(
                _CODE, "promoted must equal the conjunction of all criteria"
            )
        object.__setattr__(self, "criteria", MappingProxyType(criteria))
        object.__setattr__(self, "reasons", tuple(str(r) for r in self.reasons))
        object.__setattr__(
            self,
            "net_per_session_by_year",
            MappingProxyType(
                {
                    int(k): (None if v is None else float(v))
                    for k, v in dict(self.net_per_session_by_year).items()
                }
            ),
        )
        object.__setattr__(self, "ci_net_2026_flags", _freeze_flags(self.ci_net_2026_flags))
        if self.ci_net_2026 is not None:
            lo, hi = float(self.ci_net_2026[0]), float(self.ci_net_2026[1])
            object.__setattr__(self, "ci_net_2026", (lo, hi))


# ---------------------------------------------------------------------------
# Diferencas pareadas
# ---------------------------------------------------------------------------

def _integrity_reason(record) -> str | None:
    status = getattr(record, "status", None)
    if status not in _KNOWN_STATUSES:
        return f"unknown status {status!r}"
    if status == "invalid":
        return "invalid record"
    if status == "open":
        return "open record"
    if status == "unrated":
        return "unrated record"
    if getattr(record, "exit_reason", None) == "end":
        return "end/censored record"
    if status == "filled":
        if getattr(record, "exit_reason", None) is None:
            return "filled record without exit_reason (unrated)"
        if not _is_finite_number(getattr(record, "gross_r", None)):
            return "filled record without finite gross_r (unrated)"
    return None


def _session_value(record) -> float:
    if record is None or getattr(record, "status", None) != "filled":
        return 0.0
    return float(record.gross_r)


def paired_differences(records, sessions, asset, left, right, *, years=None) -> list[tuple[date, float]]:
    """Diferenca pareada ``left - right`` de gross R por sessao elegivel.

    Retorna ``[(ny_date, d), ...]`` em ordem cronologica. Sessao elegivel
    sem posicao (ou sem record) em um contrato contribui 0 nesse contrato;
    F0 e F1 sao pareados na mesma oportunidade (mesma data NY). O
    espelhado contribui 0 junto com o F1 sem fill valido (record ausente
    e o esperado); espelho presente sem fill F1, ou fill F1 sem espelho
    quando o par inclui o espelho, e falha de integridade. Qualquer
    record do ativo na coorte ``end``/``open``/``unrated``/``invalid``
    (ver docstring do modulo) levanta ``ResearchError('integrity_failure')``
    e invalida o contraste inteiro. ``sessions`` pode ser um iteravel de
    ``OrbSession``/datas ou um mapping ``asset -> sessoes``.
    """
    asset = _validate_asset(asset)
    left = _validate_contract(left)
    right = _validate_contract(right)
    if left == right:
        raise ResearchError(_CODE, "left and right contracts must differ")
    year_filter = None if years is None else _validate_years(years)
    cohort = _eligible_sessions(sessions, asset, year_filter)
    record_list = _materialize_records(records)

    by_key: dict[tuple[str, date], object] = {}
    for record in record_list:
        if getattr(record, "asset_id", None) != asset:
            continue
        contract_id = getattr(record, "contract_id", None)
        day = _coerce_day(getattr(record, "ny_date", None))
        if day is None:
            if contract_id in (left, right):
                raise ResearchError(
                    _INTEGRITY,
                    f"record {contract_id!r} for asset {asset!r} has no valid ny_date",
                )
            continue
        if day not in cohort:
            continue
        reason = _integrity_reason(record)
        if reason is not None:
            raise ResearchError(
                _INTEGRITY,
                f"{reason} for asset {asset!r} contract {contract_id!r} "
                f"on {day.isoformat()} invalidates the contrast",
            )
        key = (str(contract_id), day)
        if key in by_key:
            raise ResearchError(
                _INTEGRITY,
                f"duplicated record for asset {asset!r} contract {contract_id!r} "
                f"on {day.isoformat()} (one opportunity per session/contract)",
            )
        by_key[key] = record

    involves_mirror = MIRROR_CONTRACT_ID in (left, right)
    diffs: list[tuple[date, float]] = []
    for day in cohort:
        if involves_mirror:
            f1_record = by_key.get(("F1-OR15", day))
            mirror_record = by_key.get((MIRROR_CONTRACT_ID, day))
            f1_filled = f1_record is not None and getattr(f1_record, "status", None) == "filled"
            if mirror_record is not None and not f1_filled:
                raise ResearchError(
                    _INTEGRITY,
                    f"mirror record without valid F1-OR15 fill on {day.isoformat()} (pair 1:1)",
                )
            if (
                f1_filled
                and mirror_record is not None
                and getattr(mirror_record, "status", None) != "filled"
            ):
                raise ResearchError(
                    _INTEGRITY,
                    f"mirror record present but not filled with F1-OR15 fill "
                    f"on {day.isoformat()} (pair 1:1)",
                )
            if f1_filled and mirror_record is None and "F1-OR15" in (left, right):
                raise ResearchError(
                    _INTEGRITY,
                    f"F1-OR15 filled without mirror record on {day.isoformat()} (pair 1:1)",
                )
        value = _session_value(by_key.get((left, day))) - _session_value(by_key.get((right, day)))
        diffs.append((day, float(value)))
    return diffs


# ---------------------------------------------------------------------------
# 18 contrastes primarios + Holm global
# ---------------------------------------------------------------------------

def run_contrasts(
    records,
    sessions,
    calibration_status,
    *,
    assets=None,
    reps: int = DEFAULT_REPS,
    seed_namespace=4004,
    block_weeks: int = 4,
    years=_DEFAULT_YEARS,
) -> tuple[ContrastResult, ...]:
    """Roda os contrastes primarios (3 por ativo; 18 com os seis ativos).

    ``sessions``: mapping ``asset -> sessoes/datas`` ou um iteravel comum
    (mesma coorte para todos os ativos). ``assets`` padrao: os seis
    simbolos de ``ASSET_STEMS`` na ordem do registry. Cada contraste tem
    sua propria reamostragem pareada (bootstrap HT de ``paired_differences``
    restrito a ``years``); os ``p_calc`` sao ajustados conjuntamente por
    Holm global e publicados como ``gate_p``. Hipotese nao-avaliavel
    entra na familia com p=1; nao calibrado publica so o efeito bruto
    (``status="uncalibrated_bootstrap"``, ``p_calc=None``, ``ci95=None``,
    ``gate_p=1``) sem rodar replicas. ``reps`` padrao 10000 e so da CLI;
    testes passam valores pequenos.
    """
    reps = _validate_reps(reps)
    validated_years = _validate_years(years)
    if assets is None:
        asset_list = list(ASSET_STEMS)
    else:
        if isinstance(assets, (str, bytes)) or not isinstance(assets, (tuple, list)) or not assets:
            raise ResearchError(_CODE, "assets must be a non-empty tuple/list of asset symbols")
        asset_list = [_validate_asset(a) for a in assets]
    if len(set(asset_list)) != len(asset_list):
        raise ResearchError(_CODE, "assets must not contain duplicates")
    calibrated = _is_calibrated(calibration_status)
    record_list = _materialize_records(records)
    sessions_by_asset = {a: _sessions_for_asset(sessions, a) for a in asset_list}

    raw: list[dict] = []
    for asset in asset_list:
        for left, right in PRIMARY_CONTRASTS:
            statistic_id = f"{left}-{right}_gross_sl-first_ht"
            diffs = paired_differences(
                record_list, sessions_by_asset[asset], asset, left, right, years=validated_years
            )
            effect = (math.fsum(v for _d, v in diffs) / len(diffs)) if diffs else None
            if not diffs:
                flags = _count_flags({})
                raw.append(
                    dict(
                        asset=asset, left=left, right=right, effect=None,
                        n_sessions=0, p_calc=None, ci95=None,
                        status="calibrated" if False else ("not_evaluable" if calibrated else "uncalibrated_bootstrap"),
                        flags=flags, block_counts={},
                    )
                )
                continue
            blocks = form_blocks(diffs, block_weeks=block_weeks)
            block_counts = {year: len(year_blocks) for year, year_blocks in blocks.items()}
            if not calibrated:
                raw.append(
                    dict(
                        asset=asset, left=left, right=right, effect=effect,
                        n_sessions=len(diffs), p_calc=None, ci95=None,
                        status="uncalibrated_bootstrap", flags=_count_flags(blocks),
                        block_counts=block_counts,
                    )
                )
                continue
            null_keys = _seed_keys(asset, statistic_id, "null_p", seed_namespace, block_weeks, sorted(blocks))
            ci_keys = _seed_keys(asset, statistic_id, "ci", seed_namespace, block_weeks, sorted(blocks))
            null_out = _bootstrap_null_test(blocks, seed_keys=null_keys, reps=reps)
            ci_out = _bootstrap_ci95(blocks, seed_keys=ci_keys, reps=reps)
            flags = {
                name: bool(null_out.flags.get(name, False) or ci_out.flags.get(name, False))
                for name in _FLAG_NAMES
            }
            evaluable = (
                null_out.p_calc is not None
                and ci_out.ci is not None
                and not any(flags.values())
            )
            raw.append(
                dict(
                    asset=asset, left=left, right=right, effect=effect,
                    n_sessions=len(diffs),
                    p_calc=null_out.p_calc if evaluable else None,
                    ci95=ci_out.ci if evaluable else None,
                    status="calibrated" if evaluable else "not_evaluable",
                    flags=flags, block_counts=block_counts,
                )
            )

    p_inputs = [entry["p_calc"] if entry["p_calc"] is not None else 1.0 for entry in raw]
    adjusted = holm_adjust(p_inputs)
    return tuple(
        ContrastResult(
            asset=entry["asset"],
            left=entry["left"],
            right=entry["right"],
            effect=entry["effect"],
            n_sessions=entry["n_sessions"],
            p_calc=entry["p_calc"],
            gate_p=adjusted[index],
            ci95=entry["ci95"],
            status=entry["status"],
            flags=entry["flags"],
            block_counts=entry["block_counts"],
            reps=reps,
        )
        for index, entry in enumerate(raw)
    )


# ---------------------------------------------------------------------------
# Sensibilidades descritivas de contraste (sem Holm/gate)
# ---------------------------------------------------------------------------


def contrast_sensitivities(
    records,
    sessions,
    calibration_status,
    *,
    assets=None,
    reps: int = DEFAULT_REPS,
    seed_namespace=4004,
    years=_DEFAULT_YEARS,
) -> tuple[dict, ...]:
    """ICs descritivos HT/PPS com blocos de 1 e 8 semanas para os 18 contrastes.

    Nao calcula p-valor, Holm ou gate. Sem calibracao, apenas efeito, coorte e
    flags sao publicados e nenhuma replica e executada.
    """
    reps = _validate_reps(reps)
    validated_years = _validate_years(years)
    if assets is None:
        asset_list = list(ASSET_STEMS)
    else:
        if isinstance(assets, (str, bytes)) or not isinstance(assets, (tuple, list)) or not assets:
            raise ResearchError(_CODE, "assets must be a non-empty tuple/list of asset symbols")
        asset_list = [_validate_asset(a) for a in assets]
    if len(set(asset_list)) != len(asset_list):
        raise ResearchError(_CODE, "assets must not contain duplicates")
    calibrated = _is_calibrated(calibration_status)
    record_list = _materialize_records(records)
    sessions_by_asset = {a: _sessions_for_asset(sessions, a) for a in asset_list}

    out: list[dict] = []
    for asset in asset_list:
        for left, right in PRIMARY_CONTRASTS:
            diffs = paired_differences(
                record_list, sessions_by_asset[asset], asset, left, right,
                years=validated_years,
            )
            effect = math.fsum(v for _day, v in diffs) / len(diffs) if diffs else None
            for block_weeks in (1, 8):
                blocks = form_blocks(diffs, block_weeks=block_weeks) if diffs else {}
                block_counts = {year: len(items) for year, items in blocks.items()}
                for scheme in ("ht", "pps"):
                    statistic_id = f"{left}-{right}_gross_sl-first_{scheme}"
                    ci_value = None
                    flags = _descriptive_block_flags(blocks, scheme=scheme)
                    if calibrated and blocks:
                        keys = _seed_keys(
                            asset, statistic_id, "ci", seed_namespace,
                            block_weeks, sorted(blocks),
                        )
                        if scheme == "ht":
                            outcome = _bootstrap_ci95(blocks, seed_keys=keys, reps=reps)
                            flags = dict(outcome.flags)
                            if not any(flags.values()):
                                ci_value = outcome.ci
                        elif not any(flags.values()):
                            replicates = pps_replicates(blocks, seed_keys=keys, reps=reps)
                            if np.all(replicates == replicates[0]):
                                flags["degenerate_variance"] = True
                            else:
                                lo, hi = np.quantile(replicates, [0.025, 0.975], method="linear")
                                ci_value = (float(lo), float(hi))
                    status = "uncalibrated_bootstrap"
                    if calibrated:
                        status = "calibrated" if ci_value is not None else "not_evaluable"
                    out.append(
                        {
                            "asset": asset,
                            "left": left,
                            "right": right,
                            "statistic_id": statistic_id,
                            "effect": effect,
                            "n_sessions": len(diffs),
                            "block_weeks": block_weeks,
                            "scheme": scheme,
                            "ci95": ci_value,
                            "flags": flags,
                            "block_counts": block_counts,
                            "status": status,
                            "reps": reps,
                            "role": "descriptive_sensitivity",
                        }
                    )
    return tuple(out)


# ---------------------------------------------------------------------------
# Custos documentados e ci_net_2026
# ---------------------------------------------------------------------------

def _scenario_applicable(scenario, asset: str, contract_id: str) -> bool:
    if scenario is None:
        return False
    if getattr(scenario, "asset_id", None) != asset:
        return False
    applies_to = getattr(scenario, "applies_to", ()) or ()
    return contract_id in tuple(applies_to)


def _period_covers(scenario, day: date) -> bool:
    start = getattr(scenario, "period_start", None)
    end = getattr(scenario, "period_end", None)
    if not isinstance(start, str) or not isinstance(end, str):
        return False
    return start <= day.isoformat() <= end


def _debit_r(record, scenario) -> float:
    """Debito total de custo em R de um trade fechado (ver docstring do modulo)."""
    components = []
    for name in ("spread_rt_r", "slippage_side_r", "commission_rt_r", "financing_r"):
        value = getattr(scenario, name, None)
        if not _is_finite_number(value) or float(value) < 0:
            raise ResearchError(_CODE, f"cost scenario field {name} must be finite >= 0")
        components.append(float(value))
    total = components[0] + 2.0 * components[1] + components[2] + components[3]
    unit = getattr(scenario, "unit", None)
    if unit == "R":
        return total
    if unit == "percent_range":
        range_width = getattr(record, "range_width", None)
        risk = getattr(record, "initial_risk_distance", None)
        if (
            not _is_finite_number(range_width)
            or not _is_finite_number(risk)
            or float(range_width) < 0
            or float(risk) <= 0
        ):
            raise ResearchError(
                _INTEGRITY,
                "percent_range cost requires finite range_width >= 0 and "
                "initial_risk_distance > 0 on the record",
            )
        return total * float(range_width) / float(risk)
    raise ResearchError(_CODE, f"unsupported documented cost unit {unit!r}")


def _candidate_closed_by_date(records, asset: str, contract_id: str, cohort) -> dict[date, object]:
    """Records fechados do candidato (filled, nao ``end``, gross finito) na coorte."""
    out: dict[date, object] = {}
    for record in records:
        if getattr(record, "asset_id", None) != asset:
            continue
        if getattr(record, "contract_id", None) != contract_id:
            continue
        day = _coerce_day(getattr(record, "ny_date", None))
        if day is None or day not in cohort:
            continue
        reason = _integrity_reason(record)
        if reason is not None:
            raise ResearchError(
                _INTEGRITY,
                f"{reason} for asset {asset!r} contract {contract_id!r} "
                f"on {day.isoformat()} invalidates the candidate cohort",
            )
        if getattr(record, "status", None) != "filled":
            continue
        if getattr(record, "exit_reason", None) is None or getattr(record, "exit_reason", None) == "end":
            continue
        if not _is_finite_number(getattr(record, "gross_r", None)):
            continue
        if day in out:
            raise ResearchError(
                _INTEGRITY,
                f"duplicated closed candidate record on {day.isoformat()} "
                "(one opportunity per session/contract)",
            )
        out[day] = record
    return out


def ci_net_2026(
    records,
    sessions,
    asset,
    contract_id,
    cost_scenario,
    calibration_status,
    *,
    reps: int = DEFAULT_REPS,
    seed_namespace=4004,
    block_weeks: int = 4,
) -> CiNet2026Result:
    """IC95% HT do R liquido por sessao elegivel de 2026 do candidato.

    ``null`` salvo com cenario net documentado aplicavel (base), sem
    degeneracao/insuficiencia (``B_2026>=13`` incluso, via bootstrap) e
    calibracao dual aprovada; sem custo verificado, ``net=null`` com
    motivo e o gate economico e falso, mas a avaliacao conclui
    descritivamente. ``reps`` padrao 10000 e so da CLI.
    """
    asset = _validate_asset(asset)
    contract_id = _validate_contract(contract_id, allowed=CONTRACT_IDS)
    reps = _validate_reps(reps)
    calibrated = _is_calibrated(calibration_status)
    record_list = _materialize_records(records)
    session_list = _sessions_for_asset(sessions, asset)
    cohort = _eligible_sessions(session_list, asset, (2026,))
    applicable = _scenario_applicable(cost_scenario, asset, contract_id)
    closed = _candidate_closed_by_date(record_list, asset, contract_id, cohort)

    observations: list[tuple[date, float]] = []
    for day in cohort:
        record = closed.get(day)
        if record is not None and applicable and _period_covers(cost_scenario, day):
            observations.append((day, float(record.gross_r) - _debit_r(record, cost_scenario)))
        else:
            observations.append((day, 0.0))

    blocks = form_blocks(observations, block_weeks=block_weeks) if observations else {}
    block_counts = {year: len(year_blocks) for year, year_blocks in blocks.items()}
    b_2026 = block_counts.get(2026)

    def _null(reasons: tuple[str, ...]) -> CiNet2026Result:
        return CiNet2026Result(
            asset=asset,
            contract_id=contract_id,
            ci=None,
            flags=_count_flags(blocks),
            block_counts=block_counts,
            b_2026=b_2026,
            n_sessions=len(cohort),
            reasons=reasons,
            status="null",
        )

    if not applicable:
        return _null(
            (
                "no_documented_cost_scenario: ci_net_2026 requires a documented net "
                "base scenario for this asset/contract/period; net=null",
            )
        )
    if any(not _period_covers(cost_scenario, day) for day in closed):
        return _null(
            (
                "cost_scenario_period_partial: documented cost scenario does not "
                "cover all closed candidate days in 2026 for this asset/contract; "
                "ci_net_2026 is null and uncovered trades are not silently zero",
            )
        )
    if not calibrated:
        return _null(
            (
                "uncalibrated_bootstrap: dual calibration not approved; "
                "ci_net_2026 is null and no criterion is relaxed",
            )
        )
    keys = _seed_keys(
        asset, f"{contract_id}_net2026_r_ht", "ci_net_2026", seed_namespace, block_weeks, sorted(blocks)
    )
    outcome = _bootstrap_ci95(blocks, seed_keys=keys, reps=reps) if blocks else None
    if outcome is None or outcome.ci is None:
        flag_reasons = tuple(
            f"bootstrap_blocked:{name}"
            for name, active in (outcome.flags.items() if outcome else _count_flags(blocks).items())
            if active
        ) or ("bootstrap_blocked:insufficient_blocks",)
        return CiNet2026Result(
            asset=asset,
            contract_id=contract_id,
            ci=None,
            flags=dict(outcome.flags) if outcome else _count_flags(blocks),
            block_counts=block_counts,
            b_2026=b_2026,
            n_sessions=len(cohort),
            reasons=flag_reasons,
            status="null",
        )
    return CiNet2026Result(
        asset=asset,
        contract_id=contract_id,
        ci=outcome.ci,
        flags=dict(outcome.flags),
        block_counts=block_counts,
        b_2026=b_2026,
        n_sessions=len(cohort),
        reasons=(),
        status="available",
    )


# ---------------------------------------------------------------------------
# Gate de candidato
# ---------------------------------------------------------------------------

def _contrast_get(contrast, name: str):
    if isinstance(contrast, Mapping):
        return contrast.get(name)
    return getattr(contrast, name, None)


def _primary_mapping_ok(asset: str, contract_id: str, contrasts) -> bool:
    if contract_id == "F1-PRE":
        required = [("F1-PRE", "F0-PRE")]
    elif contract_id == "F1-OR15":
        required = [("F1-OR15", "F0-OR15"), ("F1-OR15", MIRROR_CONTRACT_ID)]
    else:
        return False
    lookup = {}
    for contrast in contrasts or ():
        key = (
            _contrast_get(contrast, "asset"),
            _contrast_get(contrast, "left"),
            _contrast_get(contrast, "right"),
        )
        lookup[key] = contrast
    for left, right in required:
        contrast = lookup.get((asset, left, right))
        if contrast is None:
            return False
        if _contrast_get(contrast, "status") != "calibrated":
            return False
        p_calc = _contrast_get(contrast, "p_calc")
        if (
            p_calc is None
            or not _is_finite_number(p_calc)
            or not 0.0 <= float(p_calc) <= 1.0
        ):
            return False
        effect = _contrast_get(contrast, "effect")
        gate_p = _contrast_get(contrast, "gate_p")
        if effect is None or not _is_finite_number(effect) or float(effect) <= 0:
            return False
        if gate_p is None or not _is_finite_number(gate_p) or float(gate_p) >= 0.05:
            return False
    return True


def candidate_gate(
    *,
    asset,
    contract_id,
    records,
    sessions,
    contrasts,
    calibration_status,
    cost_scenario=None,
    flags=None,
    reps: int = DEFAULT_REPS,
    seed_namespace=4004,
    block_weeks: int = 4,
) -> CandidateGateResult:
    """Gate cumulativo de promocao de candidato ``asset x range x variante``.

    Ver a lista completa de criterios na docstring do modulo. ``flags``
    e um mapping com ``causality_approved``/``coverage_approved``/
    ``execution_approved``/``calendar_unverified`` explicitos; sem o
    mapping, a presenca de ``calendar_unverified`` pode vir das proprias
    ``OrbSession`` da coorte. ``contrasts`` deve ser a saida de
    ``run_contrasts`` (``gate_p`` ja ajustado por Holm global). ``reps``
    padrao 10000 e so da CLI.
    """
    asset = _validate_asset(asset)
    contract_id = _validate_contract(contract_id)
    reps = _validate_reps(reps)
    calibrated = _is_calibrated(calibration_status)
    record_list = _materialize_records(records)
    session_list = _sessions_for_asset(sessions, asset)
    cohort = _eligible_sessions(session_list, asset, _DEFAULT_YEARS)
    applicable = _scenario_applicable(cost_scenario, asset, contract_id)
    closed = _candidate_closed_by_date(record_list, asset, contract_id, cohort)

    closed_days = sorted(closed)
    trades_2026 = [d for d in closed_days if d.year == 2026]
    distinct_weeks = {d - timedelta(days=d.weekday()) for d in closed_days}
    documented = applicable and all(_period_covers(cost_scenario, d) for d in closed_days)

    base_by_day: dict[date, float] = {}
    stress_by_day: dict[date, float] = {}
    if applicable:
        for day in closed_days:
            if not _period_covers(cost_scenario, day):
                continue
            record = closed[day]
            debit = _debit_r(record, cost_scenario)
            base_by_day[day] = float(record.gross_r) - debit
            stress_by_day[day] = float(record.gross_r) - 2.0 * debit

    def _mean(values: list[float]) -> float | None:
        return (math.fsum(values) / len(values)) if values else None

    net_base_mean = _mean([base_by_day[d] for d in sorted(base_by_day)])
    net_stress_mean = _mean([stress_by_day[d] for d in sorted(stress_by_day)])

    sessions_by_year: dict[int, int] = {year: 0 for year in _DEFAULT_YEARS}
    for day in cohort:
        sessions_by_year[day.year] += 1
    net_per_session_by_year: dict[int, float | None] = {}
    for year in _DEFAULT_YEARS:
        total = math.fsum(v for d, v in base_by_day.items() if d.year == year)
        n_sessions = sessions_by_year[year]
        net_per_session_by_year[year] = (total / n_sessions) if n_sessions > 0 and base_by_day else None
        if n_sessions == 0:
            net_per_session_by_year[year] = None
    windows_positive = sum(
        1 for value in net_per_session_by_year.values() if value is not None and value > 0
    )

    # ci_net_2026 (mesmo calculo da funcao publica; espelho nao e candidato).
    if contract_id in CONTRACT_IDS:
        net_result = ci_net_2026(
            record_list,
            session_list,
            asset,
            contract_id,
            cost_scenario,
            calibration_status,
            reps=reps,
            seed_namespace=seed_namespace,
            block_weeks=block_weeks,
        )
        ci_value = net_result.ci
        ci_flags = dict(net_result.flags)
        b_2026 = net_result.b_2026
    else:
        ci_value, ci_flags, b_2026 = None, _count_flags({}), None

    flags_map: Mapping = flags if isinstance(flags, Mapping) else {}
    causality_ok = flags_map.get("causality_approved") is True
    coverage_ok = flags_map.get("coverage_approved") is True
    execution_ok = flags_map.get("execution_approved") is True
    if "calendar_unverified" in flags_map:
        calendar_present = flags_map.get("calendar_unverified") is True
    else:
        cohort_items = list(cohort.values())
        calendar_present = bool(cohort_items) and all(
            getattr(item, "calendar_unverified", None) is True and hasattr(item, "ny_date")
            for item in cohort_items
        )

    mapping_ok = _primary_mapping_ok(asset, contract_id, contrasts)
    criteria = {
        "causality_approved": causality_ok,
        "coverage_approved": coverage_ok,
        "execution_approved": execution_ok,
        "calendar_unverified_present": calendar_present,
        "calibration_calibrated": calibrated,
        "documented_net_base": documented,
        "net_base_positive": net_base_mean is not None and net_base_mean > 0,
        "net_stress2x_positive": net_stress_mean is not None and net_stress_mean > 0,
        "closed_trades_out_dev_ge_100": len(closed_days) >= 100,
        "closed_trades_2026_ge_30": len(trades_2026) >= 30,
        "distinct_weeks_ge_30": len(distinct_weeks) >= 30,
        "ci_net_2026_lower_positive": ci_value is not None and ci_value[0] > 0,
        "primary_mapping_favorable": mapping_ok,
        "net_per_session_positive_windows_ge_2": windows_positive >= 2,
    }
    reason_by_key = {
        "causality_approved": "causality_approved: explicit causality approval flag missing/false",
        "coverage_approved": "coverage_approved: explicit coverage approval flag missing/false",
        "execution_approved": "execution_approved: explicit execution approval flag missing/false",
        "calendar_unverified_present": (
            "calendar_unverified_present: explicit calendar_unverified flag "
            "missing/false (M4)"
        ),
        "calibration_calibrated": (
            "calibration_calibrated: uncalibrated_bootstrap; no criterion is relaxed"
        ),
        "documented_net_base": (
            "documented_net_base: no documented net base scenario applicable "
            "to this asset/contract, or cohort trades outside its period"
        ),
        "net_base_positive": f"net_base_positive: base net mean {net_base_mean!r} is not > 0",
        "net_stress2x_positive": (
            f"net_stress2x_positive: stress 2x net mean {net_stress_mean!r} is not > 0"
        ),
        "closed_trades_out_dev_ge_100": (
            f"closed_trades_out_dev_ge_100: {len(closed_days)} < 100 closed trades "
            "outside development (2024-2026)"
        ),
        "closed_trades_2026_ge_30": (
            f"closed_trades_2026_ge_30: {len(trades_2026)} < 30 closed trades in 2026"
        ),
        "distinct_weeks_ge_30": (
            f"distinct_weeks_ge_30: {len(distinct_weeks)} < 30 distinct NY weeks with trades"
        ),
        "ci_net_2026_lower_positive": (
            "ci_net_2026_lower_positive: ci_net_2026 unavailable/blocked or "
            f"lower bound not > 0 (ci={ci_value!r}, B_2026={b_2026!r}, flags={ci_flags!r})"
        ),
        "primary_mapping_favorable": (
            "primary_mapping_favorable: primary Holm mapping not satisfied "
            "(PRE: its contrast; OR15: both, each calibrated with p_calc, "
            "effect > 0 and Holm < 0.05)"
        ),
        "net_per_session_positive_windows_ge_2": (
            f"net_per_session_positive_windows_ge_2: {windows_positive} < 2 of "
            "2024/2025/2026 windows with E[R] net per session > 0"
        ),
    }
    reasons = tuple(
        reason_by_key[key] for key, ok in criteria.items() if not ok
    )
    return CandidateGateResult(
        asset=asset,
        contract_id=contract_id,
        promoted=all(criteria.values()),
        criteria=criteria,
        reasons=reasons,
        closed_trades_out_dev=len(closed_days),
        closed_trades_2026=len(trades_2026),
        distinct_weeks=len(distinct_weeks),
        net_base_mean=net_base_mean,
        net_stress_mean=net_stress_mean,
        windows_positive=windows_positive,
        net_per_session_by_year=net_per_session_by_year,
        ci_net_2026=ci_value,
        ci_net_2026_flags=ci_flags,
        b_2026=b_2026,
        status="calibrated" if calibrated else "uncalibrated_bootstrap",
    )
