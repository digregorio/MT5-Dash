"""Drex (Nace.AI) decision-model adapter.

Drex is a finance-tuned decision model that answers typed questions (choice/score)
with calibrated probabilities rather than free-form text.

Two entry points:

* ``review_idea(idea)``            — ICT reviewer arm. Verdicts stay in the
  reviewer's enum (``operar``/``aguardar``/``descartar``) so the shadow race
  compares arms on the same scale.
* ``query_asset(symbol, context)`` — on-demand button. Answers the operator's
  question directly: ``comprar`` / ``vender`` / ``aguardar``.
"""
from __future__ import annotations

import json
import logging
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from typing import Any, Optional

from services.ai import settings
from services.ai import drex_policy
from services.ai.drex_state import STATE_SCHEMA_VERSION, stamp_state

import config

logger = logging.getLogger(__name__)

_MODEL = "drex-max-finance"
_TIMEOUT_SECONDS = 60.0
CONVICTION = ("baixa", "media", "alta")
REVIEW_VERDICTS = ("operar", "aguardar", "descartar")
QUERY_VERDICTS = ("comprar", "vender", "aguardar")
# Bulk scan ceiling: one Drex call per symbol; 22 mapped assets fit well
# inside the 120 req/min rate limit, so this is a safety valve, not a throttle.
SCAN_LIMIT = 40

# Fase D — bateria atômica: perguntas independentes avaliadas em paralelo na
# MESMA chamada /systemone. O veredito composto sai; os FATORES ficam e a
# policy (código) decide o que fazer com eles. Desligável em runtime.
#
# Score questions must send ``criteria`` as the legend's label strings, in
# legend order (the provider rejects numeric criteria — 422). ``legend``
# carries the human-readable scale; ``criteria`` is its string form.
def _score_question(instructions: str, legend: dict[str, str]) -> dict[str, Any]:
    return {
        "type": "score",
        "instructions": instructions,
        "legend": dict(legend),
        "criteria": list(legend.values()),
    }


_BATTERY_QUESTIONS: dict[str, dict[str, Any]] = {
    "regime": {
        "type": "choice",
        "instructions": (
            "Qual regime de mercado o estado descreve? "
            "`tendencia` = estrutura direcional clara com respeitos de nivel. "
            "`reversao` = mudanca de carater apos varrida/quebra relevante. "
            "`caotico` = sem respeitos, amplitude erratica, discordanca entre TFs."
        ),
        "criteria": {"tendencia": "tendencia", "reversao": "reversao", "caotico": "caotico"},
    },
    "sweep_quality": _score_question(
        "Qualidade da varrida de liquidez no estado (0-3). "
        "`0` = sem varrida relevante. `1` = varrida continua (retomada imediata). "
        "`2` = varrida limpa de pool menor. `3` = varrida limpa de pool maior (PDH/PDL/semanal) "
        "com rejeicao imediata.",
        {"0": "sem varrida", "1": "continua", "2": "limpa menor", "3": "limpa maior"},
    ),
    "displacement_strength": _score_question(
        "Forca do displacement a favor da estrutura (0-1). "
        "`0` = sem deslocamento. `1` = deslocamento agressivo de multiplos candles.",
        {"0": "fraco", "1": "forte"},
    ),
    "zone_quality": _score_question(
        "Qualidade da zona ativa mais proxima (0-3). "
        "`0` = sem zona relevante. `1` = zona distante/fraca. "
        "`2` = zona ativa com score decente. `3` = zona de origem HTF com preco dentro/na borda.",
        {"0": "nenhuma", "1": "fraca", "2": "boa", "3": "otima"},
    ),
    "news_risk": _score_question(
        "Risco de noticia de alto impacto iminente (0-1). "
        "`0` = sem evento relevante na janela. `1` = evento de alto impacto iminente.",
        {"0": "sem risco", "1": "risco alto"},
    ),
    "session_quality": _score_question(
        "Qualidade da janela operacional atual (0-3). "
        "`0` = fora de killzone. `1` = killzone menor (Asia). "
        "`2` = killzone de Londres ou NY PM. `3` = killzone NY AM (abertura de NY).",
        {"0": "fora", "1": "menor", "2": "media", "3": "prime"},
    ),
}


def battery_questions() -> dict[str, dict[str, Any]]:
    """The atomic question battery (same call, parallel, isolated answers)."""
    return {name: dict(q) for name, q in _BATTERY_QUESTIONS.items()}


