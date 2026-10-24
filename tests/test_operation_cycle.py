"""OperationCycleTracker: when do the session extremes restart?

The 23/10/2026 incident is replayed in
``test_restart_between_flat_and_open_starts_a_new_operation``: the XAUUSD
operation closed at 22:41:26, the worker was down while BTCUSD positions were
opened, and on restart the old detector adopted them as the old operation.
"""
import json
from datetime import datetime, timedelta

import pandas as pd
import pytest

from services.operation_cycle import OperationCycleTracker

ACCOUNT_KEY = "PEPPERSTONEBS:51567397:PepperstoneBS-MT5-Live01"
FLAT = pd.DataFrame()


class Clock:
    def __init__(self, start=datetime(2026, 10, 23, 20, 0, 0)):
        self.now = start

    def __call__(self):
        return self.now

    def tick(self, seconds=1):
        self.now += timedelta(seconds=seconds)
        return self.now

    def iso(self):
        return self.now.isoformat(timespec="seconds")


class MemoryStorage:
    """Plays the role of data/operation_cycle.json: it survives restarts."""

    def __init__(self, state=None):
        self.state = state
        self.saves = 0
        self.fail_saves = False
        self.fail_loads = 0

    def load_operation_cycle_state(self):
        if self.fail_loads:
            self.fail_loads -= 1
            raise TimeoutError("lock busy")
        return json.loads(json.dumps(self.state)) if self.state is not None else None

    def save_operation_cycle_state(self, state):
        if self.fail_saves:
            raise TimeoutError("lock busy")
        self.state = json.loads(json.dumps(state))
        self.saves += 1


def account(profit, equity, balance=None, key=ACCOUNT_KEY):
    return {
        "profit": profit,
        "equity": equity,
        "balance": balance if balance is not None else round(equity - profit, 2),
        "account_key": key,
    }


def positions(*tickets, symbol="XAUUSD"):
    return pd.DataFrame([{"ticket": ticket, "symbol": symbol, "profit": 0.0} for ticket in tickets])


def tracker(storage, clock, **kwargs):
    kwargs.setdefault("save_interval", 0.0)
    return OperationCycleTracker(storage, clock=clock, **kwargs)


def extremes(t):
    return t.public_state()["extremes"]


def test_flat_to_open_starts_a_cycle_seeded_from_the_first_reading():
    storage, clock = MemoryStorage(), Clock()
    t = tracker(storage, clock)
    assert t.observe(account(0.0, 100.0), FLAT)["event"] == "idle"
    assert t.public_state()["status"] == "none"
    assert extremes(t)["max_profit"] is None

    clock.tick()
    assert t.observe(account(-0.5, 99.5), positions(1))["event"] == "started"
    state = t.public_state()
    assert state["status"] == "open"
    assert state["open_positions"] == 1 and state["symbols"] == ["XAUUSD"]
    assert state["started_at"] == clock.iso()
    assert extremes(t) == {
        "max_profit": -0.5, "max_profit_at": clock.iso(),
        "min_profit": -0.5, "min_profit_at": clock.iso(),
        "max_equity": 99.5, "max_equity_at": clock.iso(),
        "min_equity": 99.5, "min_equity_at": clock.iso(),
    }


def test_extremes_follow_the_operation_and_freeze_when_it_closes():
    clock = Clock()
    t = tracker(MemoryStorage(), clock)
    t.observe(account(0.0, 100.0), FLAT)
    t.observe(account(2.0, 102.0), positions(1))
    clock.tick()
    t.observe(account(10.0, 110.0), positions(1))
    max_at = clock.iso()
    clock.tick()
    t.observe(account(-4.0, 96.0), positions(1))
    min_at = clock.iso()
    clock.tick()
    t.observe(account(3.0, 103.0), positions(1))
    frozen = extremes(t)
    assert (frozen["max_profit"], frozen["max_profit_at"]) == (10.0, max_at)
    assert (frozen["min_profit"], frozen["min_profit_at"]) == (-4.0, min_at)
    assert (frozen["max_equity"], frozen["min_equity"]) == (110.0, 96.0)

    clock.tick()
    assert t.observe(account(0.0, 103.0), FLAT)["event"] == "closed"
    assert t.public_state()["status"] == "closed"
    assert t.public_state()["closed_at"] == clock.iso()
    # Flat readings (here a withdrawal) never touch the closed operation.
    clock.tick(600)
    assert t.observe(account(0.0, 10.0), FLAT)["event"] == "idle"
    assert extremes(t) == frozen


