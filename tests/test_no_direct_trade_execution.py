from types import SimpleNamespace

from services.smart_money_automation.executor import TradeExecutor


def test_trade_proposal_cannot_send_an_order(monkeypatch):
    import MetaTrader5 as mt5

    def unexpected_send(*args, **kwargs):
        raise AssertionError('A proposal must never send an order')

    monkeypatch.setattr(mt5, 'order_send', unexpected_send)
    executor = TradeExecutor(SimpleNamespace(connected=True))
    executor.auto_execution_enabled = True
    result = executor.execute_trade_suggestion(SimpleNamespace(
        symbol='TEST', action='BUY', entry_price=10, stop_loss=9, take_profit=12,
    ))
    assert result['success'] is False
    assert result['executed'] is False
    assert result['error'].startswith('AUTO_EXECUTION_DISABLED:')
    assert result['proposal']['symbol'] == 'TEST'
    assert executor.tracked_positions == {}
