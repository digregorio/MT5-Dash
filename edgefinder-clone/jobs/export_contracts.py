"""Export the versioned JSON contracts that sibling systems consume.

The MetaTrader Dash never imports EdgeFinder code; it reads these files:

* ``instrument_aliases.v1.json`` — canonical symbol -> aliases, plus the
  distinct instruments that must never be merged (``GC`` is not ``XAUUSD``).
* ``universe.v1.json`` — the catalog universe (symbol, class, subclass).
* ``context.v1.json`` — scanner score/direction per symbol and the next
  high-impact calendar events. Best effort: a provider failure yields
  ``status: degraded`` with whatever could be computed, never an exception.

Every payload carries ``schema_version``, ``generated_at``, ``source`` and
``status`` so consumers can refuse stale or fixture-backed data.

Usage::

    py -m jobs.export_contracts            # all contracts
    py -m jobs.export_contracts --only aliases,universe
"""
from __future__ import annotations

import argparse
import json
import logging
import os
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import config
from api import aliases
from api.catalog import ASSETS

logger = logging.getLogger(__name__)
UTC = timezone.utc


def _now() -> str:
    return datetime.now(tz=UTC).isoformat(timespec="seconds")


def _atomic_write(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temp_name = tempfile.mkstemp(dir=str(path.parent), suffix=".json")
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
            json.dump(payload, handle, ensure_ascii=False, indent=2, default=str)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp_name, path)
    except OSError:
        if os.path.exists(temp_name):
            os.remove(temp_name)
        raise


def build_aliases_contract() -> dict[str, Any]:
    return {
        "schema_version": 1,
        "contract": "instrument_aliases",
        "generated_at": _now(),
        "source": "edgefinder-clone/api/aliases.py",
        "status": "live",
        "aliases": {symbol: sorted(set(names)) for symbol, names in aliases.CATALOG_ALIASES.items()},
        "distinct_instruments": dict(aliases.DISTINCT_INSTRUMENTS),
        "reference_only": dict(aliases.REFERENCE_ONLY),
        "suffixes": list(getattr(aliases, "_SUFFIXES", ())),
    }


def build_universe_contract() -> dict[str, Any]:
    items = []
    for asset in ASSETS:
        items.append({
            "symbol": asset["symbol"],
            "name": asset.get("name"),
            "asset_class": asset.get("asset_class"),
            "subclass": asset.get("subclass"),
            "sector": asset.get("sector"),
            "currency": asset.get("currency"),
            "aliases": list(asset.get("aliases") or []),
        })
    return {
        "schema_version": 1,
        "contract": "universe",
        "generated_at": _now(),
        "source": "edgefinder-clone/api/catalog.py",
        "status": "live",
        "count": len(items),
        "items": items,
    }