def test_next_operation_restarts_all_four_extremes():
    clock = Clock()
    t = tracker(MemoryStorage(), clock)
    t.observe(account(0.0, 100.0), FLAT)
    t.observe(account(5.0, 105.0), positions(1, 2))
    t.observe(account(-9.0, 91.0), positions(1, 2))
    first = t.public_state()["cycle_id"]
    t.observe(account(0.0, 96.0), FLAT)

    clock.tick(60)
    assert t.observe(account(1.25, 97.25), positions(3, symbol="BTCUSD"))["event"] == "started"
    state = t.public_state()
    assert state["cycle_id"] != first
    assert state["start_kind"] == "new_operation"
    assert state["symbols"] == ["BTCUSD"]
    assert extremes(t) == {
        "max_profit": 1.25, "max_profit_at": clock.iso(),
        "min_profit": 1.25, "min_profit_at": clock.iso(),
        "max_equity": 97.25, "max_equity_at": clock.iso(),
        "min_equity": 97.25, "min_equity_at": clock.iso(),
    }


def test_restart_between_flat_and_open_starts_a_new_operation():
    """23/10/2026: worker down from 22:42 to 23:35 while BTCUSD was opened."""
    storage = MemoryStorage()
    clock = Clock(datetime(2026, 10, 23, 20, 33, 18))
    worker = tracker(storage, clock)
    xau = positions(342365900, 342366013, 342366030, symbol="XAUUSD")
    worker.observe(account(-32.51, 18.30, balance=50.81), xau)
    clock.now = datetime(2026, 10, 23, 22, 36, 10)
    worker.observe(account(53.29, 104.10, balance=50.81), xau)
    clock.now = datetime(2026, 10, 23, 22, 41, 26)
    worker.observe(account(0.0, 102.80, balance=102.80), FLAT)
    xau_cycle = worker.public_state()["cycle_id"]
    assert worker.public_state()["status"] == "closed"

    # Worker stops. Withdrawal and new BTCUSD positions happen while it is down.
    clock.now = datetime(2026, 10, 23, 23, 35, 35)
    restarted = tracker(storage, clock)
    assert restarted.public_state()["status"] == "closed"  # the record survived the restart

    btc = positions(342393183, 342393185, 342393186, 342393188, 342393189, symbol="BTCUSD")
    assert restarted.observe(account(1.25, 11.25, balance=10.0), btc)["event"] == "started"
    state = restarted.public_state()
    assert state["cycle_id"] != xau_cycle
    assert state["status"] == "open" and state["open_positions"] == 5
    assert state["started_at"] == "2026-10-23T23:35:35"
    assert extremes(restarted) == {
        "max_profit": 1.25, "max_profit_at": "2026-10-23T23:35:35",
        "min_profit": 1.25, "min_profit_at": "2026-10-23T23:35:35",
        "max_equity": 11.25, "max_equity_at": "2026-10-23T23:35:35",
        "min_equity": 11.25, "min_equity_at": "2026-10-23T23:35:35",
    }
    # Later BTCUSD readings stay in the new operation.
    clock.tick()
    assert restarted.observe(account(-0.94, 9.06, balance=10.0), btc)["event"] == "continued"
    assert extremes(restarted)["min_equity"] == 9.06
    assert extremes(restarted)["max_equity"] == 11.25


def test_restart_that_never_saw_the_flat_moment_still_detects_new_positions():
    storage, clock = MemoryStorage(), Clock()
    worker = tracker(storage, clock)
    worker.observe(account(4.0, 104.0), positions(1, 2))
    assert worker.public_state()["status"] == "open"

    clock.tick(3600)  # down while 1 and 2 closed and 7 opened
    restarted = tracker(storage, clock)
    assert restarted.observe(account(0.3, 90.3), positions(7))["event"] == "started"
    state = restarted.public_state()
    assert state["start_kind"] == "new_operation"
    assert "posições anteriores foram encerradas" in state["start_reason"]
    assert extremes(restarted)["max_profit"] == 0.3


