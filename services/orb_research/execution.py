"""Execucao F0/F1/C0 + controle espelhado do laboratorio ORB (Task 5).

Somente sintetico/offline: nenhuma leitura de CSV, oraculo real ou P&L
real vive aqui. Seis contratos por sessao (``F0/F1/C0`` x ``PRE/OR15``),
uma oportunidade por sessao/contrato, mercado apenas na abertura da
barra seguinte a decisao conhecida no fechamento.

Sequencia causal por barra (spec. secao 7): ativar ordens ja conhecidas
-> fills/saidas intrabar -> fechar barra -> sinal -> agendar ordens
futuras. Uma decisao em close nunca usa high/low da propria barra para
preencher a ordem que agenda.

Semantica congelada nesta task (onde o plano nomeia o campo mas nao o
enum exato, a escolha fica registrada aqui e nos testes):

- ``direction`` e o lado do trade: ``long``/``short`` (``None`` sem
  direcao fixada: ``no_signal``/``ambiguous_first_break``/``invalid``).
- ``status``: ``filled`` (fill executado, inclusive com saida ``end``
  censurada), ``cancelled`` (toque-alvo/sweep ou barra de entrada
  ausente), ``no_signal`` (nenhuma violacao estrita fixou direcao),
  ``expired`` (direcao fixada mas sem confirmacao dentro da janela ou
  sinal/entrada nao estritamente antes das 10:30 NY),
  ``ambiguous_first_break``, ``invalidated_opposite`` (C0),
  ``rejected_gap`` (abertura de entrada fora de (stop, alvo) -- fade --
  ou alem do stop -- C0; sem trade), ``invalid`` (range ausente,
  incompleto ou de largura nao positiva).
- ``exit_reason``: ``tp``/``sl`` (toque inclusivo; mesma barra com os
  dois toques resolve ``sl`` com flags ``sl_first``+
  ``same_bar_sl_tp``), ``gap_sl`` (abertura alem do stop: sai na
  abertura adversa), ``gap_tp`` (abertura alem do alvo: sai no alvo,
  sem bonus), ``session_close`` (close da M1 15:59) e ``end``
  (dados acabam antes das 15:59; censurado, fora da curva de fechados).
- MTM: ``mtm_points`` em R no fechamento de cada M1 com posicao aberta,
  comecando no 0R incremental da entrada; saida intrabar e registrada
  no lugar da marca de close da mesma barra (sem dupla contagem).
  ``dd_mtm_r`` e a magnitude do drawdown dessa curva (origem 0R
  incluida); ``mae_r``/``mfe_r`` usam os extremos das barras com
  posicao aberta (na barra de saida por toque, o high/low completo;
  na de gap, so a abertura); ``dd_adverse_intrabar_r = max(0, -mae_r)``.
- Minutos ausentes: a confirmacao F1 exige a sequencia estrita minuto
  a minuto (sweep, +1, +2; minuto ausente quebra a sequencia e nao
  confirma), enquanto F0/C0 varrem apenas as barras presentes
  (primeira violacao / closes presentes, sem consecutividade). Com
  posicao aberta, minuto ausente nao gera marca MTM: a simulacao itera
  as barras presentes e a proxima marca/saida usa a proxima presente.
- Espelhado: ``mirror_f1_or15(f1_record, session=None)``. Com
  ``session`` a simulacao e exata sobre as barras (mesma entrada,
  distancias ``d_sl``/``d_tp`` do F1 trocadas de lado). Sem ``session``
  (assinatura de um argumento do plano) o espelho e derivado
  algebricamente do record F1, inclusive em ``gap_tp``: na barra do
  gap ``_touch(bar.open)`` registra a abertura em ``mfe_r`` (excursao
  anterior >= alvo teria saido em ``tp``), logo a saida ``gap_sl``
  espelhada vale ``-mfe_r * d_sl/d_tp``; fallback no stop espelhado so
  se ``mfe_r is None``. Fill F1 nao ``filled`` suprime o espelho
  (par 1:1).
"""
from __future__ import annotations

from dataclasses import dataclass

