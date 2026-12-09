"""Offline contract for the read-only MT5 economics collector."""
import builtins
import hashlib
import importlib.util
import json
from pathlib import Path
from types import SimpleNamespace as NS

import pytest


class FakeMT5:
    ORDER_TYPE_BUY = 0
    ORDER_TYPE_SELL = 1

    def __init__(self, info=None, *, native_scale=1.0, native_zero=False, native_directional=False, trade_expert=False):
        self.info = info or _info()
        self.native_scale = native_scale
        self.native_zero = native_zero
        self.native_directional = native_directional
        self.trade_expert = trade_expert
        self.calls = []

    def __getattr__(self, name):
        raise AssertionError(f"Forbidden MT5 call: {name}")

    def initialize(self):
        self.calls.append("initialize")
        return True

    def terminal_info(self):
        self.calls.append("terminal_info")
        return NS(build=4567, name="Fake Terminal")

    def account_info(self):
        self.calls.append("account_info")
        return NS(
            login=12345, currency="USD", server="Pepperstone-Demo",
            company="Pepperstone", currency_digits=2, margin_mode=0,
            trade_allowed=True, trade_expert=self.trade_expert,
        )

    def symbols_get(self):
        self.calls.append("symbols_get")
        return (self.info,) if self.info is not None else tuple()

    def symbol_info(self, symbol):
        self.calls.append(("symbol_info", symbol))
        return self.info if self.info is not None and symbol == self.info.name else None

    def symbol_info_tick(self, symbol):
        self.calls.append(("symbol_info_tick", symbol))
        return NS(bid=100.0, ask=100.02, last=100.01)

    def order_calc_profit(self, action, symbol, volume, price_open, price_close):
        self.calls.append(("order_calc_profit", symbol, action, volume, price_open, price_close))
        if self.native_zero:
            return 0.0
        direction = 1 if action == self.ORDER_TYPE_BUY else -1
        raw = direction * (price_close - price_open) / self.info.trade_tick_size * volume
        if self.native_directional:
            tick_value = self.info.trade_tick_value_profit if raw >= 0 else self.info.trade_tick_value_loss
        else:
            tick_value = self.info.trade_tick_value
        return raw * tick_value * self.native_scale


def _info(**overrides):
    values = {
        "name": "TESTUSD",
        "visible": True,
        "path": "Indices\\Test",
        "currency_base": "TEST",
        "currency_profit": "USD",
        "digits": 2,
        "point": 0.01,
        "trade_tick_size": 0.01,
        "trade_tick_value": 1.0,
        "trade_tick_value_profit": 1.0,
        "trade_tick_value_loss": 1.0,
        "trade_contract_size": 100.0,
        "volume_min": 0.1,
        "volume_step": 0.1,
        "volume_max": 100.0,
        "volume_limit": 50.0,
        "trade_calc_mode": 0,
        "trade_mode": 4,
        "spread": 2,
        "spread_float": 0.02,
        "trade_stops_level": 10,
        "trade_freeze_level": 5,
        "session_price_limit_upper": 0.0,
        "session_price_limit_lower": 0.0,
    }
    values.update(overrides)
    return NS(**values)


def _collect(adapter, candidates=("TESTUSD",)):
    from services.mt5_economics import collect_economics, validate_report

    report = collect_economics(
        adapter, account_login=12345, candidates=candidates,
        collected_utc="2026-12-09T00:00:00Z", script_sha256="abc123",
    )
    validate_report(report)
    return report


def test_currency_digits_tolerance():
    from services.mt5_economics import tolerance_floor

    assert tolerance_floor(0) == 1.0
    assert tolerance_floor(2) == 0.01
    assert tolerance_floor(3) == 0.001


def test_verified_and_asymmetric_probes():
    adapter = FakeMT5(_info(trade_tick_value_profit=2.0, trade_tick_value_loss=1.0))
    report = _collect(adapter)
    record = report["records"][0]

    assert record["status"] == "verified"
    assert record["asymmetric"] is True
    assert [probe["name"] for probe in record["probes"]] == ["tick_1", "tick_10", "large"]
    assert {direction["action"] for probe in record["probes"] for direction in probe["directions"]} == {"BUY", "SELL"}
    assert adapter.calls.count("terminal_info") == 1


