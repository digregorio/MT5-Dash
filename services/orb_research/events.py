"""Sessoes ORB e estudos de eventos E0/E0-strict/E15 (plano G1-G3, Task 3).

Somente sintetico/offline: nenhuma leitura de CSV, oraculo real ou P&L vive
aqui. Tres classificacoes deliberadamente distintas:

- ``classify_e0`` reproduz o oraculo AEI-004 (``DayState``/``finalize_day``
  de ``tools/aei004_event_study.py``): violacoes **estritas** (``high > H`` /
  ``low < L``), sem testar desfecho na barra do trigger, igualdade no extremo
  oposto **nao** conta como toque, barra bilateral na primeira violacao e
  ``ambiguous``. ``E0Row`` espelha campo a campo a linha do oraculo
  (inclusive ``post_last_minute_ny`` como inteiro de minuto do dia).
- ``classify_e0_strict`` e a definicao nova ``same_trigger_bar_v1`` (spec
  sec. 5): mesma coorte/direcao inicial de E0, mas toque inclusivo
  (``low <= L`` apos topo / ``high >= H`` apos fundo); igualdade oposta na
  propria barra do trigger unilateral vira ``intrabar_order_unknown`` (nunca
  sucesso, mesmo com toque posterior); bilateral **posterior** a direcao
  fixada nao vira ambigua; primeiro gap inesperado em [09:30, 16:00) censura
  antes/depois do trigger. ``strict_summary`` publica
  ``rate=R/(R+F)``, ``lower=R/(R+F+U)``, ``upper=(R+U)/(R+F+U)`` com ``None``
  (null JSON) quando o denominador e 0; censura/ambiguidade/no-trigger ficam
  fora dos tres denominadores.
- ``classify_e15``: range OR15 [09:30, 09:45); busca a primeira violacao
  estrita em [09:45, 16:00). Bilateral estrita na primeira barra e
  ``ambiguous_first_break`` (unico caso bilateral); igualdade oposta na barra
  do trigger unilateral liga a flag
  ``same_trigger_bar_intrabar_order_unknown`` e mantem a busca posterior
  (toque inclusivo conta); gap antes de fixar a direcao e
  ``censored_before_trigger`` e depois e ``censored_after_trigger`` -- parar
  no primeiro gap, toque posterior ao gap nao recupera o desfecho.

Janelas (minuto do dia em America/New_York, intervalos fechados a esquerda):
PRE [08:12, 09:12), preopen [09:12, 09:30), OR15 [09:30, 09:45),
pos [09:30, 16:00) para E0/strict e [09:45, 16:00) para E15.

``OrbSession.calendar_unverified`` e sempre ``True`` na v1 (nenhum calendario
versionado): flag publicada, nao bloqueia gate sozinha, mas a ausencia dela
deve ser detectavel pelo gate do candidato (Task 9).
"""
from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import date, datetime

from services.orb_research.clock import ny_datetime, ny_minute_of_day
from services.orb_research.contracts import OrbBar
from services.research.contracts import ResearchError

__all__ = [
    "PRE_START_MINUTE",
    "PRE_END_MINUTE",
    "PREOPEN_END_MINUTE",
    "OR15_START_MINUTE",
    "OR15_END_MINUTE",
    "E15_START_MINUTE",
    "POST_START_MINUTE",
    "POST_END_MINUTE",
    "LAST_MINUTE",
    "OrbSession",
    "build_sessions",
    "has_relevant_window_bar",
    "E0Row",
    "classify_e0",
    "StrictResult",
    "classify_e0_strict",
    "strict_summary",
    "count_strict_statuses",
    "E15Result",
    "classify_e15",
]

PRE_START_MINUTE = 8 * 60 + 12  # 08:12
PRE_END_MINUTE = 9 * 60 + 12  # 09:12 (exclusivo)
PREOPEN_END_MINUTE = 9 * 60 + 30  # 09:30 (exclusivo)
OR15_START_MINUTE = 9 * 60 + 30  # 09:30
OR15_END_MINUTE = 9 * 60 + 45  # 09:45 (exclusivo)
E15_START_MINUTE = OR15_END_MINUTE  # 09:45
POST_START_MINUTE = PREOPEN_END_MINUTE  # 09:30
POST_END_MINUTE = 16 * 60  # 16:00 (exclusivo)
LAST_MINUTE = POST_END_MINUTE - 1  # 15:59

