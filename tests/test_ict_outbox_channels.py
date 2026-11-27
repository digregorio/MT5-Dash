"""Channel observations are not row counts or human-delivery confirmations."""
from contextlib import closing
import json

from services.storage.sqlite_store import SQLiteStore


def test_receipt_alias_is_not_double_counted_and_missing_legacy_data_is_explicit(tmp_path):
    store = SQLiteStore(tmp_path / 'outbox.sqlite')
    deliveries = [
        {"channel_status": {"toast": {"status": "submitted"}, "sound": {"status": "scheduled"}, "ntfy": {"status": "disabled"}},
         "channel_receipts": {"toast": {"status": "submitted"}}},
        {"channel_receipts": {"toast": {"status": "unknown"}, "ntfy": {"status": "rejected"}}},
        {"channel_status": {"toast": {"status": "dry_run"}, "ntfy": {"status": "submitted"}}},
        {"channel_status": {"ntfy": {"receipt": "no status"}, "toast": "bad"}},
        {}, {"channel_status": {}}, {"channel_status": []},
        {"channel_status": "broken", "channel_receipts": {"toast": {"status": "disabled"}}},
    ]
    with closing(store._connect()) as conn:
        for index, delivery in enumerate(deliveries):
            conn.execute("INSERT INTO ict_outbox(id,idea_id,transition_key,state,status,created_at,updated_at,payload) VALUES (?,?,?,?,?,?,?,?)",
                         (str(index), 'idea', str(index), 'confirmada', 'pending', 'x', 'x', json.dumps({"delivery": delivery})))
        # Corrupt legacy payload should not make health itself fail.
        conn.execute("INSERT INTO ict_outbox(id,idea_id,transition_key,state,status,created_at,updated_at,payload) VALUES ('bad','idea','bad','confirmada','delivery_unknown','x','x','not-json')")
    summary = store.outbox_summary()
    assert summary['total'] == 9
    assert summary['by_status'] == {'pending': 8, 'delivery_unknown': 1}
    assert summary['without_channel_receipts'] == 4
    assert summary['by_channel'] == {
        'toast': {'submitted': 1, 'unknown': 2, 'dry_run': 1, 'disabled': 1},
        'sound': {'scheduled': 1},
        'ntfy': {'disabled': 1, 'rejected': 1, 'submitted': 1, 'unknown': 1},
        'unknown': {'unknown': 4},
    }
    assert store.outbox_summary() == summary


def test_empty_summary_has_all_additive_fields(tmp_path):
    store = SQLiteStore(tmp_path / 'outbox.sqlite')
    assert store.outbox_summary() == {'total': 0, 'by_status': {}, 'by_channel': {}, 'without_channel_receipts': 0}
