"""Task 8 (plano G1-G3): calibracao sintetica com cobertura dual.

Sintetico apenas: nenhum CSV/export real, nenhum P&L real, nenhum default
5000x2000 na suite. Cobre `evaluate_calibration` pura (falha so-combinada
=> `uncalibrated_bootstrap`; so-anual e so-tipoI idem; B=5 fora da
aceitacao), `run_calibration` pequeno semeado (estrutura/seeds/flags, SEM
asseverar faixas empiricas) e o gerador sintetico (determinismo + AR(1)).
"""
from __future__ import annotations

import hashlib
from copy import deepcopy

import numpy as np
import pytest

from services.orb_research import calibration as calibration_module
from services.orb_research.bootstrap import BootstrapOutcome, derive_seed, make_generator
from services.orb_research.calibration import (
    evaluate_calibration,
    generate_blocks,
    run_calibration,
)
from services.research.contracts import ResearchError


def _entry(
    *,
    type1: float = 0.05,
    coverage_combined: float = 0.95,
    coverage_annual: float = 0.95,
    small_block_count: bool = False,
    ext_reps: int = 5000,
    valid_type1: int | None = None,
    valid_coverage_combined: int | None = None,
    valid_coverage_annual: int | None = None,
) -> dict:
    entry = {
        "type1": type1,
        "coverage_combined": coverage_combined,
        "coverage_annual": coverage_annual,
        "ext_reps": ext_reps,
        "int_reps": 2000,
        "small_block_count": small_block_count,
    }
    if valid_type1 is not None:
        entry["valid_type1"] = valid_type1
    if valid_coverage_combined is not None:
        entry["valid_coverage_combined"] = valid_coverage_combined
    if valid_coverage_annual is not None:
        entry["valid_coverage_annual"] = valid_coverage_annual
    return entry


def _passing_metrics() -> dict:
    return {
        "iid": {13: _entry(), 26: _entry()},
        "ar1_0.5": {13: _entry()},
        "heteroskedastic": {13: _entry()},
        "student_t3": {13: _entry()},
    }


def _complete_calibration_payload() -> dict:
    metrics = {}
    for scenario in calibration_module.SCENARIOS:
        metrics[scenario] = {}
        for blocks in (5, 13, 26, 52):
            metrics[scenario][str(blocks)] = _entry(
                small_block_count=blocks == 5,
                valid_type1=5000,
                valid_coverage_combined=5000,
                valid_coverage_annual=5000,
            )
    return {
        "ext_reps": 5000,
        "int_reps": 2000,
        "block_counts": [5, 13, 26, 52],
        "scenarios": list(calibration_module.SCENARIOS),
        "seed_namespace": "4004",
        "status": {"status": "calibrated", "reasons": []},
        "metrics_by_scenario": metrics,
    }


def _assert_valid_calibration_status(payload):
    return calibration_module.calibration_status_from_report(
        payload,
        ext_reps=5000,
        int_reps=2000,
        seed_namespace=4004,
    )


# ---------------------------------------------------------------------------
# (a) evaluate_calibration: pura, deterministica, com metricas artesanais
# ---------------------------------------------------------------------------

def test_evaluate_calibration_pass_all_is_calibrated():
    status = evaluate_calibration(_passing_metrics())
    assert status.status == "calibrated"
    assert status.calibrated is True
    assert status.reasons == ()


def test_evaluate_calibration_fails_only_combined_coverage():
    metrics = _passing_metrics()
    metrics["iid"][13] = _entry(coverage_combined=0.90)
    status = evaluate_calibration(metrics)
    assert status.status == "uncalibrated_bootstrap"
    assert status.calibrated is False
    assert status.reasons
    assert all("iid" in reason for reason in status.reasons)
    assert any("coverage_combined" in reason for reason in status.reasons)
    assert all("coverage_annual" not in reason for reason in status.reasons)
    assert all("type1" not in reason for reason in status.reasons)