_STRICT_STATUSES = (
    "reached",
    "not_reached",
    "intrabar_order_unknown",
    "censored_before_trigger",
    "censored_after_trigger",
    "ambiguous_first_break",
    "no_trigger",
)


def _minute_label(day_iso: str, minute: int) -> str:
    """Rotulo oraculo ``"YYYY-MM-DD HH:MM:00"`` para um minuto do dia NY."""
    return f"{day_iso} {minute // 60:02d}:{minute % 60:02d}:00"


def _all_present(minutes: frozenset[int], start: int, end_exclusive: int) -> bool:
    return all(m in minutes for m in range(start, end_exclusive))


@dataclass(frozen=True)
class OrbSession:
    """Um dia NY de barras M1, com ranges PRE/OR15 derivados das barras.

    ``bars`` e ordenado por epoch e deduplicado por minuto NY (primeira barra
    vence duplicatas); toda barra deve pertencer a ``ny_date`` em NY.
    ``range_pre``/``range_or15`` sao tuplas ``(low, high)`` ou ``None`` quando
    nenhum minuto da janela esta presente. ``preopen_up``/``preopen_down``
    sao ``True``/``False`` quando a janela 09:12-09:29 esta completa e ha
    range PRE, e ``None`` (``unknown``) com gap na janela ou sem range --
    distinto dos booleanos oracle-compativeis de ``E0Row``.
    """

    ny_date: date
    bars: tuple[OrbBar, ...] = ()
    calendar_unverified: bool = True

    def __post_init__(self) -> None:
        if isinstance(self.ny_date, datetime) or not isinstance(self.ny_date, date):
            raise ResearchError(
                "invalid_orb_session",
                f"ny_date must be a datetime.date, got {type(self.ny_date).__name__}",
            )
        seen_minutes: set[int] = set()
        deduped: list[OrbBar] = []
        for bar in sorted(self.bars, key=lambda b: b.epoch_utc):
            moment = ny_datetime(bar.epoch_utc)
            if moment.date() != self.ny_date:
                raise ResearchError(
                    "invalid_orb_session",
                    f"bar at epoch {bar.epoch_utc} is NY {moment.date()}, "
                    f"expected {self.ny_date}",
                )
            minute = moment.hour * 60 + moment.minute
            if minute in seen_minutes:
                continue
            seen_minutes.add(minute)
            deduped.append(bar)
        object.__setattr__(self, "bars", tuple(deduped))

    @property
    def minutes_present(self) -> frozenset[int]:
        return frozenset(ny_minute_of_day(b.epoch_utc) for b in self.bars)

    @property
    def bars_by_minute(self) -> dict[int, OrbBar]:
        return {ny_minute_of_day(b.epoch_utc): b for b in self.bars}

    def _range_between(self, start: int, end_exclusive: int) -> tuple[float, float] | None:
        window = [
            b
            for b in self.bars
            if start <= ny_minute_of_day(b.epoch_utc) < end_exclusive
        ]
        if not window:
            return None
        return (min(b.low for b in window), max(b.high for b in window))

    @property
    def range_pre(self) -> tuple[float, float] | None:
        """``(low, high)`` de [08:12, 09:12), ou ``None`` sem barras na janela."""
        return self._range_between(PRE_START_MINUTE, PRE_END_MINUTE)

    @property
    def range_or15(self) -> tuple[float, float] | None:
        """``(low, high)`` de [09:30, 09:45), ou ``None`` sem barras na janela."""
        return self._range_between(OR15_START_MINUTE, OR15_END_MINUTE)

    @property
    def pre_complete(self) -> bool:
        """Todos os 60 minutos de [08:12, 09:12) presentes."""
        return _all_present(self.minutes_present, PRE_START_MINUTE, PRE_END_MINUTE)

    @property
    def or15_complete(self) -> bool:
        """Todos os 15 minutos de [09:30, 09:45) presentes."""
        return _all_present(self.minutes_present, OR15_START_MINUTE, OR15_END_MINUTE)

    @property
    def preopen_window_complete(self) -> bool:
        """Todos os minutos de [09:12, 09:30) presentes."""
        return _all_present(self.minutes_present, PRE_END_MINUTE, PREOPEN_END_MINUTE)

    @property
    def post_complete(self) -> bool:
        """Todos os minutos de [09:30, 15:59] presentes."""
        return _all_present(self.minutes_present, POST_START_MINUTE, POST_END_MINUTE)

    def _preopen_breaks(self) -> tuple[bool | None, bool | None]:
        range_pre = self.range_pre
        if range_pre is None or not self.preopen_window_complete:
            return (None, None)
        low, high = range_pre
        window = [
            b
            for b in self.bars
            if PRE_END_MINUTE <= ny_minute_of_day(b.epoch_utc) < PREOPEN_END_MINUTE
        ]
        return (
            any(b.high > high for b in window),
            any(b.low < low for b in window),
        )

    @property
    def preopen_up(self) -> bool | None:
        """``high > H(pre)`` em [09:12, 09:30); ``None`` = unknown (gap/sem range)."""
        return self._preopen_breaks()[0]

    @property
    def preopen_down(self) -> bool | None:
        """``low < L(pre)`` em [09:12, 09:30); ``None`` = unknown (gap/sem range)."""
        return self._preopen_breaks()[1]

    @property
    def historical_reproduction(self) -> bool:
        """Coorte historica do oraculo: 60 minutos do range PRE + minuto 15:59.

        Gaps internos fora do range sao apenas sinalizados (nao excluem).
        """
        return self.pre_complete and LAST_MINUTE in self.minutes_present

    @property
    def primary_common(self) -> bool:
        """Coorte primaria comum: seg-sex, PRE+OR15 completos e 09:30-15:59 cheio.

        Gap na janela preopen [09:12, 09:30) nao altera a elegibilidade.
        """
        return (
            self.ny_date.weekday() < 5
            and self.pre_complete
            and self.or15_complete
            and self.post_complete
        )

    @property
    def categories(self) -> frozenset[str]:
        cats: set[str] = set()
        if self.historical_reproduction:
            cats.add("historical_reproduction")
        if self.primary_common:
            cats.add("primary_common")
        return frozenset(cats)


