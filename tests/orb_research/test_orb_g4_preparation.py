"""Integridade da preparação G4: somente artefatos declarativos sintéticos.

Estes testes não importam nem implementam motor limite/variantes. Eles provam
schema, cobertura e exemplos numéricos do protocolo candidato, nunca desempenho.
"""
from __future__ import annotations

import copy
import hashlib
import json
import math
from pathlib import Path
import subprocess

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
FIXTURE_PACK_PATH = (
    REPO_ROOT / "tests/orb_research/fixtures/orb_g4_microedges_v1.json"
)
MANIFEST_PATH = (
    REPO_ROOT / "docs/forensics/evidence/orb-reversal-g4/preparation_manifest.json"
)
SPEC_PATH = (
    REPO_ROOT / "docs/superpowers/specs/2026-12-17-orb-g4-preparation-design.md"
)
PRIMARY_MANIFEST_PATH = (
    REPO_ROOT / "docs/forensics/evidence/orb-reversal-g1/final_manifest.json"
)

REQUIRED_CASES = {
    "P1-EARLIEST-INCLUSIVE",
    "P1-LATEST-INCLUSIVE",
    "P1-TOO-OLD",
    "P1-CONFIRMED-ON-SWEEP",
    "P1-TIE-REJECTED",
    "P1-MOST-RECENT",
    "P1-GAP-NO-FALLBACK",
    "O1-SWEEP-INCLUSIVE",
    "O1-TEN-BAR-OLDEST",
    "O1-ELEVEN-BARS-EXCLUDED",
    "O1-DOJI-SKIPPED",
    "O1-LAST-OPPOSITE",
    "O1-DISPLACEMENT-EXCLUDED",
    "O1-GAP-INVALID",
    "A1-WILDER-GOLDEN",
    "A1-FIRST-AVAILABLE-0944",
    "A1-WARMUP-0943",
    "A1-GAP",
    "A2-ATR-ZERO",
    "A2-NONFINITE",
    "A2-RANGE-ZERO",
    "A2-BAR-RANGE-ZERO",
    "D1-SHORT-EXACT-ACCEPT",
    "D1-SHORT-QUARTILE-REJECT",
    "D1-LONG-EXACT-ACCEPT",
    "D1-LONG-QUARTILE-REJECT",
    "D1-BODY-EXACT-ACCEPT",
    "D1-BODY-REJECT",
    "D1-DOJI-REJECT",
    "F1-BEARISH-GAP-EXACT-ACCEPT",
    "F1-BEARISH-EQUAL-REJECT",
    "F1-GAP-BELOW-REJECT",
    "F1-BULLISH-GAP-EXACT-ACCEPT",
    "F1-KNOWN-ONLY-THIRD-CLOSE",
    "C1-SELL-EQUAL-FILL",
    "C1-BUY-EQUAL-FILL",
    "C1-NO-IMPROVEMENT-SELL",
    "C1-GEOMETRY-REJECT",
    "V1-FIFTH-INCLUSIVE",
    "V1-SIXTH-EXCLUDED",
    "V1-CUTOFF-1029",
    "V1-CUTOFF-1030",
    "V1-GAP",
    "X1-TARGET-PREFILL-CANCELS",
    "X1-FILL-SL",
    "X1-FILL-SL-TP",
    "X1-FILL-ADVERSE-CANCELS",
    "X1-FILL-ADVERSE-SL-WINS",
    "X1-ADVERSE-EQUALITY-CONTINUES",
    "X1-TARGET-ONLY-THEN-TP",
    "X1-TARGET-ONLY-THEN-SL",
    "X1-TARGET-ONLY-SESSION-CLOSE",
    "X1-SENSITIVITY-TP-FIRST",
    "X1-SENSITIVITY-TARGET-FIRST",
}

REQUIRED_RULES = {
    "G4-P1",
    "G4-O1",
    "G4-A1",
    "G4-A2",
    "G4-D1",
    "G4-F1",
    "G4-C1",
    "G4-V1",
    "G4-X1",
}


def load_json(path: Path):
    with path.open(encoding="utf-8") as handle:
        return json.load(handle)


def text_lf_sha256(path: Path) -> str:
    normalized = path.read_bytes().replace(b"\r\n", b"\n").replace(b"\r", b"\n")
    return hashlib.sha256(normalized).hexdigest()