def test_evaluate_calibration_fails_only_annual_coverage():
    metrics = _passing_metrics()
    metrics["heteroskedastic"][13] = _entry(coverage_annual=0.90)
    status = evaluate_calibration(metrics)
    assert status.status == "uncalibrated_bootstrap"
    assert status.calibrated is False
    assert status.reasons
    assert all("heteroskedastic" in reason for reason in status.reasons)
    assert any("coverage_annual" in reason for reason in status.reasons)
    assert all("coverage_combined" not in reason for reason in status.reasons)
    assert all("type1" not in reason for reason in status.reasons)


def test_evaluate_calibration_fails_only_type1():
    metrics = _passing_metrics()
    metrics["student_t3"][13] = _entry(type1=0.10)
    status = evaluate_calibration(metrics)
    assert status.status == "uncalibrated_bootstrap"
    assert status.calibrated is False
    assert status.reasons
    assert all("student_t3" in reason for reason in status.reasons)
    assert any("type1" in reason for reason in status.reasons)
    assert all("coverage_combined" not in reason for reason in status.reasons)
    assert all("coverage_annual" not in reason for reason in status.reasons)


def test_evaluate_calibration_b5_outside_acceptance_when_b13_passes():
    # B=5 falhando em tudo, mas B>=13 passando => calibrated; B=5 fica
    # apenas com `small_block_count`, fora da aceitacao (sem afrouxar B=13).
    metrics = {
        "iid": {
            5: _entry(
                type1=0.50,
                coverage_combined=0.50,
                coverage_annual=0.50,
                small_block_count=True,
            ),
            13: _entry(),
        }
    }
    status = evaluate_calibration(metrics)
    assert status.status == "calibrated"
    assert status.calibrated is True
    assert status.reasons == ()


@pytest.mark.parametrize(
    "entry",
    [
        _entry(type1=0.03, coverage_combined=0.93, coverage_annual=0.97),
        _entry(type1=0.07, coverage_combined=0.97, coverage_annual=0.93),
    ],
)
def test_evaluate_calibration_inclusive_bounds_pass(entry):
    status = evaluate_calibration({"iid": {13: entry}})
    assert status.status == "calibrated"
    assert status.reasons == ()


@pytest.mark.parametrize(
    "metric,valid_name",
    [
        ("type1", "valid_type1"),
        ("coverage_combined", "valid_coverage_combined"),
        ("coverage_annual", "valid_coverage_annual"),
    ],
)
def test_evaluate_calibration_valid_mismatch_is_missing_even_in_range(metric, valid_name):
    # Razao dentro da faixa nao salva denominador incompleto: valid=1 com
    # ext_reps=5000 (probe do reviewer) => metrica tratada como missing.
    metrics = _passing_metrics()
    metrics["iid"][13] = _entry(ext_reps=5000, **{valid_name: 1})
    status = evaluate_calibration(metrics)
    assert status.status == "uncalibrated_bootstrap"
    assert status.calibrated is False
    assert any(
        "iid" in reason and "B=13" in reason and metric in reason and "missing" in reason
        for reason in status.reasons
    )


@pytest.mark.parametrize(
    "metric,bad_value",
    [
        ("type1", float("nan")),
        ("coverage_combined", "0.95"),
        ("coverage_annual", True),
        ("type1", False),
    ],
)
def test_evaluate_calibration_invalid_metric_is_named_uncalibrated(metric, bad_value):
    # NaN/string/bool => razao nomeada uncalibrated, nunca ResearchError.
    metrics = _passing_metrics()
    metrics["iid"][13] = _entry(**{metric: bad_value})
    status = evaluate_calibration(metrics)
    assert status.status == "uncalibrated_bootstrap"
    assert status.calibrated is False
    assert any(
        "iid" in reason and "B=13" in reason and metric in reason
        for reason in status.reasons
    )


# ---------------------------------------------------------------------------
# (b) status salvo: calibrated somente com protocolo completo recomputado
# ---------------------------------------------------------------------------


def test_calibration_status_rejects_bare_calibrated_claim():
    with pytest.raises(ResearchError) as excinfo:
        _assert_valid_calibration_status({"status": "calibrated"})
    assert excinfo.value.code == "invalid_calibration_report"


