"""Calibracao sintetica com cobertura dual (plano G1-G3, Task 8).

Somente dados sinteticos (nenhum export/CSV real). DGP congelado: cada
bloco tem 20 observacoes (4 semanas x 5 dias), media 0 e desvio 1 --
``iid`` N(0,1); ``ar1_0.5`` AR(1) phi=0.5 estacionario dentro do bloco;
``heteroskedastic`` escala por bloco 0.5/1.5 pela paridade do indice;
``student_t3`` t3 escalada por ``1/sqrt(3)`` (variancia 1).

Para cada repeticao externa ``i`` geram-se um dataset anual (1 ano,
purpose ``ci_net_2026``) e um combinado (3 anos independentes, pesos
``N_y/N``; IC purpose ``ci``, tipo I purpose ``null_p``). As replicas HT,
o IC e o p do nulo reusam :mod:`services.orb_research.bootstrap`
(``ht_replicates`` via ``ci95``/``null_test``; sorteios vetorizados
``S[draws].sum(axis=1)/N`` dentro do bootstrap, um fluxo continuo por
experimento/purpose, anos sorteados em sequencia do mesmo gerador).
Blocos ``2<=B<=12`` sao bloqueados pelo bootstrap (`small_block_count`,
IC/p nulos) e ficam fora da aceitacao -- nada e afrouxado para ``B=13``.

Seeds externas (registradas no relatorio, derivaveis via ``derive_seed``):
``{namespace}|SYNTHETIC-CAL|{scenario}-ext{i}|calext_{scenario}_r_ht|4|<purpose>``
com ``scenario`` tendo ``_`` trocado por ``-`` no ``statistic_id``. Os
geradores de dados sinteticos usam um hash SHA-256 proprio e separado
(mesma forma: primeiros 16 bytes big-endian -> PCG64DXSM), com kind por
uso (``annual`` / ``combined-y0..y2``) e ``B`` no material, para datasets
independentes entre usos e entre contagens de bloco.

Formato de ``metrics_by_scenario`` (entrada de ``evaluate_calibration``
e saida de ``run_calibration``)::

    {scenario: {B: {
        "type1": float | None,               # combinada, rejeicao a 5%
        "coverage_combined": float | None,   # IC combinada contem 0
        "coverage_annual": float | None,     # IC anual contem 0
        "type1_rejections": int | None,
        "coverage_combined_hits": int | None,
        "coverage_annual_hits": int | None,
        "valid_coverage_annual": int,
        "valid_coverage_combined": int,
        "valid_type1": int,
        "ext_reps": int, "int_reps": int,
        "small_block_count": bool,           # 2<=B<=12
        "insufficient_blocks": bool,         # B<2
    }}}

Aceitacao (somente ``B>=13``, por cenario): tipo I em ``[0.03, 0.07]`` e
coberturas combinada e anual em ``[0.93, 0.97]``. Denominador incompleto
(``valid_* != ext_reps``, experimentos bloqueados excluidos) => metrica
``None``/missing, nunca razao ``hits/valid`` aceita. Qualquer falha (ou
ausencia de metricas ``B>=13``) => ``uncalibrated_bootstrap`` com motivo
nomeado por cenario/criterio. O default completo (5000x2000) roda so pela
CLI (T10), nunca na suite.
"""
from __future__ import annotations

import hashlib
import math
from collections.abc import Mapping
from dataclasses import dataclass
from numbers import Real
from types import MappingProxyType

import numpy as np

from services.orb_research.bootstrap import (
    SEED_PURPOSES,
    build_seed_key,
    ci95,
    derive_seed,
    make_generator,
    null_test,
)
from services.research.contracts import ResearchError