def case_by_id() -> dict[str, dict]:
    pack = load_json(FIXTURE_PACK_PATH)
    return {case["id"]: case for case in pack["cases"]}


def _walk(value):
    if isinstance(value, dict):
        for key, item in value.items():
            yield key
            yield from _walk(item)
    elif isinstance(value, list):
        for item in value:
            yield from _walk(item)
    else:
        yield value


def _close(actual: float, expected: float) -> bool:
    return math.isclose(actual, expected, rel_tol=0.0, abs_tol=1e-12)


def _assert_tracked_and_not_ignored(path: Path):
    relative = path.relative_to(REPO_ROOT).as_posix()
    ignored = subprocess.run(
        ["git", "check-ignore", "-q", "--no-index", "--", relative],
        cwd=REPO_ROOT,
        check=False,
    )
    assert ignored.returncode == 1, f"path ignorado: {relative}"
    tracked = subprocess.run(
        ["git", "ls-files", "--error-unmatch", "--", relative],
        cwd=REPO_ROOT,
        capture_output=True,
        check=False,
    )
    assert tracked.returncode == 0, f"path não rastreado: {relative}"


def _assert_manifest_gate(manifest: dict):
    assert manifest["limit_engine_implemented"] is False
    assert manifest["variant_status"] == {
        "S1": "blocked_pending_g4_review",
        "S2": "blocked_pending_g4_review",
        "I1": "blocked_pending_g4_review",
        "J1": "blocked_pending_g4_review",
        "T1": "blocked_pending_g4_review",
        "O1": "blocked_missing_data",
    }


def _assert_pivot_semantics(case: dict):
    data, expected = case["input"], case["expected"]
    if "required_interval" in data:
        first, last = data["required_interval"]
        assert first <= data["missing_minute"] <= last
        assert expected["status"] == "invalid/pivot_coverage_gap"
        assert expected["fallback_used"] is False
        return
    if "valid_candidates" in data:
        assert expected["selected_p"] == max(data["valid_candidates"])
        return

    s, p = data["s"], data["p"]
    strict = all(data["pivot_low"] < low for low in data["neighbor_lows"])
    eligible = (
        s - 30 <= p <= s - 3
        and data["confirmation"] == p + 2
        and data["confirmation"] < s
        and data["contiguous"]
        and strict
    )
    if eligible:
        assert expected["status"] == "selected"
        assert expected["selected_p"] == p
        assert expected["level"] == data["pivot_low"]
    else:
        assert expected["status"] == "no_structure/pivot_unavailable"
        assert expected["selected_p"] is None


def _assert_ob_semantics(case: dict):
    data, expected = case["input"], case["expected"]
    if "missing_i" in data:
        first, last = data["search_interval"]
        assert first <= data["missing_i"] <= last
        assert expected["status"] == "invalid/ob_coverage_gap"
        assert expected["fallback_used"] is False
        return

    first = max(data["s"], data["d"] - 10)
    candidates = []
    for candle in data["candles"]:
        opposite = (
            candle["close"] > candle["open"]
            if data["direction"] == "short"
            else candle["close"] < candle["open"]
        )
        if first <= candle["i"] <= data["d"] - 1 and opposite:
            candidates.append(candle)
    if not candidates:
        assert expected["status"] == "no_structure/ob_unavailable"
        assert expected["selected_i"] is None
        return

    selected = max(candidates, key=lambda candle: candle["i"])
    assert expected["status"] == "selected"
    assert expected["selected_i"] == selected["i"]
    if "zone" in expected:
        assert expected["zone"] == [selected["low"], selected["high"]]
    if "midpoint" in expected:
        assert _close(expected["midpoint"], (selected["low"] + selected["high"]) / 2)


def _assert_fvg_semantics(case: dict):
    data, expected = case["input"], case["expected"]
    if "completion_minute" in data:
        assert expected["known_at_close"] == data["completion_minute"]
        assert expected["first_activation_minute"] == data["completion_minute"] + 1
        assert expected["fill_on_completion_bar"] is False
        return

    if data["direction"] == "short":
        gap = data["low_a"] - data["high_c"]
        zone = [data["high_c"], data["low_a"]]
    else:
        gap = data["low_c"] - data["high_a"]
        zone = [data["high_a"], data["low_c"]]
    fvg = data["middle_displacement"] and gap > 0 and gap >= 0.10 * data["atr"]
    assert expected["fvg"] is fvg
    if "gap" in expected:
        assert _close(expected["gap"], gap)
    if fvg:
        assert expected["zone"] == zone
        assert _close(expected["ce"], (zone[0] + zone[1]) / 2)


