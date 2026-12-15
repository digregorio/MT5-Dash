"""Adapter ORB -> ``classify_trades`` canonico global (Task 6, plano G1-G3).

Matriz nativo -> canonico (spec secao 2, plano Task 6). O filtro acontece
ANTES de chamar ``services.backtest_contract.classify_trades`` porque o
classificador bruto conta ``status="cancelled"`` como forced-end e
``END``/abertos como fora das estatisticas -- aqui essas categorias tem
ledger/contadores proprios e nunca viram trade canonico:

- ``filled`` fechado (``tp``/``sl``/``gap_sl``/``gap_tp``/``session_close``)
  com R finito e risco valido -> dict ``status="closed"`` (W/L/BE pelo
  sinal de R), sem ``forced_end``/``exit_kind="end"``.
- ``filled`` fechado sem R classificavel (``gross_r is None``) ->
  ``unrated`` sinalizado ao classificador real via
  ``r_reason="no_stop"`` + ``r_multiple=None`` (``_result_value`` devolve
  ``None`` -> contador ``unrated``; nunca BE por default).
- ``filled`` com ``exit_reason="end"`` ou ``status="open"`` -> censura
  nativa ``open_censored``, fora da lista de trades; nunca loss/zero/BE.
- ``cancelled``/``no_signal``/``expired``/``ambiguous_first_break``/
  ``invalidated_opposite``/``rejected_gap`` (sem fill) -> somente
  ``opportunity_ledger``.
- ``invalid`` -> somente ``rejected_ledger``.
- Pre-validacao dos candidatos preenchidos: R ou preco NaN/+-Inf e
  risco inicial ausente/zero/negativo/nao-finito ->
  ``integrity_errors`` + ``rejected_ledger``; o registro NAO e enviado
  ao classificador. Risco invalido e falha de integridade, nao unrated.

``pf_state``: se ``unrated>0`` e nenhum fechado classificavel foi ao
classificador, sobrescreve para ``"unrated_only"`` com
``profit_factor=None``/``win_rate=None`` (o bruto diria
``all_breakeven``). Coorte vazia mantem ``no_trades``; so-BE
classificavel mantem ``all_breakeven``; mista mantem o estado do
classificador. ``classify_trades`` global nao e alterado.

Reconciliacao (categorias finais mutuamente exclusivas; registro de
integridade entra em ``rejected``, nao em ``filled``):
``attempts = rejected + no_fill + filled`` e
``filled = classifiable + unrated + open_censored``.

Chaves do dict canonico: somente as que o classificador real le para
unidade R -- ``status``, ``exit_reason``, ``exit_price``, ``r_multiple``
(sem ``profit_r``: havendo ``r_multiple``, ele tem precedencia) e
``r_reason``. ``exit_price`` e derivado de
``entry +/- gross_r * initial_risk_distance`` quando possivel (o record
ORB nao carrega preco de saida); com ``status="closed"`` o classificador
nao trata ``exit_price=None`` como aberto (``_is_open`` isenta
``closed``), caso do unrated.
"""
from __future__ import annotations

import math
from collections.abc import Iterable
from dataclasses import dataclass

from services.backtest_contract import classify_trades
from services.orb_research.contracts import OrbExecutionRecord

__all__ = [
    "OrbAdapterResult",
    "OrbReversalAdapter",
    "to_canonical_dict",
]

_CLOSED_EXIT_REASONS = frozenset(
    {"tp", "sl", "gap_sl", "gap_tp", "session_close"}
)
_NO_FILL_STATUSES = frozenset(
    {
        "cancelled",
        "no_signal",
        "expired",
        "ambiguous_first_break",
        "invalidated_opposite",
        "rejected_gap",
    }
)
_PRICE_FIELDS = ("entry_price", "initial_stop", "target", "range_width")


def _is_finite_number(value: object) -> bool:
    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and math.isfinite(float(value))
    )


def _has_nonfinite_result_or_price(record: OrbExecutionRecord) -> bool:
    """R/preco presente e nao-finito (ou nao numerico) => integridade."""
    if record.gross_r is not None and not _is_finite_number(record.gross_r):
        return True
    return any(
        getattr(record, name) is not None
        and not _is_finite_number(getattr(record, name))
        for name in _PRICE_FIELDS
    )


def _risk_invalid(record: OrbExecutionRecord) -> bool:
    risk = record.initial_risk_distance
    return not _is_finite_number(risk) or float(risk) <= 0


def _derived_exit_price(record: OrbExecutionRecord) -> float | None:
    if (
        record.gross_r is None
        or record.entry_price is None
        or _risk_invalid(record)
    ):
        return None
    if record.direction == "long":
        sign = 1.0
    elif record.direction == "short":
        sign = -1.0
    elif record.initial_stop is not None and record.initial_stop != record.entry_price:
        sign = 1.0 if record.entry_price > record.initial_stop else -1.0
    else:
        return None
    return float(record.entry_price) + sign * float(record.gross_r) * float(
        record.initial_risk_distance  # type: ignore[arg-type]
    )


