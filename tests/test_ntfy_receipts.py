"""Opt-in HTTP receipts and the unchanged asynchronous send boundary; no network."""
from types import SimpleNamespace

import pytest
import requests

from services.notifications import ntfy as module


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    def unexpected_request(*args, **kwargs):
        pytest.fail("real HTTP must not run")

    monkeypatch.setattr(module.requests, "post", unexpected_request)


def provider(**kwargs):
    return module.NtfyNotificationProvider(enabled=True, server="https://push.invalid", topic="test-topic", **kwargs)


@pytest.mark.parametrize("code", [200, 202, 204])
def test_sync_receipt_requires_successful_http_response(monkeypatch, code):
    calls = []

    def post(url, **kwargs):
        calls.append((url, kwargs))
        return SimpleNamespace(status_code=code, text="accepted")

    monkeypatch.setattr(module.requests, "post", post)
    out = provider().send_with_receipt("Confirmação", "Preço €", priority="high", tags=["chart"])

    assert out == {"status": "accepted", "receipt": "ntfy_http_accepted", "http_status": code, "reason": None}
    assert calls == [("https://push.invalid/test-topic", {
        "json": {"title": "Confirmação", "message": "Preço €", "priority": "high", "tags": ["chart"]},
        "timeout": 10, "allow_redirects": False,
    })]


@pytest.mark.parametrize("code", [302, 400, 429, 500])
def test_http_rejection_is_failed_not_accepted(monkeypatch, code):
    monkeypatch.setattr(module.requests, "post", lambda *args, **kwargs: SimpleNamespace(status_code=code, text="rejected"))

    out = provider().send_with_receipt("title", "message")

    assert out == {"status": "failed", "receipt": None, "http_status": code, "reason": "http_error"}


@pytest.mark.parametrize("error", [requests.Timeout("timeout"), requests.ReadTimeout("read timeout"),
                                  requests.ConnectTimeout("connect timeout"), requests.ConnectionError("connection lost")])
def test_transport_uncertainty_is_unknown_not_safe_failure(monkeypatch, error):
    def post(*args, **kwargs):
        raise error

    monkeypatch.setattr(module.requests, "post", post)
    out = provider().send_with_receipt("title", "message")

    assert out["status"] == "unknown"
    assert out["receipt"] == "unconfirmed"
    assert out["http_status"] is None


@pytest.mark.parametrize("error", [requests.exceptions.InvalidURL("bad URL"), requests.exceptions.MissingSchema("missing scheme")])
def test_preflight_request_errors_are_failed_not_unknown(monkeypatch, error):
    def post(*args, **kwargs):
        raise error

    monkeypatch.setattr(module.requests, "post", post)
    out = provider().send_with_receipt("title", "message")

    assert out["status"] == "failed"
    assert out["receipt"] is None


@pytest.mark.parametrize("enabled, topic, reason", [(False, "topic", "disabled"), (True, "", "not_configured")])
def test_sync_disabled_or_unconfigured_never_posts(enabled, topic, reason):
    n = module.NtfyNotificationProvider(enabled=enabled, topic=topic)

    out = n.send_with_receipt("title", "message")

    assert out == {"status": "failed", "receipt": None, "http_status": None, "reason": reason}


def test_legacy_send_still_queues_without_waiting_for_http(monkeypatch):
    jobs, calls = [], []

    def thread(*, target, args, daemon):
        assert daemon is True
        return SimpleNamespace(start=lambda: jobs.append(lambda: target(*args)))

    def post(url, **kwargs):
        calls.append((url, kwargs))
        return SimpleNamespace(status_code=200, text="accepted")

    monkeypatch.setattr(module.threading, "Thread", thread)
    monkeypatch.setattr(module.requests, "post", post)
    n = provider(default_priority="high")

    assert n.send("title", "message") is True
    assert calls == [], "legacy send must return before any HTTP request"
    assert len(jobs) == 1
    jobs[0]()
    assert calls == [("https://push.invalid/test-topic", {
        "json": {"title": "title", "message": "message", "priority": "high"},
        "timeout": 10, "allow_redirects": True,
    })]


def test_legacy_send_disabled_still_returns_false_without_thread(monkeypatch):
    def unexpected_thread(**kwargs):
        pytest.fail("disabled legacy provider must not start a thread")

    monkeypatch.setattr(module.threading, "Thread", unexpected_thread)
    assert module.NtfyNotificationProvider(enabled=False, topic="topic").send("title", "message") is False
