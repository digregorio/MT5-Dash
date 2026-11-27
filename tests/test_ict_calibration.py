import random
from datetime import datetime, timedelta, timezone

import numpy as np

from services.ict import calibration


def _idea(k, score, tf, disp_fvg, rr, win):
    detected = datetime(2026, 1, 1, tzinfo=timezone.utc) + timedelta(hours=k)
    return {
        "idea_id": f"r:{k}", "timeframe": tf, "direction": "long" if k % 2 else "short", "score": score,
        "detected_at": detected.isoformat(),
        "features": {"rr": rr, "disp": True, "disp_fvg": disp_fvg, "in_ote": k % 3 == 0, "zone_kind": "OB" if k % 2 else "FVG",
                     "pool_class": "session", "mss_type": "CHOCH", "target_class": "equal", "hour_ny": k % 24, "htf_bias_source": "htf"},
        # Limit labels become known independently of the M5 arm, within the
        # hourly observation interval and strictly before the next fold origin.
        "limit_outcome": "alvo" if win else "stop", "limit_r": rr if win else -1.0,
        "limit_trade": {"rr": rr, "at": (detected + timedelta(minutes=20)).isoformat()},
    }


def _sample(n, seed=7):
    rng = random.Random(seed)
    ideas = []
    for k in range(n):
        disp_fvg = rng.random() < 0.5
        rr = rng.choice([1.5, 2.0, 3.0])
        p = (0.55 if disp_fvg else 0.2) * (2.0 / rr) ** 0.5
        ideas.append(_idea(k, 82 if disp_fvg else 62, "H1", disp_fvg, rr, rng.random() < p))
    return ideas


def test_logistic_fit_recovers_the_direction_of_an_effect():
    rng = np.random.default_rng(1)
    x = rng.normal(size=(2000, 2))
    y = (rng.random(2000) < 1 / (1 + np.exp(-(1.5 * x[:, 0] - 0.2)))).astype(float)
    coef, intercept = calibration.fit_logistic(x, y, l2=0.1)
    assert 1.2 < coef[0] < 1.8 and abs(coef[1]) < 0.2 and -0.4 < intercept < 0.0


def test_model_ships_only_with_out_of_sample_skill():
    ideas = _sample(900)
    model = calibration.train(ideas)
    assert model["ship"] is True, model["reason"]
    assert model["gate_ready"] is True and model["validation"]["top_fifth_r"] > model["validation"]["mean_r"] + 0.15
    assert model["validation"]["skill"] > 0.02
    assert model["validation"]["oos_n"] > 500
    folds = model["validation"]["folds"]
    assert [f["train"] for f in folds] == sorted(f["train"] for f in folds)      # walk-forward: training only grows
    assert all(a["to"] < b["from"] for a, b in zip(folds, folds[1:]))           # test windows never overlap
    strong = calibration.predict(model, _idea(1, 82, "H1", True, 2.0, True))
    weak = calibration.predict(model, _idea(1, 62, "H1", False, 2.0, True))
    assert strong["source"] == "model" and strong["p"] > weak["p"] + 0.15
    assert strong["exp_r"] == round(strong["p"] * 2.0 - (1 - strong["p"]), 3)


def test_noise_labels_never_ship_and_fall_back_to_group_rates():
    rng = random.Random(3)
    ideas = [_idea(k, 82 if k % 2 else 62, "H1", bool(k % 2), 2.0, rng.random() < 0.33) for k in range(700)]
    model = calibration.train(ideas)
    assert model["ship"] is False and model["gate_ready"] is False and "skill" in model["reason"]
    guess = calibration.predict(model, ideas[1])
    assert guess["source"] == "group" and guess["group"] == "H1|A+"
    assert guess["n"] == 350 and 0.2 < guess["p"] < 0.45
    assert guess["ci95"][0] < guess["p"] < guess["ci95"][1]


def test_small_samples_report_why_and_still_give_group_rates():
    ideas = _sample(40)
    model = calibration.train(ideas)
    assert model["ship"] is False and "poucos dados" in model["reason"]
    assert model["groups"]["*|*"]["n"] == 40
    assert calibration.predict(model, ideas[0])["source"] == "group"