__all__ = [
    "ACCEPTANCE_MIN_BLOCKS",
    "BLOCK_SIZE",
    "BLOCK_WEEKS",
    "COVERAGE_RANGE",
    "SCENARIOS",
    "SYNTHETIC_ASSET_ID",
    "TYPE1_RANGE",
    "CalibrationReport",
    "CalibrationStatus",
    "calibration_status_from_report",
    "evaluate_calibration",
    "external_seed_key",
    "generate_blocks",
    "run_calibration",
]

BLOCK_SIZE = 20  # 4 semanas x 5 dias, congelado no plano
BLOCK_WEEKS = 4
SYNTHETIC_ASSET_ID = "SYNTHETIC-CAL"
SCENARIOS = ("iid", "ar1_0.5", "heteroskedastic", "student_t3")
ACCEPTANCE_MIN_BLOCKS = 13
TYPE1_RANGE = (0.03, 0.07)
COVERAGE_RANGE = (0.93, 0.97)
_ALPHA = 0.05
_COMBINED_YEARS = (2024, 2025, 2026)
_ANNUAL_YEAR = 2026
_PURPOSES = ("ci", "ci_net_2026", "null_p")


# ---------------------------------------------------------------------------
# Validacao de entradas
# ---------------------------------------------------------------------------

def _validate_scenario(scenario: object) -> str:
    if not isinstance(scenario, str) or scenario not in SCENARIOS:
        raise ResearchError(
            "invalid_calibration_scenario",
            f"scenario must be one of {list(SCENARIOS)}, got {scenario!r}",
        )
    return scenario


def _positive_int(value: object, name: str, code: str) -> int:
    if isinstance(value, bool) or not isinstance(value, (int, np.integer)):
        raise ResearchError(code, f"{name} must be int >= 1")
    out = int(value)
    if out < 1:
        raise ResearchError(code, f"{name} must be int >= 1")
    return out


def _namespace_str(seed_namespace: object) -> str:
    code = "invalid_calibration_seed_namespace"
    if isinstance(seed_namespace, bool):
        raise ResearchError(code, "seed_namespace must be int or decimal string")
    if isinstance(seed_namespace, (int, np.integer)):
        value = int(seed_namespace)
        if value < 0:
            raise ResearchError(code, "seed_namespace must be >= 0")
        return str(value)
    if isinstance(seed_namespace, str):
        if (
            not seed_namespace
            or not seed_namespace.isascii()
            or not seed_namespace.isdigit()
            or (len(seed_namespace) > 1 and seed_namespace.startswith("0"))
        ):
            raise ResearchError(
                code, "seed_namespace string must be a decimal without leading zero"
            )
        return seed_namespace
    raise ResearchError(code, "seed_namespace must be int or decimal string")


def _parse_block_count(key: object) -> int:
    code = "invalid_calibration_metrics"
    if isinstance(key, bool):
        raise ResearchError(code, "block count keys must be ints")
    if isinstance(key, (int, np.integer)):
        out = int(key)
    elif isinstance(key, str) and key.isascii():
        body = key[1:] if key.startswith("-") else key
        if not body.isdigit():
            raise ResearchError(code, f"block count key must be int, got {key!r}")
        out = int(key)
    else:
        raise ResearchError(code, f"block count key must be int, got {key!r}")
    if out < 1:
        raise ResearchError(code, "block count must be >= 1")
    return out


# ---------------------------------------------------------------------------
# Status / relatorio
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class CalibrationStatus:
    """Veredicto de calibracao: ``status`` em {calibrated, uncalibrated_bootstrap} + motivos."""

    status: str
    reasons: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        code = "invalid_calibration_status"
        if self.status not in ("calibrated", "uncalibrated_bootstrap"):
            raise ResearchError(
                code, f"status must be 'calibrated' or 'uncalibrated_bootstrap', got {self.status!r}"
            )
        reasons = tuple(self.reasons)
        if any(not isinstance(r, str) or not r for r in reasons):
            raise ResearchError(code, "reasons must be non-empty strings")
        if self.status == "calibrated" and reasons:
            raise ResearchError(code, "calibrated status must have no reasons")
        if self.status == "uncalibrated_bootstrap" and not reasons:
            raise ResearchError(code, "uncalibrated_bootstrap status must have reasons")
        object.__setattr__(self, "reasons", reasons)

    @property
    def calibrated(self) -> bool:
        return self.status == "calibrated"


