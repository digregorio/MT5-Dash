"""Fases 3-5 no API: drift, tester, sombra e comparação v2×v3."""
from types import SimpleNamespace

from fastapi.testclient import TestClient

from api.main import app
from services.storage.sqlite_store import SQLiteStore


def _client(tmp_path, monkeypatch):
    store = SQLiteStore(tmp_path / "ops.sqlite")
    monkeypatch.setattr("api.main.storage", SimpleNamespace(sql=store))
    return TestClient(app), store


def test_drift_endpoint_empty_is_clean(tmp_path, monkeypatch):
    client, _ = _client(tmp_path, monkeypatch)
    body = client.get("/api/ict/drift").json()
    assert body["groups"] == [] and body["rule_enabled"] is False


def test_tester_endpoint_runs_bounded_cycle(tmp_path, monkeypatch):
    client, store = _client(tmp_path, monkeypatch)
    assert client.get("/api/ict/tester").json()["published"] is False
    body = client.post("/api/ict/tester/run").json()
    # sem barras: nada a rodar, nenhum erro, relatório publicado
    assert body["replayed"] is None and body["error"] is None
    assert client.get("/api/ict/tester").json()["due"] == 0


def test_command_exposes_promotion_and_paired(tmp_path, monkeypatch):
    client, store = _client(tmp_path, monkeypatch)
    body = client.get("/api/ict/ai/command").json()
    assert body["shadow"]["labelled"] == 0
    assert body["paired_v2v3"]["pairs"] == 0
    assert body["promotion"]["auto_gate"] is False
    assert body["gate"]["min_labelled"] >= 100


def test_ai_status_uses_shadow_module(tmp_path, monkeypatch):
    client, store = _client(tmp_path, monkeypatch)
    body = client.get("/api/ict/ai/status").json()
    assert body["shadow"]["gate_ready"] is False
    assert "paired_v2v3" in body and "promotion" in body
