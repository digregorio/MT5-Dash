"""Asset-scoped automated TP.

Operator decision (2026-11-09): with 2+ assets open, automated TP/SL applies to
the assets present at arm time only; assets that appear later are left for
manual analysis. Global rules (equity seeker, stop) keep evaluating on the FULL
account. Disarming removes the installed TP and no cycle may reinstall it until
a new arm.

The scope is an ASSET scope, not a frozen ticket list: positions opened later in
an already scoped asset must also receive the TP, otherwise a growing basket is
left partially unprotected (the 2026-11-16 BTCUSD operation closed with 2 of 25
positions carrying no TP at all).
"""
from __future__ import annotations

import logging
import tempfile

logging.disable(logging.CRITICAL)

from services.automation_watch import AutomationWatch
from services.automation_control import AutomationControl
from services.automation_repository import AutomationRepository


class FakeMT5:
    """Records every install/remove call with the tickets it touched."""

    def __init__(self, positions):
        # positions: {ticket: symbol}
        self._positions = dict(positions)
        self.installed_scopes = []
        self.removes = 0

    connected = True

    def set_positions(self, positions):
        self._positions = dict(positions)

    def get_automation_sample(self):
        import time
        tickets = sorted(self._positions)
        return {"login": 1, "server": "S", "profit": 10.0, "equity": 1010.0, "balance": 1000.0,
                "credit": 0.0, "tickets": tickets,
                "positions": [{"ticket": t, "symbol": self._positions[t]} for t in tickets],
                "positions_count": len(tickets), "observed_at": time.time()}

    def install_aggregate_take_profit(self, target, tickets=None):
        self.installed_scopes.append({"target": round(target, 2), "tickets": sorted(tickets or [])})
        return {"success": True, "confirmed": True, "installed": len(tickets or []),
                "changed": [], "missing": []}

    def remove_aggregate_take_profit(self):
        self.removes += 1
        return {"success": True, "removed": 1}

    def execute_automation_close(self, intent):
        return {"success": False, "confirmed": False}


class LegacyMT5(FakeMT5):
    """Sample without symbol information: the legacy ticket-only scope."""

    def get_automation_sample(self):
        sample = super().get_automation_sample()
        sample.pop("positions")
        return sample


def _control(tmp_path, on_disarm=None):
    repo = AutomationRepository(tmp_path / "automation.json")
    control = AutomationControl(repo, on_disarm=on_disarm)
    control.replace_plan({"enabled": True, "take_profit_enabled": True, "take_profit_value": 50.0})
    return control


def test_positions_opened_later_in_the_scoped_asset_get_the_tp(tmp_path):
    """A growing basket stays fully protected: the ticket set is refreshed."""
    control = _control(tmp_path)
    mt5 = FakeMT5({101: "BTCUSD"})
    watch = AutomationWatch(mt5, control, interval=999)
    control.arm(True, mt5.get_automation_sample())

    mt5.set_positions({101: "BTCUSD", 202: "BTCUSD"})   # same asset, new position
    watch.cycle()
    watch._tp_last_install_at -= 31  # simulate >30s elapsed (reinstall rate limit)
    mt5.set_positions({101: "BTCUSD", 202: "BTCUSD", 303: "BTCUSD"})
    watch.cycle()

    assert control.runtime.scope_symbols == ("BTCUSD",)
    assert [i["tickets"] for i in mt5.installed_scopes] == [[101, 202], [101, 202, 303]], \
        "every install must cover the asset's current positions"


def test_later_asset_never_receives_a_tp(tmp_path):
    """Later ASSETS stay out of scope (manual analysis stays manual)."""
    control = _control(tmp_path)
    mt5 = FakeMT5({101: "XAUUSD"})
    watch = AutomationWatch(mt5, control, interval=999)
    control.arm(True, mt5.get_automation_sample())

    mt5.set_positions({101: "XAUUSD", 202: "NAS100"})   # second asset appears
    watch.cycle(); watch.cycle()

    assert control.runtime.scope_symbols == ("XAUUSD",)
    for install in mt5.installed_scopes:
        assert install["tickets"] == [101], "the second asset must never receive a TP"