@dataclass(frozen=True)
class CalibrationReport:
    """Resultado de ``run_calibration`` (metricas + seeds + veredicto)."""

    ext_reps: int
    int_reps: int
    block_counts: tuple[int, ...]
    scenarios: tuple[str, ...]
    seed_namespace: str
    metrics_by_scenario: Mapping[str, Mapping[int, Mapping[str, object]]]
    seed_keys: Mapping[str, Mapping[str, tuple[str, ...]]]
    status: CalibrationStatus

    def __post_init__(self) -> None:
        code = "invalid_calibration_report"
        object.__setattr__(self, "ext_reps", _positive_int(self.ext_reps, "ext_reps", code))
        object.__setattr__(self, "int_reps", _positive_int(self.int_reps, "int_reps", code))
        if not isinstance(self.status, CalibrationStatus):
            raise ResearchError(code, "status must be a CalibrationStatus")
        object.__setattr__(self, "seed_namespace", _namespace_str(self.seed_namespace))
        object.__setattr__(self, "block_counts", tuple(int(b) for b in self.block_counts))
        object.__setattr__(self, "scenarios", tuple(str(s) for s in self.scenarios))
        metrics: dict[str, Mapping[int, Mapping[str, object]]] = {}
        for scenario, by_block in self.metrics_by_scenario.items():
            inner: dict[int, Mapping[str, object]] = {}
            for raw_b, entry in by_block.items():
                inner[_parse_block_count(raw_b)] = MappingProxyType(dict(entry))
            metrics[str(scenario)] = MappingProxyType(inner)
        object.__setattr__(self, "metrics_by_scenario", MappingProxyType(metrics))
        keys: dict[str, Mapping[str, tuple[str, ...]]] = {}
        for scenario, by_purpose in self.seed_keys.items():
            keys[str(scenario)] = MappingProxyType(
                {str(p): tuple(str(k) for k in ks) for p, ks in by_purpose.items()}
            )
        object.__setattr__(self, "seed_keys", MappingProxyType(keys))

    @property
    def calibrated(self) -> bool:
        return self.status.calibrated

    @property
    def reasons(self) -> tuple[str, ...]:
        return self.status.reasons


# ---------------------------------------------------------------------------
# Seeds externas (bootstrap) e geradores de dados sinteticos
# ---------------------------------------------------------------------------

def external_seed_key(scenario, ext_index, purpose, seed_namespace=4004) -> str:
    """Chave de seed do bootstrap de um experimento externo (template do plano)."""
    scenario = _validate_scenario(scenario)
    if purpose not in SEED_PURPOSES:
        raise ResearchError(
            "invalid_bootstrap_seed",
            f"purpose must be one of {sorted(SEED_PURPOSES)}, got {purpose!r}",
        )
    if isinstance(ext_index, bool) or not isinstance(ext_index, (int, np.integer)):
        raise ResearchError("invalid_calibration_external_index", "ext_index must be int >= 0")
    ext_index = int(ext_index)
    if ext_index < 0:
        raise ResearchError("invalid_calibration_external_index", "ext_index must be int >= 0")
    namespace = _namespace_str(seed_namespace)
    statistic_id = f"calext_{scenario.replace('_', '-')}_r_ht"
    partition = f"{scenario}-ext{ext_index}"
    return build_seed_key(
        namespace, SYNTHETIC_ASSET_ID, partition, statistic_id, BLOCK_WEEKS, purpose
    )