# Fase D reavaliada — bateria DEMA Supertrend: apenas 3 perguntas de risco.
# Conceitos ICT (sweep, zone, displacement) NÃO se aplicam a uma estratégia
# mecânica. O Drex é um FILTRO DE RISCO (GO/NO-GO), não gerador de sinal.
_DST_BATTERY_QUESTIONS: dict[str, dict[str, Any]] = {
    "news_risk": _BATTERY_QUESTIONS["news_risk"],
    "regime": _BATTERY_QUESTIONS["regime"],
    "volatility_state": _score_question(
        "Como voce caracteriza a volatilidade atual (0-3)? "
        "`0` = muito baixa (ranges apertados, whipsaw provavel). "
        "`1` = baixa. `2` = normal/gerenciavel. "
        "`3` = extrema (erratica, ranges largos, ATR distorcido).",
        {"0": "muito baixa", "1": "baixa", "2": "normal", "3": "extrema"},
    ),
}


def dst_battery_questions() -> dict[str, dict[str, Any]]:
    """DEMA Supertrend battery: only risk-relevant questions (no ICT concepts)."""
    return {name: dict(q) for name, q in _DST_BATTERY_QUESTIONS.items()}


def dst_extract_factors(answers: Any) -> dict[str, Any]:
    """Extract DEMA Supertrend risk factors; tolerant to missing questions."""
    if not isinstance(answers, dict):
        return {}
    factors: dict[str, Any] = {}
    for name in _DST_BATTERY_QUESTIONS:
        ans = answers.get(name)
        if not isinstance(ans, dict):
            continue
        if name == "regime":
            choice = ans.get("choice")
            if choice in ("tendencia", "reversao", "caotico"):
                factors["regime"] = choice
            continue
        try:
            score = float(ans.get("score"))
        except (TypeError, ValueError):
            continue
        factors[name] = score
    return factors


def extract_factors(answers: Any) -> dict[str, Any]:
    """Atomic factors from the battery answers; tolerant to missing questions."""
    if not isinstance(answers, dict):
        return {}
    factors: dict[str, Any] = {}
    for name in _BATTERY_QUESTIONS:
        ans = answers.get(name)
        if not isinstance(ans, dict):
            continue
        if name == "regime":
            choice = ans.get("choice")
            if choice in ("tendencia", "reversao", "caotico"):
                factors["regime"] = choice
            continue
        try:
            score = float(ans.get("score"))
        except (TypeError, ValueError):
            continue
        factors[name] = score
    return factors


def _extract_probabilities(answers: Any) -> Optional[dict[str, dict[str, float]]]:
    """Probabilities per question, tolerant to missing/malformed shapes."""
    if not isinstance(answers, dict):
        return None
    out: dict[str, dict[str, float]] = {}
    for name, ans in answers.items():
        if not isinstance(ans, dict) or not isinstance(ans.get("probabilities"), dict):
            continue
        probs: dict[str, float] = {}
        for key, value in ans["probabilities"].items():
            try:
                probs[str(key)] = float(value)
            except (TypeError, ValueError):
                continue
        if probs:
            out[str(name)] = probs
    return out or None


def _log_decision(*, call_kind: str, symbol: str, timeframe: str = "", idea_id: Optional[str] = None,
                  state: Optional[dict] = None, questions: Optional[dict] = None, resp: Any = None,
                  error: Optional[str] = None, latency_ms: Optional[int] = None,
                  request_id: Optional[str] = None, verdict: Optional[str] = None,
                  conviction: Optional[str] = None) -> None:
    """Best-effort persistence of the decision triple (D1). Never raises."""
    try:
        from services.storage.sqlite_store import get_store
        answers = resp.get("answers") if isinstance(resp, dict) else None
        stamped = state if isinstance(state, dict) else {}
        get_store().insert_drex_decision({
            "symbol": symbol, "timeframe": timeframe, "call_kind": call_kind,
            "idea_id": idea_id, "state": stamped, "questions": questions or {},
            "answers": answers, "probabilities": _extract_probabilities(answers),
            "error": error, "latency_ms": latency_ms, "request_id": request_id,
            "as_of": stamped.get("as_of") or datetime.now(tz=timezone.utc).isoformat(timespec="seconds"),
            "state_schema_version": stamped.get("state_schema_version", STATE_SCHEMA_VERSION),
            "model": _MODEL, "verdict": verdict, "conviction": conviction,
        })
    except Exception:  # noqa: BLE001 - telemetry never breaks the caller
        logger.debug("drex decision log failed", exc_info=True)


