from types import SimpleNamespace as NS
import time
import pytest
import services.mt5_service as module


@pytest.fixture
def broker(monkeypatch):
    account = NS(login=123, server='test-demo', profit=100, equity=1100)
    positions = {10: NS(ticket=10, symbol='TEST', type=0, volume=1, magic=0)}
    sent = []
    monkeypatch.setattr(module.mt5, 'account_info', lambda: account)
    monkeypatch.setattr(module.mt5, 'positions_get', lambda ticket=None: tuple([positions[ticket]]) if ticket in positions else () if ticket else tuple(positions.values()))
    monkeypatch.setattr(module.mt5, 'symbol_info', lambda symbol: NS(filling_mode=2, trade_exemode=2))
    monkeypatch.setattr(module.mt5, 'symbol_info_tick', lambda symbol: NS(bid=10., ask=11., time=time.time()))
    monkeypatch.setattr(module.mt5, 'order_check', lambda req: NS(retcode=0))
    def send(req):
        sent.append(req)
        positions.pop(req['position'])
        return NS(retcode=module.mt5.TRADE_RETCODE_DONE, deal=1)
    monkeypatch.setattr(module.mt5, 'order_send', send)
    service = module.MT5Service()
    yield service, positions, sent, account
    service._mt5_owner_stop.set()
    service._mt5_owner_thread.join(2)


def intent():
    return {'attempt_id': '12345678abcdefgh', 'tickets': [10], 'account_key': 'test-demo:123'}


def test_close_confirms_only_captured_tickets(broker):
    service, positions, sent, account = broker
    positions[20] = NS(ticket=20, symbol='OTHER', type=0, volume=1, magic=0)
    result = service.execute_automation_close(intent())
    assert result['confirmed'] is True
    assert [r['position'] for r in sent] == [10]
    assert 20 in positions


def test_changed_account_sends_nothing(broker):
    service, positions, sent, account = broker
    account.login = 124
    result = service.execute_automation_close(intent())
    assert not result['confirmed'] and not sent


def test_partial_close_not_retried_or_confirmed(broker, monkeypatch):
    service, positions, sent, account = broker
    def partial(req):
        sent.append(req)
        positions[10].volume = 0.5
        return NS(retcode=module.mt5.TRADE_RETCODE_DONE_PARTIAL, deal=3)
    monkeypatch.setattr(module.mt5, 'order_send', partial)
    result = service.execute_automation_close(intent())
    assert not result['confirmed'] and result['remaining_tickets'] == [10]
    assert len(sent) == 1


def test_invalid_reconciliation_never_means_flat(broker, monkeypatch):
    service, positions, sent, account = broker
    original = module.mt5.order_send
    def send(req):
        result = original(req)
        monkeypatch.setattr(module.mt5, 'positions_get', lambda **kwargs: None)
        return result
    monkeypatch.setattr(module.mt5, 'order_send', send)
    result = service.execute_automation_close(intent())
    assert not result['confirmed'] and result['remaining_tickets'] is None


def test_rejected_precheck_sends_nothing(broker, monkeypatch):
    service, _, sent, _ = broker
    monkeypatch.setattr(module.mt5, 'order_check', lambda req: NS(retcode=10019))
    assert not service.execute_automation_close(intent())['confirmed']
    assert not sent


def test_bridge_never_replays_uncertain_mutations(tmp_path):
    from services.operational_bridge import OperationalBridge
    bridge = OperationalBridge(tmp_path)
    command = bridge.submit_command('CLOSE_ALL', request_id='same-request')
    bridge.claim_pending()
    bridge.recover_processing()
    assert bridge.claim_pending() == []
    result = bridge.read_result(command['id'])
    assert not result['success'] and 'unknown' in result['error']


def test_api_stale_snapshot_preserves_data_but_revokes_liveness(tmp_path, monkeypatch):
    import api.main as api
    from services.operational_bridge import OperationalBridge
    bridge = OperationalBridge(tmp_path)
    monkeypatch.setattr(api, 'bridge', bridge)
    bridge.publish_snapshot({'published_at': time.time()-100, 'worker_alive': True, 'connected': True,
                             'state': 'MONITORING', 'account': {'equity': 1000}, 'positions': []})
    assert api.health()['worker_alive'] is False
    snapshot = api.get_snapshot()
    assert snapshot['stale_data'] and not snapshot['connected']
    assert snapshot['account']['equity'] == 1000
