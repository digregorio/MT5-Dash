"""Journal identities must join history without crossing account boundaries."""
from datetime import datetime

from services.trade_journal_service import TradeJournalService
from services.instrument_identity import account_identity
from tests.test_trade_journal_time import FakeStorage, _position


ACCOUNT = {"login": 1, "server": "Broker-Live"}
OTHER = {"login": 2, "server": "Broker-Live"}


def test_identity_uses_account_and_position_identifier_not_ticket():
    service = TradeJournalService(FakeStorage())
    position = {**_position(ticket=9001), "position_id": 1001}
    result = service.observe(ACCOUNT, [position])
    expected = f"{account_identity(ACCOUNT)['account_key']}:position:1001"
    assert result["opened"] == [expected]
    assert service.get_trade(expected)["ticket"] == 9001


def test_account_switch_does_not_close_or_overwrite_other_accounts_position():
    storage = FakeStorage()
    service = TradeJournalService(storage)
    first = service.observe(ACCOUNT, [_position()])["opened"][0]
    second = service.observe(OTHER, [_position()])["opened"][0]
    service.observe(OTHER, [])
    assert first != second
    assert service.get_trade(first)["status"] == "open"
    assert service.get_trade(second)["status"] == "closed"


def test_legacy_record_rekeys_on_load_without_losing_observations():
    storage = FakeStorage()
    original = TradeJournalService(storage)
    original.observe(ACCOUNT, [_position()], observed_at=datetime(2026, 11, 4, 2, 12, 17))
    original.flush()
    storage.payload["trades"][0]["trade_id"] = "position:1001"
    observations = storage.payload["trades"][0]["observations"]
    reloaded = TradeJournalService(storage)
    expected = f"{account_identity(ACCOUNT)['account_key']}:position:1001"
    assert reloaded.open_trade_ids() == {expected}
    assert reloaded.get_trade(expected)["observations"] == observations
    assert reloaded.get_trade("position:1001")["trade_id"] == expected


def test_legacy_lookup_refuses_an_ambiguous_ticket_across_accounts():
    service = TradeJournalService(FakeStorage())
    service.observe(ACCOUNT, [_position()])
    service.observe(OTHER, [_position()])
    assert service.get_trade("position:1001") is None


def test_notification_does_not_fetch_close_deals_for_still_open_canonical_id():
    import pandas as pd
    from services.notification_service import NotificationService

    journal = TradeJournalService(FakeStorage())
    journal.observe(ACCOUNT, [_position()])
    notifications = NotificationService.__new__(NotificationService)
    notifications._trade_journal = journal
    notifications._mt5_service = None

    def load(closed_ids):
        assert closed_ids == set()
        return {}

    notifications._load_trade_close_deals = load
    result = notifications._update_trade_journal(ACCOUNT, pd.DataFrame([_position()]))
    assert result["closed_count"] == 0