def _systemone(state: dict[str, Any], questions: dict[str, Any], api_key: str,
               timeout: Optional[float] = None) -> dict[str, Any]:
    """One POST to Drex /systemone; returns the parsed JSON body.

    ``timeout`` lets short-lived callers (e.g. the DST risk gate inside the
    alert worker loop) cap the wait instead of the default 60s.
    """
    import config
    from services.ai import runtime
    from services.ai.vyce_client import AiError
    if not api_key:
        raise AiError("not_configured")
    body = json.dumps({"model": _MODEL, "state": state, "questions": questions}).encode("utf-8")
    req = urllib.request.Request(
        settings.base_url_4().rstrip("/") + "/systemone",
        data=body,
        method="POST",
        headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
    )
    attempt = runtime.reserve_attempt(arm=_MODEL, model=_MODEL, base_url=settings.base_url_4(), source="drex",
                                      daily_limit=config.ICT_AI_MAX_REVIEWS_PER_DAY,
                                      hourly_limit=config.ICT_AI_MAX_PER_HOUR,
                                      per_arm_limit=config.ICT_AI_MAX_PER_ARM_PER_DAY,
                                      probe_seconds=max(900, float(timeout or _TIMEOUT_SECONDS) + 30))
    started = time.monotonic()
    try:
        with urllib.request.urlopen(req, timeout=float(timeout or _TIMEOUT_SECONDS)) as resp:
            result = json.load(resp)
        if not isinstance(result, dict):
            raise AiError("bad_response")
    except Exception as exc:
        status = exc.code if isinstance(exc, AiError) else _error_status(exc)[0].removeprefix("error:")
        runtime.finish_attempt(attempt, status=status, latency_ms=int((time.monotonic() - started) * 1000),
                               breaker_threshold=config.ICT_AI_CIRCUIT_THRESHOLD,
                               breaker_cooldown=config.ICT_AI_CIRCUIT_COOLDOWN)
        raise
    runtime.finish_attempt(attempt, status="success", latency_ms=int((time.monotonic() - started) * 1000),
                           tokens=_usage(result)["tokens"], breaker_threshold=config.ICT_AI_CIRCUIT_THRESHOLD,
                           breaker_cooldown=config.ICT_AI_CIRCUIT_COOLDOWN)
    return result


def _usage(resp: dict[str, Any]) -> dict[str, int]:
    """Best-effort Drex usage without assuming one response envelope."""
    usage = resp.get("usage") if isinstance(resp.get("usage"), dict) else {}
    tokens = usage.get("total_tokens", resp.get("total_tokens", 0))
    try:
        return {"tokens": max(0, int(tokens or 0))}
    except (TypeError, ValueError):
        return {"tokens": 0}


def _error_status(exc: Exception) -> tuple[str, str]:
    """Stable reviewer status and safely bounded detail for failed Drex calls."""
    from services.ai.vyce_client import AiError
    if isinstance(exc, AiError):
        return f"error:{exc.code}", exc.code
    if isinstance(exc, urllib.error.HTTPError):
        detail = ""
        try:
            body = json.load(exc)
            detail = str((body.get("error") or {}).get("message") or body.get("message") or "")
        except Exception:  # pragma: no cover - provider may return non-JSON
            pass
        return f"error:http_{exc.code}", f"drex HTTP {exc.code}: {detail}"[:400]
    if isinstance(exc, TimeoutError):
        return "error:timeout", f"drex timed out after {_TIMEOUT_SECONDS:.0f}s"
    if isinstance(exc, urllib.error.URLError):
        return "error:upstream", f"drex upstream: {exc.reason}"[:400]
    return "error:internal", str(exc)[:400]


def conviction_index(conviction_data: Optional[dict[str, Any]]) -> int:
    """Single conviction scale: the score rounded to an integer and clamped 0-2.

    0 when the answer is missing, malformed or of the wrong type. This index
    is the ONE scale shared by the label (``CONVICTION[idx]``) and the
    ``conviction`` value passed to the policy — label and code decision can
    never drift apart.
    """
    if not isinstance(conviction_data, dict) or conviction_data.get("type") != "score":
        return 0
    try:
        idx = int(round(float(conviction_data.get("score"))))
    except (TypeError, ValueError):
        return 0
    return max(0, min(len(CONVICTION) - 1, idx))


