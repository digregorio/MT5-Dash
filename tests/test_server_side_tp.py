import json
from types import SimpleNamespace as NS

import pytest
import services.mt5_service as module
from services.tp_calculator import calculate_aggregate_take_profit


def test_aggregate_tp_uses_zero_default_execution_margin():
    result = calculate_aggregate_take_profit([{
        'ticket': 10, 'symbol': 'TEST', 'type': 'Buy', 'volume': 1,
        'price_open': 10.0, 'price_current': 11.0, 'profit': 10.0,
        'swap': 0.0, 'tick_size': 0.01, 'tick_value': 1.0, 'digits': 2,
    }], 20.0)
    assert result['target_profit'] == 20.0
    assert result['protected_target_profit'] == pytest.approx(20.0)
    assert result['remaining_profit'] == pytest.approx(10.0)


def test_empty_positions_keep_target_with_zero_margin():
    result = calculate_aggregate_take_profit([], 22.0)
    assert result['protected_target_profit'] == pytest.approx(22.0)


def test_zero_execution_margin_projects_requested_target():
    result = calculate_aggregate_take_profit([{
        'ticket': 10, 'symbol': 'TEST', 'type': 'Buy', 'volume': 1,
        'price_open': 10.0, 'price_current': 11.0, 'profit': 10.0,
        'swap': 0.0, 'tick_size': 0.01, 'tick_value': 1.0, 'digits': 2,
    }], 20.0)

    assert result['protected_target_profit'] == 20.0
    assert result['projected_total'] == pytest.approx(20.0, abs=0.01)


def test_install_aggregate_tp_writes_and_confirms_server_levels(monkeypatch):
    positions = [NS(ticket=10, symbol='TEST', type=0, volume=1, price_open=10.0,
                    price_current=11.0, profit=10.0, swap=0.0, sl=0.0, tp=0.0)]
    sent = []
    monkeypatch.setattr(module.mt5, 'positions_get', lambda: tuple(positions))
    monkeypatch.setattr(module.mt5, 'symbol_info', lambda symbol: NS(
        trade_tick_size=0.01, trade_tick_value=1.0, trade_tick_value_profit=1.0,
        trade_tick_value_loss=1.0, digits=2))
    monkeypatch.setattr(module.mt5, 'order_check', lambda request: NS(retcode=0))

    def send(request):
        sent.append(request)
        positions[0].tp = request['tp']
        return NS(retcode=module.mt5.TRADE_RETCODE_DONE)

    monkeypatch.setattr(module.mt5, 'order_send', send)
    service = module.MT5Service()
    try:
        result = service.install_aggregate_take_profit(20.0)
        assert result['confirmed'] is True
        assert sent[0]['action'] == module.mt5.TRADE_ACTION_SLTP
        assert sent[0]['position'] == 10
        assert sent[0]['tp'] == 12.0
    finally:
        service._mt5_owner_stop.set()
        service._mt5_owner_thread.join(2)


def test_install_skips_tp_within_deadband(monkeypatch):
    """Broker spam guard: a TP already within the deadband of the computed
    target must not be re-sent (jitter around the ideal price used to
    generate thousands of modifications/day)."""
    positions = [NS(ticket=10, symbol='TEST', type=0, volume=1, price_open=10.0,
                    price_current=11.0, profit=10.0, swap=0.0, sl=0.0, tp=12.05)]
    sent = []
    monkeypatch.setattr(module.mt5, 'positions_get', lambda: tuple(positions))
    monkeypatch.setattr(module.mt5, 'symbol_info', lambda symbol: NS(
        trade_tick_size=0.01, trade_tick_value=1.0, trade_tick_value_profit=1.0,
        trade_tick_value_loss=1.0, digits=2))
    monkeypatch.setattr(module.mt5, 'order_check', lambda request: NS(retcode=0))
    monkeypatch.setattr(module.mt5, 'order_send', lambda request: sent.append(request))
    service = module.MT5Service()
    try:
        result = service.install_aggregate_take_profit(20.0)
        assert result['success'] is True and result['confirmed'] is True
        assert result['installed'] == 0
        assert sent == []
    finally:
        service._mt5_owner_stop.set()
        service._mt5_owner_thread.join(2)


