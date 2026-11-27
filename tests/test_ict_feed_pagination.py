"""Feed contract: filters before paging; new events cannot shift anchored pages."""
from contextlib import closing
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

import api.main as main
from services.storage.sqlite_store import SQLiteStore


@pytest.fixture
def store(tmp_path):
    return SQLiteStore(tmp_path / "feed.sqlite")


def append(store, kind="IDEA_ARMED", **fields):
    store.append_alert({"alert_key": f"event-{len(store.list_alerts(limit=10000))}",
                        "type": kind, "symbol": "GOLD", "canonical_symbol": "XAUUSD",
                        "score": 80, "created_at": "2026-11-27T10:00:00", **fields})


def test_older_ideas_are_not_hidden_by_structural_noise(store):
    for _ in range(7):
        append(store)
    for _ in range(450):
        append(store, "SWEEP_DETECTED")
    first = store.alerts_page(category="ideas", limit=3)
    assert [r["id"] for r in first["items"]] == [7, 6, 5]
    assert first["total"] == 7 and first["has_more"]
    append(store)
    second = store.alerts_page(category="ideas", limit=3, offset=3, snapshot_id=first["snapshot_id"])
    assert [r["id"] for r in second["items"]] == [4, 3, 2]
    assert second["total"] == 7
    last = store.alerts_page(category="ideas", limit=3, offset=6, snapshot_id=first["snapshot_id"])
    assert [r["id"] for r in last["items"]] == [1] and not last["has_more"]
    assert store.alerts_page(category="ideas")["total"] == 8
    assert store.alerts_page(category="structure")["total"] == 450


def test_filters_and_empty_pages_share_the_same_population(store):
    append(store, "IDEA_STOP", score=69)
    append(store, "IDEA_STOP", created_at="2026-11-27T11:00:00")
    append(store, "MSS_CONFIRMED", created_at="2026-11-27T11:00:00")
    args = dict(symbol="xauusd", since="2026-11-27T10:00:00", min_score=70, alert_type="IDEA_STOP", category="ideas")
    page = store.alerts_page(**args)
    assert page["total"] == 1 and page["items"][0]["id"] == 2
    beyond = store.alerts_page(**args, offset=50)
    assert beyond["items"] == [] and beyond["total"] == 1 and not beyond["has_more"]
    assert store.alerts_page(symbol="NOPE")["total"] == 0
    assert isinstance(store.list_alerts(), list)  # existing internal callers unchanged


def test_snapshot_zero_remains_empty_after_insert(store):
    page = store.alerts_page()
    assert page["snapshot_id"] == 0 and page["total"] == 0
    append(store)
    assert store.alerts_page(snapshot_id=0)["total"] == 0


def test_page_and_count_use_one_sqlite_read_snapshot(store, monkeypatch):
    append(store)
    original = store._connect
    class Connection:
        def __init__(self):
            self.conn = original()
        def execute(self, sql, params=()):
            cursor = self.conn.execute(sql, params)
            if "COUNT(*)" in sql:
                # Another connection writes after count; the current read must retain its snapshot.
                with closing(original()) as writer:
                    writer.execute("INSERT INTO alerts(alert_key,type,created_at,payload) VALUES ('concurrent','IDEA_ARMED','x','{}')")
            return cursor
        def close(self):
            self.conn.close()
    monkeypatch.setattr(store, "_connect", Connection)
    page = store.alerts_page(snapshot_id=100)
    assert page["total"] == len(page["items"]) == 1


def test_http_pagination_and_validation(store, monkeypatch):
    monkeypatch.setattr(main, "storage", SimpleNamespace(sql=store))
    append(store)
    append(store, "MSS_CONFIRMED")
    with TestClient(main.app) as client:
        response = client.get("/api/ict/alerts?category=ideas&limit=1&offset=0")
        assert response.status_code == 200
        page = response.json()
        assert page["total"] == 1 and page["offset"] == 0 and page["limit"] == 1
        assert page["items"][0]["type"] == "IDEA_ARMED"
        for query in ("offset=-1", "limit=0", "snapshot_id=-1", "category=typo"):
            assert client.get(f"/api/ict/alerts?{query}").status_code == 422


@pytest.mark.parametrize("filters,index", [
    ({"category": "ideas"}, "idx_alerts_feed_ideas"),
    ({"category": "structure"}, "idx_alerts_feed_structure"),
    ({"alert_type": "MSS_CONFIRMED"}, "idx_alerts_feed_type"),
    ({"symbol": "XAUUSD"}, "idx_alerts_feed_canonical"),
])
def test_selective_feed_counts_use_measured_indexes(store, filters, index):
    where, params = store._alert_filter(**filters, snapshot_id=100000)
    source = store._alert_source(**filters)
    with closing(store._connect()) as conn:
        plans = [row[3] for row in conn.execute("EXPLAIN QUERY PLAN SELECT COUNT(*) FROM " + source + " " + where, params)]
    assert any(index in plan for plan in plans), plans
