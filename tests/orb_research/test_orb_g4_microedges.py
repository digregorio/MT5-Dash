"""Microbordas G4 P1/O1/A1/A2/D1/F1/C1/V1 sobre fixtures congeladas.

Testes sintéticos/offline do módulo puro ``g4_microedges``: nenhum dado real,
motor de ordens, variante ou runtime é exercitado aqui.
"""
from __future__ import annotations

from decimal import Decimal
import json
from pathlib import Path

import pytest

from services.orb_research.contracts import OrbBar
from services.orb_research.g4_microedges import (
    ATR_FIRST_MIDDLE_MINUTE,
    ATR_PERIOD,
    ATR_SEED_AVAILABLE_MINUTE,
    DISPLACEMENT_BODY_MULTIPLIER,
    FVG_MIN_GAP_FRACTION,
    LIMIT_CUTOFF_MINUTE,
    LIMIT_VALIDITY_BARS,
    OB_LOOKBACK,
    PIVOT_MAX_OFFSET,
    PIVOT_MIN_OFFSET,
    PIVOT_TOTAL_LOOKBACK,
    SESSION_START_MINUTE,
    FvgTiming,
    compute_atr14_for_middle,
    evaluate_displacement,
    evaluate_fvg,
    evaluate_limit_touch,
    evaluate_limit_validity,
    fvg_timing,
    ob_search_interval,
    pivot_required_interval,
    select_opposite_pivot,
    select_order_block,
    validate_atr_value,
    validate_or15_range,
    wilder_atr14_from_true_ranges,
)
from services.research.contracts import ResearchError

REPO_ROOT = Path(__file__).resolve().parents[2]
FIXTURE_PACK_PATH = (
    REPO_ROOT / "tests/orb_research/fixtures/orb_g4_microedges_v1.json"
)


def _load_cases() -> dict[str, dict]:
    with FIXTURE_PACK_PATH.open(encoding="utf-8") as handle:
        pack = json.load(handle)
    return {case["id"]: case for case in pack["cases"]}


CASES = _load_cases()
NON_X1_IDS = sorted(
    case_id for case_id, case in CASES.items() if case["rule"] != "G4-X1"
)


def _dec(value: object) -> Decimal:
    return Decimal(str(value))


def _bar(minute: int, *, low: float, high: float | None = None) -> OrbBar:
    if high is None:
        high = low + 10.0
    mid = (low + high) / 2.0
    return OrbBar(epoch_utc=minute, open=mid, high=high, low=low, close=mid)


def _doji_bar(minute: int) -> OrbBar:
    return OrbBar(epoch_utc=minute, open=150.0, high=151.0, low=149.0, close=150.0)


def _ob_candle(
    minute: int, *, open_: float, close: float, low: float, high: float
) -> OrbBar:
    return OrbBar(epoch_utc=minute, open=open_, high=high, low=low, close=close)


def _atr_session_bars(
    missing: int | None = None, *, start: int = 570, end: int = 584
) -> dict[int, OrbBar]:
    """Sessão 09:30-09:44 com TR=2 em todo minuto 09:31-09:44."""
    return {
        minute: OrbBar(
            epoch_utc=minute, open=100.0, high=100.0, low=98.0, close=100.0
        )
        for minute in range(start, end + 1)
        if minute != missing
    }


def test_frozen_constants_match_protocol():
    assert SESSION_START_MINUTE == 570
    assert ATR_PERIOD == 14
    assert ATR_SEED_AVAILABLE_MINUTE == 584
    assert ATR_FIRST_MIDDLE_MINUTE == 585
    assert PIVOT_MIN_OFFSET == 30
    assert PIVOT_MAX_OFFSET == 3
    assert PIVOT_TOTAL_LOOKBACK == 32
    assert OB_LOOKBACK == 10
    assert LIMIT_VALIDITY_BARS == 5
    assert LIMIT_CUTOFF_MINUTE == 630
    assert DISPLACEMENT_BODY_MULTIPLIER == Decimal("1.5")
    assert FVG_MIN_GAP_FRACTION == Decimal("0.10")


def test_non_x1_fixture_coverage():
    assert len(NON_X1_IDS) == 43
    assert {CASES[case_id]["rule"] for case_id in NON_X1_IDS} == {
        "G4-P1",
        "G4-O1",
        "G4-A1",
        "G4-A2",
        "G4-D1",
        "G4-F1",
        "G4-C1",
        "G4-V1",
    }


