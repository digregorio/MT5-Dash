"""Pure protection rules. No MT5, persistence, threads or implicit defaults."""
from dataclasses import asdict, dataclass, fields
from decimal import Decimal, InvalidOperation
import math
import time


def number(value, name, optional=False):
    if optional and (value is None or value == ''):
        return None
    if isinstance(value, bool):
        raise ValueError(f'{name}: boolean is not a number')
    try:
        result = float(value)
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValueError(f'{name}: expected a finite number') from exc
    if not math.isfinite(result):
        raise ValueError(f'{name}: expected a finite number')
    return result


@dataclass(frozen=True)
class AutomationPlan:
    enabled: bool = False
    stop_loss_enabled: bool = False
    stop_loss_value: float | None = None
    stop_loss_percentage: float | None = None
    take_profit_enabled: bool = False
    take_profit_value: float | None = None
    take_profit_percentage: float | None = None
    seek_zero_enabled: bool = False
    seek_zero_trigger_negative_enabled: bool = False
    seek_zero_trigger_negative_value: float | None = None
    seek_zero_trigger_positive_enabled: bool = False
    seek_zero_trigger_positive_value: float | None = None
    equity_seeker_enabled: bool = False
    equity_seeker_target: float | None = None
    has_been_armed: bool = False
    armed_at: float | None = None
    # True once the plan has actually seen an open position. It is persisted so
    # a worker restart can tell "pre-configured while flat" (keep) apart from
    # "left armed by a finished operation" (clear).
    operation_started: bool = False

    @classmethod
    def parse(cls, payload):
        if not isinstance(payload, dict):
            raise ValueError('Plano deve ser um objeto')
        aliases = {'stop_loss': 'stop_loss_value', 'take_profit': 'take_profit_value',
                   'equity_target': 'equity_seeker_target', 'zero_recovery': 'seek_zero_trigger_negative_value',
                   'zero_protection': 'seek_zero_trigger_positive_value'}
        values = dict(payload)
        for alias, target in aliases.items():
            if alias in values and target not in values:
                values[target] = values[alias]
        # Only infer enablement for compact legacy payloads, never for an
        # explicitly disabled rule with a remembered value.
        mapping = {'stop_loss_enabled': 'stop_loss', 'take_profit_enabled': 'take_profit',
                   'equity_seeker_enabled': 'equity_target',
                   'seek_zero_trigger_negative_enabled': 'zero_recovery',
                   'seek_zero_trigger_positive_enabled': 'zero_protection'}
        for flag, alias in mapping.items():
            if flag not in values and alias in values:
                values[flag] = values[alias] not in (None, '')
        if 'seek_zero_enabled' not in values:
            values['seek_zero_enabled'] = any(values.get(k) not in (None, '') for k in ('zero_recovery', 'zero_protection'))
        # The plan-level enable switch is DERIVED, not operator input (the UI
        # toggle was removed): a plan with any configured rule is enabled, an
        # empty plan is disabled. Saving IS the activation gesture.
        rules = ('stop_loss_enabled', 'take_profit_enabled', 'seek_zero_enabled', 'equity_seeker_enabled')
        values['enabled'] = any(bool(values.get(rule)) for rule in rules)
        # has_been_armed and armed_at default to False/None if not provided
        if 'has_been_armed' not in values:
            values['has_been_armed'] = False
        if 'armed_at' not in values:
            values['armed_at'] = None
        if 'operation_started' not in values:
            values['operation_started'] = False
        boolean_fields = {field.name for field in fields(cls) if field.name.endswith('enabled')}
        boolean_fields.update({'has_been_armed', 'operation_started'})
        parsed = {}
        for field in fields(cls):
            if field.name in boolean_fields:
                value = values.get(field.name, False)
                # Legacy files could store lifecycle markers as 0/1 because
                # they used to be parsed as numbers. Rule flags remain strict.
                if field.name in ('has_been_armed', 'operation_started') and type(value) is int and value in (0, 1):
                    value = bool(value)
                if type(value) is not bool:
                    raise ValueError(f'{field.name}: expected boolean')
                parsed[field.name] = value
            else:
                parsed[field.name] = number(values.get(field.name), field.name, optional=True)
        return cls(**parsed)

    def rules(self):
        return [name for name in ('stop_loss', 'take_profit', 'seek_zero', 'equity_seeker') if getattr(self, name + '_enabled')]

    def errors(self):
        errors = []
        for name, label in [('stop_loss', 'Stop Loss'), ('take_profit', 'Take Profit')]:
            if not getattr(self, name + '_enabled'):
                continue
            value, percent = getattr(self, name + '_value'), getattr(self, name + '_percentage')
            if (value is None) == (percent is None):
                errors.append(f'{label}: configure valor ou percentual, não ambos')
            if value == 0 or percent is not None and not 0 < percent <= 100:
                errors.append(f'{label}: valor não pode ser zero; percentual deve ser > 0 e <= 100')
        if self.stop_loss_enabled and self.take_profit_enabled and self.stop_loss_value is not None and self.take_profit_value is not None and self.stop_loss_value >= self.take_profit_value:
            errors.append('Stop Loss deve ser inferior ao Take Profit')
        if self.seek_zero_enabled:
            if not (self.seek_zero_trigger_negative_enabled or self.seek_zero_trigger_positive_enabled):
                errors.append('Seek Zero: configure pelo menos um gatilho')
            if self.seek_zero_trigger_negative_enabled and (self.seek_zero_trigger_negative_value is None or self.seek_zero_trigger_negative_value >= 0):
                errors.append('Seek Zero: gatilho negativo deve ser menor que zero')
            if self.seek_zero_trigger_positive_enabled and (self.seek_zero_trigger_positive_value is None or self.seek_zero_trigger_positive_value <= 0):
                errors.append('Seek Zero: gatilho positivo deve ser maior que zero')
        if self.equity_seeker_enabled and (self.equity_seeker_target is None or self.equity_seeker_target <= 0):
            errors.append('Equity Seeker: meta deve ser positiva')
        if self.take_profit_enabled and self.equity_seeker_enabled:
            errors.append('Take Profit e Equity Seeker são alvos alternativos para o mesmo TP: habilite apenas um')
        if self.enabled and not self.rules():
            errors.append('Plano habilitado precisa de ao menos uma regra')
        return errors


