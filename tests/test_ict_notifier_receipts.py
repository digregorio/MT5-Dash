"""Receipt boundaries: no desktop, sound, network, or persistent settings I/O."""
import subprocess
from types import SimpleNamespace

import pytest
import requests

from services.ict import notifier as module
from services.notifications.ntfy import NtfyNotificationProvider


@pytest.fixture(autouse=True)
def isolated_channels(monkeypatch):
    monkeypatch.setattr(module.IctNotifier, "_live_sound", lambda self: self.sound)
    monkeypatch.setattr(module.IctNotifier, "_play", lambda self, kind: None)
    monkeypatch.setattr(module.threading, "Thread", lambda **kwargs: SimpleNamespace(start=lambda: None))

    def unexpected_process(*args, **kwargs):
        pytest.fail("real PowerShell must not run")

    def unexpected_request(*args, **kwargs):
        pytest.fail("real HTTP must not run")

    monkeypatch.setattr(module.subprocess, "Popen", unexpected_process)
    monkeypatch.setattr(requests, "post", unexpected_request)


def notifier(*, desktop=True, sound=False):
    n = module.IctNotifier(desktop=desktop, sound=sound, ntfy=False, per_day=1)
    n.dry_run = False
    n.windows = True
    return n


class PowerShell:
    """Completed/slow child with the Popen lifecycle used by the notifier."""

    def __init__(self, returncode=0, *, timeout=False):
        self.returncode = None if timeout else returncode
        self.timeout = timeout
        self.killed = False
        self.reaped = False
        self.stderr = SimpleNamespace(read=lambda: b"toast rejected")

    def wait(self, timeout=None):
        if self.timeout and not self.killed:
            raise subprocess.TimeoutExpired("powershell", timeout)
        self.reaped = True
        return self.returncode

    def communicate(self, timeout=None):
        self.wait(timeout)
        return b"", b"toast rejected" if self.returncode else b""

    def kill(self):
        self.killed = True
        self.returncode = -9


def install_process(monkeypatch, process):
    monkeypatch.setattr(module.subprocess, "Popen", lambda *args, **kwargs: process)


def test_slow_powershell_is_not_success_and_is_reaped_before_return(monkeypatch):
    n = notifier()
    process = PowerShell(timeout=True)
    install_process(monkeypatch, process)

    out = n.notify("in_zone", "title", ["line"])

    assert out["sent"] is False
    assert out["receipt"] == "unconfirmed"
    assert out["reason"] == "receipt_pending"
    assert out["channel_receipts"]["toast"] == {"status": "unknown", "receipt": "unconfirmed"}
    assert process.killed and process.reaped, "no delayed toast process may survive the retry boundary"
    assert n.count == 0


@pytest.mark.parametrize("ntfy_receipt,expected,sent", [
    ({"status": "failed", "receipt": None}, "unconfirmed", False),
    ({"status": "accepted", "receipt": "ntfy_http_accepted"}, "ntfy_http_accepted", True),
])
def test_powershell_timeout_aggregates_other_channel_receipts(monkeypatch, ntfy_receipt, expected, sent):
    n = notifier()
    n.ntfy = SimpleNamespace(send_with_receipt=lambda *a, **kw: ntfy_receipt)
    install_process(monkeypatch, PowerShell(timeout=True))
    out = n.notify("in_zone", "title", ["line"])
    assert out["receipt"] == expected
    assert out["sent"] is sent


def test_non_windows_log_is_not_a_delivery_receipt():
    n = notifier()
    n.windows = False

    out = n.notify("in_zone", "title", ["line"])

    assert out["sent"] is False
    assert out["receipt"] is None
    assert out["channel_status"]["toast"]["status"] == "unsupported"
    assert n.count == 0


