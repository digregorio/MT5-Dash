import pytest

import services.mt5_service as mt5_module
from services.economics_policy import EconomicsPolicy
from services.tp_calculator import calculate_aggregate_take_profit


def _pos(symbol="TEST", basis="blocked", **overrides):
    row = {
        "ticket": 1,
        "symbol": symbol,
        "type": "Buy",
        "volume": 1.0,
        "price_open": 100.0,
        "price_current": 100.0,
        "profit": 0.0,
        "swap": 0.0,
        "tick_size": 1.0,
        "tick_value": 1.0,
        "tick_value_profit": 1.0,
        "tick_value_loss": 1.0,
        "digits": 0,
        "economics_version": "1",
        "economics_basis": basis,
    }
    row.update(overrides)
    return row


def test_metadata_fallback_requires_verified_basis():
    blocked = calculate_aggregate_take_profit([_pos(basis="blocked")], 2.0)
    verified = calculate_aggregate_take_profit([_pos(basis="verified_metadata")], 2.0)

    assert blocked["valid"] is False
    assert blocked["positions"][0]["recommended_tp"] is None
    assert blocked["positions"][0]["economics_basis"] == "blocked"
    assert verified["valid"] is True
    assert verified["positions"][0]["recommended_tp"] == 102.0
    assert verified["positions"][0]["ratio_source"] == "tick_metadata_fallback"
    assert verified["positions"][0]["economics_basis"] == "verified_metadata"


def test_verified_foreign_metadata_does_not_require_native_projection():
    result = calculate_aggregate_take_profit([
        _pos(basis="verified_metadata", account_sensitivity_required=True)
    ], 2.0)

    assert result["valid"] is True
    assert result["positions"][0]["recommended_tp"] == 102.0
    assert result["positions"][0]["economics_basis"] == "verified_metadata"


def test_native_and_observed_sources_remain_available():
    native = calculate_aggregate_take_profit([
        _pos(
            symbol="NATIVE", basis="blocked", account_sensitivity_required=True,
            account_sensitivity_profit=2.0, account_sensitivity_loss=2.0,
        )
    ], 4.0)
    observed = calculate_aggregate_take_profit([
        _pos(symbol="OBSERVED", basis="blocked", price_current=110.0, profit=10.0)
    ], 12.0)

    assert native["valid"] is True
    assert native["positions"][0]["recommended_tp"] == 102.0
    assert native["positions"][0]["economics_basis"] == "account_currency_projection"
    assert observed["valid"] is True
    assert observed["positions"][0]["recommended_tp"] == 112.0
    assert observed["positions"][0]["ratio_source"] == "observed_mt5_move"
    assert observed["positions"][0]["economics_basis"] == "account_currency_projection"


def test_blocked_metadata_cannot_infer_entry_price():
    result = calculate_aggregate_take_profit([
        _pos(basis="blocked", price_open=None, price_current=110.0, profit=10.0)
    ], 2.0)

    assert result["valid"] is False
    assert result["positions"][0]["recommended_tp"] is None
    assert result["positions"][0]["economics_basis"] == "blocked"


def test_mixed_basket_declares_per_symbol_bases():
    native = _pos(
        symbol="NATIVE", basis="blocked", account_sensitivity_required=True,
        account_sensitivity_profit=1.0, account_sensitivity_loss=1.0,
    )
    metadata = _pos(symbol="META", basis="verified_metadata")

    result = calculate_aggregate_take_profit([native, metadata], 4.0)

    assert result["valid"] is True
    assert result["economics_version"] == "1"
    assert result["economics_basis"] == "mixed"
    assert result["economics_bases"] == {
        "NATIVE": "account_currency_projection",
        "META": "verified_metadata",
    }


def test_mt5_service_economics_fields_use_account_server():
    payload = {
        "schema_version": "mt5-economics-policy/1",
        "economics_version": "1",
        "server": "SRV",
        "account_currency": "USD",
        "symbols": {
            "TEST": {
                "economics_version": "1",
                "economics_basis": "verified_metadata",
                "directional": False,
                "evidence": "test",
                "evidence_scope": "test",
            }
        },
    }
    service = mt5_module.MT5Service(economics_policy=EconomicsPolicy(payload))
    try:
        verified = service._economics_for("TEST", {"server": "SRV", "currency": "USD"})
        blocked = service._economics_for("TEST", {"server": "OTHER", "currency": "USD"})
    finally:
        service._mt5_owner_stop.set()
        service._mt5_owner_thread.join(2)

    assert verified["economics_basis"] == "verified_metadata"
    assert blocked["economics_basis"] == "blocked"
    assert blocked["economics_reason"] == "server_mismatch"
