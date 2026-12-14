"""Reproducible, read-only event study for AEI-004.

The source exports are UTC+0 with no DST adjustment.  The strategy clock is
converted from UTC to America/New_York before applying the event windows.

This module deliberately measures an event, not a tradable backtest: it has no
entry, stop, target sizing, spread, commission, slippage, or order simulation.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
from dataclasses import asdict, dataclass, field
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Iterable
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd


NY = ZoneInfo("America/New_York")
UTC = timezone.utc
RANGE_START = 8 * 60 + 12
RANGE_END = 9 * 60 + 12
PREOPEN_END = 9 * 60 + 30
POST_END = 16 * 60
FULL_WINDOW_LAST_MINUTE = POST_END - 1

ASSET_MAP = {
    "BTCUSD": "BTCUSD",
    "USATECHIDXUSD": "NAS100-equivalent-export",
    "USA500IDXUSD": "US500-equivalent-export",
    "USA30IDXUSD": "US30-equivalent-export",
    "XAUUSD": "XAUUSD",
    "GBPUSD": "GBPUSD",
}


def utc_to_ny(timestamp: datetime) -> datetime:
    """Convert an aware UTC timestamp using the IANA New York timezone."""

    if timestamp.tzinfo is None:
        raise ValueError("timestamp must be timezone-aware")
    return timestamp.astimezone(NY)


def _minute_label(minute: int) -> str:
    return f"{minute // 60:02d}:{minute % 60:02d}:00"


def _time_label(session_date: str, minute: int) -> str:
    return f"{session_date} {_minute_label(minute)}"


@dataclass
class DayState:
    asset: str
    source_file: str
    session_date: str
    range_minutes: set[int] = field(default_factory=set)
    range_high: float | None = None
    range_low: float | None = None
    preopen_up: bool = False
    preopen_down: bool = False
    trigger: str | None = None
    trigger_minute: int | None = None
    opposite_reached: bool = False
    opposite_minute: int | None = None
    post_bars: int = 0
    post_minutes: set[int] = field(default_factory=set)
    post_both_bars: int = 0

    def add(self, timestamp_utc: datetime, high: float, low: float) -> None:
        """Add one UTC M1 bar, converting its wall-clock minute to New York."""

        local = utc_to_ny(timestamp_utc)
        self.add_local(local.date().isoformat(), local.hour * 60 + local.minute, high, low)

    def add_local(self, local_date: str, minute: int, high: float, low: float) -> None:
        """Add a bar when the caller already performed the vectorized conversion."""

        if local_date != self.session_date:
            raise ValueError(f"bar date {local_date} does not match {self.session_date}")

        if RANGE_START <= minute < RANGE_END:
            self.range_minutes.add(minute)
            self.range_high = high if self.range_high is None else max(self.range_high, high)
            self.range_low = low if self.range_low is None else min(self.range_low, low)
            return

        if RANGE_END <= minute < PREOPEN_END:
            if self.range_high is not None and high > self.range_high:
                self.preopen_up = True
            if self.range_low is not None and low < self.range_low:
                self.preopen_down = True
            return

        if PREOPEN_END <= minute < POST_END:
            self.post_bars += 1
            self.post_minutes.add(minute)
            if self.range_high is None or self.range_low is None:
                return

            up = high > self.range_high
            down = low < self.range_low
            if up and down:
                self.post_both_bars += 1

            if self.trigger is None:
                if up and down:
                    self.trigger = "ambiguous"
                    self.trigger_minute = minute
                elif up:
                    self.trigger = "up"
                    self.trigger_minute = minute
                elif down:
                    self.trigger = "down"
                    self.trigger_minute = minute
                return

            if self.trigger == "up" and down and not self.opposite_reached:
                self.opposite_reached = True
                self.opposite_minute = minute
            elif self.trigger == "down" and up and not self.opposite_reached:
                self.opposite_reached = True
                self.opposite_minute = minute


def finalize_day(state: DayState) -> dict[str, Any]:
    """Turn one day's state into a serializable event record."""

    trigger_minute = state.trigger_minute
    opposite_minute = state.opposite_minute
    return {
        "asset": state.asset,
        "source_file": state.source_file,
        "session_date": state.session_date,
        "range_bars": len(state.range_minutes),
        "range_complete": len(state.range_minutes) == RANGE_END - RANGE_START,
        "range_high": state.range_high,
        "range_low": state.range_low,
        "range_size": (
            state.range_high - state.range_low
            if state.range_high is not None and state.range_low is not None
            else None
        ),
        "preopen_break_up": state.preopen_up,
        "preopen_break_down": state.preopen_down,
        "preopen_break": state.preopen_up or state.preopen_down,
        "trigger": state.trigger or "none",
        "trigger_time_ny": _time_label(state.session_date, trigger_minute)
        if trigger_minute is not None
        else None,
        "opposite_reached": bool(state.opposite_reached),
        "opposite_time_ny": _time_label(state.session_date, opposite_minute)
        if opposite_minute is not None
        else None,
        "time_to_opposite_minutes": (
            opposite_minute - trigger_minute
            if trigger_minute is not None and opposite_minute is not None
            else None
        ),
        "post_bars": state.post_bars,
        "post_unique_minutes": len(state.post_minutes),
        "post_last_minute_ny": max(state.post_minutes) if state.post_minutes else None,
        "window_reaches_15_59": FULL_WINDOW_LAST_MINUTE in state.post_minutes,
        "post_both_bars": state.post_both_bars,
    }