def _conviction_label(conviction_data: dict[str, Any]) -> str:
    """Drex score answer -> conviction label (via the single conviction scale)."""
    return CONVICTION[conviction_index(conviction_data)]


_CONVICTION_QUESTIONS = {
    "conviction": {
        "type": "score",
        "instructions": (
            "Quanto protege a confianca desta operacao? "
            "`baixa` = sinais contraditorios ou protocolo nao alinhado. "
            "`media` = elemento tipico (ex. perda de liquidez) mas sem ativador forte. "
            "`alta` = liquidez varrida, displacement HTF e multiplas confirmacoes alinhadas."
        ),
        "legend": {"0": "baixa", "1": "media", "2": "alta"},
        "criteria": ["baixa", "media", "alta"],
    },
}


def _state_from_idea(idea: dict[str, Any]) -> dict[str, Any]:
    """State schema v2: the real ICT setup data, scalars only.

    v1 sent ``str(dict)`` debris (``swept_pool`` = repr cut at 120 chars,
    ``entry_level`` reading the wrong key) and ``idea["stats"]``, which never
    exists — the real group statistics live in ``idea["probability"]``. v2
    carries the closed scalars Drex needs, and a bare idea still works
    (unknown values come back as ``None``).
    """
    def _sub(key: str) -> dict[str, Any]:
        value = idea.get(key)
        return value if isinstance(value, dict) else {}

    def _num(value: Any) -> Optional[float]:
        try:
            return float(value)
        except (TypeError, ValueError):
            return None

    def _int(value: Any) -> Optional[int]:
        try:
            return int(float(value))
        except (TypeError, ValueError):
            return None

    levels, sweep, features = _sub("levels"), _sub("sweep"), _sub("features")
    mss, zone, gates, prob = _sub("mss"), _sub("zone"), _sub("gates"), _sub("probability")
    edge = _sub("edge")
    return {
        "symbol": idea.get("symbol") or "",
        "timeframe": idea.get("timeframe") or "",
        "direction": idea.get("direction"),
        # Keep the state vocabulary aligned with ICT's actual higher timeframe
        # field (``h3_bias`` was a typo and made Drex receive an orphan field).
        "h4_bias": edge.get("bias") or idea.get("bias") or "neutral",
        "score": _num(idea.get("score")),
        "entry": _num(levels.get("entry_ref")),
        "stop": _num(levels.get("stop")),
        "rr": _num(features.get("rr")),
        "sweep": {"pool": sweep.get("pool"), "pool_class": sweep.get("pool_class"),
                  "wick_atr": _num(features.get("sweep_wick_atr")),
                  "raid_bars": _int(features.get("raid_bars"))},
        "structure": {"mss_type": features.get("mss_type") or mss.get("type"),
                      "displacement_atr": _num(features.get("disp_atr")),
                      "displacement_fvg": bool(features.get("disp_fvg"))},
        "zone": {"kind": zone.get("kind"), "height_atr": _num(features.get("zone_height_atr")),
                 "retracement": _num(features.get("zone_retracement")), "in_ote": features.get("in_ote")},
        "killzone": features.get("killzone_at_mss"),
        "killzone_active": gates.get("killzone_active"),
        "minutes_to_event": _num(features.get("news_minutes")),
        "similar": {"n": _int(prob.get("group_n")), "win_rate": _num(prob.get("p")),
                    "exp_r": _num(prob.get("exp_r"))},
    }


# ------------------------------------------------------------------ reviewer arm
def review_version() -> str:
    """The deployed ICT question battery, not an unrelated chat prompt."""
    return "drex-ict-battery-v1" if getattr(config, "DREX_BATTERY_ENABLED", True) else "drex-ict-verdict-v1"


