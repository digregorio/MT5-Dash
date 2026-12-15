"""Task 9 (plano G1-G3): 18 contrastes primarios, Holm, ``ci_net_2026`` e gate.

Somente sintetico: records fabricados a mao e datas de sessao (seg-sex)
sem barras reais, CSV ou P&L real. Replicas de bootstrap pequenas via
parametro ``reps`` (o default 10000 e so da CLI da Task 10).

Cobre: exatamente 18 ``ContrastResult`` (6 ativos x 3 contrastes, template
de ``statistic_id`` congelado), vetor Holm conhecido + invariancia a
permutacao + familia de 18 com ``gate_p=1`` em nao-avaliaveis, diferencas
pareadas (sessao elegivel sem posicao = 0; mesma oportunidade F0xF1;
espelhado zero junto com F1 sem fill; ``end``/``open``/``unrated``/
``invalid`` inesperado => ``ResearchError('integrity_failure')``),
nao-calibrado sem afrouxar nada, calibrado com p/IC publicados,
gross-only com ``ci_net_2026=null``, ``B_2026=12`` com
``small_block_count``, mapeamento OR15 exigindo ambos os contrastes e o
gate de candidato completo (promovido=True) com variantes quebrando um
criterio por vez.
"""
from __future__ import annotations

import random
from datetime import date, timedelta

import pytest

import services.orb_research.evaluation as evaluation
from services.orb_research.calibration import CalibrationStatus
from services.orb_research.contracts import ASSET_STEMS, DocumentedCostScenario, OrbExecutionRecord
from services.orb_research.evaluation import (
    PRIMARY_CONTRASTS,
    CandidateGateResult,
    CiNet2026Result,
    ContrastResult,
    candidate_gate,
    ci_net_2026,
    holm_adjust,
    paired_differences,
    run_contrasts,
)
from services.orb_research.events import OrbSession
from services.research.contracts import ResearchError

ASSETS = tuple(ASSET_STEMS)  # 6 simbolos do export, ordem do registry
CALIBRATED = CalibrationStatus(status="calibrated")
UNCALIBRATED = CalibrationStatus(
    status="uncalibrated_bootstrap",
    reasons=("synthetic test: dual coverage not approved",),
)
APPROVED_FLAGS = {
    "causality_approved": True,
    "coverage_approved": True,
    "execution_approved": True,
    "calendar_unverified": True,
}


# ---------------------------------------------------------------------------
# Builders sinteticos
# ---------------------------------------------------------------------------

def _weekdays(start: date, end: date) -> list[date]:
    days: list[date] = []
    day = start
    while day <= end:
        if day.weekday() < 5:
            days.append(day)
        day += timedelta(days=1)
    return days


def _year_weekdays(year: int) -> list[date]:
    return _weekdays(date(year, 1, 1), date(year, 12, 31))


def _dates_2024_2026() -> list[date]:
    return _weekdays(date(2024, 1, 1), date(2026, 12, 31))


def _record(
    asset: str,
    contract_id: str,
    day: date,
    gross_r: float | None,
    *,
    status: str = "filled",
    exit_reason: str | None = "tp",
) -> OrbExecutionRecord:
    filled = status == "filled"
    return OrbExecutionRecord(
        contract_id=contract_id,
        status=status,
        asset_id=asset,
        ny_date=day.isoformat(),
        direction="long" if filled else None,
        entry_time_utc=1700000000 if filled else None,
        exit_time_utc=1700003600 if filled else None,
        entry_price=100.0 if filled else None,
        initial_stop=90.0 if filled else None,
        target=120.0 if filled else None,
        gross_r=gross_r,
        exit_reason=exit_reason,
        range_width=10.0,
        initial_risk_distance=10.0,
    )


def _jitter(seed: int, spread: float = 0.4) -> float:
    """Jitter deterministico por data/contrato (variancia entre blocos)."""
    return random.Random(seed).uniform(-spread, spread)


def _corpus_for_asset(asset: str, asset_index: int, dates: list[date]) -> list[OrbExecutionRecord]:
    """Records F0/F1 (PRE+OR15) + espelhado com efeitos favoraveis a F1."""
    records: list[OrbExecutionRecord] = []
    for day in dates:
        ordinal = day.toordinal()
        records.append(_record(asset, "F0-PRE", day, -0.4 + _jitter(ordinal * 10 + asset_index)))
        records.append(_record(asset, "F1-PRE", day, 0.3 + _jitter(ordinal * 10 + 100 + asset_index)))
        records.append(_record(asset, "F0-OR15", day, -0.4 + _jitter(ordinal * 10 + 200 + asset_index)))
        f1_or15 = 0.5 + _jitter(ordinal * 10 + 300 + asset_index)
        records.append(_record(asset, "F1-OR15", day, f1_or15))
        records.append(
            _record(asset, "MIRROR-F1-OR15", day, -0.2 + _jitter(ordinal * 10 + 400 + asset_index))
        )
    return records