def _asset_for_path(path: Path) -> str:
    stem = path.name.split("_M1_", 1)[0]
    return ASSET_MAP.get(stem, stem)


def _sha256(path: Path, block_size: int = 1024 * 1024) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while block := handle.read(block_size):
            digest.update(block)
    return digest.hexdigest()


def _expected_anchor_targets(asset: str) -> dict[str, str]:
    targets: dict[str, str] = {}
    if asset.endswith("equivalent-export"):
        for local_date in ("2022-01-03", "2022-07-01", "2025-01-02", "2025-07-01", "2026-01-02", "2026-07-01"):
            local = datetime.fromisoformat(f"{local_date} 09:30:00").replace(tzinfo=NY)
            utc = local.astimezone(UTC)
            targets[f"cash_open_{local_date}"] = utc.isoformat()
    if asset == "GBPUSD":
        for local_date in ("2022-01-02", "2022-07-03", "2025-01-05", "2025-07-06"):
            # The reference is the commonly observed Sunday 17:00 New York reopen.
            local = datetime.fromisoformat(f"{local_date} 17:00:00").replace(tzinfo=NY)
            targets[f"sunday_reopen_{local_date}"] = local.astimezone(UTC).isoformat()
    return targets


def _series_iso(value: pd.Timestamp | None) -> str | None:
    return value.isoformat() if value is not None else None


