"""Task 3 (plano G1-G3): sessoes ORB, E0 (compativel-oraculo), E0-strict, E15.

Somente sintetico (Global Constraints): barras de ``helpers.make_session_bars``
com overrides pontuais; nenhum CSV real, nenhum oraculo executado.

Ranges de referencia nos testes: PRE H=110/L=100 (extremo injetado as 08:12)
e OR15 H=110/L=100 (extremo injetado as 09:30); barras planas restantes valem
105 (meio de ambos os ranges), dentro de (100, 110) -- sem violacao/toque.
"""
from __future__ import annotations

from datetime import date, datetime
from zoneinfo import ZoneInfo

import pytest

from services.orb_research.clock import ny_minute_of_day
from services.orb_research.contracts import OrbBar
from services.orb_research.events import (
    build_sessions,
    classify_e0,
    classify_e0_strict,
    classify_e15,
    has_relevant_window_bar,
    strict_summary,
)
from tests.orb_research.helpers import make_session_bars

DAY = date(2024, 1, 2)  # terca-feira (inverno EST)
SATURDAY = date(2024, 1, 6)

M_PRE_START = 8 * 60 + 12  # 08:12 = 492
M_PRE_END = 9 * 60 + 12  # 09:12 = 552 (exclusivo)
M_0930 = 9 * 60 + 30  # 570
M_0945 = 9 * 60 + 45  # 585
M_LAST = 15 * 60 + 59  # 959

# (open, high, low, close) coerente que fixa H=110/L=100 no minuto do range.
_EXTREME = (105.0, 110.0, 100.0, 105.0)


def _session(overrides=None, drop=(), day=DAY):
    """Sessao sintetica completa 08:12-15:59, menos os minutos de ``drop``."""
    merged = {M_PRE_START: _EXTREME, M_0930: _EXTREME}
    merged.update(overrides or {})
    bars = make_session_bars(day, merged, or15=(100.0, 110.0))
    bars = [b for b in bars if ny_minute_of_day(b.epoch_utc) not in set(drop)]
    sessions = build_sessions(bars)
    assert len(sessions) == 1
    return sessions[0]


def _hl(high, low):
    """Override coerente (o=105, c=105) com high/low dados (low<=105<=high)."""
    return (105.0, float(high), float(low), 105.0)


# ---------------------------------------------------------------------------
# build_sessions
# ---------------------------------------------------------------------------


def test_build_sessions_ranges_minutes_and_calendar_flag():
    session = _session()
    assert session.ny_date == DAY
    assert len(session.bars) == 468  # 08:12..15:59 completos
    assert session.minutes_present == frozenset(range(M_PRE_START, M_LAST + 1))
    pre_minutes = [m for m in session.minutes_present if M_PRE_START <= m < M_PRE_END]
    assert len(pre_minutes) == 60  # range_pre 08:12-09:12 = 60 barras
    or15_minutes = [m for m in session.minutes_present if M_0930 <= m < M_0945]
    assert len(or15_minutes) == 15  # range_or15 09:30-09:45
    assert session.range_pre == (100.0, 110.0)  # (low, high)
    assert session.range_or15 == (100.0, 110.0)
    assert session.calendar_unverified is True


def test_has_relevant_window_bar_matches_oracle_universe():
    assert has_relevant_window_bar(_session()) is True
    # Domingo 17:00 NY: o oraculo so olha [08:12, 16:00); a sessao existe
    # no agrupamento por data NY, mas nao gera linha no CSV preservado.
    evening = OrbBar(
        epoch_utc=int(
            datetime(2024, 1, 7, 17, 0, tzinfo=ZoneInfo("America/New_York")).timestamp()
        ),
        open=100.0,
        high=101.0,
        low=99.0,
        close=100.0,
        tick_volume=0,
        real_volume=0,
        spread_points=None,
    )
    outside = build_sessions([evening])[0]
    assert outside.ny_date == date(2024, 1, 7)
    assert has_relevant_window_bar(outside) is False


def test_build_sessions_groups_sorts_multiple_dates():
    bars = make_session_bars(date(2024, 1, 3)) + make_session_bars(DAY)
    sessions = build_sessions(list(reversed(bars)))
    assert [s.ny_date for s in sessions] == [DAY, date(2024, 1, 3)]
    for session in sessions:
        epochs = [b.epoch_utc for b in session.bars]
        assert epochs == sorted(epochs)
        assert session.calendar_unverified is True


def test_preopen_flags_false_when_window_complete_without_break():
    session = _session()
    assert session.preopen_up is False
    assert session.preopen_down is False