def _all_assets_corpus(dates: list[date] | None = None):
    dates = _dates_2024_2026() if dates is None else dates
    records: list[OrbExecutionRecord] = []
    for index, asset in enumerate(ASSETS):
        records.extend(_corpus_for_asset(asset, index, dates))
    sessions = {asset: list(dates) for asset in ASSETS}
    return records, sessions


def _scenario(
    asset: str = "XAUUSD",
    contract_id: str = "F1-OR15",
    *,
    spread: float = 0.1,
) -> DocumentedCostScenario:
    """Cenario net documentado sintetico (unit R, debito = spread)."""
    return DocumentedCostScenario(
        scenario_id=f"synthetic-{asset}",
        asset_id=asset,
        provenance="synthetic test documented scenario",
        unit="R",
        period_start="2024-01-01",
        period_end="2026-12-31",
        applies_to=(contract_id,),
        spread_rt_r=spread,
        slippage_side_r=0.0,
        commission_rt_r=0.0,
        financing_r=0.0,
    )


def _candidate_records(
    asset: str,
    contract_id: str,
    dates: list[date],
    *,
    gross_fn=None,
    filled_dates: set[date] | None = None,
) -> list[OrbExecutionRecord]:
    """Records do candidato: filled (tp) nas datas preenchidas, senao no_signal."""
    gross_fn = gross_fn or (lambda day: 2.0 + _jitter(day.toordinal(), spread=0.5))
    records: list[OrbExecutionRecord] = []
    for day in dates:
        if filled_dates is None or day in filled_dates:
            records.append(_record(asset, contract_id, day, gross_fn(day)))
        else:
            records.append(
                _record(asset, contract_id, day, None, status="no_signal", exit_reason=None)
            )
    return records


def _contrast(
    asset: str,
    left: str,
    right: str,
    *,
    effect: float = 0.5,
    gate_p: float = 0.01,
    p_calc: float | None = 0.001,
) -> ContrastResult:
    return ContrastResult(
        asset=asset,
        left=left,
        right=right,
        effect=effect,
        n_sessions=700,
        p_calc=p_calc,
        gate_p=gate_p,
        ci95=(0.1, 0.9) if p_calc is not None else None,
        status="calibrated" if p_calc is not None else "not_evaluable",
        flags={},
        block_counts={2024: 52, 2025: 52, 2026: 52},
        reps=1000,
    )


def _or15_contrasts(asset: str = "XAUUSD", *, mirror_gate_p: float = 0.01) -> list[ContrastResult]:
    return [
        _contrast(asset, "F1-OR15", "F0-OR15"),
        _contrast(asset, "F1-OR15", "MIRROR-F1-OR15", gate_p=mirror_gate_p),
    ]


def _gate_kwargs(**overrides):
    dates = _dates_2024_2026()
    kwargs = dict(
        asset="XAUUSD",
        contract_id="F1-OR15",
        records=_candidate_records("XAUUSD", "F1-OR15", dates),
        sessions=dates,
        contrasts=_or15_contrasts(),
        calibration_status=CALIBRATED,
        cost_scenario=_scenario(),
        flags=dict(APPROVED_FLAGS),
        reps=1000,
    )
    kwargs.update(overrides)
    return kwargs


def _mondays(year: int) -> list[date]:
    return [day for day in _year_weekdays(year) if day.weekday() == 0]


def _first_weeks(year: int, n_weeks: int) -> set[date]:
    start_monday = date(year, 1, 1) - timedelta(days=date(year, 1, 1).weekday())
    return {
        day
        for day in _year_weekdays(year)
        if (day - start_monday).days // 7 < n_weeks
    }


# ---------------------------------------------------------------------------
# paired_differences
# ---------------------------------------------------------------------------

def test_paired_differences_eligible_session_without_position_contributes_zero():
    d1, d2, d3 = date(2024, 1, 2), date(2024, 1, 3), date(2024, 1, 4)
    records = [
        _record("XAUUSD", "F1-PRE", d1, 1.0),
        _record("XAUUSD", "F0-PRE", d1, 0.5),
        # d2: elegivel sem posicao em nenhum dos dois lados -> 0
        _record("XAUUSD", "F1-PRE", d2, None, status="no_signal", exit_reason=None),
        _record("XAUUSD", "F0-PRE", d2, None, status="cancelled", exit_reason=None),
        # d3: F1 sem fill (0) x F0 preenchido (-1) -> +1
        _record("XAUUSD", "F1-PRE", d3, None, status="expired", exit_reason=None),
        _record("XAUUSD", "F0-PRE", d3, -1.0, exit_reason="sl"),
    ]
    diffs = paired_differences(records, [d1, d2, d3], "XAUUSD", "F1-PRE", "F0-PRE")
    assert diffs == [(d1, pytest.approx(0.5)), (d2, 0.0), (d3, pytest.approx(1.0))]