def test_restart_in_the_middle_of_an_operation_keeps_its_extremes():
    storage, clock = MemoryStorage(), Clock()
    worker = tracker(storage, clock)
    worker.observe(account(0.0, 100.0), FLAT)
    worker.observe(account(1.0, 101.0), positions(1))
    worker.observe(account(10.0, 110.0), positions(1))
    worker.observe(account(-3.0, 97.0), positions(1))
    before = worker.public_state()

    clock.tick(120)
    restarted = tracker(storage, clock)
    assert restarted.observe(account(5.0, 105.0), positions(1))["event"] == "continued"
    after = restarted.public_state()
    assert after["cycle_id"] == before["cycle_id"]
    assert after["started_at"] == before["started_at"]
    assert after["extremes"] == before["extremes"]


def test_positions_added_or_closed_inside_an_operation_never_reset_it():
    clock = Clock()
    t = tracker(MemoryStorage(), clock)
    t.observe(account(0.0, 100.0), FLAT)
    t.observe(account(1.0, 101.0), positions(1, symbol="EURUSD"))
    cycle_id = t.public_state()["cycle_id"]
    t.observe(account(8.0, 108.0), positions(1, symbol="EURUSD"))
    both = pd.DataFrame([{"ticket": 1, "symbol": "EURUSD"}, {"ticket": 2, "symbol": "GBPUSD"}])
    assert t.observe(account(6.0, 106.0), both)["event"] == "continued"
    assert t.public_state()["symbols"] == ["EURUSD", "GBPUSD"]
    assert t.observe(account(2.0, 102.0), positions(2, symbol="GBPUSD"))["event"] == "continued"
    assert t.observe(account(3.0, 103.0), positions(2, 3, symbol="GBPUSD"))["event"] == "continued"
    state = t.public_state()
    assert state["cycle_id"] == cycle_id
    assert state["extremes"]["max_profit"] == 8.0
    assert state["extremes"]["min_profit"] == 1.0


def test_spurious_flat_reading_does_not_reset_the_operation():
    clock = Clock()
    t = tracker(MemoryStorage(), clock)
    t.observe(account(0.0, 100.0), FLAT)
    t.observe(account(10.0, 110.0), positions(1, 2))
    before = t.public_state()
    assert t.observe(account(10.0, 110.0), FLAT)["event"] == "closed"
    # MT5 never reopens a closed ticket: the same tickets mean the flat read was wrong.
    assert t.observe(account(7.0, 107.0), positions(1, 2))["event"] == "reopened"
    after = t.public_state()
    assert after["cycle_id"] == before["cycle_id"]
    assert after["status"] == "open" and after["closed_at"] is None
    assert after["extremes"]["max_profit"] == 10.0
    assert after["extremes"]["min_profit"] == 7.0


def test_another_account_starts_its_own_cycle():
    clock = Clock()
    t = tracker(MemoryStorage(), clock)
    t.observe(account(5.0, 105.0, key="A"), positions(1))
    first = t.public_state()["cycle_id"]
    assert t.observe(account(-1.0, 49.0, key="B"), positions(9))["event"] == "started"
    state = t.public_state()
    assert state["cycle_id"] != first and state["start_kind"] == "account_changed"
    assert state["extremes"]["max_profit"] == -1.0
    # Flat on yet another account: nothing of the previous one is shown.
    assert t.observe(account(0.0, 70.0, key="C"), FLAT)["event"] == "account_changed"
    assert t.public_state()["status"] == "none"
    assert t.public_state()["extremes"]["max_profit"] is None


@pytest.mark.parametrize("acct, pos", [
    (None, positions(1)),
    ({"profit": 1.0, "equity": 101.0}, None),
    ({"profit": 1.0, "equity": 101.0}, pd.DataFrame([{"symbol": "XAUUSD"}])),
    ({"profit": 1.0, "equity": 101.0}, pd.DataFrame([{"ticket": None, "symbol": "XAUUSD"}])),
])
def test_unidentifiable_readings_are_skipped(acct, pos):
    storage = MemoryStorage()
    t = tracker(storage, Clock())
    assert t.observe(acct, pos)["event"] == "skipped"
    assert t.public_state()["status"] == "none"
    assert storage.saves == 0


