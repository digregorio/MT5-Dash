"""The single operational worker that owns the MetaTrader 5 connection.

The web API must never import MetaTrader5 or OperationalRuntime. It submits
commands and reads snapshots through OperationalBridge; this process is the
only process allowed to execute MT5 calls.
"""
from __future__ import annotations

import faulthandler
import logging
import signal
import threading
import time
from services.operational_runtime import OperationalRuntime

logger = logging.getLogger(__name__)


def _start_watchdog(runtime: OperationalRuntime, stop: threading.Event) -> threading.Thread:
    """Supervisor: if no snapshot is published for >25s, dump every thread
    stack to logs/watchdog.log and restart a dead poll thread.

    A silent poll-thread death used to freeze the dashboard (and its
    automations) while the process looked alive. This makes it loud and
    self-healing instead. It never exits the process: the safety monitor
    may still be protecting positions.
    """

    def _watch() -> None:
        from pathlib import Path
        warned = False
        while not stop.wait(5.0):
            try:
                bridge = runtime.bridge
                if bridge is None:
                    continue
                snap = bridge.read_snapshot(max_age=None)
                if snap is None:
                    continue
                age = time.time() - float(snap.get("published_at", time.time()))
                if age <= 25.0:
                    warned = False
                    continue
                log_path = Path("logs") / "watchdog.log"
                try:
                    log_path.parent.mkdir(parents=True, exist_ok=True)
                    with log_path.open("a", encoding="utf-8") as handle:
                        handle.write(f"\n=== watchdog: no snapshot for {age:.0f}s ===\n")
                        faulthandler.dump_traceback(file=handle)
                except Exception:
                    logger.exception("Watchdog dump failed")
                try:
                    poll_alive = runtime._thread is not None and runtime._thread.is_alive()
                except Exception:
                    poll_alive = False
                if not poll_alive:
                    logger.error("Watchdog: poll thread dead, restarting (snapshot age %.0fs)", age)
                    try:
                        runtime._start_poll_thread()
                    except Exception:
                        logger.exception("Watchdog poll restart failed")
                elif not warned:
                    warned = True
                    logger.error("Watchdog: snapshot age %.0fs but poll thread alive — MT5 calls may be wedged; stacks in logs/watchdog.log", age)
            except Exception:
                logger.debug("Watchdog iteration failed", exc_info=True)

    thread = threading.Thread(target=_watch, name="WorkerWatchdog", daemon=True)
    thread.start()
    return thread


def _install_stop_handlers(stop: threading.Event) -> None:
    def request_stop(_signum: int, _frame: object) -> None:
        stop.set()

    for name in ("SIGINT", "SIGTERM"):
        signum = getattr(signal, name, None)
        if signum is not None:
            try:
                signal.signal(signum, request_stop)
            except (ValueError, OSError):
                pass


def _process_commands(runtime: OperationalRuntime) -> None:
    bridge = runtime.bridge
    if bridge is None:
        return
    for command in bridge.claim_pending(limit=20):
        command_id = command.get("id")
        action = command.get("action", "")
        if command.get("_expired"):
            response = bridge.complete_command(
                command,
                success=False,
                error="Command expired before worker could execute it",
            )
            bridge.append_audit({"id": command_id, "action": action, "success": False, "error": response["error"]})
            continue
        try:
            result = runtime.execute_command(action, command.get("payload") or {})
            response = bridge.complete_command(command, success=True, result=result)
            bridge.append_audit({"id": command_id, "action": action, "success": True})
        except (ValueError, RuntimeError, KeyError) as exc:
            response = bridge.complete_command(command, success=False, error=str(exc))
            bridge.append_audit({"id": command_id, "action": action, "success": False, "error": str(exc)})
        except Exception as exc:  # defensive worker boundary: never kill the owner
            logger.exception("Unhandled command failure: %s", action)
            response = bridge.complete_command(command, success=False, error="Worker command failure")
            bridge.append_audit({"id": command_id, "action": action, "success": False, "error": repr(exc)})
        # F4: leituras bulk de alta frequencia (GET_RATES/GET_TICKS) nao poluem
        # commands_audit (62k linhas/15d); o audit.json do bridge (cap 1000) basta.
        if action not in {"GET_RATES", "GET_TICKS"}:
            try:
                runtime.storage.sql.append_audit({"id": command_id, "action": action, "success": bool(response.get("success")), "error": response.get("error"),
                                                  "request_id": command.get("request_id"), "payload": command.get("payload")})
            except Exception:  # noqa: BLE001 - the JSON audit above is the primary record
                logger.debug("SQLite audit mirror failed", exc_info=True)
        if action not in {"GET_RATES", "GET_TICKS"}:
            logger.info("Command %s completed: %s", command_id, response.get("success"))


def main() -> int:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(threadName)s %(message)s",
    )
    try:
        faulthandler.enable()
    except Exception:
        pass
    runtime = OperationalRuntime.create()
    if runtime.bridge is None:
        logger.error("Operational bridge is unavailable")
        return 1
    try:
        runtime.bridge.acquire_worker()
    except RuntimeError as exc:
        logger.error(str(exc))
        return 1
    stop = threading.Event()
    _install_stop_handlers(stop)
    started, message = runtime.start()
    # D0: worker never exits on MT5_UNAVAILABLE — it stays alive publishing
    # degraded snapshots with last-good so the UI degrades instead of emptying.
    if not started:
        logger.error(message)
        runtime.bridge.release_worker()
        return 1
    logger.info("Operational worker started: %s", message)
    if runtime.state in {"MT5_UNAVAILABLE", "DEGRADED"}:
        logger.warning("Worker alive in degraded state: %s", message)
    _start_watchdog(runtime, stop)
    try:
        while not stop.wait(0.1):
            try:
                _process_commands(runtime)
            except Exception:
                logger.exception("Command processing failed (worker survives)")
    finally:
        runtime.stop()
        runtime.bridge.release_worker()
        logger.info("Operational worker stopped")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
