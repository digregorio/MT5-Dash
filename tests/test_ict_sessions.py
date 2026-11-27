"""Optional operator calendars: never infer broker sessions from asset names."""
from datetime import datetime, timezone
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
import config
import api.main as main
from services.ict import watermark
from services.ict.sessions import classify_row


def epoch(iso):
    return datetime.fromisoformat(iso.replace('Z', '+00:00')).timestamp()


def rule(**overrides):
    return {'timezone': 'UTC', 'weekly': {str(day): [['09:00', '12:00'], ['13:00', '17:00']] for day in range(5)}, **overrides}


def classify(now, *, row=None, sessions=None, market_open=True, offset=0, tf='M15'):
    return classify_row(row or {'symbol': 'GOLD', 'timeframe': tf, 'last_success': now,
                               'last_closed_bar': '2026-11-27T08:30:00Z', 'ok': True},
                        market_open=market_open, now_epoch=epoch(now), offset=offset,
                        sessions={'XAUUSD': rule()} if sessions is None else sessions, canonical_symbol='XAUUSD')


def test_no_rule_preserves_existing_classification():
    now = '2026-11-27T09:05:00Z'
    result = classify(now, sessions={})
    assert result['status'] == watermark.classify(epoch(now), market_open=True, tf='M15', now_epoch=epoch(now),
                                                 last_closed_bar_epoch=epoch('2026-11-27T08:45:00Z'))
    assert result['session']['source'] == 'ticks_proxy'
    assert classify(now, sessions={}, market_open=False)['status'] == 'market_closed'


@pytest.mark.parametrize('now,want', [
    ('2026-11-27T08:59:00Z', 'market_closed'),
    ('2026-11-27T09:05:00Z', 'waiting'),
    ('2026-11-27T09:18:00Z', 'stale'),
    ('2026-11-27T12:05:00Z', 'market_closed'),
    ('2026-11-27T13:05:00Z', 'waiting'),
    ('2026-11-27T13:18:00Z', 'stale'),
    ('2026-11-28T10:00:00Z', 'market_closed'),
])
def test_weekend_break_reopening_and_first_full_bar(now, want):
    assert classify(now)['status'] == want


def test_fresh_first_closed_bar_with_broker_offset_and_degraded_ticks():
    now = '2026-11-27T09:18:00Z'
    row = {'symbol': 'GOLD', 'timeframe': 'M15', 'last_success': now, 'last_closed_bar': '2026-11-27T11:00:00', 'ok': True}
    result = classify(now, row=row, offset=2, market_open=False)
    assert result['status'] == 'fresh' and result['session']['open']
    assert not result['acquisition']['ticks_fresh']  # Calendar never turns acquisition green.
    assert result['session']['expected_first_close'] == '2026-11-27T09:15:00+00:00'


def test_failure_future_success_and_missing_success_are_not_masked_after_open():
    now = '2026-11-27T10:00:00Z'
    base = {'symbol': 'GOLD', 'timeframe': 'M15', 'last_success': now, 'last_closed_bar': '2026-11-27T09:45:00Z', 'ok': True}
    for fields, want in [({'last_success': '2026-11-27T11:00:00Z'}, 'stale'),
                         ({'last_success': '2026-11-27T08:00:00Z'}, 'stale'),
                         ({'last_closed_bar': '2026-11-27T11:00:00Z'}, 'stale'),
                         ({'last_success': None}, 'waiting')]:
        assert classify(now, row={**base, **fields})['status'] == want
    result = classify(now, row={**base, 'ok': False, 'error': 'bridge offline'})
    assert result['acquisition']['ok'] is False and result['acquisition']['error'] == 'bridge offline'


def test_rule_precedence_timeframe_override_and_exception():
    rules = {'*': rule(weekly={}), 'XAUUSD': rule(), 'GOLD': rule(weekly={}, timeframes={'M15': {'weekly': {'4': [['08:00', '11:00']]}}})}
    assert classify('2026-11-27T09:05:00Z', sessions=rules)['session']['source'] == 'GOLD'
    assert classify('2026-11-27T09:05:00Z', sessions=rules)['session']['open'] is True
    assert classify('2026-11-27T09:05:00Z', sessions=rules, tf='H1')['status'] == 'market_closed'
    assert classify('2026-11-27T09:05:00Z', sessions={'XAUUSD': rule(exceptions={'2026-11-27': []})})['status'] == 'market_closed'