def _assert_ce_semantics(case: dict):
    data, expected = case["input"], case["expected"]
    if data["direction"] == "short":
        geometry = data["stop"] > data["ce"] > data["target"]
        touched = data["high"] >= data["ce"]
    else:
        geometry = data["stop"] < data["ce"] < data["target"]
        touched = data["low"] <= data["ce"]
    filled = geometry and touched
    assert expected["filled"] is filled
    if filled:
        assert _close(expected["fill_price"], data["ce"])
        assert expected["price_improvement"] == 0
    else:
        assert expected["status"] == "invalid/limit_geometry"
        assert expected["fill_price"] is None


def _assert_validity_semantics(case: dict):
    data, expected = case["input"], case["expected"]
    if "missing_minute" in data:
        first, last = data["required_interval"]
        assert first <= data["missing_minute"] <= last
        assert expected["status"] == "invalid/limit_coverage_gap"
        assert expected["postponed"] is False
        return

    completion = data["completion_minute"]
    eligible = [completion + offset for offset in range(1, 6)]
    if "eligible_minutes" in expected:
        assert expected["eligible_minutes"] == eligible
    touch = data["first_touch_minute"]
    if touch >= 630:
        assert expected["status"] == "expired/cutoff"
        assert expected["eligible"] is False
        assert expected["fill_minute"] is None
    elif touch not in eligible:
        assert expected["status"] == "expired/limit_validity"
        assert expected["fill_minute"] is None
    else:
        assert expected["status"] == "filled"
        assert expected["fill_minute"] == touch
        assert expected["fill_ordinal"] == touch - completion
        if "eligible" in expected:
            assert expected["eligible"] is True


def _assert_fill_semantics(case: dict):
    data, expected = case["input"], case["expected"]
    if data.get("event") == "prefill_target":
        assert expected["status"] == "cancelled/target_prefill"
        assert expected["filled"] is False
        return
    if "scenario" in data:
        assert expected["scenario"] == data["scenario"]
        assert expected["primary_overwritten"] is False
        return

    if not data["ce_touched"]:
        outcome = "no_fill"
    elif data["sl_touched"]:
        outcome = "fill_sl"
    elif data["adverse_violation"]:
        outcome = "cancel_adverse"
    elif data["target_touched"]:
        outcome = "fill_continue_target_not_credited"
    else:
        outcome = "fill_continue"
    assert expected["primary_outcome"] == outcome

    if outcome == "fill_sl":
        assert expected["status"] == "filled"
        assert expected["exit_reason"] == "sl"
        assert expected["gross_r"] == -1
        assert expected["sl_first"] is data["target_touched"]
        assert expected["same_bar_sl_tp"] is data["target_touched"]
    elif outcome == "cancel_adverse":
        assert expected["status"] == "cancelled/fill_bar_adverse_extreme_ambiguous"
        assert expected["filled"] is False
    elif outcome == "fill_continue_target_not_credited":
        assert expected["status"] == "filled"
        assert expected["fill_bar_target_not_credited"] is True
        assert expected["position_open_after_fill_bar"] is True
        assert expected["later_exit"] == data["later_event"]
    elif outcome == "fill_continue":
        assert expected["status"] == "filled"
        assert expected["position_open_after_fill_bar"] is True


def _assert_extended_case_semantics(case: dict):
    validators = {
        "G4-P1": _assert_pivot_semantics,
        "G4-O1": _assert_ob_semantics,
        "G4-F1": _assert_fvg_semantics,
        "G4-C1": _assert_ce_semantics,
        "G4-V1": _assert_validity_semantics,
        "G4-X1": _assert_fill_semantics,
    }
    validator = validators.get(case["rule"])
    if validator is not None:
        validator(case)


def test_fixture_pack_is_versionable():
    """A fixture congelada precisa estar rastreada e não ignorada."""
    _assert_tracked_and_not_ignored(FIXTURE_PACK_PATH)


def test_manifest_is_versionable():
    """O manifesto revisado precisa estar rastreado e não ignorado."""
    _assert_tracked_and_not_ignored(MANIFEST_PATH)