def _data_rng(scenario: str, ext_index: int, n_blocks: int, kind: str, namespace: str) -> np.random.Generator:
    raw = (
        f"{namespace}|{SYNTHETIC_ASSET_ID}-DATA|{scenario}"
        f"|ext{ext_index}|blocks{n_blocks}|{kind}"
    ).encode("ascii")
    digest = hashlib.sha256(raw).digest()
    seed = int.from_bytes(digest[:16], "big", signed=False)
    return np.random.Generator(np.random.PCG64DXSM(seed))


def _bootstrap_draws(scenario, ext_index, purpose, n_blocks, int_reps, namespace, years):
    key = external_seed_key(scenario, ext_index, purpose, namespace)
    derive_seed(key)  # valida o template antes de qualquer sorteio
    rng = make_generator(key)
    return {
        year: rng.integers(0, n_blocks, size=(int_reps, n_blocks)) for year in years
    }


# ---------------------------------------------------------------------------
# DGP sintetico congelado
# ---------------------------------------------------------------------------

def generate_blocks(scenario, rng, n_blocks, block_size: int = BLOCK_SIZE) -> np.ndarray:
    """Blocos sinteticos ``(n_blocks, block_size)``, media 0 / desvio 1 por cenario."""
    scenario = _validate_scenario(scenario)
    if not isinstance(rng, np.random.Generator):
        raise ResearchError(
            "invalid_calibration_rng", "rng must be a numpy.random.Generator"
        )
    n_blocks = _positive_int(n_blocks, "n_blocks", "invalid_calibration_blocks")
    block_size = _positive_int(block_size, "block_size", "invalid_calibration_blocks")

    if scenario == "iid":
        return rng.standard_normal((n_blocks, block_size))
    if scenario == "student_t3":
        return rng.standard_t(3, size=(n_blocks, block_size)) / math.sqrt(3.0)
    if scenario == "heteroskedastic":
        scales = np.where(np.arange(n_blocks) % 2 == 0, 0.5, 1.5)
        return rng.standard_normal((n_blocks, block_size)) * scales[:, None]
    # ar1_0.5: estacionario dentro do bloco (x0 ~ N(0,1), inovacao sqrt(1-phi^2)).
    phi = 0.5
    eps = rng.standard_normal((n_blocks, block_size))
    out = np.empty_like(eps)
    out[:, 0] = eps[:, 0]
    innovation_sd = math.sqrt(1.0 - phi * phi)
    for t in range(1, block_size):
        out[:, t] = phi * out[:, t - 1] + innovation_sd * eps[:, t]
    return out


# ---------------------------------------------------------------------------
# Avaliacao pura (cobertura dual + tipo I, somente B>=13)
# ---------------------------------------------------------------------------

def _metric_value(entry: Mapping[str, object], name: str):
    """Retorna ``(valor|None, invalido)``; metrica invalida nao levanta.

    NaN/inf, string, bool ou qualquer nao-numero real finito conta como
    invalida (=> razao nomeada ``uncalibrated_bootstrap`` no evaluate),
    nunca como ``ResearchError``.
    """
    if name not in entry:
        return None, False
    value = entry[name]
    if value is None:
        return None, False
    if isinstance(value, bool) or not isinstance(value, (Real, np.integer, np.floating)):
        return None, True
    out = float(value)
    if not math.isfinite(out):
        return None, True
    return out, False


def _count_value(value: object) -> int | None:
    if isinstance(value, bool) or isinstance(value, np.bool_):
        return None
    if isinstance(value, (int, np.integer)):
        return int(value)
    if isinstance(value, (Real, np.floating)):
        out = float(value)
        if math.isfinite(out) and out.is_integer():
            return int(out)
    return None


def _valid_mismatch(entry: Mapping[str, object], valid_name: str) -> bool:
    """True se ``valid_*`` e ``ext_reps`` presentes e nao sao iguais.

    Denominador incompleto (experimentos bloqueados excluidos de
    ``hits/valid``) nunca sustenta o criterio, mesmo com a razao na faixa.
    """
    if valid_name not in entry or "ext_reps" not in entry:
        return False
    valid = _count_value(entry[valid_name])
    ext_reps = _count_value(entry["ext_reps"])
    if valid is None or ext_reps is None:
        return True
    return valid != ext_reps