def test_paired_differences_same_opportunity_f0_f1_and_sign_swap():
    day = date(2024, 1, 2)
    records = [
        _record("XAUUSD", "F1-OR15", day, 2.0),
        _record("XAUUSD", "F0-OR15", day, -1.0, exit_reason="sl"),
        # Outro ativo na mesma data nunca vaza para o contraste.
        _record("GBPUSD", "F1-OR15", day, 99.0),
        _record("GBPUSD", "F0-OR15", day, 99.0),
    ]
    forward = paired_differences(records, [day], "XAUUSD", "F1-OR15", "F0-OR15")
    swapped = paired_differences(records, [day], "XAUUSD", "F0-OR15", "F1-OR15")
    assert forward == [(day, pytest.approx(3.0))]  # mesma oportunidade/sessao
    assert swapped == [(day, pytest.approx(-3.0))]


def test_paired_differences_mirror_zero_together_with_f1_without_fill():
    d1, d2 = date(2024, 1, 2), date(2024, 1, 3)
    records = [
        # d1: F1 cancelado -> espelhado suprimido (ausente) -> par zero
        _record("XAUUSD", "F1-OR15", d1, None, status="cancelled", exit_reason=None),
        _record("XAUUSD", "F1-OR15", d2, 2.0),
        _record("XAUUSD", "MIRROR-F1-OR15", d2, 0.5, exit_reason="session_close"),
    ]
    diffs = paired_differences(records, [d1, d2], "XAUUSD", "F1-OR15", "MIRROR-F1-OR15")
    assert diffs == [(d1, 0.0), (d2, pytest.approx(1.5))]


def test_paired_differences_unrated_record_raises_integrity_failure():
    day = date(2024, 1, 2)
    records = [
        _record("XAUUSD", "F1-PRE", day, None),  # filled fechado sem R: unrated
        _record("XAUUSD", "F0-PRE", day, 0.5),
    ]
    with pytest.raises(ResearchError) as excinfo:
        paired_differences(records, [day], "XAUUSD", "F1-PRE", "F0-PRE")
    assert excinfo.value.code == "integrity_failure"


@pytest.mark.parametrize(
    "bad_record",
    [
        _record("XAUUSD", "F1-PRE", date(2024, 1, 2), 0.5, exit_reason="end"),
        _record("XAUUSD", "F1-PRE", date(2024, 1, 2), None, status="open", exit_reason=None),
        _record("XAUUSD", "F0-PRE", date(2024, 1, 2), None, status="invalid", exit_reason=None),
        _record("XAUUSD", "C0-PRE", date(2024, 1, 2), None, status="invalid", exit_reason=None),
        _record("XAUUSD", "F1-PRE", date(2024, 1, 2), float("nan")),
    ],
    ids=["end", "open", "invalid_left", "invalid_other_contract", "nan_gross"],
)
def test_paired_differences_end_open_invalid_records_raise_integrity_failure(bad_record):
    day = date(2024, 1, 2)
    good = _record("XAUUSD", "F1-PRE", day, 1.0) if bad_record.contract_id != "F1-PRE" else None
    records = [r for r in (good, _record("XAUUSD", "F0-PRE", day, 0.0)) if r is not None]
    records.append(bad_record)
    with pytest.raises(ResearchError) as excinfo:
        paired_differences(records, [day], "XAUUSD", "F1-PRE", "F0-PRE")
    assert excinfo.value.code == "integrity_failure"


def test_paired_differences_missing_mirror_with_f1_fill_raises_integrity_failure():
    day = date(2024, 1, 2)
    records = [_record("XAUUSD", "F1-OR15", day, 1.0)]  # F1 filled sem espelho 1:1
    with pytest.raises(ResearchError) as excinfo:
        paired_differences(records, [day], "XAUUSD", "F1-OR15", "MIRROR-F1-OR15")
    assert excinfo.value.code == "integrity_failure"


def test_paired_differences_non_primary_common_session_is_excluded():
    ineligible_day = date(2024, 1, 2)
    eligible_day = date(2024, 1, 3)
    # OrbSession sem barras: nao e primary_common -> fora da coorte.
    sessions = [OrbSession(ineligible_day), eligible_day]
    records = [
        _record("XAUUSD", "F1-PRE", ineligible_day, 5.0),
        _record("XAUUSD", "F0-PRE", ineligible_day, 0.0),
        _record("XAUUSD", "F1-PRE", eligible_day, 1.0),
        _record("XAUUSD", "F0-PRE", eligible_day, 0.25),
    ]
    diffs = paired_differences(records, sessions, "XAUUSD", "F1-PRE", "F0-PRE")
    assert diffs == [(eligible_day, pytest.approx(0.75))]


# ---------------------------------------------------------------------------
# holm_adjust
# ---------------------------------------------------------------------------

def test_holm_adjust_known_vector():
    adjusted = holm_adjust([0.001, 0.01, 0.04, 0.2])
    assert adjusted == pytest.approx([0.004, 0.03, 0.08, 0.2])


def test_holm_adjust_permutation_invariance():
    base = [0.001, 0.01, 0.04, 0.2, 0.01]
    expected_by_value = dict()
    adjusted_base = holm_adjust(base)
    for value, adj in zip(base, adjusted_base, strict=True):
        expected_by_value.setdefault(value, set()).add(round(adj, 12))
    permuted = [0.2, 0.01, 0.001, 0.01, 0.04]
    adjusted_perm = holm_adjust(permuted)
    for value, adj in zip(permuted, adjusted_perm, strict=True):
        assert round(adj, 12) in expected_by_value[value]
    # E o vetor conhecido continua conferindo apos permutar de volta.
    assert adjusted_perm == pytest.approx([0.2, 0.04, 0.005, 0.04, 0.08])


