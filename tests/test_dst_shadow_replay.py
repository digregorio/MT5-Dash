from datetime import datetime, timedelta

import pytest

from services.dema_supertrend_indicators import run_backtest, signal_series
from services.dema_supertrend_tracker import DemaSupertrendTracker
from services.dst_shadow_replay import partition_baseline, replay_batches, replay_signals
from test_dema_supertrend import _whipsaw_bars
from test_dema_supertrend_tracker import JsonStore
from test_dst_shadow_filters import bars, manifest


def financial(t):
    return (t['entry_time'], t['direction'], t['entry_price'], t.get('stop', t.get('stop_loss')),
            t['exit_time'], t['exit_price'], 'open' if t['exit_price'] is None else t['exit_reason'], round(t['profit_r'], 3))


def dst_wave(n):
    out, price = [], 100.0
    for i in range(n):
        delta = 0.05 if i < 250 else (0.5 if ((i - 250) // 8) % 2 == 0 else -0.5) + 0.05
        previous = price
        price += delta
        out.append(dict(time=(datetime(2026, 11, 23) + timedelta(minutes=15 * i)).isoformat(),
                        open=previous, close=price, high=max(previous, price) + 0.3,
                        low=min(previous, price) - 0.3))
    return out


@pytest.mark.parametrize('n,d,p,m', [(600, 30, 10, 2), (800, 200, 12, 3)])
def test_disabled_replay_matches_existing_backtest_and_tracker(n, d, p, m):
    data = dst_wave(n) if d == 200 else _whipsaw_bars(n)
    for i, b in enumerate(data):
        b['time'] = (datetime(2026, 11, 23) + timedelta(minutes=15*i)).isoformat()
    params = dict(dema_length=d, atr_period=p, atr_multiplier=m)
    signals = signal_series(data, **params)
    bt = run_backtest(data, symbol='EURUSD', **params)
    tracker = DemaSupertrendTracker(JsonStore())
    for sig in signals:
        tracker.process_signal('EURUSD', 'M15', sig)
    result = replay_signals(signals, [], symbol='EURUSD', timeframe='M15')
    assert list(map(financial, result)) == list(map(financial, bt['trades'])) == list(map(financial, tracker.trades))
    assert len(result) >= 3


def sig(t, trend=1, armed=True, low=99, high=101):
    return dict(time=f'2026-11-24T00:{t}:00', trend=trend, ready=True, entry_armed=armed,
                close=100, bar_low=low, bar_high=high, plan={'stop': 98 if trend == 1 else 102})


def replay(signals, observations=(), **kwargs):
    return replay_signals(signals, list(observations), symbol='EURUSD', timeframe='M15', **kwargs)


def test_filter_can_create_replay_only_entry():
    signals = [sig('00'), sig('15'), sig('30', trend=-1)]
    o = [dict(entry_time=signals[0]['time'], direction='long', decisions={'chop': 'rejected'})]
    assert {t['entry_time'] for t in replay(signals, o, variant='chop')} - {t['entry_time'] for t in replay(signals)} == {signals[1]['time']}


def test_stop_precedence_and_same_bar_reentry():
    result = replay([sig('00'), sig('15', trend=-1, low=97)])
    assert result[0]['exit_reason'] == 'stop_loss'
    assert result[0]['exit_time'] == result[1]['entry_time']


def test_future_append_leaves_prior_entries_unchanged():
    previous = [sig('00'), sig('15', trend=-1)]
    extended = replay(previous + [sig('30', trend=1)])
    assert [t['entry_time'] for t in replay(previous)] == [t['entry_time'] for t in extended[:2]]
    assert replay(previous)[0] == extended[0]


def test_initial_position_blocks_entry():
    inherited = replay([sig('00')])[0]
    assert replay([sig('15')], initial_open=inherited) == [inherited]


def test_boundary_open_unknown_not_zero_r(manifest):
    closed = replay([sig('00'), sig('15', trend=-1, low=97)])[0]
    cohort = partition_baseline([closed, dict(closed, entry_time='2026-11-22T23:45:00'),
                                 dict(closed, exit_time=None, exit_price=None, profit_r=0),
                                 dict(closed, exit_time='2026-12-21T00:00:00')], [], manifest)
    assert cohort['eligible'] == 1
    assert cohort['exclusions'] == {'boundary_crossing': 2, 'open_at_end': 1}
    assert cohort['groups']['chop']['unknown'] == [closed]


def test_invalid_timestamp_is_not_eligible(manifest):
    closed = replay([sig('00'), sig('15', trend=-1, low=97)])[0]
    assert partition_baseline([dict(closed, entry_time='bad')], [], manifest)['exclusions'] == {'invalid_timestamp': 1}


def test_live_batches_reproduce_baseline_or_report_mismatch(manifest):
    data = bars(start=datetime(2026, 11, 22))
    signals = signal_series(data)
    snapshot = {'bars': data, 'signals': signals}
    batch = dict(symbol='EURUSD', timeframe='M15', snapshot_id='w', compatible=True,
                 before={'last_bar': '2026-11-22T23:45:00', 'open': None}, expected_events=[])
    assert not replay_batches([batch], {'w': snapshot}, manifest)['issues']
    batch['expected_events'] = [('opened', dict(id='unexpected'))]
    assert replay_batches([batch], {'w': snapshot}, manifest)['issues']