from services.orb_research.clock import ny_minute_of_day
from services.orb_research.contracts import OrbBar, OrbExecutionRecord
from services.orb_research.events import (
    E15_START_MINUTE,
    LAST_MINUTE,
    POST_START_MINUTE,
    OrbSession,
)
from services.research.contracts import ResearchError

__all__ = [
    "CONTRACT_IDS",
    "run_contract",
    "mirror_f1_or15",
    "closed_curve_drawdown_r",
]

CONTRACT_IDS = ("F0-PRE", "F0-OR15", "F1-PRE", "F1-OR15", "C0-PRE", "C0-OR15")
BUFFER_FRACTION = 0.01
CUTOFF_MINUTE = 10 * 60 + 30  # 10:30 NY: sinal (close) e entrada < cutoff

_FLAG_KEYS = ("sl_first", "same_bar_sl_tp", "same_trigger_bar_intrabar_order_unknown")


def _base_flags() -> dict[str, bool]:
    return {key: False for key in _FLAG_KEYS}


def _curve_drawdown(points: list[float] | tuple[float, ...]) -> float:
    """Magnitude do maior drawdown (pico ate vale) da curva, origem 0R."""
    peak = 0.0
    drawdown = 0.0
    for value in points:
        peak = max(peak, float(value))
        drawdown = max(drawdown, peak - float(value))
    return drawdown


def closed_curve_drawdown_r(records) -> float:
    """DD (magnitude, em R) da curva aditiva de trades *fechados*.

    Ordem cronologica e a ordem do iteravel. Exclui ``end`` (posicao
    censurada/aberta), cancelados e qualquer record sem ``gross_r``;
    inclui ``session_close``. Curva comeca em 0R.
    """
    cumulative = 0.0
    peak = 0.0
    drawdown = 0.0
    for record in records:
        if (
            record.status != "filled"
            or record.exit_reason == "end"
            or record.gross_r is None
        ):
            continue
        cumulative += float(record.gross_r)
        peak = max(peak, cumulative)
        drawdown = max(drawdown, peak - cumulative)
    return drawdown


@dataclass(frozen=True)
class _SimResult:
    exit_reason: str
    exit_price: float
    exit_time_utc: int
    gross_r: float
    mtm_points: tuple[float, ...]
    mae_r: float
    mfe_r: float
    dd_mtm_r: float
    dd_adverse_intrabar_r: float
    flags: dict[str, bool]


def _simulate_position(
    session: OrbSession,
    entry_minute: int,
    entry_price: float,
    stop: float,
    target: float,
    sign: int,
    flags: dict[str, bool],
) -> _SimResult:
    """Simula a posicao aberta: gaps na abertura, toques inclusivos intrabar.

    A barra de entrada ja foi validada (abertura estritamente dentro do
    corredor); seus toques contam porque a posicao existe desde a abertura.
    """
    bars_by_minute = session.bars_by_minute
    risk = abs(entry_price - stop)
    mtm: list[float] = [0.0]  # ponto incremental 0R da entrada
    mae_r = 0.0
    mfe_r = 0.0
    out_flags = dict(flags)

    def _touch(price: float) -> None:
        nonlocal mae_r, mfe_r
        r = sign * (price - entry_price) / risk
        mae_r = min(mae_r, r)
        mfe_r = max(mfe_r, r)

    _touch(entry_price)
    exit_reason: str | None = None
    exit_price: float | None = None
    exit_time: int | None = None

    present = sorted(m for m in bars_by_minute if entry_minute <= m <= LAST_MINUTE)
    for minute in present:
        bar = bars_by_minute[minute]
        if minute != entry_minute:
            # Gap na abertura vem antes de qualquer outro preco da barra.
            if sign > 0 and (bar.open < stop or bar.open > target):
                gap_sl = bar.open < stop
            elif sign < 0 and (bar.open > stop or bar.open < target):
                gap_sl = bar.open > stop
            else:
                gap_sl = None
            if gap_sl is not None:
                _touch(bar.open)
                exit_price = bar.open if gap_sl else target
                exit_reason = "gap_sl" if gap_sl else "gap_tp"
                exit_time = bar.epoch_utc
                mtm.append(sign * (exit_price - entry_price) / risk)
                break
        sl_touch = bar.low <= stop if sign > 0 else bar.high >= stop
        tp_touch = bar.high >= target if sign > 0 else bar.low <= target
        if sl_touch or tp_touch:
            _touch(bar.high)
            _touch(bar.low)
            if sl_touch:
                exit_price, exit_reason = stop, "sl"
                if tp_touch:
                    out_flags["sl_first"] = True
                    out_flags["same_bar_sl_tp"] = True
            else:
                exit_price, exit_reason = target, "tp"
            exit_time = bar.epoch_utc
            mtm.append(sign * (exit_price - entry_price) / risk)
            break
        _touch(bar.high)
        _touch(bar.low)
        mtm.append(sign * (bar.close - entry_price) / risk)
        if minute == LAST_MINUTE:
            exit_price, exit_reason = bar.close, "session_close"
            exit_time = bar.epoch_utc + 60  # fechamento da M1 15:59
            break

    if exit_reason is None:
        # Dados acabam antes das 15:59: censura no ultimo preco observado.
        last_bar = bars_by_minute[present[-1]]
        exit_price, exit_reason = last_bar.close, "end"
        exit_time = last_bar.epoch_utc + 60

    assert exit_price is not None and exit_time is not None
    gross_r = sign * (exit_price - entry_price) / risk
    return _SimResult(
        exit_reason=exit_reason,
        exit_price=exit_price,
        exit_time_utc=exit_time,
        gross_r=gross_r,
        mtm_points=tuple(mtm),
        mae_r=mae_r,
        mfe_r=mfe_r,
        dd_mtm_r=_curve_drawdown(mtm),
        dd_adverse_intrabar_r=max(0.0, -mae_r),
        flags=out_flags,
    )


