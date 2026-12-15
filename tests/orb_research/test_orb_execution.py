"""Task 5 (plano G1-G3): execucao F0/F1/C0 + espelhado, MTM/DD.

Somente sintetico: sessoes NY de inverno via ``helpers.make_session_bars``
com overrides por minuto do dia; nenhum CSV real, oraculo ou P&L real.

Ranges de referencia: PRE e OR15 ambos (100, 110) -- H=110/L=100,
largura 10, buffer 0.01*10=0.1, barras planas em 105 (dentro do range).
Decisoes de semantica documentadas nos testes onde o plano deixa o nome
exato em aberto: direcao do record e ``long``/``short`` (lado do trade);
``expired`` = oportunidade fixada mas sem fill valido antes do cutoff /
da janela de confirmacao; ``invalid`` = range incompleto/ausente.
"""
from __future__ import annotations

from datetime import date

import pytest

from services.orb_research.clock import ny_minute_of_day
from services.orb_research.events import build_sessions
from services.orb_research.execution import (
    closed_curve_drawdown_r,
    mirror_f1_or15,
    run_contract,
)
from services.orb_research.contracts import OrbExecutionRecord
from services.research.contracts import ResearchError
from tests.orb_research.helpers import make_session_bars

DAY = date(2024, 1, 2)  # terca-feira (inverno EST)
M_PRE_START = 8 * 60 + 12  # 08:12 = 492
M_0930 = 9 * 60 + 30  # 570
M_0945 = 9 * 60 + 45  # 585
M_1028 = 10 * 60 + 28  # 628
M_1029 = 10 * 60 + 29  # 629
M_LAST = 15 * 60 + 59  # 959
_EXTREME = (105.0, 110.0, 100.0, 105.0)  # fixa H=110/L=100


def _session(overrides=None, drop=(), day=DAY):
    """Sessao completa 08:12-15:59 menos ``drop``; PRE=OR15=(100,110)."""
    merged = {M_PRE_START: _EXTREME, M_0930: _EXTREME}
    merged.update(overrides or {})
    bars = make_session_bars(day, merged, pre=(100.0, 110.0), or15=(100.0, 110.0))
    bars = [b for b in bars if ny_minute_of_day(b.epoch_utc) not in set(drop)]
    sessions = build_sessions(bars)
    assert len(sessions) == 1
    return sessions[0]


def _epoch(session, minute):
    return session.bars_by_minute[minute].epoch_utc


def _up_sweep(close=105.0):
    """Barra que viola so o topo (H=110): high=112, low=104."""
    return (108.0, 112.0, 104.0, close)


# ---------------------------------------------------------------------------
# F0: proxima abertura, cancelamento por toque oposto, bilateral
# ---------------------------------------------------------------------------


def test_f0_fills_only_at_next_bar_open():
    session = _session({M_0930: _up_sweep(close=109.0), M_0930 + 1: (108.0, 108.0, 108.0, 108.0)})
    rec = run_contract(session, "F0-PRE")
    assert rec.status == "filled"
    assert rec.contract_id == "F0-PRE"
    assert rec.direction == "short"  # fade contra o rompimento de topo
    assert rec.entry_price == pytest.approx(108.0)  # abertura seguinte, nao o close 109 do sweep
    assert rec.entry_time_utc == _epoch(session, M_0930 + 1)
    assert rec.initial_stop == pytest.approx(112.1)  # 112 + 0.01*10
    assert rec.target == pytest.approx(100.0)
    assert rec.range_width == pytest.approx(10.0)
    assert rec.initial_risk_distance == pytest.approx(4.1)
    assert rec.exit_reason == "session_close"
    assert rec.gross_r == pytest.approx((108.0 - 105.0) / 4.1)


def test_f0_cancelled_by_inclusive_opposite_touch_on_sweep_bar():
    # sweep de topo com low == L (toque inclusivo do alvo, sem violacao estrita)
    session = _session({M_0930: (108.0, 112.0, 100.0, 109.0)})
    rec = run_contract(session, "F0-PRE")
    assert rec.status == "cancelled"
    assert rec.direction == "short"
    assert rec.entry_price is None
    assert rec.entry_time_utc is None
    assert rec.gross_r is None
    assert rec.initial_stop == pytest.approx(112.1)
    assert rec.target == pytest.approx(100.0)
    assert rec.flags["same_trigger_bar_intrabar_order_unknown"] is True


