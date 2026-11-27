"""AI chat client — the single AI transport of this project (OpenAI-compatible).

Ported from ``edgefinder-clone/providers/ai_commentary.py`` (same provider, same
edge quirks) with the additions Phase 3 needs:

* retries with increasing wait for 429/5xx/timeout/empty content;
* token and latency logging per call (never the key);
* a per-day call budget shared by every caller of this module;
* a circuit breaker: after ``threshold`` consecutive failures the client
  stops calling the provider for ``cooldown`` seconds.

(The module keeps its historical ``vyce_client`` name; the VyceAI race arms
were removed on 2026-11-25 and every active arm now runs on NVIDIA NIM.)

Credentials come from ``services.ai.settings`` (``.env.ai`` at the project root,
project-scoped names — never ``VYCEAI_API_KEY``). The key never appears in a
payload, a log line or an error message.
"""
from __future__ import annotations

import json
import logging
import re
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from typing import Any, Callable, Optional

from services.ai import settings

logger = logging.getLogger("ai_client")

USER_AGENT = "curl/8.5.0"          # the edge rejects Python's default UA (Cloudflare 1010)
RETRY_CODES = {429, 500, 502, 503, 504, 529}  # 529 = NVIDIA NIM overload (transient)
MAX_RETRIES = 2                    # per plan §7: 2 retries on empty/invalid/429/5xx
RETRY_WAIT = (2.0, 6.0)            # seconds before the first and second retry

# Circuit breaker state (module level: one budget/one breaker per process).
_STATE: dict[str, Any] = {}
_state_lock: Optional[Any] = None   # created lazily; tests may replace the module state


class AiError(Exception):
    """A provider failure with a stable code the API can return."""

    def __init__(self, code: str, detail: str = "") -> None:
        super().__init__(detail or code)
        self.code = code
        self.detail = detail


def _lock() -> Any:
    global _state_lock
    if _state_lock is None:
        import threading
        _state_lock = threading.Lock()
    return _state_lock


def _state() -> dict[str, Any]:
    """Fresh state per calendar day (UTC): counters reset at midnight."""
    today = datetime.now(tz=timezone.utc).strftime("%Y-%m-%d")
    with _lock():
        if _STATE.get("day") != today:
            _STATE.clear()
            _STATE["day"] = today
        return _STATE


def _breaker_key(base_url: str) -> str:
    """One breaker per provider (keyed by base_url), sharing the daily counters."""
    return f"breaker:{base_url.rstrip('/')}"


def reset_state() -> None:
    """Test hook: forget counters and breaker."""
    with _lock():
        _STATE.clear()


def calls_today() -> int:
    return int(_state().get("calls", 0))


def calls_today_for(model: Optional[str]) -> int:
    """Chamadas de hoje só deste braço/modelo (Fase 2: teto por braço)."""
    if not model:
        return 0
    by_model = _state().get("calls_by_model") or {}
    return int(by_model.get(str(model), 0))


def breaker_state(base_url: Optional[str] = None) -> dict[str, Any]:
    """Breaker of one provider (default: the primary)."""
    st = _state()
    key = _breaker_key(base_url or settings.base_url())
    br = st.get(key) or {}
    return {"failures": int(br.get("failures", 0)), "open_until": br.get("open_until"),
            "open": bool(br.get("open_until") and time.time() < br["open_until"])}


def _breaker_open(base_url: str) -> bool:
    return breaker_state(base_url)["open"]


def _record_success(base_url: str) -> None:
    st = _state()
    st[_breaker_key(base_url)] = {"failures": 0}


def _record_failure(base_url: str, threshold: int, cooldown: int) -> None:
    st = _state()
    key = _breaker_key(base_url)
    br = st.get(key) or {}
    failures = int(br.get("failures", 0)) + 1
    st[key] = {"failures": failures}
    if failures >= threshold:
        st[key]["open_until"] = time.time() + cooldown
        logger.warning("ai circuit breaker open for %ss after %s failures (%s)", cooldown, failures, base_url)


def _post(path: str, payload: dict[str, Any], *, timeout: float, api_key: str, base_url: str) -> dict[str, Any]:
    """One JSON POST. Kept as a seam so tests never touch the network."""
    request = urllib.request.Request(
        f"{base_url.rstrip('/')}{path}",
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
            "Accept": "application/json",
            "User-Agent": USER_AGENT,
        },
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            body = response.read()
    except urllib.error.HTTPError as exc:
        detail = exc.read()[:400].decode("utf-8", "_replace")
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
        raise AiError("bad_response", body[:400].decode("utf-8", "_replace")) from exc


