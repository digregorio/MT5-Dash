"""Motor limite ``limit_fill_v1`` (X1) e sensibilidades sobre fixtures G4.

Testes sintéticos/offline: nenhum S1/S2/I1/J1/T1, dado real, MT5, runtime ou
ordem é executado aqui.
"""
from __future__ import annotations

from dataclasses import FrozenInstanceError
from decimal import Decimal
import json
from pathlib import Path

import pytest

from services.orb_research.contracts import OrbBar
from services.orb_research.limit_fill import (
    ENGINE_VERSION,
    FLAG_KEYS,
    LAST_MINUTE,
    PRIMARY_SCENARIO,
    SCENARIOS,
    LimitFillLedger,
    LimitFillRecord,
    ScenarioCounts,
    ScenarioReconciliation,
    reconcile_scenarios,
    run_limit_scenarios,
    simulate_limit_order,
)
from services.research.contracts import ResearchError

REPO_ROOT = Path(__file__).resolve().parents[2]
FIXTURE_PACK_PATH = (
    REPO_ROOT / "tests/orb_research/fixtures/orb_g4_microedges_v1.json"
)

with FIXTURE_PACK_PATH.open(encoding="utf-8") as _handle:
    CASES = {case["id"]: case for case in json.load(_handle)["cases"]}

X1_IDS = sorted(
    case_id for case_id, case in CASES.items() if case["rule"] == "G4-X1"
)

CE = Decimal("100")
STOP = Decimal("102")
TARGET = Decimal("98")
ADVERSE = Decimal("101")
COMPLETION = 590
FILL_MINUTE = 591


def _dec(value: object) -> Decimal:
    return Decimal(str(value))


def _session_bars(
    overrides: dict[int, tuple[float, float, float, float]] | None = None,
    *,
    base: float = 100.0,
) -> dict[int, OrbBar]:
    overrides = overrides or {}
    bars: dict[int, OrbBar] = {}
    for minute in range(0, LAST_MINUTE + 1):
        if minute in overrides:
            open_, high, low, close = overrides[minute]
        else:
            open_ = high = low = close = base
        bars[minute] = OrbBar(
            epoch_utc=minute, open=open_, high=high, low=low, close=close
        )
    return bars


def _simulate(
    bars: dict[int, OrbBar],
    *,
    scenario: str = PRIMARY_SCENARIO,
    direction: str = "short",
    ce: object = CE,
    stop: object = STOP,
    target: object = TARGET,
    adverse_extreme: object = ADVERSE,
    completion_minute: int = COMPLETION,
    monitor_from_minute: int | None = None,
    order_id: str = "ORDER-1",
) -> LimitFillRecord:
    return simulate_limit_order(
        order_id=order_id,
        direction=direction,
        ce=ce,
        stop=stop,
        target=target,
        adverse_extreme=adverse_extreme,
        completion_minute=completion_minute,
        bars_by_minute=bars,
        scenario=scenario,
        monitor_from_minute=monitor_from_minute,
    )


def test_engine_constants_and_fixture_coverage():
    assert PRIMARY_SCENARIO == "limit_fill_v1"
    assert SCENARIOS == (
        "limit_fill_v1",
        "fill_bar_tp_first",
        "fill_bar_target_first",
    )
    assert ENGINE_VERSION == "limit_fill_v1"
    assert LAST_MINUTE == 959
    assert FLAG_KEYS == (
        "sl_first",
        "same_bar_sl_tp",
        "fill_bar_target_not_credited",
        "exit_on_fill_bar",
        "position_open_after_fill_bar",
    )
    assert len(X1_IDS) == 11