def test_mismatch_and_native_zero():
    mismatch = _collect(FakeMT5(_info(trade_tick_value=2.0), native_scale=0.5))["records"][0]
    zero = _collect(FakeMT5(native_zero=True))["records"][0]

    assert mismatch["status"] == "mismatch"
    assert zero["status"] == "not_measured"
    assert zero["reason"] == "native_zero"


def test_invisible_symbol_has_distinct_reason():
    invisible = _collect(FakeMT5(_info(visible=False)))["records"][0]
    missing = _collect(FakeMT5(None), candidates=("MISSING",))["records"][0]

    assert invisible["status"] == "not_measured"
    assert invisible["reason"] == "symbol_not_in_market_watch"
    assert invisible["select"] is False and invisible["visible"] is False
    assert missing["status"] == "not_measured"
    assert missing["reason"] == "symbol_info_unavailable"


def test_invisible_symbol_does_not_call_tick():
    class NoTickMT5(FakeMT5):
        def symbol_info_tick(self, symbol):
            raise AssertionError("tick requested for invisible symbol")

    record = _collect(NoTickMT5(_info(visible=False)))["records"][0]

    assert record["status"] == "not_measured"
    assert record["reason"] == "symbol_not_in_market_watch"


def test_price_limit_clamp():
    info = _info(session_price_limit_upper=100.05, session_price_limit_lower=99.95)
    record = _collect(FakeMT5(info))["records"][0]
    large = record["probes"][-1]

    assert large["clamped"] is True
    moves = {round(abs(direction["close"] - direction["reference"]), 2) for direction in large["directions"]}
    assert moves == {0.03, 0.05}
    assert record["status"] == "verified"


def test_price_limit_without_distance_is_not_measured():
    info = _info(session_price_limit_upper=100.0, session_price_limit_lower=100.0)
    record = _collect(FakeMT5(info))["records"][0]

    assert record["status"] == "not_measured"
    assert record["reason"] == "price_limit_clamped"


def test_required_account_symbol_fields():
    report = _collect(FakeMT5())
    account = report["account"]
    record = report["records"][0]

    for field in ("currency", "server", "company", "currency_digits", "margin_mode", "trade_allowed", "trade_expert"):
        assert field in account
    for field in (
        "path", "spread", "spread_float", "trade_stops_level", "trade_freeze_level",
        "trade_calc_mode", "volume_limit", "trade_mode", "session_price_limit_upper",
        "session_price_limit_lower", "select", "visible",
    ):
        assert field in record
    assert report["terminal"]["build"] == 4567
    assert report["script_sha256"] == "abc123"
    json.dumps(report, allow_nan=False)


def test_login_is_hashed():
    report = _collect(FakeMT5())
    account = report["account"]

    assert "login" not in account
    assert account["login_sha256"] == hashlib.sha256(b"12345").hexdigest()
    assert "12345" not in json.dumps(account)