def _extract_content(data: dict[str, Any]) -> str:
    try:
        message = data["choices"][0]["message"]
    except (KeyError, IndexError, TypeError) as exc:
        raise AiError("bad_response", "the response has no choices[0].message") from exc
    content = message.get("content")
    if isinstance(content, str) and content.strip():
        return content
    # Reasoning models on some OpenAI-compatible endpoints (e.g. NVIDIA NIM
    # stepfun-ai/*) deliver the constrained JSON answer in ``reasoning_content``
    # and leave ``content`` empty. The thinking text of a reasoning model never
    # starts with ``{``, so this only captures the actual answer.
    reasoning = message.get("reasoning_content")
    if isinstance(reasoning, str) and reasoning.lstrip().startswith("{"):
        return reasoning.lstrip()
    raise AiError("empty_content", "the model returned an empty message")


def chat(messages: list[dict[str, str]], *, max_tokens: int = 800, temperature: float = 0.1,
         timeout: Optional[float] = None, max_retries: int = MAX_RETRIES,
         daily_limit: int = 300, breaker_threshold: int = 5, breaker_cooldown: int = 900,
         model: Optional[str] = None, api_key: Optional[str] = None, base_url: Optional[str] = None,
         per_arm_limit: int = 0, on_retry: Optional[Callable[[int, str], None]] = None) -> dict[str, Any]:
    """One chat call with budget, breaker and retries. Returns content + usage.

    ``model``/``api_key``/``base_url`` override the primary provider — used by
    the model race when an arm lives on another endpoint. Raises ``AiError``
    with a stable code on failure.
    """
    # ``None`` means default provider. An explicit empty dedicated-provider
    # setting must not silently borrow primary credentials or endpoint.
    resolved_key = settings.api_key() if api_key is None else api_key
    resolved_base = settings.base_url() if base_url is None else base_url
    if not resolved_key:
        raise AiError("not_configured", f"{settings.KEY_NAME} is not configured")
    if _breaker_open(resolved_base):
        raise AiError("circuit_open", "the AI circuit breaker is open after repeated failures")
    if calls_today() >= daily_limit:
        raise AiError("daily_limit", f"the daily AI budget of {daily_limit} calls is spent")
    arm_model = str(model or settings.model())
    if per_arm_limit and calls_today_for(arm_model) >= int(per_arm_limit):
        raise AiError("arm_daily_limit", f"the daily budget of {int(per_arm_limit)} calls for arm {arm_model} is spent")

    payload = {
        "model": model or settings.model(),
        "messages": messages,
        "max_tokens": max_tokens,
        "temperature": temperature,
        "response_format": {"type": "json_object"},
    }
    timeout = timeout or 60.0
    last: Optional[AiError] = None
    for attempt in range(max_retries + 1):
        if attempt and on_retry:
            on_retry(attempt, last.code if last else "")
        started = time.monotonic()
        try:
            data = _post("/chat/completions", payload, timeout=timeout, api_key=resolved_key, base_url=resolved_base)
            content = _extract_content(data)
        except AiError as exc:
            last = exc
            retryable = exc.code in {"timeout", "upstream", "empty_content"} or any(
                exc.code.startswith("http_") and int(exc.code[5:]) in RETRY_CODES for _ in [0])
            if not retryable or attempt >= max_retries:
                _record_failure(resolved_base, breaker_threshold, breaker_cooldown)
                raise
            wait = RETRY_WAIT[min(attempt, len(RETRY_WAIT) - 1)]
            logger.info("ai call retry %s/%s after %s (%s)", attempt + 1, max_retries, exc.code, wait)
            time.sleep(wait)
            continue
        usage = data.get("usage") or {}
        latency_ms = int((time.monotonic() - started) * 1000)
        st = _state()
        st["calls"] = int(st.get("calls", 0)) + 1
        _by_model = dict(st.get("calls_by_model") or {})
        _by_model[arm_model] = int(_by_model.get(arm_model, 0)) + 1
        st["calls_by_model"] = _by_model
        st["tokens"] = int(st.get("tokens", 0)) + int(usage.get("total_tokens") or 0)
        st["last_latency_ms"] = latency_ms
        _record_success(resolved_base)
        logger.info("ai call ok latency_ms=%s tokens=%s daily=%s", latency_ms, usage.get("total_tokens"), calls_today())
        return {"content": content, "usage": usage, "latency_ms": latency_ms, "calls_today": calls_today()}
    raise last or AiError("unknown", "the AI call failed without a specific error")  # pragma: no cover
