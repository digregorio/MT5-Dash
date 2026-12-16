"""Proveniencia temporal A+B e relatorio G3 descritivo (plano G1-G3, T10).

``classify_temporal_status`` aplica a matriz congelada (plano, linha 187):
nenhum status alem de ``declared_only`` sem o bundle completo A+B e um
discriminador; ``independently_verified`` exige match no offset 0 >= 95%
sem empate com +-1 e sem superioridade material de +-1; superioridade
material de +-1 (>= 1 p.p. E >= 5 barras, mesmo denominador) confirmada por
discriminador => ``contradicted``. Material isolado, empate, ausencia de
qualquer perna de A/B ou match0 < 95% sem material => ``declared_only``.

``build_g3_report`` monta o relatorio G3 (manifesto/auditoria/replay/
calibracao/contrastes/metricas/sensibilidades/inventario). Sob
``declared_only`` de qualquer ativo exportado, o campo
``temporal_provenance: "declared_only"`` e a nota literal ``DECLARED_ONLY_NOTE``
acompanham toda a saida; com todos os ativos ``independently_verified`` ambos
sao omitidos. Promocao e sempre esvaziada quando nao calibrado, com relogio
``declared_only``/``contradicted`` ou sem custos documentados verificados --
nunca afrouxa criterio (Global Constraints). Fail-closed: campo/nota so sao
omitidos (e a promocao desbloqueada) quando TODOS os status sao exatamente
``independently_verified``; desconhecido, aninhado, ``declared_only``,
``contradicted`` ou ausencia mantem nota e ``promoted=[]``. ``contradicted``
tem nota distinta (``CONTRADICTED_NOTE``). Chaves computadas/protegidas em
``**extra`` sao descartadas e nunca sobrescrevem o relatorio.
"""
from __future__ import annotations

import math
from collections import Counter
from collections.abc import Mapping
from dataclasses import fields, is_dataclass
from types import MappingProxyType
from typing import Literal

from services.orb_research.adapters.orb_reversal import OrbReversalAdapter
from services.orb_research.contracts import TemporalEvidence
from services.orb_research.execution import closed_curve_drawdown_r
from services.research.contracts import ResearchError, fingerprint

__all__ = [
    "CONTRADICTED_NOTE",
    "DECLARED_ONLY_NOTE",
    "classify_temporal_status",
    "temporal_provenance_fields",
    "build_g3_report",
    "inventory_from_records",
    "record_sensitivities",
]

DECLARED_ONLY_NOTE = (
    "Resultados condicionais à declaração UTC+0/abertura M1 do export; "
    "não constituem validação independente do relógio de origem."
)

# MINOR (Task 10): contradicted nao reutiliza a nota declared_only.
CONTRADICTED_NOTE = (
    "Relógio de origem contraditado pela evidência independente "
    "(offset ±1 materialmente superior); não constitui validação "
    "independente do relógio de origem e bloqueia a promoção."
)

# Campos computados de build_g3_report: **extra nunca os sobrescreve.
_PROTECTED_REPORT_KEYS = frozenset({
    "manifest_hash",
    "audit",
    "replay",
    "calibration",
    "contrasts",
    "metrics",
    "sensitivities",
    "attempt_inventory",
    "promoted",
    "temporal_provenance",
    "temporal_provenance_note",
})

TemporalStatus = Literal["declared_only", "independently_verified", "contradicted"]


def temporal_provenance_fields(statuses) -> dict:
    """Campos de proveniencia temporal para qualquer saida G1-G3.

    Regra unica da spec (secao 4): sob ``declared_only`` de qualquer ativo,
    toda saida carrega o campo e a nota literal; ``contradicted`` usa nota
    distinta; somente quando TODOS os status sao exatamente
    ``independently_verified`` campo e nota sao omitidos. Ausencia,
    colecao vazia, valor desconhecido ou formato inesperado => fail-closed
    ``declared_only`` (nunca "verified" por omissao).
    """
    if isinstance(statuses, Mapping):
        values = [str(value) for value in statuses.values()]
    elif isinstance(statuses, (list, tuple, set, frozenset)):
        values = [str(value) for value in statuses]
    elif isinstance(statuses, str):
        values = [statuses]
    else:
        values = []
    if "contradicted" in values:
        return {
            "temporal_provenance": "contradicted",
            "temporal_provenance_note": CONTRADICTED_NOTE,
        }
    if values and all(value == "independently_verified" for value in values):
        return {}
    return {
        "temporal_provenance": "declared_only",
        "temporal_provenance_note": DECLARED_ONLY_NOTE,
    }

