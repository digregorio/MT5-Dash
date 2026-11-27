"""No child processes: fake children exercise actual supervisor ownership."""
import pytest
from services.ict.alert_worker_supervisor import AlertWorkerSupervisor
from utils.process_lock import ProcessLock
import config


@pytest.mark.parametrize("spawn_error", [False, True])
def test_supervisor_holds_lock_through_child_cleanup(tmp_path, monkeypatch, spawn_error):
    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    supervisor = AlertWorkerSupervisor()
    monkeypatch.setattr(supervisor, "_install_signal_handlers", lambda: None)
    observed = []
    def check_ownership():
        contender = ProcessLock("ict_alert_worker_supervisor", tmp_path)
        acquired = contender.acquire()
        observed.append(acquired)
        if acquired:
            contender.release()
    def spawn():
        check_ownership()
        if spawn_error:
            raise OSError("synthetic spawn failure")
        return type("Child", (), {"wait": lambda self: 0})()
    monkeypatch.setattr(supervisor, "_spawn", spawn)
    monkeypatch.setattr(supervisor, "_terminate_child", check_ownership)
    if spawn_error:
        with pytest.raises(OSError):
            supervisor.run()
    else:
        assert supervisor.run() == 0
    assert observed == [False, False]
    lock = ProcessLock("ict_alert_worker_supervisor", tmp_path)
    assert lock.acquire()
    lock.release()