def test_preopen_flags_true_up_and_down():
    session = _session(
        {
            9 * 60 + 15: _hl(111, 105),  # 09:15 high > H(pre)
            9 * 60 + 20: _hl(105, 99),  # 09:20 low < L(pre)
        }
    )
    assert session.preopen_up is True
    assert session.preopen_down is True


def test_preopen_unknown_when_gap_in_window_but_still_primary():
    # Gap em 09:15 (janela preopen 09:12-09:29): flag unknown, sem excluir a
    # sessao da coorte primaria (spec: janela preopen nao altera elegibilidade).
    session = _session(drop=(9 * 60 + 15,))
    assert session.preopen_up is None
    assert session.preopen_down is None
    assert session.primary_common is True


def test_preopen_unknown_when_range_pre_missing():
    bars = make_session_bars(DAY)
    bars = [b for b in bars if ny_minute_of_day(b.epoch_utc) >= M_0930]
    session = build_sessions(bars)[0]
    assert session.range_pre is None
    assert session.preopen_up is None
    assert session.preopen_down is None
    assert session.historical_reproduction is False
    assert session.primary_common is False
    assert session.calendar_unverified is True


def test_historical_reproduction_category():
    assert _session().historical_reproduction is True
    # Gap interno pos-range sinalizado, mas 60 do range + 15:59 presentes.
    assert _session(drop=(12 * 60,)).historical_reproduction is True
    # Sem o minuto 15:59, nao reproduz a coorte historica.
    assert _session(drop=(M_LAST,)).historical_reproduction is False
    # Sem um minuto do range (08:30), nao reproduz.
    assert _session(drop=(8 * 60 + 30,)).historical_reproduction is False
    assert _session().categories == frozenset(
        {"historical_reproduction", "primary_common"}
    )


@pytest.mark.parametrize(
    "minute,expected",
    [
        (M_PRE_START, False),
        (M_PRE_END - 1, False),
        (M_PRE_END, True),
        (M_0930 - 1, True),
        (M_0930, False),
        (M_0945 - 1, False),
        (M_0945, False),
        (M_LAST, False),
    ],
)
def test_primary_common_exact_window_boundaries(minute, expected):
    # PRE gap em [09:12,09:30) nao altera elegibilidade; qualquer ausencia
    # no range PRE, no OR15 ou no restante do pos ate 15:59 exclui.
    assert _session(drop=(minute,)).primary_common is expected


def test_primary_common_category():
    assert DAY.weekday() == 1  # terca
    assert _session().primary_common is True
    # Fim de semana: reproducao historica sim, primaria comum nao.
    assert SATURDAY.weekday() == 5
    saturday = _session(day=SATURDAY)
    assert saturday.primary_common is False
    assert saturday.historical_reproduction is True
    # Um minuto ausente em 09:30-15:59 exclui da primaria.
    assert _session(drop=(12 * 60,)).primary_common is False
    # Um minuto ausente no OR15 (09:35) exclui da primaria.
    assert _session(drop=(9 * 60 + 35,)).primary_common is False
    # Um minuto ausente no PRE (08:30) exclui da primaria.
    assert _session(drop=(8 * 60 + 30,)).primary_common is False


# ---------------------------------------------------------------------------
# E0 compativel com o oraculo (violacoes estritas, sem desfecho na barra do
# trigger, igualdade oposta != toque)
# ---------------------------------------------------------------------------

ORACLE_E0_KEYS = [
    "asset",
    "source_file",
    "session_date",
    "range_bars",
    "range_complete",
    "range_high",
    "range_low",
    "range_size",
    "preopen_break_up",
    "preopen_break_down",
    "preopen_break",
    "trigger",
    "trigger_time_ny",
    "opposite_reached",
    "opposite_time_ny",
    "time_to_opposite_minutes",
    "post_bars",
    "post_unique_minutes",
    "post_last_minute_ny",
    "window_reaches_15_59",
    "post_both_bars",
]


