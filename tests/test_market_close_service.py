"""Market close schedule + projected swap unit tests (no MT5)."""
from __future__ import annotations

from datetime import datetime

from services.market_close_service import (
    is_triple_swap_night,
    next_market_close,
    position_close_brief,
    swap_one_night,
    symbol_class,
)

# Wednesday 2026-11-11 21:00 server time (UTC+2 -> 19:00 UTC).
WED = datetime(2026, 11, 11, 21, 0, 0)
FRI = datetime(2026, 11, 13, 21, 0, 0)


# --------------------------------------------------------------- classification
def test_symbol_classes():
    assert symbol_class('SpotBrent') == 'oil'
    assert symbol_class('XAUUSD') == 'metal'
    assert symbol_class('BTCUSD') == 'crypto'
    assert symbol_class('US500') == 'index_us'
    assert symbol_class('GER40') == 'index_eu'
    assert symbol_class('EURUSD') == 'fx'


# ---------------------------------------------------------------------- closes
def test_next_close_daily_rollover():
    close = next_market_close('EURUSD', WED)
    assert close is not None
    # EURUSD rolls at server midnight -> 3h later from 21:00.
    assert close['close_at'] == WED.replace(hour=0, minute=0) + __import__('datetime').timedelta(days=1)
    assert close['close_in_minutes' if False else 'kind'] == 'daily'
    assert (close['close_at'] - WED).total_seconds() / 60 == 180.0


def test_next_close_weekend_friday():
    close = next_market_close('EURUSD', FRI)
    assert close is not None
    assert close['kind'] == 'weekend'


def test_crypto_never_closes():
    # Crypto é 24/7: sem fechamento (reopen 0), mas com rollover diário de swap.
    close = next_market_close('BTCUSD', WED)
    assert close is not None
    assert close['kind'] == 'rollover'
    assert close['reopen_minutes'] == 0
    assert close['close_at'] == WED.replace(hour=0, minute=0) + __import__('datetime').timedelta(days=1)
    brief = position_close_brief('BTCUSD', 'long', 1.0, {}, WED)
    assert brief['trades_24_7'] is True
    assert brief['close_kind'] == 'rollover'
    assert brief['close_in_minutes'] == 180
    # Swap com mode=0 é 0.0 (sem carry) mas o brief existe para o alerta.
    assert brief['swap_one_night']['amount'] == 0.0


def test_crypto_swap_alert_has_carry():
    # Pepperstone BTCUSD: interest_current -14%/ano, 0.01 lot ~ -0.25/noite.
    info = {'swap_mode': 5, 'swap_long': -14.0, 'swap_short': 2.0,
            'point': 0.01, 'trade_tick_size': 0.01, 'trade_tick_value': 0.01,
            'trade_contract_size': 1.0, 'currency_base': 'BTC', 'currency_profit': 'USD',
            'price': 65000.0, 'account_currency': 'USD'}
    brief = position_close_brief('BTCUSD', 'long', 0.01, info, WED)
    assert brief['trades_24_7'] is True
    assert brief['close_kind'] == 'rollover'
    assert brief['swap_one_night']['amount'] == -0.25


# ------------------------------------------------------------------------ swap
FX_INFO = {
    'swap_mode': 1,  # points
    'swap_long': -7.0,
    'swap_short': 2.0,
    'point': 0.00001,
    'trade_tick_size': 0.00001,
    'trade_tick_value': 1.0,
    'account_currency': 'USD',
    'currency_base': 'EUR',
    'currency_profit': 'USD',
    'price': 1.1,
}


def test_swap_points_mode():
    long1 = swap_one_night(FX_INFO, 'long', 1.0)
    assert long1['amount'] == -7.0  # -7 points * $1/point
    short1 = swap_one_night(FX_INFO, 'short', 1.0)
    assert short1['amount'] == 2.0
    short5 = swap_one_night(FX_INFO, 'short', 5.0)
    assert short5['amount'] == 10.0


def test_swap_disabled_mode():
    info = {**FX_INFO, 'swap_mode': 0}
    assert swap_one_night(info, 'long', 3.0)['amount'] == 0.0


def test_swap_deposit_currency_mode():
    info = {**FX_INFO, 'swap_mode': 4, 'swap_long': -3.45, 'swap_short': 1.2}
    assert swap_one_night(info, 'long', 2.0)['amount'] == -6.9
    assert swap_one_night(info, 'short', 1.0)['amount'] == 1.2


def test_swap_currency_symbol_mode_requires_base_rate():
    info = {**FX_INFO, 'swap_mode': 2, 'swap_long': -0.82}
    out = swap_one_night(info, 'long', 1.0)
    # EUR base, USD account, USD quote: 1 EUR = 1.1 USD.
    assert out['amount'] == round(-0.82 * 1.1, 2)
    # Unknown base rate -> honest unknown.
    no_rate = {**info, 'price': None}
    assert swap_one_night(no_rate, 'long', 1.0)['amount'] is None
    assert swap_one_night(no_rate, 'long', 1.0)['exact'] is False


def test_swap_unknown_mode_is_honest():
    info = {**FX_INFO, 'swap_mode': 99}
    out = swap_one_night(info, 'long', 1.0)
    assert out['amount'] is None and out['exact'] is False


# --------------------------------------------------------------------- triple
def test_triple_swap_night_wednesday():
    # The 3x night is Wed->Thu; its ROLLOVER boundary (the close) lands on
    # Thursday 00:00, so close_weekday==3 with rollover3days==3.
    assert is_triple_swap_night(3, 3) is True
    assert is_triple_swap_night(2, 3) is False
    assert is_triple_swap_night(4, 3) is False