def test_manifest_freezes_secondary_gate_and_provenance():
    manifest = load_json(MANIFEST_PATH)
    assert manifest["schema_version"] == 1
    assert manifest["protocol_id"] == "orb-g4-preparation-v1"
    assert manifest["manifest_stage"] == "secondary_candidate"
    assert manifest["review_status"] == "pending_review"
    assert manifest["implementation_gate"] == "blocked_pending_g4_review"
    assert manifest["approved_by"] is None
    assert manifest["approved_at"] is None
    assert manifest["engine_sequence"] == ["limit_engine", "S1", "S2", "I1", "J1", "T1"]
    assert manifest["limit_engine_version"] == "limit_fill_v1"
    assert manifest["variant_code_implemented"] is False
    assert manifest["real_data_used"] is False
    assert manifest["runtime_authorized"] is False
    assert manifest["temporal_provenance"] == "declared_only"
    assert manifest["calendar_unverified"] is True
    assert manifest["documented_costs"] == []
    assert manifest["net"] is None
    assert manifest["bootstrap_status"] == "uncalibrated_bootstrap"
    assert manifest["inference_gate"] == "blocked"
    assert manifest["promoted"] == []

    assert manifest["assets"] == [
        "BTCUSD",
        "GBPUSD",
        "USA30IDXUSD",
        "USA500IDXUSD",
        "USATECHIDXUSD",
        "XAUUSD",
    ]
    assert "US100" not in manifest["assets"]
    assert manifest["pooling"] is False
    assert manifest["variant_status"]["O1"] == "blocked_missing_data"
    assert set(manifest["microedges"]) == REQUIRED_RULES
    assert manifest["base_commit"] == "6f693bd9e3ff618964e791370c975f689f00ae42"


def test_manifest_text_lf_hashes_match():
    manifest = load_json(MANIFEST_PATH)
    artifacts = manifest["artifacts"]
    assert set(artifacts) == {"spec", "fixtures", "primary_manifest"}
    for entry in artifacts.values():
        path = REPO_ROOT / entry["path"]
        assert not Path(entry["path"]).is_absolute()
        assert entry["hash_basis"] == "text_lf"
        assert entry["sha256"] == text_lf_sha256(path)

    fixture_bytes = FIXTURE_PACK_PATH.read_bytes()
    normalized = fixture_bytes.replace(b"\r\n", b"\n").replace(b"\r", b"\n")
    mutated_digest = hashlib.sha256(normalized + b"\n").hexdigest()
    assert mutated_digest != text_lf_sha256(FIXTURE_PACK_PATH)


def test_fixture_pack_schema_and_coverage():
    pack = load_json(FIXTURE_PACK_PATH)
    assert pack["schema_version"] == 1
    assert pack["fixture_pack_id"] == "orb-g4-microedges-v1"
    assert pack["protocol_id"] == "orb-g4-preparation-v1"
    assert pack["review_status"] == "pending_review"

    cases = pack["cases"]
    ids = [case["id"] for case in cases]
    assert len(ids) == len(set(ids))
    assert set(ids) == REQUIRED_CASES
    assert {case["rule"] for case in cases} == REQUIRED_RULES

    for case in cases:
        assert set(case) == {"id", "rule", "description", "input", "expected"}
        assert case["id"] in REQUIRED_CASES
        assert case["rule"] in REQUIRED_RULES
        assert isinstance(case["description"], str) and case["description"].strip()
        assert isinstance(case["input"], dict) and case["input"]
        assert isinstance(case["expected"], dict) and case["expected"]

    for value in _walk(pack):
        if isinstance(value, float):
            assert math.isfinite(value)
        if isinstance(value, str):
            upper = value.upper()
            assert "1M DATA" not in upper
            assert ".CSV" not in upper
            assert "MT5" not in upper
            assert not Path(value).is_absolute()
            assert not (len(value) > 2 and value[1:3] in (":\\", ":/"))