def test_holm_adjust_family_18_with_none_entries_gate_p_one():
    p_values = [0.001] + [None] * 16 + [0.2]
    adjusted = holm_adjust(p_values)
    assert len(adjusted) == 18
    assert adjusted[0] == pytest.approx(18 * 0.001)
    # Segundo menor: max(18*0.001, 17*0.2) com teto 1.0.
    assert adjusted[-1] == pytest.approx(1.0)
    assert adjusted[1:-1] == [1.0] * 16  # nao-avaliaveis entram com gate_p=1


def test_holm_adjust_rejects_out_of_range_values():
    with pytest.raises(ResearchError):
        holm_adjust([0.01, 1.5])
    with pytest.raises(ResearchError):
        holm_adjust([float("nan")])


# ---------------------------------------------------------------------------
# run_contrasts: 18 resultados, nao-calibrado, calibrado, nao-avaliavel
# ---------------------------------------------------------------------------

def test_run_contrasts_exactly_18_results_six_assets_three_contrasts():
    records, sessions = _all_assets_corpus()
    results = run_contrasts(records, sessions, UNCALIBRATED, reps=100)
    assert len(results) == 18
    assert {result.asset for result in results} == set(ASSETS)
    assert PRIMARY_CONTRASTS == (
        ("F1-PRE", "F0-PRE"),
        ("F1-OR15", "F0-OR15"),
        ("F1-OR15", "MIRROR-F1-OR15"),
    )
    for asset in ASSETS:
        owned = [r for r in results if r.asset == asset]
        assert [(r.left, r.right) for r in owned] == list(PRIMARY_CONTRASTS)
    expected_ids = {
        f"{asset}|{left}-{right}_gross_sl-first_ht"
        for asset in ASSETS
        for left, right in PRIMARY_CONTRASTS
    }
    assert {f"{r.asset}|{r.statistic_id}" for r in results} == expected_ids
    for result in results:
        assert result.statistic_id.endswith("_gross_sl-first_ht")


def test_run_contrasts_uncalibrated_publishes_gross_effects_without_inference():
    records, sessions = _all_assets_corpus()
    results = run_contrasts(records, sessions, UNCALIBRATED, reps=100)
    expected_n = len(_dates_2024_2026())
    for result in results:
        assert result.status == "uncalibrated_bootstrap"
        assert result.p_calc is None
        assert result.gate_p == 1.0
        assert result.ci95 is None
        assert result.effect is not None and result.effect > 0  # efeito bruto publicado
        assert result.n_sessions == expected_n


def test_run_contrasts_calibrated_publishes_pcalc_holm_gate_and_combined_ci():
    records, sessions = _all_assets_corpus()
    results = run_contrasts(records, sessions, CALIBRATED, reps=1000)
    assert len(results) == 18
    for result in results:
        assert result.status == "calibrated"
        assert result.p_calc is not None
        assert result.gate_p is not None and 0.0 <= result.gate_p <= 1.0
        assert result.ci95 is not None
        assert result.ci95[0] <= result.ci95[1]
    xau_pre = next(
        r for r in results if r.asset == "XAUUSD" and (r.left, r.right) == ("F1-PRE", "F0-PRE")
    )
    assert xau_pre.effect > 0
    assert xau_pre.gate_p < 0.05  # Holm global sobre os 18
    assert xau_pre.ci95[0] > 0


def test_run_contrasts_non_evaluable_hypothesis_gate_p_one_in_holm_family():
    dates = _weekdays(date(2026, 1, 5), date(2026, 1, 16))  # 2 semanas -> 1 bloco
    records, sessions = _all_assets_corpus(dates)
    results = run_contrasts(records, sessions, CALIBRATED, reps=100)
    assert len(results) == 18
    for result in results:
        assert result.status == "not_evaluable"
        assert result.p_calc is None
        assert result.gate_p == 1.0
        assert result.ci95 is None
        assert result.flags["insufficient_blocks"] is True


# ---------------------------------------------------------------------------
# ci_net_2026
# ---------------------------------------------------------------------------

def test_ci_net_2026_gross_only_without_documented_cost_is_null():
    dates_2026 = _year_weekdays(2026)
    records = _candidate_records("XAUUSD", "F1-OR15", dates_2026)
    result = ci_net_2026(
        records, dates_2026, "XAUUSD", "F1-OR15", None, CALIBRATED, reps=200
    )
    assert isinstance(result, CiNet2026Result)
    assert result.ci is None
    assert result.statistic_id == "F1-OR15_net2026_r_ht"
    assert any("documented" in reason for reason in result.reasons)


