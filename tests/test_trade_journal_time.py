"""Journal clock basis: entry and exit must live on one clock.

Three renderings of the same instant reach the journal:

* a raw MT5 epoch (``pos.time`` / ``deal.time``, surfaced as ``time_epoch``):
  the broker *server* wall clock written as if it were UTC;
* ``MT5Service.get_positions`` -> ``datetime.fromtimestamp(pos.time)``: that
  epoch read through the *host* clock, i.e. ``server clock + host offset``;
* ``TradeHistoryService._deal_dict`` -> ``server_time_from_epoch``: the server
  wall clock with no host shift.

Mixing them produced a phantom offset equal to the machine's UTC offset, so 84%
of the store carried ``exit.time < entry.time`` and every duration / session /
period bucket built from it was wrong.

Contract pinned here:

* ``entry.time`` / ``exit.time`` are the broker **server clock** (what the
  operator reads in the terminal);
* ``entry.time_utc`` / ``exit.time_utc`` are the true UTC instants, rendered
  with an explicit ``+00:00`` (same shape as the ``trades`` store);
* ``duration_seconds`` is computed from the UTC pair, never from mixed clocks.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from services.trade_journal_service import TradeJournalService

UTC = timezone.utc

# Broker server clock is UTC+2; this host renders at UTC+1 — the exact pair
# that produced the 1h inversion across 84% of the journal.
SERVER_OFFSET = 2.0
HOST_OFFSET = 1.0

ENTRY_UTC = datetime(2026, 11, 4, 1, 12, 17, tzinfo=UTC)
EXIT_UTC = datetime(2026, 11, 4, 2, 12, 17, tzinfo=UTC)
ENTRY_SERVER = (ENTRY_UTC + timedelta(hours=SERVER_OFFSET)).replace(tzinfo=None)
EXIT_SERVER = (EXIT_UTC + timedelta(hours=SERVER_OFFSET)).replace(tzinfo=None)


def _stamp(moment: datetime) -> str:
    """Server-clock ISO string (naive, the shape the terminal shows)."""
    return moment.replace(tzinfo=None).isoformat(timespec="seconds")


def _utc_stamp(moment: datetime) -> str:
    """UTC ISO string with the explicit offset the trade store uses."""
    return moment.astimezone(UTC).isoformat(timespec="seconds")


def _server_epoch(server_naive: datetime) -> float:
    """MT5 stores the server wall clock as if it were UTC."""
    return server_naive.replace(tzinfo=UTC).timestamp()


def _host_render(server_naive: datetime) -> datetime:
    """What ``datetime.fromtimestamp(pos.time)`` returns on this host."""
    return (server_naive + timedelta(hours=HOST_OFFSET)).replace(tzinfo=None)


def _host_now(server_naive: datetime) -> datetime:
    """What ``datetime.now()`` returns when the server clock reads ``server_naive``."""
    return (server_naive - timedelta(hours=SERVER_OFFSET - HOST_OFFSET)).replace(tzinfo=None)


class FakeStorage:
    def __init__(self, payload=None):
        self.payload = payload if payload is not None else {"schema_version": 1, "trades": []}
        self.saved = []

    def load_trade_journal(self):
        return self.payload

    def save_trade_journal(self, data):
        self.saved.append(data)
        self.payload = data


def test_legacy_open_entry_is_normalized_before_finalization():
    journal = _service()
    _open(journal, _position())
    legacy = journal.get_trade("position:1001")
    legacy["entry"].pop("time_utc")
    legacy["entry"].pop("time_source", None)
    legacy["entry"]["time"] = _stamp(_host_render(ENTRY_SERVER))
    journal = TradeJournalService(FakeStorage({"trades": [legacy]}), server_offset_hours=2, host_utc_offset_hours=1)
    close_server = ENTRY_SERVER + timedelta(minutes=10)
    _close(journal, [_deal(server_naive=close_server)], server_naive=close_server)
    result = journal.get_trade("position:1001")
    assert result["duration_seconds"] == 600
    assert result["entry"]["time_utc"] == "2026-11-04T01:12:17+00:00"


def _position(*, server_naive=ENTRY_SERVER, ticket=1001, with_epoch=True):
    item = {
        "ticket": ticket,
        "position_id": ticket,
        "symbol": "XAUUSD",
        "type": "Buy",
        "volume": 1.0,
        "price_open": 4000.0,
        "price_current": 4000.0,
        "profit": 0.0,
        "swap": 0.0,
        "magic": 0,
        "comment": "",
        # mt5_service renders the server clock through the host clock.
        "time": _host_render(server_naive),
    }
    if with_epoch:
        item["time_epoch"] = _server_epoch(server_naive)
    return item


def _deal(*, server_naive=EXIT_SERVER, ticket=900, entry=1, profit=10.0, with_epoch=True):
    item = {
        "ticket": ticket,
        "order": 500,
        "position_id": 1001,
        # _deal_dict emits the server clock, no host shift.
        "time": _stamp(server_naive),
        "type": 1,
        "entry": entry,
        "volume": 1.0,
        "price": 4010.0,
        "profit": profit,
        "commission": 0.0,
        "swap": 0.0,
        "fee": 0.0,
        "symbol": "XAUUSD",
        "comment": "",
        "magic": 0,
    }
    if with_epoch:
        item["time_epoch"] = _server_epoch(server_naive)
    return item


ACCOUNT = {"login": 1, "server": "Broker-Live", "balance": 1000.0, "equity": 1000.0}


def _service(**kwargs):
    kwargs.setdefault("server_offset_hours", SERVER_OFFSET)
    kwargs.setdefault("host_utc_offset_hours", HOST_OFFSET)
    storage = kwargs.pop("storage", None) or FakeStorage()
    return TradeJournalService(storage, **kwargs)


def _open(service, position=None):
    service.observe(ACCOUNT, [position or _position()], observed_at=_host_now(ENTRY_SERVER))


def _close(service, deals, *, server_naive=EXIT_SERVER):
    service.observe(
        ACCOUNT,
        [],
        observed_at=_host_now(server_naive),
        close_deals={1001: {"deals": deals}} if deals else {},
    )


def test_opening_deal_alone_does_not_supply_realized_profit_or_close_clock():
    service = _service()
    _open(service, {**_position(), "profit": 17.0})
    _close(service, [_deal(server_naive=ENTRY_SERVER, entry=0, profit=0)])
    record = service.get_trade("position:1001")
    assert record["exit"]["time"] == _stamp(EXIT_SERVER)
    assert record["exit"]["time_source"] == "observation"
    assert record["result"]["net_profit"] == 17.0
    assert record["result"]["data_source"] == "position_snapshot"


def test_reappearing_position_keeps_one_identity_and_previous_close_evidence():
    service = _service()
    _open(service)
    _close(service, [])
    previous = service.get_trade("position:1001")
    service.observe(ACCOUNT, [_position()], observed_at=_host_now(EXIT_SERVER + timedelta(seconds=1)))
    rows = service.list_trades()
    assert len(rows) == 1
    assert rows[0]["status"] == "open"
    assert rows[0]["superseded_records"][0] == previous
    assert rows[0]["reconciliation_reason"] == "position_reobserved"


def test_reload_consolidates_duplicate_ids_without_discarding_evidence():
    from copy import deepcopy
    service = _service()
    _open(service)
    active = service.get_trade("position:1001")
    _close(service, [])
    closed = service.get_trade("position:1001")
    payload = {"trades": [closed, active]}
    before = deepcopy(payload)
    storage = FakeStorage(payload)
    restored = _service(storage=storage)
    restored.flush()
    assert len(storage.payload["trades"]) == 1
    assert restored.get_trade(active["trade_id"])["status"] == "open"
    assert storage.payload["trades"][0]["superseded_records"] == [closed]
    assert payload == before


def test_entry_is_stored_on_the_server_clock_with_a_utc_companion():
    service = _service()
    _open(service)
    entry = service.get_trade("position:1001")["entry"]

    assert entry["time"] == _stamp(ENTRY_SERVER)
    assert entry["time_utc"] == _utc_stamp(ENTRY_UTC)
    assert entry["server_utc_offset_hours"] == SERVER_OFFSET
    assert entry["time_source"] == "epoch"


def test_entry_and_exit_share_one_clock():
    service = _service()
    _open(service)
    _close(service, [_deal(entry=0, profit=0.0), _deal()])
    record = service.get_trade("position:1001")

    assert record["entry"]["time"] == _stamp(ENTRY_SERVER)
    assert record["exit"]["time"] == _stamp(EXIT_SERVER)
    assert record["entry_time_utc"] == _utc_stamp(ENTRY_UTC)
    assert record["exit_time_utc"] == _utc_stamp(EXIT_UTC)
    assert record["exit"]["time"] > record["entry"]["time"]
    assert record["duration_seconds"] == pytest.approx(3600.0)
    assert record["duration_source"] == "deals"


def test_estimated_exit_lands_on_the_server_clock():
    service = _service()
    _open(service)
    observed = ENTRY_SERVER + timedelta(minutes=45)
    _close(service, [], server_naive=observed)
    record = service.get_trade("position:1001")

    assert record["exit"]["time"] == _stamp(observed)
    assert record["exit_time_utc"] == _utc_stamp(ENTRY_UTC + timedelta(minutes=45))
    assert record["duration_seconds"] == pytest.approx(2700.0)
    assert record["duration_source"] == "estimated"
    assert record["exit"]["time_source"] == "observation"


def test_a_stale_rendered_string_never_beats_the_deal_epoch():
    service = _service()
    _open(service)
    deal = _deal()
    deal["time"] = "1999-01-01T00:00:00"
    _close(service, [deal])

    assert service.get_trade("position:1001")["exit_time_utc"] == _utc_stamp(EXIT_UTC)


def test_a_deal_without_an_epoch_is_read_as_server_clock():
    service = _service()
    _open(service)
    _close(service, [_deal(with_epoch=False)])

    record = service.get_trade("position:1001")
    assert record["exit_time_utc"] == _utc_stamp(EXIT_UTC)
    assert record["exit"]["time_source"] == "deals"


def test_a_position_without_an_epoch_falls_back_to_the_host_rendering():
    service = _service()
    _open(service, _position(with_epoch=False))
    entry = service.get_trade("position:1001")["entry"]

    # ``time`` is the server clock read through the host clock: undoing the host
    # shift recovers the terminal reading exactly.
    assert entry["time"] == _stamp(ENTRY_SERVER)
    assert entry["time_utc"] == _utc_stamp(ENTRY_UTC)
    assert entry["time_source"] == "rendered"


def test_offset_provider_wins_over_the_static_offset():
    service = _service(server_offset_hours=None, offset_provider=lambda: 3.0)
    _open(service, _position(with_epoch=False))
    entry = service.get_trade("position:1001")["entry"]

    # The server clock never moves (it is what the terminal shows); only the UTC
    # companion moves when the broker offset is re-measured as +3h.
    assert entry["server_utc_offset_hours"] == 3.0
    assert entry["time"] == _stamp(ENTRY_SERVER)
    assert entry["time_utc"] == _utc_stamp(ENTRY_UTC - timedelta(hours=1))


def test_session_labels_follow_the_server_clock():
    # Server 08:30 sits between the Asia close (08:00) and the London open
    # (09:00) -> off_hours. The host rendering (09:30) would say London.
    server_naive = datetime(2026, 11, 4, 8, 30, 0)
    service = _service()
    _open(service, _position(server_naive=server_naive))
    record = service.get_trade("position:1001")

    assert record["entry_session"] == "off_hours"
    assert record["entry_killzone"] is None


def test_a_deal_earlier_than_the_entry_never_produces_a_negative_duration():
    service = _service()
    _open(service)
    # Clock skew on the broker side: the fill stamps before the entry we saw.
    _close(service, [_deal(server_naive=ENTRY_SERVER - timedelta(minutes=5))])
    record = service.get_trade("position:1001")

    assert record["duration_seconds"] == 0.0


def test_clock_fields_survive_a_restart():
    storage = FakeStorage()
    service = _service(storage=storage)
    _open(service)
    service.flush()

    reloaded = _service(storage=storage)
    entry = reloaded.get_trade("position:1001")["entry"]
    assert entry["time"] == _stamp(ENTRY_SERVER)
    assert entry["time_utc"] == _utc_stamp(ENTRY_UTC)