def _run_x1_fixture(case: dict) -> LimitFillRecord:
    case_id = case["id"]
    data, expected = case["input"], case["expected"]

    if case_id == "X1-TARGET-PREFILL-CANCELS":
        assert data == {"event": "prefill_target", "target_touched": True}
        bars = _session_bars(
            {
                591: (99.0, 99.5, 97.5, 98.5),
                592: (99.5, 100.5, 99.0, 100.0),
            }
        )
        record = _simulate(bars)
        assert record.status == expected["status"]
        assert record.filled is expected["filled"]
        assert record.gross_r is None
        assert record.fill_minute is None
        assert record.exit_reason is None
        return record

    if case_id == "X1-FILL-SL":
        bars = _session_bars({591: (100.5, 102.0, 99.0, 101.0)})
        record = _simulate(bars, adverse_extreme=STOP)
        assert record.status == expected["status"]
        assert record.exit_reason == expected["exit_reason"]
        assert record.gross_r == _dec(expected["gross_r"])
        assert record.flags["sl_first"] is expected["sl_first"]
        assert record.flags["same_bar_sl_tp"] is expected["same_bar_sl_tp"]
        assert record.flags["exit_on_fill_bar"] is True
        assert record.flags["position_open_after_fill_bar"] is False
        assert record.fill_minute == FILL_MINUTE
        assert record.exit_minute == FILL_MINUTE
        assert record.exit_price == STOP
        return record

    if case_id == "X1-FILL-SL-TP":
        bars = _session_bars({591: (100.5, 102.0, 97.5, 99.0)})
        record = _simulate(bars, adverse_extreme=STOP)
        assert record.status == expected["status"]
        assert record.exit_reason == expected["exit_reason"]
        assert record.gross_r == _dec(expected["gross_r"])
        assert record.flags["sl_first"] is expected["sl_first"]
        assert record.flags["same_bar_sl_tp"] is expected["same_bar_sl_tp"]
        assert record.flags["exit_on_fill_bar"] is True
        assert record.flags["position_open_after_fill_bar"] is False
        return record

    if case_id == "X1-FILL-ADVERSE-CANCELS":
        bars = _session_bars({591: (100.2, 101.5, 99.5, 100.5)})
        record = _simulate(bars, adverse_extreme=ADVERSE)
        assert record.status == expected["status"]
        assert record.filled is expected["filled"]
        assert record.gross_r is None
        assert record.fill_minute is None
        assert record.exit_reason is None
        return record

    if case_id == "X1-FILL-ADVERSE-SL-WINS":
        bars = _session_bars({591: (100.5, 102.0, 97.5, 99.0)})
        record = _simulate(bars, adverse_extreme=ADVERSE)
        assert record.status == expected["status"]
        assert record.exit_reason == expected["exit_reason"]
        assert record.gross_r == _dec(expected["gross_r"])
        assert record.flags["sl_first"] is expected["sl_first"]
        assert record.flags["same_bar_sl_tp"] is expected["same_bar_sl_tp"]
        assert record.flags["exit_on_fill_bar"] is True
        assert record.flags["position_open_after_fill_bar"] is False
        return record

    if case_id == "X1-ADVERSE-EQUALITY-CONTINUES":
        bars = _session_bars(
            {
                591: (100.2, 101.0, 99.5, 100.5),
                592: (100.0, 100.5, 97.5, 98.5),
            }
        )
        record = _simulate(bars, adverse_extreme=ADVERSE)
        assert record.status == expected["status"]
        assert record.filled is True
        assert record.flags["position_open_after_fill_bar"] is True
        assert (
            record.flags["fill_bar_target_not_credited"]
            is expected["fill_bar_target_not_credited"]
        )
        assert record.flags["sl_first"] is False
        assert record.flags["same_bar_sl_tp"] is False
        assert record.flags["exit_on_fill_bar"] is False
        assert record.exit_reason == "tp"
        assert record.exit_minute == 592
        assert record.gross_r == Decimal("1")
        return record

    if case_id in (
        "X1-TARGET-ONLY-THEN-TP",
        "X1-TARGET-ONLY-THEN-SL",
        "X1-TARGET-ONLY-SESSION-CLOSE",
    ):
        assert expected["primary_outcome"] == (
            "fill_continue_target_not_credited"
        )
        later = data["later_event"]
        assert expected["later_exit"] == later
        if later == "tp":
            bars = _session_bars(
                {
                    591: (99.0, 100.5, 97.5, 98.5),
                    592: (100.0, 100.5, 97.5, 98.0),
                }
            )
        elif later == "sl":
            bars = _session_bars(
                {
                    591: (99.0, 100.5, 97.5, 98.5),
                    592: (100.5, 102.0, 99.5, 101.0),
                }
            )
        else:
            bars = _session_bars(
                {
                    591: (99.0, 100.5, 97.5, 98.5),
                    959: (99.5, 99.5, 99.5, 99.5),
                }
            )
        record = _simulate(bars, adverse_extreme=ADVERSE)
        assert record.status == expected["status"]
        assert record.filled is True
        assert record.flags["fill_bar_target_not_credited"] is True
        assert record.flags["position_open_after_fill_bar"] is True
        assert record.flags["exit_on_fill_bar"] is False
        assert record.exit_reason == expected["later_exit"]
        if later == "tp":
            assert record.exit_minute == 592
            assert record.exit_price == TARGET
            assert record.gross_r == Decimal("1")
            assert record.mtm_points == (
                Decimal("0"),
                Decimal("0.75"),
                Decimal("1"),
            )
        elif later == "sl":
            assert record.exit_minute == 592
            assert record.exit_price == STOP
            assert record.gross_r == Decimal("-1")
            assert record.flags["sl_first"] is False
            assert record.flags["same_bar_sl_tp"] is False
        else:
            assert expected["gross_r"] == "mark_to_session_close"
            assert record.exit_minute == LAST_MINUTE
            assert record.exit_price == Decimal("99.5")
            assert record.gross_r == Decimal("0.25")
            assert record.mtm_points[-1] == Decimal("0.25")
        return record

    if case_id == "X1-SENSITIVITY-TP-FIRST":
        scenario = data["scenario"]
        assert scenario == "fill_bar_tp_first"
        bars = _session_bars({591: (99.0, 100.5, 97.5, 98.5)})
        record = _simulate(bars, scenario=scenario, adverse_extreme=ADVERSE)
        assert record.scenario == expected["scenario"]
        assert record.status == expected["status"]
        assert record.exit_reason == expected["exit_reason"]
        assert record.flags["exit_on_fill_bar"] is expected["exit_on_fill_bar"]
        assert record.primary_overwritten is expected["primary_overwritten"]
        assert record.exit_minute == FILL_MINUTE
        assert record.exit_price == TARGET
        assert record.gross_r == Decimal("1")
        assert record.flags["fill_bar_target_not_credited"] is False
        assert record.flags["position_open_after_fill_bar"] is False
        return record

    if case_id == "X1-SENSITIVITY-TARGET-FIRST":
        scenario = data["scenario"]
        assert scenario == "fill_bar_target_first"
        bars = _session_bars({591: (99.0, 100.5, 97.5, 98.5)})
        record = _simulate(bars, scenario=scenario, adverse_extreme=ADVERSE)
        assert record.scenario == expected["scenario"]
        assert record.status == expected["status"]
        assert record.filled is expected["filled"]
        assert record.primary_overwritten is expected["primary_overwritten"]
        assert record.gross_r is None
        assert record.fill_minute is None
        assert record.exit_reason is None
        assert all(record.flags[key] is False for key in FLAG_KEYS)
        return record

    raise AssertionError(f"fixture X1 desconhecida: {case_id}")