def test_ci_net_2026_small_block_count_when_b2026_is_12():
    start = date(2026, 1, 5)  # segunda-feira
    dates_2026 = _weekdays(start, start + timedelta(weeks=48) - timedelta(days=1))
    records = _candidate_records("XAUUSD", "F1-OR15", dates_2026)
    result = ci_net_2026(
        records, dates_2026, "XAUUSD", "F1-OR15", _scenario(), CALIBRATED, reps=200
    )
    assert result.ci is None
    assert result.b_2026 == 12
    assert result.flags["small_block_count"] is True


def test_ci_net_2026_calibrated_documented_lower_bound_positive():
    dates_2026 = _year_weekdays(2026)
    records = _candidate_records("XAUUSD", "F1-OR15", dates_2026)
    result = ci_net_2026(
        records, dates_2026, "XAUUSD", "F1-OR15", _scenario(), CALIBRATED, reps=1000
    )
    assert result.ci is not None
    assert result.ci[0] > 0
    assert result.b_2026 >= 13
    assert dict(result.flags) == {
        "insufficient_blocks": False,
        "small_block_count": False,
        "degenerate_variance": False,
    }


def test_ci_net_2026_uncalibrated_is_null_without_relaxation():
    dates_2026 = _year_weekdays(2026)
    records = _candidate_records("XAUUSD", "F1-OR15", dates_2026)
    result = ci_net_2026(
        records, dates_2026, "XAUUSD", "F1-OR15", _scenario(), UNCALIBRATED, reps=200
    )
    assert result.ci is None
    assert any("uncalibrated" in reason for reason in result.reasons)


# ---------------------------------------------------------------------------
# candidate_gate: promovido completo + um criterio quebrado por vez
# ---------------------------------------------------------------------------

def test_candidate_gate_promoted_true_complete_synthetic_scenario():
    result = candidate_gate(**_gate_kwargs())
    assert isinstance(result, CandidateGateResult)
    assert result.promoted is True
    assert result.reasons == ()
    assert all(result.criteria.values())
    assert result.closed_trades_out_dev >= 100
    assert result.closed_trades_2026 >= 30
    assert result.distinct_weeks >= 30
    assert result.net_base_mean > 0
    assert result.net_stress_mean > 0
    assert result.windows_positive >= 2
    assert result.ci_net_2026 is not None and result.ci_net_2026[0] > 0


def test_candidate_gate_pre_candidate_promoted_with_single_contrast():
    dates = _dates_2024_2026()
    result = candidate_gate(
        **_gate_kwargs(
            contract_id="F1-PRE",
            records=_candidate_records("XAUUSD", "F1-PRE", dates),
            contrasts=[_contrast("XAUUSD", "F1-PRE", "F0-PRE")],
            cost_scenario=_scenario(contract_id="F1-PRE"),
        )
    )
    assert result.criteria["primary_mapping_favorable"] is True
    assert result.promoted is True


def test_candidate_gate_insufficient_trades_not_promoted():
    # 55 trades no total (<100), mas >=30 em 2026, >=30 semanas e janelas
    # positivas: so o criterio de total de trades quebra.
    filled = set(_mondays(2024)[::5][:10]) | set(_mondays(2025)[::5][:10]) | set(_mondays(2026)[:35])
    result = candidate_gate(
        **_gate_kwargs(
            records=_candidate_records(
                "XAUUSD",
                "F1-OR15",
                _dates_2024_2026(),
                filled_dates=filled,
                gross_fn=lambda day: 6.0 + _jitter(day.toordinal(), spread=0.5),
            )
        )
    )
    assert result.promoted is False
    assert result.criteria["closed_trades_out_dev_ge_100"] is False
    assert result.closed_trades_out_dev == 55
    assert result.reasons


def test_candidate_gate_insufficient_2026_trades_not_promoted():
    filled = set(_year_weekdays(2024)) | set(_year_weekdays(2025)) | set(_mondays(2026)[:29])
    result = candidate_gate(
        **_gate_kwargs(
            records=_candidate_records(
                "XAUUSD",
                "F1-OR15",
                _dates_2024_2026(),
                filled_dates=filled,
                gross_fn=lambda day: (6.0 if day.year == 2026 else 2.0)
                + _jitter(day.toordinal(), spread=0.5),
            )
        )
    )
    assert result.promoted is False
    assert result.criteria["closed_trades_2026_ge_30"] is False
    assert result.closed_trades_2026 == 29


def test_candidate_gate_insufficient_distinct_weeks_not_promoted():
    filled = _first_weeks(2024, 9) | _first_weeks(2025, 9) | _first_weeks(2026, 9)
    result = candidate_gate(
        **_gate_kwargs(
            records=_candidate_records(
                "XAUUSD", "F1-OR15", _dates_2024_2026(), filled_dates=filled
            )
        )
    )
    assert result.promoted is False
    assert result.criteria["distinct_weeks_ge_30"] is False
    assert result.distinct_weeks == 27


