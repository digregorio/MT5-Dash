"""Payload builder (plan §7.2, contract ``ict-review-input-v2``) and reply validation (§3.4).

The payload carries only what the engine measured at detection time — no login,
balance, positions, key or user trade history. Validation is strict:

* closed enums (verdict, conviction);
* 1–3 reasons, up to 3 risks, each citing payload paths that exist;
* every number written in a text must exist in the payload (±1 tick);
* summary up to 60 words.

An invalid reply raises :class:`InvalidReview` listing every violation so the
caller can retry once with the errors described, then record ``status=invalid``.
"""
from __future__ import annotations

import hashlib
import json
import re
from typing import Any

from services.ict.prompts.review_v1 import CONVICTIONS, VERDICTS

SCHEMA_VERSION = 1
CONTRACT = "ict-review-input-v2"
INPUT_CONTRACT_V3 = "ict-review-input-v3"

_WORD = re.compile(r"[\w.,%+\-]*\d[\w.,%+\-]*")


def _num(value: Any) -> Any:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number


def _asset_class(canonical: str) -> str:
    upper = (canonical or "").upper()
    if any(upper.startswith(prefix) for prefix in ("XAU", "XAG", "XPT", "GOLD", "SILVER")):
        return "metais"
    if any(upper.startswith(prefix) for prefix in ("US30", "US100", "US500", "US2000", "DE40", "UK100", "JP225", "NAS", "SPX", "DJ", "GER", "CAC")):
        return "indices"
    if any(upper.startswith(prefix) for prefix in ("WTI", "USOIL", "UKOIL", "BRENT", "NGAS", "XBR", "XTB")):
        return "energia"
    if len(upper) == 6 and upper.isalpha():
        return "fx"
    if upper.startswith(("BTC", "ETH", "XRP", "SOL", "DOGE", "BCH", "LTC", "ADA")):
        return "cripto"
    return "outros"


