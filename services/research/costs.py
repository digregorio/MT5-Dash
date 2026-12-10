"""Explicit scenario costs; instrument units and native fills are never overridden."""
from dataclasses import replace
from decimal import Decimal, InvalidOperation
import math

from .contracts import (
    CostMode, CostedTrade, CostProfile, EventTime, InstrumentSpec, ResearchError, ResolvedCostRule,
    TradeRecord, fingerprint,
)

_RATES = ('spread_roundtrip_points','slippage_side_points',
          'commission_roundtrip_points','financing_points_per_day')


def _decimal(value, *, positive=False, code='invalid_cost_config'):
    try:
        if type(value) not in (int,float):
            raise ValueError('numeric value required')
        d = Decimal(str(value))
        if not d.is_finite() or d < 0 or (positive and not d):
            raise ValueError('finite nonnegative value required')
        return d
    except (ValueError,InvalidOperation) as exc:
        raise ResearchError(code,str(exc)) from exc


def _event(trade, name):
    event = getattr(trade,name+'_event')
    scalar = getattr(trade,name+'_time_utc')
    if event is None and type(scalar) is int:
        return EventTime(scalar,scalar)
    if event and scalar is not None and (event.lower_utc != scalar or event.upper_utc != scalar):
        raise ResearchError('inconsistent_event_time')
    return event


def _validate_profile(profile):
    grouped, identifiers = {}, set()
    for rule in profile.rules:
        if not rule.rule_id or rule.rule_id in identifiers or not rule.provenance:
            raise ResearchError('invalid_cost_config','unique rule IDs and provenance required')
        identifiers.add(rule.rule_id)
        _decimal(rule.point_size,positive=True)
        for name in _RATES:
            _decimal(getattr(rule,name))
        grouped.setdefault((rule.series,rule.scenario),[]).append(rule)
    for group in grouped.values():
        ordered = sorted(group,key=lambda r:r.effective_range.start)
        if any(a.effective_range.end>b.effective_range.start for a,b in zip(ordered,ordered[1:])):
            raise ResearchError('overlapping_cost_rules')


def resolve_cost_rule(trade: TradeRecord, profile: CostProfile, instrument: InstrumentSpec,
                      *, scenario: str) -> ResolvedCostRule:
    """Lock all rates at entry; inclusive events must fit a half-open regime."""
    _validate_profile(profile)
    entry, exit_ = _event(trade,'entry'), _event(trade,'exit')
    if entry is None:
        raise ResearchError('unknown_entry_time')
    candidates = [r for r in profile.rules if r.series == trade.series and r.scenario == scenario]
    matches = [r for r in candidates
               if r.effective_range.start <= entry.lower_utc and entry.upper_utc < r.effective_range.end]
    if not matches:
        touched = [r for r in candidates
                   if r.effective_range.start <= entry.upper_utc and r.effective_range.end > entry.lower_utc]
        raise ResearchError('ambiguous_cost_regime' if touched else 'missing_cost_rule')
    rule = matches[0]
    if instrument.price_basis == 'unknown' or rule.price_basis == 'unknown':
        raise ResearchError('unknown_price_basis')
    if rule.price_basis not in ('bid','last') or rule.price_basis != instrument.price_basis:
        raise ResearchError('instrument_cost_mismatch')
    if _decimal(instrument.point_size,positive=True,code='instrument_cost_mismatch') != _decimal(rule.point_size,positive=True):
        raise ResearchError('instrument_cost_mismatch')
    if rule.price_basis == 'last' and not profile.evidence.get('last_spread_convention'):
        raise ResearchError('unknown_spread_convention')
    if exit_ is None:
        raise ResearchError('unknown_trade_lifetime')
    if exit_.upper_utc < entry.lower_utc:
        raise ResearchError('invalid_trade_duration')
    if not (instrument.effective_range.start <= entry.lower_utc
            and exit_.upper_utc < instrument.effective_range.end):
        raise ResearchError('instrument_regime_crossing')
    return ResolvedCostRule(rule.rule_id,scenario,'entry_locked',fingerprint(instrument),
        {**{name:getattr(rule,name) for name in _RATES},'point_size':instrument.point_size,
         'price_basis':instrument.price_basis,'provenance':rule.provenance,
         'effective_range':rule.effective_range})


def apply_costs(trade: TradeRecord, profile: CostProfile | None, instrument: InstrumentSpec,
                *, mode: CostMode, scenario: str) -> CostedTrade:
    """Apply one explicit post-fill sensitivity scenario, never a live cost proxy."""
    unknown = lambda reason: CostedTrade(trade,scenario,None,None,reason,None)
    if mode == 'gross_only':
        if scenario != 'gross_only':
            raise ResearchError('invalid_cost_mode','gross_only requires its explicit scenario')
        return unknown('gross_only')
    if mode != 'net_scenarios' or scenario == 'gross_only' or not scenario:
        raise ResearchError('invalid_cost_mode')
    # Configuration errors remain blocking even for jobs with open/no trades.
    if profile is not None:
        _validate_profile(profile)
    if trade.status != 'closed':
        return unknown('trade_not_closed')
    if (type(trade.entry) not in (float,int) or type(trade.initial_stop) not in (float,int)
            or not all(math.isfinite(v) for v in (trade.entry,trade.initial_stop))
            or trade.entry == trade.initial_stop):
        return unknown('invalid_initial_risk')
    if type(trade.gross_r) not in (float,int) or not math.isfinite(trade.gross_r):
        return unknown('unknown_gross_r')
    if profile is None:
        return unknown('missing_cost_profile')
    try:
        resolved = resolve_cost_rule(trade,profile,instrument,scenario=scenario)
        entry, exit_ = _event(trade,'entry'), _event(trade,'exit')
    except ResearchError as exc:
        if exc.code in ('overlapping_cost_rules','invalid_cost_config'):
            raise
        return unknown(exc.code)
    days = Decimal(exit_.upper_utc-entry.lower_utc)/Decimal(86400)
    rates = resolved.rates
    risk = abs(Decimal(str(trade.entry))-Decimal(str(trade.initial_stop)))
    points = (Decimal(str(rates['spread_roundtrip_points']))
              + 2*Decimal(str(rates['slippage_side_points']))
              + Decimal(str(rates['commission_roundtrip_points']))
              + Decimal(str(rates['financing_points_per_day']))*days)
    cost = Decimal(str(instrument.point_size))*points/risk
    net = Decimal(str(trade.gross_r))-cost
    if not all(math.isfinite(float(v)) for v in (cost,net)):
        return unknown('unrepresentable_cost')
    resolved = replace(resolved,rates={**rates,'duration_days':float(days),
        'duration_policy':('exact_elapsed_utc' if entry.lower_utc == entry.upper_utc
            and exit_.lower_utc == exit_.upper_utc else 'duration_interval_upper_bound'),
        'financing_convention':'elapsed-day proxy; no rollover, triple swap or credit'})
    return CostedTrade(trade,scenario,float(cost),float(net),None,resolved)