# ---------------------------------------------------------------------- brief
def test_position_close_brief_full():
    info = {**FX_INFO, 'swap_rollover3days': 3}
    brief = position_close_brief('EURUSD', 'long', 2.0, info, WED)
    assert brief['close_in_minutes'] == 180
    assert brief['swap_one_night']['amount'] == -14.0
    # The close is Thursday 00:00; the Wed->Thu night carries 3x swap.
    assert brief['triple_swap_night'] is True
    assert brief['reopen_minutes'] == 5


# ------------------------------------------------- rollover notification dedup
def _rollover_service(offset_hours):
    """NotificationService with a stubbed MT5 clock 90 min before midnight."""
    from types import SimpleNamespace

    from services.notification_service import NotificationService

    info = SimpleNamespace(point=0.01, trade_tick_size=0.01, trade_tick_value=0.01,
                           trade_contract_size=1.0, currency_base='BTC', currency_profit='USD',
                           swap_mode=5, swap_long=-14.0, swap_short=2.0,
                           swap_rollover3days=3, visible=True)
    tick = SimpleNamespace(bid=65000.0, last=65000.0)

    class FakeMT5:
        def get_server_utc_offset_hours(self, _=None):
            return offset_hours

        def run_serialized(self, _fn, timeout=None, priority=None):
            return (info, tick)

    class FakeAlerts:
        def __init__(self):
            self.desktop = []

        def send_desktop_notification(self, title, message):
            self.desktop.append((title, message))

        def send_sound_alert(self, *a, **k):
            pass

        def send_ntfy_notification(self, *a, **k):
            pass

        def add_alert(self, *a, **k):
            pass

    class FakePositions:
        empty = False

        def __init__(self, records):
            self._records = records

        def to_dict(self, orient='records'):
            return list(self._records)

    service = object.__new__(NotificationService)
    service._mt5_service = FakeMT5()
    service._state_store = None
    service._alert_service = FakeAlerts()
    service._market_close_check_interval = 30.0
    service._last_market_close_check_time = 0.0
    service._alerted_market_close = set()
    return service, FakePositions


def _check(service, positions_cls, ticket):
    # Each call simulates a poll 30s later (the throttle interval elapsed).
    service._last_market_close_check_time = 0.0
    positions = positions_cls([{'symbol': 'BTCUSD', 'ticket': ticket,
                                'volume': 0.01, 'type': 'Sell'}])
    service._check_market_close(positions)


def test_rollover_warning_fires_once_per_ticket_and_milestone():
    """Regression: the stored dedup key had a date prefix the lookup lacked.

    Stored key was ``f'{today}|{ticket}|{close_at}|{milestone}'`` while the
    lookup used ``f'{ticket}|{close_at}|{milestone}'``, so the lookup never
    matched and the rollover warning refired on every 30s poll (observed:
    4 tickets x 15 notifications for the same 90-min milestone). The check
    and the store must use the exact same key.
    """
    from datetime import datetime, timezone

    utc_now = datetime.now(timezone.utc).replace(tzinfo=None)
    target = utc_now.replace(hour=22, minute=30, second=0, microsecond=0)
    offset = (target - utc_now).total_seconds() / 3600.0
    service, positions_cls = _rollover_service(offset)

    _check(service, positions_cls, 353540753)
    assert len(service._alert_service.desktop) == 1
    assert 'rollover em 1h30' in service._alert_service.desktop[0][1]

    # Same ticket, same milestone, next polls: silent.
    _check(service, positions_cls, 353540753)
    _check(service, positions_cls, 353540753)
    assert len(service._alert_service.desktop) == 1

    # A different ticket is not over-suppressed.
    _check(service, positions_cls, 353540884)
    assert len(service._alert_service.desktop) == 2


def test_unknown_positions_reading_does_not_clear_rollover_dedup():
    """A transient MT5 timeout (positions=None) must not refire the warning.

    The caller passes None when the account read fails; clearing the dedup
    set on None wiped the memory of already-sent warnings, so the next good
    poll refired (observed live: one extra rollover warning right after an
    ``account_info timed out`` cycle). Only a confirmed-flat snapshot may
    clear the dedup memory.
    """
    from datetime import datetime, timezone

    utc_now = datetime.now(timezone.utc).replace(tzinfo=None)
    target = utc_now.replace(hour=22, minute=30, second=0, microsecond=0)
    offset = (target - utc_now).total_seconds() / 3600.0
    service, positions_cls = _rollover_service(offset)

    _check(service, positions_cls, 353540753)
    assert len(service._alert_service.desktop) == 1

    # Unknown reading: silent and dedup memory preserved.
    service._last_market_close_check_time = 0.0
    service._check_market_close(None)
    assert len(service._alert_service.desktop) == 1
    assert service._alerted_market_close

    # Next good poll: still silent (no refire after the hiccup).
    _check(service, positions_cls, 353540753)
    assert len(service._alert_service.desktop) == 1

    # Confirmed flat re-arms: after an empty snapshot the same ticket fires.
    class EmptyPositions:
        empty = True

        def to_dict(self, orient='records'):
            return []

    service._last_market_close_check_time = 0.0
    service._check_market_close(EmptyPositions())
    assert not service._alerted_market_close
    _check(service, positions_cls, 353540753)
    assert len(service._alert_service.desktop) == 2