def _run_pivot_fixture(case: dict) -> None:
    data, expected = case["input"], case["expected"]
    s = data["s"]
    if "required_interval" in data:
        assert list(pivot_required_interval(s)) == data["required_interval"]
        first, last = data["required_interval"]
        bars = {
            minute: _bar(minute, low=200.0)
            for minute in range(first, last + 1)
            if minute != data["missing_minute"]
        }
        older = data["valid_older_pivot"]
        bars[older] = _bar(older, low=100.0)
        for neighbor in (older - 2, older - 1, older + 1, older + 2):
            if neighbor in bars:
                bars[neighbor] = _bar(neighbor, low=102.0)
        result = select_opposite_pivot(
            sweep_minute=s, direction="short", bars_by_minute=bars
        )
        assert result.status == expected["status"]
        assert result.selected_p is None
        assert result.level is None
        return

    assert pivot_required_interval(s) == (s - 32, s - 1)
    bars = {minute: _bar(minute, low=200.0) for minute in range(s - 32, s)}
    if "valid_candidates" in data:
        direction = data.get("direction", "short")
        for center in data["valid_candidates"]:
            bars[center] = _bar(center, low=100.0)
            for neighbor in (center - 2, center - 1, center + 1, center + 2):
                bars[neighbor] = _bar(neighbor, low=102.0)
    else:
        direction = data["direction"]
        p = data["p"]
        bars[p] = _bar(p, low=data["pivot_low"])
        for offset, neighbor_low in zip((-2, -1, 1, 2), data["neighbor_lows"]):
            minute = p + offset
            if minute in bars:
                bars[minute] = _bar(minute, low=neighbor_low)

    result = select_opposite_pivot(
        sweep_minute=s, direction=direction, bars_by_minute=bars
    )
    assert result.status == expected["status"]
    if expected["status"] == "selected":
        assert result.selected_p == expected["selected_p"]
        if "level" in expected:
            assert result.level == _dec(expected["level"])
        else:
            assert result.level == Decimal("100")
    else:
        assert result.selected_p is None
        assert result.level is None
        if "reason" in expected:
            assert result.reason == expected["reason"]


def _run_ob_fixture(case: dict) -> None:
    data, expected = case["input"], case["expected"]
    s, d = data["s"], data["d"]
    direction = data.get("direction", "short")
    first, last = max(s, d - 10), d - 1
    assert ob_search_interval(s, d) == (first, last)

    if "missing_i" in data:
        assert list(data["search_interval"]) == [first, last]
        bars = {
            i: _doji_bar(i)
            for i in range(first, last + 1)
            if i != data["missing_i"]
        }
        older = data["valid_older_ob"]
        bars[older] = _ob_candle(
            older, open_=101.0, close=103.0, low=100.0, high=104.0
        )
        result = select_order_block(
            sweep_minute=s,
            displacement_minute=d,
            direction=direction,
            bars_by_minute=bars,
        )
        assert result.status == expected["status"]
        assert result.selected_i is None
        assert result.zone_low is None and result.zone_high is None
        return

    bars = {i: _doji_bar(i) for i in range(first, last + 1)}
    for candle in data["candles"]:
        if first <= candle["i"] <= last:
            bars[candle["i"]] = _ob_candle(
                candle["i"],
                open_=candle["open"],
                close=candle["close"],
                low=candle["low"],
                high=candle["high"],
            )

    result = select_order_block(
        sweep_minute=s,
        displacement_minute=d,
        direction=direction,
        bars_by_minute=bars,
    )
    assert result.status == expected["status"]
    if expected["status"] == "selected":
        assert result.selected_i == expected["selected_i"]
        if "zone" in expected:
            assert [result.zone_low, result.zone_high] == [
                _dec(value) for value in expected["zone"]
            ]
        if "midpoint" in expected:
            assert result.midpoint == _dec(expected["midpoint"])
    else:
        assert result.selected_i is None
    if "doji_rejected_i" in expected:
        assert result.skipped_doji[0] == expected["doji_rejected_i"]