def review_idea(idea: dict[str, Any], idea_id: Optional[str] = None) -> dict[str, Any]:
    """Review one ICT idea with Drex (race-compatible verdict enum)."""
    api_key = settings.api_key_4()
    if not api_key:
        return {"status": "error:not_configured", "verdict": "aguardar", "conviction": "baixa",
                "reason": "METATRADER_DASH_AI4_API_KEY not configured"}

    questions = {
        "verdict": {
            "type": "choice",
            "instructions": (
                "Emita a decisao da operacao com base no contexto financeiro fornecido. "
                "`operar` = setup validado com liquidez varrida e bias HTF alinhado. "
                "`aguardar` = setup incerto ou sujeito a noticias posteriores. "
                "`descartar` = preco contrario ao enviesamento, risco de varredura continua."
            ),
            "criteria": {"operar": "operar", "aguardar": "aguardar", "descartar": "descartar"},
        },
        **_CONVICTION_QUESTIONS,
    }
    battery_on = bool(getattr(config, "DREX_BATTERY_ENABLED", True))
    if battery_on:
        questions.update(battery_questions())
    state = {}
    timeframe = str(idea.get("timeframe") or "")
    started = time.monotonic()
    try:
        state = stamp_state(_state_from_idea(idea))
        started = time.monotonic()
        resp = _systemone(state, questions, api_key)
        took = time.monotonic() - started
        answers = resp.get("answers", {})
        verdict = answers.get("verdict", {}).get("choice") or "aguardar"
        if verdict not in REVIEW_VERDICTS:
            verdict = "aguardar"
        conviction_idx = conviction_index(answers.get("conviction"))
        conviction = _conviction_label(answers.get("conviction", {}))
        latency_ms = int(took * 1000)
        logger.info("drex review ok in %.0fms verdict=%s conviction=%s", took * 1000, verdict, conviction)
        factors = extract_factors(answers) if battery_on else {}
        policy = drex_policy.evaluate_factors_only(factors, conviction_idx).as_dict() if battery_on else None
        _log_decision(call_kind="review", symbol=str(idea.get("symbol") or "").upper(), timeframe=timeframe,
                      idea_id=idea_id, state=state, questions=questions, resp=resp,
                      latency_ms=latency_ms, request_id=resp.get("request_id"),
                      verdict=verdict, conviction=conviction)
        result = {"status": "valid", "verdict": verdict, "conviction": conviction,
                  "reasons": [f"drex: {verdict} (confianca {conviction})"],
                  "latency_ms": latency_ms, "tokens": _usage(resp)["tokens"],
                  "request_id": resp.get("request_id"), "idea_id": idea_id, "as_of": state["as_of"]}
        if battery_on:
            result["factors"] = factors
            result["policy"] = policy
        return result
    except Exception as exc:  # noqa: BLE001
        status, reason = _error_status(exc)
        logger.warning("drex review failed (%s): %s", status, reason)
        _log_decision(call_kind="review", symbol=str(idea.get("symbol") or "").upper(), timeframe=timeframe,
                      idea_id=idea_id, state=state, questions=questions, error=reason,
                      latency_ms=int((time.monotonic() - started) * 1000))
        return {"status": status, "verdict": "aguardar", "conviction": "baixa", "reason": reason,
                "idea_id": idea_id, "as_of": state.get("as_of")}


