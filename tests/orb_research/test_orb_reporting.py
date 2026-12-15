"""Task 10 (plano G1-G3): proveniencia temporal A+B e relatorio G3.

Somente sintetico: ``TemporalEvidence`` fabricada em memoria, nenhum export
real. Prova a matriz A/B/discriminador/offsets -1/0/+1 do plano (linha 187)
e o rodape literal ``declared_only`` (linha 188).
"""
from __future__ import annotations

import pytest

import services.orb_research.reporting as reporting
from services.orb_research.contracts import OrbExecutionRecord, TemporalEvidence
from services.orb_research.reporting import build_g3_report, classify_temporal_status
from services.research.contracts import ResearchError, canonical_json

DECLARED_NOTE = (
    "Resultados condicionais à declaração UTC+0/abertura M1 do export; "
    "não constituem validação independente do relógio de origem."
)


def _evidence(**overrides):
    """Bundle A+B completo e verificavel (offset 0 dominante, com discriminador)."""
    base = dict(
        doc_hash="synthetic-doc-hash",
        doc_version="v1",
        declares_utc0_no_dst=True,
        time_is_m1_open=True,
        independent_source_id="synthetic-independent-source",
        source_equivalence_predeclared=True,
        match_rate_offset_0=0.99,
        match_rate_offset_minus1=0.90,
        match_rate_offset_plus1=0.91,
        denominator_bars=1000,
        years_used=(2024, 2025),
        min_dst_transitions_per_year=2,
        anchored_assets=("XAUUSD",),
        discriminant="identifiable_event",
        material_superiority_offset=0,
    )
    base.update(overrides)
    return TemporalEvidence(**base)


# ---------------------------------------------------------------------------
# classify_temporal_status: matriz A/B/discriminador/offsets
# ---------------------------------------------------------------------------


def test_verified_full_ab_discriminant_match0_ge_95():
    assert classify_temporal_status(_evidence()) == "independently_verified"


@pytest.mark.parametrize("discriminant", ["identifiable_event", "content_alignment"])
def test_verified_with_either_discriminant(discriminant):
    assert classify_temporal_status(_evidence(discriminant=discriminant)) == (
        "independently_verified"
    )


def test_verified_at_exactly_95_percent_match0():
    ev = _evidence(match_rate_offset_0=0.95, match_rate_offset_minus1=0.90,
                   match_rate_offset_plus1=0.90)
    assert classify_temporal_status(ev) == "independently_verified"


def test_default_evidence_is_declared_only():
    assert classify_temporal_status(TemporalEvidence()) == "declared_only"


@pytest.mark.parametrize(
    "overrides",
    [
        {"doc_hash": None},
        {"doc_version": None},
        {"declares_utc0_no_dst": False},
        {"time_is_m1_open": False},
    ],
)
def test_missing_a_is_declared_only(overrides):
    assert classify_temporal_status(_evidence(**overrides)) == "declared_only"


@pytest.mark.parametrize(
    "overrides",
    [
        {"independent_source_id": None},
        {"source_equivalence_predeclared": False},
        {"years_used": ()},
        {"min_dst_transitions_per_year": 1},
        {"min_dst_transitions_per_year": None},
        {"denominator_bars": None},
        {"anchored_assets": ()},
    ],
)
def test_missing_b_is_declared_only(overrides):
    assert classify_temporal_status(_evidence(**overrides)) == "declared_only"


def test_missing_offset_rates_is_declared_only():
    assert classify_temporal_status(_evidence(match_rate_offset_minus1=None)) == (
        "declared_only"
    )


def test_tie_all_offsets_without_discriminant_is_declared_only():
    ev = _evidence(match_rate_offset_0=0.99, match_rate_offset_minus1=0.99,
                   match_rate_offset_plus1=0.99, discriminant="none",
                   material_superiority_offset=None)
    assert classify_temporal_status(ev) == "declared_only"


def test_tie_offset0_against_pm1_is_declared_only_even_with_discriminant():
    # Empate exato entre offset 0 e um offset +-1: o discriminador nao
    # distingue o deslocamento, logo nunca verificado (plano, linha 187).
    ev = _evidence(match_rate_offset_0=0.99, match_rate_offset_plus1=0.99)
    assert classify_temporal_status(ev) == "declared_only"


def test_no_discriminant_is_declared_only_even_when_match0_high():
    ev = _evidence(discriminant="none", material_superiority_offset=None)
    assert classify_temporal_status(ev) == "declared_only"