def _run_atr_fixture(case: dict) -> None:
    data, expected = case["input"], case["expected"]
    case_id = case["id"]
    if case_id == "A1-WILDER-GOLDEN":
        trs = data["true_ranges"]
        seed = wilder_atr14_from_true_ranges(trs[:14])
        assert seed == _dec(expected["seed_atr"])
        next_atr = wilder_atr14_from_true_ranges(trs)
        assert next_atr == Decimal(15) / Decimal(7)
        assert float(next_atr) == expected["next_atr"]
        assert ATR_SEED_AVAILABLE_MINUTE == expected["seed_available_minute"]
        assert ATR_FIRST_MIDDLE_MINUTE == expected["first_middle_minute"]
        return
    if case_id == "A1-FIRST-AVAILABLE-0944":
        assert data["session_start"] == SESSION_START_MINUTE
        assert data["prior_atr_minute"] == ATR_SEED_AVAILABLE_MINUTE
        assert data["middle_minute"] == ATR_FIRST_MIDDLE_MINUTE
        bars = _atr_session_bars()
        result = compute_atr14_for_middle(bars, data["middle_minute"])
        assert result.status == expected["status"]
        assert result.atr_minute == expected["atr_minute"]
        assert result.atr == Decimal("2")
        assert result.uses_middle_bar_in_atr is expected["uses_middle_bar_in_atr"]
        altered = dict(bars)
        altered[data["middle_minute"]] = OrbBar(
            epoch_utc=data["middle_minute"],
            open=500.0,
            high=600.0,
            low=400.0,
            close=550.0,
        )
        assert (
            compute_atr14_for_middle(altered, data["middle_minute"])
            == result
        )
        return
    if case_id == "A1-WARMUP-0943":
        result = compute_atr14_for_middle(_atr_session_bars(end=583), data["middle_minute"])
        assert result.status == expected["status"]
        assert result.atr is None
        empty = compute_atr14_for_middle({}, data["middle_minute"])
        assert empty.status == expected["status"]
        return
    if case_id == "A1-GAP":
        assert data["required_interval"] == [SESSION_START_MINUTE, 584]
        bars = _atr_session_bars(missing=data["missing_minute"])
        result = compute_atr14_for_middle(bars, data["middle_minute"])
        assert result.status == expected["status"]
        assert result.atr is None
        return
    raise AssertionError(f"fixture A1 desconhecida: {case_id}")


def _run_atr_degeneracy_fixture(case: dict) -> None:
    data, expected = case["input"], case["expected"]
    case_id = case["id"]
    if case_id == "A2-ATR-ZERO":
        result = validate_atr_value(
            data["atr"],
            warmup_complete=data["warmup_complete"],
            contiguous=data["contiguous"],
        )
        assert result.status == expected["status"]
        assert result.atr is None
        displacement = evaluate_displacement(
            direction="short", open=110, high=112, low=100, close=103, atr=data["atr"]
        )
        assert displacement.displacement is expected["displacement"]
        assert displacement.reason == "atr_nonpositive"
        fvg = evaluate_fvg(
            direction="short",
            atr=data["atr"],
            middle_displacement=True,
            low_a=105,
            high_c=104.8,
        )
        assert fvg.fvg is expected["fvg"]
        return
    if case_id == "A2-NONFINITE":
        representation = data["atr_representation"]
        assert representation == "NaN"
        for bad in (float("nan"), "NaN"):
            result = validate_atr_value(
                bad,
                warmup_complete=data["warmup_complete"],
                contiguous=data["contiguous"],
            )
            assert result.status == expected["status"]
            assert result.atr is None
        displacement = evaluate_displacement(
            direction="short",
            open=110,
            high=112,
            low=100,
            close=103,
            atr=float("nan"),
        )
        assert displacement.displacement is expected["displacement"]
        assert displacement.status == "invalid/nonfinite"
        fvg = evaluate_fvg(
            direction="short",
            atr=float("nan"),
            middle_displacement=True,
            low_a=105,
            high_c=104.8,
        )
        assert fvg.fvg is expected["fvg"]
        assert fvg.status == "invalid/nonfinite"
        return
    if case_id == "A2-RANGE-ZERO":
        result = validate_or15_range(data["range_high"], data["range_low"])
        assert result.status == expected["status"]
        assert result.trade_allowed is expected["trade"]
        assert result.initial_risk is expected["initial_risk"]
        return
    if case_id == "A2-BAR-RANGE-ZERO":
        result = evaluate_displacement(
            direction=data["direction"],
            open=data["open"],
            high=data["high"],
            low=data["low"],
            close=data["close"],
            atr=data["atr"],
        )
        assert result.displacement is expected["displacement"]
        assert result.reason == expected["reason"]
        assert result.quartile_boundary is expected["quartile"]
        return
    raise AssertionError(f"fixture A2 desconhecida: {case_id}")