@pytest.mark.parametrize("case_id", X1_IDS)
def test_x1_fixture(case_id: str):
    case = CASES[case_id]
    record = _run_x1_fixture(case)
    assert record.order_id == "ORDER-1"
    assert record.engine_version == ENGINE_VERSION
    assert record.primary_overwritten is False
    assert set(record.flags) == set(FLAG_KEYS)
    if record.filled:
        assert record.fill_price == CE
        assert record.mtm_points[0] == Decimal("0")
    else:
        assert record.fill_price is None
        assert record.gross_r is None
        assert record.mtm_points == ()


def test_run_limit_scenarios_preserves_primary():
    bars = _session_bars({591: (99.0, 100.5, 97.5, 98.5)})
    primary = _simulate(bars)
    records = run_limit_scenarios(
        order_id="ORDER-1",
        direction="short",
        ce=CE,
        stop=STOP,
        target=TARGET,
        adverse_extreme=ADVERSE,
        completion_minute=COMPLETION,
        bars_by_minute=bars,
    )
    assert len(records) == 3
    assert tuple(record.scenario for record in records) == SCENARIOS
    assert all(record.order_id == "ORDER-1" for record in records)
    assert all(record.primary_overwritten is False for record in records)
    assert records[0] == primary
    assert records[0].scenario == PRIMARY_SCENARIO
    assert records[0].filled is True
    assert records[0].flags["fill_bar_target_not_credited"] is True
    assert records[0].exit_reason == "session_close"
    assert records[0].gross_r == Decimal("0")
    assert records[1].scenario == "fill_bar_tp_first"
    assert records[1].exit_reason == "tp"
    assert records[1].gross_r == Decimal("1")
    assert records[1].flags["exit_on_fill_bar"] is True
    assert records[2].scenario == "fill_bar_target_first"
    assert records[2].status == "cancelled/target_before_fill"
    assert records[2].filled is False
    assert _simulate(bars) == primary