def to_canonical_dict(record: OrbExecutionRecord) -> dict | None:
    """Converte UM record fechado classificavel/unrated; senao ``None``.

    Pura (sem engine): devolve ``None`` para ``invalid``, sem-fill,
    ``end``/``open``, saida desconhecida, NaN/Inf em R/precos e risco
    inicial invalido -- esses destinos sao do ``classify`` (ledgers /
    integridade), nunca um dict mandado ao classificador.
    """
    if record.status != "filled":
        return None
    if record.exit_reason not in _CLOSED_EXIT_REASONS:
        return None
    if _has_nonfinite_result_or_price(record) or _risk_invalid(record):
        return None
    if record.gross_r is None:
        return {
            "status": "closed",
            "exit_reason": record.exit_reason,
            "exit_price": None,
            "r_multiple": None,
            "r_reason": "no_stop",
        }
    return {
        "status": "closed",
        "exit_reason": record.exit_reason,
        "exit_price": _derived_exit_price(record),
        "r_multiple": float(record.gross_r),
        "r_reason": None,
    }


@dataclass(frozen=True)
class OrbAdapterResult:
    """Resultado do adapter: canonico global + nativo + ledgers."""

    canonical_stats: dict
    native_stats: dict
    reconciliation: dict
    integrity_errors: int
    rejected_ledger: tuple[OrbExecutionRecord, ...]
    opportunity_ledger: tuple[OrbExecutionRecord, ...]


class OrbReversalAdapter:
    """Adapter ORB proprio (nao e o ``ResearchAdapter`` M5+ de research)."""

    @staticmethod
    def to_canonical_dict(record: OrbExecutionRecord) -> dict | None:
        return to_canonical_dict(record)

    @staticmethod
    def classify(
        records: Iterable[OrbExecutionRecord],
    ) -> OrbAdapterResult:
        canonical_trades: list[dict] = []
        rejected: list[OrbExecutionRecord] = []
        opportunity: list[OrbExecutionRecord] = []
        attempts = invalid_count = integrity_errors = 0
        classifiable = unrated = open_censored = 0

        for record in records:
            attempts += 1
            status = record.status
            if status == "invalid":
                invalid_count += 1
                rejected.append(record)
                continue
            if status in _NO_FILL_STATUSES:
                opportunity.append(record)
                continue
            if status not in ("filled", "open"):
                integrity_errors += 1
                rejected.append(record)
                continue
            # Posicao preenchida/aberta: NaN/Inf em R/preco presente e
            # falha de integridade antes de qualquer destino.
            if _has_nonfinite_result_or_price(record):
                integrity_errors += 1
                rejected.append(record)
                continue
            # Risco invalido e integridade ANTES da censura end/open:
            # candidato preenchido/aberto sem distancia de risco valida
            # nao pode cair em censura silenciosa. (Sem-fill nao chega
            # aqui: risco None e legitimo nesse ramo.)
            if _risk_invalid(record):
                integrity_errors += 1
                rejected.append(record)
                continue
            if status == "open" or record.exit_reason == "end":
                open_censored += 1
                continue
            # Candidato fechado exige exit_reason classificavel;
            # None/desconhecido e integridade, nunca fechado.
            if record.exit_reason not in _CLOSED_EXIT_REASONS:
                integrity_errors += 1
                rejected.append(record)
                continue
            canonical = to_canonical_dict(record)
            assert canonical is not None  # pre-validado acima
            if record.gross_r is None:
                unrated += 1
            else:
                classifiable += 1
            canonical_trades.append(canonical)

        canonical_stats = classify_trades(canonical_trades, unit="R")
        if (
            canonical_stats["unrated"] > 0
            and canonical_stats["closed_trades"] == 0
        ):
            canonical_stats["pf_state"] = "unrated_only"
            canonical_stats["profit_factor"] = None
            canonical_stats["win_rate"] = None

        filled = classifiable + unrated + open_censored
        attempts_reconciled = attempts == (
            len(rejected) + len(opportunity) + filled
        )
        filled_reconciled = filled == classifiable + unrated + open_censored
        native_stats = {
            "attempts": attempts,
            "rejected": len(rejected),
            "invalid": invalid_count,
            "integrity_rejected": integrity_errors,
            "opportunity_no_fill": len(opportunity),
            "filled": filled,
            "classifiable": classifiable,
            "unrated": unrated,
            "open_censored": open_censored,
        }
        reconciliation = {
            "attempts": attempts,
            "rejected": len(rejected),
            "no_fill": len(opportunity),
            "filled": filled,
            "classifiable": classifiable,
            "unrated": unrated,
            "open_censored": open_censored,
            "attempts_reconciled": attempts_reconciled,
            "filled_reconciled": filled_reconciled,
        }
        return OrbAdapterResult(
            canonical_stats=canonical_stats,
            native_stats=native_stats,
            reconciliation=reconciliation,
            integrity_errors=integrity_errors,
            rejected_ledger=tuple(rejected),
            opportunity_ledger=tuple(opportunity),
        )
