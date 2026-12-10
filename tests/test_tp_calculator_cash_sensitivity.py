"""Regression: HK50Cash HKD tick metadata was treated as USD on losing trades."""
import pytest

from services.tp_calculator import calculate_aggregate_take_profit


@pytest.mark.parametrize('side,entry,current,expected_tp', [
    ('Buy', 10100.0, 10000.0, 10301.0),
    ('Sell', 9900.0, 10000.0, 9699.0),
])
def test_losing_trade_tp_reaches_cash_target_despite_foreign_tick_value(side, entry, current, expected_tp):
    # Actual account-currency sensitivity is $0.01/point; metadata implies $0.1.
    position = dict(ticket=1, symbol='HK50Cash', type=side, volume=0.1,
                    price_open=entry, price_current=current, profit=-1.0,
                    swap=0.0, tick_size=1.0, tick_value=1.0, digits=0)
    result = calculate_aggregate_take_profit([position], 2.0)
    row = result['positions'][0]
    assert result['valid']
    assert row['recommended_tp'] == expected_tp
    direction = 1 if side == 'Buy' else -1
    actual_profit = direction * (row['recommended_tp'] - entry) * 0.01
    assert actual_profit == pytest.approx(2.01)


@pytest.mark.parametrize('current,profit', [(110.0, 10.0), (90.0, -10.0)])
def test_swap_is_cash_offset_not_price_sensitivity(current, profit):
    position = dict(ticket=1, symbol='TEST', type='Buy', volume=1,
                    price_open=100.0, price_current=current, profit=profit,
                    swap=-5.0, tick_size=0.01, tick_value=0.1, digits=2)
    result = calculate_aggregate_take_profit([position], 20.0)
    row = result['positions'][0]
    assert result['valid']
    assert row['profit_per_price'] == 1.0
    # $1/point: a price of 125.13 yields $25.13 gross less $5 swap.
    assert row['recommended_tp'] == 125.13
    assert row['recommended_tp'] - 100.0 - 5.0 == pytest.approx(20.13)


def test_hk50_incident_28_losing_buys_reach_equity_target():
    # Snapshot 2026-11-17 03:18:19 UTC, balance $125.85, target ex-credit $161.
    entries_and_profit = [
        (23574, -.29), (23575, -.31), (23575, -.31), (23574, -.29),
        (23575, -.31), (23574, -.29), (23603, -.66), (23598, -.60),
        (23601, -.64), (23601, -.64), (23603, -.66), (23601, -.64),
        (23600, -.62), (23603, -.66), (23602, -.65), (23601, -.64),
        (23603, -.66), (23602, -.65), (23578, -.34), (23578, -.34),
        (23578, -.34), (23579, -.36), (23579, -.36), (23578, -.34),
        (23578, -.34), (23577, -.33), (23577, -.33), (23577, -.33),
    ]
    positions = [dict(ticket=i+1, symbol='HK50Cash', type='Buy', volume=.1,
                      price_open=entry, price_current=23551, profit=profit,
                      swap=0, tick_size=1, tick_value=1, digits=0)
                 for i, (entry, profit) in enumerate(entries_and_profit)]
    result = calculate_aggregate_take_profit(positions, 35.15)
    assert result['valid']
    assert {row['recommended_tp'] for row in result['positions']} == {23687.0}
    # Independently estimate with the account-currency P/L in the snapshot.
    cash_at_tp = sum(profit + (23687 - 23551) * profit / (23551 - entry)
                     for entry, profit in entries_and_profit)
    assert 161.0 <= 125.85 + cash_at_tp <= 161.5


def test_flat_foreign_cfd_uses_converted_sensitivity():
    position = dict(ticket=1, symbol='HK50Cash', type='Buy', volume=.1,
                    price_open=23500, price_current=23500, profit=0,
                    swap=0, tick_size=1, tick_value=1, digits=0,
                    account_sensitivity_required=True,
                    account_sensitivity_profit=.01275, account_sensitivity_loss=.01276)
    result = calculate_aggregate_take_profit([position], 2.0)
    assert result['valid']
    assert result['positions'][0]['recommended_tp'] == 23658
    assert result['positions'][0]['ratio_source'] == 'mt5_account_currency'


def test_missing_foreign_cfd_conversion_invalidates_whole_basket():
    positions = [
        dict(ticket=1, symbol='HK50Cash', type='Buy', volume=.1,
             price_open=23500, price_current=23500, profit=0, swap=0,
             tick_size=1, tick_value=1, digits=0, account_sensitivity_required=True),
        dict(ticket=2, symbol='GOLD', type='Buy', volume=.01,
             price_open=3800, price_current=3801, profit=1, swap=0,
             tick_size=.01, tick_value=1, digits=2),
    ]
    result = calculate_aggregate_take_profit(positions, 10.0)
    assert result['valid'] is False
    assert result['positions'][0]['valid'] is False
    assert result['positions'][0]['recommended_tp'] is None


def test_mixed_snapshot_null_conversion_flag_does_not_reject_usd_asset():
    # DataFrame.to_dict may fill missing optional fields with NaN.
    position = dict(ticket=1, symbol='GOLD', type='Buy', volume=.01,
                    price_open=3800, price_current=3801, profit=1, swap=0,
                    tick_size=.01, tick_value=1, digits=2,
                    account_sensitivity_required=float('nan'))
    assert calculate_aggregate_take_profit([position], 2.0)['valid']


def test_native_conversion_works_without_tick_metadata():
    """Ativo estrangeiro com projeção nativa válida não pode ser bloqueado
    por falta de tick_value/tick_size no snapshot."""
    position = dict(ticket=1, symbol='HK50Cash', type='Buy', volume=.1,
                    price_open=23500, price_current=23500, profit=0, swap=0,
                    tick_size=None, tick_value=None, digits=0,
                    account_sensitivity_required=True,
                    account_sensitivity_profit=.01275, account_sensitivity_loss=.01276)
    result = calculate_aggregate_take_profit([position], 2.0)
    row = result['positions'][0]
    assert result['valid'], row.get('error')
    assert row['recommended_tp'] == 23658
    assert row['ratio_source'] == 'mt5_account_currency'


@pytest.mark.parametrize('flag,expected_required', [
    (True, True),
    (1, True),                          # BAIXA-1: integer from serialization
    (float('nan'), False),              # pandas NaN must not force the path
    (None, False),
    ("true", False),                    # a non-bool string is not trusted
])
def test_required_flag_normalization(flag, expected_required):
    from services.tp_calculator import _required_flag
    assert _required_flag(flag) is expected_required