def test_fixture_semantic_goldens():
    cases = case_by_id()

    atr = cases["A1-WILDER-GOLDEN"]
    trs = atr["input"]["true_ranges"]
    assert len(trs) == 15
    seed = sum(trs[:14]) / 14
    next_atr = (13 * seed + trs[14]) / 14
    assert seed == 2
    assert _close(next_atr, 15 / 7)
    assert atr["expected"] == {
        "seed_atr": 2,
        "next_atr": 15 / 7,
        "seed_available_minute": 584,
        "first_middle_minute": 585,
    }
    assert cases["A1-FIRST-AVAILABLE-0944"]["expected"]["status"] == "available"
    assert cases["A1-WARMUP-0943"]["expected"]["status"] == "invalid/atr_warmup"
    assert cases["A1-GAP"]["expected"]["status"] == "invalid/atr_coverage_gap"
    assert cases["A2-NONFINITE"]["expected"]["status"] == "invalid/nonfinite"
    assert cases["A2-ATR-ZERO"]["expected"]["status"] == "invalid/atr_nonpositive"

    for case_id in (
        "D1-SHORT-EXACT-ACCEPT",
        "D1-SHORT-QUARTILE-REJECT",
        "D1-LONG-EXACT-ACCEPT",
        "D1-LONG-QUARTILE-REJECT",
        "D1-BODY-EXACT-ACCEPT",
        "D1-BODY-REJECT",
        "D1-DOJI-REJECT",
    ):
        case = cases[case_id]
        data = case["input"]
        high, low = data["high"], data["low"]
        body = abs(data["close"] - data["open"])
        body_ok = body >= 1.5 * data["atr"]
        if data["direction"] == "short":
            directional = data["open"] > data["close"]
            quartile_ok = data["close"] <= low + 0.25 * (high - low)
        else:
            directional = data["open"] < data["close"]
            quartile_ok = data["close"] >= low + 0.75 * (high - low)
        actual = directional and body_ok and quartile_ok and high > low
        assert actual is case["expected"]["displacement"], case_id

    assert cases["D1-SHORT-EXACT-ACCEPT"]["input"]["close"] == 103
    assert cases["D1-LONG-EXACT-ACCEPT"]["input"]["close"] == 109
    assert cases["D1-BODY-EXACT-ACCEPT"]["expected"]["body"] == 3
    assert cases["D1-BODY-REJECT"]["expected"]["body"] == 2.99

    bearish = cases["F1-BEARISH-GAP-EXACT-ACCEPT"]
    bear_gap = bearish["input"]["low_a"] - bearish["input"]["high_c"]
    assert _close(bear_gap, 0.2)
    assert bear_gap >= 0.10 * bearish["input"]["atr"]
    assert bearish["expected"]["zone"] == [104.8, 105]
    assert _close(bearish["expected"]["ce"], 104.9)

    bullish = cases["F1-BULLISH-GAP-EXACT-ACCEPT"]
    bull_gap = bullish["input"]["low_c"] - bullish["input"]["high_a"]
    assert _close(bull_gap, 0.2)
    assert bull_gap >= 0.10 * bullish["input"]["atr"]
    assert bullish["expected"]["zone"] == [100, 100.2]
    assert _close(bullish["expected"]["ce"], 100.1)
    assert cases["F1-BEARISH-EQUAL-REJECT"]["expected"]["fvg"] is False
    assert cases["F1-GAP-BELOW-REJECT"]["expected"]["fvg"] is False
    assert cases["F1-KNOWN-ONLY-THIRD-CLOSE"]["expected"] == {
        "known_at_close": 590,
        "first_activation_minute": 591,
        "fill_on_completion_bar": False,
    }

    fifth = cases["V1-FIFTH-INCLUSIVE"]
    completion = fifth["input"]["completion_minute"]
    assert [completion + offset for offset in range(1, 6)] == [591, 592, 593, 594, 595]
    assert fifth["expected"]["eligible_minutes"] == [591, 592, 593, 594, 595]
    assert fifth["expected"]["fill_minute"] == 595
    assert cases["V1-SIXTH-EXCLUDED"]["expected"]["status"] == "expired/limit_validity"
    assert cases["V1-CUTOFF-1029"]["expected"]["eligible"] is True
    assert cases["V1-CUTOFF-1030"]["expected"]["status"] == "expired/cutoff"
    assert cases["V1-GAP"]["expected"]["status"] == "invalid/limit_coverage_gap"

    for case_id in (
        "X1-FILL-SL",
        "X1-FILL-SL-TP",
        "X1-FILL-ADVERSE-CANCELS",
        "X1-FILL-ADVERSE-SL-WINS",
        "X1-ADVERSE-EQUALITY-CONTINUES",
        "X1-TARGET-ONLY-THEN-TP",
        "X1-TARGET-ONLY-THEN-SL",
        "X1-TARGET-ONLY-SESSION-CLOSE",
    ):
        case = cases[case_id]
        data = case["input"]
        if data["sl_touched"]:
            outcome = "fill_sl"
        elif data["adverse_violation"]:
            outcome = "cancel_adverse"
        elif data["target_touched"]:
            outcome = "fill_continue_target_not_credited"
        else:
            outcome = "fill_continue"
        assert outcome == case["expected"]["primary_outcome"], case_id

    assert cases["X1-FILL-SL-TP"]["expected"]["sl_first"] is True
    assert cases["X1-FILL-SL-TP"]["expected"]["same_bar_sl_tp"] is True
    for case_id in (
        "X1-TARGET-ONLY-THEN-TP",
        "X1-TARGET-ONLY-THEN-SL",
        "X1-TARGET-ONLY-SESSION-CLOSE",
    ):
        expected = cases[case_id]["expected"]
        assert expected["fill_bar_target_not_credited"] is True
        assert expected["position_open_after_fill_bar"] is True
    assert cases["X1-TARGET-ONLY-THEN-TP"]["expected"]["later_exit"] == "tp"
    assert cases["X1-TARGET-ONLY-THEN-SL"]["expected"]["later_exit"] == "sl"
    assert cases["X1-TARGET-ONLY-SESSION-CLOSE"]["expected"]["later_exit"] == "session_close"
    assert cases["X1-SENSITIVITY-TP-FIRST"]["expected"]["scenario"] == "fill_bar_tp_first"
    assert cases["X1-SENSITIVITY-TARGET-FIRST"]["expected"]["scenario"] == "fill_bar_target_first"


