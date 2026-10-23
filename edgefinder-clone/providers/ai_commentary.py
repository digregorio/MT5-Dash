"""AI commentary provider — DeepSeek V4.1 through Vyce AI.

The two ``others`` pages that need a model are the AI News Feed (asset headlines
with a confidence score) and the Geopolitical Risk Tracker (a risk read over the
captured headlines).  Both call an OpenAI-compatible chat endpoint; the
credentials and the model are configuration, never code:

* ``VYCEAI_BASE_URL`` (default ``https://vyceai.com/v1``)
* ``VYCEAI_API_KEY``  (empty disables the provider; the pages keep the capture)
* ``VYCEAI_MODEL``    (default ``deepseek-v4.1``)

Two details worth keeping:

* Vyce's edge rejects Python's default user agent (Cloudflare error 1010), so
  the request carries an explicit one.  A 403 is reported as ``http_403`` with
  that hint instead of looking like a bad key;
* the model is asked for JSON, but a model is not a parser.  The response is
  fenced/unfenced, parsed, and then **validated field by field**; an item that
  does not match the requested shape is dropped instead of being displayed.

Every call is memoized in ``data/store/ai_news/<kind>.json`` (the page shows the
timestamp and model of the stored run) and only a explicit refresh replaces it.
Nothing here is a measurement: the payload is labeled ``ai_generated`` and the
pages keep the captured, human-checked values beside it.
"""
from __future__ import annotations

import json
import re
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import config

ROOT = Path(__file__).resolve().parents[1]
STORE = ROOT / "data" / "store" / "ai_news"
UTC = timezone.utc

# A browser-ish/curl agent: the provider sits behind an edge that blocks the
# stdlib default (HTTP 403, body "error code: 1010").
USER_AGENT = "curl/8.5.0"
MAX_MARKET_ITEMS = 12


class AiError(Exception):
    """A provider failure with a stable code the API can return."""

    def __init__(self, code: str, detail: str = "") -> None:
        super().__init__(detail or code)
        self.code = code
        self.detail = detail


def enabled() -> bool:
    return bool(config.VYCEAI_API_KEY)


def provider_info() -> dict[str, Any]:
    """Public description of the provider — never includes the key."""
    return {
        "provider": "vyceai",
        "model": config.VYCEAI_MODEL,
        "base_url": config.VYCEAI_BASE_URL,
        "enabled": enabled(),
        "status": "live" if enabled() else "disabled",
        "reason": None if enabled() else "VYCEAI_API_KEY is not configured",
    }


def _post(path: str, payload: dict[str, Any], *, timeout: float = 120) -> dict[str, Any]:
    """One JSON POST.  Kept as a seam so tests never touch the network."""
    request = urllib.request.Request(
        f"{config.VYCEAI_BASE_URL.rstrip('/')}{path}",
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Authorization": f"Bearer {config.VYCEAI_API_KEY}",
            "Content-Type": "application/json",
            "Accept": "application/json",
            "User-Agent": USER_AGENT,
        },
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            body = response.read()
    except urllib.error.HTTPError as exc:
        detail = exc.read()[:400].decode("utf-8", "replace")
        if exc.code == 403 and "1010" in detail:
            raise AiError("http_403", "the provider edge rejected the request (Cloudflare 1010): explicit User-Agent required") from exc
        raise AiError(f"http_{exc.code}", detail) from exc
    except TimeoutError as exc:
        raise AiError("timeout", f"no response after {timeout:.0f}s") from exc
    except urllib.error.URLError as exc:
        raise AiError("upstream", str(exc.reason)) from exc
    try:
        return json.loads(body)
    except ValueError as exc:
        raise AiError("bad_response", body[:400].decode("utf-8", "replace")) from exc


def _chat(messages: list[dict[str, str]], *, max_tokens: int = 1400,
          temperature: float = 0.2) -> str:
    if not enabled():
        raise AiError("not_configured", "VYCEAI_API_KEY is not configured")
    payload = {
        "model": config.VYCEAI_MODEL,
        "messages": messages,
        "max_tokens": max_tokens,
        "temperature": temperature,
        "response_format": {"type": "json_object"},
    }
    data = _post("/chat/completions", payload)
    try:
        return data["choices"][0]["message"]["content"]
    except (KeyError, IndexError, TypeError) as exc:
        raise AiError("bad_response", "the response has no choices[0].message.content") from exc


def _json_block(text: str) -> dict[str, Any]:
    """The first JSON object in a model reply (fences and prose tolerated)."""
    stripped = text.strip()
    fence = re.search(r"```(?:json)?\s*(.*?)```", stripped, re.S)
    if fence:
        stripped = fence.group(1).strip()
    start, end = stripped.find("{"), stripped.rfind("}")
    if start < 0 or end <= start:
        raise AiError("bad_json", "the reply contains no JSON object")
    try:
        parsed = json.loads(stripped[start:end + 1])
    except ValueError as exc:
        raise AiError("bad_json", str(exc)) from exc
    if not isinstance(parsed, dict):
        raise AiError("bad_json", "the reply is not a JSON object")
    return parsed


def _score(value: Any, low: int, high: int) -> int | None:
    try:
        number = int(round(float(value)))
    except (TypeError, ValueError):
        return None
    return number if low <= number <= high else None


