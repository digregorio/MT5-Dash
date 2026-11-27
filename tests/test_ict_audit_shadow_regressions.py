"""Policy-value and promotion regressions from the independent audit."""
import pytest

from services.ict import costs, shadow


@pytest.fixture(autouse=True)
def fixed_cost(monkeypatch):
    monkeypatch.setattr(costs, "cost_r", lambda *a: 0.05)


def row(i, verdict, r, prompt="ict-review-v3", **extra):
    return {"idea_id": str(i), "model": "m", "prompt_version": prompt, "status": "valid",
            "verdict": verdict, "outcome": "alvo" if r is not None and r > 0 else "stop",
            "result_r": r, **extra}


def good_report():
    return shadow.shadow_report([row(i, "operar", 2) for i in range(50)] +
                                [row(50 + i, "aguardar", -1) for i in range(50)])


def pairs(n=30, v2="aguardar", v3="operar", r=-1):
    return [row(i, verdict, r, prompt) for i in range(n)
            for prompt, verdict in [("ict-review-v2", v2), ("ict-review-v3", v3)]]


def test_paired_policy_charges_only_executed_trades_and_blocks_losing_v3():
    paired = shadow.paired_v2v3(pairs())
    assert paired["exp_r_diff_v3_minus_v2"] == -1.05
    assert paired["diff_ci95"] == [-1.05, -1.05]
    assert shadow.promotion_decision(good_report(), paired)["ready_for_human_approval"] is False


def test_paired_policy_rewards_avoiding_losses():
    paired = shadow.paired_v2v3(pairs(v2="operar", v3="aguardar"))
    assert paired["exp_r_diff_v3_minus_v2"] == 1.05
    assert paired["diff_ci95"] == [1.05, 1.05]


def test_promotion_requires_report_group_minimums():
    report = shadow.shadow_report([row(i, "operar", 2) for i in range(3)] +
                                  [row(3 + i, "aguardar", -1) for i in range(157)])
    assert report["gate_ready"] is False
    paired = shadow.paired_v2v3(pairs(v2="operar", r=2))
    assert shadow.promotion_decision(report, paired)["ready_for_human_approval"] is False


def test_promotion_requires_enough_v3_operate_pairs():
    rows = pairs(v3="aguardar", r=2)
    rows[1]["verdict"] = "operar"
    paired = shadow.paired_v2v3(rows)
    assert paired["v3"]["n"] == 1
    assert shadow.promotion_decision(good_report(), paired)["ready_for_human_approval"] is False


def test_promotion_requires_nonnegative_lower_confidence_bound():
    rows = pairs(v2="operar", r=2)
    # Mean +0.065, but uncertain: 29 ties, one gain, one loss.
    rows += [row(30, "aguardar", 3, "ict-review-v2"), row(30, "operar", 3),
             row(31, "operar", 1, "ict-review-v2"), row(31, "aguardar", 1)]
    paired = shadow.paired_v2v3(rows)
    assert paired["exp_r_diff_v3_minus_v2"] > 0 and paired["diff_ci95_lo"] < 0
    assert shadow.promotion_decision(good_report(), paired)["ready_for_human_approval"] is False


def test_m5_missing_r_cannot_borrow_winning_limit_result():
    rows = [row(i, "operar", None, limit_outcome="alvo", limit_r=2) for i in range(50)]
    rows += [row(50 + i, "aguardar", -1) for i in range(50)]
    report = shadow.shadow_report(rows)
    assert report["operate"]["n"] == 0
    assert report["labelled"] == 50 and report["gate_ready"] is False
    paired_rows = pairs(r=None)
    for item in paired_rows:
        item.update(limit_outcome="alvo", limit_r=2)
    assert shadow.paired_v2v3(paired_rows)["pairs"] == 0


@pytest.mark.parametrize("r", [float("nan"), float("inf"), "bad"])
def test_shadow_ignores_nonfinite_or_malformed_realized_r(r):
    assert shadow.shadow_report([row(1, "operar", 2, result_r=r)])["labelled"] == 0


def test_identical_profitable_policies_can_request_human_approval():
    paired = shadow.paired_v2v3(pairs(v2="operar", r=2))
    result = shadow.promotion_decision(good_report(), paired)
    assert result["ready_for_human_approval"] is True
    assert result["auto_gate"] is False and result["requires_human"] is True
