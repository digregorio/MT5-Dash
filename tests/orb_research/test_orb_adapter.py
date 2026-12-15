"""Task 6 (plano G1-G3): adapter ORB -> ``classify_trades`` GLOBAL REAL.

Somente sintetico: records fabricados a mao, nenhum engine/CSV real.
Nenhum mock do classificador: toda contagem canonica esperada e conferida
contra ``services.backtest_contract.classify_trades`` chamado diretamente
sobre dicts montados a mao com as chaves que o classificador real le
(``status``, ``exit_reason``, ``exit_price``, ``r_multiple``/``profit_r``,
``r_reason``; alem de ``exit_kind``/``forced_end`` na deteccao forced-end).

Review Focus item 5: NaN/Inf e risco invalido viram falha de integridade
no ledger, nunca BE; ``unrated_only`` sobrescreve ``all_breakeven``;
``END``/``cancelled`` fora dos trades.
"""
from __future__ import annotations

import math

import pytest

from services.backtest_contract import classify_trades
from services.orb_research.adapters.orb_reversal import (
    OrbReversalAdapter,
    to_canonical_dict,
)
from services.orb_research.contracts import OrbExecutionRecord

ADAPTER = OrbReversalAdapter()


def make_record(**overrides) -> OrbExecutionRecord:
    """Record ``filled`` fechado valido por default (long, tp, +2R)."""
    fields = dict(
        contract_id="F1-OR15",
        status="filled",
        asset_id="XAUUSD",
        ny_date="2026-01-05",
        direction="long",
        entry_time_utc=1700000000,
        exit_time_utc=1700003600,
        entry_price=100.0,
        initial_stop=90.0,
        target=120.0,
        gross_r=2.0,
        exit_reason="tp",
        range_width=10.0,
        initial_risk_distance=10.0,
    )
    fields.update(overrides)
    return OrbExecutionRecord(**fields)


def expected_closed(exit_reason, exit_price, r_multiple, r_reason=None):
    """Dict manual com as chaves lidas pelo ``classify_trades`` real."""
    return {
        "status": "closed",
        "exit_reason": exit_reason,
        "exit_price": exit_price,
        "r_multiple": r_multiple,
        "r_reason": r_reason,
    }


# ---------------------------------------------------------------------------
# Fechado normal / session_close: contagens = classify_trades direto
# ---------------------------------------------------------------------------

def test_closed_normal_and_session_close_match_real_classifier():
    win = make_record(gross_r=2.0, exit_reason="tp")
    loss = make_record(gross_r=-1.0, exit_reason="sl", ny_date="2026-01-06")
    close = make_record(
        gross_r=0.5, exit_reason="session_close", ny_date="2026-01-07"
    )
    result = ADAPTER.classify([win, loss, close])

    expected_dicts = [
        expected_closed("tp", 120.0, 2.0),
        expected_closed("sl", 90.0, -1.0),
        expected_closed("session_close", 105.0, 0.5),
    ]
    assert result.canonical_stats == classify_trades(expected_dicts, unit="R")
    assert result.canonical_stats["wins"] == 2
    assert result.canonical_stats["losses"] == 1
    assert result.canonical_stats["breakeven"] == 0
    assert result.canonical_stats["closed_trades"] == 3
    assert result.canonical_stats["forced_end"] == 0
    assert result.canonical_stats["open_trades"] == 0
    assert result.canonical_stats["unrated"] == 0
    assert result.canonical_stats["pf_state"] == "ok"
    assert result.integrity_errors == 0
    assert result.rejected_ledger == ()
    assert result.opportunity_ledger == ()


def test_session_close_is_closed_not_forced_end():
    record = make_record(gross_r=-0.25, exit_reason="session_close")
    result = ADAPTER.classify([record])
    assert result.canonical_stats["losses"] == 1
    assert result.canonical_stats["forced_end"] == 0
    assert result.canonical_stats["total_r"] == -0.25

    canonical = to_canonical_dict(record)
    assert canonical["status"] == "closed"
    assert canonical["exit_reason"] == "session_close"
    assert not canonical.get("forced_end")
    assert canonical.get("exit_kind") != "end"