def has_relevant_window_bar(session: OrbSession) -> bool:
    """True se a sessao tem ao menos uma barra em [08:12, 16:00) NY.

    O CSV preservado do oraculo AEI-004 so contem datas com ao menos uma
    barra nessa janela; sessoes de domingo a noite (17:00+) e datas sem
    pregao nessa faixa nao aparecem. O replay E0 usa este filtro para
    comparar exatamente o mesmo universo de linhas.
    """
    return any(
        PRE_START_MINUTE <= minute < POST_END_MINUTE
        for minute in session.minutes_present
    )


def build_sessions(bars: Iterable[OrbBar]) -> list[OrbSession]:
    """Agrupa barras por data NY (``America/New_York``), em ordem cronologica.

    Aceita um iteravel (inclusive gerador); sessoes sao devolvidas ordenadas
    pela data NY. Barras fora das janelas ORB permanecem na sessao, sem
    afetar ranges/categorias.
    """
    by_date: dict[date, list[OrbBar]] = {}
    for bar in bars:
        by_date.setdefault(ny_datetime(bar.epoch_utc).date(), []).append(bar)
    return [OrbSession(day, tuple(by_date[day])) for day in sorted(by_date)]


# ---------------------------------------------------------------------------
# E0 compativel com o oraculo
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class E0Row:
    """Linha diaria E0 espelhando ``finalize_day`` do oraculo AEI-004.

    Nomes/ordem identicos aos do oraculo (``to_dict``). ``asset``/
    ``source_file`` nao existem nas barras: ``classify_e0`` os aceita como
    kwargs opcionais (padrao ``""``) para o replay da Task 4 preencher.
    """

    asset: str = ""
    source_file: str = ""
    session_date: str = ""
    range_bars: int = 0
    range_complete: bool = False
    range_high: float | None = None
    range_low: float | None = None
    range_size: float | None = None
    preopen_break_up: bool = False
    preopen_break_down: bool = False
    preopen_break: bool = False
    trigger: str = "none"
    trigger_time_ny: str | None = None
    opposite_reached: bool = False
    opposite_time_ny: str | None = None
    time_to_opposite_minutes: int | None = None
    post_bars: int = 0
    post_unique_minutes: int = 0
    post_last_minute_ny: int | None = None
    window_reaches_15_59: bool = False
    post_both_bars: int = 0

    def to_dict(self) -> dict[str, object]:
        """Dict serializavel com as chaves do oraculo, na mesma ordem."""
        return {
            "asset": self.asset,
            "source_file": self.source_file,
            "session_date": self.session_date,
            "range_bars": self.range_bars,
            "range_complete": self.range_complete,
            "range_high": self.range_high,
            "range_low": self.range_low,
            "range_size": self.range_size,
            "preopen_break_up": self.preopen_break_up,
            "preopen_break_down": self.preopen_break_down,
            "preopen_break": self.preopen_break,
            "trigger": self.trigger,
            "trigger_time_ny": self.trigger_time_ny,
            "opposite_reached": self.opposite_reached,
            "opposite_time_ny": self.opposite_time_ny,
            "time_to_opposite_minutes": self.time_to_opposite_minutes,
            "post_bars": self.post_bars,
            "post_unique_minutes": self.post_unique_minutes,
            "post_last_minute_ny": self.post_last_minute_ny,
            "window_reaches_15_59": self.window_reaches_15_59,
            "post_both_bars": self.post_both_bars,
        }


