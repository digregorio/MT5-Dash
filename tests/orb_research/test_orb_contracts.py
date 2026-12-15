"""Task 1 (plano G1-G3): contratos ORB, config TOML e registry -- so sintetico.

Cobre exatamente o Step 1 RED da Task 1: roundtrip ``canonical_json`` de
``OrbBar``; ``TIMEFRAME_SECONDS`` global intacto apos o import ORB;
``ASSET_STEMS`` com as 6 chaves e sem ``US100``; ``OrbBar`` rejeita
high<low, NaN e epoch nao-int; ``load_orb_config`` carrega config minima
sintetica e rejeita chave extra com ``ResearchError('invalid_orb_config')``;
``OrbRegistry.from_config`` nega ``US100``, stem duplicado e ativo ausente.
"""
from __future__ import annotations

import importlib
import json
from dataclasses import replace
from datetime import date
from pathlib import Path

import pytest

# Snapshot ANTES de qualquer import ORB: o modulo global nao pode ser mutado.
from services.research.contracts import TIMEFRAME_SECONDS as _GLOBAL_BEFORE
from services.research.contracts import ResearchError, canonical_json, from_dict

from services.orb_research.contracts import ASSET_STEMS, ORB_TIMEFRAME_SECONDS, OrbBar
from services.orb_research.configuration import load_orb_config
from services.orb_research.registry import OrbRegistry

from tests.orb_research.helpers import make_session_bars

_EXPECTED_ASSET_STEMS = {
    "USATECHIDXUSD": "NAS100-equivalent-export",
    "USA500IDXUSD": "US500-equivalent-export",
    "USA30IDXUSD": "US30-equivalent-export",
    "XAUUSD": "XAUUSD",
    "GBPUSD": "GBPUSD",
    "BTCUSD": "BTCUSD",
}

_MINIMAL_CONFIG = """\
schema_version = 1

[assets]
USATECHIDXUSD = "NAS100-equivalent-export"
USA500IDXUSD = "US500-equivalent-export"
USA30IDXUSD = "US30-equivalent-export"
XAUUSD = "XAUUSD"
GBPUSD = "GBPUSD"
BTCUSD = "BTCUSD"
"""


def _write_config(tmp_path: Path, text: str) -> Path:
    path = tmp_path / "orb_research_synthetic.toml"
    path.write_text(text, encoding="utf-8")
    return path


def _assert_invalid_orb_config(excinfo: pytest.ExceptionInfo) -> None:
    assert excinfo.value.code == "invalid_orb_config"


# ---------------------------------------------------------------------------
# OrbBar: roundtrip canonical_json + validacoes de integridade
# ---------------------------------------------------------------------------


def test_canonical_json_roundtrip_orb_bar():
    bar = make_session_bars(date(2024, 1, 2))[0]
    payload = canonical_json(bar)
    decoded = json.loads(payload)
    assert decoded == {
        "epoch_utc": bar.epoch_utc,
        "open": bar.open,
        "high": bar.high,
        "low": bar.low,
        "close": bar.close,
        "tick_volume": bar.tick_volume,
        "real_volume": bar.real_volume,
        "spread_points": bar.spread_points,
    }
    assert from_dict(OrbBar, decoded) == bar


def test_orb_bar_rejects_high_below_low_nan_and_non_int_epoch():
    bar = make_session_bars(date(2024, 1, 2))[0]
    with pytest.raises(ResearchError):
        replace(bar, high=90.0, low=100.0)
    with pytest.raises(ResearchError):
        replace(bar, close=float("nan"))
    with pytest.raises(ResearchError):
        replace(bar, epoch_utc=float(bar.epoch_utc))
    with pytest.raises(ResearchError):
        replace(bar, epoch_utc=True)


# ---------------------------------------------------------------------------
# Fronteiras com os contratos globais / mapeamento de ativos
# ---------------------------------------------------------------------------


def test_global_timeframe_seconds_unchanged_by_orb_import():
    before = dict(_GLOBAL_BEFORE)
    for module_name in (
        "services.orb_research.contracts",
        "services.orb_research.configuration",
        "services.orb_research.registry",
    ):
        importlib.import_module(module_name)
    assert dict(_GLOBAL_BEFORE) == before
    assert dict(_GLOBAL_BEFORE) == {"M5": 300, "M15": 900, "H1": 3600, "H4": 14400}
    assert ORB_TIMEFRAME_SECONDS == {"M1": 60, "M3": 180}


def test_asset_stems_has_six_keys_without_us100():
    assert ASSET_STEMS == _EXPECTED_ASSET_STEMS
    assert len(ASSET_STEMS) == 6
    assert "US100" not in ASSET_STEMS
    assert "US100" not in ASSET_STEMS.values()


# ---------------------------------------------------------------------------
# load_orb_config: minima sintetica carrega; chave extra falha fail-closed
# ---------------------------------------------------------------------------


def test_load_orb_config_loads_minimal_synthetic(tmp_path):
    cfg = load_orb_config(_write_config(tmp_path, _MINIMAL_CONFIG))
    assert cfg.schema_version == 1
    assert dict(cfg.assets) == _EXPECTED_ASSET_STEMS
    assert cfg.documented_costs == ()


def test_load_orb_config_rejects_unknown_key(tmp_path):
    # Chave extra no escopo top-level (antes de qualquer [secao] do TOML).
    path = _write_config(tmp_path, "surprise = true\n" + _MINIMAL_CONFIG)
    with pytest.raises(ResearchError) as excinfo:
        load_orb_config(path)
    _assert_invalid_orb_config(excinfo)


# ---------------------------------------------------------------------------
# OrbRegistry.from_config: nega US100, stem duplicado e ativo ausente
# ---------------------------------------------------------------------------


def test_registry_from_config_builds_six_assets(tmp_path):
    cfg = load_orb_config(_write_config(tmp_path, _MINIMAL_CONFIG))
    registry = OrbRegistry.from_config(cfg)
    assert dict(registry.assets) == _EXPECTED_ASSET_STEMS
    assert len(registry.assets) == 6


def test_registry_denies_us100(tmp_path):
    text = _MINIMAL_CONFIG + 'US100 = "US100"\n'
    cfg = load_orb_config(_write_config(tmp_path, text))
    with pytest.raises(ResearchError) as excinfo:
        OrbRegistry.from_config(cfg)
    _assert_invalid_orb_config(excinfo)


def test_registry_denies_duplicate_stem(tmp_path):
    text = _MINIMAL_CONFIG.replace(
        'USA500IDXUSD = "US500-equivalent-export"',
        'USA500IDXUSD = "NAS100-equivalent-export"',
    )
    cfg = load_orb_config(_write_config(tmp_path, text))
    with pytest.raises(ResearchError) as excinfo:
        OrbRegistry.from_config(cfg)
    _assert_invalid_orb_config(excinfo)


def test_registry_denies_missing_asset(tmp_path):
    text = _MINIMAL_CONFIG.replace('BTCUSD = "BTCUSD"\n', "")
    cfg = load_orb_config(_write_config(tmp_path, text))
    with pytest.raises(ResearchError) as excinfo:
        OrbRegistry.from_config(cfg)
    _assert_invalid_orb_config(excinfo)
