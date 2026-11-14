"""Drex policy engine (Drex System One D3): code decides, not the prompt.

Pure function ``(probabilities, conviction) -> action``. The Drex battery
answers *what* each timeframe sees; this module decides *what to do about it*
with per-action thresholds from config (the cost of being wrong differs per
action). Structural ICT rule lives here, not in a prompt: H4 governs the
direction, M15 is the trigger, H1 resolves conflict — disagreement caps the
action at SETUP_B.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Optional

import config


@dataclass
class PolicyThresholds:
    setup_a: float = config.DREX_POLICY_SETUP_A
    setup_b: float = config.DREX_POLICY_SETUP_B
    min_conviction: float = config.DREX_POLICY_MIN_CONVICTION


DEFAULT_THRESHOLDS = PolicyThresholds()


@dataclass
class PolicyResult:
    action: str                     # SETUP_A (operar) / SETUP_B (observar) / STAND_DOWN
    score: float = 0.0              # joint probability of the governed direction
    direction: Optional[str] = None  # "comprar" | "vender" | None
    reasons: list[str] = field(default_factory=list)

    def as_dict(self) -> dict[str, Any]:
        return {"action": self.action, "score": round(self.score, 4),
                "direction": self.direction, "reasons": list(self.reasons)}


def _top(probs: Optional[dict[str, float]]) -> tuple[Optional[str], float]:
    """Highest-probability choice; ignores missing/non-numeric entries."""
    if not isinstance(probs, dict):
        return None, 0.0
    best, best_p = None, 0.0
    for key, value in probs.items():
        try:
            p = float(value)
        except (TypeError, ValueError):
            continue
        if p > best_p:
            best, best_p = str(key), p
    return best, best_p


def _evaluate_factors_only(factors: dict[str, Any], conviction: float,
                           th: PolicyThresholds) -> PolicyResult:
    """Factors-only action: base SETUP_A, same vetoes/caps as the full path."""
    score = 0.0
    reasons: list[str] = ["sem direcoes por TF: policy por fatores (base SETUP_A)"]

    def _num(key: str) -> Optional[float]:
        try:
            return float(factors.get(key))
        except (TypeError, ValueError):
            return None

    news_risk = _num("news_risk")
    if news_risk is not None and 0.0 <= news_risk <= 1.0 and news_risk >= config.DREX_POLICY_NEWS_RISK_MAX:
        return PolicyResult(action="STAND_DOWN", score=score,
                            reasons=[*reasons, f"news_risk {news_risk:.2f} >= {config.DREX_POLICY_NEWS_RISK_MAX}: STAND_DOWN"])

    capped = None
    regime = factors.get("regime")
    if regime == "caotico":
        capped = "regime caotico: teto SETUP_B"
        reasons.append(capped)
    sweep = _num("sweep_quality")
    if sweep is not None and 0.0 <= sweep <= 3.0 and sweep < config.DREX_POLICY_MIN_SWEEP_QUALITY:
        capped = f"sweep_quality {sweep:.0f} < {config.DREX_POLICY_MIN_SWEEP_QUALITY}: teto SETUP_B"
        reasons.append(capped)
    displacement = _num("displacement_strength")
    if displacement is not None and 0.0 <= displacement <= 1.0 and displacement < config.DREX_POLICY_MIN_DISPLACEMENT:
        capped = f"displacement {displacement:.2f} < {config.DREX_POLICY_MIN_DISPLACEMENT}: teto SETUP_B"
        reasons.append(capped)
    zone = _num("zone_quality")
    if zone is not None and 0.0 <= zone <= 3.0 and zone < config.DREX_POLICY_MIN_ZONE_QUALITY:
        capped = f"zone_quality {zone:.0f} < {config.DREX_POLICY_MIN_ZONE_QUALITY}: teto SETUP_B"
        reasons.append(capped)
    session = _num("session_quality")
    if session is not None and 0.0 <= session <= 3.0 and session < config.DREX_POLICY_MIN_SESSION_QUALITY:
        capped = f"session_quality {session:.0f} < {config.DREX_POLICY_MIN_SESSION_QUALITY}: teto SETUP_B"
        reasons.append(capped)
    if float(conviction or 0.0) < th.min_conviction:
        capped = f"conviccao {conviction} < {th.min_conviction}: teto SETUP_B"
        reasons.append(capped)

    if capped is not None:
        return PolicyResult(action="SETUP_B", score=score, reasons=reasons)
    reasons.append("fatores dentro dos limiares: SETUP_A")
    return PolicyResult(action="SETUP_A", score=score, reasons=reasons)


def evaluate_factors_only(factors: Optional[dict[str, Any]], conviction: float,
                          thresholds: Optional[PolicyThresholds] = None) -> PolicyResult:
    """Factor vetoes without per-TF direction (the review arm has no dir_probs).

    Same structural rules as ``evaluate``: news_risk veto stands down, every
    quality cap limits the action to SETUP_B; with all factors strong the
    action is SETUP_A. Missing factors are ignored.
    """
    th = thresholds or DEFAULT_THRESHOLDS
    # ``conviction`` is the single-scale integer index (0-2) produced by
    # ``drex_adapter.conviction_index`` — the same number behind the label.
    return _evaluate_factors_only(factors if isinstance(factors, dict) else {}, conviction, th)


def evaluate_risk_gate(factors: Optional[dict[str, Any]] = None,
                         thresholds: Optional[PolicyThresholds] = None) -> PolicyResult:
    """GO/NO-GO gate for DEMA Supertrend risk filtering (Drex System One D4 re-eval).

    The DST strategy is mechanical (price crosses DEMA 200, Supertrend(12,3) turns),
    so Drex is NOT asked to generate or confirm the signal — only to risk-veto it.
    This function answers: do market-wide risks (news, regime, volatility) permit a
    DST entry? Returns SETUP_A (GO) or STAND_DOWN (NO-GO). Fail-open on missing data:
    if no factor is vetoed the gate goes GO, because a missing risk assessment is
    better than losing the signal while asking it again later.

    Unlike ``evaluate``/``evaluate_factors_only``, there are no quality caps —
    every veto that fires STAND_DOWN. The volatility state uses a threshold below
    the score max so "extreme" (3) triggers NO-GO, not just "high".
    """
    th = thresholds or DEFAULT_THRESHOLDS
    factors = factors if isinstance(factors, dict) else {}

    score = 0.0
    reasons: list[str] = ["decisao de risco para armar no DST"]

    def _num(key: str) -> Optional[float]:
        try:
            return float(factors.get(key))
        except (TypeError, ValueError):
            return None

    # 1) Imunidade absoluta: anuncio iminente -> STAND_DOWN (DST gosta de calma)
    news_risk = _num("news_risk")
    if news_risk is not None and 0.0 <= news_risk <= 1.0 \
            and news_risk >= config.DREX_RISK_GATE_NEWS_RISK_MAX:
        return PolicyResult(action="STAND_DOWN", score=score, reasons=[*reasons,
                                                 f"news_risk {news_risk:.2f} >= {config.DREX_RISK_GATE_NEWS_RISK_MAX}: NO-GO"])

    # 2) Regime caotico faz o Supertrend chicotear -> STAND_DOWN
    regime = factors.get("regime")
    if regime == "caotico":
        return PolicyResult(action="STAND_DOWN", score=score, reasons=[*reasons,
                                            f"regime {regime}: NO-GO"])

    # 3) Volatilidade extrema distorce o ATR -> stop/edição
    volatility = _num("volatility_state")
    if volatility is not None and 0.0 <= volatility <= 3.0 \
            and volatility > config.DREX_RISK_GATE_MAX_VOLATILITY_STATE:
        return PolicyResult(action="STAND_DOWN", score=score, reasons=[*reasons,
                                            f"volatility_state {volatility:.0f} > {config.DREX_RISK_GATE_MAX_VOLATILITY_STATE}: NO-GO"])

    reasons.append("risco de mercado de baixo a moderado: GO")
    return PolicyResult(action="SETUP_A", score=score, reasons=reasons)


def evaluate(dir_probs: dict[str, dict[str, float]], conviction: float,
             factors: Optional[dict[str, Any]] = None,
             thresholds: Optional[PolicyThresholds] = None) -> PolicyResult:
    """Compose the action from per-timeframe direction probabilities.

    ``factors`` (Phase D battery) adds structural vetoes decided in code:
    ``news_risk`` above max stands down; chaotic regime, weak sweep,
    weak displacement, weak zone or weak session each cap the action at
    SETUP_B. Missing or out-of-domain factors are ignored, never fatal.

    Empty ``dir_probs`` (the review arm has no per-TF directions) switches to
    factors-only mode: the base action is SETUP_A when all present factors
    are strong, with the same vetoes/caps applied.
    """
    th = thresholds or DEFAULT_THRESHOLDS
    factors = factors if isinstance(factors, dict) else {}

    if not dir_probs:
        return _evaluate_factors_only(factors, conviction, th)

    p_h4 = (dir_probs or {}).get("h4")
    p_m15 = (dir_probs or {}).get("m15")
    p_h1 = (dir_probs or {}).get("h1")

    h4_choice, h4_p = _top(p_h4)
    if h4_choice is None or h4_choice == "aguardar":
        return PolicyResult(action="STAND_DOWN", direction=None,
                            reasons=["h4 sem direcao (aguardar ou sem dados): STAND_DOWN"])

    m15_choice, m15_p = _top(p_m15)
    if m15_choice is None or m15_choice != h4_choice:
        return PolicyResult(action="STAND_DOWN", direction=h4_choice, score=0.0,
                            reasons=[f"m15 contra ou sem gatilho (m15={m15_choice}, h4={h4_choice}): STAND_DOWN"])

    score = h4_p * m15_p
    reasons = [f"h4 {h4_choice} {h4_p:.2f} x m15 {m15_choice} {m15_p:.2f} = score {score:.2f}"]

    def _num(key: str) -> Optional[float]:
        try:
            return float(factors.get(key))
        except (TypeError, ValueError):
            return None

    # Veto absoluto: noticia iminente -> STAND_DOWN (custo de errar operando
    # em cima de noticia é o maior de todos).
    news_risk = _num("news_risk")
    if news_risk is not None and 0.0 <= news_risk <= 1.0 and news_risk >= config.DREX_POLICY_NEWS_RISK_MAX:
        return PolicyResult(action="STAND_DOWN", score=score, direction=h4_choice,
                            reasons=[*reasons, f"news_risk {news_risk:.2f} >= {config.DREX_POLICY_NEWS_RISK_MAX}: STAND_DOWN"])

    capped = None
    regime = factors.get("regime")
    if regime == "caotico":
        capped = "regime caotico: teto SETUP_B"
        reasons.append(capped)
    sweep = _num("sweep_quality")
    if sweep is not None and 0.0 <= sweep <= 3.0 and sweep < config.DREX_POLICY_MIN_SWEEP_QUALITY:
        capped = f"sweep_quality {sweep:.0f} < {config.DREX_POLICY_MIN_SWEEP_QUALITY}: teto SETUP_B"
        reasons.append(capped)
    displacement = _num("displacement_strength")
    if displacement is not None and 0.0 <= displacement <= 1.0 and displacement < config.DREX_POLICY_MIN_DISPLACEMENT:
        capped = f"displacement {displacement:.2f} < {config.DREX_POLICY_MIN_DISPLACEMENT}: teto SETUP_B"
        reasons.append(capped)
    zone = _num("zone_quality")
    if zone is not None and 0.0 <= zone <= 3.0 and zone < config.DREX_POLICY_MIN_ZONE_QUALITY:
        capped = f"zone_quality {zone:.0f} < {config.DREX_POLICY_MIN_ZONE_QUALITY}: teto SETUP_B"
        reasons.append(capped)
    session = _num("session_quality")
    if session is not None and 0.0 <= session <= 3.0 and session < config.DREX_POLICY_MIN_SESSION_QUALITY:
        capped = f"session_quality {session:.0f} < {config.DREX_POLICY_MIN_SESSION_QUALITY}: teto SETUP_B"
        reasons.append(capped)
    h1_choice, _ = _top(p_h1)
    if p_h1 is not None and h1_choice != h4_choice:
        capped = f"h1 em conflito ({h1_choice} vs {h4_choice}): teto SETUP_B"
        reasons.append(capped)
    if float(conviction or 0.0) < th.min_conviction:
        capped = f"conviccao {conviction} < {th.min_conviction}: teto SETUP_B"
        reasons.append(capped)

    if capped is not None:
        if score >= th.setup_b:
            return PolicyResult(action="SETUP_B", score=score, direction=h4_choice, reasons=reasons)
        reasons.append(f"score {score:.2f} < setup_b {th.setup_b}: STAND_DOWN")
        return PolicyResult(action="STAND_DOWN", score=score, direction=h4_choice, reasons=reasons)

    if score >= th.setup_a:
        reasons.append(f"score >= setup_a {th.setup_a}: SETUP_A")
        return PolicyResult(action="SETUP_A", score=score, direction=h4_choice, reasons=reasons)
    if score >= th.setup_b:
        reasons.append(f"setup_b <= score < setup_a: SETUP_B")
        return PolicyResult(action="SETUP_B", score=score, direction=h4_choice, reasons=reasons)
    reasons.append(f"score {score:.2f} < setup_b {th.setup_b}: STAND_DOWN")
    return PolicyResult(action="STAND_DOWN", score=score, direction=h4_choice, reasons=reasons)
