from types import SimpleNamespace as NS

import pytest
import services.mt5_service as module
from services.tp_calculator import calculate_aggregate_take_profit


def test_aggregate_tp_scales_operational_buffer_by_observed_ratio():
    result = calculate_aggregate_take_profit([{
        'ticket': 10, 'symbol': 'TEST', 'type': 'Buy', 'volume': 1,
        'price_open': 10.0, 'price_current': 11.0, 'profit': 10.0,
        'swap': 0.0, 'tick_size': 0.01, 'tick_value': 1.0, 'digits': 2,
    }], 20.0)
    assert result['target_profit'] == 20.0
    assert result['protected_target_profit'] == pytest.approx(20.12727272727273)
    assert result['remaining_profit'] == pytest.approx(10.12727272727273)


def test_aggregate_tp_reproduces_observed_22_target_shortfall_ratio():
    result = calculate_aggregate_take_profit([], 22.0)
    assert result['protected_target_profit'] == pytest.approx(22.14)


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
        assert sent[0]['tp'] == 12.01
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