@dataclass(frozen=True)
class _E0Scan:
    trigger: str | None
    trigger_minute: int | None
    opposite_minute: int | None
    range_minutes: frozenset[int]
    range_high: float | None
    range_low: float | None
    preopen_up: bool
    preopen_down: bool
    post_minutes: frozenset[int]
    post_bars: int
    post_both_bars: int


def _scan_e0(session: OrbSession) -> _E0Scan:
    """Reproducao sequencial de ``DayState.add_local`` do oraculo."""
    range_minutes: set[int] = set()
    range_high: float | None = None
    range_low: float | None = None
    preopen_up = False
    preopen_down = False
    trigger: str | None = None
    trigger_minute: int | None = None
    opposite_reached = False
    opposite_minute: int | None = None
    post_minutes: set[int] = set()
    post_bars = 0
    post_both_bars = 0

    for bar in session.bars:
        minute = ny_minute_of_day(bar.epoch_utc)
        if PRE_START_MINUTE <= minute < PRE_END_MINUTE:
            range_minutes.add(minute)
            range_high = bar.high if range_high is None else max(range_high, bar.high)
            range_low = bar.low if range_low is None else min(range_low, bar.low)
            continue
        if PRE_END_MINUTE <= minute < PREOPEN_END_MINUTE:
            if range_high is not None and bar.high > range_high:
                preopen_up = True
            if range_low is not None and bar.low < range_low:
                preopen_down = True
            continue
        if PREOPEN_END_MINUTE <= minute < POST_END_MINUTE:
            post_bars += 1
            post_minutes.add(minute)
            if range_high is None or range_low is None:
                continue
            up = bar.high > range_high
            down = bar.low < range_low
            if up and down:
                post_both_bars += 1
            if trigger is None:
                if up and down:
                    trigger = "ambiguous"
                    trigger_minute = minute
                elif up:
                    trigger = "up"
                    trigger_minute = minute
                elif down:
                    trigger = "down"
                    trigger_minute = minute
                continue
            if trigger == "up" and down and not opposite_reached:
                opposite_reached = True
                opposite_minute = minute
            elif trigger == "down" and up and not opposite_reached:
                opposite_reached = True
                opposite_minute = minute

    return _E0Scan(
        trigger=trigger,
        trigger_minute=trigger_minute,
        opposite_minute=opposite_minute,
        range_minutes=frozenset(range_minutes),
        range_high=range_high,
        range_low=range_low,
        preopen_up=preopen_up,
        preopen_down=preopen_down,
        post_minutes=frozenset(post_minutes),
        post_bars=post_bars,
        post_both_bars=post_both_bars,
    )