def test_bilateral_strict_first_bar_is_ambiguous_and_consumes_session():
    session = _session(
        {
            M_0930: (105.0, 115.0, 95.0, 105.0),  # cruza H e L na primeira barra
            M_0930 + 1: _up_sweep(close=105.0),  # segunda oportunidade nao existe
        }
    )
    for contract_id in ("F0-PRE", "F1-PRE", "C0-PRE"):
        rec = run_contract(session, contract_id)
        assert rec.status == "ambiguous_first_break", contract_id
        assert rec.direction is None
        assert rec.entry_price is None


def test_next_bar_absent_cancels_market_entry():
    # F0: sweep+confirmacao na barra 570, barra de entrada 571 removida
    s_f0 = _session({M_0930: _up_sweep(close=109.0)}, drop={M_0930 + 1})
    rec0 = run_contract(s_f0, "F0-PRE")
    assert rec0.status == "cancelled"
    assert rec0.entry_price is None
    assert rec0.initial_stop == pytest.approx(112.1)
    # F1: confirma na barra 1 (close dentro), entrada na seguinte ausente
    s_f1 = _session({M_0930: _up_sweep(close=105.0)}, drop={M_0930 + 1})
    rec1 = run_contract(s_f1, "F1-PRE")
    assert rec1.status == "cancelled"
    assert rec1.entry_price is None


# ---------------------------------------------------------------------------
# F1: confirma nas barras 1/2/3, expira na 4a, cancela por toque-alvo
# ---------------------------------------------------------------------------


def test_f1_confirms_on_bar1():
    session = _session({M_0930: _up_sweep(close=105.0), M_0930 + 1: (108.0, 108.0, 108.0, 108.0)})
    rec = run_contract(session, "F1-PRE")
    assert rec.status == "filled"
    assert rec.direction == "short"
    assert rec.entry_time_utc == _epoch(session, M_0930 + 1)
    assert rec.entry_price == pytest.approx(108.0)
    assert rec.initial_stop == pytest.approx(112.1)
    assert rec.target == pytest.approx(100.0)


def test_f1_confirms_on_bar2():
    session = _session(
        {
            M_0930: _up_sweep(close=111.0),  # close fora (>110)
            M_0930 + 1: (108.0, 113.0, 103.0, 105.0),  # close dentro -> confirma
            M_0930 + 2: (108.0, 108.0, 108.0, 108.0),
        }
    )
    rec = run_contract(session, "F1-PRE")
    assert rec.status == "filled"
    assert rec.entry_time_utc == _epoch(session, M_0930 + 2)
    assert rec.initial_stop == pytest.approx(113.1)  # extremo adverso sweep..confirmacao + buffer


def test_f1_confirms_on_bar3():
    session = _session(
        {
            M_0930: _up_sweep(close=111.0),
            M_0930 + 1: (109.0, 111.0, 103.0, 111.0),  # close fora de novo
            M_0930 + 2: (108.0, 109.0, 103.0, 105.0),  # close dentro na barra 3
            M_0930 + 3: (108.0, 108.0, 108.0, 108.0),
        }
    )
    rec = run_contract(session, "F1-PRE")
    assert rec.status == "filled"
    assert rec.entry_time_utc == _epoch(session, M_0930 + 3)
    assert rec.initial_stop == pytest.approx(112.1)


def test_f1_expires_without_confirmation_by_bar3_fourth_bar_ignored():
    session = _session(
        {
            M_0930: _up_sweep(close=111.0),
            M_0930 + 1: (109.0, 111.0, 103.0, 111.0),
            M_0930 + 2: (109.0, 111.0, 103.0, 111.0),  # barra 3 sem retorno
            M_0930 + 3: (108.0, 109.0, 103.0, 105.0),  # barra 4: tarde demais
        }
    )
    rec = run_contract(session, "F1-PRE")
    assert rec.status == "expired"
    assert rec.direction == "short"
    assert rec.entry_price is None
    assert rec.initial_stop is None  # stop so congela na confirmacao
    assert rec.target == pytest.approx(100.0)