def test_candidate_gate_stress_nonpositive_not_promoted():
    # Base positivo com IC 2026 > 0; no stress 2x o custo come o bruto.
    result = candidate_gate(
        **_gate_kwargs(
            records=_candidate_records(
                "XAUUSD",
                "F1-OR15",
                _dates_2024_2026(),
                gross_fn=lambda day: 1.0 + _jitter(day.toordinal(), spread=0.2),
            ),
            cost_scenario=_scenario(spread=0.6),
        )
    )
    assert result.promoted is False
    assert result.criteria["net_base_positive"] is True
    assert result.criteria["net_stress2x_positive"] is False
    assert result.net_stress_mean <= 0


def test_candidate_gate_only_one_positive_window_not_promoted():
    def gross(day: date) -> float:
        base = 3.0 if day.year == 2026 else 0.05
        return base + _jitter(day.toordinal(), spread=0.4)

    result = candidate_gate(
        **_gate_kwargs(
            records=_candidate_records("XAUUSD", "F1-OR15", _dates_2024_2026(), gross_fn=gross)
        )
    )
    assert result.promoted is False
    assert result.criteria["net_per_session_positive_windows_ge_2"] is False
    assert result.windows_positive == 1
    assert result.criteria["net_base_positive"] is True
    assert result.criteria["net_stress2x_positive"] is True


def test_candidate_gate_or15_only_one_favorable_contrast_not_promoted():
    # Holm >= 0.05 no contraste contra o espelhado: mapeamento OR15 exige ambos.
    result = candidate_gate(**_gate_kwargs(contrasts=_or15_contrasts(mirror_gate_p=0.2)))
    assert result.promoted is False
    assert result.criteria["primary_mapping_favorable"] is False


def test_candidate_gate_or15_negative_effect_contrast_not_promoted():
    contrasts = [
        _contrast("XAUUSD", "F1-OR15", "F0-OR15"),
        _contrast("XAUUSD", "F1-OR15", "MIRROR-F1-OR15", effect=-0.3, gate_p=0.01),
    ]
    result = candidate_gate(**_gate_kwargs(contrasts=contrasts))
    assert result.promoted is False
    assert result.criteria["primary_mapping_favorable"] is False


def test_candidate_gate_calendar_unverified_presence_required():
    flags = {key: value for key, value in APPROVED_FLAGS.items() if key != "calendar_unverified"}
    result = candidate_gate(**_gate_kwargs(flags=flags))
    assert result.promoted is False
    assert result.criteria["calendar_unverified_present"] is False


def test_candidate_gate_uncalibrated_never_promoted():
    result = candidate_gate(**_gate_kwargs(calibration_status=UNCALIBRATED))
    assert result.promoted is False
    assert result.criteria["calibration_calibrated"] is False
    assert result.ci_net_2026 is None


def test_candidate_gate_without_documented_cost_not_promoted_and_ci_null():
    result = candidate_gate(**_gate_kwargs(cost_scenario=None))
    assert result.promoted is False
    assert result.criteria["documented_net_base"] is False
    assert result.criteria["ci_net_2026_lower_positive"] is False
    assert result.ci_net_2026 is None


def test_candidate_gate_b2026_12_small_block_count_economic_gate_false():
    start_2026 = date(2026, 1, 5)
    dates_2026 = _weekdays(start_2026, start_2026 + timedelta(weeks=48) - timedelta(days=1))
    dates = _year_weekdays(2024) + _year_weekdays(2025) + dates_2026
    result = candidate_gate(
        **_gate_kwargs(
            records=_candidate_records("XAUUSD", "F1-OR15", dates), sessions=dates
        )
    )
    assert result.promoted is False
    assert result.b_2026 == 12
    assert result.ci_net_2026_flags["small_block_count"] is True
    assert result.criteria["ci_net_2026_lower_positive"] is False


def test_candidate_gate_unapproved_causality_not_promoted():
    flags = dict(APPROVED_FLAGS, causality_approved=False)
    result = candidate_gate(**_gate_kwargs(flags=flags))
    assert result.promoted is False
    assert result.criteria["causality_approved"] is False


def test_run_contrasts_and_gate_reject_us100_asset():
    with pytest.raises(ResearchError):
        run_contrasts([], {}, CALIBRATED, assets=("US100",), reps=10)
    with pytest.raises(ResearchError):
        paired_differences([], [date(2024, 1, 2)], "US100", "F1-PRE", "F0-PRE")


# ---------------------------------------------------------------------------
# FIX Task 9 (evaluation): fabricacao de gate, periodo parcial, integridade
# ---------------------------------------------------------------------------

def test_contrast_result_uncalibrated_fabricated_gate_p_below_one_rejected():
    with pytest.raises(ResearchError):
        ContrastResult(
            asset="XAUUSD",
            left="F1-OR15",
            right="F0-OR15",
            effect=0.5,
            n_sessions=700,
            p_calc=None,
            gate_p=0.001,
            ci95=None,
            status="uncalibrated_bootstrap",
            flags={},
            block_counts={2026: 52},
            reps=100,
        )
    # Controle positivo: uncalibrated consistente (gate_p=1.0) constroi.
    ok = ContrastResult(
        asset="XAUUSD",
        left="F1-OR15",
        right="F0-OR15",
        effect=0.5,
        n_sessions=700,
        p_calc=None,
        gate_p=1.0,
        ci95=None,
        status="uncalibrated_bootstrap",
        flags={},
        block_counts={2026: 52},
        reps=100,
    )
    assert ok.gate_p == 1.0
    assert ok.p_calc is None
    assert ok.ci95 is None