def classify_e0(
    session: OrbSession, asset: str = "", source_file: str = ""
) -> E0Row:
    """E0 oracle-compativel: violacoes estritas, sem desfecho na barra do trigger."""
    scan = _scan_e0(session)
    day_iso = session.ny_date.isoformat()
    return E0Row(
        asset=asset,
        source_file=source_file,
        session_date=day_iso,
        range_bars=len(scan.range_minutes),
        range_complete=len(scan.range_minutes) == PRE_END_MINUTE - PRE_START_MINUTE,
        range_high=scan.range_high,
        range_low=scan.range_low,
        range_size=(
            scan.range_high - scan.range_low
            if scan.range_high is not None and scan.range_low is not None
            else None
        ),
        preopen_break_up=scan.preopen_up,
        preopen_break_down=scan.preopen_down,
        preopen_break=scan.preopen_up or scan.preopen_down,
        trigger=scan.trigger or "none",
        trigger_time_ny=(
            _minute_label(day_iso, scan.trigger_minute)
            if scan.trigger_minute is not None
            else None
        ),
        opposite_reached=scan.opposite_minute is not None,
        opposite_time_ny=(
            _minute_label(day_iso, scan.opposite_minute)
            if scan.opposite_minute is not None
            else None
        ),
        time_to_opposite_minutes=(
            scan.opposite_minute - scan.trigger_minute
            if scan.trigger_minute is not None and scan.opposite_minute is not None
            else None
        ),
        post_bars=scan.post_bars,
        post_unique_minutes=len(scan.post_minutes),
        post_last_minute_ny=max(scan.post_minutes) if scan.post_minutes else None,
        window_reaches_15_59=LAST_MINUTE in scan.post_minutes,
        post_both_bars=scan.post_both_bars,
    )


# ---------------------------------------------------------------------------
# E0-strict (same_trigger_bar_v1)
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class StrictResult:
    """Resultado E0-strict de uma sessao.

    ``direction`` e a direcao conhecida na semantica strict (``None`` em
    ``censored_before_trigger``/``no_trigger``/``ambiguous_first_break``);
    ``e0_direction`` preserva a direcao E0-oraculo (``up``/``down``/
    ``ambiguous``/``None``) mesmo quando censurado antes do trigger.
    ``trigger_minute`` e o minuto do trigger strict; censurado antes do
    trigger, carrega o minuto do trigger E0 observado ignorando o gap.
    ``opposite_minute`` so e preenchido em ``reached``.
    """

    status: str
    direction: str | None = None
    e0_direction: str | None = None
    trigger_minute: int | None = None
    trigger_time_ny: str | None = None
    opposite_minute: int | None = None
    opposite_time_ny: str | None = None
    range_high: float | None = None
    range_low: float | None = None
    range_complete: bool = False
    session_date: str = ""
    last_observed_minute: int | None = None

    @property
    def e0_trigger(self) -> str | None:
        """Alias de ``e0_direction`` (nome ``trigger`` do oraculo/E0Row)."""
        return self.e0_direction