def build_context_contract() -> dict[str, Any]:
    """Score/direction per symbol and upcoming high-impact events."""
    status = "live"
    warnings: list[str] = []
    scores: list[dict[str, Any]] = []
    try:
        from api.catalog import build_asset_overview
        from api import market_data_service

        live = market_data_service.live_provider_enabled()
        if not live:
            status = "fixture"
            warnings.append("market data provider disabled: scores derive from development fixtures")
        for asset in ASSETS:
            try:
                overview = build_asset_overview(asset)
                quote = overview["quote"]
                quality = overview.get("quality")
                # Prefer the stored last-good quote: a cached live snapshot
                # proves the provider actually answered for this symbol.
                try:
                    snapshot = market_data_service.cached_snapshot(
                        asset["symbol"], "ohlcv", timeframe="1D", points=90)
                    if snapshot is not None:
                        quote = market_data_service.render_quote(asset, snapshot)
                        quality = "live" if quote.get("status") == "live" else "delayed"
                except Exception:  # noqa: BLE001 - quote fallback stays fixture
                    pass
                scores.append({
                    "symbol": asset["symbol"],
                    "score": overview["score"]["score"],
                    "direction": overview["score"]["direction"],
                    "completeness": overview["score"]["completeness"],
                    "last_price": quote["last_price"],
                    "quality": quality,
                })
            except Exception as exc:  # noqa: BLE001 - one symbol must not break the contract
                warnings.append(f"{asset['symbol']}: {exc}")
    except Exception as exc:  # noqa: BLE001
        status = "degraded"
        warnings.append(f"scanner unavailable: {exc}")

    # E0: derive status from actual per-score quality, never label fixture as live.
    qualities = [str(s.get("quality") or "unknown").lower() for s in scores]
    live_n = sum(1 for q in qualities if q in {"live", "delayed"})
    fixture_n = sum(1 for q in qualities if q == "fixture")
    if scores and live_n == 0:
        if status == "live":
            warnings.append(f"all {len(scores)} scores are fixture-backed: downgrading status live->fixture")
        status = "fixture"
    elif fixture_n and live_n:
        warnings.append(f"mixed quality: {live_n} live/delayed, {fixture_n} fixture")
        if status == "live":
            status = "mixed"

    events: list[dict[str, Any]] = []
    try:
        from datetime import datetime as _dt, timezone as _tz

        from api import macro_service

        payload = macro_service.get_calendar(currency="all", impact="high")
        now = _dt.now(tz=_tz.utc)
        seen: set[tuple[str, str]] = set()
        for item in payload.get("items", payload.get("events", [])) or []:
            stamp = item.get("scheduled_at") or item.get("time") or item.get("date")
            try:
                when = _dt.fromisoformat(str(stamp).replace("Z", "+00:00"))
                if when.tzinfo is None:
                    when = when.replace(tzinfo=_tz.utc)
                if (when - now).total_seconds() < -300:
                    continue  # past events are never "upcoming"
            except (ValueError, TypeError):
                continue
            key = (str(item.get("title") or item.get("event")), str(stamp))
            if key in seen:
                continue
            seen.add(key)
            events.append({
                "title": item.get("title") or item.get("event"),
                "currency": item.get("currency"),
                "impact": item.get("impact") or item.get("importance"),
                "scheduled_at": stamp,
                "actual": item.get("actual"),
                "forecast": item.get("forecast"),
                "previous": item.get("previous"),
                "source": item.get("source"),
                "status": item.get("status"),
            })
        events.sort(key=lambda e: str(e.get("scheduled_at") or ""))
        cal_status = payload.get("status")
        if cal_status == "fixture":
            warnings.append("calendar derives from fixtures")
            if status == "live":
                status = "mixed"
        elif cal_status == "live" and not events:
            warnings.append("live calendar answered with no upcoming high-impact events")
    except Exception as exc:  # noqa: BLE001
        warnings.append(f"calendar unavailable: {exc}")
        if status == "live":
            status = "degraded"

    return {
        "schema_version": 1,
        "contract": "context",
        "generated_at": _now(),
        "source": "edgefinder-clone (scanner + calendar)",
        "status": status,
        "warnings": warnings,
        "quality_summary": {"live": live_n, "fixture": fixture_n, "total": len(scores)},
        "scores": scores,
        "high_impact_events": events[:100],
    }


BUILDERS = {
    "aliases": ("instrument_aliases.v1.json", build_aliases_contract),
    "universe": ("universe.v1.json", build_universe_contract),
    "context": ("context.v1.json", build_context_contract),
}


def export(only: set[str] | None = None, target: Path | None = None) -> dict[str, str]:
    target = target or Path(config.SHARED_CONTRACTS_DIR)
    written: dict[str, str] = {}
    for name, (filename, builder) in BUILDERS.items():
        if only and name not in only:
            continue
        payload = builder()
        path = target / filename
        _atomic_write(path, payload)
        written[name] = str(path)
        logger.info("contract %s -> %s (%s)", name, path, payload.get("status"))
    return written


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    parser = argparse.ArgumentParser(description="Export shared JSON contracts")
    parser.add_argument("--only", default="", help="Comma-separated subset: aliases,universe,context")
    parser.add_argument("--target", default="", help="Output directory (default: SHARED_CONTRACTS_DIR)")
    args = parser.parse_args(argv)
    only = {part.strip() for part in args.only.split(",") if part.strip()} or None
    written = export(only, Path(args.target) if args.target else None)
    for name, path in written.items():
        print(f"{name}: {path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