def test_material_plus1_confirmed_by_discriminant_is_contradicted():
    ev = _evidence(match_rate_offset_0=0.90, match_rate_offset_minus1=0.88,
                   match_rate_offset_plus1=0.92, denominator_bars=2000,
                   discriminant="content_alignment", material_superiority_offset=1)
    assert classify_temporal_status(ev) == "contradicted"


def test_material_minus1_at_exact_threshold_is_contradicted():
    # >= 1 p.p. (0.91 - 0.90) e >= 5 barras (0.01 * 500), mesmo denominador.
    ev = _evidence(match_rate_offset_0=0.90, match_rate_offset_minus1=0.91,
                   match_rate_offset_plus1=0.85, denominator_bars=500,
                   material_superiority_offset=-1)
    assert classify_temporal_status(ev) == "contradicted"


def test_material_without_discriminant_is_declared_only():
    ev = _evidence(match_rate_offset_0=0.90, match_rate_offset_plus1=0.92,
                   denominator_bars=2000, discriminant="none",
                   material_superiority_offset=1)
    assert classify_temporal_status(ev) == "declared_only"


def test_match0_below_95_without_material_is_declared_only():
    # 0.905 - 0.90 = 0.5 p.p. < 1 p.p.: sem materialidade, nunca verificado.
    ev = _evidence(match_rate_offset_0=0.90, match_rate_offset_minus1=0.89,
                   match_rate_offset_plus1=0.905, denominator_bars=1000,
                   material_superiority_offset=None)
    assert classify_temporal_status(ev) == "declared_only"


def test_material_rate_below_5_bars_is_declared_only():
    # 1.5 p.p. >= 1 p.p., mas 0.015 * 100 = 1.5 barras < 5: nao material.
    ev = _evidence(match_rate_offset_0=0.90, match_rate_offset_plus1=0.915,
                   denominator_bars=100,
                   material_superiority_offset=None)
    assert classify_temporal_status(ev) == "declared_only"


# ---------------------------------------------------------------------------
# build_g3_report: rodape declared_only, calibracao, promocao
# ---------------------------------------------------------------------------


def _contrast(**overrides):
    base = {
        "asset": "XAUUSD",
        "left": "F1-OR15",
        "right": "F0-OR15",
        "effect": 0.1,
        "n_sessions": 10,
        "p_calc": None,
        "gate_p": 1.0,
        "ci95": None,
        "status": "uncalibrated_bootstrap",
    }
    base.update(overrides)
    return base


def test_report_declared_only_includes_literal_note_and_blocks_promotion():
    report = build_g3_report(
        manifest={"schema_version": 1, "manifest_stage": "final"},
        temporal_statuses={"XAUUSD": "declared_only"},
        calibration={
            "status": "uncalibrated_bootstrap",
            "reasons": ["synthetic: dual coverage not approved"],
        },
        contrasts=[_contrast()],
        promoted=[{"asset": "XAUUSD", "contract_id": "F1-OR15"}],
        replay_status="matched",
    )
    assert report["temporal_provenance"] == "declared_only"
    assert DECLARED_NOTE in canonical_json(report)
    assert report["promoted"] == []
    assert report["calibration"]["status"] == "uncalibrated_bootstrap"
    contrast = report["contrasts"][0]
    assert contrast["status"] == "uncalibrated_bootstrap"
    assert contrast["p_calc"] is None
    assert contrast["ci95"] is None
    assert contrast["gate_p"] == 1.0
    assert report["manifest_hash"]
    assert report["replay"]["status"] == "matched"


def test_report_without_any_temporal_evidence_defaults_to_declared_only():
    report = build_g3_report(calibration_status="uncalibrated_bootstrap")
    assert report["temporal_provenance"] == "declared_only"
    assert DECLARED_NOTE in canonical_json(report)


def test_report_independently_verified_omits_note_and_field():
    report = build_g3_report(
        temporal_statuses={"XAUUSD": "independently_verified"},
        calibration={"status": "calibrated", "reasons": []},
        contrasts=[_contrast(status="calibrated", p_calc=0.01, gate_p=0.04,
                             ci95=[0.01, 0.2])],
        promoted=[{"asset": "XAUUSD", "contract_id": "F1-OR15"}],
        costs_verified=True,
    )
    assert "temporal_provenance" not in report
    assert DECLARED_NOTE not in canonical_json(report)
    assert report["promoted"] == [{"asset": "XAUUSD", "contract_id": "F1-OR15"}]
    assert report["contrasts"][0]["p_calc"] == 0.01


