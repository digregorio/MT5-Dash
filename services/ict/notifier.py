"""Desktop notifications for ICT ideas: a Windows toast window plus a sound.

* The toast is shown through the PowerShell application id that Windows already has
  registered, so it appears even though the dashboard is not an installed app. An
  unregistered id (what the shared ``desktop.py`` provider uses) is dropped silently by
  Windows 10/11.
* The toast XML is built here with escaping and handed to PowerShell in an environment
  variable: no market text is ever interpolated into a script.
* The toast itself is silent; each kind of event has its own short tone sequence, played in
  a background thread, so the important events can be told apart without looking.
* A daily budget bounds the noise. Confirmations and trade outcomes are never dropped by it.
* Phone push (ntfy) is off unless ``ICT_NOTIFY_NTFY=true``.
"""
from __future__ import annotations

import logging
import os
import subprocess
import sys
import threading
import time
from datetime import datetime
from typing import Any, Optional
from xml.sax.saxutils import escape

import config

from services.notifications import sound_log

logger = logging.getLogger("ict_notifier")

TOAST_APP_ID = r"{1AC14E77-02E7-4E5D-B744-2EB1AE5198B7}\WindowsPowerShell\v1.0\powershell.exe"
_TOAST_SCRIPT = r"""
$ErrorActionPreference = 'Stop'
[Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType = WindowsRuntime] | Out-Null
[Windows.Data.Xml.Dom.XmlDocument, Windows.Data.Xml.Dom.XmlDocument, ContentType = WindowsRuntime] | Out-Null
$doc = New-Object Windows.Data.Xml.Dom.XmlDocument
$doc.LoadXml($env:ICT_TOAST_XML)
$toast = New-Object Windows.UI.Notifications.ToastNotification $doc
if ($env:ICT_TOAST_TAG) { $toast.Tag = $env:ICT_TOAST_TAG; $toast.Group = 'ict' }
[Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier($env:ICT_TOAST_APP).Show($toast)
"""

# (frequency Hz, milliseconds); frequency 0 is a rest.
SOUNDS: dict[str, list[tuple[int, int]]] = {
    "confirmed": [(880, 110), (1175, 110), (1568, 240), (0, 90), (1568, 110), (1760, 260)],
    "in_zone": [(988, 150), (0, 90), (988, 150)],
    "armed": [(784, 170)],
    "target": [(1318, 120), (1568, 120), (2093, 300)],
    "stop": [(659, 180), (0, 40), (440, 340)],
    "timeout": [(740, 220)],
    "cancelled": [(523, 140)],
    "summary": [(659, 120), (880, 120), (1047, 220)],
    "killzone": [(1047, 130), (1318, 180)],
    "dst_signal": [(800, 100), (0, 50), (1000, 200)],
    "dst_closed": [(600, 150), (0, 50), (800, 250)],
    "system_stall": [(440, 180), (0, 60), (440, 180), (0, 60), (659, 260)],
}
HARD_KINDS = {"confirmed", "target", "stop", "timeout", "killzone", "system_stall"}
DST_KINDS = {"dst_signal", "dst_closed"}
STICKY_KINDS = {"confirmed", "in_zone", "system_stall"}


def toast_xml(title: str, lines: list[str], url: Optional[str] = None, sticky: bool = False) -> str:
    texts = [f'<text hint-maxLines="2">{escape(title)}</text>'] + [f"<text>{escape(line)}</text>" for line in lines[:2] if line]
    launch = f' launch="{escape(url, {chr(34): "&quot;"})}" activationType="protocol"' if url else ""
    scenario = ' scenario="reminder"' if sticky else ""
    actions = ""
    if url:
        actions = ('<actions><action content="Abrir no painel" activationType="protocol" '
                   f'arguments="{escape(url, {chr(34): "&quot;"})}"/>'
                   '<action content="Dispensar" activationType="system" arguments="dismiss"/></actions>')
    return (f'<toast duration="long"{scenario}{launch}><visual><binding template="ToastGeneric">{"".join(texts)}'
            f"</binding></visual>{actions}<audio silent=\"true\"/></toast>")