# --------------------------------------------------------------- on-demand query
def query_asset(symbol: str, context: Optional[dict[str, Any]] = None) -> dict[str, Any]:
    """Operator button: does the context say buy, sell or wait for ``symbol``?

    ``context`` may carry the live read from the dashboard (bias, zones, price).
    Returns verdict (comprar/vender/aguardar), conviction and the probabilities.
    """
    api_key = settings.api_key_4()
    if not api_key:
        return {"status": "disabled", "reason": "METATRADER_DASH_AI4_API_KEY not configured"}
    context = context or {}
    state = {
        "symbol": str(symbol).upper(),
        "h4_bias": context.get("bias") or "neutral",
        "active_zones": int(context.get("active_zones") or 0),
        "setup_score": int(context.get("setup_score") or 0),
        "near_zone": bool(context.get("near_zone")),
        "minutes_to_high_impact_event": context.get("minutes_to_high_impact_event"),
        "killzone": context.get("killzone") or "none",
        "note": str(context.get("note") or "")[:200],
    }
    # Market structure from the closed-bar cache (last ~5 hours of M15).
    for key in ("last_close", "change_pct_last10", "range_position_pct"):
        if context.get(key) is not None:
            state[key] = context[key]
    # Measured market context (Task 10): facts from market-context/v1, forwarded
    # as-is. RANGE stays RANGE (not reversao), HIGH_VOLATILITY is not caotico.
    mc = context.get("market_context")
    if isinstance(mc, dict) and mc.get("regime"):
        state["market_context"] = mc
    questions = {
        "verdict": {
            "type": "choice",
            "instructions": (
                "Dado o contexto do ativo, o operador deve: "
                "`comprar` (procurar entrada de compra / long), "
                "`vender` (procurar entrada de venda / short) ou "
                "`aguardar` (sem vantagem clara agora). "
                "Baseie-se no bias estrutural, zonas ativas e proximidade de noticia."
            ),
            "criteria": {"comprar": "comprar", "vender": "vender", "aguardar": "aguardar"},
        },
        **_CONVICTION_QUESTIONS,
    }
    state = stamp_state(state)
    try:
        started = time.monotonic()
        resp = _systemone(state, questions, api_key)
        took = time.monotonic() - started
        answers = resp.get("answers", {})
        verdict = answers.get("verdict", {}).get("choice") or "aguardar"
        if verdict not in QUERY_VERDICTS:
            verdict = "aguardar"
        probabilities = {k: round(float(v), 4) for k, v in (answers.get("verdict", {}).get("probabilities") or {}).items()}
        _log_decision(call_kind="query", symbol=str(symbol).upper(), state=state, questions=questions,
                      resp=resp, latency_ms=int(took * 1000), request_id=resp.get("request_id"),
                      verdict=verdict, conviction=_conviction_label(answers.get("conviction", {})))
        return {
            "status": "ok",
            "symbol": str(symbol).upper(),
            "verdict": verdict,
            "conviction": _conviction_label(answers.get("conviction", {})),
            "probabilities": probabilities,
            "state": state,
            "latency_ms": int(took * 1000),
            "request_id": resp.get("request_id"),
            "as_of": state["as_of"],
        }
    except urllib.error.HTTPError as exc:
        detail = ""
        try:
            detail = json.load(exc).get("error", {}).get("message", "")
        except Exception:
            pass
        logger.warning("drex query HTTP %s — %s", exc.code, detail)
        _log_decision(call_kind="query", symbol=str(symbol).upper(), state=state, questions=questions,
                      error=f"drex HTTP {exc.code}: {detail}"[:400])
        return {"status": "error", "symbol": str(symbol).upper(),
                "reason": f"drex HTTP {exc.code}: {detail}"[:400]}
    except Exception as exc:  # noqa: BLE001
        logger.warning("drex query failed: %s", exc)
        _log_decision(call_kind="query", symbol=str(symbol).upper(), state=state, questions=questions,
                      error=str(exc)[:400])
        return {"status": "error", "symbol": str(symbol).upper(), "reason": str(exc)[:400]}


# --------------------------------------------------------------- bulk scan
_SCAN_TFS = ("m15", "h1", "h4")
_SCAN_TF_LABEL = {"m15": "M15 (intraday, ~24h)", "h1": "H1 (curto prazo, ~2 dias)", "h4": "H4 (estrutura principal, ~1 semana)"}


def _tf_verdict_question(tf: str) -> dict[str, Any]:
    return {
        "type": "choice",
        "instructions": (
            f"Decisao no timeframe {(_SCAN_TF_LABEL[tf])}, dado o estado completo do ativo. "
            "`comprar` = estruturar busca de compra (liquidez varrida abaixo, displacement de compra, "
            "zona de demanda proxima ou preco em discount). "
            "`vender` = estruturar busca de venda (liquidez varrida acima, displacement de venda, "
            "zona de oferta proxima ou preco em premium). "
            "`aguardar` = estrutura mista, zona distante, fora de killzone ou noticia iminente."
        ),
        "criteria": {"comprar": "comprar", "vender": "vender", "aguardar": "aguardar"},
    }


