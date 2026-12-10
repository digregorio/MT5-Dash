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


def account_credit(account):
    """Non-withdrawable bonus (MT5 ``credit``).

    A sample without credit information (legacy payloads, test fakes) is
    treated as bonus-free for backward compatibility. A present but
    non-finite value is rejected rather than silently treated as zero,
    otherwise a bonus could leak into the withdrawable base. The live
    MT5 sample always carries ``credit`` (see ``MT5Service``), so this
    default only covers offline/legacy samples.
    """
    if not isinstance(account, dict):
        raise ValueError('account_unavailable')
    raw = account.get('credit', 0.0)
    if raw is None or raw == '':
        return 0.0
    return number(raw, 'credit')


def withdrawable_equity(account):
    """Equity excluding the non-withdrawable bonus: ``equity - credit``.

    MT5 reports ``equity = balance + profit + credit`` and ``credit`` is
    bonus that cannot be withdrawn. All percentage SL/TP bases and the
    Equity Seeker target must therefore be evaluated against this
    withdrawable equity (equivalently ``balance + profit``), never the
    gross MT5 equity.
    """
    if not isinstance(account, dict):
        raise ValueError('account_unavailable')
    equity = number(account.get('equity'), 'equity')
    credit = account_credit(account)
    if credit < 0:
        raise ValueError('credit_must_not_be_negative')
    return equity - credit


def equity_seeker_profit_target(target, balance):
    """Floating profit needed for Equity Seeker to cross its target.

    The target is a *withdrawable* equity target (ex-credit) and
    ``balance`` is already ex-credit, so ``profit = target - balance``.
    Subtracting ``credit`` here as well would double-count the bonus and
    install the server-side TP too early.
    """
    return float(target) - float(balance)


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
    # Recalcular automaticamente TP/SL quando uma nova operação é aberta no
    # mesmo ativo já sob escopo. Ativado por padrão (comportamento histórico).
    # Desligado: o TP instalado no armamento é mantido e posições novas no
    # mesmo ativo não entram no cálculo agregado.
    recalculate_on_new_operation: bool = True
    # True quando o último armamento foi recusado pelo risco pré-trade. O plano
    # (switches e valores) continua salvo como rascunho do operador, mas nada
    # pode armar sozinho: o watch não re-arma e só um save/arm explícito — que
    # refaz o gate — limpa a trava. Persistido para valer também após restart.
    risk_blocked: bool = False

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
        if 'recalculate_on_new_operation' not in values:
            values['recalculate_on_new_operation'] = True
        if 'risk_blocked' not in values:
            values['risk_blocked'] = False
        boolean_fields = {field.name for field in fields(cls) if field.name.endswith('enabled')}
        boolean_fields.update({'has_been_armed', 'operation_started', 'recalculate_on_new_operation', 'risk_blocked'})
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
            # Sign matters financially: the SL threshold is a floating-profit
            # ceiling (must be negative) and the TP threshold a floor (must be
            # positive). A positive SL would trigger while still in profit
            # (profit <= 50) and a negative TP could never be reached.
            if value is not None and name == 'stop_loss' and value >= 0:
                errors.append('Stop Loss: valor deve ser negativo')
            if value is not None and name == 'take_profit' and value <= 0:
                errors.append('Take Profit: valor deve ser positivo')
            if percent is not None and not 0 < percent <= 100:
                errors.append(f'{label}: percentual deve ser > 0 e <= 100')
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
    # The bonus must be a sane, finite amount; it is excluded from every
    # calculation via withdrawable_equity(), but a corrupt/negative value
    # must not silently inflate the withdrawable base.
    if account_credit(account) < 0:
        raise ValueError('credit_must_not_be_negative')
    tickets = account.get('tickets')
    count = account.get('positions_count')
    if not isinstance(tickets, list) or type(count) is not int or count != len(tickets) or len(set(tickets)) != len(tickets) or any(type(t) is not int or t <= 0 for t in tickets):
        raise ValueError('invalid_position_snapshot')
    return f"{account['server']}:{account['login']}"


def thresholds(plan, equity):
    # ``equity`` is the withdrawable base (equity minus credit). Callers with
    # an account sample must pass withdrawable_equity(sample), never the
    # gross MT5 equity, so percentages are never computed over the bonus.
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


def thresholds_for_account(plan, account):
    """Thresholds over the withdrawable equity of an account sample."""
    if not isinstance(account, dict) or account.get('equity') is None:
        return thresholds(plan, None)
    return thresholds(plan, withdrawable_equity(account))


def decide(plan, account, equity_side, zero_side):
    """First trigger wins; zero direction latches until reset/flat, never flips.

    Profit-based rules (value SL/TP, Seek Zero) use the floating ``profit``
    directly and are unaffected by the bonus. Percentage SL/TP and the
    Equity Seeker are evaluated on the withdrawable equity (ex-credit),
    so the bonus can neither enlarge the risk base nor fake a target
    crossing. The Equity Seeker target is therefore an ex-credit target.
    """
    profit = account['profit']
    equity = withdrawable_equity(account)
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