def test_f1_cancelled_by_inclusive_target_touch_on_confirmation_bar():
    session = _session(
        {
            M_0930: _up_sweep(close=111.0),
            # close dentro (105) mas low == L: toque-alvo inclusive cancela
            M_0930 + 1: (104.0, 108.0, 100.0, 105.0),
        }
    )
    rec = run_contract(session, "F1-PRE")
    assert rec.status == "cancelled"
    assert rec.direction == "short"
    assert rec.entry_price is None
    assert rec.gross_r is None


def test_f1_cancelled_by_target_touch_on_sweep_bar():
    session = _session({M_0930: (108.0, 112.0, 100.0, 105.0)})  # low==L, close dentro
    rec = run_contract(session, "F1-PRE")
    assert rec.status == "cancelled"
    assert rec.flags["same_trigger_bar_intrabar_order_unknown"] is True


# ---------------------------------------------------------------------------
# C0: invalidated_opposite prevalece; close dentro sem romper nao cancela
# ---------------------------------------------------------------------------


def test_c0_invalidated_opposite_prevails_even_closing_outside_original():
    session = _session(
        {
            M_0930: _up_sweep(close=105.0),  # trava long; close dentro, aguarda
            # low=99 viola L estritamente E close=111 fecha fora na direcao original
            M_0930 + 1: (109.0, 111.0, 99.0, 111.0),
        }
    )
    rec = run_contract(session, "C0-PRE")
    assert rec.status == "invalidated_opposite"
    assert rec.direction == "long"
    assert rec.entry_price is None
    assert rec.initial_stop == pytest.approx(99.9)  # L - buffer
    assert rec.target is None  # alvo 2R so pos-fill


def test_c0_sweep_bar_closing_outside_confirms_immediately():
    # A barra do rompimento que ja fecha fora e a primeira M1 fechada fora:
    # confirma no proprio close e entra na abertura seguinte.
    session = _session(
        {
            M_0930: _up_sweep(close=111.0),
            M_0930 + 1: (109.0, 109.0, 109.0, 109.0),
        }
    )
    rec = run_contract(session, "C0-PRE")
    assert rec.status == "filled"
    assert rec.entry_time_utc == _epoch(session, M_0930 + 1)
    assert rec.target == pytest.approx(109.0 + 2 * 9.1)


def test_c0_close_inside_without_opposite_break_does_not_cancel_then_confirms():
    session = _session(
        {
            M_0930: _up_sweep(close=105.0),  # trava long
            M_0930 + 1: (106.0, 109.0, 103.0, 106.0),  # close dentro, sem romper L
            M_0930 + 2: (109.0, 112.0, 103.0, 111.0),  # primeiro close fora (>110)
            M_0930 + 3: (109.0, 109.0, 109.0, 109.0),  # entrada
            M_0930 + 4: (120.0, 128.0, 119.0, 127.3),  # toca o alvo 2R
        }
    )
    rec = run_contract(session, "C0-PRE")
    assert rec.status == "filled"
    assert rec.direction == "long"
    assert rec.entry_time_utc == _epoch(session, M_0930 + 3)
    assert rec.entry_price == pytest.approx(109.0)
    assert rec.initial_stop == pytest.approx(99.9)
    assert rec.initial_risk_distance == pytest.approx(9.1)
    assert rec.target == pytest.approx(109.0 + 2 * 9.1)  # 2R pos-fill
    assert rec.exit_reason == "tp"
    assert rec.gross_r == pytest.approx(2.0)


# ---------------------------------------------------------------------------
# Cutoff 10:30 estrito
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("contract_id", ["F0-PRE", "F0-OR15"])
def test_cutoff_entry_at_1030_exact_refused(contract_id):
    session = _session({M_1029: _up_sweep(close=109.0)})  # entrada seria 10:30
    rec = run_contract(session, contract_id)
    assert rec.status == "expired"
    assert rec.entry_price is None
    assert rec.entry_time_utc is None


def test_cutoff_entry_at_1029_accepted():
    session = _session(
        {M_1028: _up_sweep(close=109.0), M_1029: (108.0, 108.0, 108.0, 108.0)}
    )
    rec = run_contract(session, "F0-PRE")
    assert rec.status == "filled"
    assert rec.entry_time_utc == _epoch(session, M_1029)