def test_gap_in_validity_window_invalidates_without_postponing():
    bars = _session_bars(
        {596: (99.0, 100.5, 99.0, 100.0)}, base=99.0
    )
    del bars[593]
    record = _simulate(bars)
    assert record.status == "invalid/limit_coverage_gap"
    assert record.filled is False
    assert record.fill_minute is None
    assert record.exit_reason is None
    assert record.gross_r is None


def test_cutoff_1030_blocks_fill():
    c629 = _simulate(
        _session_bars({630: (99.0, 100.5, 99.0, 100.0)}),
        completion_minute=629,
    )
    assert c629.status == "expired/cutoff"
    assert c629.filled is False
    assert c629.fill_minute is None
    assert c629.gross_r is None

    c628_fill = _simulate(
        _session_bars({629: (99.0, 100.5, 99.0, 100.0)}),
        completion_minute=628,
    )
    assert c628_fill.status == "filled"
    assert c628_fill.filled is True
    assert c628_fill.fill_minute == 629
    assert c628_fill.exit_reason == "session_close"

    c628_blocked = _simulate(
        _session_bars(
            {
                629: (99.0, 99.5, 98.5, 99.0),
                630: (99.5, 100.5, 99.0, 100.0),
            }
        ),
        completion_minute=628,
    )
    assert c628_blocked.status == "expired/cutoff"
    assert c628_blocked.filled is False
    assert c628_blocked.fill_minute is None


def test_prefill_adverse_extreme_strict_vs_equality():
    strict = _simulate(
        _session_bars({590: (100.0, 101.5, 99.5, 100.5)})
    )
    assert strict.status == "cancelled/adverse_extreme_prefill"
    assert strict.filled is False
    assert strict.fill_minute is None
    assert strict.gross_r is None

    equality = _simulate(
        _session_bars(
            {
                590: (100.0, 101.0, 99.5, 100.0),
                591: (99.0, 100.5, 99.0, 100.0),
            }
        )
    )
    assert equality.status == "filled"
    assert equality.filled is True
    assert equality.fill_minute == FILL_MINUTE
    assert equality.exit_reason == "session_close"

    completion_target = _simulate(
        _session_bars({590: (99.0, 99.5, 97.5, 98.5)})
    )
    assert completion_target.status == "cancelled/target_prefill"
    assert completion_target.filled is False
    assert completion_target.gross_r is None