def test_best_model_prefers_a_shipped_m5_model():
    limit = {"kind": "limit", "ship": True}
    assert calibration.best_model({"limit": limit, "m5": {"kind": "m5", "ship": False}}) is limit
    m5 = {"kind": "m5", "ship": True}
    assert calibration.best_model({"limit": limit, "m5": m5}) is m5


def test_random_walk_prior_is_calibrated_but_cannot_rank():
    # Outcomes driven only by the distance to the target: p = 1/(1+RR), no feature carries edge.
    rng = random.Random(11)
    ideas = []
    for k in range(900):
        rr = rng.choice([1.5, 2.0, 3.0, 5.0, 8.0])
        ideas.append(_idea(k, 70, "H1", rng.random() < 0.5, rr, rng.random() < 1 / (1 + rr)))
    model = calibration.train(ideas)
    assert model["ship"] is True and model["validation"]["skill"] > 0.02          # better than one base rate for all RR
    assert model["gate_ready"] is False and "melhor quinto" in model["reason"]
    guess = calibration.predict(model, _idea(1, 70, "H1", True, 3.0, True))
    assert abs(guess["p"] - 0.25) < 0.08 and abs(guess["exp_r"]) < 0.3


def test_labelled_separates_limit_and_m5_outcomes():
    """R-5: limit and m5 labels use different outcome keys (limit_outcome vs outcome).
    An idea with BOTH limit_outcome (shadow) AND outcome (confirmed M5) must not mix them.
    """
    # Need enough samples for both models to ship (min 30 per group, typically ~100+ total)
    ideas = []
    for k in range(400):
        detected = datetime(2026, 1, 1, tzinfo=timezone.utc) + timedelta(hours=k)
        direction = "long" if k % 2 == 0 else "short"
        limit_win = (k % 3 != 0)   # 2/3 win rate for limit
        m5_win = (k % 5 != 0)      # 4/5 win rate for m5
        ideas.append({
            "idea_id": f"i{k}", "timeframe": "H1", "direction": direction, "score": 75 + (k % 10),
            # timedelta rolls into following days instead of inventing hours >=24.
            "detected_at": detected.isoformat(),
            "resolved_at": (detected + timedelta(minutes=40)).isoformat(),
            "features": {"rr": 2.0, "disp_fvg": k % 2 == 0, "in_ote": k % 3 == 0, "zone_kind": "OB" if k % 2 else "FVG", "pool_class": "session",
                         "mss_type": "CHOCH" if k % 2 else "BOS", "target_class": "equal", "hour_ny": k % 24, "htf_bias_source": "htf"},
            "limit_outcome": "alvo" if limit_win else "stop", "limit_r": 2.0 if limit_win else -1.0,
            "limit_trade": {"rr": 2.0, "at": (detected + timedelta(minutes=20)).isoformat()},
            "outcome": "alvo" if m5_win else "stop", "result_r": 2.0 if m5_win else -1.0, "trade": {"rr": 2.0},
        })

    limit_model = calibration.train(ideas, kind="limit")
    m5_model = calibration.train(ideas, kind="m5")

    # Both models should ship with their respective labels (enough data, clear signal)
    assert limit_model["ship"] is True, f"limit ship failed: {limit_model['reason']}"
    assert m5_model["ship"] is True, f"m5 ship failed: {m5_model['reason']}"

    # Verify the training labels are actually separated:
    limit_labels = calibration.labelled(ideas, kind="limit")
    m5_labels = calibration.labelled(ideas, kind="m5")

    # limit uses limit_outcome/limit_r
    assert len(limit_labels) == 400
    # Count wins in limit
    limit_wins = sum(1 for _, y in limit_labels if y == 1)
    assert 240 < limit_wins < 300  # ~266 expected (2/3 of 400)

    # m5 uses outcome/result_r
    assert len(m5_labels) == 400
    m5_wins = sum(1 for _, y in m5_labels if y == 1)
    assert 300 < m5_wins < 340  # ~320 expected (4/5 of 400)

    # The label sets must be DIFFERENT (some ideas win on limit but lose on m5, or vice versa)
    assert limit_wins != m5_wins

    # Predict should use the right kind's model
    limit_pred = calibration.predict(limit_model, ideas[0])
    m5_pred = calibration.predict(m5_model, ideas[0])
    assert limit_pred["kind"] == "limit"
    assert m5_pred["kind"] == "m5"