def test_f1_confirmation_at_1029_entry_1030_refused():
    session = _session(
        {
            M_1028: _up_sweep(close=111.0),  # sweep as 10:28, close fora
            M_1029: (108.0, 109.0, 103.0, 105.0),  # confirmaria as 10:29...
        }
    )
    rec = run_contract(session, "F1-PRE")
    assert rec.status == "expired"  # ...mas a entrada as 10:30 e recusada
    assert rec.entry_price is None


def test_or15_search_starts_at_0945_not_before():
    # Violacao as 09:44 (antes do inicio OR15) nao fixa direcao OR15;
    # a primeira violacao valida e a de 09:45.
    session = _session(
        {
            M_0945 - 1: (98.0, 102.0, 98.0, 99.0),  # rompe L antes das 09:45
            M_0945: _up_sweep(close=105.0),  # sweep de topo confirma F1-OR15 barra 1
            M_0945 + 1: (108.0, 108.0, 108.0, 108.0),
        }
    )
    rec = run_contract(session, "F1-OR15")
    assert rec.status == "filled"
    assert rec.direction == "short"
    assert rec.entry_time_utc == _epoch(session, M_0945 + 1)


# ---------------------------------------------------------------------------
# SL/TP mesma barra, gaps, session_close
# ---------------------------------------------------------------------------


def test_same_bar_sl_tp_resolves_sl_first():
    session = _session(
        {
            M_0930: _up_sweep(close=109.0),
            M_0930 + 1: (108.0, 113.0, 99.0, 108.0),  # toca stop (112.1) e alvo (100)
        }
    )
    rec = run_contract(session, "F0-PRE")
    assert rec.status == "filled"
    assert rec.exit_reason == "sl"
    assert rec.flags["sl_first"] is True
    assert rec.flags["same_bar_sl_tp"] is True
    assert rec.gross_r == pytest.approx(-1.0)
    assert rec.exit_time_utc == _epoch(session, M_0930 + 1)


def test_gap_beyond_stop_exits_at_adverse_open():
    session = _session(
        {
            M_0930: _up_sweep(close=109.0),
            M_0930 + 1: (108.0, 108.0, 108.0, 108.0),
            M_0930 + 2: (113.0, 113.0, 112.0, 112.0),  # abre alem do stop 112.1
        }
    )
    rec = run_contract(session, "F0-PRE")
    assert rec.exit_reason == "gap_sl"
    assert rec.gross_r == pytest.approx((108.0 - 113.0) / 4.1)  # pior que -1R
    assert rec.gross_r < -1.0


def test_gap_beyond_target_exits_at_target_no_bonus():
    session = _session(
        {
            M_0930: _up_sweep(close=109.0),
            M_0930 + 1: (108.0, 108.0, 108.0, 108.0),
            M_0930 + 2: (99.0, 100.0, 98.0, 99.0),  # abre alem do alvo 100
        }
    )
    rec = run_contract(session, "F0-PRE")
    assert rec.exit_reason == "gap_tp"
    assert rec.gross_r == pytest.approx((108.0 - 100.0) / 4.1)  # no alvo, sem bonus da abertura 99


@pytest.mark.parametrize(
    "entry_bar",
    [(113.0, 113.0, 112.0, 112.0), (99.0, 100.0, 98.0, 99.0)],
)
def test_entry_gap_beyond_stop_or_target_rejected_no_trade(entry_bar):
    session = _session({M_0930: _up_sweep(close=109.0), M_0930 + 1: entry_bar})
    rec = run_contract(session, "F0-PRE")
    assert rec.status == "rejected_gap"
    assert rec.entry_price is None
    assert rec.gross_r is None
    assert rec.mtm_points == ()


def test_session_close_on_m1_1559_close():
    session = _session({M_0930: _up_sweep(close=109.0), M_0930 + 1: (108.0, 108.0, 108.0, 108.0)})
    rec = run_contract(session, "F0-PRE")
    assert rec.exit_reason == "session_close"
    assert rec.exit_time_utc == _epoch(session, M_LAST) + 60
    assert rec.gross_r == pytest.approx((108.0 - 105.0) / 4.1)


