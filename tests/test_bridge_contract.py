import ast
import time

from services.operational_bridge import OperationalBridge


def test_bridge_snapshot_is_atomic_and_marks_stale(tmp_path):
    bridge = OperationalBridge(tmp_path / "bridge")
    published = bridge.publish_snapshot({"state": "MONITORING", "connected": True})
    assert published["schema_version"] == 1
    fresh = bridge.read_snapshot(max_age=10)
    assert fresh["state"] == "MONITORING"
    stale = bridge.read_snapshot(max_age=-1)
    assert stale["stale"] is True


def test_bridge_commands_are_idempotent_and_reject_payload_reuse(tmp_path):
    bridge = OperationalBridge(tmp_path / "bridge")
    first = bridge.submit_command("CLOSE_POSITION", {"ticket": 10}, request_id="request-123")
    again = bridge.submit_command("CLOSE_POSITION", {"ticket": 10}, request_id="request-123")
    assert again["id"] == first["id"]
    try:
        bridge.submit_command("CLOSE_POSITION", {"ticket": 11}, request_id="request-123")
    except ValueError as exc:
        assert "another command payload" in str(exc)
    else:
        raise AssertionError("reusing request_id with another payload must fail")


def test_bridge_claim_and_complete_command(tmp_path):
    bridge = OperationalBridge(tmp_path / "bridge")
    submitted = bridge.submit_command("AUTOMATION_RESET", {})
    claimed = bridge.claim_pending()
    assert len(claimed) == 1
    assert claimed[0]["id"] == submitted["id"]
    result = bridge.complete_command(claimed[0], success=True, result={"reset": True})
    assert result["success"] is True
    assert bridge.read_result(submitted["id"])["result"] == {"reset": True}


def test_bridge_claims_pending_oldest_first_not_by_uuid(tmp_path):
    bridge = OperationalBridge(tmp_path / "bridge")
    first = bridge.submit_command("AUTOMATION_PLAN_REPLACE", {"n": 1}, request_id="zzzzzzzz")
    time.sleep(0.02)
    second = bridge.submit_command("AUTOMATION_PLAN_REPLACE", {"n": 2}, request_id="aaaaaaaa")
    claimed = bridge.claim_pending()
    assert [c["id"] for c in claimed] == [first["id"], second["id"]]


def test_bridge_allows_only_one_worker_owner(tmp_path):
    bridge = OperationalBridge(tmp_path / "bridge")
    bridge.acquire_worker()
    try:
        try:
            bridge.acquire_worker()
        except RuntimeError as exc:
            assert "Another operational worker" in str(exc)
        else:
            raise AssertionError("bridge must reject a second worker")
    finally:
        bridge.release_worker()


def test_bridge_wait_for_result_times_out_without_worker(tmp_path):
    bridge = OperationalBridge(tmp_path / "bridge")
    command = bridge.submit_command("AUTOMATION_RESET")
    assert bridge.wait_for_result(command["id"], timeout=0.01) is None


def test_api_has_no_direct_runtime_or_mt5_import():
    source = open("api/main.py", encoding="utf-8").read()
    tree = ast.parse(source)
    imported = {
        alias.name
        for node in ast.walk(tree)
        if isinstance(node, ast.Import)
        for alias in node.names
    }
    assert "MetaTrader5" not in imported
    assert "services.operational_runtime" not in source
    assert "OperationalRuntime" not in source