@pytest.mark.parametrize('day', ['20261127', '2026-W48-5'])
def test_noncanonical_exception_dates_fail_visibly_instead_of_ignoring_closure(day):
    result = classify('2026-11-27T10:00:00Z', sessions={'GOLD': rule(exceptions={day: []})})
    assert result['status'] == 'unknown'
    assert 'YYYY-MM-DD' in result['session']['error']


def test_overnight_fixed_timezone_and_midnight_continuity():
    rules = {'GOLD': rule(timezone='UTC+02:00', weekly={'4': [['22:00', '02:00']]})}
    assert classify('2026-11-27T23:00:00Z', sessions=rules)['session']['open']
    assert classify('2026-11-28T00:00:00Z', sessions=rules)['status'] == 'market_closed'
    continuous = {'GOLD': rule(weekly={'3': [['00:00', '24:00']], '4': [['00:00', '24:00']]})}
    # H4 bar opened on Thursday 20h closes Friday 00h: not a new daily reopening.
    result = classify('2026-11-27T00:05:00Z', sessions=continuous, tf='H4',
                      row={'symbol': 'GOLD', 'timeframe': 'H4', 'last_success': '2026-11-27T00:05:00Z', 'last_closed_bar': '2026-11-26T20:00:00Z'})
    assert result['status'] == 'fresh'


def test_dst_zone_changes_utc_open_and_non_grid_open_waits_for_full_bar():
    ny = {'GOLD': rule(timezone='America/New_York', weekly={'0': [['09:30', '16:00']]})}
    assert classify('2026-03-02T14:35:00Z', sessions=ny)['session']['open']
    assert not classify('2026-03-09T14:35:00Z', sessions=ny)['status'] == 'waiting'
    assert classify('2026-03-09T13:35:00Z', sessions=ny)['status'] == 'waiting'
    odd = {'GOLD': rule(weekly={'4': [['09:07', '17:00']]})}
    result = classify('2026-11-27T09:20:00Z', sessions=odd)
    assert result['status'] == 'waiting'
    assert result['session']['expected_first_close'] == '2026-11-27T09:30:00+00:00'


@pytest.mark.parametrize('invalid', [None, [], {'timezone': 'not/a/zone', 'weekly': {}}, rule(weekly={'9': []}),
                                     rule(weekly={'4': [['xx', '17:00']]}), rule(exceptions={'bad': []})])
def test_invalid_config_is_unknown_not_silent_market_closed(invalid):
    result = classify('2026-11-27T09:05:00Z', sessions={'GOLD': invalid})
    assert result['status'] == 'unknown' and result['session']['error']


def test_worker_and_http_use_identical_config_and_http_reclassifies_on_read(tmp_path, monkeypatch):
    from test_ict_worker_integration_regressions import make_worker
    from services.ict import alert_worker as aw
    worker, store, _ = make_worker(tmp_path, monkeypatch)
    now = epoch('2026-11-27T09:05:00Z')
    monkeypatch.setattr(config, 'ICT_MARKET_SESSIONS', {'GOLD': rule()})
    monkeypatch.setattr(aw.time, 'time', lambda: now)
    monkeypatch.setattr(worker, 'offset', lambda: 0)
    worker._record_watermark('GOLD', 'M15', last_success='2026-11-27T09:05:00Z', last_closed_bar='2026-11-26T16:45:00', ok=True)
    worker.publish_status('RUNNING')
    published = store.get_value('ict_worker_status')['watermark_rows'][0]
    assert published['status'] == 'waiting'
    monkeypatch.setattr(main, 'storage', SimpleNamespace(sql=store))
    monkeypatch.setattr(main, 'bridge', worker.bridge)
    monkeypatch.setattr(main, '_ict_offset', lambda: 0)
    with TestClient(main.app) as client:
        row = client.get('/api/ict/health').json()['watermark_rows'][0]
        assert row['status'] == published['status'] and row['session'] == published['session']
        monkeypatch.setattr(aw.time, 'time', lambda: epoch('2026-11-27T10:00:00Z'))
        assert client.get('/api/ict/health').json()['watermark_rows'][0]['status'] == 'stale'