def test_report_uncalibrated_forces_promoted_empty_even_if_verified_clock():
    report = build_g3_report(
        temporal_statuses={"XAUUSD": "independently_verified"},
        calibration_status="uncalibrated_bootstrap",
        promoted=[{"asset": "XAUUSD", "contract_id": "F1-OR15"}],
        costs_verified=True,
    )
    assert report["promoted"] == []


def test_report_unverified_costs_force_promoted_empty():
    report = build_g3_report(
        temporal_statuses={"XAUUSD": "independently_verified"},
        calibration_status="calibrated",
        promoted=[{"asset": "XAUUSD", "contract_id": "F1-OR15"}],
        costs_verified=False,
    )
    assert report["promoted"] == []


def _record(day, gross_r, direction="long", **overrides):
    values = dict(
        contract_id="F1-OR15",
        status="filled",
        asset_id="XAUUSD",
        ny_date=day,
        direction=direction,
        entry_price=100.0,
        target=120.0,
        gross_r=gross_r,
        exit_reason="session_close",
        range_width=10.0,
        initial_risk_distance=10.0,
        mae_r=-0.5,
        mfe_r=0.3,
    )
    values.update(overrides)
    return OrbExecutionRecord(**values)


def test_report_unknown_temporal_status_fails_closed():
    report = build_g3_report(
        temporal_statuses={"XAUUSD": "bogus_status"},
        calibration={"status": "calibrated", "reasons": []},
        promoted=[{"asset": "XAUUSD", "contract_id": "F1-OR15"}],
        costs_verified=True,
    )
    assert report["promoted"] == []
    assert report["temporal_provenance"] == "declared_only"
    assert report["temporal_provenance_note"] == DECLARED_NOTE
    assert DECLARED_NOTE in canonical_json(report)


@pytest.mark.parametrize(
    "nested",
    [{"status": "declared_only"}, {"status": "independently_verified"}],
)
def test_report_nested_temporal_status_fails_closed(nested):
    report = build_g3_report(
        temporal_statuses={"XAUUSD": nested},
        calibration={"status": "calibrated", "reasons": []},
        promoted=[{"asset": "XAUUSD", "contract_id": "F1-OR15"}],
        costs_verified=True,
    )
    assert report["promoted"] == []
    assert report["temporal_provenance"] == "declared_only"
    assert report["temporal_provenance_note"] == DECLARED_NOTE


def test_report_extra_cannot_override_protected_fields():
    # ``temporal_provenance_note`` nao e parametro nomeado: chega via **extra
    # (vetor real do bug). ``promoted`` via **dict liga ao parametro nomeado,
    # mas o valor computado (fail-closed) deve prevalecer do mesmo jeito.
    report = build_g3_report(
        temporal_statuses={"XAUUSD": "declared_only"},
        calibration={"status": "calibrated", "reasons": []},
        costs_verified=True,
        run_id="synthetic-run",
        **{
            "temporal_provenance_note": "OVERRIDDEN",
            "promoted": [{"asset": "XAUUSD", "contract_id": "BOGUS"}],
        },
    )
    assert report["temporal_provenance"] == "declared_only"
    assert report["temporal_provenance_note"] == DECLARED_NOTE
    assert report["promoted"] == []
    # Chave nao protegida continua passando via extra.
    assert report["run_id"] == "synthetic-run"


def test_report_extra_cannot_inject_temporal_fields_when_verified():
    report = build_g3_report(
        temporal_statuses={"XAUUSD": "independently_verified"},
        calibration={"status": "calibrated", "reasons": []},
        promoted=[{"asset": "XAUUSD", "contract_id": "F1-OR15"}],
        costs_verified=True,
        promoted_probe="x",
        **{"temporal_provenance_note": "OVERRIDDEN"},
    )
    # Nota temporal injetada via extra nao pode vazar quando todos verificados;
    # promoted computado (parametro explicito) prevalece.
    assert "temporal_provenance" not in report
    assert "temporal_provenance_note" not in report
    assert report["promoted"] == [{"asset": "XAUUSD", "contract_id": "F1-OR15"}]
    assert report["promoted_probe"] == "x"