def test_calibration_status_rejects_calibrated_smoke():
    payload = {
        "status": {"status": "calibrated", "reasons": []},
        "ext_reps": 2,
        "int_reps": 5,
        "block_counts": [13],
        "scenarios": ["iid"],
        "seed_namespace": "4004",
        "metrics_by_scenario": {"iid": {"13": _entry(ext_reps=2)}},
    }
    with pytest.raises(ResearchError) as excinfo:
        calibration_module.calibration_status_from_report(
            payload,
            ext_reps=2,
            int_reps=5,
            seed_namespace=4004,
        )
    assert excinfo.value.code == "invalid_calibration_report"


def test_calibration_status_recomputes_and_rejects_out_of_range_metrics():
    payload = _complete_calibration_payload()
    payload["metrics_by_scenario"]["iid"]["13"]["type1"] = 0.10
    with pytest.raises(ResearchError) as excinfo:
        _assert_valid_calibration_status(payload)
    assert excinfo.value.code == "invalid_calibration_report"
    assert "type1" in excinfo.value.message


def test_calibration_status_accepts_complete_handcrafted_protocol():
    status = _assert_valid_calibration_status(_complete_calibration_payload())
    assert status.status == "calibrated"
    assert status.reasons == ()


def test_calibration_status_keeps_uncalibrated_smoke_descriptive():
    status = calibration_module.calibration_status_from_report(
        {
            "status": "uncalibrated_bootstrap",
            "reasons": ["synthetic smoke: dual coverage not approved"],
            "ext_reps": 2,
            "int_reps": 5,
        },
        ext_reps=5000,
        int_reps=2000,
        seed_namespace=4004,
    )
    assert status.status == "uncalibrated_bootstrap"
    assert status.reasons == ("synthetic smoke: dual coverage not approved",)


@pytest.mark.parametrize(
    "field,bad_value",
    [
        ("ext_reps", 4999),
        ("int_reps", 1999),
        ("seed_namespace", "4005"),
        ("scenarios", ["iid", "ar1_0.5", "heteroskedastic"]),
        ("block_counts", [13, 26, 52]),
    ],
)
def test_calibration_status_rejects_protocol_config_mismatch(field, bad_value):
    payload = _complete_calibration_payload()
    payload[field] = bad_value
    with pytest.raises(ResearchError) as excinfo:
        _assert_valid_calibration_status(payload)
    assert excinfo.value.code == "invalid_calibration_report"
    assert field in excinfo.value.message


@pytest.mark.parametrize("mutation", ["missing_scenario", "extra_scenario", "missing_block", "extra_block"])
def test_calibration_status_requires_exact_metrics_coverage(mutation):
    payload = _complete_calibration_payload()
    metrics = payload["metrics_by_scenario"]
    if mutation == "missing_scenario":
        del metrics["iid"]
    elif mutation == "extra_scenario":
        metrics["unexpected"] = deepcopy(metrics["iid"])
    elif mutation == "missing_block":
        del metrics["iid"]["5"]
    else:
        metrics["iid"]["104"] = deepcopy(metrics["iid"]["52"])
    with pytest.raises(ResearchError) as excinfo:
        _assert_valid_calibration_status(payload)
    assert excinfo.value.code == "invalid_calibration_report"
    assert "metrics_by_scenario" in excinfo.value.message


@pytest.mark.parametrize(
    "field,bad_value",
    [
        ("valid_type1", 4999),
        ("valid_coverage_combined", None),
        ("valid_coverage_annual", 4999),
        ("ext_reps", 4999),
        ("int_reps", 1999),
    ],
)
def test_calibration_status_rejects_incomplete_or_mismatched_metric_entry(field, bad_value):
    payload = _complete_calibration_payload()
    entry = payload["metrics_by_scenario"]["iid"]["13"]
    if bad_value is None:
        del entry[field]
    else:
        entry[field] = bad_value
    with pytest.raises(ResearchError) as excinfo:
        _assert_valid_calibration_status(payload)
    assert excinfo.value.code == "invalid_calibration_report"


# ---------------------------------------------------------------------------
# (c) run_calibration pequeno semeado: estrutura/seeds/flags apenas
# (SEM asseverar faixas empiricas em amostra pequena)
# ---------------------------------------------------------------------------