# ---------------------------------------------------------------------------
# end/open: censura nativa, nunca loss/zero/BE
# ---------------------------------------------------------------------------

def test_end_and_open_are_open_censored_outside_canonical():
    win = make_record(gross_r=2.0, exit_reason="tp")
    # ``end`` finito viraria win se fosse enviado; censurado nao entra.
    ended = make_record(
        gross_r=0.75, exit_reason="end", ny_date="2026-01-08"
    )
    opened = make_record(
        status="open", gross_r=None, exit_reason=None, ny_date="2026-01-09"
    )
    result = ADAPTER.classify([win, ended, opened])

    assert result.native_stats["open_censored"] == 2
    assert result.canonical_stats["wins"] == 1
    assert result.canonical_stats["losses"] == 0
    assert result.canonical_stats["breakeven"] == 0
    assert result.canonical_stats["closed_trades"] == 1
    assert result.canonical_stats["forced_end"] == 0
    assert result.canonical_stats["open_trades"] == 0
    assert result.canonical_stats["unrated"] == 0
    assert result.canonical_stats["total_r"] == 2.0
    assert to_canonical_dict(ended) is None
    assert to_canonical_dict(opened) is None


# ---------------------------------------------------------------------------
# Sem fill: so opportunity_ledger (cancelled JAMAIS vira forced_end aqui)
# ---------------------------------------------------------------------------

NO_FILL_STATUSES = (
    "cancelled",
    "no_signal",
    "expired",
    "ambiguous_first_break",
    "invalidated_opposite",
    "rejected_gap",
)


@pytest.mark.parametrize("status", NO_FILL_STATUSES)
def test_no_fill_status_only_opportunity_ledger(status):
    record = make_record(
        status=status,
        direction=None,
        entry_price=None,
        initial_stop=None,
        target=None,
        gross_r=None,
        exit_reason=None,
        initial_risk_distance=None,
    )
    result = ADAPTER.classify([record])

    assert result.opportunity_ledger == (record,)
    assert result.rejected_ledger == ()
    assert result.integrity_errors == 0
    assert result.canonical_stats == classify_trades([], unit="R")
    assert result.canonical_stats["forced_end"] == 0
    assert result.canonical_stats["open_trades"] == 0
    assert result.native_stats["opportunity_no_fill"] == 1
    assert to_canonical_dict(record) is None


def test_invalid_only_rejected_ledger():
    record = make_record(
        status="invalid",
        direction=None,
        entry_price=None,
        initial_stop=None,
        target=None,
        gross_r=None,
        exit_reason=None,
        initial_risk_distance=None,
    )
    result = ADAPTER.classify([record])

    assert result.rejected_ledger == (record,)
    assert result.opportunity_ledger == ()
    assert result.integrity_errors == 0
    assert result.canonical_stats == classify_trades([], unit="R")
    assert result.canonical_stats["pf_state"] == "no_trades"
    assert to_canonical_dict(record) is None


# ---------------------------------------------------------------------------
# Fechado sem R classificavel: unrated via r_reason="no_stop", nunca BE
# ---------------------------------------------------------------------------

def test_closed_without_r_is_unrated_never_breakeven():
    record = make_record(gross_r=None, exit_reason="tp")
    result = ADAPTER.classify([record])

    assert result.canonical_stats["unrated"] == 1
    assert result.canonical_stats["breakeven"] == 0
    assert result.canonical_stats["closed_trades"] == 0
    assert result.canonical_stats["wins"] == 0
    assert result.canonical_stats["losses"] == 0

    canonical = to_canonical_dict(record)
    assert canonical["r_reason"] == "no_stop"
    assert canonical["r_multiple"] is None
    # O classificador real, sozinho, conta o dict como unrated (nao BE).
    direct = classify_trades([canonical], unit="R")
    assert direct["unrated"] == 1
    assert direct["breakeven"] == 0