_DISCRIMINANTS = ("identifiable_event", "content_alignment")
_EPS_RATE = 1e-12
_EPS_BARS = 1e-9
_CLOSED_EXIT_REASONS = frozenset({"tp", "sl", "gap_sl", "gap_tp", "session_close"})


# ---------------------------------------------------------------------------
# classify_temporal_status
# ---------------------------------------------------------------------------


def _get(ev, name, default=None):
    if isinstance(ev, Mapping):
        return ev.get(name, default)
    return getattr(ev, name, default)


def _non_empty_str(value) -> bool:
    return isinstance(value, str) and bool(value)


def _is_int(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _valid_rate(value) -> bool:
    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and math.isfinite(float(value))
        and 0.0 <= float(value) <= 1.0
    )


def _has_a(ev) -> bool:
    return (
        _non_empty_str(_get(ev, "doc_hash"))
        and _non_empty_str(_get(ev, "doc_version"))
        and _get(ev, "declares_utc0_no_dst") is True
        and _get(ev, "time_is_m1_open") is True
    )


def _has_b(ev, rates) -> bool:
    denominator = _get(ev, "denominator_bars")
    years = _get(ev, "years_used") or ()
    min_dst = _get(ev, "min_dst_transitions_per_year")
    anchored = _get(ev, "anchored_assets") or ()
    return (
        _non_empty_str(_get(ev, "independent_source_id"))
        and _get(ev, "source_equivalence_predeclared") is True
        and _is_int(denominator)
        and denominator > 0
        and len(tuple(years)) > 0
        and _is_int(min_dst)
        and min_dst >= 2
        and any(_non_empty_str(a) for a in anchored)
        and all(_valid_rate(r) for r in rates)
    )


def classify_temporal_status(ev: TemporalEvidence) -> TemporalStatus:
    """Classifica a proveniencia temporal de um export (matriz do plano, T10)."""
    if ev is None:
        raise ResearchError("invalid_temporal_evidence", "evidence must not be None")
    rate_0 = _get(ev, "match_rate_offset_0")
    rate_m1 = _get(ev, "match_rate_offset_minus1")
    rate_p1 = _get(ev, "match_rate_offset_plus1")
    rates = (rate_m1, rate_0, rate_p1)
    # Sem o bundle completo A+B nao ha veredito alem do declarado.
    if not (_has_a(ev) and _has_b(ev, rates)):
        return "declared_only"
    if _get(ev, "discriminant") not in _DISCRIMINANTS:
        return "declared_only"

    denominator = float(_get(ev, "denominator_bars"))
    r0 = float(rate_0)
    for rate in (rate_m1, rate_p1):
        diff = float(rate) - r0
        bars = diff * denominator
        if diff >= 0.01 - _EPS_RATE and bars >= 5.0 - _EPS_BARS:
            return "contradicted"
    # Empate exato do offset 0 com um +-1: discriminador nao separa o offset.
    if abs(float(rate_m1) - r0) <= _EPS_RATE or abs(float(rate_p1) - r0) <= _EPS_RATE:
        return "declared_only"
    if r0 + _EPS_RATE >= 0.95:
        return "independently_verified"
    return "declared_only"


# ---------------------------------------------------------------------------
# Serializacao auxiliar
# ---------------------------------------------------------------------------


def _plain(value):
    """Converte mappings/dataclasses/tuplas/sets em estruturas JSON puras."""
    if value is None or isinstance(value, (str, int, float, bool)):
        if isinstance(value, float) and not math.isfinite(value):
            return str(value)
        return value
    if isinstance(value, Mapping):
        return {str(k): _plain(v) for k, v in value.items()}
    if is_dataclass(value) and not isinstance(value, type):
        return {f.name: _plain(getattr(value, f.name)) for f in fields(value)}
    if isinstance(value, (list, tuple, set, frozenset)):
        return [_plain(v) for v in value]
    if isinstance(value, MappingProxyType):
        return {str(k): _plain(v) for k, v in value.items()}
    return str(value)