def test_sensitivities_never_remove_sl_or_adverse_invalidation():
    sl_and_tp = _session_bars({591: (100.5, 102.0, 97.5, 99.0)})
    tp_first_sl = _simulate(
        sl_and_tp,
        scenario="fill_bar_tp_first",
        adverse_extreme=STOP,
    )
    assert tp_first_sl.status == "filled"
    assert tp_first_sl.exit_reason == "sl"
    assert tp_first_sl.gross_r == Decimal("-1")
    assert tp_first_sl.flags["sl_first"] is True
    assert tp_first_sl.flags["same_bar_sl_tp"] is True
    assert tp_first_sl.flags["exit_on_fill_bar"] is True
    assert tp_first_sl.primary_overwritten is False

    adverse = _session_bars({591: (100.2, 101.5, 97.5, 99.0)})
    tp_first_adverse = _simulate(
        adverse,
        scenario="fill_bar_tp_first",
        adverse_extreme=ADVERSE,
    )
    assert tp_first_adverse.status == (
        "cancelled/fill_bar_adverse_extreme_ambiguous"
    )
    assert tp_first_adverse.filled is False
    assert tp_first_adverse.gross_r is None
    assert tp_first_adverse.primary_overwritten is False

    target_first_adverse = _simulate(
        adverse,
        scenario="fill_bar_target_first",
        adverse_extreme=ADVERSE,
    )
    assert target_first_adverse.status == (
        "cancelled/fill_bar_adverse_extreme_ambiguous"
    )
    assert target_first_adverse.filled is False
    assert target_first_adverse.gross_r is None
    assert target_first_adverse.primary_overwritten is False


def test_post_fill_gaps_and_long_mirror():
    gap_sl_bars = _session_bars(
        {
            591: (99.0, 100.5, 99.0, 100.0),
            592: (103.0, 104.0, 102.5, 103.5),
        }
    )
    gap_sl = _simulate(gap_sl_bars)
    assert gap_sl.status == "filled"
    assert gap_sl.exit_reason == "gap_sl"
    assert gap_sl.exit_minute == 592
    assert gap_sl.exit_price == Decimal("103.0")
    assert gap_sl.gross_r == Decimal("-1.5")
    assert gap_sl.flags["exit_on_fill_bar"] is False
    assert gap_sl.flags["position_open_after_fill_bar"] is True

    gap_tp_bars = _session_bars(
        {
            591: (99.0, 100.5, 99.0, 100.0),
            592: (97.0, 97.5, 96.5, 97.2),
        }
    )
    gap_tp = _simulate(gap_tp_bars)
    assert gap_tp.status == "filled"
    assert gap_tp.exit_reason == "gap_tp"
    assert gap_tp.exit_minute == 592
    assert gap_tp.exit_price == TARGET
    assert gap_tp.gross_r == Decimal("1")

    long_bars = _session_bars(
        {
            591: (100.5, 100.5, 99.5, 100.0),
            592: (101.0, 102.5, 100.5, 102.0),
        }
    )
    long_tp = _simulate(
        long_bars,
        direction="long",
        ce=CE,
        stop=Decimal("98"),
        target=Decimal("102"),
        adverse_extreme=Decimal("99"),
    )
    assert long_tp.status == "filled"
    assert long_tp.fill_minute == FILL_MINUTE
    assert long_tp.exit_reason == "tp"
    assert long_tp.exit_minute == 592
    assert long_tp.gross_r == Decimal("1")

    long_sl_bars = _session_bars({591: (99.5, 102.5, 97.5, 100.0)})
    long_sl = _simulate(
        long_sl_bars,
        direction="long",
        ce=CE,
        stop=Decimal("98"),
        target=Decimal("102"),
        adverse_extreme=Decimal("99"),
    )
    assert long_sl.status == "filled"
    assert long_sl.exit_reason == "sl"
    assert long_sl.gross_r == Decimal("-1")
    assert long_sl.flags["sl_first"] is True
    assert long_sl.flags["same_bar_sl_tp"] is True
    assert long_sl.flags["exit_on_fill_bar"] is True

    long_equality = _session_bars(
        {591: (99.5, 100.5, 99.0, 100.0)}
    )
    long_equal = _simulate(
        long_equality,
        direction="long",
        ce=CE,
        stop=Decimal("98"),
        target=Decimal("102"),
        adverse_extreme=Decimal("99"),
    )
    assert long_equal.status == "filled"
    assert long_equal.filled is True
    assert long_equal.fill_minute == FILL_MINUTE
    assert long_equal.exit_reason == "session_close"