class IctNotifier:
    """Report channel submission evidence, never human delivery.

    ``sent`` means Windows toast submission or ntfy HTTP acceptance succeeded,
    except for the legacy dry-run simulation (``receipt='dry_run'``). Neither
    acceptance is proof that a device displayed the message or a person saw it.
    ``delivery_confirmed`` therefore remains False.

    ``channels`` preserves the legacy bool/None shape: toast submission, sound
    requested, and ntfy HTTP/legacy queue acceptance respectively. It is not a collection of
    delivery receipts. ``channel_receipts`` (also exposed as ``channel_status``)
    maps each channel to ``{status, receipt}`` and makes those scopes explicit;
    ``windows_toast_submitted`` and ``ntfy_http_accepted`` are submission evidence.
    Async-only providers and HTTP timeouts yield ``receipt='unconfirmed'`` if no
    other channel accepted. Consumers must persist delivery_unknown, not mark
    delivered or blindly retry. Sound alone never yields a receipt.
    """

    def __init__(self, *, desktop: Optional[bool] = None, sound: Optional[bool] = None, per_day: Optional[int] = None,
                 ntfy: Optional[bool] = None) -> None:
        self.desktop = config.ENABLE_DESKTOP_NOTIFICATIONS if desktop is None else desktop
        self.sound = self._sound_from_settings() if sound is None else sound
        self.per_day = int(getattr(config, "ICT_PUSH_PER_DAY", 20) if per_day is None else per_day)
        self.windows = sys.platform == "win32"
        self.dry_run = os.getenv("ICT_NOTIFY_DRY_RUN", "false").lower() == "true"
        self._sound_lock = threading.Lock()
        self._day = ""
        self.count = 0
        self.dst_count = 0
        self.dropped = 0
        self.dst_dropped = 0
        self.last: Optional[dict[str, Any]] = None
        self.ntfy = None
        use_ntfy = getattr(config, "ICT_NOTIFY_NTFY", False) if ntfy is None else ntfy
        if use_ntfy and getattr(config, "NTFY_TOPIC", None):
            try:
                from services.notifications.ntfy import NtfyNotificationProvider
                self.ntfy = NtfyNotificationProvider(enabled=True, server=config.NTFY_SERVER, topic=config.NTFY_TOPIC,
                                                     default_priority=config.NTFY_PRIORITY)
            except Exception:  # noqa: BLE001
                logger.debug("ntfy provider unavailable", exc_info=True)

    @staticmethod
    def _sound_from_settings() -> bool:
        """Toggle global de sons (alerts_config) com fallback para o env.

        O arquivo é lido na construção para que o toggle da aba Sons e alertas
        também silencie os tons ICT sem reiniciar o alert worker.
        """
        base = getattr(config, "ENABLE_SOUND_ALERTS", True)
        try:
            from services.data_storage import DataStorage
            settings = (DataStorage().load_alerts_config().get("alert_settings", {}) or {})
            if settings.get("sound_enabled") is not None:
                return bool(settings["sound_enabled"])
        except Exception:  # noqa: BLE001 - sons nunca derrubam o worker
            logger.debug("sound toggle fallback to env", exc_info=True)
        return base

    def _roll_day(self) -> None:
        day = datetime.now().date().isoformat()
        if day != self._day:
            self._day, self.count, self.dropped = day, 0, 0
            self.dst_count, self.dst_dropped = 0, 0

    def status(self) -> dict[str, Any]:
        self._roll_day()
        return {"day": self._day, "sent": self.count, "budget": self.per_day, "dropped": self.dropped, "desktop": bool(self.desktop),
                "sound": self._live_sound(), "ntfy": self.ntfy is not None, "last": self.last}

    def notify(self, kind: str, title: str, lines: list[str], *, tag: Optional[str] = None, url: Optional[str] = None) -> dict[str, Any]:
        self._roll_day()
        channels: dict[str, Optional[bool]] = {"toast": None, "sound": False, "ntfy": None}
        channel_status = {name: {"status": "disabled", "receipt": None} for name in channels}
        result: dict[str, Any] = {"sent": False, "reason": None, "receipt": None,
                                  "delivery_confirmed": False, "channels": channels,
                                  "channel_status": channel_status, "channel_receipts": channel_status}
        hard = kind in HARD_KINDS
        dst = kind in DST_KINDS
        budget = config.DST_PUSH_PER_DAY if dst else self.per_day
        count = self.dst_count if dst else self.count
        if budget > 0 and count >= budget and not hard:
            if dst:
                self.dst_dropped += 1
            else:
                self.dropped += 1
            # Preserve the exact legacy budget result used by dry-run consumers.
            # No channel was attempted and no receipt is claimed.
            return {"sent": False, "reason": "budget"}
        if not (self.desktop or self.sound or self.ntfy):
            result["reason"] = "disabled"
            return result
        self.last = {"kind": kind, "title": title, "at": datetime.now().isoformat(timespec="seconds")}
        # Toggle global relido aqui: o toggle da aba Sons e alertas silencia os
        # tons ICT sem reiniciar o alert worker. O `sound=False` explícito da
        # construção também é respeitado (nunca é reativado pelo arquivo).
        sound_now = self._live_sound()
        channels["sound"] = sound_now
        if self.dry_run:
            logger.info("[dry-run] %s | %s", title, " | ".join(lines))
            self._spend(kind)
            channels["ntfy"] = self.ntfy is not None
            for name, enabled in (("toast", self.desktop), ("sound", sound_now), ("ntfy", self.ntfy is not None)):
                if enabled:
                    channel_status[name] = {"status": "dry_run", "receipt": "dry_run"}
            result.update(sent=True, reason="dry_run", receipt="dry_run")
            return result
        if self.desktop:
            channels["toast"] = self._toast(title, lines, tag=tag, url=url, sticky=kind in STICKY_KINDS)
            if channels["toast"] is True:
                result["receipt"] = "windows_toast_submitted"
                channel_status["toast"] = {"status": "submitted", "receipt": "windows_toast_submitted"}
            elif channels["toast"] is None:
                result["receipt"] = "unconfirmed"
                channel_status["toast"] = {"status": "unknown", "receipt": "unconfirmed"}
            else:
                channel_status["toast"]["status"] = "unconfirmed" if self.windows else "unsupported"
        if sound_now:
            self._play(kind)
            channel_status["sound"]["status"] = "scheduled" if self.windows else "unsupported"
        if self.ntfy is not None:
            ntfy_receipt = self._send_ntfy(kind, title, lines)
            channel_status["ntfy"] = ntfy_receipt
            status = ntfy_receipt["status"]
            channels["ntfy"] = True if status in {"accepted", "queued"} else False if status in {"failed", "rejected"} else None
            if result["receipt"] is None or (result["receipt"] == "unconfirmed" and ntfy_receipt["receipt"] == "ntfy_http_accepted"):
                result["receipt"] = ntfy_receipt["receipt"]
        if result["receipt"] not in {"windows_toast_submitted", "ntfy_http_accepted"}:
            # Neither a scheduled sound nor an asynchronous queue is a receipt.
            # Keep unknown outcomes explicit and do not spend the sent budget.
            result["reason"] = "receipt_pending" if result["receipt"] == "unconfirmed" else "toast_failed"
            return result
        self._spend(kind)
        result["sent"] = True
        return result

    def _send_ntfy(self, kind: str, title: str, lines: list[str]) -> dict[str, Any]:
        """Prefer transport evidence; never turn queue acceptance into delivery."""
        try:
            send_with_receipt = getattr(self.ntfy, "send_with_receipt", None)
            priority = "high" if kind in HARD_KINDS else "default"
            if callable(send_with_receipt):
                outcome = send_with_receipt(title, "\n".join(lines), priority=priority)
                if isinstance(outcome, dict):
                    if outcome.get("status") == "accepted" and outcome.get("receipt") == "ntfy_http_accepted":
                        return outcome
                    if outcome.get("status") == "failed" and outcome.get("receipt") is None:
                        return outcome
                    if outcome.get("status") == "unknown" and outcome.get("receipt") == "unconfirmed":
                        return outcome
                # A malformed/missing acknowledgement does not prove rejection.
                return {"status": "unconfirmed", "receipt": "unconfirmed"}
            queued = self.ntfy.send(title, "\n".join(lines), priority=priority)
            if queued is False:
                return {"status": "rejected", "receipt": None}
            return {"status": "queued" if queued is True else "unconfirmed", "receipt": "unconfirmed"}
        except Exception:  # noqa: BLE001
            # The provider may have published/started a thread before raising.
            logger.debug("ntfy send outcome unknown", exc_info=True)
            return {"status": "unconfirmed", "receipt": "unconfirmed"}

    def _live_sound(self) -> bool:
        """Estado efetivo do som: construção `sound=False` nunca reativa; o
        toggle persistido (alerts_config) pode silenciar em tempo real."""
        if self.sound is False:
            return False
        try:
            from services.data_storage import DataStorage
            settings = (DataStorage().load_alerts_config().get("alert_settings", {}) or {})
            if settings.get("sound_enabled") is False:
                return False
        except Exception:  # noqa: BLE001 - sons nunca derrubam o worker
            logger.debug("live sound toggle fallback", exc_info=True)
        return True

    def _spend(self, kind: str) -> None:
        """Consume the daily budget of the counter the kind belongs to."""
        if kind in DST_KINDS:
            self.dst_count += 1
        elif kind not in HARD_KINDS:
            self.count += 1

    # -------------------------------------------------------------- channels
    def _toast(self, title: str, lines: list[str], *, tag: Optional[str], url: Optional[str], sticky: bool) -> Optional[bool]:
        """True only after PowerShell confirms the Windows submission call.

        A timeout returns None (unknown), never a safely retryable rejection.
        Kill and reap the child, preventing it from submitting late.
        This cannot undo a toast already submitted just before termination.
        """
        if not self.windows:
            logger.info("toast (non-Windows): %s | %s", title, " | ".join(lines))
            return False
        env = {**os.environ, "ICT_TOAST_XML": toast_xml(title, lines, url, sticky), "ICT_TOAST_APP": TOAST_APP_ID,
               "ICT_TOAST_TAG": (tag or "")[:60]}
        try:
            proc = subprocess.Popen(["powershell.exe", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-Command", _TOAST_SCRIPT],
                                    env=env, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
                                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        except OSError as exc:
            logger.warning("toast could not start PowerShell: %s", exc)
            return False

        try:
            # Drain stderr while waiting; wait()+read() can deadlock on a full pipe.
            _, err = proc.communicate(timeout=8)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.communicate()
            logger.warning("toast timed out; PowerShell killed and reaped (submission unconfirmed)")
            return None
        if proc.returncode:
            logger.warning("toast failed (%s): %s", proc.returncode, (err or b"").decode("utf-8", "ignore").strip()[:300])
            return False
        logger.info("toast submitted to Windows (display/reading not confirmed)")
        return True

    def _play(self, kind: str) -> None:
        pattern = SOUNDS.get(kind) or SOUNDS["armed"]
        if not self.windows:
            sound_log.log_sound(f"ict_{kind}", source="ict", outcome="skipped",
                                detail="non-Windows platform")
            return

        def _run() -> None:
            try:
                import winsound
            except ImportError:
                sound_log.log_sound(f"ict_{kind}", source="ict", outcome="failed",
                                    detail="winsound unavailable")
                return
            with self._sound_lock:
                for freq, ms in pattern:
                    try:
                        if freq <= 0:
                            time.sleep(ms / 1000)
                        else:
                            winsound.Beep(int(freq), int(ms))
                    except RuntimeError:
                        # Do NOT fall back to MessageBeep: that plays the default
                        # Windows alert, an "unknown sound" the user cannot map to
                        # any event. Log the failure instead.
                        sound_log.log_sound(f"ict_{kind}", source="ict", outcome="failed",
                                            detail="Beep RuntimeError; fallback suppressed")
                        return
            sound_log.log_sound(f"ict_{kind}", source="ict", outcome="played",
                                detail="pattern=" + " ".join(f"{f}Hz/{m}ms" for f, m in pattern))

        threading.Thread(target=_run, name="ict-sound", daemon=True).start()


def main() -> int:
    """``py -m services.ict.notifier`` shows a test toast and plays the confirmation sound."""
    notifier = IctNotifier(per_day=0)
    result = notifier.notify("confirmed", "ICT · teste · COMPRA confirmada no M5",
                             ["Entrada 1.08450 · Stop 1.08210 · Alvo PDH 1.09010 (2.3R)", "Notificação de teste do painel"],
                             tag="ict-test", url=f"{getattr(config, 'ICT_DASHBOARD_URL', 'http://127.0.0.1:5173')}/#ict")
    time.sleep(4)
    print(result)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
