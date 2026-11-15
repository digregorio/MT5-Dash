"""zones.v1.json periodic export is gone (Fase 0.1): ~250 MB/day of I/O with zero readers."""
from __future__ import annotations

from pathlib import Path

import config

import importlib.util as _ilu

_spec = _ilu.spec_from_file_location("_ict_alert_worker_tests", Path(__file__).with_name("test_ict_alert_worker.py"))
_ict_tests = _ilu.module_from_spec(_spec)
_spec.loader.exec_module(_ict_tests)


def test_worker_does_not_write_zones_contract(tmp_path, monkeypatch):
    bars = _ict_tests._bullish_setup_series(True)
    bridge = _ict_tests.FakeBridge(bars, tick_time=_ict_tests._server_now_iso())
    worker, store, notifier = _ict_tests._worker(tmp_path, bridge, _ict_tests._contracts(tmp_path), monkeypatch)

    # O export periódico foi removido — não apenas desligado: nem o método
    # nem o campo de throttle devem mais existir no worker.
    assert not hasattr(worker, "export_zones_contract")
    assert not hasattr(worker, "last_contract_export")

    worker.run_cycle(force=True)

    # Os demais efeitos do ciclo continuam funcionando:
    # universo mapeado, zonas persistidas e status publicado.
    assert "GOLD" in worker.symbols
    assert store.list_zones(symbol="XAUUSD")
    status = store.get_value("ict_worker_status") or {}
    assert status.get("state") in {"RUNNING", "DEGRADED"}

    # E o ciclo não escreve shared-contracts/zones.v1.json (nem o .tmp intermediário).
    out_dir = Path(config.SHARED_CONTRACTS_DIR)
    assert not (out_dir / "zones.v1.json").exists()
    assert not (out_dir / "zones.v1.json.tmp").exists()