def test_windows_submission_is_explicitly_not_human_delivery(monkeypatch):
    n = notifier()
    install_process(monkeypatch, PowerShell())

    out = n.notify("in_zone", "title", ["line"])

    assert out["sent"] is True
    assert out["receipt"] == "windows_toast_submitted"
    assert out["delivery_confirmed"] is False
    assert out["channel_status"]["toast"] == {"status": "submitted", "receipt": "windows_toast_submitted"}
    assert out["channel_receipts"]["toast"] == {"status": "submitted", "receipt": "windows_toast_submitted"}
    assert n.count == 1


def test_nonzero_powershell_exit_has_no_receipt(monkeypatch):
    n = notifier()
    process = PowerShell(returncode=1)
    install_process(monkeypatch, process)

    out = n.notify("in_zone", "title", ["line"])

    assert out["sent"] is False
    assert out["receipt"] is None
    assert out["channels"]["toast"] is False
    assert process.reaped
    assert n.count == 0


def test_powershell_start_failure_has_no_receipt(monkeypatch):
    n = notifier()

    def cannot_start(*args, **kwargs):
        raise OSError("not installed")

    monkeypatch.setattr(module.subprocess, "Popen", cannot_start)
    out = n.notify("in_zone", "title", ["line"])

    assert out["sent"] is False
    assert out["receipt"] is None
    assert n.count == 0


def test_sound_only_is_scheduled_not_delivery_proof():
    n = notifier(desktop=False, sound=True)

    out = n.notify("in_zone", "title", ["line"])

    assert out["sent"] is False
    assert out["receipt"] is None
    assert out["channels"]["sound"] is True  # compatibility: requested sound, not proof
    assert out["channel_status"]["sound"] == {"status": "scheduled", "receipt": None}
    assert n.count == 0


@pytest.mark.parametrize("queued, status", [(True, "queued"), (False, "rejected"), (None, "unconfirmed")])
def test_ntfy_return_is_not_a_transport_receipt(queued, status):
    n = notifier(desktop=False)
    n.ntfy = SimpleNamespace(send=lambda *args, **kwargs: queued)

    out = n.notify("in_zone", "title", ["line"])

    assert out["sent"] is False
    expected_receipt = None if queued is False else "unconfirmed"
    assert out["receipt"] == expected_receipt
    assert out["channel_status"]["ntfy"] == {"status": status, "receipt": expected_receipt}
    assert out["channel_receipts"]["ntfy"] == {"status": status, "receipt": expected_receipt}
    assert n.count == 0
    if queued is True:
        assert out["reason"] == "receipt_pending"


def test_ntfy_exception_is_not_a_receipt():
    n = notifier(desktop=False)

    def failed_send(*args, **kwargs):
        raise RuntimeError("provider unavailable")

    n.ntfy = SimpleNamespace(send=failed_send)
    out = n.notify("in_zone", "title", ["line"])

    assert out["sent"] is False
    assert out["receipt"] == "unconfirmed"
    assert out["channel_status"]["ntfy"] == {"status": "unconfirmed", "receipt": "unconfirmed"}
    assert n.count == 0


def test_toast_receipt_survives_ntfy_failure(monkeypatch):
    n = notifier()
    install_process(monkeypatch, PowerShell())
    n.ntfy = SimpleNamespace(send=lambda *args, **kwargs: False)

    out = n.notify("in_zone", "title", ["line"])

    assert out["sent"] is True
    assert out["receipt"] == "windows_toast_submitted"
    assert out["channel_status"]["ntfy"]["status"] == "rejected"
    assert n.count == 1


def test_dry_run_simulates_budget_but_never_claims_delivery():
    n = notifier(sound=True)
    n.dry_run = True

    out = n.notify("in_zone", "title", ["line"])

    assert out["sent"] is True
    assert out["reason"] == "dry_run"
    assert out["receipt"] == "dry_run"
    assert out["delivery_confirmed"] is False
    assert out["channel_status"]["toast"] == {"status": "dry_run", "receipt": "dry_run"}
    assert out["channel_status"]["sound"] == {"status": "dry_run", "receipt": "dry_run"}
    assert out["channel_status"]["ntfy"] == {"status": "disabled", "receipt": None}
    assert n.count == 1
    limited = n.notify("in_zone", "title", ["line"])
    assert limited == {"sent": False, "reason": "budget"}  # legacy budget contract