def test_run_calibration_small_seeded_structure_seeds_and_flags():
    report = run_calibration(
        ext_reps=30,
        int_reps=100,
        block_counts=(5, 13),
        scenarios=("iid",),
    )
    assert report.ext_reps == 30
    assert report.int_reps == 100
    assert tuple(report.block_counts) == (5, 13)
    assert tuple(report.scenarios) == ("iid",)
    assert set(report.metrics_by_scenario) == {"iid"}
    assert set(report.metrics_by_scenario["iid"]) == {5, 13}

    entry13 = report.metrics_by_scenario["iid"][13]
    assert entry13["ext_reps"] == 30
    assert entry13["int_reps"] == 100
    assert entry13["small_block_count"] is False
    # Apenas estrutura (0..1 ou None); nenhuma faixa empirica de aceitacao.
    for name in ("type1", "coverage_combined", "coverage_annual"):
        value = entry13[name]
        assert value is None or 0.0 <= float(value) <= 1.0

    entry5 = report.metrics_by_scenario["iid"][5]
    assert entry5["small_block_count"] is True
    assert entry5["ext_reps"] == 30
    assert entry5["int_reps"] == 100
    # B=5 bloqueado em todos os experimentos: metricas (e hits) sao None.
    assert entry5["type1"] is None
    assert entry5["coverage_combined"] is None
    assert entry5["coverage_annual"] is None
    assert entry5["valid_type1"] == 0
    assert entry5["valid_coverage_combined"] == 0
    assert entry5["valid_coverage_annual"] == 0
    assert entry5["type1_rejections"] is None
    assert entry5["coverage_combined_hits"] is None
    assert entry5["coverage_annual_hits"] is None

    # Seeds registradas derivaveis: recomputa derive_seed de uma chave
    # registrada e confere chave, seed e digest contra o template do plano.
    assert set(report.seed_keys["iid"]) == {"ci", "ci_net_2026", "null_p"}
    for purpose in ("ci", "ci_net_2026", "null_p"):
        assert len(report.seed_keys["iid"][purpose]) == 30

    assert report.seed_keys["iid"]["ci_net_2026"][0] == (
        "4004|SYNTHETIC-CAL|iid-ext0|calext_iid_r_ht|4|ci_net_2026"
    )
    key = report.seed_keys["iid"]["ci"][0]
    expected_key = "4004|SYNTHETIC-CAL|iid-ext0|calext_iid_r_ht|4|ci"
    assert key == expected_key
    # Recompute manual independente: SHA-256 -> primeiros 16 bytes big-endian.
    expected_digest = hashlib.sha256(expected_key.encode("ascii")).digest()
    expected_seed = int.from_bytes(expected_digest[:16], "big", signed=False)
    seed, digest, ascii_key = derive_seed(key)
    assert ascii_key == expected_key
    assert seed == expected_seed
    assert digest == expected_digest

    last_null_key = report.seed_keys["iid"]["null_p"][29]
    expected_null_key = "4004|SYNTHETIC-CAL|iid-ext29|calext_iid_r_ht|4|null_p"
    assert last_null_key == expected_null_key
    expected_null_digest = hashlib.sha256(expected_null_key.encode("ascii")).digest()
    expected_null_seed = int.from_bytes(expected_null_digest[:16], "big", signed=False)
    null_seed, null_digest, _ascii = derive_seed(last_null_key)
    assert null_seed == expected_null_seed
    assert null_digest == expected_null_digest

    # O status do relatorio e exatamente evaluate_calibration(metricas),
    # sem asseverar aqui se a amostra pequena passa nas faixas.
    assert report.status == evaluate_calibration(report.metrics_by_scenario)
    assert report.status.status in {"calibrated", "uncalibrated_bootstrap"}


def test_run_calibration_small_is_deterministic():
    kwargs = dict(
        ext_reps=30,
        int_reps=100,
        block_counts=(5, 13),
        scenarios=("iid",),
    )
    first = run_calibration(**kwargs)
    second = run_calibration(**kwargs)
    assert dict(first.metrics_by_scenario["iid"][13]) == dict(
        second.metrics_by_scenario["iid"][13]
    )
    assert first.status == second.status


