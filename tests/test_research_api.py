"""Research HTTP contract: offline allowlist, strict requests and existing auth."""
import importlib
import subprocess

from fastapi.testclient import TestClient
import pytest


@pytest.fixture
def setup(tmp_path, monkeypatch):
    import api.main as main
    assert importlib.util.find_spec('api.research'), 'research router missing'
    router = importlib.import_module('api.research')
    from services.research_dashboard import ResearchDashboard
    (tmp_path/'configs').mkdir()
    (tmp_path/'configs'/'g5.toml').write_text('schema_version=1')
    manager = ResearchDashboard(tmp_path)
    monkeypatch.setattr(router, 'get_dashboard', lambda: manager)
    monkeypatch.setattr(main, 'OPERATIONAL_REQUIRE_AUTH', False)
    return main, manager, TestClient(main.app)


def test_catalog_and_jobs_available_without_operational_worker(setup):
    _, _, client = setup
    result = client.get('/api/research/catalog')
    assert result.status_code == 200
    assert result.json()['configs'] == ['configs/g5.toml']
    assert 'acquire' not in result.json()['operations']
    assert client.get('/api/research/jobs').json() == {'items':[]}
    assert client.get('/api/research/jobs/not-a-job').status_code == 404


@pytest.mark.parametrize('payload', [
    {'operation':'acquire','config':'configs/g5.toml'},
    {'operation':'g5-prepare'},
    {'operation':'g5-prepare','config':'../secret'},
    {'operation':'g5-prepare','config':'configs/g5.toml','allow_mt5':True},
    {'operation':['g5-prepare'],'config':'configs/g5.toml'},
    ['g5-prepare'],
])
def test_invalid_requests_have_safe_errors_and_no_job(setup, payload):
    _, manager, client = setup
    result = client.post('/api/research/jobs', json=payload)
    assert result.status_code == 422
    assert 'secret' not in result.text
    assert manager.jobs() == []


def test_post_returns_task_then_real_poll_result(setup, monkeypatch):
    _, manager, client = setup
    import services.research_dashboard as service
    def run(command, **kwargs):
        kwargs['stdout'].write(b'{"status":"prepared","authorization":"not_granted"}')
        return subprocess.CompletedProcess(command, 0)
    monkeypatch.setattr(service, 'run_worker', run)
    result = client.post('/api/research/jobs', json={'operation':'g5-prepare','config':'configs/g5.toml'})
    assert result.status_code == 202
    manager._thread.join(5)
    job = client.get('/api/research/jobs/'+result.json()['id']).json()
    assert job['state'] == 'succeeded'
    assert job['result']['authorization'] == 'not_granted'
    assert client.get('/api/research/jobs').json()['items'][0]['id'] == job['id']


def test_research_submission_obeys_existing_mutation_auth(setup, monkeypatch):
    main, manager, client = setup
    monkeypatch.setattr(main, 'OPERATIONAL_REQUIRE_AUTH', True)
    monkeypatch.setattr(main, 'OPERATIONAL_API_TOKEN', 'test-local-auth')
    payload = {'operation':'g5-prepare','config':'configs/g5.toml'}
    assert client.post('/api/research/jobs', json=payload).status_code == 401
    assert manager.jobs() == []
    # Authenticated malformed requests reach research validation, not a live action.
    assert client.post('/api/research/jobs', json={'operation':'acquire'},
                        headers={'x-api-token':'test-local-auth'}).status_code == 422


@pytest.mark.parametrize('number', ['1e9999', '-1e9999', 'NaN', 'Infinity'])
def test_nonfinite_worker_result_is_failed_and_detail_stays_servable(setup, monkeypatch, number):
    _, manager, client = setup
    import services.research_dashboard as service
    def run(command, **kwargs):
        kwargs['stdout'].write(('{"nested":[{"value":'+number+'}]}').encode())
        return subprocess.CompletedProcess(command, 0)
    monkeypatch.setattr(service, 'run_worker', run)
    response = client.post('/api/research/jobs', json={'operation':'g5-prepare','config':'configs/g5.toml'})
    manager._thread.join(5)
    record = manager.job(response.json()['id'])
    assert record['state'] == 'failed'
    assert record['error'] == 'invalid_worker_output'
    assert record['result'] is None
    detail = client.get('/api/research/jobs/'+record['id'])
    assert detail.status_code == 200
    assert detail.json()['state'] == 'failed'