def test_report_contradicted_has_distinct_note_and_blocks_promotion():
    from services.orb_research.reporting import CONTRADICTED_NOTE

    report = build_g3_report(
        temporal_statuses={"XAUUSD": "contradicted"},
        calibration={"status": "calibrated", "reasons": []},
        promoted=[{"asset": "XAUUSD", "contract_id": "F1-OR15"}],
        costs_verified=True,
    )
    assert report["temporal_provenance"] == "contradicted"
    assert report["temporal_provenance_note"] == CONTRADICTED_NOTE
    assert CONTRADICTED_NOTE != DECLARED_NOTE
    assert report["promoted"] == []


def test_report_metrics_and_trim_removes_largest_absolute_gross_not_both_tails():
    records = [
        _record("2024-01-02", 2.0),
        _record("2024-01-03", -1.0),
        _record("2024-01-04", 0.0),
    ]
    report = build_g3_report(
        records=records,
        temporal_statuses={"XAUUSD": "declared_only"},
        calibration_status="uncalibrated_bootstrap",
        attempt_inventory={"attempts": 3},
    )
    metrics = report["metrics"]
    assert len(metrics) == 1
    group = metrics[0]
    assert group["asset"] == "XAUUSD"
    assert group["contract_id"] == "F1-OR15"
    assert group["range"] == "OR15"
    assert group["wins"] == 1
    assert group["losses"] == 1
    assert group["breakevens"] == 1
    assert group["pf_state"]
    assert group["dd_mtm_r"] >= 1.0
    assert group["mae_r"] == -0.5
    assert group["mfe_r"] == 0.3
    assert report["attempt_inventory"] == {"attempts": 3}
    # A spec remove ceil(1% * 3) = 1 maior |gross| (2), nao um por sinal;
    # restam -1 e 0, cuja media e -0.5. O teste antigo codificava o corte errado.
    trim = report["sensitivities"]["trim_1pct"]
    assert trim[0]["trim_largest_abs"] == 1
    assert "trim_each_side" not in trim[0]
    assert trim[0]["trimmed_mean_gross_r"] == pytest.approx(-0.5)


def test_report_metrics_mtm_drawdown_is_chronological_and_separate_from_closed():
    records = [
        _record(
            "2024-01-03", -1.0, entry_time_utc=200, mtm_points=(0.0, -2.0, -1.0)
        ),
        _record(
            "2024-01-02", 1.0, entry_time_utc=100, mtm_points=(0.0, 3.0, 1.0)
        ),
    ]
    report = build_g3_report(records=records, calibration_status="uncalibrated_bootstrap")

    group = report["metrics"][0]
    # Curva MTM: 0,0,3,1,1,-1,0,0 => pico 3, vale -1, DD 4.
    # Curva fechada: 0,1,0 => DD 1. A ordem de entrada inverte os trades.
    assert group["dd_mtm_r"] == pytest.approx(4.0)
    assert group["dd_closed_trades_r"] == pytest.approx(1.0)
    assert group["e_r_gross"] == pytest.approx(0.0)
    assert group["fill_rate"] == pytest.approx(1.0)


def test_trim_largest_absolute_tie_removes_oldest_iso_date_first():
    records = [
        _record("2024-01-04", 2.0),
        _record("2024-01-02", -2.0),
        _record("2024-01-03", 0.0),
        _record("2024-01-05", 1.0),
    ]
    report = build_g3_report(records=records, calibration_status="uncalibrated_bootstrap")

    trim = report["sensitivities"]["trim_1pct"][0]
    assert trim["trim_largest_abs"] == 1
    # -2 e 2 empatam em modulo; -2 tem a data mais antiga e sai. Media = 3/3.
    assert trim["trimmed_mean_gross_r"] == pytest.approx(1.0)


def _sensitivity_records():
    return [
        _record(
            "2024-01-02",
            -1.0,
            flags={"sl_first": True, "same_bar_sl_tp": True},
            range_width=20.0,
            initial_risk_distance=10.0,
        ),
        _record(
            "2024-01-03",
            0.5,
            range_width=5.0,
            initial_risk_distance=10.0,
        ),
        _record(
            "2024-01-04",
            None,
            direction=None,
            status="no_signal",
            exit_reason=None,
        ),
    ]