def _statuses_from(temporal_statuses, temporal_provenance, manifest):
    statuses: list[str] = []
    if isinstance(temporal_statuses, Mapping):
        statuses.extend(str(v) for v in temporal_statuses.values())
    elif isinstance(temporal_statuses, (list, tuple, set, frozenset)):
        statuses.extend(str(v) for v in temporal_statuses)
    elif isinstance(temporal_statuses, str):
        statuses.append(temporal_statuses)
    if isinstance(temporal_provenance, str):
        statuses.append(temporal_provenance)
    elif isinstance(temporal_provenance, Mapping):
        statuses.extend(str(v) for v in temporal_provenance.values())
    if isinstance(manifest, Mapping):
        clock = manifest.get("source_clock_status")
        if isinstance(clock, Mapping):
            statuses.extend(str(v) for v in clock.values())
        elif isinstance(clock, str):
            statuses.append(clock)
    return statuses


def _calibration_plain(calibration, calibration_status):
    source = calibration if calibration is not None else calibration_status
    if source is None:
        return {
            "status": "uncalibrated_bootstrap",
            "reasons": ["calibration report missing; G3 is descriptive only"],
        }
    if isinstance(source, str):
        return {
            "status": source,
            "reasons": [] if source == "calibrated" else ["uncalibrated_bootstrap"],
        }
    # CalibrationReport / CalibrationStatus (dataclasses de T8).
    status_obj = getattr(source, "status", None)
    if status_obj is not None and not isinstance(status_obj, (str, Mapping)):
        plain = _plain(source)
        if isinstance(plain, dict) and isinstance(plain.get("status"), dict):
            nested = plain["status"]
            plain["status"] = nested.get("status")
            plain.setdefault("reasons", nested.get("reasons", []))
        return plain
    plain = _plain(source)
    if isinstance(plain, dict):
        if isinstance(plain.get("status"), Mapping):
            nested = plain["status"]
            plain["status"] = nested.get("status")
            plain.setdefault("reasons", nested.get("reasons", []))
        if "status" not in plain and isinstance(calibration_status, str):
            plain["status"] = calibration_status
        plain.setdefault("status", "uncalibrated_bootstrap")
        plain.setdefault("reasons", [] if plain["status"] == "calibrated" else [])
    return plain


def _contrast_plain(contrast, *, calibrated):
    plain = _plain(contrast)
    if not isinstance(plain, dict):
        plain = {"value": plain}
    if not calibrated:
        plain["p_calc"] = None
        plain["ci95"] = None
        plain["gate_p"] = 1.0
        plain["status"] = "uncalibrated_bootstrap"
    return plain


# ---------------------------------------------------------------------------
# Metricas por ativo x range x variante x janela x direcao (de records T5)
# ---------------------------------------------------------------------------


def _range_variant(contract_id: str):
    contract = str(contract_id or "")
    range_id = contract.rsplit("-", 1)[-1] if "-" in contract else contract
    variant = contract.split("-", 1)[0] if "-" in contract else contract
    return range_id, variant


def _is_closed(record) -> bool:
    return (
        getattr(record, "status", None) == "filled"
        and getattr(record, "exit_reason", None) in _CLOSED_EXIT_REASONS
        and getattr(record, "gross_r", None) is not None
        and isinstance(getattr(record, "gross_r"), (int, float))
        and math.isfinite(float(record.gross_r))
    )


def _window_of(record) -> str:
    day = getattr(record, "ny_date", None)
    return str(day)[:4] if day else "unknown"