def test_e0_row_copies_oracle_field_names_and_values():
    session = _session(
        {
            9 * 60 + 15: _hl(111, 105),  # preopen break up
            M_0930: _hl(111, 105),  # trigger up as 09:30
            9 * 60 + 35: _hl(105, 99),  # opposite strict as 09:35
        }
    )
    row = classify_e0(session, asset="XAUUSD", source_file="XAUUSD_M1_x.csv")
    assert list(row.to_dict().keys()) == ORACLE_E0_KEYS
    assert row.asset == "XAUUSD"
    assert row.source_file == "XAUUSD_M1_x.csv"
    assert row.session_date == "2024-01-02"
    assert row.range_bars == 60
    assert row.range_complete is True
    assert row.range_high == 110.0
    assert row.range_low == 100.0
    assert row.range_size == 10.0
    assert row.preopen_break_up is True
    assert row.preopen_break_down is False
    assert row.preopen_break is True
    assert row.trigger == "up"
    assert row.trigger_time_ny == "2024-01-02 09:30:00"
    assert row.opposite_reached is True
    assert row.opposite_time_ny == "2024-01-02 09:35:00"
    assert row.time_to_opposite_minutes == 5
    assert row.post_bars == 390  # 09:30..15:59
    assert row.post_unique_minutes == 390
    # Espelha o oraculo: inteiro (minuto do dia), apesar do nome "_ny".
    assert row.post_last_minute_ny == 959
    assert isinstance(row.post_last_minute_ny, int)
    assert row.window_reaches_15_59 is True
    assert row.post_both_bars == 0


def test_e0_equality_is_not_violation():
    # high == H e low == L nao sao violacoes estritas: sem trigger.
    session = _session({M_0930: _EXTREME, M_0930 + 1: _hl(110, 100), M_0930 + 2: _hl(109, 101)})
    row = classify_e0(session)
    assert row.trigger == "none"
    assert row.trigger_time_ny is None
    assert row.opposite_reached is False
    assert row.opposite_time_ny is None
    assert row.time_to_opposite_minutes is None


def test_e0_no_outcome_on_trigger_bar_and_equality_opposite_not_touch():
    # Trigger up com low == L na propria barra: sem desfecho nessa barra e
    # igualdade oposta nao conta como toque; sem toque posterior, nao alcanca.
    session = _session({M_0930: _hl(111, 100)})
    row = classify_e0(session)
    assert row.trigger == "up"
    assert row.opposite_reached is False
    assert row.opposite_time_ny is None


def test_e0_opposite_requires_strict_violation_after_trigger_up():
    session = _session(
        {
            M_0930: _hl(111, 105),  # trigger up
            M_0930 + 1: _hl(105, 100),  # low == L: NAO e toque estrito (E0)
            M_0930 + 2: _hl(105, 99),  # low < L: toque estrito
        }
    )
    row = classify_e0(session)
    assert row.trigger == "up"
    assert row.opposite_reached is True
    assert row.opposite_time_ny == "2024-01-02 09:32:00"
    assert row.time_to_opposite_minutes == 2


def test_e0_trigger_down_mirror_strict():
    session = _session(
        {
            M_0930: _hl(105, 99),  # trigger down
            M_0930 + 1: _hl(110, 105),  # high == H: NAO e toque estrito (E0)
            M_0930 + 2: _hl(111, 105),  # high > H: toque estrito
        }
    )
    row = classify_e0(session)
    assert row.trigger == "down"
    assert row.opposite_reached is True
    assert row.opposite_time_ny == "2024-01-02 09:32:00"


def test_e0_ambiguous_first_bar_consumes_without_opposite():
    session = _session(
        {
            M_0930: _hl(111, 99),  # bilateral estrito na primeira barra
            M_0930 + 1: _hl(111, 99),  # posterior tambem bilateral
        }
    )
    row = classify_e0(session)
    assert row.trigger == "ambiguous"
    assert row.trigger_time_ny == "2024-01-02 09:30:00"
    # Oraculo nao testa desfecho na barra do trigger nem apos ambiguous.
    assert row.opposite_reached is False
    assert row.post_both_bars == 2


def test_e0_incomplete_range_and_missing_tail_flags():
    session = _session(drop=(8 * 60 + 30, M_LAST))
    row = classify_e0(session)
    assert row.range_bars == 59
    assert row.range_complete is False
    assert row.window_reaches_15_59 is False
    assert row.post_last_minute_ny == 958


# ---------------------------------------------------------------------------
# E15 -- tabela obrigatoria do plano (H=110, L=100, primeira barra 09:45)
# ---------------------------------------------------------------------------

E15_TABLE = [
    # (high, low, status, direction, flag_intrabar, trigger_minute)
    (111, 99, "ambiguous_first_break", None, False, M_0945),
    (111, 100, "not_reached", "up", True, M_0945),
    (110, 99, "not_reached", "down", True, M_0945),
    (111, 101, "not_reached", "up", False, M_0945),
    (109, 99, "not_reached", "down", False, M_0945),
    (110, 100, "no_trigger", None, False, None),
    (109, 100, "no_trigger", None, False, None),
    (110, 101, "no_trigger", None, False, None),
    (109, 101, "no_trigger", None, False, None),
]