def test_record_sensitivities_tp_first_changes_only_same_bar_and_counts_attempts():
    result = reporting.record_sensitivities(_sensitivity_records())

    assert set(result) == {
        "tp_first", "hypothetical_r", "hypothetical_percent_range", "equilibrium_cost"
    }
    row = result["tp_first"][0]
    assert (row["asset"], row["range"], row["variant"], row["window"]) == (
        "XAUUSD", "OR15", "F1", "2024"
    )
    assert row["n_attempts"] == 3
    assert row["n_closed"] == 2
    assert row["n_same_bar_sl_tp"] == 1
    # SL-first: (-1 + 0.5) / 2; TP-first muda so o ambiguo para 20/10 = 2R.
    assert row["sl_first_mean_gross_r_per_closed"] == pytest.approx(-0.25)
    assert row["tp_first_mean_gross_r_per_closed"] == pytest.approx(1.25)
    assert row["sl_first_mean_gross_r_per_attempt"] == pytest.approx(-0.5 / 3)
    assert row["tp_first_mean_gross_r_per_attempt"] == pytest.approx(2.5 / 3)


def test_record_sensitivities_r_and_percent_range_grades_use_manual_debits():
    result = reporting.record_sensitivities(
        _sensitivity_records(),
        r_grades=(0.0, 0.10),
        percent_range_grades=(0.0, 0.001),
    )

    r_rows = {row["debit_r"]: row for row in result["hypothetical_r"]}
    assert set(r_rows) == {0.0, 0.10}
    assert r_rows[0.10]["n_attempts"] == 3
    assert r_rows[0.10]["n_closed"] == 2
    assert r_rows[0.10]["mean_net_r_per_closed"] == pytest.approx(-0.35)
    assert r_rows[0.10]["mean_net_r_per_attempt"] == pytest.approx(-0.7 / 3)

    pct_rows = {row["fraction"]: row for row in result["hypothetical_percent_range"]}
    assert set(pct_rows) == {0.0, 0.001}
    # Debitos em R: 0.001*20/10 = 0.002 e 0.001*5/10 = 0.0005.
    assert pct_rows[0.001]["mean_net_r_per_closed"] == pytest.approx(-0.5025 / 2)
    assert pct_rows[0.001]["mean_net_r_per_attempt"] == pytest.approx(-0.5025 / 3)

    equilibrium = result["equilibrium_cost"][0]
    assert equilibrium["mean_gross_r_per_closed"] == pytest.approx(-0.25)
    assert equilibrium["mean_gross_r_per_attempt"] == pytest.approx(-0.5 / 3)
    # Fracao que zera o net agregado: -0.5 / (20/10 + 5/10) = -0.2.
    assert equilibrium["fraction_of_range_per_closed"] == pytest.approx(-0.2)


@pytest.mark.parametrize("field", ["entry_price", "target", "initial_risk_distance"])
def test_record_sensitivities_same_bar_missing_required_field_is_integrity_failure(field):
    records = [
        _record("2024-01-02", -1.0, flags={"same_bar_sl_tp": True}, **{field: None})
    ]

    with pytest.raises(ResearchError) as excinfo:
        reporting.record_sensitivities(records)
    assert excinfo.value.code == "integrity_failure"

# ---------------------------------------------------------------------------
# R9/R1: campos de proveniencia para QUALQUER saida G1-G3 (nao so o G3)
# ---------------------------------------------------------------------------


def test_temporal_provenance_fields_declared_only_uses_literal_note():
    fields = reporting.temporal_provenance_fields(
        {"XAUUSD": "declared_only", "BTCUSD": "independently_verified"}
    )
    assert fields == {
        "temporal_provenance": "declared_only",
        "temporal_provenance_note": DECLARED_NOTE,
    }


def test_temporal_provenance_fields_contradicted_has_distinct_note():
    fields = reporting.temporal_provenance_fields(
        {"XAUUSD": "independently_verified", "BTCUSD": "contradicted"}
    )
    assert fields["temporal_provenance"] == "contradicted"
    assert fields["temporal_provenance_note"] == reporting.CONTRADICTED_NOTE


def test_temporal_provenance_fields_all_verified_are_omitted():
    assert reporting.temporal_provenance_fields(
        {asset: "independently_verified" for asset in ("XAUUSD", "BTCUSD")}
    ) == {}


def test_temporal_provenance_fields_missing_or_unknown_status_is_declared_only():
    # Fail-closed: ausencia/valor desconhecido nunca vira "verified".
    assert reporting.temporal_provenance_fields({})["temporal_provenance"] == "declared_only"
    assert reporting.temporal_provenance_fields({"XAUUSD": "unknown"})["temporal_provenance"] == "declared_only"