def test_disabled_result_also_has_explicit_no_receipt():
    n = notifier(desktop=False)

    out = n.notify("in_zone", "title", ["line"])

    assert out["sent"] is False
    assert out["reason"] == "disabled"
    assert out["receipt"] is None
    assert out["delivery_confirmed"] is False
    assert out["channel_status"] == {
        "toast": {"status": "disabled", "receipt": None},
        "sound": {"status": "disabled", "receipt": None},
        "ntfy": {"status": "disabled", "receipt": None},
    }


def test_ntfy_http_receipt_is_preferred_over_async_queue(monkeypatch):
    n = notifier(desktop=False)
    n.ntfy = NtfyNotificationProvider(enabled=True, server="https://push.invalid", topic="test")
    monkeypatch.setattr(n.ntfy, "send", lambda *args, **kwargs: pytest.fail("must use synchronous receipt API"))
    monkeypatch.setattr(requests, "post", lambda *args, **kwargs: SimpleNamespace(status_code=200, text="accepted"))

    out = n.notify("in_zone", "title", ["line"])

    assert out["sent"] is True
    assert out["receipt"] == "ntfy_http_accepted"
    assert out["channels"]["ntfy"] is True
    assert out["channel_receipts"]["ntfy"]["status"] == "accepted"
    assert out["channel_receipts"]["ntfy"]["http_status"] == 200
    assert n.count == 1


def test_ntfy_http_timeout_is_unknown_and_spends_no_sent_budget(monkeypatch):
    n = notifier(desktop=False)
    n.ntfy = NtfyNotificationProvider(enabled=True, server="https://push.invalid", topic="test")

    def timeout(*args, **kwargs):
        raise requests.ReadTimeout("response lost after publish")

    monkeypatch.setattr(requests, "post", timeout)
    out = n.notify("in_zone", "title", ["line"])

    assert out["sent"] is False
    assert out["receipt"] == "unconfirmed"
    assert out["reason"] == "receipt_pending"
    assert out["channels"]["ntfy"] is None
    assert out["channel_receipts"]["ntfy"]["status"] == "unknown"
    assert n.count == 0


def test_ntfy_http_rejection_is_retryable_without_a_receipt(monkeypatch):
    n = notifier(desktop=False)
    n.ntfy = NtfyNotificationProvider(enabled=True, server="https://push.invalid", topic="test")
    monkeypatch.setattr(requests, "post", lambda *args, **kwargs: SimpleNamespace(status_code=429, text="rate limited"))

    out = n.notify("in_zone", "title", ["line"])

    assert out["sent"] is False
    assert out["receipt"] is None
    assert out["channels"]["ntfy"] is False
    assert out["channel_receipts"]["ntfy"]["status"] == "failed"
    assert n.count == 0


def test_successful_toast_is_enough_even_if_ntfy_http_is_unknown(monkeypatch):
    n = notifier()
    install_process(monkeypatch, PowerShell())
    n.ntfy = NtfyNotificationProvider(enabled=True, server="https://push.invalid", topic="test")

    def timeout(*args, **kwargs):
        raise requests.Timeout("unknown publish")

    monkeypatch.setattr(requests, "post", timeout)
    out = n.notify("in_zone", "title", ["line"])

    assert out["sent"] is True
    assert out["receipt"] == "windows_toast_submitted"
    assert out["channel_receipts"]["ntfy"]["receipt"] == "unconfirmed"
    assert n.count == 1


def test_malformed_sync_receipt_is_unknown_not_success():
    n = notifier(desktop=False)
    n.ntfy = SimpleNamespace(send_with_receipt=lambda *args, **kwargs: {"status": "accepted"})

    out = n.notify("in_zone", "title", ["line"])

    assert out["sent"] is False
    assert out["receipt"] == "unconfirmed"
    assert n.count == 0