@pytest.mark.parametrize(
    "high,low,status,direction,flag,trigger_minute", E15_TABLE
)
def test_e15_mandatory_table_first_bar(high, low, status, direction, flag, trigger_minute):
    session = _session({M_0945: _hl(high, low)})
    result = classify_e15(session)
    assert result.status == status
    assert result.direction == direction
    assert result.same_trigger_bar_intrabar_order_unknown is flag
    assert result.trigger_minute == trigger_minute
    assert result.range_high == 110.0
    assert result.range_low == 100.0
    assert result.range_complete is True


def test_e15_mandatory_example_flag_then_reached_never_ambiguous():
    # 09:45 high=111/low=100 (trigger_up + flag), 09:46 low=99 => reached.
    session = _session({M_0945: _hl(111, 100), M_0945 + 1: _hl(108, 99)})
    result = classify_e15(session)
    assert result.status == "reached"
    assert result.status != "ambiguous_first_break"
    assert result.direction == "up"
    assert result.same_trigger_bar_intrabar_order_unknown is True
    assert result.trigger_minute == M_0945
    assert result.opposite_minute == M_0945 + 1
    assert result.opposite_time_ny == "2024-01-02 09:46:00"


def test_e15_posterior_equality_is_touch():
    # Trigger up limpo; igualdade posterior no extremo oposto e toque (reached).
    session = _session({M_0945: _hl(111, 101), M_0945 + 1: _hl(108, 100)})
    result = classify_e15(session)
    assert result.status == "reached"
    assert result.direction == "up"
    assert result.same_trigger_bar_intrabar_order_unknown is False
    assert result.opposite_minute == M_0945 + 1


def test_e15_gap_before_trigger_censored_and_later_touch_ignored():
    session = _session(
        {M_0945 + 2: _hl(111, 101), M_0945 + 3: _hl(108, 99)},
        drop=(M_0945 + 1,),
    )
    result = classify_e15(session)
    assert result.status == "censored_before_trigger"
    assert result.direction is None
    assert result.trigger_minute is None


def test_e15_gap_after_trigger_censored_touch_after_gap_ignored():
    session = _session(
        {M_0945: _hl(111, 101), M_0945 + 3: _hl(108, 99)},
        drop=(M_0945 + 2,),
    )
    result = classify_e15(session)
    assert result.status == "censored_after_trigger"
    assert result.direction == "up"
    assert result.trigger_minute == M_0945
    assert result.opposite_minute is None


def test_e15_incomplete_or15_range_is_censored_before_trigger():
    session = _session({M_0945: _hl(111, 101)}, drop=(9 * 60 + 35,))
    result = classify_e15(session)
    assert result.range_complete is False
    assert result.status == "censored_before_trigger"
    assert result.direction is None


def test_e15_no_violation_on_complete_path_is_no_trigger():
    result = classify_e15(_session())
    assert result.status == "no_trigger"
    assert result.direction is None
    assert result.trigger_minute is None
    assert result.same_trigger_bar_intrabar_order_unknown is False


# ---------------------------------------------------------------------------
# E0-strict
# ---------------------------------------------------------------------------


def test_strict_same_bar_equality_up_is_intrabar_unknown_even_with_later_touch():
    session = _session(
        {
            M_0930: _hl(111, 100),  # topo estrito + low == L na propria barra
            M_0930 + 1: _hl(108, 99),  # toque posterior nao afirma sucesso
        }
    )
    result = classify_e0_strict(session)
    assert result.status == "intrabar_order_unknown"
    assert result.direction == "up"
    assert result.e0_direction == "up"
    # Contraste deliberado: no E0-oraculo o toque posterior estrito alcanca.
    assert classify_e0(session).opposite_reached is True


def test_strict_same_bar_equality_down_is_intrabar_unknown():
    session = _session(
        {
            M_0930: _hl(110, 99),  # fundo estrito + high == H na propria barra
            M_0930 + 1: _hl(111, 105),
        }
    )
    result = classify_e0_strict(session)
    assert result.status == "intrabar_order_unknown"
    assert result.direction == "down"
    assert result.e0_direction == "down"


def test_strict_true_bilateral_first_bar_is_ambiguous_not_unknown():
    session = _session({M_0930: _hl(111, 99)})
    result = classify_e0_strict(session)
    assert result.status == "ambiguous_first_break"
    assert result.direction is None
    assert result.e0_direction == "ambiguous"
    assert result.trigger_minute == M_0930


def test_strict_posterior_bilateral_after_direction_fixed_is_not_ambiguous():
    session = _session(
        {
            M_0930: _hl(111, 101),  # trigger up limpo
            M_0930 + 1: _hl(111, 99),  # bilateral POSTERIOR: direcao ja fixada
        }
    )
    result = classify_e0_strict(session)
    assert result.status == "reached"
    assert result.status != "ambiguous_first_break"
    assert result.direction == "up"
    assert result.opposite_minute == M_0930 + 1


