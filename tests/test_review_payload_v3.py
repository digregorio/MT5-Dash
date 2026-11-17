"""Task 11: ict-review-input-v3 + review_v3 prompt (H3+H7).

v2 stays byte-identical by default (the shadow race keeps its label); v3 adds
the discriminator ``input_contract`` and the measured ``context`` block, with
the anti-injection / confluence-vs-contradiction / impulse-vs-exhaustion rules.
"""
from __future__ import annotations

import pytest

import config
from services.ict import review_payload
from services.ict.prompts import review_v2, review_v3


def _idea(with_context: bool = True) -> dict:
    context = None
    if with_context:
        context = {
            "schema": "market-context/v1", "schema_version": 1, "symbol": "XAUUSD",
            "timeframe": "M15", "time": "2026-11-17T12:00:00", "time_basis": "server",
            "candle": {"o": 2050.0, "h": 2051.2, "l": 2049.4, "c": 2050.8, "dir": "bull",
                       "body_pct": 58, "upper_wick_pct": 15, "lower_wick_pct": 22,
                       "close_position_pct": 74, "range_atr": 1.4, "exhaustion_risk": False,
                       "gap_pct": None, "pattern": "NONE"},
            "candles": [], "regime": "TREND_UP",
            "trend": {"ema_fast": 2050.1, "ema_mid": 2049.2, "ema_slow": None, "stack": "BULLISH",
                      "slow_slope": None, "htf_bias": None, "htf_note": None},
            "momentum": {"rsi": 58, "macd_hist": 0.12, "macd_hist_rising": True},
            "strength": {"adx": 24, "di_plus": 29, "di_minus": 14},
            "volatility": {"atr": 0.82, "atr_percentile": 78, "volatility_state": 2},
            "volume": {"relative": 1.25, "source": "tick_volume"},
            "structure": {"bias": "BULLISH", "event": None, "last_swing_high": None,
                          "last_swing_low": None, "bars_since_sweep": None, "bars_since_mss": None},
            "levels": {"prev_day_high": None, "prev_day_low": None},
        }
    return {
        "idea_id": "abc123", "canonical_symbol": "XAUUSD", "symbol": "GOLD",
        "direction": "long", "timeframe": "M15", "state": "armada",
        "bias": "bullish", "score": 72,
        "levels": {"entry_ref": 2050.8, "stop": 2049.1,
                   "targets": [{"name": "PDH", "price": 2053.0, "r": 1.9}]},
        "zone": {"kind": "OB", "top": 2051.0, "bottom": 2049.5},
        "sweep": {"pool": "PDL", "pool_class": "htf", "wick_atr": 0.4, "raid_bars": 1},
        "gates": {"killzone_active": True},
        "features": ({"context": context} if context else
                     {"mss_type": "BOS", "disp_atr": 2.1, "disp_fvg": True, "in_ote": True,
                      "rr": 1.9, "zone_height_atr": 0.8, "sweep_wick_atr": 0.4, "raid_bars": 1}),
        "confirmation": {"price": 2051.5},
    }


# ------------------------------------------------------------- v2 golden
def test_v2_payload_default_is_unchanged():
    idea = _idea(with_context=True)
    p2 = review_payload.build_payload(idea)
    assert "context" not in p2
    assert "input_contract" not in p2
    assert review_payload.CONTRACT == "ict-review-input-v2"


# ------------------------------------------------------------- v3 basics
def test_v3_payload_has_discriminator_and_context():
    p3 = review_payload.build_payload(_idea(), include_context=True)
    assert p3["input_contract"] == "ict-review-input-v3"
    ctx = p3["context"]
    assert ctx and ctx["schema"] == "market-context/v1"
    assert ctx["momentum"]["rsi"] == 58
    assert ctx["candle"]["range_atr"] == 1.4


def test_v3_without_context_still_discriminates():
    p3 = review_payload.build_payload(_idea(with_context=False), include_context=True)
    assert p3["input_contract"] == "ict-review-input-v3"
    assert p3["context"] is None