def evaluate_calibration(metrics_by_scenario) -> CalibrationStatus:
    """Avalia `metrics_by_scenario` (formato no docstring do modulo).

    Pura e deterministica: para ``B>=13`` exige, por cenario, tipo I em
    ``[0.03, 0.07]`` e coberturas combinada/anual em ``[0.93, 0.97]``
    (limites inclusivos). ``B<13`` fica fora da aceitacao (apenas
    ``small_block_count`` no relatorio). Qualquer falha ou metrica
    ausente => ``uncalibrated_bootstrap`` com motivo por cenario/criterio.
    Metrica NaN/infinita/string/bool e tratada como missing/invalid
    (motivo nomeado, nunca ``ResearchError``). Quando ``valid_*`` e
    ``ext_reps`` estao presentes e ``valid_* != ext_reps``, o criterio e
    tratado como missing mesmo que a razao esteja na faixa (denominador
    incompleto nao sustenta aceitacao).

    Contrato de completude: esta funcao nao verifica se todos os
    cenarios esperados e todos os ``B>=13`` esperados foram fornecidos.
    O caller deve fornecer o conjunto completo esperado (todos os
    cenarios e todos os ``B>=13``); um subconjunto que passe nas faixas
    pode retornar ``calibrated``. Detectar omissao de cenario/B>=13
    esperado e responsabilidade do caller, nao desta funcao.
    """
    code = "invalid_calibration_metrics"
    if not isinstance(metrics_by_scenario, Mapping):
        raise ResearchError(code, "metrics_by_scenario must be a mapping scenario -> B -> metrics")
    criteria = (
        ("type1", "valid_type1", TYPE1_RANGE),
        ("coverage_combined", "valid_coverage_combined", COVERAGE_RANGE),
        ("coverage_annual", "valid_coverage_annual", COVERAGE_RANGE),
    )
    failures: list[str] = []
    seen_acceptance = False
    for scenario, by_block in metrics_by_scenario.items():
        if not isinstance(scenario, str) or not scenario:
            raise ResearchError(code, "scenario keys must be non-empty strings")
        if not isinstance(by_block, Mapping):
            raise ResearchError(code, f"{scenario} metrics must be a mapping B -> metrics")
        for raw_b, entry in by_block.items():
            n_blocks = _parse_block_count(raw_b)
            if n_blocks < ACCEPTANCE_MIN_BLOCKS:
                continue  # B<13: somente small_block_count, fora da aceitacao
            seen_acceptance = True
            if not isinstance(entry, Mapping):
                raise ResearchError(
                    code, f"{scenario} B={n_blocks} metrics must be a mapping"
                )
            for name, valid_name, (lo, hi) in criteria:
                value, invalid = _metric_value(entry, name)
                if invalid:
                    failures.append(
                        f"{scenario} B={n_blocks} {name} missing/invalid "
                        f"(got {entry[name]!r}); expected within [{lo}, {hi}]"
                    )
                elif value is None:
                    failures.append(
                        f"{scenario} B={n_blocks} {name} missing; expected within [{lo}, {hi}]"
                    )
                elif _valid_mismatch(entry, valid_name):
                    failures.append(
                        f"{scenario} B={n_blocks} {name} missing/invalid "
                        f"({valid_name}={entry[valid_name]!r} != ext_reps={entry['ext_reps']!r}); "
                        f"expected within [{lo}, {hi}] with complete denominator"
                    )
                elif value < lo or value > hi:
                    failures.append(
                        f"{scenario} B={n_blocks} {name}={value:.6g} outside [{lo}, {hi}]"
                    )
    if not seen_acceptance:
        failures.append(
            "no B>=13 metrics supplied; expected type1/coverage_combined/coverage_annual "
            f"within {[TYPE1_RANGE, COVERAGE_RANGE]} for every scenario"
        )
    if failures:
        return CalibrationStatus(status="uncalibrated_bootstrap", reasons=tuple(failures))
    return CalibrationStatus(status="calibrated", reasons=())


