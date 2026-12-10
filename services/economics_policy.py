"""Versioned, fail-closed economics evidence keyed by server and symbol."""
from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path
from typing import Any

ECONOMICS_VERSION = "1"
_POLICY_PATH = Path(__file__).resolve().parents[1] / "shared-contracts" / "mt5_economics.v1.json"


def _normalized(value: Any) -> str:
    return str(value or "").strip().upper()


def _blocked(reason: str) -> dict[str, Any]:
    return {
        "economics_version": ECONOMICS_VERSION,
        "economics_basis": "blocked",
        "directional": False,
        "evidence": None,
        "evidence_scope": None,
        "economics_reason": reason,
    }


class EconomicsPolicy:
    """Resolve reviewed metadata classifications without consulting prices or MT5."""

    def __init__(self, payload: dict[str, Any] | None):
        self.payload = payload if isinstance(payload, dict) else {}

    def resolve(self, symbol: str, server: str, account_currency: str) -> dict[str, Any]:
        payload = self.payload
        records = payload.get("symbols")
        if (payload.get("schema_version") != "mt5-economics-policy/1"
                or payload.get("economics_version") != ECONOMICS_VERSION
                or not isinstance(records, dict)
                or not _normalized(payload.get("server"))
                or not _normalized(payload.get("account_currency"))):
            return _blocked("invalid_policy")
        if _normalized(server) != _normalized(payload.get("server")):
            return _blocked("server_mismatch")
        if _normalized(account_currency) != _normalized(payload.get("account_currency")):
            return _blocked("account_currency_mismatch")
        record = records.get(_normalized(symbol))
        if not isinstance(record, dict):
            return _blocked("symbol_not_verified")
        if (record.get("economics_version") != ECONOMICS_VERSION
                or record.get("economics_basis") != "verified_metadata"):
            return _blocked("symbol_not_verified")
        return {
            "economics_version": ECONOMICS_VERSION,
            "economics_basis": "verified_metadata",
            "directional": bool(record.get("directional")),
            "evidence": record.get("evidence"),
            "evidence_scope": record.get("evidence_scope"),
            "economics_reason": "verified",
        }


@lru_cache(maxsize=1)
def default_economics_policy() -> EconomicsPolicy:
    try:
        payload = json.loads(_POLICY_PATH.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError, TypeError):
        payload = {}
    return EconomicsPolicy(payload)