def scan_symbol(symbol: str, context: dict[str, Any]) -> dict[str, Any]:
    """Bulk scan: ONE Drex call per symbol answering M15, H1 and H4 verdicts.

    ``context`` (built by the API from the read-only ICT store) carries, per
    timeframe, the last close, the window change and the position inside the
    range — plus zone/events counts that ground the ICT decision theory.
    Returns per-TF verdicts with calibrated probabilities.
    """
    api_key = settings.api_key_4()
    if not api_key:
        return {"status": "disabled", "symbol": str(symbol).upper(),
                "reason": "METATRADER_DASH_AI4_API_KEY not configured"}
    context = context or {}
    tfs_in = context.get("timeframes") or {}
    state = {
        "symbol": str(symbol).upper(),
        "h4_bias": context.get("bias") or "neutral",
        "killzone": context.get("killzone") or "none",
        "active_zones": int(context.get("active_zones") or 0),
        "nearest_zone_pct": context.get("nearest_zone_pct"),
        "sweeps_last_12h": int(context.get("sweeps_12h") or 0),
        "mss_last_12h": int(context.get("mss_12h") or 0),
        "setup_score": context.get("setup_score"),
        "timeframes": {},
    }
    for tf in _SCAN_TFS:
        data = tfs_in.get(tf) or {}
        state["timeframes"][tf] = {
            "last_close": data.get("last_close"),
            "change_pct_window": data.get("change_pct"),
            "range_position_pct": data.get("range_position_pct"),
        }
    # Measured market context (Task 10): per-TF facts forwarded as-is.
    mc = context.get("market_context")
    if isinstance(mc, dict) and mc.get("regime"):
        state["market_context"] = mc
    questions = {
        "verdict_m15": _tf_verdict_question("m15"),
        "verdict_h1": _tf_verdict_question("h1"),
        "verdict_h4": _tf_verdict_question("h4"),
        "conviction": {
            "type": "score",
            "instructions": (
                "Confianca geral no conjunto das tres decisoes para este ativo: "
                "`baixa` = timeframes discordantes ou dados incompletos. "
                "`media` = dois timeframes alinhados. "
                "`alta` = os tres timeframes apontam para o mesmo lado com estrutura clara."
            ),
            "legend": {"0": "baixa", "1": "media", "2": "alta"},
            "criteria": ["baixa", "media", "alta"],
        },
    }
    battery_on = bool(getattr(config, "DREX_BATTERY_ENABLED", True))
    if battery_on:
        questions.update(battery_questions())
    try:
        stamped = stamp_state(state)
    except Exception as exc:  # noqa: BLE001 - stamping must not leak a raw crash
        logger.warning("drex scan %s failed to stamp state: %s", symbol, exc)
        _log_decision(call_kind="scan", symbol=str(symbol).upper(), state=state, questions=questions,
                      error=f"drex state stamp failed: {exc}"[:400])
        return {"status": "error", "symbol": str(symbol).upper(),
                "reason": f"drex state stamp failed: {exc}"[:400]}
    try:
        started = time.monotonic()
        resp = _systemone(stamped, questions, api_key)
        took = time.monotonic() - started
        answers = resp.get("answers", {})
        out_tfs = {}
        for tf in _SCAN_TFS:
            ans = answers.get(f"verdict_{tf}", {})
            verdict = ans.get("choice") or "aguardar"
            if verdict not in QUERY_VERDICTS:
                verdict = "aguardar"
            probs = {k: round(float(v), 4) for k, v in (ans.get("probabilities") or {}).items()}
            out_tfs[tf] = {"verdict": verdict, "probabilities": probs}
        conviction_idx = conviction_index(answers.get("conviction"))
        conviction = _conviction_label(answers.get("conviction", {}))
        logger.info("drex scan %s ok in %.0fms (m15=%s h1=%s h4=%s)", symbol, took * 1000,
                    out_tfs["m15"]["verdict"], out_tfs["h1"]["verdict"], out_tfs["h4"]["verdict"])
        factors = extract_factors(answers) if battery_on else {}
        policy = drex_policy.evaluate(
            {tf: out_tfs[tf]["probabilities"] for tf in _SCAN_TFS},
            conviction=conviction_idx, factors=factors).as_dict()
        stamped["policy"] = policy
        if battery_on:
            stamped["factors"] = factors
        _log_decision(call_kind="scan", symbol=str(symbol).upper(), state=stamped, questions=questions,
                      resp=resp, latency_ms=int(took * 1000), request_id=resp.get("request_id"),
                      verdict=out_tfs["h4"]["verdict"], conviction=conviction)
        result = {"status": "ok", "symbol": str(symbol).upper(), "timeframes": out_tfs,
                  "conviction": conviction, "state": stamped, "latency_ms": int(took * 1000),
                  "request_id": resp.get("request_id"), "as_of": stamped["as_of"], "policy": policy}
        if battery_on:
            result["factors"] = factors
        return result
    except urllib.error.HTTPError as exc:
        detail = ""
        try:
            detail = json.load(exc).get("error", {}).get("message", "")
        except Exception:
            pass
        logger.warning("drex scan %s HTTP %s — %s", symbol, exc.code, detail)
        _log_decision(call_kind="scan", symbol=str(symbol).upper(), state=stamped, questions=questions,
                      error=f"drex HTTP {exc.code}: {detail}"[:400])
        return {"status": "error", "symbol": str(symbol).upper(),
                "reason": f"drex HTTP {exc.code}: {detail}"[:400]}
    except Exception as exc:  # noqa: BLE001
        logger.warning("drex scan %s failed: %s", symbol, exc)
        _log_decision(call_kind="scan", symbol=str(symbol).upper(), state=stamped, questions=questions,
                      error=str(exc)[:400])
        return {"status": "error", "symbol": str(symbol).upper(), "reason": str(exc)[:400]}