def _record(
    session: OrbSession,
    contract_id: str,
    asset_id: str | None,
    status: str,
    *,
    direction: str | None = None,
    entry_time_utc: int | None = None,
    exit_time_utc: int | None = None,
    entry_price: float | None = None,
    initial_stop: float | None = None,
    target: float | None = None,
    gross_r: float | None = None,
    exit_reason: str | None = None,
    flags: dict[str, bool] | None = None,
    range_width: float | None = None,
    initial_risk_distance: float | None = None,
    mtm_points: tuple[float, ...] = (),
    mae_r: float | None = None,
    mfe_r: float | None = None,
    dd_mtm_r: float | None = None,
    dd_adverse_intrabar_r: float | None = None,
) -> OrbExecutionRecord:
    return OrbExecutionRecord(
        contract_id=contract_id,
        status=status,
        asset_id=asset_id,
        ny_date=session.ny_date.isoformat(),
        direction=direction,
        entry_time_utc=entry_time_utc,
        exit_time_utc=exit_time_utc,
        entry_price=entry_price,
        initial_stop=initial_stop,
        target=target,
        gross_r=gross_r,
        exit_reason=exit_reason,
        flags=flags if flags is not None else _base_flags(),
        range_width=range_width,
        initial_risk_distance=initial_risk_distance,
        mtm_points=mtm_points,
        mae_r=mae_r,
        mfe_r=mfe_r,
        dd_mtm_r=dd_mtm_r,
        dd_adverse_intrabar_r=dd_adverse_intrabar_r,
    )


def _filled_record(
    session: OrbSession,
    contract_id: str,
    asset_id: str | None,
    *,
    direction: str,
    sign: int,
    entry_minute: int,
    entry_price: float,
    stop: float,
    target: float,
    range_width: float,
    flags: dict[str, bool],
) -> OrbExecutionRecord:
    sim = _simulate_position(session, entry_minute, entry_price, stop, target, sign, flags)
    return _record(
        session,
        contract_id,
        asset_id,
        "filled",
        direction=direction,
        entry_time_utc=session.bars_by_minute[entry_minute].epoch_utc,
        exit_time_utc=sim.exit_time_utc,
        entry_price=entry_price,
        initial_stop=stop,
        target=target,
        gross_r=sim.gross_r,
        exit_reason=sim.exit_reason,
        flags=sim.flags,
        range_width=range_width,
        initial_risk_distance=abs(entry_price - stop),
        mtm_points=sim.mtm_points,
        mae_r=sim.mae_r,
        mfe_r=sim.mfe_r,
        dd_mtm_r=sim.dd_mtm_r,
        dd_adverse_intrabar_r=sim.dd_adverse_intrabar_r,
    )


