"""ICT AI reviewer — a separate process that asks DeepSeek V4.1 to review ideas (plan Phase 3).

Like the alert worker, this is a distinct process started by ``run_dashboard.bat``.
It never touches MT5 and never executes anything: it reads candidate ideas from
SQLite, builds the ``ict-review-input-v2`` payload, calls the model through
``services.ai.vyce_client`` (one shared project credential), validates the reply
field by field and stores it in ``ict_ai_reviews``.

Guarantees:

* the alert pipeline never waits for the AI — a review is written when it is
  written; the API/UI shows it when it exists;
* cache by ``input_hash``: the same input never pays twice;
* daily budget ``ICT_AI_MAX_REVIEWS_PER_DAY`` (default 300) and an hourly cap
  ``ICT_AI_MAX_PER_HOUR``; on-demand reviews share the same budget;
* circuit breaker after repeated failures; the worker keeps running;
* shadow mode: reviews never filter or reorder anything until
  ``ICT_AI_GATE=true`` is authorized by the shadow comparison (§3.5).

Run with ``py -m services.ict.ai_reviewer``.
"""
from __future__ import annotations

import argparse
import copy
import json
import logging
import os
import signal
import threading
import time
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Optional
from types import SimpleNamespace
from uuid import uuid4

import config
from services.ai import settings, vyce_client
from services.ict import calibration, review_payload
from services.ict.prompts import review_v2, review_v3
from services.storage.sqlite_store import SQLiteStore, get_store

logger = logging.getLogger("ict_ai_reviewer")
UTC = timezone.utc

STATES = ("idle", "running", "disabled", "not_configured", "error")


def _json_block(text: str) -> dict[str, Any]:
    """The first JSON object in a model reply (fences and prose tolerated)."""
    import re
    stripped = (text or "").strip()
    fence = re.search(r"```(?:json)?\s*(.*?)```", stripped, re.S)
    if fence:
        stripped = fence.group(1).strip()
    start, end = stripped.find("{"), stripped.rfind("}")
    if start < 0 or end <= start:
        raise vyce_client.AiError("bad_json", "a resposta não contém um objeto json")
    try:
        parsed = json.loads(stripped[start:end + 1])
    except ValueError as exc:
        raise vyce_client.AiError("bad_json", str(exc)) from exc
    if not isinstance(parsed, dict):
        raise vyce_client.AiError("bad_json", "a resposta não é um objeto json")
    return parsed


def _repair_glm_json(text: str) -> dict[str, Any]:
    """Repair only mechanical GLM JSON slips; semantic validation still follows.

    This intentionally does not invent omitted fields or values. It accepts the
    known serializer artifacts (smart quotes, BOM and trailing commas) then
    hands the resulting object to the existing strict contract validator.
    """
    try:
        return _json_block(text)
    except vyce_client.AiError as first:
        import re
        repaired = (text or "").lstrip("\ufeff").replace("“", '"').replace("”", '"').replace("’", "'")
        repaired = re.sub(r",\s*([}\]])", r"\1", repaired)
        try:
            return _json_block(repaired)
        except vyce_client.AiError:
            raise first