def _item_prompt(instruments: list[dict[str, Any]], context: list[dict[str, Any]]) -> list[dict[str, str]]:
    listing = "\n".join(
        f"- {item['asset']} ({item.get('symbol') or 'no store series'}): "
        f"{item.get('change_pct'):+.2f}% today, last {item.get('price')}"
        for item in instruments
    )
    headlines = "\n".join(f"- {item['headline']}" for item in context[:6]) or "- none"
    return [
        {
            "role": "system",
            "content": (
                "You write the asset-headline table of a daily market briefing. "
                "Reply with a single JSON object and nothing else. Be factual and "
                "conditional; never promise returns, never give targets, stops or "
                "position sizes. Each headline is one or two sentences (20-45 words) "
                "explaining the session move of that instrument."
            ),
        },
        {
            "role": "user",
            "content": (
                "Today's instrument moves:\n"
                f"{listing}\n\nContext headlines:\n{headlines}\n\n"
                "Return exactly this shape: "
                '{"summary":"two sentences on the session",'
                '"items":[{"asset":"<one of the listed instruments>",'
                '"headline":"<20-45 words>","score":<integer 1-15>}]} '
                f"with one item per instrument ({len(instruments)} items)."
            ),
        },
    ]


def _validated_items(reply: str, allowed: set[str]) -> tuple[str, list[dict[str, Any]]]:
    """Parse one reply and keep only the items that match the requested shape."""
    parsed = _json_block(reply)
    items = []
    for item in parsed.get("items") or []:
        if not isinstance(item, dict):
            continue
        asset = str(item.get("asset", "")).strip().upper()
        headline = str(item.get("headline", "")).strip()
        score = _score(item.get("score"), 1, 15)
        if asset not in allowed or not (20 <= len(headline.split()) <= 60) or score is None:
            continue
        if any(existing["asset"] == asset for existing in items):
            continue
        items.append({"asset": asset, "headline": headline, "score": score})
    return str(parsed.get("summary", "")).strip(), items


def compose_market(movers: list[dict[str, Any]], context: list[dict[str, Any]]) -> dict[str, Any]:
    """Generate one headline + confidence per instrument from the live moves.

    A 12-row JSON answer is not always complete: the model sometimes returns the
    first few instruments and stops.  One second call covers only the
    instruments still missing; the table is ordered by the input list either way.
    """
    instruments = movers[:MAX_MARKET_ITEMS]
    if not instruments:
        raise AiError("no_input", "no live instrument move to comment on")
    summary, items = _validated_items(_chat(_item_prompt(instruments, context)),
                                      {item["asset"] for item in instruments})
    missing = [item for item in instruments if item["asset"] not in {row["asset"] for row in items}]
    if missing:
        try:
            _, extra = _validated_items(_chat(_item_prompt(missing, context)),
                                        {item["asset"] for item in missing})
        except AiError:
            # The first reply is usable; a failed retry must not throw it away.
            extra = []
        items.extend(extra)
    order = {item["asset"]: index for index, item in enumerate(instruments)}
    items.sort(key=lambda row: order[row["asset"]])
    if not items:
        raise AiError("bad_json", "no item survived validation")
    return {
        "summary": summary,
        "items": items,
        "requested": len(instruments),
    }


def assess_geopolitical(context: list[dict[str, Any]]) -> dict[str, Any]:
    """A risk read over the captured headlines; the score is the model's own."""
    if not context:
        raise AiError("no_input", "no headline to assess")
    headlines = "\n".join(f"- {item['headline']}: {item.get('body', '')}" for item in context[:8])
    reply = _chat([
        {
            "role": "system",
            "content": (
                "You are a geopolitical-risk analyst. Reply with a single JSON "
                "object and nothing else. Score current market-relevant "
                "geopolitical risk from 0 (calm) to 100 (acute). Be conservative: "
                "the score is a reading of the supplied headlines, not a forecast."
            ),
        },
        {
            "role": "user",
            "content": (
                f"Headlines:\n{headlines}\n\n"
                'Return exactly {"score":<0-100>,"rationale":"<2-3 sentences>",'
                '"factors":["<one factor>","<one factor>","<one factor>"]}'
            ),
        },
    ], max_tokens=600)
    parsed = _json_block(reply)
    score = _score(parsed.get("score"), 0, 100)
    if score is None:
        raise AiError("bad_json", "score is not an integer in 0..100")
    factors = [str(item).strip() for item in (parsed.get("factors") or []) if str(item).strip()]
    return {
        "score": score,
        "band": "high" if score >= 70 else "low" if score <= 30 else "elevated",
        "rationale": str(parsed.get("rationale", "")).strip(),
        "factors": factors[:5],
    }


# --- memoized runs -------------------------------------------------------------


def _path(kind: str) -> Path:
    return STORE / f"{kind}.json"


def read_run(kind: str) -> dict[str, Any] | None:
    path = _path(kind)
    if not path.exists():
        return None
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return payload if isinstance(payload, dict) and payload.get("status") == "ai_generated" else None


def write_run(kind: str, payload: dict[str, Any]) -> dict[str, Any]:
    STORE.mkdir(parents=True, exist_ok=True)
    record = {
        **payload,
        "status": "ai_generated",
        "generated_at": datetime.now(tz=UTC).isoformat(),
        "provider": "vyceai",
        "model": config.VYCEAI_MODEL,
    }
    path = _path(kind)
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(record, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    temporary.replace(path)
    return record


def generate_market(movers: list[dict[str, Any]], context: list[dict[str, Any]], *,
                    refresh: bool = False) -> dict[str, Any]:
    if not refresh:
        cached = read_run("market")
        if cached is not None:
            return cached
    result = compose_market(movers, context)
    return write_run("market", result)


def generate_risk(context: list[dict[str, Any]], *, refresh: bool = False) -> dict[str, Any]:
    if not refresh:
        cached = read_run("geopolitical")
        if cached is not None:
            return cached
    result = assess_geopolitical(context)
    return write_run("geopolitical", result)