def _first_violation(session: OrbSession, search_start: int, low: float, high: float):
    """Primeira barra presente (>= search_start) que viola estritamente um extremo."""
    for minute in sorted(session.bars_by_minute):
        if minute < search_start:
            continue
        bar = session.bars_by_minute[minute]
        up = bar.high > high
        down = bar.low < low
        if up or down:
            return minute, bar, up, down
    return None


def _fade_entry_rejected(entry_price: float, stop: float, target: float) -> bool:
    """Entrada fade valida so estritamente entre stop e alvo (abertura)."""
    return not (min(stop, target) < entry_price < max(stop, target))


def _schedule_fade_entry(
    session: OrbSession,
    contract_id: str,
    asset_id: str | None,
    *,
    direction: str,
    sign: int,
    entry_minute: int,
    stop: float,
    target: float,
    range_width: float,
    flags: dict[str, bool],
) -> OrbExecutionRecord:
    """Ativa a ordem de mercado agendada: cutoff, barra ausente, gap, fill."""
    if entry_minute >= CUTOFF_MINUTE:
        return _record(
            session, contract_id, asset_id, "expired",
            direction=direction, initial_stop=stop, target=target,
            flags=flags, range_width=range_width,
        )
    entry_bar = session.bars_by_minute.get(entry_minute)
    if entry_bar is None:
        # Mercado so na abertura exata seguinte: ausente cancela, nao espera.
        return _record(
            session, contract_id, asset_id, "cancelled",
            direction=direction, initial_stop=stop, target=target,
            flags=flags, range_width=range_width,
        )
    if _fade_entry_rejected(entry_bar.open, stop, target):
        return _record(
            session, contract_id, asset_id, "rejected_gap",
            direction=direction, initial_stop=stop, target=target,
            flags=flags, range_width=range_width,
        )
    return _filled_record(
        session, contract_id, asset_id,
        direction=direction, sign=sign, entry_minute=entry_minute,
        entry_price=entry_bar.open, stop=stop, target=target,
        range_width=range_width, flags=flags,
    )


def _run_f0(session, contract_id, asset_id, search_start, low, high, buffer) -> OrbExecutionRecord:
    width = high - low
    found = _first_violation(session, search_start, low, high)
    if found is None:
        return _record(session, contract_id, asset_id, "no_signal", range_width=width)
    sweep_minute, bar, up, down = found
    flags = _base_flags()
    if up and down:
        return _record(
            session, contract_id, asset_id, "ambiguous_first_break",
            flags=flags, range_width=width,
        )
    if up:
        direction, sign, stop, target = "short", -1, bar.high + buffer, low
        opposite_touch = bar.low <= low
    else:
        direction, sign, stop, target = "long", 1, bar.low - buffer, high
        opposite_touch = bar.high >= high
    if opposite_touch:
        flags["same_trigger_bar_intrabar_order_unknown"] = True
        return _record(
            session, contract_id, asset_id, "cancelled",
            direction=direction, initial_stop=stop, target=target,
            flags=flags, range_width=width,
        )
    return _schedule_fade_entry(
        session, contract_id, asset_id,
        direction=direction, sign=sign, entry_minute=sweep_minute + 1,
        stop=stop, target=target, range_width=width, flags=flags,
    )