def test_install_aggregate_tp_rejects_invalid_calculation(monkeypatch):
    positions = [NS(ticket=10, symbol='TEST', type=0, volume=1, price_open=10.0,
                    price_current=11.0, profit=10.0, swap=0.0, sl=0.0, tp=0.0)]
    sent = []
    monkeypatch.setattr(module.mt5, 'positions_get', lambda: tuple(positions))
    monkeypatch.setattr(module.mt5, 'symbol_info', lambda symbol: NS(
        trade_tick_size=None, trade_tick_value=None, digits=2))
    monkeypatch.setattr(module.mt5, 'order_send', lambda request: sent.append(request))
    service = module.MT5Service()
    try:
        result = service.install_aggregate_take_profit(20.0)
        assert result['success'] is False
        assert not sent
    finally:
        service._mt5_owner_stop.set()
        service._mt5_owner_thread.join(2)


def test_install_aggregate_tp_converts_currency_once_per_symbol(monkeypatch):
    """Conversão cambial é por símbolo: 28 posições do mesmo ativo custam
    1 projeção, não 28 (N+1 de MT5)."""
    import itertools

    calls = {"account_info": 0, "order_calc_profit": 0, "symbol_info": 0}

    def counted(name, fn):
        def wrapper(*args, **kwargs):
            calls[name] += 1
            return fn(*args, **kwargs)
        return wrapper

    positions = [NS(ticket=i, symbol='HK50Cash', type=0, volume=.1,
                    price_open=23500., price_current=23500., profit=0.,
                    swap=0., sl=0., tp=0.) for i in range(1, 29)]
    monkeypatch.setattr(module.mt5, 'positions_get', lambda: tuple(positions))
    monkeypatch.setattr(module.mt5, 'account_info', counted('account_info',
        lambda: NS(currency='USD')))
    info = NS(trade_tick_size=1., trade_tick_value=1., trade_tick_value_profit=1.,
              trade_tick_value_loss=1., digits=0, currency_profit='HKD',
              trade_calc_mode=2, volume_min=.1, volume_max=100)
    monkeypatch.setattr(module.mt5, 'symbol_info', counted('symbol_info',
        lambda symbol: info))
    monkeypatch.setattr(module.mt5, 'order_calc_profit', counted('order_calc_profit',
        lambda side, symbol, volume, start, end: round((end - start) * volume * .1275, 2)))
    monkeypatch.setattr(module.mt5, 'order_check', lambda request: NS(retcode=0))

    def send(request):
        for p in positions:
            if p.ticket == request['position']:
                p.tp = request['tp']
        return NS(retcode=module.mt5.TRADE_RETCODE_DONE)

    monkeypatch.setattr(module.mt5, 'order_send', send)
    service = module.MT5Service()
    try:
        result = service.install_aggregate_take_profit(2.)
        assert result['confirmed'] is True
        assert calls['order_calc_profit'] <= 2, (
            f"uma projeção por direção no máximo; obtido {calls['order_calc_profit']}")
        assert calls['account_info'] <= 1, (
            f"account_info uma vez por instalação; obtido {calls['account_info']}")
    finally:
        service._mt5_owner_stop.set()
        service._mt5_owner_thread.join(2)


@pytest.mark.parametrize('native_available', [True, False])
@pytest.mark.parametrize('side,expected_tp', [(0, 23657.), (1, 23343.)])
def test_foreign_cfd_at_entry_converts_currency_before_install(monkeypatch, native_available, side, expected_tp):
    positions = [NS(ticket=10, symbol='HK50Cash', type=side, volume=.1,
                    price_open=23500., price_current=23500., profit=0.,
                    swap=0., sl=0., tp=0.)]
    monkeypatch.setattr(module.mt5, 'positions_get', lambda: tuple(positions))
    monkeypatch.setattr(module.mt5, 'account_info', lambda: NS(currency='USD'))
    monkeypatch.setattr(module.mt5, 'symbol_info', lambda symbol: NS(
        trade_tick_size=1., trade_tick_value=1., trade_tick_value_profit=1.,
        trade_tick_value_loss=1., digits=0, currency_profit='HKD',
        trade_calc_mode=2, volume_min=.1, volume_max=100))
    # Native projection returns USD; metadata contains HKD.
    monkeypatch.setattr(module.mt5, 'order_calc_profit',
                        lambda side, symbol, volume, start, end:
                        round((end-start)*(1 if side == 0 else -1)*volume*.1275, 2) if native_available else None)
    monkeypatch.setattr(module.mt5, 'order_check', lambda request: NS(retcode=0))
    sent = []

    def send(request):
        sent.append(request)
        positions[0].tp = request['tp']
        return NS(retcode=module.mt5.TRADE_RETCODE_DONE)

    monkeypatch.setattr(module.mt5, 'order_send', send)
    service = module.MT5Service()
    try:
        result = service.install_aggregate_take_profit(2.)
        if native_available:
            assert result['confirmed'] is True
            assert positions[0].tp == expected_tp
            assert abs(positions[0].tp - 23500.)*.1*.1275 == pytest.approx(2.00175)
        else:
            assert result['success'] is False
            assert not sent
    finally:
        service._mt5_owner_stop.set()
        service._mt5_owner_thread.join(2)