def _run_displacement_fixture(case: dict) -> None:
    data, expected = case["input"], case["expected"]
    result = evaluate_displacement(
        direction=data["direction"],
        open=data["open"],
        high=data["high"],
        low=data["low"],
        close=data["close"],
        atr=data["atr"],
    )
    assert result.displacement is expected["displacement"]
    for field in ("body", "minimum_body", "quartile_boundary"):
        if field in expected:
            assert getattr(result, field) == _dec(expected[field])
    if "reason" in expected:
        assert result.reason == expected["reason"]
    assert result.minimum_body == _dec("1.5") * _dec(data["atr"])


def _run_fvg_fixture(case: dict) -> None:
    data, expected = case["input"], case["expected"]
    if "completion_minute" in data:
        timing = fvg_timing(data["completion_minute"])
        assert timing == FvgTiming(
            known_at_close=expected["known_at_close"],
            first_activation_minute=expected["first_activation_minute"],
            fill_on_completion_bar=expected["fill_on_completion_bar"],
        )
        return
    kwargs: dict[str, object] = {
        "direction": data["direction"],
        "atr": data["atr"],
        "middle_displacement": data["middle_displacement"],
    }
    for key in ("low_a", "high_c", "high_a", "low_c"):
        if key in data:
            kwargs[key] = data[key]
    result = evaluate_fvg(**kwargs)
    assert result.fvg is expected["fvg"]
    if "gap" in expected:
        assert result.gap == _dec(expected["gap"])
    if "minimum_gap" in expected:
        assert result.minimum_gap == _dec(expected["minimum_gap"])
    if "reason" in expected:
        assert result.reason == expected["reason"]
    if result.fvg:
        assert [result.zone_low, result.zone_high] == [
            _dec(value) for value in expected["zone"]
        ]
        assert result.ce == _dec(expected["ce"])
        assert result.minimum_gap == _dec("0.10") * _dec(data["atr"])


def _run_ce_fixture(case: dict) -> None:
    data, expected = case["input"], case["expected"]
    result = evaluate_limit_touch(
        direction=data["direction"],
        ce=data["ce"],
        stop=data["stop"],
        target=data["target"],
        bar_open=data["open"],
        bar_high=data["high"],
        bar_low=data["low"],
    )
    if "status" in expected:
        assert result.status == expected["status"]
    assert result.filled is expected["filled"]
    if expected["filled"]:
        assert result.fill_price == _dec(expected["fill_price"])
        assert result.price_improvement == _dec(expected["price_improvement"])
        assert result.geometry_valid is True
        expected_gap = (
            data["open"] > data["ce"]
            if data["direction"] == "short"
            else data["open"] < data["ce"]
        )
        assert result.gap_through_level is expected_gap
    else:
        assert result.fill_price is None
        assert result.geometry_valid is False


def _run_validity_fixture(case: dict) -> None:
    data, expected = case["input"], case["expected"]
    completion = data["completion_minute"]
    present: list[int] | None = None
    if "missing_minute" in data:
        first, last = data["required_interval"]
        assert (first, last) == (completion + 1, completion + 5)
        present = [
            minute
            for minute in range(completion + 1, completion + 6)
            if minute != data["missing_minute"]
        ]
    result = evaluate_limit_validity(
        completion_minute=completion,
        first_touch_minute=data["first_touch_minute"],
        present_minutes=present,
        contiguous=data.get("contiguous", True),
    )
    assert result.status == expected["status"]
    assert result.fill_minute == expected["fill_minute"]
    if "eligible_minutes" in expected:
        assert list(result.eligible_minutes) == expected["eligible_minutes"]
    if "fill_ordinal" in expected:
        assert result.fill_ordinal == expected["fill_ordinal"]
    if "eligible" in expected:
        assert result.eligible is expected["eligible"]
    assert result.postponed is expected.get("postponed", False)


@pytest.mark.parametrize("case_id", NON_X1_IDS)
def test_non_x1_fixture(case_id: str):
    case = CASES[case_id]
    rule = case["rule"]
    runners = {
        "G4-P1": _run_pivot_fixture,
        "G4-O1": _run_ob_fixture,
        "G4-A1": _run_atr_fixture,
        "G4-A2": _run_atr_degeneracy_fixture,
        "G4-D1": _run_displacement_fixture,
        "G4-F1": _run_fvg_fixture,
        "G4-C1": _run_ce_fixture,
        "G4-V1": _run_validity_fixture,
    }
    runners[rule](case)