def _metrics_from_records(records):
    groups: dict[tuple, list] = {}
    for record in records or ():
        contract = str(getattr(record, "contract_id", "") or "")
        range_id, _variant = _range_variant(contract)
        key = (
            str(getattr(record, "asset_id", None) or ""),
            range_id,
            contract,
            _window_of(record),
            str(getattr(record, "direction", None) or "none"),
        )
        groups.setdefault(key, []).append(record)

    metrics = []
    for key in sorted(groups):
        asset, range_id, contract, window, direction = key
        group = groups[key]
        closed = [r for r in group if _is_closed(r)]
        gross = [float(r.gross_r) for r in closed]
        canonical = OrbReversalAdapter.classify(group).canonical_stats
        ordered = sorted(
            closed,
            key=lambda r: (str(getattr(r, "ny_date", "") or ""),
                           getattr(r, "entry_time_utc", None) or 0),
        )
        streak = longest = 0
        for record in ordered:
            if float(record.gross_r) < 0:
                streak += 1
                longest = max(longest, streak)
            else:
                streak = 0
        mae = [float(r.mae_r) for r in group if getattr(r, "mae_r", None) is not None]
        mfe = [float(r.mfe_r) for r in group if getattr(r, "mfe_r", None) is not None]
        realized = peak = dd_mtm = 0.0
        for record in ordered:
            for point in record.mtm_points:
                equity = realized + float(point)
                peak = max(peak, equity)
                dd_mtm = max(dd_mtm, peak - equity)
            realized += float(record.gross_r)
            peak = max(peak, realized)
            dd_mtm = max(dd_mtm, peak - realized)
        metrics.append(
            {
                "asset": asset,
                "range": range_id,
                "variant": _range_variant(contract)[1],
                "contract_id": contract,
                "window": window,
                "direction": direction,
                "attempts": len(group),
                "closed": len(closed),
                "wins": sum(1 for v in gross if v > 0),
                "losses": sum(1 for v in gross if v < 0),
                "breakevens": sum(1 for v in gross if v == 0),
                "profit_factor": canonical.get("profit_factor"),
                "win_rate": canonical.get("win_rate"),
                "pf_state": canonical.get("pf_state"),
                "e_r_gross": math.fsum(gross) / len(group),
                "fill_rate": len(closed) / len(group),
                "dd_mtm_r": dd_mtm,
                "dd_closed_trades_r": closed_curve_drawdown_r(ordered),
                "mae_r": min(mae) if mae else None,
                "mfe_r": max(mfe) if mfe else None,
                "gross_r_min": min(gross) if gross else None,
                "gross_r_max": max(gross) if gross else None,
                "longest_loss_streak": longest,
            }
        )
    return metrics


def _finite_number(value) -> bool:
    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and math.isfinite(float(value))
    )


def _range_to_risk_ratio(record) -> float:
    range_width = getattr(record, "range_width", None)
    risk = getattr(record, "initial_risk_distance", None)
    if (
        not _finite_number(range_width)
        or not _finite_number(risk)
        or float(range_width) < 0
        or float(risk) <= 0
    ):
        raise ResearchError(
            "integrity_failure",
            "percent_range sensitivity requires finite range_width >= 0 and "
            "initial_risk_distance > 0",
        )
    return float(range_width) / float(risk)


def _tp_first_gross(record) -> float:
    gross = float(record.gross_r)
    if not getattr(record, "flags", {}).get("same_bar_sl_tp"):
        return gross
    entry = getattr(record, "entry_price", None)
    target = getattr(record, "target", None)
    risk = getattr(record, "initial_risk_distance", None)
    if (
        not _finite_number(entry)
        or not _finite_number(target)
        or not _finite_number(risk)
        or float(risk) <= 0
    ):
        raise ResearchError(
            "integrity_failure",
            "same_bar_sl_tp tp_first sensitivity requires finite entry_price/target "
            "and initial_risk_distance > 0",
        )
    return abs(float(target) - float(entry)) / float(risk)


def _mean(values, denominator: int):
    return math.fsum(values) / denominator if denominator else None