# ---------------------------------------------------------------------------
# Espelhado
# ---------------------------------------------------------------------------


def _f1_or15_tp_session():
    """F1-OR15 short entra 108 (stop 112.1, alvo 100) e sai no TP."""
    return _session(
        {
            M_0945: _up_sweep(close=105.0),  # confirma barra 1
            M_0945 + 1: (108.0, 108.0, 108.0, 108.0),  # entrada
            M_0945 + 2: (104.0, 105.0, 100.0, 104.0),  # low toca o alvo 100
        }
    )


def test_mirror_swaps_distances_same_fill_same_exit_bar():
    session = _f1_or15_tp_session()
    f1 = run_contract(session, "F1-OR15")
    assert f1.status == "filled" and f1.exit_reason == "tp"
    assert f1.initial_risk_distance == pytest.approx(4.1)  # d_sl
    assert f1.target == pytest.approx(100.0)  # d_tp = 8

    mirror = mirror_f1_or15(f1, session=session)
    assert mirror is not None
    assert mirror.contract_id == "MIRROR-F1-OR15"
    assert mirror.direction == "long"
    assert mirror.entry_price == pytest.approx(f1.entry_price)
    assert mirror.entry_time_utc == f1.entry_time_utc
    assert mirror.initial_stop == pytest.approx(100.0)  # entry - d_tp(F1)
    assert mirror.target == pytest.approx(112.1)  # entry + d_sl(F1)
    assert mirror.initial_risk_distance == pytest.approx(8.0)
    # mesmo preco/barra de saida: o alvo F1 e o stop do espelho
    assert mirror.exit_time_utc == f1.exit_time_utc
    assert mirror.exit_reason == "sl"
    assert mirror.gross_r == pytest.approx(-1.0)


def test_mirror_one_arg_from_record_same_result_on_tp_case():
    session = _f1_or15_tp_session()
    f1 = run_contract(session, "F1-OR15")
    mirror = mirror_f1_or15(f1)  # assinatura do plano: so o record
    assert mirror is not None
    assert mirror.initial_stop == pytest.approx(100.0)
    assert mirror.target == pytest.approx(112.1)
    assert mirror.gross_r == pytest.approx(-1.0)
    assert mirror.exit_time_utc == f1.exit_time_utc


def test_mirror_gap_tp_adverse_open_exact_with_session():
    # F1 sai gap_tp no alvo; o espelho abre alem do seu stop e sai na abertura adversa.
    session = _session(
        {
            M_0945: _up_sweep(close=105.0),
            M_0945 + 1: (108.0, 108.0, 108.0, 108.0),
            M_0945 + 2: (99.0, 100.0, 98.0, 99.0),  # abre alem do alvo F1 (100)
        }
    )
    f1 = run_contract(session, "F1-OR15")
    assert f1.exit_reason == "gap_tp"
    mirror = mirror_f1_or15(f1, session=session)
    assert mirror is not None
    assert mirror.exit_reason == "gap_sl"
    assert mirror.gross_r == pytest.approx((99.0 - 108.0) / 8.0)


def _assert_mirror_gap_tp_one_arg_matches_session(session, expected_gross_m):
    f1 = run_contract(session, "F1-OR15")
    assert f1.status == "filled" and f1.exit_reason == "gap_tp"
    assert f1.mfe_r is not None

    with_session = mirror_f1_or15(f1, session=session)
    without_session = mirror_f1_or15(f1)  # um argumento: so o record
    assert with_session is not None and without_session is not None

    # status/exit_reason espelhados e identicos nas duas derivacoes
    assert without_session.status == with_session.status == "filled"
    assert without_session.exit_reason == with_session.exit_reason == "gap_sl"
    assert without_session.direction == with_session.direction != f1.direction
    # gross real da abertura adversa (nao -1.0 do stop), DD e MTM final iguais
    assert without_session.gross_r == pytest.approx(with_session.gross_r)
    assert without_session.gross_r == pytest.approx(expected_gross_m)
    assert without_session.dd_mtm_r == pytest.approx(with_session.dd_mtm_r)
    assert without_session.mtm_points[-1] == pytest.approx(
        with_session.mtm_points[-1]
    )
    assert without_session.mtm_points[-1] == pytest.approx(without_session.gross_r)
    assert len(without_session.mtm_points) == len(with_session.mtm_points)