def analyze_file(path: Path, chunk_size: int = 250_000) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Read one export in chunks and return its audit plus daily event rows."""

    asset = _asset_for_path(path)
    states: dict[str, DayState] = {}
    targets = _expected_anchor_targets(asset)
    target_timestamps = {
        pd.Timestamp(value).strftime("%Y-%m-%d %H:%M:%S%z") for value in targets.values()
    }
    found_targets: set[str] = set()
    total_rows = 0
    first_utc: pd.Timestamp | None = None
    last_utc: pd.Timestamp | None = None
    previous_timestamp: pd.Timestamp | None = None
    duplicate_timestamps = 0
    backwards_timestamps = 0
    gap_count_gt_60s = 0
    max_gap_seconds = 0.0
    non_minute_timestamps = 0
    invalid_price_rows = 0

    usecols = ["<DATE>", "<TIME>", "<HIGH>", "<LOW>"]
    for chunk in pd.read_csv(path, sep="\t", usecols=usecols, chunksize=chunk_size):
        raw_time = chunk["<DATE>"].astype(str) + " " + chunk["<TIME>"].astype(str)
        timestamps = pd.to_datetime(
            raw_time,
            format="%Y.%m.%d %H:%M:%S",
            utc=True,
            errors="raise",
        )
        values_high = pd.to_numeric(chunk["<HIGH>"], errors="coerce").to_numpy(dtype=float)
        values_low = pd.to_numeric(chunk["<LOW>"], errors="coerce").to_numpy(dtype=float)
        invalid_price_rows += int((~np.isfinite(values_high) | ~np.isfinite(values_low)).sum())

        if len(timestamps):
            diffs = timestamps.diff().dt.total_seconds().to_numpy()
            if previous_timestamp is not None:
                boundary_diff = (timestamps.iloc[0] - previous_timestamp).total_seconds()
                diffs = np.concatenate((np.array([boundary_diff], dtype=float), diffs[1:]))
            duplicate_timestamps += int((diffs == 0).sum())
            backwards_timestamps += int((diffs < 0).sum())
            positive_diffs = diffs[diffs > 0]
            if len(positive_diffs):
                gap_count_gt_60s += int((positive_diffs > 60).sum())
                max_gap_seconds = max(max_gap_seconds, float(positive_diffs.max()))
            non_minute = (
                (timestamps.dt.second != 0)
                | (timestamps.dt.microsecond != 0)
                | (timestamps.dt.nanosecond != 0)
            )
            non_minute_timestamps += int(non_minute.sum())
            previous_timestamp = timestamps.iloc[-1]

        total_rows += len(chunk)
        first_utc = timestamps.iloc[0] if first_utc is None and len(timestamps) else first_utc
        if len(timestamps):
            last_utc = timestamps.iloc[-1]

        timestamp_strings = timestamps.dt.strftime("%Y-%m-%d %H:%M:%S%z").to_numpy()
        for timestamp_string in target_timestamps.intersection(timestamp_strings):
            found_targets.add(timestamp_string)

        local = timestamps.dt.tz_convert(NY)
        minute_of_day = (local.dt.hour * 60 + local.dt.minute).to_numpy(dtype=np.int16)
        relevant = (minute_of_day >= RANGE_START) & (minute_of_day < POST_END)
        if not relevant.any():
            continue

        local_dates = local.dt.date.to_numpy()
        for local_date, minute, high, low in zip(
            local_dates[relevant],
            minute_of_day[relevant],
            values_high[relevant],
            values_low[relevant],
        ):
            if not np.isfinite(high) or not np.isfinite(low):
                continue
            session_date = local_date.isoformat()
            state = states.get(session_date)
            if state is None:
                state = DayState(asset=asset, source_file=path.name, session_date=session_date)
                states[session_date] = state
            state.add_local(session_date, int(minute), float(high), float(low))

    records = [finalize_day(state) for state in states.values()]
    records.sort(key=lambda row: row["session_date"])
    found_by_name = {
        name: pd.Timestamp(value).strftime("%Y-%m-%d %H:%M:%S%z") in found_targets
        for name, value in targets.items()
    }
    audit = {
        "asset": asset,
        "source_file": path.name,
        "source_path": str(path),
        "sha256": _sha256(path),
        "bytes": path.stat().st_size,
        "rows": total_rows,
        "first_utc": _series_iso(first_utc),
        "last_utc": _series_iso(last_utc),
        "duplicate_timestamps": duplicate_timestamps,
        "backwards_timestamps": backwards_timestamps,
        "gap_count_gt_60s": gap_count_gt_60s,
        "max_gap_seconds": max_gap_seconds,
        "non_minute_timestamps": non_minute_timestamps,
        "invalid_price_rows": invalid_price_rows,
        "anchor_targets_utc": targets,
        "anchor_targets_found": found_by_name,
        "observed_session_dates": len(records),
    }
    return audit, records


def summarize_records(records: Iterable[dict[str, Any]]) -> dict[str, Any]:
    rows = list(records)
    range_complete = [row for row in rows if row["range_complete"]]
    evaluation_eligible = [
        row for row in range_complete if row["window_reaches_15_59"]
    ]
    triggered = [row for row in evaluation_eligible if row["trigger"] in {"up", "down"}]
    up = [row for row in triggered if row["trigger"] == "up"]
    down = [row for row in triggered if row["trigger"] == "down"]

    def rate(items: list[dict[str, Any]]) -> float | None:
        return sum(bool(row["opposite_reached"]) for row in items) / len(items) if items else None

    return {
        "observed_session_dates": len(rows),
        "range_complete_days": len(range_complete),
        "evaluation_eligible_days": len(evaluation_eligible),
        "preopen_break_days": sum(bool(row["preopen_break"]) for row in evaluation_eligible),
        "up_triggers": len(up),
        "down_triggers": len(down),
        "ambiguous_triggers": sum(row["trigger"] == "ambiguous" for row in evaluation_eligible),
        "no_trigger_days": sum(row["trigger"] == "none" for row in evaluation_eligible),
        "triggered_days": len(triggered),
        "opposite_reached_days": sum(bool(row["opposite_reached"]) for row in triggered),
        "opposite_rate_all_triggers": rate(triggered),
        "opposite_rate_up": rate(up),
        "opposite_rate_down": rate(down),
        "same_bar_both_break_days": sum(row["post_both_bars"] > 0 for row in evaluation_eligible),
        "censored_after_range_complete": len(range_complete) - len(evaluation_eligible),
    }


def run(data_dir: Path, output_dir: Path) -> dict[str, Any]:
    files = sorted(data_dir.glob("*_M1_*.csv"))
    if not files:
        raise FileNotFoundError(f"No *_M1_*.csv exports found in {data_dir}")

    output_dir.mkdir(parents=True, exist_ok=True)
    all_audits: list[dict[str, Any]] = []
    all_records: list[dict[str, Any]] = []
    summaries: dict[str, dict[str, Any]] = {}
    for path in files:
        audit, records = analyze_file(path)
        all_audits.append(audit)
        all_records.extend(records)
        summaries[audit["asset"]] = summarize_records(records)

    rows_path = output_dir / "daily_event_rows.csv"
    fieldnames = sorted({key for record in all_records for key in record})
    with rows_path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(all_records)

    report = {
        "generated_utc": datetime.now(UTC).isoformat(),
        "timezone_input": "UTC+0, no DST, per caller's Dukascopy/FreeTickDataMT5 export metadata",
        "strategy_timezone": "America/New_York",
        "protocol": {
            "range_ny": "[08:12, 09:12)",
            "first_break_ny": "first strict high > range_high or low < range_low at [09:30, 16:00)",
            "opposite_touch": "up trigger requires low <= range_low; down trigger requires high >= range_high",
            "ambiguous_bar": "a first post-open bar crossing both range extremes is excluded from directional trigger rates",
            "range_complete": "60 unique M1 minute labels in the range window",
            "evaluation_eligible": "range complete and at least one bar at NY 15:59; internal gaps are reported, not silently filled",
            "not_a_backtest": True,
        },
        "files": all_audits,
        "summaries": summaries,
        "outputs": {"daily_event_rows": str(rows_path)},
    }
    report_path = output_dir / "report.json"
    report_path.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-dir", type=Path, default=Path("1M Data"))
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=Path("docs/forensics/evidence/aei004-event-study-2026-12-12"),
    )
    args = parser.parse_args()
    report = run(args.data_dir, args.output_dir)
    print(json.dumps(report["summaries"], indent=2, ensure_ascii=False))
    print(f"Wrote {args.output_dir / 'report.json'}")
    print(f"Wrote {args.output_dir / 'daily_event_rows.csv'}")


if __name__ == "__main__":
    main()
