"""Durable policy shared by chat, Drex, API and reviewer; never stores keys."""
from __future__ import annotations

import time
from contextlib import contextmanager
from contextvars import ContextVar
from urllib.parse import urlsplit, urlunsplit

from services.storage.sqlite_store import get_store

_STORE = ContextVar('ai_runtime_store', default=None)


@contextmanager
def using_store(store):
    """Bind the operational store across a synchronous adapter call chain."""
    token = _STORE.set(store)
    try:
        yield
    finally:
        _STORE.reset(token)


def _store(store=None):
    return store or _STORE.get() or get_store()


def _endpoint(base_url: str) -> str:
    url = urlsplit(base_url)
    # Credentials/query strings never belong in the operational ledger.
    host = url.hostname or ''
    if url.port:
        host += f':{url.port}'
    return urlunsplit((url.scheme, host, url.path.rstrip('/'), '', ''))


def _error(code: str):
    from services.ai.vyce_client import AiError
    return AiError(code, code)


def reserve_attempt(*, arm: str, model: str, base_url: str, source: str,
                    daily_limit: int, hourly_limit: int, per_arm_limit: int,
                    store=None, now_epoch: float | None = None, probe_seconds: float = 900) -> str:
    try:
        return _store(store).reserve_ai_attempt(
            arm=arm, model=model, base_url=_endpoint(base_url), source=source,
            daily_limit=daily_limit, hourly_limit=hourly_limit, per_arm_limit=per_arm_limit,
            now_epoch=now_epoch, probe_seconds=probe_seconds)
    except ValueError as exc:
        code = str(exc)
        raise _error(code if code in {'daily_limit', 'hourly_limit', 'arm_daily_limit', 'circuit_open'} else 'budget_unavailable') from exc
    except Exception as exc:
        raise _error('budget_unavailable') from exc


def finish_attempt(attempt_id: str, *, status: str, latency_ms: int, tokens: int = 0,
                   breaker_threshold: int = 5, breaker_cooldown: int = 900, store=None) -> None:
    try:
        _store(store).finish_ai_attempt(attempt_id, status=status, latency_ms=latency_ms, tokens=tokens,
                                              breaker_threshold=breaker_threshold, breaker_cooldown=breaker_cooldown)
    except Exception as exc:
        # Reservation remains spent; don't retry the provider when persistence fails.
        raise _error('budget_unavailable') from exc


def budget_snapshot(*, store=None, now_epoch: float | None = None) -> dict:
    try:
        return _store(store).ai_budget_snapshot(now_epoch=time.time() if now_epoch is None else now_epoch)
    except Exception as exc:
        raise _error('budget_unavailable') from exc


def breaker_state(base_url: str, *, model: str, store=None, now_epoch: float | None = None) -> dict:
    try:
        return _store(store).ai_circuit_state(_endpoint(base_url), model,
                                                     now_epoch=time.time() if now_epoch is None else now_epoch)
    except Exception as exc:
        raise _error('budget_unavailable') from exc
