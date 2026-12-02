"""Explicit scenario costs; instrument units and native fills are never overridden."""
from decimal import Decimal, InvalidOperation

from .contracts import (
    CostProfile, EventTime, InstrumentSpec, ResearchError, ResolvedCostRule,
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