def test_end_censored_when_data_ends_before_session_close():
    bars = {
        minute: OrbBar(
            epoch_utc=minute, open=100.0, high=100.0, low=100.0, close=100.0
        )
        for minute in range(0, 593)
    }
    bars[591] = OrbBar(
        epoch_utc=591, open=99.0, high=100.5, low=99.0, close=100.0
    )
    record = _simulate(bars)
    assert record.status == "filled"
    assert record.filled is True
    assert record.exit_reason == "end"
    assert record.exit_minute == 592
    assert record.exit_price == Decimal("100.0")
    assert record.gross_r == Decimal("0")
    assert record.flags["exit_on_fill_bar"] is False
    assert record.flags["position_open_after_fill_bar"] is True


def test_invalid_inputs_return_invalid_records():
    bars = _session_bars()
    geometry = _simulate(bars, stop=Decimal("98"), target=Decimal("102"))
    assert geometry.status == "invalid/limit_geometry"
    assert geometry.filled is False
    assert geometry.gross_r is None
    assert geometry.fill_minute is None
    assert all(geometry.flags[key] is False for key in FLAG_KEYS)

    equal_stop = _simulate(bars, stop=CE)
    assert equal_stop.status == "invalid/limit_geometry"
    assert equal_stop.filled is False

    nonfinite = _simulate(bars, ce=float("nan"))
    assert nonfinite.status == "invalid/nonfinite"
    assert nonfinite.filled is False
    assert nonfinite.gross_r is None

    unknown_scenario = _simulate(bars, scenario="bogus")
    assert unknown_scenario.status == "invalid/scenario"
    assert unknown_scenario.filled is False

    bad_direction = _simulate(bars, direction="sideways")
    assert bad_direction.status == "invalid/direction"
    assert bad_direction.filled is False


def test_record_is_immutable():
    record = _simulate(_session_bars({591: (99.0, 100.5, 99.0, 100.0)}))
    assert isinstance(record.mtm_points, tuple)
    with pytest.raises(FrozenInstanceError):
        record.filled = False  # type: ignore[misc]
    with pytest.raises(TypeError):
        record.flags["sl_first"] = True  # type: ignore[index]


def _five_order_scenarios() -> dict[str, tuple[LimitFillRecord, ...]]:
    bars_tp = _session_bars(
        {
            591: (99.0, 100.5, 97.5, 98.5),
            592: (100.0, 100.5, 97.5, 98.0),
        }
    )
    bars_sl = _session_bars({591: (100.5, 102.0, 97.5, 99.0)})
    bars_prefill = _session_bars({591: (99.0, 99.5, 97.5, 98.5)})
    bars_adverse = _session_bars({591: (100.2, 101.5, 99.5, 100.5)})
    bars_gap = _session_bars(base=99.0)
    del bars_gap[593]
    inputs = (
        ("ORDER-TARGET-THEN-TP", bars_tp, STOP),
        ("ORDER-SL-TP-FILLBAR", bars_sl, STOP),
        ("ORDER-TARGET-PREFILL", bars_prefill, ADVERSE),
        ("ORDER-FILLBAR-ADVERSE", bars_adverse, ADVERSE),
        ("ORDER-COVERAGE-GAP", bars_gap, ADVERSE),
    )
    return {
        order_id: run_limit_scenarios(
            order_id=order_id,
            direction="short",
            ce=CE,
            stop=STOP,
            target=TARGET,
            adverse_extreme=adverse,
            completion_minute=COMPLETION,
            bars_by_minute=bars,
        )
        for order_id, bars, adverse in inputs
    }