class AiReviewer:
    """Candidate selection, review, validation, storage and status."""

    def __init__(self, store: Optional[SQLiteStore] = None, *, client: Optional[Any] = None):
        self.store = store or get_store()
        self.client = client or vyce_client
        self.state = "idle"
        self.errors: list[str] = []
        self.cycles = 0
        self.stats = {"reviews": 0, "cached": 0, "invalid": 0, "failed": 0, "skipped": 0, "fallback": 0}
        self._stop = threading.Event()
        self._condition = threading.Condition(threading.RLock())
        self._executor = ThreadPoolExecutor(max_workers=config.ICT_AI_MAX_IN_FLIGHT, thread_name_prefix="ai-review")
        self._queues = {}
        self._active = {}
        self._identities = set()
        self._last_completed = {}
        self._written = 0
        self._closing = False

    def _inc(self, key: str, count: int = 1) -> None:
        with self._condition:
            self.stats[key] += count

    # ------------------------------------------------------------- status
    def status(self) -> dict[str, Any]:
        with self._condition:
            scheduling = {
                "in_flight": {m: int(m in self._active) for m in self.models()},
                "queued": {m: len(self._queues.get(m, ())) for m in self.models()},
                "last_completed_at": dict(self._last_completed),
            }
        day = datetime.now().strftime("%Y-%m-%d")
        counts = self.store.ai_review_counts(day_prefix=day)
        key = settings.api_key()
        return {
            "state": self.state,
            **scheduling,
            "enabled": bool(config.ICT_AI_ENABLED),
            "configured": bool(key),
            "provider": settings.provider_info(),
            "prompt_version": self.prompt_version(),
            "prompt_ab": {"enabled": False, "paused_for_model_race": self.research, "variants": [self.prompt_version()]},
            "models": self.models(),
            "gate": bool(config.ICT_AI_GATE),
            "budget": {"daily_limit": config.ICT_AI_MAX_REVIEWS_PER_DAY,
                        **self.store.ai_budget_snapshot(now_epoch=time.time()),
                       "per_arm_limit": int(getattr(config, 'ICT_AI_MAX_PER_ARM_PER_DAY', 0) or 0),
                       "reviews_today": counts.get("valid", 0) + counts.get("invalid", 0),
                       "max_per_hour": config.ICT_AI_MAX_PER_HOUR},
            "breaker": {m: {**self.client.breaker_state(settings.provider_for(m)[1], model=m, store=self.store),
                            "fallback_ready": self._fallback_ready(m)}
                        for m in self.models()},
            "stats": dict(self.stats),
            "cycles": self.cycles,
            "errors": self.errors[-5:],
            "updated_at": datetime.now().isoformat(timespec="seconds"),
        }

    def publish_status(self, state: Optional[str] = None, error: Optional[str] = None) -> None:
        if state:
            self.state = state
        if error and (not self.errors or self.errors[-1] != error):
            self.errors.append(error)
            self.errors = self.errors[-10:]
        try:
            payload = self.status()
            payload["pid"] = os.getpid()
            self.store.set_value("ict_ai_reviewer_status", payload)
        except Exception:  # noqa: BLE001 - status must never break the loop
            logger.debug("status publish failed", exc_info=True)

    # ------------------------------------------------------------- budget
    def _hour_slot(self) -> bool:
        """True when the hourly cap still has room."""
        from services.ai import runtime
        try:
            limit = config.ICT_AI_MAX_PER_HOUR
            return not limit or runtime.budget_snapshot(store=self.store)['calls_last_hour'] < limit
        except vyce_client.AiError:
            return False

    # ---------------------------------------------------------- transport
    def _fallback_ready(self, arm: str) -> bool:
        """True when the mapped fallback provider can serve this arm now."""
        fallback = settings.fallback_model_for(arm)
        if not fallback:
            return False
        key, base = settings.provider_for(fallback)
        return bool(key) and not self.client.breaker_state(base, model=fallback, store=self.store)["open"]

    def _arm_unavailable(self, arm: str) -> bool:
        """An arm is unavailable only when its provider AND its fallback are down."""
        arm_key, arm_base = settings.provider_for(arm)
        if arm_key and not self.client.breaker_state(arm_base, model=arm, store=self.store)["open"]:
            return False
        return not self._fallback_ready(arm)

    def _call_policy(self, arm: str) -> tuple[float, int]:
        """Bound slow arms independently so they do not distort faster arms."""
        if arm.startswith(("glm-", "minimaxai/")):
            return config.ICT_AI_MEDIUM_TIMEOUT, 1
        return config.ICT_AI_TIMEOUT, vyce_client.MAX_RETRIES

    def _chat_with_fallback(self, messages, arm, arm_key, arm_base, force_fallback=False):
        """One chat call for an arm with mapped-provider takeover.

        The arm's primary provider goes first; on a transport-level failure
        (breaker, network, HTTP, credential) and with a configured fallback,
        NVIDIA NIM serves the same model under its equivalent name — the arm
        identity is preserved, only the transport changes. ``force_fallback``
        skips the primary (schema-retry after a fallback-served reply).
        Returns ``(call, via)`` where ``via`` is ``"primary"`` or
        ``"fallback"``.
        """

        def _chat(model, key, base):
            timeout, retries = self._call_policy(arm)
            return self.client.chat(messages, max_tokens=config.ICT_AI_MAX_TOKENS, temperature=0.1,
                                    model=model, api_key=key or None, base_url=base or None,
                                    timeout=timeout, max_retries=retries,
                                     daily_limit=config.ICT_AI_MAX_REVIEWS_PER_DAY,
                                     hourly_limit=config.ICT_AI_MAX_PER_HOUR, arm=arm, source="reviewer", store=self.store,
                                    per_arm_limit=int(getattr(config, 'ICT_AI_MAX_PER_ARM_PER_DAY', 0) or 0),
                                    breaker_threshold=config.ICT_AI_CIRCUIT_THRESHOLD,
                                    breaker_cooldown=config.ICT_AI_CIRCUIT_COOLDOWN)

        if not force_fallback or not self._fallback_ready(arm):
            try:
                return _chat(arm, arm_key, arm_base), "primary"
            except vyce_client.AiError as exc:
                # daily_limit is a client-side budget shared by every provider —
                # a second call would hit the same wall.
                if exc.code in {"daily_limit", "hourly_limit", "arm_daily_limit", "budget_unavailable"} or not self._fallback_ready(arm):
                    raise
                logger.warning("arm %s: primary provider failed (%s) — mapped fallback takes over",
                               arm, exc.code)
        fb_model = settings.fallback_model_for(arm)
        fb_key, fb_base = settings.provider_for(fb_model)
        call = _chat(fb_model, fb_key, fb_base)
        self._inc("fallback")
        return call, "fallback"

    # --------------------------------------------------------- candidates
    @staticmethod
    def cache_decision(cached: Optional[dict[str, Any]], prompt_version: str) -> Optional[dict[str, Any]]:
        """Single source of truth for cache hits (P1-04): used by candidates() AND review_idea().

        Returns the cached row if it must be treated as a hit (valid + same
        prompt, or non-valid + same prompt + within TTL); else None.
        """
        if not cached:
            return None
        same_prompt = cached.get("prompt_version") == prompt_version
        if not same_prompt:
            return None
        status = str(cached.get("status") or "")
        if status == "valid":
            return cached
        is_transient = (status in config.ICT_AI_TRANSIENT_ERRORS or status.startswith("error:http_5"))
        ttl = (config.ICT_AI_TRANSIENT_CACHE_TTL_HOURS if is_transient else config.ICT_AI_INVALID_CACHE_TTL_HOURS)
        created = cached.get("created_at")
        try:
            when = datetime.fromisoformat(str(created))
            # Match aware timestamps' timezone; preserve local-time semantics
            # for legacy naive rows instead of treating TypeError as freshness.
            age_h = (datetime.now(when.tzinfo) - when).total_seconds() / 3600.0
            fresh = age_h < float(ttl)
        except (ValueError, TypeError):
            fresh = True
        return cached if fresh else None

    def candidates(self, limit: int = 10, *, models=None) -> list[dict[str, Any]]:
        """Active ideas worth reviewing: deduped, news-clear, tier >= watch or probability.

        Replay ideas are excluded — the reviewer judges live decisions only.
        P1-04: cache uses cache_decision with the ACTIVE prompt version per arm.
        """
        ideas = self.store.list_ideas(source="live", states=config.ICT_AI_CANDIDATE_STATES, limit=200)
        # Select work that can actually run BEFORE applying the idea limit.
        # A missing review from a down provider is still owed, but must not pin
        # already-reviewed ideas ahead of fresh work for the healthy arms.
        executable = [arm for arm in (self.models() if models is None else models) if not self._arm_unavailable(arm)]
        if not executable:
            self._inc("skipped", len(self.models() if models is None else models))
            return []
        out = []
        for idea in ideas:
            if idea.get("suppressed"):
                continue
            tier = idea.get("tier") or calibration.tier_of(idea.get("score"))
            prob = (idea.get("probability") or {}).get("p") if isinstance(idea.get("probability"), dict) else None
            if tier in ("filtered", "low") and not (prob and prob >= 0.5):
                continue
            # Model race: an idea is only skipped when every arm has reviewed it —
            # the missing arms still owe their independent verdict. Use exactly
            # the same prompt/context/hash as review_idea(), including v3 context.
            hits = []
            for arm in executable:
                prompt, _, digest = self._review_input(idea, arm)
                cached = self.store.ai_review_by_input_hash(digest, arm)
                hits.append(self._cohort_cache(cached, prompt.VERSION, idea.get("state")) is not None)
            if all(hits):
                continue
            out.append(idea)
            if len(out) >= limit:
                break
        return out

    # ------------------------------------------------------------ review
    def models(self) -> list[str]:
        """Model arms of the race (plan Fase 5): same key, same payloads, independent verdicts."""
        return [m for m in config.ICT_AI_MODELS if not settings.is_removed_model(m)] or [settings.model()]

    @property
    def research(self) -> bool:
        """True when more than one model reviews the same payloads (prompt A/B paused)."""
        return len(self.models()) > 1

    def prompt_version(self) -> str:
        """VERSION of the prompt the reviewer would use right now."""
        return self.prompt_for({}).VERSION

    def prompt_for(self, idea: dict[str, Any], *, model: Optional[str] = None) -> Any:
        """Prompt selection by config: v2 (default, live race) or v3 (context-aware).

        v1/v1b remain history-only. The drex-* arms never come through here —
        review_idea routes them to drex_adapter.review_idea (own battery).
        """
        version = str(getattr(config, "ICT_REVIEW_PROMPT_VERSION", "v2") or "v2").lower()
        return review_v3 if version == "v3" else review_v2

    def _review_input(self, idea: dict[str, Any], arm: str) -> tuple[Any, dict[str, Any], str]:
        """Canonical review identity shared by scheduling and execution."""
        if arm.startswith("drex-"):
            from services.ai.drex_adapter import review_version
            payload = review_payload.build_payload(idea, probability=idea.get("probability"))
            return SimpleNamespace(VERSION=review_version()), payload, review_payload.input_hash(payload)
        prompt = self.prompt_for(idea, model=arm)
        shared = None
        if prompt is review_v3 and not arm.startswith("drex-"):
            from services.context.shared_contract import context_status
            shared = context_status(config.SHARED_CONTRACTS_DIR, config.SHARED_CONTEXT_MAX_AGE_SECONDS)
        payload = review_payload.build_payload(idea, probability=idea.get("probability"),
                                               include_context=(prompt is review_v3), shared_context=shared)
        return prompt, payload, review_payload.input_hash(payload)

    def _cohort_cache(self, cached, version, stage):
        if cached and cached.get("status") == "valid" and (cached.get("cohort_id", "legacy") != config.ICT_AI_COHORT_ID
                       or cached.get("review_stage", "legacy") != (stage or "legacy")):
            return None
        return self.cache_decision(cached, version)

    def prepare_review(self, idea: dict[str, Any], arm: str) -> dict:
        """Freeze the identity, payload and stage before a job enters its lane."""
        frozen = copy.deepcopy(idea)
        shared = None
        if config.ICT_AI_PAIRED_PROMPTS and arm == "minimaxai/minimax-m3.1-flash":
            from services.context.shared_contract import context_status
            shared = context_status(config.SHARED_CONTRACTS_DIR, config.SHARED_CONTEXT_MAX_AGE_SECONDS)
            prompt = self.prompt_for(frozen, model=arm)
            payload = review_payload.build_payload(frozen, probability=frozen.get("probability"),
                                                    include_context=prompt is review_v3, shared_context=shared)
            digest = review_payload.input_hash(payload)
        else:
            prompt, payload, digest = self._review_input(frozen, arm)
        return {"idea": frozen, "prompt": prompt, "payload": payload, "digest": digest,
                "shared_context": shared, "prepared_epoch": time.time(),
                "metadata": {"cohort_id": config.ICT_AI_COHORT_ID,
                             "review_stage": frozen.get("state") or "legacy",
                             "snapshot_hash": digest, "comparison_eligible": False}}

    def review_pair(self, idea: dict[str, Any], *, model: str, source: str = "worker", _prepared=None) -> dict:
        """Opt-in prospective MiniMax comparison; never promote historical rows."""
        rejected = {"eligible": False, "status": "pair_unavailable"}
        if not config.ICT_AI_PAIRED_PROMPTS or model != "minimaxai/minimax-m3.1-flash":
            return rejected
        from services.context.shared_contract import context_status
        shared = (_prepared.get("shared_context") if _prepared else None)
        if shared is None:
            shared = context_status(config.SHARED_CONTRACTS_DIR, config.SHARED_CONTEXT_MAX_AGE_SECONDS)
        age = (shared.get("age_seconds") or 0) + (time.time() - _prepared["prepared_epoch"] if _prepared else 0)
        current = self.store.get_idea(idea.get("idea_id"))
        if (not shared["usable"] or age > config.SHARED_CONTEXT_MAX_AGE_SECONDS
                or not current or current.get("state") not in ("armada", "na_zona")
                or current.get("outcome") or current.get("resolved_at")):
            return rejected
        frozen = copy.deepcopy(_prepared["idea"] if _prepared else current)
        if frozen.get("state") != current.get("state"):
            return rejected
        comparison_id = uuid4().hex
        snapshot_hash = review_payload.input_hash({"idea": frozen, "external": shared["payload"]})
        results = []
        for prompt in (review_v2, review_v3):
            payload = review_payload.build_payload(frozen, probability=frozen.get("probability"),
                                                    include_context=prompt is review_v3, shared_context=shared)
            prepared = {"idea": frozen, "prompt": prompt, "payload": payload,
                        "digest": review_payload.input_hash(payload),
                        "metadata": {"cohort_id": config.ICT_AI_COHORT_ID, "review_stage": frozen["state"],
                                     "snapshot_hash": snapshot_hash, "comparison_id": comparison_id,
                                     "comparison_eligible": False}}
            results.append(self.review_idea(frozen, source=source, model=model, _prepared=prepared))
        eligible = (all(r.get("status") == "valid" and r.get("review_id") for r in results)
                    and self.store.confirm_ai_comparison(comparison_id, idea_id=frozen["idea_id"],
                                                         review_stage=frozen["state"]))
        return {"eligible": bool(eligible), "status": "valid" if eligible else "pair_ineligible",
                "comparison_id": comparison_id, "reviews": results}

    def review_idea(self, idea: dict[str, Any], *, source: str = "worker", model: Optional[str] = None,
                    _prepared=None) -> dict[str, Any]:
        """One idea × one model arm -> one stored review (cache first per arm)."""
        idea_id = idea.get("idea_id") or "unknown"
        arm = model or self.models()[0]
        if settings.is_removed_model(arm):
            return {"idea_id": idea_id, "status": "removed_model", "error": "selected model has been removed"}
        prepared = _prepared or self.prepare_review(idea, arm)
        idea = prepared["idea"]
        prompt, payload, digest = (prepared[k] for k in ("prompt", "payload", "digest"))
        metadata = dict(prepared["metadata"])
        cached = self.store.ai_review_by_input_hash(digest, arm)
        # P1-04: single cache_decision helper shared with candidates().
        hit = None if metadata.get("comparison_id") else self._cohort_cache(cached, prompt.VERSION, metadata["review_stage"])
        if hit is not None:
            self._inc("cached")
            return {**hit, "cached": True}

        arm_key, arm_base = settings.provider_for(arm)
        if not arm_key and not self._fallback_ready(arm):
            return {"idea_id": idea_id, "status": "not_configured",
                    "error": "the selected model provider is not configured"}
        if not self._hour_slot():
            return {"idea_id": idea_id, "status": "rate_limited", "error": "limite por hora ou orçamento indisponível"}
        # A queued snapshot freezes inputs, not permission to dispatch after its
        # persisted outcome. Missing/ad-hoc ideas remain reviewable but cannot
        # supply financial evidence; never infer dispatch provenance from stage.
        current = self.store.get_idea(idea_id)
        active = metadata["review_stage"] in ("armada", "na_zona")
        verified = bool(current and active and current.get("state") == metadata["review_stage"]
                        and not current.get("outcome") and not current.get("resolved_at"))
        if current and active and not verified:
            return {"idea_id": idea_id, "status": "stale_idea", "error": "idea changed or resolved before dispatch"}
        metadata["dispatch_started_at_epoch"] = time.time() if verified else None
        # ── Drex decision-model path ──────────────────────────────────────────
        if arm.startswith("drex-"):
            from services.ai.drex_adapter import review_idea as _drex_review
            from services.ai import runtime
            with runtime.using_store(self.store):
                result = _drex_review(idea, idea_id=idea_id)
            status = result.get("status", "invalid")
            policy = result.get("policy") if isinstance(result.get("policy"), dict) else {}
            reasons = list(result.get("reasons") or [])
            summary = result.get("summary")
            if status == "valid":
                # The machine summary is the policy action; the policy's own
                # reasons explain it (factors stay in drex_decisions.answers).
                summary = f"policy {policy.get('action') or 'STAND_DOWN'}"
                reasons = [*reasons, *(str(r) for r in policy.get("reasons") or [])]
            elif result.get("reason"):
                # A failure must persist with its actual error value, not a
                # blank row — the reason doubles as the error field.
                reasons = [*reasons, str(result["reason"])]
            row = {
                **metadata,
                "idea_id": idea_id,
                "input_hash": digest,
                "status": status,
                "verdict": result.get("verdict", "aguardar"),
                "conviction": result.get("conviction", "baixa"),
                # Drex answers calibrated probabilities, not free text: the
                # machine summary is the only reason line.
                "reasons": reasons,
                "summary": summary,
                "error": result.get("reason") if status != "valid" else None,
                "source": source,
                "prompt_version": prompt.VERSION,
                "model": arm,
                "via_fallback": False,
                "tokens": result.get("tokens"),
                "latency_ms": result.get("latency_ms"),
            }
            if status == "valid":
                self._inc("reviews")
            elif str(status).startswith("error:"):
                self._inc("failed")
            else:
                self._inc("invalid")
            try:
                row["review_id"] = self.store.insert_ai_review(row)
            except Exception:  # noqa: BLE001 - persistence must not break the review
                logger.warning("drex review %s: failed to insert_ai_review", idea_id, exc_info=True)
            return {**row, "review_id": row.get("review_id")}
        # ── end Drex path ──────────────────────────────────────────────────────

        messages = prompt.messages_for(payload)
        started = time.monotonic()
        via = "primary"
        try:
            call, via = self._chat_with_fallback(messages, arm, arm_key, arm_base, force_fallback=not arm_key)
            reply = _repair_glm_json(call["content"]) if arm.startswith("glm-") else _json_block(call["content"])
            try:
                validated = review_payload.validate_review(reply, payload, digits=int(idea.get("digits") or 5))
            except review_payload.InvalidReview as exc:
                # One retry with the errors described (plan §3.4); a reply the
                # fallback served keeps using the fallback transport.
                retry, _ = self._chat_with_fallback(prompt.retry_message(payload, exc.errors), arm, arm_key, arm_base,
                                                    force_fallback=(via == "fallback"))
                reply = _repair_glm_json(retry["content"]) if arm.startswith("glm-") else _json_block(retry["content"])
                validated = review_payload.validate_review(reply, payload, digits=int(idea.get("digits") or 5))
        except vyce_client.AiError as exc:
            self._inc("failed")
            row = {**metadata, "idea_id": idea_id, "input_hash": digest, "status": f"error:{exc.code}",
                   "error": exc.detail or exc.code, "source": source,
                   "prompt_version": prompt.VERSION, "model": arm, "via_fallback": via == "fallback"}
            self.store.insert_ai_review(row)
            self.publish_status(error=f"{idea_id}: {exc.code}")
            return {**row, "review_id": row.get("review_id")}
        except review_payload.InvalidReview as exc:
            self._inc("invalid")
            row = {**metadata, "idea_id": idea_id, "input_hash": digest, "status": "invalid",
                   "error": "; ".join(exc.errors)[:400], "source": source,
                   "prompt_version": prompt.VERSION, "model": arm, "via_fallback": via == "fallback"}
            self.store.insert_ai_review(row)
            return {**row}
        except Exception as exc:  # noqa: BLE001 - one idea never stops the loop
            self._inc("failed")
            # Persist the failure too: an invisible error would be retried and
            # lost forever, with no trace in the arm's health.
            row = {**metadata, "idea_id": idea_id, "input_hash": digest, "status": "error:internal",
                   "error": str(exc)[:400], "source": source,
                   "prompt_version": prompt.VERSION, "model": arm, "via_fallback": False}
            try:
                self.store.insert_ai_review(row)
            except Exception:  # noqa: BLE001
                pass
            self.publish_status(error=f"{idea_id}: internal")
            return {**row, "review_id": row.get("review_id")}

        row = {
            **metadata,
            "idea_id": idea_id, "input_hash": digest, "prompt_version": prompt.VERSION,
            "model": arm, "verdict": validated["verdict"], "conviction": validated["conviction"],
            "reasons": validated["reasons"], "risks": validated["risks"],
            "wait_for": validated["wait_for"], "invalidation": validated["invalidation"],
            "target": validated["target"], "missing": validated["missing"], "summary": validated["summary"],
            "status": "valid", "error": None, "source": source,
            "tokens": int((call.get("usage") or {}).get("total_tokens") or 0),
            "latency_ms": int((time.monotonic() - started) * 1000),
            "via_fallback": via == "fallback",
        }
        review_id = self.store.insert_ai_review(row)
        self._inc("reviews")
        return {**row, "review_id": review_id}

    # --------------------------------------------------------------- loop
    def _pump_locked(self) -> None:
        """Submit no more than one job per arm, two jobs overall; caller holds lock."""
        for arm, queue in self._queues.items():
            if len(self._active) >= config.ICT_AI_MAX_IN_FLIGHT:
                break
            if arm in self._active or not queue:
                continue
            identity, prepared = queue.popleft()
            review = self.review_pair if config.ICT_AI_PAIRED_PROMPTS and arm == "minimaxai/minimax-m3.1-flash" else self.review_idea
            future = self._executor.submit(review, prepared["idea"], model=arm, _prepared=prepared)
            self._active[arm] = future
            future.add_done_callback(lambda done, a=arm, key=identity: self._completed(a, key, done))

    def _completed(self, arm, identity, future) -> None:
        with self._condition:
            try:
                result = future.result()
                if result.get("status") == "valid" and not result.get("cached"):
                    self._written += 1
            except Exception:
                self._inc("failed")
                logger.warning("review lane %s failed", arm, exc_info=True)
            finally:
                self._active.pop(arm, None)
                self._identities.discard(identity)
                self._last_completed[arm] = datetime.now(timezone.utc).isoformat(timespec="seconds")
                self._pump_locked()
                self._condition.notify_all()

    def shutdown(self) -> None:
        """Stop accepting cycles and drain accepted work; never fake HTTP cancellation."""
        with self._condition:
            self._closing = True
            self._condition.wait_for(lambda: not self._active and not any(self._queues.values()))
        self._executor.shutdown(wait=True)

    def run_cycle(self, limit: int = 5, *, wait: bool = True) -> int:
        """Enqueue bounded independent lanes; by default wait and return new valid rows."""
        self.cycles += 1
        if not config.ICT_AI_ENABLED:
            self.publish_status("disabled")
            return 0
        if not any(settings.provider_for(arm)[0] or self._fallback_ready(arm) for arm in self.models()):
            self.publish_status("not_configured")
            return 0
        # An unavailable arm (provider AND mapped fallback both down) now only
        # skips itself: the other arms keep reviewing — the race never stalls
        # because one provider is down.
        if not self._hour_slot():
            self.publish_status("running")
            return 0
        arms = self.models()
        offset = self.cycles % len(arms) if arms else 0
        ordered = arms[offset:] + arms[:offset]
        with self._condition:
            before = self._written
            if self._closing or self._stop.is_set():
                return 0
            for arm in ordered:
                # Do not append work every poll to an already occupied lane.
                if arm in self._active or self._queues.get(arm):
                    continue
                queue = self._queues.setdefault(arm, deque())
                for idea in self.candidates(limit=max(0, limit), models=[arm]) if limit > 0 else []:
                    prepared = self.prepare_review(idea, arm)
                    identity = (idea.get("idea_id"), arm, prepared["prompt"].VERSION, prepared["digest"],
                                prepared["metadata"]["cohort_id"])
                    if identity not in self._identities:
                        self._identities.add(identity)
                        queue.append((identity, prepared))
            self._pump_locked()
            if wait:
                self._condition.wait_for(lambda: not self._active and not any(self._queues.values()))
            written = self._written - before
        self.publish_status("running")
        return written

    def run(self, once: bool = False) -> int:
        logger.info("ICT AI reviewer started (pid %s) model=%s prompt=%s", os.getpid(), settings.model(), review_v2.VERSION)
        self.publish_status("running")
        while not self._stop.is_set():
            started = time.monotonic()
            try:
                self.run_cycle(wait=once)
            except Exception as exc:  # noqa: BLE001
                self.publish_status("error", str(exc))
                logger.warning("review cycle failed: %s", exc)
            if once:
                break
            self._stop.wait(max(1.0, config.ICT_AI_POLL_SECONDS - (time.monotonic() - started)))
        self.shutdown()
        self.publish_status("idle")
        return 0


def main(argv: Optional[list[str]] = None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    parser = argparse.ArgumentParser(description="ICT AI reviewer (read-only, MT5-free)")
    parser.add_argument("--once", action="store_true", help="Run a single review cycle and exit")
    args = parser.parse_args(argv)
    if not config.ICT_AI_ENABLED:
        logger.warning("ICT_AI_ENABLED=false; exiting")
        return 0
    from utils.process_lock import ProcessLock
    lock = ProcessLock("ict_ai_reviewer", Path(config.DATA_DIR))
    if not lock.acquire():
        logger.error("another ICT AI reviewer is running")
        return 1
    reviewer = AiReviewer()
    stop = threading.Event()

    def _stop(_signum, _frame):
        stop.set()
        reviewer._stop.set()

    for name in ("SIGINT", "SIGTERM", "SIGBREAK"):
        signum = getattr(signal, name, None)
        if signum is not None:
            try:
                signal.signal(signum, _stop)
            except (ValueError, OSError):
                pass
    try:
        return reviewer.run(once=args.once)
    finally:
        lock.release()


if __name__ == "__main__":
    raise SystemExit(main())