def _run_f1(session, contract_id, asset_id, search_start, low, high, buffer) -> OrbExecutionRecord:
    width = high - low
    found = _first_violation(session, search_start, low, high)
    if found is None:
        return _record(session, contract_id, asset_id, "no_signal", range_width=width)
    sweep_minute, bar, up, down = found
    flags = _base_flags()
    if up and down:
        return _record(
            session, contract_id, asset_id, "ambiguous_first_break",
            flags=flags, range_width=width,
        )
    if up:
        direction, sign, target = "short", -1, low
    else:
        direction, sign, target = "long", 1, high
    adverse: float | None = None
    confirmed_minute: int | None = None
    stop: float | None = None
    for offset in range(3):  # barras 1..3 a partir do sweep, inclusive
        minute = sweep_minute + offset
        current = session.bars_by_minute.get(minute)
        if current is None:
            break  # sequencia quebrada: sem confirmacao possivel na janela
        adverse = (
            current.high if adverse is None else max(adverse, current.high)
        ) if up else (
            current.low if adverse is None else min(adverse, current.low)
        )
        target_touch = current.low <= low if up else current.high >= high
        if target_touch:
            if offset == 0:
                flags["same_trigger_bar_intrabar_order_unknown"] = True
            return _record(
                session, contract_id, asset_id, "cancelled",
                direction=direction, target=target, flags=flags, range_width=width,
            )
        if low < current.close < high:
            confirmed_minute = minute
            stop = adverse + buffer if up else adverse - buffer
            break
    if confirmed_minute is None or stop is None:
        return _record(
            session, contract_id, asset_id, "expired",
            direction=direction, target=target, flags=flags, range_width=width,
        )
    return _schedule_fade_entry(
        session, contract_id, asset_id,
        direction=direction, sign=sign, entry_minute=confirmed_minute + 1,
        stop=stop, target=target, range_width=width, flags=flags,
    )


def _run_c0(session, contract_id, asset_id, search_start, low, high, buffer) -> OrbExecutionRecord:
    width = high - low
    found = _first_violation(session, search_start, low, high)
    if found is None:
        return _record(session, contract_id, asset_id, "no_signal", range_width=width)
    sweep_minute, bar, up, down = found
    flags = _base_flags()
    if up and down:
        return _record(
            session, contract_id, asset_id, "ambiguous_first_break",
            flags=flags, range_width=width,
        )
    if up:
        direction, sign, stop = "long", 1, low - buffer
        flags["same_trigger_bar_intrabar_order_unknown"] = bar.low <= low
    else:
        direction, sign, stop = "short", -1, high + buffer
        flags["same_trigger_bar_intrabar_order_unknown"] = bar.high >= high

    confirmed_minute: int | None = None
    bars_by_minute = session.bars_by_minute
    for minute in sorted(bars_by_minute):
        if minute < sweep_minute or minute >= CUTOFF_MINUTE:
            continue  # depois do cutoff a oportunidade ja expirou
        current = bars_by_minute[minute]
        # Violacao estrita do extremo oposto invalida antes de qualquer
        # confirmacao na mesma barra, mesmo fechando fora na direcao original.
        opposite = current.low < low if up else current.high > high
        if opposite:
            return _record(
                session, contract_id, asset_id, "invalidated_opposite",
                direction=direction, initial_stop=stop, flags=flags, range_width=width,
            )
        outside = current.close > high if up else current.close < low
        if outside:
            confirmed_minute = minute
            break
        # Close dentro (ou na borda) sem romper o oposto: nao cancela.
    if confirmed_minute is None:
        return _record(
            session, contract_id, asset_id, "expired",
            direction=direction, initial_stop=stop, flags=flags, range_width=width,
        )
    entry_minute = confirmed_minute + 1
    if entry_minute >= CUTOFF_MINUTE:
        return _record(
            session, contract_id, asset_id, "expired",
            direction=direction, initial_stop=stop, flags=flags, range_width=width,
        )
    entry_bar = bars_by_minute.get(entry_minute)
    if entry_bar is None:
        return _record(
            session, contract_id, asset_id, "cancelled",
            direction=direction, initial_stop=stop, flags=flags, range_width=width,
        )
    entry_price = entry_bar.open
    risk = (entry_price - stop) if sign > 0 else (stop - entry_price)
    if risk <= 0:
        return _record(
            session, contract_id, asset_id, "rejected_gap",
            direction=direction, initial_stop=stop, flags=flags, range_width=width,
        )
    target = entry_price + sign * 2.0 * risk  # 2R calculado apos o fill
    return _filled_record(
        session, contract_id, asset_id,
        direction=direction, sign=sign, entry_minute=entry_minute,
        entry_price=entry_price, stop=stop, target=target,
        range_width=width, flags=flags,
    )