# ---------------------------------------------------------------------------
# Integridade: NaN/Inf (R/precos) e risco invalido -> rejected, nunca BE.
# Prova forte: coorte so com o registro ruim => no_trades vazio +
# integrity_errors >= 1, e NAO unrated_only (nada foi ao classificador).
# ---------------------------------------------------------------------------

INTEGRITY_OVERRIDES = [
    {"gross_r": math.nan},
    {"gross_r": math.inf},
    {"gross_r": -math.inf},
    {"entry_price": math.nan},
    {"initial_stop": math.inf},
    {"target": -math.inf},
    {"initial_risk_distance": None},
    {"initial_risk_distance": 0.0},
    {"initial_risk_distance": -5.0},
    {"initial_risk_distance": math.nan},
    {"initial_risk_distance": math.inf},
]


@pytest.mark.parametrize("overrides", INTEGRITY_OVERRIDES)
def test_integrity_failure_rejected_not_sent_to_classifier(overrides):
    record = make_record(**overrides)
    result = ADAPTER.classify([record])

    assert result.integrity_errors >= 1
    assert result.integrity_errors == 1
    assert result.rejected_ledger == (record,)
    assert result.opportunity_ledger == ()
    assert result.canonical_stats == classify_trades([], unit="R")
    assert result.canonical_stats["pf_state"] == "no_trades"
    assert result.canonical_stats["pf_state"] != "unrated_only"
    assert result.canonical_stats["unrated"] == 0
    assert result.canonical_stats["breakeven"] == 0
    assert to_canonical_dict(record) is None


# ---------------------------------------------------------------------------
# FIX Task 6 (review): risco invalido em end/open e integridade, NAO
# censura silenciosa -- a checagem de risco vem ANTES do roteamento
# end/open->open_censored (mas depois da finitude e so no ramo
# filled/open, para nao atingir sem-fill, onde risco None e legitimo).
# ---------------------------------------------------------------------------

@pytest.mark.parametrize(
    "risk",
    [None, 0.0, -5.0, math.nan, math.inf],
    ids=["none", "zero", "negative", "nan", "inf"],
)
@pytest.mark.parametrize("route", ["end", "open"])
def test_end_open_invalid_risk_is_integrity_not_censored(route, risk):
    if route == "end":
        record = make_record(exit_reason="end", initial_risk_distance=risk)
    else:
        record = make_record(
            status="open",
            gross_r=None,
            exit_reason=None,
            initial_risk_distance=risk,
        )
    result = ADAPTER.classify([record])

    assert result.integrity_errors == 1
    assert result.rejected_ledger == (record,)
    assert result.opportunity_ledger == ()
    assert result.native_stats["open_censored"] == 0
    assert result.reconciliation["open_censored"] == 0
    assert result.native_stats["integrity_rejected"] == 1
    assert result.canonical_stats == classify_trades([], unit="R")
    assert result.canonical_stats["closed_trades"] == 0
    assert to_canonical_dict(record) is None


def test_no_fill_risk_none_remains_opportunity_without_integrity():
    # Guarda: mover a checagem de risco para antes da censura NAO pode
    # atingir o ramo sem-fill, onde risco None e legitimo.
    record = make_record(
        status="cancelled",
        direction=None,
        entry_price=None,
        initial_stop=None,
        target=None,
        gross_r=None,
        exit_reason=None,
        initial_risk_distance=None,
    )
    result = ADAPTER.classify([record])

    assert result.opportunity_ledger == (record,)
    assert result.rejected_ledger == ()
    assert result.integrity_errors == 0
    assert result.native_stats["open_censored"] == 0
    assert result.native_stats["opportunity_no_fill"] == 1


@pytest.mark.parametrize("exit_reason", [None, "bogus_exit"])
def test_filled_missing_or_unknown_exit_reason_is_integrity(exit_reason):
    # MINOR do review: filled so e fechado classificavel com exit_reason
    # em {tp,sl,gap_sl,gap_tp,session_close}; None/desconhecido = integridade.
    record = make_record(gross_r=2.0, exit_reason=exit_reason)
    result = ADAPTER.classify([record])

    assert result.integrity_errors == 1
    assert result.rejected_ledger == (record,)
    assert result.opportunity_ledger == ()
    assert result.canonical_stats == classify_trades([], unit="R")
    assert result.canonical_stats["closed_trades"] == 0
    assert result.native_stats["classifiable"] == 0
    assert result.native_stats["unrated"] == 0
    assert to_canonical_dict(record) is None


