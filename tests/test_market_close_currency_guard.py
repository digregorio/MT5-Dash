"""Projected swap must not assume tick metadata is account currency."""
from services.market_close_service import SWAP_MODE_POINTS, swap_one_night


def _info(account_currency, profit_currency):
    return {
        "point": 0.01,
        "trade_tick_size": 0.01,
        "trade_tick_value": 1.0,
        "trade_contract_size": 1.0,
        "currency_base": "JPY",
        "currency_profit": profit_currency,
        "account_currency": account_currency,
        "price": 100.0,
        "swap_mode": SWAP_MODE_POINTS,
        "swap_long": -2.0,
        "swap_short": 1.0,
    }


def test_swap_point_value_rejects_currency_mismatch():
    result = swap_one_night(_info("USD", "JPY"), "long", 2.0)

    assert result["amount"] is None
    assert result["exact"] is False


def test_swap_point_value_rejects_missing_account_currency():
    result = swap_one_night(_info(None, "JPY"), "long", 2.0)

    assert result["amount"] is None
    assert result["exact"] is False


def test_swap_point_value_same_currency_is_preserved():
    result = swap_one_night(_info("JPY", "JPY"), "long", 2.0)

    assert result["amount"] == -4.0
    assert result["exact"] is True
    assert result["currency"] == "JPY"