def validate_sample(account, now=None):
    if not isinstance(account, dict):
        raise ValueError('account_unavailable')
    now = time.time() if now is None else now
    observed = number(account.get('observed_at'), 'observed_at')
    if not 0 <= now - observed <= 3:
        raise ValueError('stale_account_sample')
    if type(account.get('login')) is not int or account['login'] <= 0 or not account.get('server'):
        raise ValueError('account_identity_missing')
    number(account.get('profit'), 'profit')
    if number(account.get('equity'), 'equity') <= 0:
        raise ValueError('equity_must_be_positive')
    tickets = account.get('tickets')
    count = account.get('positions_count')
    if not isinstance(tickets, list) or type(count) is not int or count != len(tickets) or len(set(tickets)) != len(tickets) or any(type(t) is not int or t <= 0 for t in tickets):
        raise ValueError('invalid_position_snapshot')
    return f"{account['server']}:{account['login']}"


def thresholds(plan, equity):
    # Decimal avoids binary rounding moving an exact monetary boundary.
    result = {}
    for name, sign in [('stop_loss', -1), ('take_profit', 1)]:
        percent = getattr(plan, name + '_percentage')
        value = getattr(plan, name + '_value')
        if percent is not None and equity is not None:
            value = float(Decimal(str(equity)) * Decimal(str(percent)) / 100 * sign)
        result[name] = value
    result['equity_seeker'] = plan.equity_seeker_target
    return result


def decide(plan, account, equity_side, zero_side):
    """First trigger wins; zero direction latches until reset/flat, never flips."""
    profit, equity = account['profit'], account['equity']
    limits = thresholds(plan, equity)
    if plan.stop_loss_enabled and profit <= limits['stop_loss']:
        return 'stop_loss', equity_side, zero_side
    if plan.take_profit_enabled and profit >= limits['take_profit']:
        return 'take_profit', equity_side, zero_side
    if plan.equity_seeker_enabled:
        target = plan.equity_seeker_target
        if equity_side == 'up' and equity >= target or equity_side == 'down' and equity <= target:
            return 'equity_seeker', equity_side, zero_side
        if equity_side is None:
            equity_side = 'up' if equity < target else 'down' if equity > target else None
    if plan.seek_zero_enabled:
        # Evaluate recovery before acquiring a new direction, so a gap across
        # zero cannot silently switch the trigger to the opposite side.
        if zero_side == 'negative' and profit >= 0 or zero_side == 'positive' and profit <= 0:
            return 'seek_zero', equity_side, zero_side
        if zero_side is None:
            if plan.seek_zero_trigger_negative_enabled and profit <= plan.seek_zero_trigger_negative_value:
                zero_side = 'negative'
            elif plan.seek_zero_trigger_positive_enabled and profit >= plan.seek_zero_trigger_positive_value:
                zero_side = 'positive'
    return None, equity_side, zero_side