def test_manual_reset_restarts_the_extremes_but_keeps_the_operation():
    clock = Clock()
    t = tracker(MemoryStorage(), clock)
    t.observe(account(0.0, 100.0), FLAT)
    t.observe(account(10.0, 110.0), positions(1))
    t.observe(account(-4.0, 96.0), positions(1))
    previous = t.public_state()["cycle_id"]

    clock.tick()
    state = t.reset(account(2.0, 102.0), positions(1))
    assert state["cycle_id"] != previous and state["start_kind"] == "manual_reset"
    assert state["extremes"]["max_profit"] == 2.0 and state["extremes"]["min_profit"] == 2.0
    assert state["extremes"]["max_equity"] == 102.0 and state["extremes"]["min_equity"] == 102.0
    # The positions open at the reset belong to the reset cycle: no automatic reset follows.
    assert t.observe(account(3.0, 103.0), positions(1, 2))["event"] == "continued"
    assert t.public_state()["cycle_id"] == state["cycle_id"]


def test_manual_reset_while_flat_clears_the_extremes():
    clock = Clock()
    t = tracker(MemoryStorage(), clock)
    t.observe(account(0.0, 100.0), FLAT)
    t.observe(account(10.0, 110.0), positions(1))
    t.observe(account(0.0, 110.0), FLAT)
    state = t.reset(account(0.0, 110.0), FLAT)
    assert state["status"] == "closed"
    assert state["started_at"] == state["closed_at"]
    assert all(value is None for value in state["extremes"].values())
    assert t.observe(account(0.5, 110.5), positions(2))["event"] == "started"
    assert extremes(t)["max_profit"] == 0.5


def test_reset_rejects_an_unidentifiable_reading():
    t = tracker(MemoryStorage(), Clock())
    with pytest.raises(ValueError):
        t.reset(None, FLAT)
    with pytest.raises(ValueError):
        t.reset(account(0.0, 100.0), None)


def test_failed_save_keeps_the_transition_and_retries():
    storage, clock = MemoryStorage(), Clock()
    t = tracker(storage, clock)
    t.observe(account(0.0, 100.0), FLAT)
    storage.fail_saves = True
    assert t.observe(account(1.0, 101.0), positions(1))["event"] == "started"
    assert storage.state["status"] == "none"  # the new operation is not on disk yet...
    storage.fail_saves = False
    clock.tick()
    t.observe(account(1.5, 101.5), positions(1))
    assert storage.state["status"] == "open"  # ...written on the next reading
    assert storage.state["known_tickets"] == [1]
    assert storage.state["extremes"]["max_profit"] == 1.5


def test_membership_changes_are_saved_immediately_and_extremes_are_throttled():
    storage, clock = MemoryStorage(), Clock()
    t = tracker(storage, clock, save_interval=3600.0)
    t.observe(account(1.0, 101.0), positions(1))
    assert storage.state["open_tickets"] == [1]
    saves = storage.saves
    t.observe(account(9.0, 109.0), positions(1))  # extreme only: throttled
    assert storage.saves == saves
    t.observe(account(8.0, 108.0), positions(1, 2))  # a new member: immediate
    assert storage.state["known_tickets"] == [1, 2]
    assert storage.state["extremes"]["max_profit"] == 9.0
    t.observe(account(12.0, 112.0), positions(1, 2))
    assert storage.state["extremes"]["max_profit"] == 9.0
    t.flush()  # worker shutdown
    assert storage.state["extremes"]["max_profit"] == 12.0


def test_unreadable_state_blocks_decisions_until_it_can_be_read():
    clock = Clock()
    seeded = MemoryStorage()
    first = tracker(seeded, clock)
    first.observe(account(10.0, 110.0), positions(1))
    first.observe(account(0.0, 100.0), FLAT)  # closed, member: 1

    storage = MemoryStorage(state=seeded.state)
    storage.fail_loads = 2
    t = tracker(storage, clock)  # first read fails
    assert t.observe(account(4.0, 104.0), positions(1))["event"] == "skipped"  # second read fails
    # With the record available, ticket 1 is recognised: the flat read was spurious.
    assert t.observe(account(4.0, 104.0), positions(1))["event"] == "reopened"
    assert extremes(t)["max_profit"] == 10.0