def test_scope_without_symbols_falls_back_to_arm_time_tickets(tmp_path):
    """A snapshot with no symbol map keeps the legacy frozen-ticket scope."""
    control = _control(tmp_path)
    mt5 = LegacyMT5({101: "XAUUSD"})
    watch = AutomationWatch(mt5, control, interval=999)
    control.arm(True, mt5.get_automation_sample())

    mt5.set_positions({101: "XAUUSD", 202: "XAUUSD"})
    watch.cycle()

    assert control.runtime.scope_symbols == ()
    assert control.runtime.scope_tickets == (101,)
    for install in mt5.installed_scopes:
        assert install["tickets"] == [101]


def test_disarmed_never_installs_and_removes_tp(tmp_path):
    """Disarm is sticky: no cycle reinstalls the TP; disarm itself clears it."""
    removed = {"n": 0}

    def on_disarm():
        removed["n"] += 1

    control = _control(tmp_path, on_disarm=on_disarm)
    mt5 = FakeMT5({101: "BTCUSD"})
    watch = AutomationWatch(mt5, control, interval=999)
    control.arm(True, mt5.get_automation_sample())
    watch.cycle()
    assert mt5.installed_scopes, "armed: TP installed"

    control.arm(False)                         # operator disarms
    assert removed["n"] == 1, "disarm must clear the installed TP"
    mt5.installed_scopes.clear()
    for _ in range(3):
        watch.cycle()
    assert mt5.installed_scopes == [], "a disarmed plan must never reinstall the TP"


def test_disarm_cleanup_failure_never_breaks_disarm(tmp_path):
    """A failing TP cleanup must not leave the runtime armed (fail-safe)."""
    control = _control(tmp_path, on_disarm=lambda: (_ for _ in ()).throw(RuntimeError("mt5 gone")))
    mt5 = FakeMT5({101: "BTCUSD"})
    control.arm(True, mt5.get_automation_sample())
    control.arm(False)
    assert control.runtime.armed is False


def test_recalculate_off_freezes_tp_and_ignores_new_operation(tmp_path):
    """Com o recálculo desligado, uma nova operação no mesmo ativo não entra
    no cálculo agregado e o TP instalado no armamento não é recalculado."""
    repo = AutomationRepository(tmp_path / "automation.json")
    control = AutomationControl(repo)
    control.replace_plan({"enabled": True, "take_profit_enabled": True,
                          "take_profit_value": 50.0, "recalculate_on_new_operation": False})
    mt5 = FakeMT5({101: "BTCUSD"})
    watch = AutomationWatch(mt5, control, interval=999)
    control.arm(True, mt5.get_automation_sample())

    watch.cycle()
    assert [i["tickets"] for i in mt5.installed_scopes] == [[101]], "TP instalado no armamento"

    mt5.set_positions({101: "BTCUSD", 202: "BTCUSD"})   # nova operação, mesmo ativo
    watch.cycle()
    watch.cycle()
    assert [i["tickets"] for i in mt5.installed_scopes] == [[101]], \
        "sem recálculo: nenhuma reinstalação e a nova posição fica fora"


def test_evaluate_runs_even_when_server_side_tp_install_fails(tmp_path):
    """Quando a instalação do TP do servidor falha, o coordenador do app
    (Equity Seeker / regra global) não pode ser bloqueado."""
    called = {"install": False}

    class FailingInstallMT5(FakeMT5):
        def install_aggregate_take_profit(self, target, tickets=None):
            called["install"] = True
            return {"success": False, "confirmed": False,
                    "errors": ["conversao_indisponivel"], "missing": []}

    control = _control(tmp_path)
    mt5 = FailingInstallMT5({101: "BTCUSD"})
    watch = AutomationWatch(mt5, control, interval=999)
    control.arm(True, mt5.get_automation_sample())

    evaluations = []
    original_evaluate = control.evaluate
    control.evaluate = lambda account, execute: (
        evaluations.append(account) or original_evaluate(account, execute))

    watch.cycle()
    assert called["install"], "instalacao do TP do servidor foi tentada"
    assert evaluations, "evaluate() deve rodar mesmo com falha na instalacao do TP"


def test_recalculate_on_covers_new_operation_by_default(tmp_path):
    """Por padrão (ativado), a nova operação no mesmo ativo recebe o TP."""
    control = _control(tmp_path)   # plano sem o campo => recálculo ativado
    mt5 = FakeMT5({101: "BTCUSD"})
    watch = AutomationWatch(mt5, control, interval=999)
    control.arm(True, mt5.get_automation_sample())
    watch.cycle()
    watch._tp_last_install_at -= 31  # simulate >30s elapsed (reinstall rate limit)
    mt5.set_positions({101: "BTCUSD", 202: "BTCUSD"})
    watch.cycle()
    assert [i["tickets"] for i in mt5.installed_scopes] == [[101], [101, 202]]