def test_run_calibration_partial_blocked_emits_none_and_uncalibrated(monkeypatch):
    # DGP degenerado parcial forcado: ci95 bloqueado em 1 experimento anual
    # e null_test bloqueado em 1 experimento => denominadores incompletos
    # emitem None nesses criterios (sem fail-open hits/valid), enquanto o
    # criterio completo (coverage_combined) mantem valor numerico.
    original_ci95 = calibration_module.ci95
    original_null_test = calibration_module.null_test
    calls = {"ci95": 0, "null_test": 0}

    def flaky_ci95(*args, **kwargs):
        result = original_ci95(*args, **kwargs)
        calls["ci95"] += 1
        if calls["ci95"] == 1:  # primeira chamada: anual do ext0
            return BootstrapOutcome(
                p_calc=None, gate_p=1.0, ci=None, flags=result.flags,
                block_counts=result.block_counts, n_by_year=result.n_by_year,
                reps=result.reps,
            )
        return result

    def flaky_null_test(*args, **kwargs):
        result = original_null_test(*args, **kwargs)
        calls["null_test"] += 1
        if calls["null_test"] == 2:  # segundo experimento externo
            return BootstrapOutcome(
                p_calc=None, gate_p=1.0, ci=None, flags=result.flags,
                block_counts=result.block_counts, n_by_year=result.n_by_year,
                reps=result.reps,
            )
        return result

    monkeypatch.setattr(calibration_module, "ci95", flaky_ci95)
    monkeypatch.setattr(calibration_module, "null_test", flaky_null_test)

    report = run_calibration(
        ext_reps=6, int_reps=20, block_counts=(13,), scenarios=("iid",)
    )
    entry = report.metrics_by_scenario["iid"][13]
    assert entry["ext_reps"] == 6
    assert entry["valid_coverage_annual"] == 5
    assert entry["valid_coverage_combined"] == 6
    assert entry["valid_type1"] == 5
    assert entry["coverage_annual"] is None
    assert entry["type1"] is None
    assert entry["coverage_combined"] is not None
    assert report.status.status == "uncalibrated_bootstrap"
    assert report.status == evaluate_calibration(report.metrics_by_scenario)
    assert any(
        "iid" in reason and "coverage_annual" in reason and "missing" in reason
        for reason in report.status.reasons
    )
    assert any(
        "iid" in reason and "type1" in reason and "missing" in reason
        for reason in report.status.reasons
    )


# ---------------------------------------------------------------------------
# (c) Gerador sintetico: determinismo e AR(1) lag-1 > iid na mesma seed
# ---------------------------------------------------------------------------

def _lag1_autocorr(blocks: np.ndarray) -> float:
    left = blocks[:, :-1].ravel()
    right = blocks[:, 1:].ravel()
    return float(np.corrcoef(left, right)[0, 1])


def test_generate_blocks_deterministic_same_seed():
    key = "4004|SYNTHETIC-CAL|iid-ext0|calext_iid_r_ht|4|ci"
    first = generate_blocks("ar1_0.5", make_generator(key), n_blocks=64)
    second = generate_blocks("ar1_0.5", make_generator(key), n_blocks=64)
    assert first.shape == (64, 20)
    np.testing.assert_array_equal(first, second)


def test_ar1_lag1_autocorr_greater_than_iid_same_seed():
    # Amostra sintetica grande e fixa (2000 blocos x 20 = 40_000 obs) para
    # a comparacao lag-1 ser estavel; mesma seed nos dois cenarios.
    key = "4004|SYNTHETIC-CAL|iid-ext0|calext_iid_r_ht|4|ci"
    iid = generate_blocks("iid", make_generator(key), n_blocks=2000)
    ar1 = generate_blocks("ar1_0.5", make_generator(key), n_blocks=2000)
    assert iid.shape == (2000, 20)
    assert ar1.shape == (2000, 20)
    assert _lag1_autocorr(ar1) > _lag1_autocorr(iid)


def test_generate_blocks_rejects_unknown_scenario():
    key = "4004|SYNTHETIC-CAL|iid-ext0|calext_iid_r_ht|4|ci"
    with pytest.raises(ResearchError) as excinfo:
        generate_blocks("bogus", make_generator(key), n_blocks=4)
    assert excinfo.value.code == "invalid_calibration_scenario"