def record_sensitivities(
    records,
    *,
    r_grades=(0, 0.05, 0.10, 0.20),
    percent_range_grades=(0, 0.0005, 0.001, 0.0025, 0.005),
) -> dict:
    """Sensibilidades hipoteticas por ativo x range x variante x janela.

    Nao representam custos documentados e nao alimentam contrastes ou gates.
    A media por tentativa soma somente trades fechados e usa todas as
    tentativas no denominador.
    """
    def grades(values, name):
        out = []
        for value in values:
            if not _finite_number(value) or float(value) < 0:
                raise ResearchError(
                    "integrity_failure", f"{name} must contain finite values >= 0"
                )
            out.append(float(value))
        return tuple(out)

    debits_r = grades(r_grades, "r_grades")
    range_fractions = grades(percent_range_grades, "percent_range_grades")
    groups: dict[tuple, list] = {}
    for record in records or ():
        contract = str(getattr(record, "contract_id", "") or "")
        range_id, variant = _range_variant(contract)
        key = (
            str(getattr(record, "asset_id", None) or ""),
            range_id,
            variant,
            _window_of(record),
        )
        groups.setdefault(key, []).append(record)

    out = {
        "tp_first": [],
        "hypothetical_r": [],
        "hypothetical_percent_range": [],
        "equilibrium_cost": [],
    }
    for key in sorted(groups):
        asset, range_id, variant, window = key
        group = groups[key]
        closed = [record for record in group if _is_closed(record)]
        n_attempts = len(group)
        n_closed = len(closed)
        identity = {
            "asset": asset,
            "range": range_id,
            "variant": variant,
            "window": window,
            "n_attempts": n_attempts,
            "n_closed": n_closed,
        }
        sl_gross = [float(record.gross_r) for record in closed]
        tp_gross = [_tp_first_gross(record) for record in closed]
        ratios = [_range_to_risk_ratio(record) for record in closed]
        out["tp_first"].append(
            {
                **identity,
                "n_same_bar_sl_tp": sum(
                    bool(getattr(record, "flags", {}).get("same_bar_sl_tp"))
                    for record in closed
                ),
                "sl_first_mean_gross_r_per_closed": _mean(sl_gross, n_closed),
                "tp_first_mean_gross_r_per_closed": _mean(tp_gross, n_closed),
                "sl_first_mean_gross_r_per_attempt": _mean(sl_gross, n_attempts),
                "tp_first_mean_gross_r_per_attempt": _mean(tp_gross, n_attempts),
            }
        )
        for debit in debits_r:
            net = [gross - debit for gross in sl_gross]
            out["hypothetical_r"].append(
                {
                    **identity,
                    "debit_r": debit,
                    "mean_net_r_per_closed": _mean(net, n_closed),
                    "mean_net_r_per_attempt": _mean(net, n_attempts),
                }
            )
        for fraction in range_fractions:
            net = [
                gross - fraction * ratio
                for gross, ratio in zip(sl_gross, ratios, strict=True)
            ]
            out["hypothetical_percent_range"].append(
                {
                    **identity,
                    "fraction": fraction,
                    "mean_net_r_per_closed": _mean(net, n_closed),
                    "mean_net_r_per_attempt": _mean(net, n_attempts),
                }
            )
        ratio_total = math.fsum(ratios)
        out["equilibrium_cost"].append(
            {
                **identity,
                "mean_gross_r_per_closed": _mean(sl_gross, n_closed),
                "mean_gross_r_per_attempt": _mean(sl_gross, n_attempts),
                "fraction_of_range_per_closed": (
                    math.fsum(sl_gross) / ratio_total if ratio_total else None
                ),
            }
        )
    return out