# ---------------------------------------------------------------------------
# pf_state: unrated_only sobrescreve; vazio/BE-only/classificavel intactos
# ---------------------------------------------------------------------------

def test_unrated_only_overrides_all_breakeven():
    records = [
        make_record(gross_r=None, exit_reason="tp"),
        make_record(
            gross_r=None, exit_reason="session_close", ny_date="2026-01-06"
        ),
    ]
    result = ADAPTER.classify(records)

    # O classificador real, sem o adapter, chamaria isso de all_breakeven.
    direct = classify_trades(
        [to_canonical_dict(r) for r in records], unit="R"
    )
    assert direct["pf_state"] == "all_breakeven"

    assert result.canonical_stats["pf_state"] == "unrated_only"
    assert result.canonical_stats["profit_factor"] is None
    assert result.canonical_stats["win_rate"] is None
    assert result.canonical_stats["unrated"] == 2
    assert result.canonical_stats["closed_trades"] == 0


def test_empty_cohort_keeps_no_trades():
    result = ADAPTER.classify([])
    assert result.canonical_stats == classify_trades([], unit="R")
    assert result.canonical_stats["pf_state"] == "no_trades"
    assert result.integrity_errors == 0
    assert result.rejected_ledger == ()
    assert result.opportunity_ledger == ()
    assert result.native_stats["attempts"] == 0


def test_only_breakeven_classifiable_keeps_all_breakeven():
    records = [
        make_record(gross_r=0.0, exit_reason="sl"),
        make_record(
            gross_r=0.0, exit_reason="session_close", ny_date="2026-01-06"
        ),
    ]
    result = ADAPTER.classify(records)
    assert result.canonical_stats["breakeven"] == 2
    assert result.canonical_stats["pf_state"] == "all_breakeven"
    assert result.canonical_stats["profit_factor"] is None
    assert result.canonical_stats["win_rate"] is None


def test_mixed_unrated_and_classifiable_keeps_classifier_pf_state():
    records = [
        make_record(gross_r=None, exit_reason="tp"),
        make_record(gross_r=2.0, exit_reason="tp", ny_date="2026-01-06"),
        make_record(gross_r=-1.0, exit_reason="sl", ny_date="2026-01-07"),
    ]
    result = ADAPTER.classify(records)
    assert result.canonical_stats["unrated"] == 1
    assert result.canonical_stats["closed_trades"] == 2
    assert result.canonical_stats["pf_state"] == "ok"
    assert result.canonical_stats["profit_factor"] == 2.0
    assert result.canonical_stats["win_rate"] == 0.5


def test_mixed_unrated_and_breakeven_keeps_all_breakeven():
    records = [
        make_record(gross_r=None, exit_reason="tp"),
        make_record(gross_r=0.0, exit_reason="sl", ny_date="2026-01-06"),
    ]
    result = ADAPTER.classify(records)
    assert result.canonical_stats["pf_state"] == "all_breakeven"
    assert result.canonical_stats["breakeven"] == 1
    assert result.canonical_stats["unrated"] == 1


# ---------------------------------------------------------------------------
# Reconciliacao exata dos dois balancos num cenario com todas as categorias
# tentativas = rejeitadas + sem_fill + preenchidas
# preenchidas = classificaveis + unrated + abertas/censuradas
# ---------------------------------------------------------------------------