def _load_cli(monkeypatch, *, block_mt5=False):
    if block_mt5:
        original_import = builtins.__import__

        def guarded_import(name, *args, **kwargs):
            if name == "MetaTrader5":
                raise AssertionError("MetaTrader5 imported during dry-run")
            return original_import(name, *args, **kwargs)

        monkeypatch.setattr(builtins, "__import__", guarded_import)
    path = Path(__file__).resolve().parents[1] / "scripts" / "collect_mt5_economics.py"
    spec = importlib.util.spec_from_file_location("collect_mt5_economics", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_dry_run_never_imports_mt5(monkeypatch, capsys, tmp_path):
    module = _load_cli(monkeypatch, block_mt5=True)
    monkeypatch.setattr(module, "FORENSICS_ROOT", tmp_path)

    result = module.main([], adapter_factory=lambda: pytest.fail("adapter created"))

    assert result == 0
    assert "DRY-RUN" in capsys.readouterr().out
    assert not list(tmp_path.iterdir())


def test_forbidden_calls_explode(monkeypatch, tmp_path):
    module = _load_cli(monkeypatch)
    monkeypatch.setattr(module, "FORENSICS_ROOT", tmp_path)
    adapter = FakeMT5()

    result = module.main(
        ["--collect", "--account", "12345", "--out", str(tmp_path)],
        adapter_factory=lambda: adapter,
    )

    assert result == 0
    forbidden = {"order_send", "order_check", "symbol_select", "positions_get", "orders_get", "shutdown"}
    assert not forbidden.intersection(adapter.calls)


def test_account_mismatch_returns_2_without_file(monkeypatch, tmp_path):
    module = _load_cli(monkeypatch)
    monkeypatch.setattr(module, "FORENSICS_ROOT", tmp_path)
    adapter = FakeMT5()

    result = module.main(
        ["--collect", "--account", "999", "--out", str(tmp_path)],
        adapter_factory=lambda: adapter,
    )

    assert result == 2
    assert not list(tmp_path.iterdir())


def test_trade_expert_permission_is_recorded_not_misread_as_toolbar_state(monkeypatch, tmp_path):
    module = _load_cli(monkeypatch)
    monkeypatch.setattr(module, "FORENSICS_ROOT", tmp_path)
    adapter = FakeMT5(trade_expert=True)

    result = module.main(
        ["--collect", "--account", "12345", "--out", str(tmp_path)],
        adapter_factory=lambda: adapter,
    )

    assert result == 0
    path = next(tmp_path.glob("*.json"))
    report = json.loads(path.read_text(encoding="utf-8"))
    assert report["account"]["trade_expert"] is True
    assert not any(call[0] == "order_send" for call in adapter.calls if isinstance(call, tuple))


def test_collect_writes_schema_and_hashes_script(monkeypatch, tmp_path):
    module = _load_cli(monkeypatch)
    monkeypatch.setattr(module, "FORENSICS_ROOT", tmp_path)
    adapter = FakeMT5()

    result = module.main(
        ["--collect", "--account", "12345", "--out", str(tmp_path)],
        adapter_factory=lambda: adapter,
    )

    assert result == 0
    paths = list(tmp_path.glob("*.json"))
    assert len(paths) == 1
    report = json.loads(paths[0].read_text(encoding="utf-8"))
    assert report["schema_version"] == "mt5-economics/1"
    assert report["script_sha256"] == hashlib.sha256(Path(module.__file__).read_bytes()).hexdigest()
    assert report["terminal"]["build"] == 4567
    assert report["account"]["currency_digits"] == 2
    assert "login" not in report["account"]


def test_outside_output_rejected(monkeypatch, tmp_path):
    module = _load_cli(monkeypatch)
    root = tmp_path / "forensics"
    monkeypatch.setattr(module, "FORENSICS_ROOT", root)

    result = module.main(
        ["--collect", "--account", "12345", "--out", str(tmp_path / "outside")],
        adapter_factory=lambda: pytest.fail("adapter created"),
    )

    assert result == 2
    assert not root.exists()


def test_p1_rounding_zero_does_not_veto_decisive_probes():
    class RoundingMT5(FakeMT5):
        def order_calc_profit(self, action, symbol, volume, price_open, price_close):
            if abs(price_close - price_open) < self.info.trade_tick_size * 1.5:
                return 0.0
            return super().order_calc_profit(action, symbol, volume, price_open, price_close)

    record = _collect(RoundingMT5())["records"][0]

    assert record["probes"][0]["directions"][0]["status"] == "not_measured"
    assert record["status"] == "verified"


def test_invalid_schema_returns_4_without_file(monkeypatch, tmp_path):
    module = _load_cli(monkeypatch)
    monkeypatch.setattr(module, "FORENSICS_ROOT", tmp_path)
    monkeypatch.setattr(module, "collect_economics", lambda *args, **kwargs: {"schema_version": "invalid"})

    result = module.main(
        ["--collect", "--account", "12345", "--out", str(tmp_path)],
        adapter_factory=FakeMT5,
    )

    assert result == 4
    assert not list(tmp_path.iterdir())