def test_mirror_gap_tp_one_arg_matches_session_short_f1():
    # F1 short entra 108 (stop 112.1, alvo 100) e sai gap_tp abrindo em 99;
    # espelho long sai gap_sl na abertura: (99 - 108) / 8 = -1.125 (nao -1.0).
    session = _session(
        {
            M_0945: _up_sweep(close=105.0),
            M_0945 + 1: (108.0, 108.0, 108.0, 108.0),
            M_0945 + 2: (99.0, 100.0, 98.0, 99.0),  # abre alem do alvo F1 (100)
        }
    )
    _assert_mirror_gap_tp_one_arg_matches_session(session, (99.0 - 108.0) / 8.0)


def test_mirror_gap_tp_one_arg_matches_session_long_f1():
    # F1 long entra 102 (stop 97.9, alvo 110) e sai gap_tp abrindo em 112;
    # espelho short sai gap_sl na abertura: -(112 - 102) / 8 = -1.25 (nao -1.0).
    session = _session(
        {
            M_0945: (102.0, 106.0, 98.0, 105.0),  # rompe so o fundo, close dentro
            M_0945 + 1: (102.0, 104.0, 101.0, 102.0),  # confirma barra 1
            M_0945 + 2: (102.0, 102.0, 102.0, 102.0),  # entrada long
            M_0945 + 3: (112.0, 113.0, 111.0, 112.0),  # abre alem do alvo F1 (110)
        }
    )
    _assert_mirror_gap_tp_one_arg_matches_session(session, -(112.0 - 102.0) / 8.0)


@pytest.mark.parametrize("kind", ["rejected_gap", "no_signal", "expired"])
def test_mirror_suppressed_when_f1_has_no_fill(kind):
    if kind == "rejected_gap":
        session = _session(
            {M_0945: _up_sweep(close=105.0), M_0945 + 1: (113.0, 113.0, 112.0, 112.0)}
        )
    elif kind == "expired":
        session = _session(
            {
                M_0945: _up_sweep(close=111.0),
                M_0945 + 1: (109.0, 111.0, 103.0, 111.0),
                M_0945 + 2: (109.0, 111.0, 103.0, 111.0),
            }
        )
    else:
        session = _session()
    rec = run_contract(session, "F1-OR15")
    assert rec.status == kind
    assert mirror_f1_or15(rec) is None
    assert mirror_f1_or15(rec, session=session) is None


# ---------------------------------------------------------------------------
# MTM/DD/MAE/MFE
# ---------------------------------------------------------------------------


def test_entry_and_exit_same_m1_no_double_counted_mtm():
    session = _session(
        {
            M_0930: _up_sweep(close=109.0),
            # barra de entrada ja toca o alvo; o close (108) NAO vira ponto extra
            M_0930 + 1: (108.0, 109.0, 99.0, 108.0),
        }
    )
    rec = run_contract(session, "F0-PRE")
    assert rec.exit_reason == "tp"
    assert len(rec.mtm_points) == 2  # 0R da entrada + saida realizada
    assert rec.mtm_points[0] == pytest.approx(0.0)
    assert rec.mtm_points[-1] == pytest.approx(rec.gross_r)


def test_always_negative_curve_dd_is_positive_magnitude():
    session = _session(
        {
            M_0930: (102.0, 106.0, 98.0, 101.0),  # rompe so o fundo: fade long
            M_0930 + 1: (102.0, 102.0, 102.0, 102.0),  # entrada long 102
            M_0930 + 2: (101.0, 101.0, 100.0, 100.0),
            M_0930 + 3: (100.0, 100.0, 99.0, 99.0),
            M_0930 + 4: (100.0, 101.0, 97.0, 100.0),  # toca stop 97.9
        }
    )
    rec = run_contract(session, "F0-PRE")
    assert rec.direction == "long"
    assert rec.gross_r == pytest.approx(-1.0)
    assert all(p <= 0.0 for p in rec.mtm_points)  # curva nunca positiva
    assert rec.dd_mtm_r == pytest.approx(-min(rec.mtm_points))  # magnitude desde a origem 0R
    assert rec.dd_mtm_r > 0.0
    assert rec.mae_r == pytest.approx((97.0 - 102.0) / 4.1)  # low da barra de saida
    assert rec.dd_adverse_intrabar_r == pytest.approx(-rec.mae_r)
    assert rec.dd_adverse_intrabar_r > rec.dd_mtm_r  # intrabar separado do MTM de fechamentos
    assert rec.mfe_r == pytest.approx(0.0)