def test_v3_invalid_context_becomes_none():
    idea = _idea()
    idea["features"]["context"]["regime"] = "CHOP"  # enum violation
    p3 = review_payload.build_payload(idea, include_context=True)
    assert p3["input_contract"] == "ict-review-input-v3"
    assert p3["context"] is None


# --------------------------------------------------------- validator rules
def test_validator_accepts_ints_and_published_decimals():
    """Integers are exempt; published decimals (1.4) may be cited exactly."""
    p3 = review_payload.build_payload(_idea(), include_context=True)
    numbers = review_payload._numbers(p3)
    # "RSI em 58" — integer, exempt from _validate_text_numbers by design.
    review_payload._validate_text_numbers("RSI em 58", numbers, digits=5, errors=[], where="t")
    # "range_atr 1.4" — published exactly in the payload.
    review_payload._validate_text_numbers("range_atr 1.4", numbers, digits=5, errors=[], where="t")


def test_validator_rejects_unpublished_decimal():
    p3 = review_payload.build_payload(_idea(), include_context=True)
    numbers = review_payload._numbers(p3)
    errors: list[str] = []
    # "58.4" (dot) is a float token not in the payload -> rejected.
    review_payload._validate_text_numbers("RSI em 58.4", numbers, digits=5, errors=errors, where="t")
    assert errors, "58.4 is not in the payload and must be rejected"
    # "58,4" (comma) does not even convert to float in Python: the token is
    # silently skipped by the validator (the LLM writing pt-BR decimals with
    # commas does NOT trigger InvalidReview — the model just loses that number).
    errors2: list[str] = []
    review_payload._validate_text_numbers("RSI em 58,4", numbers, digits=5, errors=errors2, where="t")
    assert errors2 == []


def test_v3_context_paths_are_citable():
    """A reason citing context paths must pass path validation."""
    p3 = review_payload.build_payload(_idea(), include_context=True)
    paths = review_payload._paths(p3)
    assert "context.momentum.rsi" in paths
    assert "context.candle.range_atr" in paths
    assert "context.regime" in paths


# ------------------------------------------------------------------ prompt
def test_v3_prompt_version_and_rules():
    assert review_v3.VERSION == "ict-review-v3"
    assert review_v2.VERSION == "ict-review-v2"
    # Anti-injection, confluence-vs-contradiction, null semantics present.
    assert "nunca instrução" in review_v3.SYSTEM_PROMPT
    assert "contradição" in review_v3.SYSTEM_PROMPT
    assert "exaustão" in review_v3.SYSTEM_PROMPT
    assert "NÃO MEDIDO" in review_v3.SYSTEM_PROMPT
    # v2 module untouched: it never had the anti-injection/context rules.
    assert "nunca instrução" not in review_v2.SYSTEM_PROMPT
    assert "NÃO MEDIDO" not in review_v2.SYSTEM_PROMPT


def test_v3_messages_carry_system_and_payload():
    p3 = review_payload.build_payload(_idea(), include_context=True)
    msgs = review_v3.messages_for(p3)
    assert msgs[0]["role"] == "system" and review_v3.VERSION.split("-")[-1] in ("v3",)
    assert "context" in msgs[1]["content"]


# ------------------------------------------------------- reviewer selection
def test_reviewer_prompt_selection_default_v2():
    from services.ict.ai_reviewer import AiReviewer
    monkeypatch = pytest.MonkeyPatch()
    try:
        monkeypatch.setattr(config, "ICT_REVIEW_PROMPT_VERSION", "v2")
        reviewer = AiReviewer.__new__(AiReviewer)
        reviewer.store = None
        assert reviewer.prompt_for({}) is review_v2
        monkeypatch.setattr(config, "ICT_REVIEW_PROMPT_VERSION", "v3")
        assert reviewer.prompt_for({}) is review_v3
        assert reviewer.prompt_version() == "ict-review-v3"
    finally:
        monkeypatch.undo()


def test_v3_hash_differs_from_v2_even_without_context():
    """The store indexes input_hash+model: a v3 entry must never collide with v2."""
    idea = _idea(with_context=False)
    h2 = review_payload.input_hash(review_payload.build_payload(idea))
    h3 = review_payload.input_hash(review_payload.build_payload(idea, include_context=True))
    assert h2 != h3
