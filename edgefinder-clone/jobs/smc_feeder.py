"""Intraday bar feed (Phase 8) — SMC/ICT structure canvas.

SMC/ICT engine (Phase 9) reads M15/H1/H4 bars; the Phase 3 store only holds
daily bars plus a shallow 4H last-good slot. This feed persists a durable,
merged intraday series per symbol/timeframe under
``data/store/smc_bars/<SYMBOL>/<TF>.json`` (atomic writes, never shrinks).

Behavior:
1. live mode (``INTRA_DAY_ENABLED=1`` + provider key): fetch each
   symbol/timeframe through the existing Twelve Data path (rate-limited,
   allowlist bypassed on purpose — ``INTRA_DAY_SYMBOLS`` is its own gate);
2. fixture mode (``EF_SMC_MODE=fixture`` or no provider): deterministic
   synthetic bars from ``api.catalog.build_chart`` labeled ``fixture``;
3. merge by timestamp (newest wins), then sort — a short fetch can never
   wipe a deeper stored series.

CLI::

    py -m jobs.smc_feeder                # sweep configured symbols
    py -m jobs.smc_feeder --fixture      # seed offline
    py -m jobs.smc_feeder --symbols XAUUSD --timeframes 15M,1H
"""
from __future__ import annotations

import argparse
import json
import logging
import os
from datetime import datetime, timezone
from pathlib import Path

import config

logger = logging.getLogger("smc_feeder")
UTC = timezone.utc


def _smc_dir() -> Path:
    return Path(config.STORE_DIR) / "smc_bars"


def _path(symbol: str, timeframe: str) -> Path:
    return _smc_dir() / symbol.strip().upper() / f"{timeframe.strip().upper()}.json"


def load_smc_bars(symbol: str, timeframe: str) -> dict | None:
    """Stored intraday series for one symbol/timeframe, or None."""
    try:
        payload = json.loads(_path(symbol, timeframe).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    if not isinstance(payload, dict) or not payload.get("records"):
        return None
    return payload


def _merge(existing: list[dict], incoming: list[dict]) -> list[dict]:
    """Union by timestamp, incoming wins; never shrink the stored series."""
    merged = {row.get("timestamp"): row for row in existing if row.get("timestamp")}
    for row in incoming:
        if row.get("timestamp"):
            merged[row["timestamp"]] = row
    return sorted(merged.values(), key=lambda row: row["timestamp"])


def save_smc_bars(symbol: str, timeframe: str, bars: list[dict], source: str,
                  status: str) -> dict:
    """Atomic merge-write of one symbol/timeframe series.

    Ponytail: reuse data.store._atomic_write_json instead of a second writer —
    it already handles the Windows replace-retry dance.
    """
    from data.store import _atomic_write_json, _read_json

    normalized = symbol.strip().upper()
    tf = timeframe.strip().upper()
    path = _path(normalized, tf)
    existing_payload = _read_json(path)
    existing = existing_payload.get("records", []) if isinstance(existing_payload, dict) else []
    records = _merge(existing, bars)
    _atomic_write_json(path, {
        "symbol": normalized,
        "timeframe": tf,
        "source": source,
        "status": status,
        "stale_after_hours": config.INTRA_DAY_STALE_MULT.get(tf, 6),
        "record_count": len(records),
        "updated_at": datetime.now(tz=UTC).isoformat(timespec="seconds"),
        "records": records,
    })
    return {"symbol": normalized, "timeframe": tf, "records": len(records)}


def _fixture_bars(symbol: str, timeframe: str, points: int) -> tuple[list[dict], str]:
    from api.catalog import ASSETS, build_chart

    asset = next((item for item in ASSETS if item["symbol"].upper() == symbol.upper()), None)
    if asset is None:
        raise ValueError(f"unknown symbol '{symbol}' (not in catalog)")
    chart = build_chart(asset, timeframe, points)
    return [
        {
            "timestamp": bar["timestamp"],
            "open": bar["open"],
            "high": bar["high"],
            "low": bar["low"],
            "close": bar["close"],
            "volume": bar["volume"],
        }
        for bar in chart["bars"]
    ], str(chart["source"])


def _live_bars(symbol: str, timeframe: str, points: int) -> tuple[list[dict], str]:
    from api import market_data_service

    snapshot = market_data_service.fetch_intraday_snapshot(
        symbol, timeframe, points=points, blocking=True,
    )
    if snapshot is None:
        raise RuntimeError(f"intraday fetch failed for {symbol}/{timeframe}")
    return [
        {
            "timestamp": record.timestamp.isoformat(),
            "open": round(record.open, 5),
            "high": round(record.high, 5),
            "low": round(record.low, 5),
            "close": round(record.close, 5),
            "volume": record.volume,
        }
        for record in snapshot["records"]
    ], str(snapshot.get("source") or "provider")


def _fixture_mode() -> bool:
    return config.EF_SMC_MODE == "fixture" or not config.LIVE_PROVIDER_ENABLED


def sweep(symbols: list[str] | None = None, timeframes: list[str] | None = None,
          force_fixture: bool = False) -> dict:
    """Fetch + merge every configured symbol/timeframe. Per-cell failures are
    collected, never raised: one unmapped symbol must not abort the sweep."""
    targets = [s.strip().upper() for s in (symbols or config.INTRA_DAY_SYMBOLS) if s.strip()]
    frames = [tf.strip().upper() for tf in (timeframes or config.INTRA_DAY_TIMEFRAMES) if tf.strip()]
    fixture = force_fixture or _fixture_mode()
    stored = failed = 0
    errors: list[str] = []
    for symbol in targets:
        for timeframe in frames:
            points = config.INTRA_DAY_POINTS.get(timeframe, 200)
            try:
                bars, source = (_fixture_bars if fixture else _live_bars)(symbol, timeframe, points)
                save_smc_bars(symbol, timeframe, bars, source, "fixture" if fixture else "live")
                stored += 1
            except Exception as exc:  # noqa: BLE001 - one cell must never abort the sweep
                failed += 1
                errors.append(f"{symbol}/{timeframe}: {exc}")
                logger.warning("smc feeder cell failed %s/%s: %s", symbol, timeframe, exc)
    result: dict = {"mode": "fixture" if fixture else "live",
                    "stored": stored, "failed": failed, "requested": len(targets) * len(frames)}
    if errors:
        result["errors"] = errors[:10]
    if stored == 0 and failed:
        raise RuntimeError(f"smc feeder sweep failed for all cells: {errors[0]}")
    return result


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    parser = argparse.ArgumentParser(description="SMC intraday bar feed")
    parser.add_argument("--symbols", help="comma-separated override")
    parser.add_argument("--timeframes", help="comma-separated override (e.g. 15M,1H,4H)")
    parser.add_argument("--fixture", action="store_true", help="seed offline fixtures")
    args = parser.parse_args(argv)
    result = sweep(
        symbols=args.symbols.split(",") if args.symbols else None,
        timeframes=args.timeframes.split(",") if args.timeframes else None,
        force_fixture=args.fixture,
    )
    print(json.dumps(result))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
