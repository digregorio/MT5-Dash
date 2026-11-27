"""Fase 1: watermark, outbox transacional e live/catch_up."""
import time
from datetime import datetime, timedelta

from services.ict import watermark
from services.ict.idea_tracker import delivery_mode
from services.storage.sqlite_store import SQLiteStore


def test_classify_fresh_stale_waiting_and_market_closed():
    now = 1_700_000_000.0
    assert watermark.classify(now - 60, market_open=True, tf="M15", now_epoch=now) == "fresh"
    assert watermark.classify(now - 7200, market_open=True, tf="M15", now_epoch=now) == "stale"
    assert watermark.classify(None, market_open=True, tf="M15", now_epoch=now) == "waiting"
    assert watermark.classify(now - 7200, market_open=False, tf="M15", now_epoch=now) == "market_closed"


def test_watermark_store_roundtrip_and_summary(tmp_path):
    store = SQLiteStore(tmp_path / "ops.sqlite")
    assert store.list_watermarks() == []
    store.set_watermark("GOLD", "M15", watermark.payload(
        "GOLD", "M15", last_attempt="2026-11-23T10:00:00", last_success="2026-11-23T10:00:00",
        last_closed_bar="2026-11-23T09:45:00", ok=True))
    store.set_watermark("GOLD", "M15", watermark.payload(
        "GOLD", "M15", last_attempt="2026-11-23T12:00:00", ok=False, error="No rates"))
    rows = store.list_watermarks()
    assert len(rows) == 1 and rows[0]["symbol"] == "GOLD" and rows[0]["ok"] is False
    assert rows[0]["last_success"] is None  # second write is a full row (caller merges)
    assert rows[0]["updated_at"]
    # summary nunca esconde nada por trás de "fresh"
    assert watermark.summary([{"symbol": "GOLD", "timeframe": "M15", "status": "stale"}],
                             market_open=True, now_epoch=time.time())["stalled"] == ["GOLD/M15"]


def test_commit_idea_event_is_atomic(tmp_path):
    store = SQLiteStore(tmp_path / "ops.sqlite")
    idea = {"idea_id": "S1", "source": "live", "symbol": "GOLD", "timeframe": "H1",
            "state": "armada", "tracking": True, "score": 82, "detected_at": "2026-11-20T09:00:00"}
    alert = {"alert_key": "GOLD|H1|S1|armada|2026-11-20T09:00:00", "type": "IDEA_ARMED",
             "severity": "info", "symbol": "GOLD", "timeframe": "H1", "score": 82}
    outbox = {"id": "S1:armada|2026-11-20T09:00:00", "idea_id": "S1",
              "transition_key": "armada|2026-11-20T09:00:00", "state": "armada",
              "mode": "live", "status": "pending"}
    assert store.commit_idea_event(idea, alert, outbox) is True
    assert store.get_idea("S1")["state"] == "armada"
    assert len(store.list_alerts()) == 1
    assert len(store.list_outbox()) == 1
    # transição idêntica não duplica o outbox (UNIQUE) mas o alerta segue o
    # caminho normal de dedup do chamador — aqui só o outbox importa
    assert store.commit_idea_event(idea, None, outbox) is True
    assert len(store.list_outbox()) == 1
    store.update_outbox("S1", "armada|2026-11-20T09:00:00", "delivered", True)
    assert store.list_outbox()[0]["status"] == "delivered"


def test_delivery_mode_live_vs_catch_up():
    base = datetime(2026, 11, 20, 10, 0)
    recent = {"state": "confirmada", "at": "2026-11-20T09:00:00"}
    assert delivery_mode(recent, base, "H1") == "live"
    old = {"state": "alvo", "at": "2026-11-19T08:00:00"}
    assert delivery_mode(old, base, "H1") == "catch_up"
    # sem relógio / sem instante: nunca bloqueia (default live)
    assert delivery_mode(recent, None, "H1") == "live"
    assert delivery_mode({}, base, "H1") == "live"
