from datetime import datetime, timezone

from services.trade_analytics_service import TradeAnalyticsService


def test_daily_sync_catches_up_after_long_outage():
    from jobs.forensic_reconcile import sync_days
    assert sync_days({"status": "ok", "completed_at": "2026-10-01T00:00:00+00:00"},
                     now=datetime(2026, 11, 16, tzinfo=timezone.utc)) == 48
    assert sync_days({}) == 3650


def test_sync_age_uses_completion_not_future_query_boundary():
    health = TradeAnalyticsService.sync_health(
        {"status": "ok", "completed_at": "2026-11-14T00:00:00+00:00", "date_to": "2026-11-17T00:00:00+00:00"},
        now=datetime(2026, 11, 16, tzinfo=timezone.utc),
    )
    assert health["stale"] is True
    assert health["age_hours"] == 48


def test_old_sync_is_exposed_as_stale_in_analytics():
    report = TradeAnalyticsService.analyze([], {"status": "ok", "date_to": "2020-01-01T12:00:00+00:00"})
    assert report["coverage"]["sync_health"]["stale"] is True
    assert report["coverage"]["sync_health"]["reason"] == "older_than_24h"


def test_missing_or_failed_sync_does_not_claim_freshness():
    for metadata in ({}, {"status": "error", "date_to": "2099-01-01T00:00:00"}):
        health = TradeAnalyticsService.analyze([], metadata)["coverage"]["sync_health"]
        assert health["stale"] is True


def test_current_successful_sync_is_fresh():
    now = datetime.now(timezone.utc).isoformat()
    health = TradeAnalyticsService.analyze([], {"status": "ok", "date_to": now})["coverage"]["sync_health"]
    assert health["stale"] is False
    assert health["age_hours"] < 1