def build_payload(idea: dict[str, Any], *, probability: dict[str, Any] | None = None,
                  include_context: bool = False, shared_context: Optional[dict[str, Any]] = None) -> dict[str, Any]:
    """The §7.2 payload for one idea.

    Task 11 (H3/H7): with ``include_context=True`` the payload becomes the
    ``ict-review-input-v3`` contract — it gains the discriminator
    ``input_contract`` and the measured ``context`` block frozen at detection
    (``features["context"]``, validated by the market-context reader). The v2
    payload stays byte-identical by default (the shadow race keeps its label).
    """
    prob = probability if isinstance(probability, dict) else None
    features = dict(idea.get("features") or {})
    levels = dict(idea.get("levels") or {})
    zone = dict(idea.get("zone") or {})
    leg = dict(idea.get("leg") or {})
    mss = dict(idea.get("mss") or {})
    sweep = dict(idea.get("sweep") or {})
    gates = dict(idea.get("gates") or {})

    targets = []
    for item in levels.get("targets") or []:
        try:
            targets.append({"name": str(item.get("name")), "price": float(item["price"]), "r": round(float(item["r"]), 2)})
        except (KeyError, TypeError, ValueError):
            continue
    opposing = targets[:3]
    beyond_stop = []
    stop = _num(levels.get("stop"))
    direction = idea.get("direction")
    for item in levels.get("targets") or []:
        price = _num(item.get("price"))
        if price is None or stop is None:
            continue
        same_side = price < stop if direction == "long" else price > stop
        if same_side:
            atr = _num(levels.get("atr")) or 0.0
            beyond = abs(stop - price) / atr if atr else None
            beyond_stop.append({"name": str(item.get("name")), "price": price,
                                "atr_beyond_stop": round(beyond, 2) if beyond is not None else None})
    beyond_stop = beyond_stop[:3]

    # R-2 FIX: h4_bias is the bias DIRECTION (bullish/bearish), not the source label.
    # The model needs to know if HTF agrees with the setup direction.
    h4_bias = idea.get("bias")  # "bullish" | "bearish" | None
    payload: dict[str, Any] = {
        "idea_id": idea.get("idea_id"), "symbol": idea.get("canonical_symbol") or idea.get("symbol"),
        "asset_class": _asset_class(idea.get("canonical_symbol") or idea.get("symbol") or ""),
        "direction": direction, "timeframe": idea.get("timeframe"),
        "confluent_timeframes": [f"{c.get('timeframe')} {c.get('zone_kind')}" for c in idea.get("confluent") or []],
        "detected_at_server": idea.get("detected_at"), "state": idea.get("state"),
        "levels": {
            "entry": _num(levels.get("entry_ref")), "stop": stop,
            "zone_top": _num(zone.get("top")), "zone_bottom": _num(zone.get("bottom")),
            "confirmation": _num(idea.get("confirmation", {}).get("price")) if isinstance(idea.get("confirmation"), dict) else None,
            "targets": targets,
        },
        "structure": {
            "mss_type": features.get("mss_type"), "bars_sweep_to_mss": features.get("bars_sweep_to_mss"),
            "displacement_atr": features.get("disp_atr"), "displacement_fvg": bool(features.get("disp_fvg")),
            "volume_ratio": features.get("volume_ratio"),
        },
        "sweep": {"pool": sweep.get("pool"), "pool_class": sweep.get("pool_class"), "wick_atr": features.get("sweep_wick_atr"),
                  "raid_bars": features.get("raid_bars")},
        "location": {"leg_pct": features.get("zone_retracement"),
                     "in_ote": bool(features.get("in_ote"))},
        "zone": {"kind": zone.get("kind"), "height_atr": features.get("zone_height_atr"),
                 "entered": bool(idea.get("zone_entry"))},
        "htf": {"h4_bias": h4_bias if h4_bias in ("bullish", "bearish") else None,
                "h4_trend": (str(features.get("htf_trend")) if features.get("htf_trend") else None)},
        "liquidity": {"opposing": opposing, "beyond_stop": beyond_stop},
        "session": {"killzone_at_mss": features.get("killzone_at_mss"),
                    "killzone_now": gates.get("killzone_active"),
                    "killzone": idea.get("killzone")},
        "news": {"minutes_to_event": features.get("news_minutes"),
                 "event": (idea.get("suppressed_reason") or None) if idea.get("suppressed") else None},
        "edgefinder": {"direction": features.get("edgefinder")},
        "setup_score": idea.get("score"),
        "po3": (features.get("po3") or None) and {
            "phase": features["po3"].get("phase"),
            "sequence_ok": features["po3"].get("sequence_ok"),
            "accumulation_bars": (features["po3"].get("accumulation") or {}).get("bars"),
            "manipulation_wick_atr": (features["po3"].get("manipulation") or {}).get("wick_atr"),
            "distribution_disp_atr": (features["po3"].get("distribution") or {}).get("disp_atr"),
            "killzone": features["po3"].get("killzone"),
        },
        "volatility": {"atr_ratio": features.get("atr_ratio")},
        "checklist": [
            {"id": "htf_aligned", "ok": bool(features.get("htf_bias_source") == "htf")},
            {"id": "htf_liquidity_swept", "ok": sweep.get("pool_class") == "htf"},
            {"id": "displacement_fvg", "ok": bool(features.get("disp_fvg"))},
            {"id": "in_ote", "ok": bool(features.get("in_ote"))},
            {"id": "rr_to_liquidity_ge_1_5", "ok": (_num(features.get("rr")) or 0) >= 1.5},
            {"id": "news_clear", "ok": not idea.get("suppressed")},
        ],
        "stats": {"similar": (prob and {"n": prob.get("group_n"), "win_2r": prob.get("p"),
                                        "ci95": prob.get("group_ci95"), "exp_r": prob.get("exp_r")}) or None,
                  "symbol_30d": None},
    }
    if include_context:
        from services.context.reader import validated_context
        raw_ctx = features.get("context")
        payload["input_contract"] = INPUT_CONTRACT_V3
        payload["context"] = validated_context(raw_ctx) if isinstance(raw_ctx, dict) else None
        if shared_context and shared_context.get("usable") is True and shared_context.get("payload"):
            payload["external_context"] = {**shared_context["payload"], "scores": shared_context["live_items"]}
    return payload


def input_hash(payload: dict[str, Any]) -> str:
    """Cache key: the same input never pays twice."""
    return hashlib.sha256(json.dumps(payload, ensure_ascii=False, sort_keys=True, default=str).encode("utf-8")).hexdigest()


class InvalidReview(Exception):
    """A model reply that broke the output contract; ``errors`` feeds the retry."""

    def __init__(self, errors: list[str]) -> None:
        super().__init__("; ".join(errors) or "invalid review")
        self.errors = errors


def _paths(payload: dict[str, Any]) -> set[str]:
    """Every dotted path a reason may cite (dict keys and list indices).

    R-1 FIX: for lists of dicts with an "id" key (e.g. checklist), also add
    ``prefix.<id_value>`` so models can cite ``checklist.htf_aligned`` instead
    of ``checklist[0].ok``.
    """
    out: set[str] = set()

    def walk(node: Any, prefix: str) -> None:
        if isinstance(node, dict):
            for key, value in node.items():
                path = f"{prefix}.{key}" if prefix else str(key)
                out.add(path)
                walk(value, path)
        elif isinstance(node, list):
            for index, value in enumerate(node):
                path = f"{prefix}[{index}]"
                out.add(path)
                walk(value, path)
                # R-1: if list items are dicts with "id", expose prefix.<id>
                if isinstance(value, dict) and "id" in value:
                    id_val = str(value["id"])
                    out.add(f"{prefix}.{id_val}")
                    out.add(f"{prefix}.{id_val}.ok")

    walk(payload, "")
    # Allow citing list fields without the index (levels.targets, liquidity.opposing).
    base = {re.sub(r"\[\d+\]", "", path) for path in out}
    return out | base


