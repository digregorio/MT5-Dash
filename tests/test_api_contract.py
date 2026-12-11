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


def test_history_endpoint_survives_nan_and_strips_positions(monkeypatch):
    monkeypatch.setattr(module.storage, "load_operation_cycle", lambda: {})
    monkeypatch.setattr(
        module.storage, "get_trade_history",
        lambda limit=500: [{"positions": [{"ticket": 1}], "equity": float("nan"), "profit": float("inf")}],
    )
    client = TestClient(module.app, raise_server_exceptions=False)
    response = client.get("/api/history?limit=5")
    assert response.status_code == 200, response.text
    item = response.json()["items"][0]
    # Positions are stripped from the curve (500 full-row snapshots once made the
    # response 15 MB / 3-7 s slow); NaN/inf scalars must still serialize safely.
    assert "positions" not in item
    assert item["equity"] is None
    assert item["profit"] is None