def test_unchanged_scope_and_target_installs_tp_only_once(tmp_path):
    """Broker flood regression: price/spread/profit changes between cycles must
    not re-trigger calculation or order modification. Only the target and the
    scoped ticket set enter the signature, so unchanged inputs install once."""
    control = _control(tmp_path)   # recalculate_on_new_operation=True (padrão)
    mt5 = FakeMT5({101: "BTCUSD"})
    watch = AutomationWatch(mt5, control, interval=999)
    control.arm(True, mt5.get_automation_sample())

    watch.cycle()
    watch.cycle()
    watch.cycle()

    assert [i["tickets"] for i in mt5.installed_scopes] == [[101]]


def test_new_operation_recalculates_once_then_freezes(tmp_path):
    """A new scoped operation is the recalculation trigger — exactly once."""
    control = _control(tmp_path)
    mt5 = FakeMT5({101: "BTCUSD"})
    watch = AutomationWatch(mt5, control, interval=999)
    control.arm(True, mt5.get_automation_sample())

    watch.cycle()
    watch._tp_last_install_at -= 31  # simulate >30s elapsed (reinstall rate limit)
    mt5.set_positions({101: "BTCUSD", 202: "BTCUSD"})
    watch.cycle()
    watch.cycle()
    watch.cycle()

    assert [i["tickets"] for i in mt5.installed_scopes] == [[101], [101, 202]]


def test_removed_operation_recalculates_once(tmp_path):
    """A scoped ticket leaving changes the aggregate inputs, so the remaining
    basket is recalculated exactly once — then frozen again."""
    control = _control(tmp_path)
    mt5 = FakeMT5({101: "BTCUSD", 202: "BTCUSD"})
    watch = AutomationWatch(mt5, control, interval=999)
    control.arm(True, mt5.get_automation_sample())

    watch.cycle()
    watch._tp_last_install_at -= 31  # simulate >30s elapsed (reinstall rate limit)
    mt5.set_positions({101: "BTCUSD"})
    watch.cycle()
    watch.cycle()

    assert [i["tickets"] for i in mt5.installed_scopes] == [[101, 202], [101]]


def test_target_change_recalculates_once(tmp_path):
    """Changing the plan target (new revision) is a real input change: one
    recalculation with the new target, then frozen."""
    control = _control(tmp_path)
    mt5 = FakeMT5({101: "BTCUSD"})
    watch = AutomationWatch(mt5, control, interval=999)
    control.arm(True, mt5.get_automation_sample())
    watch.cycle()

    control.replace_plan({"enabled": True, "take_profit_enabled": True, "take_profit_value": 80.0})
    control.arm(True, mt5.get_automation_sample())
    watch.cycle()
    watch.cycle()

    assert mt5.installed_scopes == [
        {"target": 50.0, "tickets": [101]},
        {"target": 80.0, "tickets": [101]},
    ]


def test_failed_install_is_not_retried_until_inputs_change(tmp_path):
    """A failed install must not become a 0.5s retry loop of calculations and
    modification attempts: one attempt per (target, scope); a changed ticket
    set is what allows the next attempt."""
    attempts = []

    class FailingInstallMT5(FakeMT5):
        def install_aggregate_take_profit(self, target, tickets=None):
            attempts.append(sorted(tickets or []))
            return {"success": False, "confirmed": False,
                    "errors": ["conversao_indisponivel"], "missing": []}

    control = _control(tmp_path)
    mt5 = FailingInstallMT5({101: "BTCUSD"})
    watch = AutomationWatch(mt5, control, interval=999)
    control.arm(True, mt5.get_automation_sample())

    watch.cycle()
    watch.cycle()
    watch.cycle()
    assert attempts == [[101]]

    watch._tp_last_install_at -= 31  # simulate >30s elapsed (reinstall rate limit)
    mt5.set_positions({101: "BTCUSD", 202: "BTCUSD"})
    watch.cycle()
    watch.cycle()
    assert attempts == [[101], [101, 202]]