def test_fixture_extended_semantics_and_mutations():
    cases = case_by_id()
    for case in cases.values():
        _assert_extended_case_semantics(case)

    mutations = []
    mutated = copy.deepcopy(cases["P1-MOST-RECENT"])
    mutated["expected"]["selected_p"] = 14
    mutations.append(mutated)
    mutated = copy.deepcopy(cases["O1-LAST-OPPOSITE"])
    mutated["expected"]["midpoint"] = 102
    mutations.append(mutated)
    mutated = copy.deepcopy(cases["C1-SELL-EQUAL-FILL"])
    mutated["expected"]["filled"] = False
    mutations.append(mutated)
    mutated = copy.deepcopy(cases["F1-BEARISH-GAP-EXACT-ACCEPT"])
    mutated["expected"]["fvg"] = False
    mutations.append(mutated)
    mutated = copy.deepcopy(cases["F1-BEARISH-EQUAL-REJECT"])
    mutated["input"]["high_c"] = 104.8
    mutations.append(mutated)
    mutated = copy.deepcopy(cases["V1-CUTOFF-1029"])
    mutated["input"]["first_touch_minute"] = 630
    mutations.append(mutated)
    mutated = copy.deepcopy(cases["X1-TARGET-ONLY-THEN-TP"])
    mutated["input"]["ce_touched"] = False
    mutations.append(mutated)

    for mutated in mutations:
        with pytest.raises(AssertionError):
            _assert_extended_case_semantics(mutated)


def test_manifest_gate_rejects_implementation_mutations():
    manifest = load_json(MANIFEST_PATH)
    _assert_manifest_gate(manifest)

    mutated = copy.deepcopy(manifest)
    mutated["limit_engine_implemented"] = True
    with pytest.raises(AssertionError):
        _assert_manifest_gate(mutated)

    mutated = copy.deepcopy(manifest)
    mutated["variant_status"]["S1"] = "approved"
    with pytest.raises(AssertionError):
        _assert_manifest_gate(mutated)

    mutated = copy.deepcopy(manifest)
    mutated["variant_status"]["EXTRA"] = "blocked_pending_g4_review"
    with pytest.raises(AssertionError):
        _assert_manifest_gate(mutated)


def test_ob_latest_boundary_has_positive_acceptance():
    cases = case_by_id()
    assert any(
        case["rule"] == "G4-O1"
        and case["expected"].get("selected_i") == case["input"]["d"] - 1
        for case in cases.values()
    ), "nenhum aceite positivo seleciona o candle OB em d-1"


def test_tracking_guard_rejects_untracked_json():
    _assert_tracked_and_not_ignored(FIXTURE_PACK_PATH)
    _assert_tracked_and_not_ignored(MANIFEST_PATH)
    untracked = MANIFEST_PATH.with_name("untracked-preparation-copy.json")
    with pytest.raises(AssertionError):
        _assert_tracked_and_not_ignored(untracked)