def run_contract(
    session: OrbSession, contract_id: str, *, asset_id: str | None = None
) -> OrbExecutionRecord:
    """Executa um dos seis contratos (``F0/F1/C0`` x ``PRE/OR15``) na sessao.

    ``asset_id`` e opcional (a sessao nao carrega o ativo); quando dado,
    apenas identifica o record -- nenhuma estatistica mistura ativos aqui.
    """
    if contract_id not in CONTRACT_IDS:
        raise ResearchError(
            "invalid_orb_contract", f"unknown contract_id {contract_id!r}"
        )
    if asset_id is not None and (not isinstance(asset_id, str) or not asset_id):
        raise ResearchError("invalid_orb_contract", "asset_id must be a non-empty string or None")
    variant, range_id = contract_id.split("-", 1)
    if range_id == "PRE":
        rng, complete, search_start = session.range_pre, session.pre_complete, POST_START_MINUTE
    else:
        rng, complete, search_start = session.range_or15, session.or15_complete, E15_START_MINUTE
    width = (rng[1] - rng[0]) if rng is not None else None
    if rng is None or not complete or width is None or width <= 0:
        return _record(
            session, contract_id, asset_id, "invalid", range_width=width
        )
    low, high = float(rng[0]), float(rng[1])
    buffer = BUFFER_FRACTION * (high - low)
    if variant == "F0":
        return _run_f0(session, contract_id, asset_id, search_start, low, high, buffer)
    if variant == "F1":
        return _run_f1(session, contract_id, asset_id, search_start, low, high, buffer)
    return _run_c0(session, contract_id, asset_id, search_start, low, high, buffer)