def _numbers(payload: dict[str, Any]) -> list[float]:
    out: list[float] = []

    def walk(node: Any) -> None:
        if isinstance(node, dict):
            for value in node.values():
                walk(value)
        elif isinstance(node, list):
            for value in node:
                walk(value)
        elif isinstance(node, bool):
            return
        elif isinstance(node, (int, float)):
            out.append(float(node))

    walk(payload)
    return out


def _validate_text_numbers(text: str, numbers: list[float], digits: int, errors: list[str], where: str) -> None:
    """Every price-like number in a text must exist in the payload (±1 tick).

    Integer-only tokens (``3`` razões, ``14:30``, years) are skipped: they are
    counts/times, not prices, and flagging them produced a wave of false
    ``invalid`` verdicts — each one a wasted retry call.
    """
    for token in _WORD.findall(text or ""):
        try:
            value = float(token.rstrip(".,%"))
        except ValueError:
            continue
        if not re.search(r"[.,]\d", token):
            continue  # integer-only token: a count or a time, not a price
        if not numbers:
            errors.append(f"{where}: o número {token} não existe no payload")
            continue
        tick = 10 ** -digits if digits else 1e-6
        tolerance = max(tick, abs(value) * 1e-4)
        if not any(abs(value - candidate) <= tolerance for candidate in numbers):
            errors.append(f"{where}: o número {token} não existe no payload")


def validate_review(reply: dict[str, Any], payload: dict[str, Any], *, digits: int = 5) -> dict[str, Any]:
    """Field-by-field validation of the model reply (plan §3.4)."""
    errors: list[str] = []
    verdict = str(reply.get("verdict") or "").strip().lower()
    if verdict not in VERDICTS:
        errors.append(f"verdict inválido: {verdict!r} (use {', '.join(VERDICTS)})")
    conviction = str(reply.get("conviction") or "").strip().lower()
    if conviction not in CONVICTIONS:
        errors.append(f"conviction inválida: {conviction!r} (use {', '.join(CONVICTIONS)})")

    paths = _paths(payload)
    numbers = _numbers(payload)
    reasons = []
    for item in (reply.get("reasons") or [])[:5]:
        if not isinstance(item, dict) or not str(item.get("text") or "").strip():
            continue
        fields = [str(f).strip() for f in item.get("fields") or [] if str(f).strip()]
        unknown = [f for f in fields if f not in paths]
        if unknown:
            errors.append(f"razão cita campos que não existem no payload: {', '.join(unknown)}")
            continue
        _validate_text_numbers(str(item.get("text")), numbers, digits, errors, "razão")
        reasons.append({"text": str(item["text"]).strip(), "fields": fields})
    if not 1 <= len(reasons) <= 3:
        errors.append(f"razões devem ser 1 a 3 (recebido {len(reasons)})")

    risks = []
    for item in (reply.get("risks") or [])[:5]:
        if not isinstance(item, dict) or not str(item.get("text") or "").strip():
            continue
        fields = [str(f).strip() for f in item.get("fields") or [] if str(f).strip()]
        unknown = [f for f in fields if f not in paths]
        if unknown:
            errors.append(f"risco cita campos que não existem no payload: {', '.join(unknown)}")
            continue
        _validate_text_numbers(str(item.get("text")), numbers, digits, errors, "risco")
        risks.append({"text": str(item["text"]).strip(), "fields": fields})
    if len(risks) > 3:
        errors.append(f"riscos devem ser no máximo 3 (recebido {len(risks)})")

    summary = str(reply.get("summary") or "").strip()
    if not summary:
        errors.append("summary vazio")
    elif len(summary.split()) > 60:
        errors.append(f"summary tem {len(summary.split())} palavras (máximo 60)")

    # Validate that numbers in wait_for / invalidation / target exist in the payload.
    for field in ("wait_for", "invalidation", "target"):
        text = str(reply.get(field) or "").strip()
        if text:
            _validate_text_numbers(text, numbers, digits, errors, field)

    if errors:
        raise InvalidReview(errors)
    return {
        "verdict": verdict, "conviction": conviction,
        "reasons": reasons[:3], "risks": risks[:3],
        "wait_for": str(reply.get("wait_for") or "").strip() or None,
        "invalidation": str(reply.get("invalidation") or "").strip() or None,
        "target": str(reply.get("target") or "").strip() or None,
        "missing": [str(m).strip() for m in (reply.get("missing") or []) if str(m).strip()][:5],
        "summary": summary,
    }
