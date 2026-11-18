import pytest

from services.trade_journal_service import TradeJournalService
from services.trade_history_service import TradeHistoryService
from services.storage.sqlite_store import SQLiteStore
from tests.test_trade_journal_time import FakeStorage, ACCOUNT, _position


@pytest.mark.parametrize("comment,expected", [("ICT:idea-7", "ICT"), ("DST|signal-4", "DST"), ("prediction", None), ("", None)])
def test_journal_attributes_only_recognizable_strategy_tags(comment, expected):
    journal = TradeJournalService(FakeStorage())
    trade_id = journal.observe(ACCOUNT, [{**_position(), "comment": comment}])["opened"][0]
    assert journal.get_trade(trade_id)["source"]["strategy"] == expected


def test_configured_magic_attribution_is_persisted_in_history(tmp_path, monkeypatch):
    monkeypatch.setenv("MT5_STRATEGY_MAGIC_MAP", '{"427": "ICT"}')
    service = TradeHistoryService(None, None)
    deals = [
        {"position_id": 1, "entry": 0, "type": 0, "time": "2026-11-16T10:00:00", "magic": 427},
        {"position_id": 1, "entry": 1, "type": 1, "time": "2026-11-16T11:00:00", "comment": "Close position"},
    ]
    trade = service._build_trades(deals, ACCOUNT)[0]
    assert trade["source"]["strategy"] == "ICT"
    assert trade["source"]["attribution"] == "magic"
    store = SQLiteStore(tmp_path / "ops.sqlite")
    store.upsert_trades([trade])
    assert store.list_trades()[0]["source"] == trade["source"]