def test_candidate_gate_dict_contrasts_without_status_or_pcalc_do_not_promote():
    dict_contrasts = [
        {
            "asset": "XAUUSD",
            "left": "F1-OR15",
            "right": "F0-OR15",
            "effect": 0.5,
            "gate_p": 0.001,
        },
        {
            "asset": "XAUUSD",
            "left": "F1-OR15",
            "right": "MIRROR-F1-OR15",
            "effect": 0.5,
            "gate_p": 0.001,
        },
    ]
    result = candidate_gate(**_gate_kwargs(contrasts=dict_contrasts, reps=200))
    assert result.promoted is False
    assert result.criteria["primary_mapping_favorable"] is False


def test_ci_net_2026_partial_cost_scenario_period_is_null_with_named_reason():
    dates_2026 = _year_weekdays(2026)
    records = _candidate_records("XAUUSD", "F1-OR15", dates_2026)
    scenario = DocumentedCostScenario(
        scenario_id="synthetic-partial-2026h1",
        asset_id="XAUUSD",
        provenance="synthetic test partial-period scenario",
        unit="R",
        period_start="2024-01-01",
        period_end="2026-06-30",
        applies_to=("F1-OR15",),
        spread_rt_r=0.1,
        slippage_side_r=0.0,
        commission_rt_r=0.0,
        financing_r=0.0,
    )
    result = ci_net_2026(
        records, dates_2026, "XAUUSD", "F1-OR15", scenario, CALIBRATED, reps=200
    )
    assert result.ci is None
    assert result.status == "null"
    assert any("cost_scenario_period_partial" in reason for reason in result.reasons)


@pytest.mark.parametrize("bad_status", ["unrated", "invalid"])
def test_ci_net_2026_duplicate_unrated_invalid_candidate_raises_integrity_failure(bad_status):
    dates_2026 = _year_weekdays(2026)
    records = _candidate_records("XAUUSD", "F1-OR15", dates_2026) + [
        _record(
            "XAUUSD", "F1-OR15", dates_2026[0], None, status=bad_status, exit_reason=None
        )
    ]
    with pytest.raises(ResearchError) as excinfo:
        ci_net_2026(
            records, dates_2026, "XAUUSD", "F1-OR15", _scenario(), CALIBRATED, reps=200
        )
    assert excinfo.value.code == "integrity_failure"


@pytest.mark.parametrize("bad_status", ["unrated", "invalid"])
def test_candidate_gate_duplicate_unrated_invalid_candidate_raises_integrity_failure(bad_status):
    dates = _dates_2024_2026()
    records = _candidate_records("XAUUSD", "F1-OR15", dates) + [
        _record("XAUUSD", "F1-OR15", dates[0], None, status=bad_status, exit_reason=None)
    ]
    with pytest.raises(ResearchError) as excinfo:
        candidate_gate(**_gate_kwargs(records=records, reps=200))
    assert excinfo.value.code == "integrity_failure"


def test_paired_differences_mirror_present_not_filled_with_f1_fill_raises_integrity_failure():
    day = date(2024, 1, 2)
    records = [
        _record("XAUUSD", "F1-OR15", day, 1.0),
        _record(
            "XAUUSD", "MIRROR-F1-OR15", day, None, status="cancelled", exit_reason=None
        ),
    ]
    with pytest.raises(ResearchError) as excinfo:
        paired_differences(records, [day], "XAUUSD", "F1-OR15", "MIRROR-F1-OR15")
    assert excinfo.value.code == "integrity_failure"


def test_candidate_gate_result_empty_criteria_promoted_true_rejected():
    with pytest.raises(ResearchError):
        CandidateGateResult(
            asset="XAUUSD", contract_id="F1-OR15", promoted=True, criteria={}
        )
    # Controle: criterios vazios so sao validos com promoted=False (default).
    ok = CandidateGateResult(
        asset="XAUUSD", contract_id="F1-OR15", promoted=False, criteria={}
    )
    assert ok.promoted is False


# ---------------------------------------------------------------------------
# R4: sensibilidades descritivas HT/PPS de 1 e 8 semanas
# ---------------------------------------------------------------------------