def test_schema_1_closed_file_from_the_old_detector_is_migrated():
    old_file = {"schema_version": 1, "started_at": "2026-10-23T22:41:27",
                "reason": "ciclo encerrado (todas as posições fechadas)", "tickets": [], "symbols": []}
    storage = MemoryStorage(state=old_file)
    clock = Clock(datetime(2026, 10, 23, 23, 35, 35))
    t = tracker(storage, clock)
    assert t.public_state()["status"] == "closed"
    assert t.observe(account(1.25, 11.25, balance=10.0), positions(342393183, symbol="BTCUSD"))["event"] == "started"
    assert extremes(t)["max_equity"] == 11.25
    assert storage.state["schema_version"] == 2


def test_schema_1_open_file_keeps_the_cycle_and_its_recorded_extremes():
    tickets = [342393183, 342393185, 342393186]
    storage = MemoryStorage(state={"schema_version": 1, "started_at": "2026-10-24T00:07:47",
                                   "reason": "reset manual pelo operador", "tickets": tickets, "symbols": ["BTCUSD"]})
    storage.load_profit_tracking = lambda: {
        "max_profit": 3.28, "max_profit_at": "2026-10-24T00:08:20",
        "min_profit": -32.51, "min_profit_at": "2026-10-23T20:33:18",  # before the cycle: ignored
    }
    storage.load_account_records = lambda: {
        "max_equity": 13.28, "max_equity_at": "2026-10-24T00:08:21",
        "min_equity": 11.56, "min_equity_at": "2026-10-24T00:07:50",
    }
    clock = Clock(datetime(2026, 10, 24, 0, 30, 0))
    t = tracker(storage, clock)
    assert t.public_state()["status"] == "open"
    assert t.observe(account(2.0, 12.0, balance=10.0), positions(*tickets, symbol="BTCUSD"))["event"] == "continued"
    ex = extremes(t)
    assert (ex["max_profit"], ex["max_profit_at"]) == (3.28, "2026-10-24T00:08:20")
    assert (ex["min_profit"], ex["min_profit_at"]) == (2.0, clock.iso())  # seeded: the old value predates the cycle
    assert (ex["max_equity"], ex["min_equity"]) == (13.28, 11.56)
    assert t.public_state()["started_at"] == "2026-10-24T00:07:47"


def test_state_round_trips_through_the_json_file(tmp_path, monkeypatch):
    import services.data_storage as ds
    monkeypatch.setattr(ds, "DATA_DIR", tmp_path)
    monkeypatch.setattr(ds, "OPERATION_CYCLE_FILE", tmp_path / "operation_cycle.json")
    storage = ds.DataStorage()
    assert storage.load_operation_cycle_state() is None

    clock = Clock()
    t = tracker(storage, clock)
    t.observe(account(0.0, 100.0), FLAT)
    t.observe(account(2.0, 102.0), positions(5))
    on_disk = json.loads((tmp_path / "operation_cycle.json").read_text(encoding="utf-8"))
    assert on_disk["schema_version"] == 2 and on_disk["known_tickets"] == [5]
    assert storage.load_operation_cycle()["started_at"] == on_disk["started_at"]

    restarted = tracker(ds.DataStorage(), clock)
    assert restarted.public_state()["cycle_id"] == t.public_state()["cycle_id"]


def test_state_loader_raises_instead_of_guessing_when_the_lock_is_busy(tmp_path, monkeypatch):
    import services.data_storage as ds
    monkeypatch.setattr(ds, "DATA_DIR", tmp_path)
    monkeypatch.setattr(ds, "OPERATION_CYCLE_FILE", tmp_path / "operation_cycle.json")
    (tmp_path / "operation_cycle.json").write_text('{"schema_version": 2, "status": "open"}', encoding="utf-8")

    class BusyLock:
        def __init__(self, *args, **kwargs):
            pass

        def __enter__(self):
            raise TimeoutError("busy")

        def __exit__(self, *exc):
            return False

    monkeypatch.setattr(ds, "FileLock", BusyLock)
    monkeypatch.setattr(ds.time, "sleep", lambda _seconds: None)
    with pytest.raises(TimeoutError):
        ds.DataStorage().load_operation_cycle_state()


def test_corrupt_state_file_is_treated_as_absent(tmp_path, monkeypatch):
    import services.data_storage as ds
    monkeypatch.setattr(ds, "DATA_DIR", tmp_path)
    monkeypatch.setattr(ds, "OPERATION_CYCLE_FILE", tmp_path / "operation_cycle.json")
    (tmp_path / "operation_cycle.json").write_text("{not json", encoding="utf-8")
    assert ds.DataStorage().load_operation_cycle_state() is None