def classify_e0_strict(session: OrbSession) -> StrictResult:
    """E0-strict: toque inclusivo posterior; igualdade na barra do trigger e
    ``intrabar_order_unknown``; primeiro gap em [09:30, 16:00) censura."""
    day_iso = session.ny_date.isoformat()
    scan = _scan_e0(session)
    e0_direction = scan.trigger  # "up"/"down"/"ambiguous"/None
    range_pre = session.range_pre
    range_high = range_pre[1] if range_pre is not None else None
    range_low = range_pre[0] if range_pre is not None else None

    def _result(
        status: str,
        direction: str | None,
        trigger_minute: int | None,
        opposite_minute: int | None,
        last_observed: int | None,
    ) -> StrictResult:
        return StrictResult(
            status=status,
            direction=direction,
            e0_direction=e0_direction,
            trigger_minute=trigger_minute,
            trigger_time_ny=(
                _minute_label(day_iso, trigger_minute)
                if trigger_minute is not None
                else None
            ),
            opposite_minute=opposite_minute,
            opposite_time_ny=(
                _minute_label(day_iso, opposite_minute)
                if opposite_minute is not None
                else None
            ),
            range_high=range_high,
            range_low=range_low,
            range_complete=session.pre_complete,
            session_date=day_iso,
            last_observed_minute=last_observed,
        )

    if range_pre is None or not session.pre_complete:
        # Sem range PRE completo a direcao inicial nao e confiavel: censura
        # antes do trigger, preservando a direcao E0 apenas para o replay.
        present_post = [
            m for m in session.minutes_present if POST_START_MINUTE <= m < POST_END_MINUTE
        ]
        return _result(
            "censored_before_trigger",
            None,
            scan.trigger_minute,
            None,
            max(present_post) if present_post else None,
        )

    assert range_high is not None and range_low is not None  # range_pre completo
    bars = session.bars_by_minute
    direction: str | None = None
    trigger_minute: int | None = None
    last_observed: int | None = None

    for minute in range(POST_START_MINUTE, POST_END_MINUTE):
        bar = bars.get(minute)
        if bar is None:
            if direction is None:
                return _result(
                    "censored_before_trigger", None, scan.trigger_minute, None, last_observed
                )
            return _result(
                "censored_after_trigger", direction, trigger_minute, None, last_observed
            )
        last_observed = minute
        up = bar.high > range_high
        down = bar.low < range_low
        if direction is None:
            if up and down:
                return _result("ambiguous_first_break", None, minute, None, last_observed)
            if up:
                if bar.low <= range_low:
                    return _result(
                        "intrabar_order_unknown", "up", minute, None, last_observed
                    )
                direction, trigger_minute = "up", minute
            elif down:
                if bar.high >= range_high:
                    return _result(
                        "intrabar_order_unknown", "down", minute, None, last_observed
                    )
                direction, trigger_minute = "down", minute
            continue
        # Barra posterior ao trigger: toque inclusivo; bilateral aqui nao e
        # ambiguidade (a direcao ja foi fixada) -- apenas alcanca o extremo.
        if direction == "up" and bar.low <= range_low:
            return _result("reached", direction, trigger_minute, minute, last_observed)
        if direction == "down" and bar.high >= range_high:
            return _result("reached", direction, trigger_minute, minute, last_observed)

    if direction is None:
        return _result("no_trigger", None, None, None, last_observed)
    return _result("not_reached", direction, trigger_minute, None, last_observed)


def count_strict_statuses(
    results: Iterable[StrictResult],
) -> dict[str, int]:
    """Contagens por status strict (sete chaves, zeros incluidos)."""
    counts = {status: 0 for status in _STRICT_STATUSES}
    for result in results:
        if result.status not in counts:
            raise ResearchError(
                "invalid_strict_status", f"unknown strict status {result.status!r}"
            )
        counts[result.status] += 1
    return counts


def strict_summary(counts) -> dict[str, float | None]:
    """Taxa strict e limites de identificacao a partir de R/F/U.

    Aceita um mapping de contagens (chaves ``reached``/``not_reached``/
    ``intrabar_order_unknown``; demais status ignorados -- censura,
    ambiguidade e no-trigger ficam fora dos denominadores) ou um iteravel
    de ``StrictResult``/status. Retorna exatamente
    ``{"rate", "lower", "upper"}`` com ``None`` quando o denominador e 0:
    ``rate=R/(R+F)``, ``lower=R/(R+F+U)``, ``upper=(R+U)/(R+F+U)``.
    """
    if isinstance(counts, Mapping):
        reached = int(counts.get("reached", counts.get("R", 0)) or 0)
        failed = int(counts.get("not_reached", counts.get("F", 0)) or 0)
        unknown = int(
            counts.get("intrabar_order_unknown", counts.get("U", 0)) or 0
        )
    else:
        tally = count_strict_statuses(
            r if isinstance(r, StrictResult) else StrictResult(status=str(r))
            for r in counts
        )
        reached = tally["reached"]
        failed = tally["not_reached"]
        unknown = tally["intrabar_order_unknown"]

    if reached < 0 or failed < 0 or unknown < 0:
        raise ResearchError(
            "invalid_strict_counts", "strict counts must be >= 0"
        )
    known = reached + failed
    total = known + unknown
    return {
        "rate": reached / known if known > 0 else None,
        "lower": reached / total if total > 0 else None,
        "upper": (reached + unknown) / total if total > 0 else None,
    }