def test_reconciliation_mixed_scenario_all_categories():
    classificavel_win = make_record(gross_r=2.0, exit_reason="tp")
    classificavel_loss = make_record(
        gross_r=-1.0, exit_reason="sl", ny_date="2026-01-06"
    )
    classificavel_be = make_record(
        gross_r=0.0, exit_reason="session_close", ny_date="2026-01-07"
    )
    unrated = make_record(
        gross_r=None, exit_reason="tp", ny_date="2026-01-08"
    )
    censored_end = make_record(
        gross_r=0.5, exit_reason="end", ny_date="2026-01-09"
    )
    censored_open = make_record(
        status="open",
        gross_r=None,
        exit_reason=None,
        ny_date="2026-01-10",
    )
    no_fill = [
        make_record(
            status=status,
            gross_r=None,
            exit_reason=None,
            entry_price=None,
            initial_risk_distance=None,
            ny_date=f"2026-02-{day:02d}",
        )
        for day, status in enumerate(NO_FILL_STATUSES, start=1)
    ]
    invalid = make_record(
        status="invalid",
        gross_r=None,
        exit_reason=None,
        entry_price=None,
        initial_risk_distance=None,
        ny_date="2026-03-01",
    )
    integrity = make_record(gross_r=math.nan, ny_date="2026-03-02")

    records = [
        classificavel_win,
        classificavel_loss,
        classificavel_be,
        unrated,
        censored_end,
        censored_open,
        *no_fill,
        invalid,
        integrity,
    ]
    result = ADAPTER.classify(records)

    # Balanco 1: tentativas = rejeitadas + sem_fill + preenchidas
    rec = result.reconciliation
    assert rec["attempts"] == len(records) == 14
    assert rec["attempts"] == rec["rejected"] + rec["no_fill"] + rec["filled"]
    # Balanco 2: preenchidas = classificaveis + unrated + abertas/censuradas
    assert rec["filled"] == (
        rec["classifiable"] + rec["unrated"] + rec["open_censored"]
    )
    assert rec["attempts_reconciled"] is True
    assert rec["filled_reconciled"] is True

    assert rec["rejected"] == 2  # invalid + integridade
    assert rec["no_fill"] == 6
    assert rec["filled"] == 6
    assert rec["classifiable"] == 3
    assert rec["unrated"] == 1
    assert rec["open_censored"] == 2

    assert result.native_stats == {
        "attempts": 14,
        "rejected": 2,
        "invalid": 1,
        "integrity_rejected": 1,
        "opportunity_no_fill": 6,
        "filled": 6,
        "classifiable": 3,
        "unrated": 1,
        "open_censored": 2,
    }
    assert result.integrity_errors == 1
    assert result.rejected_ledger == (invalid, integrity)
    assert result.opportunity_ledger == tuple(no_fill)

    stats = result.canonical_stats
    assert (stats["wins"], stats["losses"], stats["breakeven"]) == (1, 1, 1)
    assert stats["unrated"] == 1
    assert stats["closed_trades"] == 3
    assert stats["forced_end"] == 0
    assert stats["open_trades"] == 0
    assert stats["total_r"] == 1.0
    assert stats["pf_state"] == "ok"


# ---------------------------------------------------------------------------
# to_canonical_dict: pura, dict exato em 2 casos (classificavel e unrated)
# ---------------------------------------------------------------------------

def test_to_canonical_dict_classifiable_exact():
    record = make_record(
        direction="long",
        entry_price=100.0,
        initial_stop=90.0,
        target=120.0,
        initial_risk_distance=10.0,
        gross_r=2.0,
        exit_reason="tp",
    )
    assert to_canonical_dict(record) == {
        "status": "closed",
        "exit_reason": "tp",
        "exit_price": 120.0,
        "r_multiple": 2.0,
        "r_reason": None,
    }
    # Pura: segunda chamada identica, sem engine.
    assert to_canonical_dict(record) == to_canonical_dict(record)


def test_to_canonical_dict_unrated_exact():
    record = make_record(
        direction="short",
        entry_price=100.0,
        initial_stop=110.0,
        target=80.0,
        initial_risk_distance=10.0,
        gross_r=None,
        exit_reason="session_close",
    )
    assert to_canonical_dict(record) == {
        "status": "closed",
        "exit_reason": "session_close",
        "exit_price": None,
        "r_multiple": None,
        "r_reason": "no_stop",
    }