def test_pivot_long_mirror_and_strict_tie():
    s = 40
    bars = {minute: _bar(minute, low=290.0, high=300.0) for minute in range(s - 32, s)}
    center = 20
    bars[center] = _bar(center, low=300.0, high=320.0)
    for neighbor in (center - 2, center - 1, center + 1, center + 2):
        bars[neighbor] = _bar(neighbor, low=290.0, high=310.0)
    result = select_opposite_pivot(
        sweep_minute=s, direction="long", bars_by_minute=bars
    )
    assert result.status == "selected"
    assert result.selected_p == center
    assert result.level == Decimal("320")

    tied = dict(bars)
    tied[center + 1] = _bar(center + 1, low=290.0, high=320.0)
    tied_result = select_opposite_pivot(
        sweep_minute=s, direction="long", bars_by_minute=tied
    )
    assert tied_result.status == "no_structure/pivot_unavailable"
    assert tied_result.selected_p is None
    assert tied_result.reason == "tie"


def test_pivot_missing_earliest_required_bar_has_no_fallback():
    s = 40
    bars = {
        minute: _bar(minute, low=200.0)
        for minute in range(s - 32, s)
        if minute != s - 32
    }
    bars[20] = _bar(20, low=100.0)
    for neighbor in (18, 19, 21, 22):
        bars[neighbor] = _bar(neighbor, low=102.0)
    result = select_opposite_pivot(
        sweep_minute=s, direction="short", bars_by_minute=bars
    )
    assert result.status == "invalid/pivot_coverage_gap"
    assert result.selected_p is None
    assert result.level is None


def test_ob_long_mirror_and_displacement_bar_never_participates():
    s, d = 0, 20
    first, last = ob_search_interval(s, d)
    assert (first, last) == (10, 19)
    assert ob_search_interval(12, 15) == (12, 14)

    bars = {i: _doji_bar(i) for i in range(first, last + 1)}
    bars[d] = _ob_candle(d, open_=104.0, close=101.0, low=100.0, high=105.0)
    excluded = select_order_block(
        sweep_minute=s, displacement_minute=d, direction="long", bars_by_minute=bars
    )
    assert excluded.status == "no_structure/ob_unavailable"
    assert excluded.selected_i is None

    bars[19] = _ob_candle(19, open_=103.0, close=101.0, low=100.0, high=104.0)
    selected = select_order_block(
        sweep_minute=s, displacement_minute=d, direction="long", bars_by_minute=bars
    )
    assert selected.status == "selected"
    assert selected.selected_i == 19
    assert (selected.zone_low, selected.zone_high) == (
        Decimal("100"),
        Decimal("104"),
    )
    assert selected.midpoint == Decimal("102")


def test_ob_gap_at_earliest_bar_has_no_fallback():
    bars = {i: _doji_bar(i) for i in range(10, 20) if i != 10}
    bars[19] = _ob_candle(19, open_=102.0, close=103.0, low=101.0, high=103.5)
    result = select_order_block(
        sweep_minute=0, displacement_minute=20, direction="short", bars_by_minute=bars
    )
    assert result.status == "invalid/ob_coverage_gap"
    assert result.selected_i is None


def test_atr_validation_precedence_and_bounds():
    assert validate_atr_value(float("nan"), warmup_complete=False).status == (
        "invalid/atr_warmup"
    )
    assert validate_atr_value(0, contiguous=False).status == "invalid/atr_coverage_gap"
    assert validate_atr_value(float("inf"), contiguous=False).status == (
        "invalid/atr_coverage_gap"
    )
    assert validate_atr_value(-2).status == "invalid/atr_nonpositive"
    assert validate_atr_value(0).status == "invalid/atr_nonpositive"
    assert validate_atr_value(float("nan")).status == "invalid/nonfinite"
    assert validate_atr_value("NaN").status == "invalid/nonfinite"
    ok = validate_atr_value(Decimal("2.5"))
    assert ok.status == "available"
    assert ok.atr == Decimal("2.5")
    assert ok.uses_middle_bar_in_atr is False


def test_wilder_requires_fourteen_finite_true_ranges():
    with pytest.raises(ResearchError):
        wilder_atr14_from_true_ranges([2] * 13)
    with pytest.raises(ResearchError):
        wilder_atr14_from_true_ranges([2] * 14 + [float("nan")])


