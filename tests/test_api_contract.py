import math

from fastapi.testclient import TestClient
import api.main as module


def test_command_requires_confirmation():
    assert module.Command(action="CLOSE_ALL").confirm is False


def test_runtime_command_batch_filters(monkeypatch):
    class FakePositions:
        empty = False
        def __getitem__(self, key):
            if key == "profit": return [1.0, -1.0]
            if key == "swap": return [0.0, 0.0]
            if key == "ticket": return [10, 11]
        def get(self, key, default): return [0.0, 0.0]
        def astype(self, _): return self
        def __add__(self, other): return self
        def __gt__(self, value): return [True, False]
        def __lt__(self, value): return [False, True]
        def loc(self, *args): return self
        def tolist(self): return [10]

    class FakeMT5:
        connected = True
        last_positions_snapshot_valid = True
        def get_positions(self, force_refresh=False): return FakePositions()
        def close_selected_positions(self, tickets): return {"tickets": tickets}

    class FakeAutomation:
        stop_loss_enabled = False
        take_profit_enabled = False
        seek_zero_enabled = False
        equity_seeker_enabled = False

    from services.operational_runtime import OperationalRuntime
    runtime = object.__new__(OperationalRuntime)
    runtime.running = True
    runtime.mt5 = FakeMT5()
    runtime.automation = FakeAutomation()
    assert runtime.execute_command("CLOSE_SELECTED", {"tickets": [10]}) == {"tickets": [10]}


def _nan_position_row():
    # Worker snapshot rows for same-currency positions (e.g. BTCUSD on a USD
    # account) carry NaN sensitivity cells (pandas missing-column fill).
    return {
        "ticket": 361535259, "symbol": "BTCUSD", "type": "Sell", "volume": 0.05,
        "profit": -14.4,
        "account_sensitivity_required": math.nan,
        "account_sensitivity_profit": math.nan,
        "account_sensitivity_loss": math.nan,
    }


def test_automation_endpoint_survives_nan_sensitivity_positions(monkeypatch):
    """Regression 2026-12-11: /api/automation 500'd with ValueError nan when
    the snapshot held BTCUSD rows, so the console showed the stale-telemetry
    warning ('Telemetria não atualizada: Falha na API')."""
    row = _nan_position_row()
    monkeypatch.setattr(module, "_worker_snapshot_resilient", lambda: {
        "automation": {}, "account": {}, "account_last_good": {},
        "positions": [row], "positions_last_good": [row],
        "state": "MONITORING", "running": True, "connected": True,
        "worker_alive": True, "stale_data": False, "last_ok_age": 0.0,
        "snapshot_age": 0.1,
    })
    client = TestClient(module.app, raise_server_exceptions=False)
    response = client.get("/api/automation")
    assert response.status_code == 200, response.text
    position = response.json()["positions"][0]
    assert position["account_sensitivity_required"] is None
    assert position["account_sensitivity_profit"] is None


def test_describe_event_loop_names_the_class():
    class FakeLoop:
        pass

    assert module.describe_event_loop(FakeLoop()) == "FakeLoop"
    # No running loop in a sync test thread: must degrade, not raise.
    assert module.describe_event_loop() == "none"


def test_health_exposes_event_loop():
    with TestClient(module.app, raise_server_exceptions=False) as client:
        response = client.get("/health")
    assert response.status_code == 200, response.text
    assert response.json().get("event_loop")
    assert "watchdog_heartbeat_age_s" in response.json()


def test_history_endpoint_survives_nan_and_strips_positions(monkeypatch):
    monkeypatch.setattr(module.storage, "load_operation_cycle", lambda: {})
    # Endpoint now reads via list_curve (columns only); stub it at that seam.
    monkeypatch.setattr(
        module.storage.sql, "list_curve",
        lambda limit=500, start=None, end=None: [{
            "timestamp": "2026-10-23T23:40:00", "account_key": "A:1:s",
            "equity": float("nan"), "profit": float("inf"), "balance": 100.0,
        }],
    )
    client = TestClient(module.app, raise_server_exceptions=False)
    response = client.get("/api/history?limit=5")
    assert response.status_code == 200, response.text
    item = response.json()["items"][0]
    # Positions are opt-in (500 full-row snapshots once made the response
    # 15 MB / 3-7 s slow); by default the field is null. NaN/inf -> null.
    assert item["positions"] is None
    assert item["equity"] is None
    assert item["profit"] is None
    assert item["balance"] == 100.0


def test_history_include_positions_opt_in(monkeypatch):
    """?include=positions restores full rows for forensic consumers; the
    default curve stays column-only."""
    monkeypatch.setattr(module.storage, "load_operation_cycle", lambda: {})
    monkeypatch.setattr(
        module.storage, "get_trade_history",
        lambda limit=500: [{
            "timestamp": "2026-10-23T23:40:00", "profit": 1.0, "equity": 100.0,
            "balance": 100.0, "account": {"account_key": "A:1:s"},
            "positions": [{"ticket": 42, "symbol": "XAUUSD"}],
        }],
    )
    client = TestClient(module.app, raise_server_exceptions=False)
    response = client.get("/api/history?limit=5&include=positions")
    assert response.status_code == 200, response.text
    item = response.json()["items"][0]
    assert item["positions"] == [{"ticket": 42, "symbol": "XAUUSD"}]


def test_history_response_budget_and_schema(monkeypatch):
    """5000 curve points stay well under 3 MB and the contract is in OpenAPI."""
    monkeypatch.setattr(module.storage, "load_operation_cycle", lambda: {})
    rows = [{
        "timestamp": "2026-10-23T23:40:00", "account_key": "PEPPERSTONEBS:1:server",
        "profit": -12.34, "equity": 987.65, "balance": 1000.0,
    }] * 5000
    monkeypatch.setattr(
        module.storage.sql, "list_curve",
        lambda limit=500, start=None, end=None: rows[:limit],
    )
    client = TestClient(module.app, raise_server_exceptions=False)
    response = client.get("/api/history?limit=5000")
    assert response.status_code == 200, response.text
    assert len(response.content) < 3_000_000
    assert len(response.json()["items"]) == 5000

    schema = client.get("/openapi.json").json()
    assert "HistoryPoint" in schema["components"]["schemas"]
    assert "HistoryResponse" in schema["components"]["schemas"]