def mirror_f1_or15(
    f1_record: OrbExecutionRecord, session: OrbSession | None = None
) -> OrbExecutionRecord | None:
    """Controle espelhado 1:1 do F1-OR15: mesma entrada, distancias trocadas.

    ``d_sl = |entry - stop_F1|`` vira a distancia ao alvo espelhado e
    ``d_tp = |target_F1 - entry|`` a distancia ao stop espelhado, do
    lado oposto. Fill F1 nao ``filled`` (inclui rejeitado por gap)
    suprime o espelho. Com ``session`` a trajetoria e resimulada sobre
    as barras; sem ela, derivacao algebrica do record (ver docstring
    do modulo para o caso ``gap_tp``).
    """
    if f1_record.contract_id != "F1-OR15":
        raise ResearchError(
            "invalid_orb_contract",
            f"mirror requires an F1-OR15 record, got {f1_record.contract_id!r}",
        )
    if f1_record.status != "filled":
        return None
    entry = f1_record.entry_price
    stop_f1 = f1_record.initial_stop
    target_f1 = f1_record.target
    if entry is None or stop_f1 is None or target_f1 is None:
        return None
    if f1_record.direction == "long":
        sign_f1 = 1
    elif f1_record.direction == "short":
        sign_f1 = -1
    else:  # record fabricado sem direcao: infere pelo lado do stop
        sign_f1 = 1 if stop_f1 < entry else -1
    d_sl = abs(entry - stop_f1)
    d_tp = abs(target_f1 - entry)
    if d_sl <= 0 or d_tp <= 0:
        return None
    sign_m = -sign_f1
    direction_m = "long" if sign_m > 0 else "short"
    stop_m = entry - sign_m * d_tp
    target_m = entry + sign_m * d_sl

    if session is not None:
        if f1_record.ny_date is not None and f1_record.ny_date != session.ny_date.isoformat():
            raise ResearchError(
                "invalid_orb_mirror", "session date does not match the F1 record"
            )
        if f1_record.entry_time_utc is None:
            return None
        entry_minute = ny_minute_of_day(f1_record.entry_time_utc)
        entry_bar: OrbBar | None = session.bars_by_minute.get(entry_minute)
        if entry_bar is None or entry_bar.open != entry:
            raise ResearchError(
                "invalid_orb_mirror", "session does not contain the F1 entry bar/open"
            )
        sim = _simulate_position(
            session, entry_minute, entry, stop_m, target_m, sign_m, _base_flags()
        )
        return OrbExecutionRecord(
            contract_id="MIRROR-F1-OR15",
            status="filled",
            asset_id=f1_record.asset_id,
            ny_date=f1_record.ny_date,
            direction=direction_m,
            entry_time_utc=f1_record.entry_time_utc,
            exit_time_utc=sim.exit_time_utc,
            entry_price=entry,
            initial_stop=stop_m,
            target=target_m,
            gross_r=sim.gross_r,
            exit_reason=sim.exit_reason,
            flags=sim.flags,
            range_width=f1_record.range_width,
            initial_risk_distance=d_tp,
            mtm_points=sim.mtm_points,
            mae_r=sim.mae_r,
            mfe_r=sim.mfe_r,
            dd_mtm_r=sim.dd_mtm_r,
            dd_adverse_intrabar_r=sim.dd_adverse_intrabar_r,
        )

    # Derivacao algebrica (sem barras): os precos stop/alvo do espelho sao
    # exatamente os do F1 trocados, logo a primeira travessia de nivel e a
    # mesma para os dois lados; os pontos de fechamento convertem por
    # fator -d_sl(F1)/d_tp(F1) com sinal invertido.
    flags = _base_flags()
    same_bar = bool(f1_record.flags.get("same_bar_sl_tp"))
    scale = d_sl / d_tp
    mtm_f1 = list(f1_record.mtm_points)
    if f1_record.exit_reason in ("tp", "sl", "gap_sl", "gap_tp") and mtm_f1:
        prior = mtm_f1[:-1]  # ultimo ponto e a saida intrabar/gap, nao um close
    else:
        prior = mtm_f1
    mtm_m = tuple(-point * scale for point in prior)

    if same_bar:
        flags["sl_first"] = True
        flags["same_bar_sl_tp"] = True
        exit_reason, exit_price = "sl", stop_m
        gross_m = -1.0
    elif f1_record.exit_reason == "tp":
        exit_reason, exit_price, gross_m = "sl", stop_m, -1.0
    elif f1_record.exit_reason == "sl":
        exit_reason, exit_price, gross_m = "tp", target_m, d_sl / d_tp
    elif f1_record.exit_reason == "gap_sl":
        exit_reason, exit_price, gross_m = "gap_tp", target_m, d_sl / d_tp
    elif f1_record.exit_reason == "gap_tp":
        # Na barra do gap, _touch(bar.open) grava a abertura em mfe_r e
        # excursao anterior >= alvo teria saido em tp; logo mfe_r == R(abertura)
        # e a saida gap_sl espelhada vale -mfe_r * scale (fallback: stop).
        exit_reason, exit_price = "gap_sl", stop_m
        gross_m = -f1_record.mfe_r * scale if f1_record.mfe_r is not None else -1.0
    elif f1_record.exit_reason in ("session_close", "end"):
        exit_reason = f1_record.exit_reason
        last_r = f1_record.gross_r
        if last_r is None and mtm_f1:
            last_r = mtm_f1[-1]
        if last_r is None:
            return None
        exit_price = entry + sign_f1 * last_r * d_sl
        gross_m = sign_m * (exit_price - entry) / d_tp
    else:
        return None

    if f1_record.exit_reason in ("tp", "sl", "gap_sl", "gap_tp") or same_bar:
        mtm_m = mtm_m + (gross_m,)
    mae_m = (
        -f1_record.mfe_r * scale if f1_record.mfe_r is not None else None
    )
    mfe_m = (
        -f1_record.mae_r * scale if f1_record.mae_r is not None else None
    )
    return OrbExecutionRecord(
        contract_id="MIRROR-F1-OR15",
        status="filled",
        asset_id=f1_record.asset_id,
        ny_date=f1_record.ny_date,
        direction=direction_m,
        entry_time_utc=f1_record.entry_time_utc,
        exit_time_utc=f1_record.exit_time_utc,
        entry_price=entry,
        initial_stop=stop_m,
        target=target_m,
        gross_r=gross_m,
        exit_reason=exit_reason,
        flags=flags,
        range_width=f1_record.range_width,
        initial_risk_distance=d_tp,
        mtm_points=mtm_m,
        mae_r=mae_m,
        mfe_r=mfe_m,
        dd_mtm_r=_curve_drawdown(mtm_m),
        dd_adverse_intrabar_r=max(0.0, -mae_m) if mae_m is not None else None,
    )