def calibration_status_from_report(
    payload,
    *,
    ext_reps,
    int_reps,
    seed_namespace,
) -> CalibrationStatus:
    """Revalida um relatorio salvo antes de autorizar inferencia calibrada.

    Relatorios ``uncalibrated_bootstrap`` permanecem descritivos e nao
    precisam conter o protocolo completo. Uma alegacao ``calibrated`` so e
    aceita com a configuracao congelada, cobertura exata de cenarios/blocos,
    denominadores completos e recomputacao de ``evaluate_calibration``.
    """
    code = "invalid_calibration_report"

    def invalid(message: str):
        raise ResearchError(code, message)

    if not isinstance(payload, Mapping):
        invalid("calibration report must be a JSON object")
    expected_ext = _positive_int(ext_reps, "ext_reps", code)
    expected_int = _positive_int(int_reps, "int_reps", code)
    expected_namespace = _namespace_str(seed_namespace)

    raw_status = payload.get("status")
    reasons = payload.get("reasons")
    if isinstance(raw_status, Mapping):
        if reasons is None:
            reasons = raw_status.get("reasons", [])
        raw_status = raw_status.get("status")
    if raw_status is None and isinstance(payload.get("calibrated"), bool):
        raw_status = "calibrated" if payload["calibrated"] else "uncalibrated_bootstrap"
    if raw_status not in ("calibrated", "uncalibrated_bootstrap"):
        invalid(f"calibration status missing/invalid: {raw_status!r}")

    if raw_status == "uncalibrated_bootstrap":
        if isinstance(reasons, (str, bytes)) or not isinstance(reasons, (tuple, list)):
            reasons = ()
        descriptive_reasons = tuple(str(reason) for reason in reasons if str(reason))
        if not descriptive_reasons:
            descriptive_reasons = ("calibration report without reasons; descriptive only",)
        return CalibrationStatus(
            status="uncalibrated_bootstrap", reasons=descriptive_reasons
        )

    for name, expected in (("ext_reps", expected_ext), ("int_reps", expected_int)):
        if _count_value(payload.get(name)) != expected:
            invalid(f"{name} must exactly match frozen config value {expected}")
    if payload.get("seed_namespace") != expected_namespace:
        invalid(
            "seed_namespace must exactly match frozen config value "
            f"{expected_namespace!r}"
        )
    if not isinstance(payload.get("scenarios"), (tuple, list)) or tuple(
        payload["scenarios"]
    ) != SCENARIOS:
        invalid(f"scenarios must exactly match {list(SCENARIOS)}")
    expected_blocks = (5, 13, 26, 52)
    if not isinstance(payload.get("block_counts"), (tuple, list)) or tuple(
        payload["block_counts"]
    ) != expected_blocks:
        invalid(f"block_counts must exactly match {list(expected_blocks)}")

    metrics = payload.get("metrics_by_scenario")
    if not isinstance(metrics, Mapping) or set(metrics) != set(SCENARIOS):
        invalid("metrics_by_scenario must cover exactly the four frozen scenarios")
    normalized_metrics = {}
    for scenario in SCENARIOS:
        by_block = metrics[scenario]
        if not isinstance(by_block, Mapping):
            invalid(f"metrics_by_scenario[{scenario!r}] must be a mapping")
        normalized = {}
        try:
            for raw_blocks, entry in by_block.items():
                blocks = _parse_block_count(raw_blocks)
                if blocks in normalized:
                    invalid(
                        f"metrics_by_scenario[{scenario!r}] has duplicate B={blocks}"
                    )
                normalized[blocks] = entry
        except ResearchError as exc:
            if exc.code == code:
                raise
            invalid(f"metrics_by_scenario[{scenario!r}] invalid: {exc.message}")
        if set(normalized) != set(expected_blocks):
            invalid(
                f"metrics_by_scenario[{scenario!r}] must cover exactly "
                f"B={list(expected_blocks)}"
            )
        for blocks, entry in normalized.items():
            if not isinstance(entry, Mapping):
                invalid(f"metrics_by_scenario[{scenario!r}][{blocks}] must be a mapping")
            for name, expected in (("ext_reps", expected_ext), ("int_reps", expected_int)):
                if _count_value(entry.get(name)) != expected:
                    invalid(
                        f"metrics_by_scenario[{scenario!r}][{blocks}].{name} "
                        f"must equal {expected}"
                    )
            if blocks >= ACCEPTANCE_MIN_BLOCKS:
                for name in (
                    "valid_type1",
                    "valid_coverage_combined",
                    "valid_coverage_annual",
                ):
                    if _count_value(entry.get(name)) != expected_ext:
                        invalid(
                            f"metrics_by_scenario[{scenario!r}][{blocks}].{name} "
                            f"must equal complete denominator {expected_ext}"
                        )
        normalized_metrics[scenario] = normalized

    try:
        recomputed = evaluate_calibration(normalized_metrics)
    except ResearchError as exc:
        invalid(f"metrics_by_scenario invalid: {exc.message}")
    if not recomputed.calibrated:
        invalid(
            "calibrated claim rejected by recomputed metrics: "
            + "; ".join(recomputed.reasons)
        )
    return recomputed


