"""Persisted, source-separated statistics for value-profile observations."""
import hashlib

import pytest

from services.ict.vp_metrics import compare_value_membership, roadmap, summarize_run


def _observation(
    idea_id,
    *,
    source="live",
    inside=True,
    limit=None,
    m5=None,
    symbol="XAUUSD",
    day=1,
    timeframe="M15",
    status="included",
    exclusion_reason=None,
    poc_ahead=1.0,
    stop_level="poc",
    sweep_level="vah",
    profile_coverage=0.95,
):
    def arm(value):
        if value is None:
            return {"outcome": None, "result_r": None, "trade": None}
        outcome, result_r = value
        return {"outcome": outcome, "result_r": result_r, "trade": {"rr": 2.0}}

    included = status == "included"
    return {
        "run_id": "run-1",
        "idea_id": idea_id,
        "source": source,
        "symbol": f"{symbol}.pro",
        "canonical_symbol": symbol,
        "timeframe": timeframe,
        "direction": "long",
        "detected_at": f"2026-01-{day:02d}T10:00:00Z",
        "status": status,
        "exclusion_reason": exclusion_reason,
        "profile_id": f"profile-{idea_id}" if included else None,
        "profile": {"coverage": profile_coverage, "bins": [{"lower": 1.0}]} if included else None,
        "diagnostics": {
            "zone_in_value": inside,
            "zone_poc_ahead_atr": poc_ahead,
            "sweep_nearest_value_atr": 0.25,
            "sweep_nearest_value_level": sweep_level,
            "stop_nearest_value_atr": 0.5,
            "stop_nearest_value_level": stop_level,
        } if included else None,
        "idea_hash": hashlib.sha256(idea_id.encode("utf-8")).hexdigest(),
        "outcomes": {"m5": arm(m5), "limit": arm(limit)},
    }


def _constant_cohort(source, inside_r, outside_r, *, n=30, kind="limit"):
    observations = []
    for index in range(n):
        for membership, result_r in ((True, inside_r), (False, outside_r)):
            outcome = "alvo" if result_r > 0 else "stop"
            arms = {kind: (outcome, result_r)}
            observations.append(_observation(
                f"{source}-{kind}-{index}-{'inside' if membership else 'outside'}",
                source=source,
                inside=membership,
                day=index + 1,
                **arms,
            ))
    return observations


def test_primary_comparison_is_live_limit_inside_vs_complement():
    observations = [
        _observation("inside-win", inside=True, limit=("alvo", 2.0), m5=("stop", -9.0)),
        _observation("inside-loss", inside=True, limit=("stop", -1.0), m5=("stop", -9.0)),
        _observation("inside-timeout", inside=True, limit=("tempo", 0.5), m5=("stop", -9.0)),
        _observation("inside-unresolved", inside=True, limit=None, m5=("stop", -9.0)),
        _observation("outside-win", inside=False, limit=("alvo", 1.0), m5=("alvo", 9.0)),
        _observation("outside-loss", inside=False, limit=("stop", -1.0), m5=("alvo", 9.0)),
        _observation("replay-not-pooled", source="replay", inside=True, limit=("alvo", 20.0)),
        _observation("h1-not-pooled", inside=True, limit=("alvo", 20.0), timeframe="H1"),
        _observation(
            "excluded-not-pooled", inside=True, limit=("alvo", 20.0),
            status="excluded", exclusion_reason="missing_symbol_config",
        ),
    ]

    result = compare_value_membership(observations, source="live", kind="limit", bootstraps=0)

    assert result["inside"] == {
        "n_observations": 4,
        "unresolved": 1,
        "decided": 2,
        "n": 3,
        "wins": 1,
        "losses": 1,
        "timeouts": 1,
        "win_rate": 0.5,
        "ci95": [0.0945, 0.9055],
        "exp_r": 0.5,
        "exp_r_net": 0.45,
        "cost_r": 0.05,
        "total_r": 1.5,
        "avg_rr": 2.0,
        "breakeven_win_rate": 0.3333,
    }
    assert result["inside"]["ci95"] is not None
    assert result["outside"]["n_observations"] == 2
    assert result["outside"]["n"] == 2
    assert result["outside"]["decided"] == 2
    assert result["outside"]["exp_r"] == 0.0
    assert result["outside"]["exp_r_net"] == -0.05
    # Inside minus its complement is 0.45 - (-0.05).  A comparison against
    # the already-pooled baseline would incorrectly produce only 0.20 R.
    assert result["delta_exp_r_net"] == 0.5
    assert result["delta_ci95"] is None
    assert result["bootstrap"]["requested"] == 0