# ---------------------------------------------------------------------------
# E15
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class E15Result:
    """Resultado E15 de uma sessao (range OR15, busca a partir de 09:45).

    ``status`` in {``reached``, ``not_reached``, ``ambiguous_first_break``,
    ``no_trigger``, ``censored_before_trigger``, ``censored_after_trigger``}.
    A igualdade no extremo oposto na barra do trigger unilateral liga
    ``same_trigger_bar_intrabar_order_unknown`` sem encerrar a busca nem
    contar como toque: o alcance so vale em barra posterior (inclusivo).
    """

    status: str
    direction: str | None = None
    trigger_minute: int | None = None
    trigger_time_ny: str | None = None
    opposite_minute: int | None = None
    opposite_time_ny: str | None = None
    same_trigger_bar_intrabar_order_unknown: bool = False
    range_high: float | None = None
    range_low: float | None = None
    range_complete: bool = False
    session_date: str = ""

    @property
    def intrabar_order_unknown(self) -> bool:
        """Alias de ``same_trigger_bar_intrabar_order_unknown``."""
        return self.same_trigger_bar_intrabar_order_unknown


def classify_e15(session: OrbSession) -> E15Result:
    """E15: primeira violacao estrita em [09:45, 16:00) contra o range OR15."""
    day_iso = session.ny_date.isoformat()
    range_or15 = session.range_or15
    range_high = range_or15[1] if range_or15 is not None else None
    range_low = range_or15[0] if range_or15 is not None else None

    def _result(
        status: str,
        direction: str | None,
        trigger_minute: int | None,
        opposite_minute: int | None,
        intrabar_unknown: bool,
    ) -> E15Result:
        return E15Result(
            status=status,
            direction=direction,
            trigger_minute=trigger_minute,
            trigger_time_ny=(
                _minute_label(day_iso, trigger_minute)
                if trigger_minute is not None
                else None
            ),
            opposite_minute=opposite_minute,
            opposite_time_ny=(
                _minute_label(day_iso, opposite_minute)
                if opposite_minute is not None
                else None
            ),
            same_trigger_bar_intrabar_order_unknown=intrabar_unknown,
            range_high=range_high,
            range_low=range_low,
            range_complete=session.or15_complete,
            session_date=day_iso,
        )

    if range_or15 is None or not session.or15_complete:
        # E15 exige os 15 minutos do OR15: sem range completo, nao ha busca.
        return _result("censored_before_trigger", None, None, None, False)

    assert range_high is not None and range_low is not None  # range_or15 completo
    bars = session.bars_by_minute
    direction: str | None = None
    trigger_minute: int | None = None
    intrabar_unknown = False

    for minute in range(E15_START_MINUTE, POST_END_MINUTE):
        bar = bars.get(minute)
        if bar is None:
            if direction is None:
                return _result(
                    "censored_before_trigger", None, None, None, intrabar_unknown
                )
            return _result(
                "censored_after_trigger",
                direction,
                trigger_minute,
                None,
                intrabar_unknown,
            )
        up = bar.high > range_high
        down = bar.low < range_low
        if direction is None:
            if up and down:
                return _result(
                    "ambiguous_first_break", None, minute, None, False
                )
            if up:
                direction, trigger_minute = "up", minute
                intrabar_unknown = bar.low <= range_low
            elif down:
                direction, trigger_minute = "down", minute
                intrabar_unknown = bar.high >= range_high
            continue
        if direction == "up" and bar.low <= range_low:
            return _result(
                "reached", direction, trigger_minute, minute, intrabar_unknown
            )
        if direction == "down" and bar.high >= range_high:
            return _result(
                "reached", direction, trigger_minute, minute, intrabar_unknown
            )

    if direction is None:
        return _result("no_trigger", None, None, None, False)
    return _result(
        "not_reached", direction, trigger_minute, None, intrabar_unknown
    )