# ---------------------------------------------------------------------------
# Execucao da calibracao sintetica
# ---------------------------------------------------------------------------

def _validate_sequences(block_counts, scenarios):
    code = "invalid_calibration_configuration"
    if isinstance(block_counts, (str, bytes)) or not isinstance(
        block_counts, (tuple, list)
    ):
        raise ResearchError(code, "block_counts must be a non-empty tuple/list of ints")
    counts = tuple(
        _positive_int(b, "block_counts entries", code) for b in block_counts
    )
    if not counts or len(set(counts)) != len(counts):
        raise ResearchError(code, "block_counts must be non-empty, without duplicates")
    if isinstance(scenarios, (str, bytes)) or not isinstance(scenarios, (tuple, list)):
        raise ResearchError(code, "scenarios must be a non-empty tuple/list")
    names = tuple(_validate_scenario(s) for s in scenarios)
    if not names or len(set(names)) != len(names):
        raise ResearchError(code, "scenarios must be non-empty, without duplicates")
    return counts, names


def run_calibration(
    ext_reps: int = 5000,
    int_reps: int = 2000,
    block_counts=(5, 13, 26, 52),
    scenarios=SCENARIOS,
    seed_namespace=4004,
) -> CalibrationReport:
    """Roda a calibracao sintetica (reps externas x replicas internas HT).

    Vetorizado por experimento dentro do bootstrap reusado
    (``S[draws].sum(axis=1)/N``). O default completo so deve rodar pela
    CLI (T10); a suite usa apenas configuracoes pequenas semeadas.
    """
    ext_reps = _positive_int(ext_reps, "ext_reps", "invalid_calibration_reps")
    int_reps = _positive_int(int_reps, "int_reps", "invalid_calibration_reps")
    counts, names = _validate_sequences(block_counts, scenarios)
    namespace = _namespace_str(seed_namespace)
    # Falha cedo se namespace/scenario/purpose nao derivarem uma chave valida.
    for scenario in names:
        for purpose in _PURPOSES:
            derive_seed(external_seed_key(scenario, 0, purpose, namespace))

    seed_keys: dict[str, dict[str, tuple[str, ...]]] = {
        scenario: {
            purpose: tuple(
                external_seed_key(scenario, i, purpose, namespace)
                for i in range(ext_reps)
            )
            for purpose in _PURPOSES
        }
        for scenario in names
    }

    metrics_by_scenario: dict[str, dict[int, dict[str, object]]] = {}
    for scenario in names:
        by_block: dict[int, dict[str, object]] = {}
        for n_blocks in counts:
            valid_annual = 0
            valid_combined = 0
            valid_null = 0
            hits_annual = 0
            hits_combined = 0
            rejections = 0
            for ext_index in range(ext_reps):
                annual_blocks = generate_blocks(
                    scenario,
                    _data_rng(scenario, ext_index, n_blocks, "annual", namespace),
                    n_blocks,
                ).tolist()
                combined_blocks = {
                    year: generate_blocks(
                        scenario,
                        _data_rng(
                            scenario, ext_index, n_blocks, f"combined-y{idx}", namespace
                        ),
                        n_blocks,
                    ).tolist()
                    for idx, year in enumerate(_COMBINED_YEARS)
                }

                annual_draws = _bootstrap_draws(
                    scenario, ext_index, "ci_net_2026", n_blocks, int_reps,
                    namespace, (_ANNUAL_YEAR,),
                )
                annual_out = ci95(
                    {_ANNUAL_YEAR: annual_blocks},
                    seed_keys=None,
                    reps=int_reps,
                    draws_override=annual_draws,
                )
                if annual_out.ci is not None:
                    valid_annual += 1
                    if annual_out.ci[0] <= 0.0 <= annual_out.ci[1]:
                        hits_annual += 1

                combined_ci_draws = _bootstrap_draws(
                    scenario, ext_index, "ci", n_blocks, int_reps,
                    namespace, _COMBINED_YEARS,
                )
                combined_out = ci95(
                    combined_blocks,
                    seed_keys=None,
                    reps=int_reps,
                    draws_override=combined_ci_draws,
                )
                if combined_out.ci is not None:
                    valid_combined += 1
                    if combined_out.ci[0] <= 0.0 <= combined_out.ci[1]:
                        hits_combined += 1

                combined_null_draws = _bootstrap_draws(
                    scenario, ext_index, "null_p", n_blocks, int_reps,
                    namespace, _COMBINED_YEARS,
                )
                null_out = null_test(
                    combined_blocks,
                    seed_keys=None,
                    reps=int_reps,
                    draws_override=combined_null_draws,
                )
                if null_out.p_calc is not None:
                    valid_null += 1
                    if null_out.p_calc <= _ALPHA:
                        rejections += 1

            # Denominador incompleto (algum experimento bloqueado) emite
            # None no criterio: hits/valid parcial nunca sustenta aceitacao.
            complete_null = valid_null == ext_reps
            complete_combined = valid_combined == ext_reps
            complete_annual = valid_annual == ext_reps
            by_block[n_blocks] = {
                "type1": (rejections / valid_null) if complete_null else None,
                "coverage_combined": (hits_combined / valid_combined) if complete_combined else None,
                "coverage_annual": (hits_annual / valid_annual) if complete_annual else None,
                "type1_rejections": rejections if complete_null else None,
                "coverage_combined_hits": hits_combined if complete_combined else None,
                "coverage_annual_hits": hits_annual if complete_annual else None,
                "valid_coverage_annual": valid_annual,
                "valid_coverage_combined": valid_combined,
                "valid_type1": valid_null,
                "ext_reps": ext_reps,
                "int_reps": int_reps,
                "small_block_count": 2 <= n_blocks <= 12,
                "insufficient_blocks": n_blocks < 2,
            }
        metrics_by_scenario[scenario] = by_block

    return CalibrationReport(
        ext_reps=ext_reps,
        int_reps=int_reps,
        block_counts=counts,
        scenarios=names,
        seed_namespace=namespace,
        metrics_by_scenario=metrics_by_scenario,
        seed_keys=seed_keys,
        status=evaluate_calibration(metrics_by_scenario),
    )
