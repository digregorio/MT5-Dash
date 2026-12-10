import json
from pathlib import Path

import pytest

from services.economics_policy import ECONOMICS_VERSION, EconomicsPolicy, default_economics_policy


EXPECTED_SYMBOLS = {
    "USDJPY", "EURJPY", "EURCHF", "EURUSD", "GBPUSD", "AUDUSD", "XAUUSD",
    "JPN225", "HK50", "GER40", "UK100", "AUS200", "US30", "NAS100",
    "US500", "FRA40", "SWI20", "XAGUSD", "BTCUSD", "ETHUSD",
}


def _payload():
    return {
        "schema_version": "mt5-economics-policy/1",
        "economics_version": "1",
        "server": "SRV",
        "account_currency": "USD",
        "symbols": {
            "TEST": {
                "economics_version": "1",
                "economics_basis": "verified_metadata",
                "directional": True,
                "evidence": "two-stable-runs",
                "evidence_scope": "collector",
            }
        },
    }


def test_policy_resolves_exact_verified_symbol():
    result = EconomicsPolicy(_payload()).resolve("TEST", "SRV", "USD")

    assert result == {
        "economics_version": ECONOMICS_VERSION,
        "economics_basis": "verified_metadata",
        "directional": True,
        "evidence": "two-stable-runs",
        "evidence_scope": "collector",
        "economics_reason": "verified",
    }


@pytest.mark.parametrize("symbol,server,currency,reason", [
    ("TEST", "OTHER", "USD", "server_mismatch"),
    ("TEST", "SRV", "JPY", "account_currency_mismatch"),
    ("UNKNOWN", "SRV", "USD", "symbol_not_verified"),
])
def test_policy_rejects_wrong_server_currency_and_symbol(symbol, server, currency, reason):
    result = EconomicsPolicy(_payload()).resolve(symbol, server, currency)

    assert result["economics_version"] == "1"
    assert result["economics_basis"] == "blocked"
    assert result["directional"] is False
    assert result["economics_reason"] == reason


@pytest.mark.parametrize("payload", [None, {}, {"schema_version": "wrong"}, {"symbols": []}])
def test_malformed_policy_is_blocked(payload):
    result = EconomicsPolicy(payload).resolve("TEST", "SRV", "USD")

    assert result["economics_basis"] == "blocked"
    assert result["economics_reason"] == "invalid_policy"


def test_default_contract_has_reviewed_matrix_and_scopes():
    policy = default_economics_policy()

    assert set(policy.payload["symbols"]) == EXPECTED_SYMBOLS
    for symbol in EXPECTED_SYMBOLS:
        record = policy.payload["symbols"][symbol]
        assert record["economics_version"] == "1"
        assert record["economics_basis"] == "verified_metadata"
        assert record["evidence"]
        assert record["evidence_scope"]
    assert policy.payload["symbols"]["USDJPY"]["directional"] is True
    assert policy.payload["symbols"]["BTCUSD"]["evidence_scope"] == "current_account_buy_sell"
    assert policy.payload["symbols"]["ETHUSD"]["evidence_scope"] == "same_server_secondary_sell_only"


def _keys(value):
    if isinstance(value, dict):
        for key, item in value.items():
            yield key
            yield from _keys(item)
    elif isinstance(value, list):
        for item in value:
            yield from _keys(item)


def test_contract_has_no_login_or_frozen_prices():
    path = Path("shared-contracts/mt5_economics.v1.json")
    payload = json.loads(path.read_text(encoding="utf-8"))
    keys = set(_keys(payload))

    assert "login" not in keys and "login_sha256" not in keys
    assert not keys & {"bid", "ask", "price", "trade_tick_size", "trade_tick_value"}