def test_compute_atr_uses_previous_close_in_true_range():
    bars = _atr_session_bars()
    # 09:30 close=100; 09:31 high=103/low=102.5/close=103:
    # TR = max(0.5, |103-100|=3, |102.5-100|=2.5) = 3 (não high-low).
    bars[571] = OrbBar(
        epoch_utc=571, open=102.5, high=103.0, low=102.5, close=103.0
    )
    # 09:32..09:44 mantêm close=103 e range 2 -> TR=2 em cada barra.
    for minute in range(572, 585):
        bars[minute] = OrbBar(
            epoch_utc=minute, open=103.0, high=103.0, low=101.0, close=103.0
        )
    result = compute_atr14_for_middle(bars, 585)
    assert result.status == "available"
    assert result.atr_minute == 584
    # Seed: (3 + 13*2) / 14 = 29/14.
    assert result.atr == Decimal(29) / Decimal(14)


def test_or15_range_validation_boundaries():
    valid = validate_or15_range(115, 105)
    assert valid.status == "valid"
    assert valid.width == Decimal("10")
    assert valid.trade_allowed is True
    assert validate_or15_range(100, 110).status == "invalid/range_invalid"
    assert validate_or15_range(float("nan"), 105).status == "invalid/nonfinite"
    assert validate_or15_range(110, 110).status == "invalid/range_zero"


def test_displacement_decimal_equality_and_guards():
    exact = evaluate_displacement(
        direction="short", open=104.8, high=106, low=104, close=104.5, atr=0.2
    )
    assert exact.displacement is True
    assert exact.body == Decimal("0.3")
    assert exact.minimum_body == Decimal("0.3")
    assert exact.quartile_boundary == Decimal("104.5")

    quartile = evaluate_displacement(
        direction="short", open=106, high=106, low=104, close=104.51, atr=0.2
    )
    assert quartile.displacement is False
    assert quartile.reason == "quartile"

    long_exact = evaluate_displacement(
        direction="long", open=105.2, high=106, low=104, close=105.5, atr=0.2
    )
    assert long_exact.displacement is True
    assert long_exact.body == Decimal("0.3")
    assert long_exact.minimum_body == Decimal("0.3")
    assert long_exact.quartile_boundary == Decimal("105.5")

    wrong_way = evaluate_displacement(
        direction="short", open=100, high=112, low=100, close=103, atr=2
    )
    assert wrong_way.displacement is False
    assert wrong_way.reason == "direction"

    inverted = evaluate_displacement(
        direction="short", open=100, high=99, low=100, close=99, atr=2
    )
    assert inverted.displacement is False
    assert inverted.reason == "range_invalid"

    nonpositive = evaluate_displacement(
        direction="short", open=110, high=112, low=100, close=103, atr=-1
    )
    assert nonpositive.displacement is False
    assert nonpositive.reason == "atr_nonpositive"

    nonfinite = evaluate_displacement(
        direction="short", open=110, high=112, low=100, close=float("nan"), atr=2
    )
    assert nonfinite.displacement is False
    assert nonfinite.status == "invalid/nonfinite"
    assert nonfinite.reason == "nonfinite"


def test_fvg_decimal_equality_strict_gap_and_guards():
    exact = evaluate_fvg(
        direction="short",
        atr=3,
        middle_displacement=True,
        low_a=105.3,
        high_c=105.0,
    )
    assert exact.fvg is True
    assert exact.gap == Decimal("0.3")
    assert exact.minimum_gap == Decimal("0.30")
    assert (exact.zone_low, exact.zone_high) == (Decimal("105.0"), Decimal("105.3"))
    assert exact.ce == Decimal("105.15")

    below = evaluate_fvg(
        direction="short",
        atr=3,
        middle_displacement=True,
        low_a=105.3,
        high_c=105.01,
    )
    assert below.fvg is False
    assert below.gap == Decimal("0.29")
    assert below.reason == "gap_below_minimum"

    strict = evaluate_fvg(
        direction="short",
        atr=3,
        middle_displacement=True,
        low_a=105.3,
        high_c=105.3,
    )
    assert strict.fvg is False
    assert strict.gap == Decimal("0")
    assert strict.reason == "strict_equality"

    no_displacement = evaluate_fvg(
        direction="short",
        atr=2,
        middle_displacement=False,
        low_a=105,
        high_c=104.8,
    )
    assert no_displacement.fvg is False
    assert no_displacement.reason == "middle_displacement_required"

    bullish_below = evaluate_fvg(
        direction="long",
        atr=2,
        middle_displacement=True,
        high_a=100,
        low_c=100.19,
    )
    assert bullish_below.fvg is False
    assert bullish_below.reason == "gap_below_minimum"

    assert evaluate_fvg(
        direction="short",
        atr=0,
        middle_displacement=True,
        low_a=105,
        high_c=104.8,
    ).fvg is False
    assert evaluate_fvg(
        direction="short",
        atr=float("nan"),
        middle_displacement=True,
        low_a=105,
        high_c=104.8,
    ).fvg is False