@pytest.mark.parametrize(
    ("first_symbol", "first_day", "second_symbol", "second_day"),
    [
        ("XAUUSD", 1, "XAUUSD", 2),  # same symbol, different detection dates
        ("XAUUSD", 1, "EURUSD", 1),  # same detection date, different symbols
    ],
)
def test_cluster_bootstrap_keeps_symbol_day_rows_together(
    first_symbol, first_day, second_symbol, second_day,
):
    observations = []
    for label, symbol, day, inside_values, outside_values in (
        ("first", first_symbol, first_day, [1.0, 3.0], [-1.0, 1.0]),
        ("second", second_symbol, second_day, [5.0, 7.0], [3.0, 5.0]),
    ):
        for membership, values in ((True, inside_values), (False, outside_values)):
            for index, result_r in enumerate(values):
                observations.append(_observation(
                    f"{label}-{membership}-{index}", inside=membership, symbol=symbol, day=day,
                    limit=("alvo" if result_r > 0 else "stop", result_r),
                ))

    result = compare_value_membership(
        observations, source="live", kind="limit", bootstraps=200, seed=20261202,
    )

    assert result["delta_exp_r_net"] == 2.0
    assert result["bootstrap"] == {
        "requested": 200,
        "valid": 200,
        "seed": 20261202,
        "clusters": 2,
        "unit": "canonical_symbol+detected_at[:10]",
    }
    # Each whole cluster has delta=2. Splitting its rows would produce a
    # non-degenerate interval and fail this assertion.
    assert result["delta_ci95"] == [2.0, 2.0]
    assert result == compare_value_membership(
        observations, source="live", kind="limit", bootstraps=200, seed=20261202,
    )


def test_negative_stable_effect_is_not_discarded_by_rank():
    observations = (
        _constant_cohort("live", -1.0, 2.0)
        + _constant_cohort("replay", -1.0, 2.0)
    )

    summary = summarize_run(observations, final=True)
    primary = summary["cohorts"]["live"]["limit"]

    assert primary["delta_exp_r_net"] == -3.0
    assert primary["delta_ci95"] == [-3.0, -3.0]
    assert summary["conclusion"] == "candidate_for_phase_c"


def test_conclusion_requires_sample_ci_and_same_sign_replay():
    adequate_live = _constant_cohort("live", 2.0, -1.0)
    adequate_replay = _constant_cohort("replay", 2.0, -1.0)

    assert summarize_run(adequate_live, final=True)["conclusion"] == "inconclusive"
    assert summarize_run(
        adequate_live + _constant_cohort("replay", 2.0, -1.0, n=29), final=True,
    )["conclusion"] == "inconclusive"
    assert summarize_run(
        adequate_live + _constant_cohort("replay", -1.0, 2.0), final=True,
    )["conclusion"] == "inconclusive"
    assert summarize_run(adequate_live + adequate_replay, final=True)["conclusion"] == "candidate_for_phase_c"

    # Thirty resolved rows per side are not enough when one is a timeout:
    # promotion requires 30 *decided* target/stop outcomes per side.
    undersized_live = _constant_cohort("live", 2.0, -1.0, n=29) + [
        _observation("live-timeout-inside", inside=True, limit=("tempo", 0.5), day=30),
        _observation("live-timeout-outside", inside=False, limit=("tempo", -0.5), day=30),
    ]
    undersized = summarize_run(undersized_live + adequate_replay, final=True)
    assert undersized["cohorts"]["live"]["limit"]["inside"]["n"] == 30
    assert undersized["cohorts"]["live"]["limit"]["inside"]["timeouts"] == 1
    assert undersized["cohorts"]["live"]["limit"]["inside"]["decided"] == 29
    assert undersized["conclusion"] == "inconclusive"

    crossing_zero = []
    for index in range(30):
        inside_r = 1.5 if index % 2 == 0 else -0.5
        crossing_zero.extend([
            _observation(
                f"crossing-inside-{index}", inside=True, day=index + 1,
                limit=("alvo" if inside_r > 0 else "stop", inside_r),
            ),
            _observation(
                f"crossing-outside-{index}", inside=False, day=index + 1,
                limit=("alvo", 0.5),
            ),
        ])
    no_effect = summarize_run(crossing_zero, final=True)
    no_effect_primary = no_effect["cohorts"]["live"]["limit"]
    assert no_effect_primary["inside"]["decided"] == 30
    assert no_effect_primary["outside"]["decided"] == 30
    assert no_effect_primary["delta_ci95"][0] < 0.0 < no_effect_primary["delta_ci95"][1]
    assert no_effect["conclusion"] == "no_measured_effect"

    # Strong M5-only results are secondary and cannot promote anything.
    m5_only = _constant_cohort("live", 2.0, -1.0, kind="m5") + _constant_cohort(
        "replay", 2.0, -1.0, kind="m5",
    )
    assert summarize_run(m5_only, final=True)["conclusion"] == "inconclusive"