def is_configured() -> bool:
    return bool(settings.api_key_4())


def status() -> dict[str, Any]:
    return {
        "model": _MODEL,
        "provider": "nace/drex",
        "enabled": is_configured(),
        "reason": None if is_configured() else "METATRADER_DASH_AI4_API_KEY not configured",
    }


def dst_risk_gate(symbol: str, timeframe: str, sig: dict[str, Any], *,
                  risk: dict[str, Any], minutes_to_event: Optional[int] = None,
                  timeout: float = 15.0,
                  market_context: Optional[dict[str, Any]] = None) -> dict[str, Any]:
    """DEMA Supertrend risk gate: asks Drex to vet the signal before alerting.

    Returns ``{"status": "ok"|"skipped"|"error", "action": "GO"|"NO_GO",
    "reasons": list[str], "factors": dict}``.

    State sent to Drex: ``symbol, timeframe, side, close,
    minutes_to_high_impact_event`` plus the three ``risk`` keys
    (``atr_ratio``, ``dema_distance_atr``, ``flips_last_50``). When the worker
    supplies a measured ``market_context`` block (schema/time/regime/
    volatility_state/atr_percentile), it is forwarded as facts — the model
    still decides, and no deterministic veto exists (operator decision L438).

    Always calls ``_log_decision(call_kind="dst_gate", ...)``.
    On error or missing key the gate fails open: ``action="GO"``.
    """
    api_key = settings.api_key_4()
    if not api_key:
        return {"status": "skipped", "action": "GO", "reasons": ["Drex provider key not configured"], "factors": {}}

    side = "long" if int(sig.get("trend", 0)) == 1 else "short"
    close = float(sig.get("close", 0.0))

    state = {
        "symbol": symbol,
        "timeframe": timeframe,
        "side": side,
        "close": close,
        "atr_ratio": risk.get("atr_ratio"),
        "dema_distance_atr": risk.get("dema_distance_atr"),
        "flips_last_50": risk.get("flips_last_50"),
        "minutes_to_high_impact_event": minutes_to_event,
    }
    if isinstance(market_context, dict) and market_context.get("regime"):
        # Facts measured by market-context/v1, NOT the battery's inferred enum
        # values: RANGE is not reversao, HIGH_VOLATILITY is not caotico. The
        # policy keeps consuming only the answers.
        state["market_context"] = market_context
    questions = dst_battery_questions()

    try:
        resp = _systemone(state, questions, api_key, timeout=timeout)
        answers = resp.get("answers", {}) if isinstance(resp, dict) else {}
        factors = dst_extract_factors(answers)
        gate_result = drex_policy.evaluate_risk_gate(factors)
        action = "GO" if gate_result.action == "SETUP_A" else "NO_GO"
        _log_decision(call_kind="dst_gate", symbol=symbol, timeframe=timeframe, state=state,
                      questions=questions, resp=resp, verdict=action,
                      conviction=_conviction_label(answers.get("conviction", {})))
        return {"status": "ok", "action": action, "reasons": gate_result.reasons, "factors": factors}
    except Exception as exc:  # noqa: BLE001
        # Fail-open: on any error the gate does not block the signal.
        _log_decision(call_kind="dst_gate", symbol=symbol, timeframe=timeframe, state=state,
                      questions=questions, error=str(exc)[:400])
        return {"status": "error", "action": "GO", "reasons": [f"gate error: {exc}"], "factors": {}}