def test_contrast_sensitivities_uncalibrated_has_72_rows_and_never_bootstraps(monkeypatch):
    records, sessions = _all_assets_corpus()

    def bootstrap_must_not_run(*args, **kwargs):
        raise AssertionError("uncalibrated sensitivity must not run bootstrap replicates")

    monkeypatch.setattr(evaluation, "_bootstrap_ci95", bootstrap_must_not_run)
    monkeypatch.setattr(evaluation, "pps_replicates", bootstrap_must_not_run, raising=False)
    results = evaluation.contrast_sensitivities(
        records, sessions, UNCALIBRATED, reps=3
    )

    expected = {
        (asset, left, right, block_weeks, scheme)
        for asset in ASSETS
        for left, right in PRIMARY_CONTRASTS
        for block_weeks in (1, 8)
        for scheme in ("ht", "pps")
    }
    assert len(results) == 72
    assert {
        (r["asset"], r["left"], r["right"], r["block_weeks"], r["scheme"])
        for r in results
    } == expected
    for result in results:
        assert result["role"] == "descriptive_sensitivity"
        assert result["status"] == "uncalibrated_bootstrap"
        assert result["ci95"] is None
        assert result["effect"] is not None
        assert result["n_sessions"] == len(_dates_2024_2026())
        assert result["reps"] == 3
        assert result["statistic_id"].endswith(f"_gross_sl-first_{result['scheme']}")
        assert set(result["flags"]) == {
            "insufficient_blocks", "small_block_count", "degenerate_variance"
        }
        assert "gate_p" not in result
        assert "p_calc" not in result


def test_contrast_sensitivities_calibrated_valid_blocks_distinguish_ht_and_pps():
    start = date(2026, 1, 5)
    dates = [
        start + timedelta(weeks=week, days=weekday)
        for week in range(14)
        for weekday in range(1 + week % 3)
    ]
    records = _corpus_for_asset("XAUUSD", 0, dates)
    results = evaluation.contrast_sensitivities(
        records,
        {"XAUUSD": dates},
        CALIBRATED,
        assets=("XAUUSD",),
        years=(2026,),
        reps=200,
    )

    assert len(results) == 12
    valid = [r for r in results if r["block_weeks"] == 1]
    assert len(valid) == 6
    assert all(r["status"] == "calibrated" and r["ci95"] is not None for r in valid)
    assert all(not any(r["flags"].values()) for r in valid)
    for left, right in PRIMARY_CONTRASTS:
        pair = {
            r["scheme"]: r
            for r in valid
            if (r["left"], r["right"]) == (left, right)
        }
        assert pair["ht"]["effect"] == pytest.approx(pair["pps"]["effect"])
        assert pair["ht"]["ci95"] != pair["pps"]["ci95"]
        assert "gate_p" not in pair["ht"]
        assert "p_calc" not in pair["pps"]

    blocked = [r for r in results if r["block_weeks"] == 8]
    assert len(blocked) == 6
    assert all(r["status"] == "not_evaluable" and r["ci95"] is None for r in blocked)
    assert all(r["flags"]["small_block_count"] for r in blocked)


def test_contrast_sensitivities_pps_constant_replicates_fail_closed():
    start = date(2026, 1, 5)
    dates = [start + timedelta(weeks=week) for week in range(13)]
    dates.append(dates[-1] + timedelta(days=1))
    records = []
    for day in dates:
        for contract_id, gross_r in (
            ("F0-PRE", 0.0),
            ("F1-PRE", 1.0),
            ("F0-OR15", 0.0),
            ("F1-OR15", 1.0),
            ("MIRROR-F1-OR15", 0.0),
        ):
            records.append(_record("XAUUSD", contract_id, day, gross_r))

    results = evaluation.contrast_sensitivities(
        records,
        {"XAUUSD": dates},
        CALIBRATED,
        assets=("XAUUSD",),
        years=(2026,),
        reps=64,
    )
    valid = [r for r in results if r["block_weeks"] == 1]
    assert len(valid) == 6
    for result in valid:
        if result["scheme"] == "ht":
            assert result["status"] == "calibrated"
            assert result["ci95"] is not None
            assert not result["flags"]["degenerate_variance"]
        else:
            assert result["status"] == "not_evaluable"
            assert result["ci95"] is None
            assert result["flags"]["degenerate_variance"]
        assert result["statistic_id"].endswith(f"_gross_sl-first_{result['scheme']}")


def test_contrast_sensitivities_pps_uses_block_means_for_degeneracy():
    start = date(2026, 1, 5)
    dates = [start + timedelta(weeks=week) for week in range(13)]
    dates.append(dates[-1] + timedelta(days=1))
    records = []
    for index, day in enumerate(dates):
        difference = 2.0 if index < 12 else 1.0
        for contract_id, gross_r in (
            ("F0-PRE", 0.0),
            ("F1-PRE", difference),
            ("F0-OR15", 0.0),
            ("F1-OR15", difference),
            ("MIRROR-F1-OR15", 0.0),
        ):
            records.append(_record("XAUUSD", contract_id, day, gross_r))

    results = evaluation.contrast_sensitivities(
        records,
        {"XAUUSD": dates},
        CALIBRATED,
        assets=("XAUUSD",),
        years=(2026,),
        reps=64,
    )
    valid = [r for r in results if r["block_weeks"] == 1]
    assert len(valid) == 6
    for result in valid:
        if result["scheme"] == "ht":
            assert result["status"] == "not_evaluable"
            assert result["ci95"] is None
            assert result["flags"]["degenerate_variance"]
        else:
            assert result["status"] == "calibrated"
            assert result["ci95"] is not None
            assert not result["flags"]["degenerate_variance"]
