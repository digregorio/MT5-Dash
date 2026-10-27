"""PO3/AMD classifier tests."""
from services.ict.po3 import classify_po3


def _bars(count, base=100.0, spread=0.5):
    """Tight consolidation bars."""
    return [{"time": f"2026-10-27T0{i % 24}:00", "high": base + spread, "low": base - spread,
             "open": base, "close": base + (0.1 if i % 2 else -0.1), "volume": 10} for i in range(count)]


def test_full_amd_sequence():
    bars = _bars(12)  # accumulation: tight range before sweep
    sweep = {"index": 12, "wick": 1.5, "raid_bars": 1, "pool": "asia_high", "time": "t"}
    bars.append({"time": "t12", "high": 103.0, "low": 100.0, "close": 100.2})   # manipulation raid
    bars.append({"time": "t13", "high": 105.0, "low": 100.2, "close": 104.8})   # distribution
    mss = {"index": 13, "type": "close", "price": 104.0, "time": "t13"}
    disp = {"index": 13, "atr_multiple": 2.5, "fvg": True}
    out = classify_po3(bars, sweep, mss, disp, atr=1.0, killzone="london_kz", direction="long")
    assert out["accumulation"]["present"] and out["accumulation"]["bars"] >= 6
    assert out["manipulation"]["present"] and out["manipulation"]["wick_atr"] == 1.5
    assert out["distribution"]["present"] and out["distribution"]["fvg"]
    assert out["phase"] == "distribution"
    assert out["sequence_ok"] is True
    assert out["quality"] == "full"
    assert out["killzone"] == "london_kz"


def test_no_accumulation_still_labels_md():
    bars = [{"time": "t", "high": 100 + i, "low": 99 + i, "close": 100 + i} for i in range(12)]
    sweep = {"index": 12, "wick": 1.0, "raid_bars": 1}
    bars.append({"time": "t12", "high": 120.0, "low": 111.0, "close": 119.0})
    mss = {"index": 13, "type": "close", "price": 119.0}
    disp = {"index": 13, "atr_multiple": 2.0}
    out = classify_po3(bars, sweep, mss, disp, atr=1.0)
    assert out["accumulation"]["present"] is False  # trending bars are not compression
    assert out["sequence_ok"] is False
    assert out["quality"] == "md"


def test_missing_disp_and_never_raises():
    out = classify_po3([{"time": "t", "high": 100, "low": 99, "close": 100}], None, None, None, 1.0)
    assert out["phase"] == "indefinido" and out["sequence_ok"] is False
    out2 = classify_po3([], {"index": 1, "wick": None}, {"index": 2}, None, None)
    assert out2["manipulation"]["present"] is True