def test_mae_mfe_dd_adverse_separated_from_close_mtm():
    session = _session(
        {
            M_0930: (102.0, 106.0, 98.0, 101.0),
            M_0930 + 1: (102.0, 102.0, 102.0, 102.0),  # entrada long 102, stop 97.9, alvo 110
            M_0930 + 2: (102.0, 104.0, 99.0, 101.0),  # spike adverso intrabar, close so -1/4.1R
            M_0930 + 3: (108.0, 110.0, 107.0, 109.0),  # TP no alvo 110
        }
    )
    rec = run_contract(session, "F0-PRE")
    assert rec.exit_reason == "tp"
    assert rec.mae_r == pytest.approx((99.0 - 102.0) / 4.1)
    assert rec.mfe_r == pytest.approx((110.0 - 102.0) / 4.1)
    assert rec.dd_adverse_intrabar_r == pytest.approx(-rec.mae_r)
    # DD MTM so ve fechamentos: pior marca e o close de -1/4.1R
    assert rec.dd_mtm_r == pytest.approx(1.0 / 4.1)
    assert rec.dd_adverse_intrabar_r > rec.dd_mtm_r


def test_end_record_and_closed_curve_excludes_end_and_cancelled():
    # Trade interrompido apos a entrada (sem barra 15:59): exit_reason=end.
    drop = set(range(M_0930 + 2, M_LAST + 1))
    session = _session(
        {M_0930: _up_sweep(close=109.0), M_0930 + 1: (108.0, 108.0, 108.0, 108.0)},
        drop=drop,
    )
    end_rec = run_contract(session, "F0-PRE")
    assert end_rec.status == "filled"
    assert end_rec.exit_reason == "end"

    fabricated = [
        OrbExecutionRecord(contract_id="F0-PRE", status="filled", gross_r=2.0, exit_reason="tp"),
        OrbExecutionRecord(
            contract_id="F0-PRE", status="filled", gross_r=-1.0, exit_reason="session_close"
        ),
        OrbExecutionRecord(contract_id="F0-PRE", status="filled", gross_r=-5.0, exit_reason="end"),
        OrbExecutionRecord(contract_id="F0-PRE", status="cancelled"),
        OrbExecutionRecord(contract_id="F1-PRE", status="filled", gross_r=-3.0, exit_reason="sl"),
    ]
    # curva dos fechados: 0 -> 2 -> 1 -> -2 ; DD = pico 2 ate -2 = 4 (end/cancelled fora)
    assert closed_curve_drawdown_r(fabricated) == pytest.approx(4.0)
    assert closed_curve_drawdown_r([end_rec]) == pytest.approx(0.0)


# ---------------------------------------------------------------------------
# Estados restantes / validacao
# ---------------------------------------------------------------------------


def test_no_signal_when_no_violation():
    rec = run_contract(_session(), "F0-PRE")
    assert rec.status == "no_signal"
    assert rec.direction is None
    assert rec.range_width == pytest.approx(10.0)
    assert rec.gross_r is None


def test_invalid_when_range_incomplete():
    session = _session(drop={M_PRE_START + 1})  # falta um minuto do PRE
    rec = run_contract(session, "F0-PRE")
    assert rec.status == "invalid"
    assert rec.entry_price is None


def test_unknown_contract_raises():
    with pytest.raises(ResearchError) as excinfo:
        run_contract(_session(), "F0-XX")
    assert excinfo.value.code == "invalid_orb_contract"


def test_asset_id_kwarg_recorded():
    rec = run_contract(_session(), "F0-PRE", asset_id="XAUUSD")
    assert rec.asset_id == "XAUUSD"
    assert rec.ny_date == "2024-01-02"