def test_ledger_accepts_scenarios_and_rejects_duplicates():
    scenarios = _five_order_scenarios()["ORDER-TARGET-THEN-TP"]
    ledger = LimitFillLedger()
    ledger.add(scenarios[0])
    with pytest.raises(ResearchError) as excinfo:
        ledger.add(scenarios[0])
    assert excinfo.value.code == "duplicate_limit_ledger_record"

    ledger.add_scenarios(scenarios[1:])
    assert ledger.records == scenarios
    assert ledger.for_order("ORDER-TARGET-THEN-TP") == scenarios
    assert ledger.primary_records() == (scenarios[0],)
    with pytest.raises(ResearchError) as excinfo:
        ledger.add(scenarios[2])
    assert excinfo.value.code == "duplicate_limit_ledger_record"

    bars = _session_bars(
        {
            591: (99.0, 100.5, 97.5, 98.5),
            592: (100.0, 100.5, 97.5, 98.0),
        }
    )
    isolated = _simulate(
        bars, adverse_extreme=STOP, order_id="ORDER-TARGET-THEN-TP"
    )
    assert isolated == scenarios[0]
    assert ledger.for_order("ORDER-TARGET-THEN-TP")[0] == isolated
    assert scenarios[0].primary_overwritten is False
    assert scenarios[1].primary_overwritten is False
    assert scenarios[2].primary_overwritten is False


def test_five_order_reconciliation_counts_and_flags():
    scenario_map = _five_order_scenarios()
    ledger = LimitFillLedger()
    for records in scenario_map.values():
        ledger.add_scenarios(records)

    reconciliation = ledger.reconcile()
    assert isinstance(reconciliation, ScenarioReconciliation)
    assert set(reconciliation.counts) == set(SCENARIOS)

    expected_totals = {
        "limit_fill_v1": (5, 2, 2, 0, 1, 0),
        "fill_bar_tp_first": (5, 2, 2, 0, 1, 0),
        "fill_bar_target_first": (5, 1, 3, 0, 1, 0),
    }
    expected_flags = {
        "limit_fill_v1": {
            "sl_first": 1,
            "same_bar_sl_tp": 1,
            "fill_bar_target_not_credited": 1,
            "exit_on_fill_bar": 1,
            "position_open_after_fill_bar": 1,
        },
        "fill_bar_tp_first": {
            "sl_first": 1,
            "same_bar_sl_tp": 1,
            "fill_bar_target_not_credited": 0,
            "exit_on_fill_bar": 2,
            "position_open_after_fill_bar": 0,
        },
        "fill_bar_target_first": {
            "sl_first": 1,
            "same_bar_sl_tp": 1,
            "fill_bar_target_not_credited": 0,
            "exit_on_fill_bar": 1,
            "position_open_after_fill_bar": 0,
        },
    }
    expected_status = {
        "limit_fill_v1": {
            "filled": 2,
            "cancelled/target_prefill": 1,
            "cancelled/fill_bar_adverse_extreme_ambiguous": 1,
            "invalid/limit_coverage_gap": 1,
        },
        "fill_bar_tp_first": {
            "filled": 2,
            "cancelled/target_prefill": 1,
            "cancelled/fill_bar_adverse_extreme_ambiguous": 1,
            "invalid/limit_coverage_gap": 1,
        },
        "fill_bar_target_first": {
            "filled": 1,
            "cancelled/target_before_fill": 1,
            "cancelled/target_prefill": 1,
            "cancelled/fill_bar_adverse_extreme_ambiguous": 1,
            "invalid/limit_coverage_gap": 1,
        },
    }

    for scenario in SCENARIOS:
        counts = reconciliation.counts[scenario]
        assert isinstance(counts, ScenarioCounts)
        assert counts.scenario == scenario
        orders, filled, cancelled, expired, invalid, open_or_censored = (
            expected_totals[scenario]
        )
        assert counts.orders == orders
        assert counts.filled == filled
        assert counts.cancelled == cancelled
        assert counts.expired == expired
        assert counts.invalid == invalid
        assert counts.open_or_censored == open_or_censored
        assert dict(counts.flags) == expected_flags[scenario]
        assert dict(counts.status_counts) == expected_status[scenario]

    assert reconciliation.order_sets_match is True
    assert reconciliation.primary_present_for_all_orders is True
    assert reconciliation.primary_overwritten is False
    assert reconciliation.totals_reconcile is True
    assert reconcile_scenarios(ledger.records) == reconciliation
    assert len(ledger.primary_records()) == 5
    assert ledger.for_order("ORDER-SL-TP-FILLBAR") == scenario_map[
        "ORDER-SL-TP-FILLBAR"
    ]