def _trim_from_records(records):
    """Trim descritivo ceil(1% x n) por ativo x range x variante x janela."""
    groups: dict[tuple, list] = {}
    for record in records or ():
        if not _is_closed(record):
            continue
        contract = str(getattr(record, "contract_id", "") or "")
        range_id, _variant = _range_variant(contract)
        key = (
            str(getattr(record, "asset_id", None) or ""),
            range_id,
            contract,
            _window_of(record),
        )
        groups.setdefault(key, []).append(
            (float(record.gross_r), str(getattr(record, "ny_date", "") or ""))
        )
    out = []
    for key in sorted(groups):
        asset, range_id, contract, window = key
        values = groups[key]
        n = len(values)
        trim = -(-n // 100) if n else 0  # ceil(1% * n)
        # Maior |gross| primeiro; em empate, a sessao ISO mais antiga sai antes.
        kept = sorted(values, key=lambda item: (-abs(item[0]), item[1]))[trim:]
        out.append(
            {
                "asset": asset,
                "range": range_id,
                "variant": _range_variant(contract)[1],
                "contract_id": contract,
                "window": window,
                "n": n,
                "trim_largest_abs": trim,
                "trimmed_mean_gross_r": (
                    math.fsum(v for v, _d in kept) / len(kept) if kept else None
                ),
            }
        )
    return out


def inventory_from_records(records):
    """Inventario completo de tentativas, inclusive fora da coorte primaria."""
    records = list(records or ())
    return {
        "attempts": len(records),
        "by_status": dict(sorted(Counter(
            str(getattr(r, "status", None)) for r in records
        ).items())),
        "by_contract": dict(sorted(Counter(
            str(getattr(r, "contract_id", None)) for r in records
        ).items())),
    }


# ---------------------------------------------------------------------------
# build_g3_report
# ---------------------------------------------------------------------------


def build_g3_report(
    *,
    manifest=None,
    manifest_hash=None,
    audit=None,
    audits=None,
    replay=None,
    replay_status=None,
    calibration=None,
    calibration_status=None,
    contrasts=None,
    records=None,
    metrics=None,
    sensitivities=None,
    attempt_inventory=None,
    temporal_statuses=None,
    temporal_provenance=None,
    promoted=None,
    costs_verified=False,
    net_status=None,
    **extra,
) -> dict:
    """Monta o relatorio G3 (JSON puro); ver docstring do modulo para as regras."""
    statuses = _statuses_from(temporal_statuses, temporal_provenance, manifest)
    has_status_info = bool(statuses)
    any_contradicted = any(s == "contradicted" for s in statuses)
    all_verified = has_status_info and all(
        s == "independently_verified" for s in statuses
    )
    # Fail-closed: a nota so e omitida (e a promocao desbloqueada) quando
    # TODOS os status sao exatamente "independently_verified". Qualquer
    # outro caso -- desconhecido ("bogus_status"), aninhado
    # ({"status": ...}, que _statuses_from stringifica e nunca casa com a
    # string exata), "declared_only", "contradicted" ou ausencia de
    # evidencia -- mantem nota presente e promoted=[].

    cal_plain = _calibration_plain(calibration, calibration_status)
    calibrated = isinstance(cal_plain, dict) and cal_plain.get("status") == "calibrated"

    replay_plain = _plain(replay) if replay is not None else {}
    if not isinstance(replay_plain, dict):
        replay_plain = {"value": replay_plain}
    if replay_status is not None:
        replay_plain.setdefault("status", str(replay_status))
    elif "status" not in replay_plain and replay_plain:
        replay_plain.setdefault("status", None)

    audit_plain = None
    if audits is not None:
        audit_plain = _plain(list(audits) if not isinstance(audits, Mapping) else audits)
    elif audit is not None:
        audit_plain = _plain(audit)

    contrast_list = [
        _contrast_plain(c, calibrated=calibrated) for c in (contrasts or ())
    ]

    if metrics is not None:
        metrics_plain = _plain(list(metrics) if not isinstance(metrics, Mapping) else metrics)
    elif records is not None:
        metrics_plain = _metrics_from_records(records)
    else:
        metrics_plain = []

    sens_plain = _plain(sensitivities) if sensitivities is not None else {}
    if not isinstance(sens_plain, dict):
        sens_plain = {"value": sens_plain}
    if records is not None and "trim_1pct" not in sens_plain:
        sens_plain["trim_1pct"] = _trim_from_records(records)

    if attempt_inventory is not None:
        inventory_plain = _plain(attempt_inventory)
    elif records is not None:
        inventory_plain = inventory_from_records(records)
    else:
        inventory_plain = {}

    resolved_hash = manifest_hash
    if resolved_hash is None and isinstance(manifest, Mapping):
        resolved_hash = fingerprint(_plain(manifest))
    elif resolved_hash is None and manifest is not None:
        resolved_hash = str(manifest)

    costs_ok = bool(costs_verified) and net_status not in ("null", "unverified", None) \
        if net_status is not None else bool(costs_verified)
    # net_status so bloqueia quando explicitamente nulo/nao verificado; sem
    # informacao, quem manda e ``costs_verified`` (default False = fail-closed).
    if net_status is not None:
        costs_ok = bool(costs_verified) and net_status not in ("null", "unverified")
    promoted_plain = []
    if calibrated and all_verified and costs_ok:
        promoted_plain = _plain(list(promoted or ()))

    report: dict = {}
    if resolved_hash is not None:
        report["manifest_hash"] = resolved_hash
    report["audit"] = audit_plain
    report["replay"] = replay_plain
    report["calibration"] = cal_plain
    report["contrasts"] = contrast_list
    report["metrics"] = metrics_plain
    report["sensitivities"] = sens_plain
    report["attempt_inventory"] = inventory_plain
    report["promoted"] = promoted_plain
    if any_contradicted:
        # Nota distinta para contradicted (MINOR barato); promoted ja vazio.
        report["temporal_provenance"] = "contradicted"
        report["temporal_provenance_note"] = CONTRADICTED_NOTE
    elif not all_verified:
        report["temporal_provenance"] = "declared_only"
        report["temporal_provenance_note"] = DECLARED_ONLY_NOTE
    # else all_verified: omite campo e nota (plano, linha 188).
    for key, value in extra.items():
        if key in _PROTECTED_REPORT_KEYS:
            continue
        report[key] = _plain(value)
    return report