def test_probe_volume_independent_of_position_size(monkeypatch):
    """BAIXA-2: a 0.01-lot position must still get a valid native sensitivity —
    the probe projects at a larger volume, so cent rounding can't return zero."""
    info = NS(trade_tick_size=1., trade_tick_value=1., trade_tick_value_profit=1.,
              trade_tick_value_loss=1., digits=0, currency_profit='HKD',
              trade_calc_mode=2, volume_min=0.01, volume_max=100)
    pos = NS(symbol='HK50Cash', type=0, volume=0.01, price_current=23500.)
    monkeypatch.setattr(module.mt5, 'account_info', lambda: NS(currency='USD'))
    monkeypatch.setattr(module.mt5, 'order_calc_profit',
                        lambda side, symbol, volume, start, end: round((end - start) * volume * .1275, 2))

    big = module._account_currency_sensitivity(NS(symbol='HK50Cash', type=0, volume=10., price_current=23500.),
                                               info, account=NS(currency='USD'))
    tiny = module._account_currency_sensitivity(pos, info, account=NS(currency='USD'))
    # Both valid (not the required-only fail-closed marker).
    assert tiny.get('account_sensitivity_profit'), f"tiny lot lost its sensitivity: {tiny}"
    # Per-lot sensitivity is identical; the position value scales by volume.
    assert tiny['account_sensitivity_profit'] == pytest.approx(big['account_sensitivity_profit'] * 0.01 / 10.0)


def test_get_positions_records_have_no_nan_sensitivity(monkeypatch):
    """Regression 2026-12-11: mixing a same-currency position (BTCUSD, no
    sensitivity keys) with a foreign-currency one made the DataFrame fill the
    missing sensitivity columns with NaN; the worker then wrote literal NaN
    into snapshot.json and API endpoints embedding positions 500'd."""
    buy = module.mt5.ORDER_TYPE_BUY

    def pos(ticket, symbol):
        return NS(ticket=ticket, identifier=ticket, symbol=symbol, type=buy,
                  volume=0.05, price_open=100.0, price_current=100.0, profit=0.0,
                  swap=0.0, comment='', sl=0.0, tp=0.0, time=1797000000,
                  time_update=1797000000, magic=0)

    infos = {
        # Profit currency == account currency: sensitivity helper returns {}.
        'BTCUSD': NS(trade_tick_size=0.01, trade_tick_value=1.0,
                     trade_tick_value_profit=1.0, trade_tick_value_loss=1.0,
                     digits=2, currency_profit='USD'),
        # Foreign currency with no projection: required-only marker.
        'HK50Cash': NS(trade_tick_size=1.0, trade_tick_value=1.0,
                       trade_tick_value_profit=1.0, trade_tick_value_loss=1.0,
                       digits=0, currency_profit='HKD', volume_min=0.1,
                       volume_max=100),
    }
    monkeypatch.setattr(module.mt5, 'positions_get',
                        lambda symbol=None: (pos(1, 'BTCUSD'), pos(2, 'HK50Cash')))
    monkeypatch.setattr(module.mt5, 'account_info', lambda: NS(currency='USD'))
    monkeypatch.setattr(module.mt5, 'symbol_info', lambda symbol: infos[symbol])
    monkeypatch.setattr(module.mt5, 'order_calc_profit',
                        lambda side, symbol, volume, start, end: None)
    service = module.MT5Service()
    try:
        service.connected = True
        frame = service.get_positions(force_refresh=True)
        records = frame.to_dict(orient='records')
        by_symbol = {row['symbol']: row for row in records}
        assert by_symbol['BTCUSD']['account_sensitivity_required'] is None
        assert by_symbol['BTCUSD']['account_sensitivity_profit'] is None
        assert by_symbol['HK50Cash']['account_sensitivity_required'] is True
        assert by_symbol['HK50Cash']['account_sensitivity_profit'] is None
        # The exact downstream failure: strict JSON encoding must not raise
        # (bridge serializes with default=str for the Timestamp cells).
        json.dumps(records, allow_nan=False, default=str)
    finally:
        service._mt5_owner_stop.set()
        service._mt5_owner_thread.join(2)