def test_partial_summary_has_no_bootstrap_claim():
    observations = _constant_cohort("live", 2.0, -1.0) + _constant_cohort("replay", 2.0, -1.0)

    summary = summarize_run(observations, final=False)

    assert summary["partial"] is True
    assert summary["conclusion"] == "inconclusive"
    for source in ("live", "replay"):
        for kind in ("limit", "m5"):
            cohort = summary["cohorts"][source][kind]
            assert cohort["delta_ci95"] is None
            assert cohort["bootstrap"]["requested"] == 0
            assert cohort["bootstrap"]["valid"] == 0


def test_summary_exposes_coverage_exclusions_and_descriptive_groups():
    observations = [
        _observation(
            "included-ahead", limit=("alvo", 1.0), poc_ahead=0.75,
            stop_level="poc", sweep_level="vah", profile_coverage=0.90,
        ),
        _observation(
            "included-behind", limit=("stop", -1.0), poc_ahead=-0.25,
            stop_level="val", sweep_level="poc", profile_coverage=0.95,
        ),
        _observation(
            "excluded", limit=("alvo", 10.0), status="excluded",
            exclusion_reason="missing_symbol_config",
        ),
    ]

    summary = summarize_run(observations, final=False)

    assert summary["coverage"] == {
        "total": 3,
        "included": 2,
        "excluded": 1,
        "included_rate": 0.6667,
        "profile_min": 0.90,
        "profile_mean": 0.925,
    }
    assert summary["exclusions"] == {"missing_symbol_config": 1}
    descriptive = summary["cohorts"]["live"]["limit"]["descriptive"]
    assert descriptive["poc"]["ahead"]["n"] == 1
    assert descriptive["poc"]["behind"]["n"] == 1
    assert descriptive["poc"]["at"]["n"] == 0
    assert descriptive["stop"]["poc"]["n"] == 1
    assert descriptive["stop"]["val"]["n"] == 1
    assert descriptive["sweep"]["vah"]["n"] == 1
    assert descriptive["sweep"]["poc"]["n"] == 1
    assert descriptive["poc"]["ahead"]["ci95"] is not None


def test_roadmap_is_read_only_and_requires_human_decisions():
    empty = roadmap(None)
    assert empty["phase_a"] == {"status": "not_started", "conclusion": None}
    assert empty["phase_b"]["implemented"] is False
    assert empty["phase_b"]["requires_human_review"] is True
    assert empty["phase_c"]["candidate"] is False

    result = roadmap({"status": "completed", "summary": {"conclusion": "candidate_for_phase_c"}})
    assert result["phase_a"] == {"status": "completed", "conclusion": "candidate_for_phase_c"}
    assert result["phase_c"] == {
        "implemented": False,
        "candidate": True,
        "requires_human_approval": True,
    }