def test_strict_reached_by_posterior_equality_and_not_reached():
    reached_up = classify_e0_strict(
        _session({M_0930: _hl(111, 101), M_0930 + 1: _hl(108, 100)})
    )
    assert reached_up.status == "reached"
    assert reached_up.direction == "up"

    reached_down = classify_e0_strict(
        _session({M_0930: _hl(109, 99), M_0930 + 1: _hl(110, 105)})
    )
    assert reached_down.status == "reached"
    assert reached_down.direction == "down"

    not_reached = classify_e0_strict(_session({M_0930: _hl(111, 101)}))
    assert not_reached.status == "not_reached"
    assert not_reached.direction == "up"

    no_trigger = classify_e0_strict(_session())
    assert no_trigger.status == "no_trigger"
    assert no_trigger.direction is None
    assert no_trigger.e0_direction is None


def test_strict_gap_before_trigger_censored_preserving_e0_direction():
    session = _session({M_0930 + 2: _hl(111, 101)}, drop=(M_0930 + 1,))
    # Direcao historica E0 preservada no replay...
    assert classify_e0(session).trigger == "up"
    result = classify_e0_strict(session)
    # ...mas fora da taxa strict: censored_before_trigger.
    assert result.status == "censored_before_trigger"
    assert result.e0_direction == "up"
    assert result.direction is None
    assert result.trigger_minute == M_0930 + 2


def test_strict_gap_after_trigger_censored():
    session = _session(
        {M_0930: _hl(111, 101), M_0930 + 3: _hl(108, 99)},
        drop=(M_0930 + 2,),
    )
    result = classify_e0_strict(session)
    assert result.status == "censored_after_trigger"
    assert result.direction == "up"
    assert result.e0_direction == "up"
    assert result.opposite_minute is None


def _strict_result(kind, index):
    """StrictResult sintetico do tipo pedido, com trigger em minuto variavel."""
    trigger_minute = M_0930 + index
    if kind == "reached":
        overrides = {
            trigger_minute: _hl(111, 101),
            trigger_minute + 1: _hl(105, 100),  # toque inclusivo posterior
        }
    elif kind == "not_reached":
        overrides = {trigger_minute: _hl(111, 101)}
    elif kind == "intrabar_order_unknown":
        overrides = {trigger_minute: _hl(111, 100)}
    else:  # pragma: no cover - guarda de fixture
        raise AssertionError(kind)
    return classify_e0_strict(_session(overrides))


def test_strict_summary_fixture_r6_f2_u2():
    results = (
        [_strict_result("reached", i) for i in range(6)]
        + [_strict_result("not_reached", i) for i in range(2)]
        + [_strict_result("intrabar_order_unknown", i) for i in range(2)]
    )
    from collections import Counter

    assert Counter(r.status for r in results) == {
        "reached": 6,
        "not_reached": 2,
        "intrabar_order_unknown": 2,
    }
    summary = strict_summary(results)
    assert summary["rate"] == pytest.approx(0.75)
    assert summary["lower"] == pytest.approx(0.60)
    assert summary["upper"] == pytest.approx(0.80)

    # Mesma fixture via contagens; censura/ambiguidade fora dos denominadores.
    counts = {
        "reached": 6,
        "not_reached": 2,
        "intrabar_order_unknown": 2,
        "censored_before_trigger": 3,
        "censored_after_trigger": 1,
        "ambiguous_first_break": 1,
        "no_trigger": 4,
    }
    by_counts = strict_summary(counts)
    assert by_counts["rate"] == pytest.approx(0.75)
    assert by_counts["lower"] == pytest.approx(0.60)
    assert by_counts["upper"] == pytest.approx(0.80)


def test_strict_summary_zero_denominators_are_null():
    assert strict_summary({}) == {"rate": None, "lower": None, "upper": None}
    assert strict_summary([]) == {"rate": None, "lower": None, "upper": None}
    zeros = {"reached": 0, "not_reached": 0, "intrabar_order_unknown": 0}
    assert strict_summary(zeros) == {"rate": None, "lower": None, "upper": None}
    # R+F=0 com U>0: taxa principal null, limites [0, 1] identificados.
    only_u = strict_summary({"intrabar_order_unknown": 3})
    assert only_u["rate"] is None
    assert only_u["lower"] == pytest.approx(0.0)
    assert only_u["upper"] == pytest.approx(1.0)