def test_limit_touch_no_touch_long_gap_through_and_geometry():
    no_touch = evaluate_limit_touch(
        direction="short",
        ce=104.9,
        stop=112,
        target=100,
        bar_open=104.5,
        bar_high=104.8,
        bar_low=100.0,
    )
    assert no_touch.status == "no_fill"
    assert no_touch.filled is False
    assert no_touch.fill_price is None
    assert no_touch.geometry_valid is True

    long_gap = evaluate_limit_touch(
        direction="long",
        ce=100.1,
        stop=99,
        target=105,
        bar_open=99.5,
        bar_high=101.0,
        bar_low=99.4,
    )
    assert long_gap.status == "filled"
    assert long_gap.filled is True
    assert long_gap.fill_price == Decimal("100.1")
    assert long_gap.price_improvement == Decimal("0")
    assert long_gap.gap_through_level is True

    long_reject = evaluate_limit_touch(
        direction="long",
        ce=100.0,
        stop=101.0,
        target=105.0,
        bar_open=100.5,
        bar_high=101.0,
        bar_low=99.5,
    )
    assert long_reject.status == "invalid/limit_geometry"
    assert long_reject.filled is False
    assert long_reject.fill_price is None
    assert long_reject.geometry_valid is False


def test_limit_validity_cutoff_no_touch_and_gap_precedence():
    cutoff_touch = evaluate_limit_validity(
        completion_minute=628, first_touch_minute=630
    )
    assert cutoff_touch.status == "expired/cutoff"
    assert cutoff_touch.eligible is False
    assert cutoff_touch.fill_minute is None
    assert cutoff_touch.eligible_minutes == (629,)

    no_touch_truncated = evaluate_limit_validity(
        completion_minute=628, first_touch_minute=None
    )
    assert no_touch_truncated.status == "expired/cutoff"
    assert no_touch_truncated.eligible_minutes == (629,)

    no_touch_window = evaluate_limit_validity(
        completion_minute=627, first_touch_minute=None
    )
    assert no_touch_window.status == "expired/cutoff"
    assert no_touch_window.eligible_minutes == (628, 629)

    no_touch_full = evaluate_limit_validity(
        completion_minute=624, first_touch_minute=None
    )
    assert no_touch_full.status == "expired/limit_validity"
    assert no_touch_full.eligible_minutes == (625, 626, 627, 628, 629)

    no_eligible = evaluate_limit_validity(
        completion_minute=629, first_touch_minute=630
    )
    assert no_eligible.status == "expired/cutoff"
    assert no_eligible.eligible_minutes == ()
    assert no_eligible.fill_minute is None

    gap_flag = evaluate_limit_validity(
        completion_minute=590,
        first_touch_minute=592,
        contiguous=False,
    )
    assert gap_flag.status == "invalid/limit_coverage_gap"
    assert gap_flag.fill_minute is None
    assert gap_flag.postponed is False

    gap_later = evaluate_limit_validity(
        completion_minute=590,
        first_touch_minute=592,
        present_minutes=[591, 592, 593, 595],
    )
    assert gap_later.status == "invalid/limit_coverage_gap"
    assert gap_later.fill_minute is None
    assert gap_later.postponed is False

    first_bar = evaluate_limit_validity(
        completion_minute=590, first_touch_minute=591
    )
    assert first_bar.status == "filled"
    assert first_bar.fill_minute == 591
    assert first_bar.fill_ordinal == 1
    assert first_bar.eligible is True
    assert first_bar.eligible_minutes == (591, 592, 593, 594, 595)

    sixth = evaluate_limit_validity(
        completion_minute=590, first_touch_minute=596
    )
    assert sixth.status == "expired/limit_validity"
    assert sixth.fill_minute is None
    assert sixth.postponed is False
