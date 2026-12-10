"""Explicit same-input bridge to native ICT replay, never the operational CLI.

Uses the extracted pure replay, without config/store/AI definitions or effects.
"""
from collections import Counter
from collections.abc import Mapping
from copy import deepcopy
from dataclasses import replace
from datetime import datetime
import math
from pathlib import Path

from services.ict import replay, engine, ideas

from ..clock import ICTClockPolicy
from ..contracts import (
    AdapterResult, DataRequirements, EventTime, QualityIssue, QualityScope,
    ResearchError, TIMEFRAME_SECONDS, TimeRange, TradeRecord, fingerprint, to_jsonable,
)
from ..validation import audit_coverage, validate_bar


def _positive(value, *, zero=False):
    return (type(value) in (int, float) and math.isfinite(value)
            and (value >= 0 if zero else value > 0))


class ICTAdapter:
    strategy_id = 'ict'
    version = '1'

    def resolve_config(self, config):
        resolved = dict(timeframes=('H4', 'H1', 'M15'), htf='H4', window=400,
                        engine_config=deepcopy(engine.DEFAULT_CONFIG), min_score=55,
                        min_rr_confirmed=1.0, include_context=True, clock_mode='native_input_parity')
        if not isinstance(config, Mapping) or set(config) - resolved.keys():
            raise ResearchError('invalid_config', 'unknown ICT parameters')
        supplied = config.get('engine_config', {})
        if not isinstance(supplied, Mapping) or set(supplied) - engine.DEFAULT_CONFIG.keys():
            raise ResearchError('invalid_config', 'unknown native engine parameters')
        for name, value in config.items():
            if name != 'engine_config':
                resolved[name] = value
        full = resolved['engine_config']
        full.update(to_jsonable(supplied))
        weights = supplied.get('weights', {})
        if not isinstance(weights, Mapping) or set(weights) - engine.DEFAULT_CONFIG['weights'].keys():
            raise ResearchError('invalid_config', 'unknown native weights')
        full['weights'] = {**engine.DEFAULT_CONFIG['weights'], **weights}
        for name, default in engine.DEFAULT_CONFIG.items():
            value = full[name]
            if name == 'weights':
                valid = all(_positive(v, zero=True) for v in value.values())
            elif type(default) is bool:
                valid = type(value) is bool
            elif type(default) is int:
                valid = type(value) is int and value > 0
            else:
                valid = _positive(value, zero=True)
            if not valid:
                raise ResearchError('invalid_config', 'invalid native engine parameter: ' + name)
        if not (0 <= full['ote_low'] < full['ote_high'] <= 1
                and 0 < full['displacement_close_frac'] <= 1
                and 0 <= full['max_target_progress'] <= 1):
            raise ResearchError('invalid_config', 'invalid native fractions')
        tfs = resolved['timeframes']
        if (not isinstance(tfs, (list, tuple)) or not tfs
                or any(tf not in TIMEFRAME_SECONDS for tf in tfs)
                or len(set(tfs)) != len(tfs) or resolved['htf'] not in tfs):
            raise ResearchError('invalid_config', 'explicit supported timeframes and HTF required')
        resolved['timeframes'] = tuple(sorted(tfs, key=lambda tf: -TIMEFRAME_SECONDS[tf]))
        if (type(resolved['window']) is not int or resolved['window'] <
                max(20, full['atr_period'] + full['swing_left'] + full['swing_right'] + 2)
                or type(resolved['min_score']) is not int or not 0 <= resolved['min_score'] <= 100
                or not _positive(resolved['min_rr_confirmed'])
                or type(resolved['include_context']) is not bool
                or resolved['clock_mode'] not in ('native_input_parity', 'historical_verified')):
            raise ResearchError('invalid_config', 'invalid ICT replay policy')
        return resolved

    def implementation_files(self):
        return tuple(Path(m.__file__).resolve() for m in (replay, engine, ideas)) + (Path(__file__).resolve(),)

    def requirements(self, config):
        c = self.resolve_config(config)
        required = c['timeframes']
        horizons = [sum(ideas.WINDOWS.get(tf, ideas.WINDOWS['H1'])) * 60 * ideas.HORIZON_SLACK
                    + ideas.HORIZON_EXTRA.total_seconds() for tf in required]
        return DataRequirements(required, () if 'M5' in required else ('M5',),
            {**{tf:c['window'] for tf in required}, 'M5':max(40,c['window']) if 'M5' in required else 40},
            14*86400, int(max(horizons)), ('limit','m5'))

    def run(self, data, config):
        resolved = self.resolve_config(config)
        required = resolved['timeframes']
        if any(tf not in data.series for tf in required):
            raise ResearchError('missing_series', 'no recent-cache or timeframe fallback')
        rows, assessments, policies = {}, {}, {}
        quality = []
        scope = QualityScope(strategy_id=self.strategy_id, variant_id=data.variant_id)
        requirements = self.requirements(resolved)
        for tf in tuple(dict.fromkeys((*required, 'M5'))):
            series = data.series.get(tf)
            if series is None:
                continue
            duration = TIMEFRAME_SECONDS[tf]
            if not series.bars:
                if tf in required:
                    raise ResearchError('missing_series', 'empty required series')
                continue
            if series.coverage.key != series.key:
                raise ResearchError('invalid_series', 'coverage belongs to another series')
            policy = ICTClockPolicy(series.clock, resolved['clock_mode'], calendar=series.calendar)
            # The native replay asks for offsets at close labels too. Include
            # the final close point instead of silently using a live/default offset.
            consumed = TimeRange(series.bars[0].open_time_utc,
                                 series.bars[-1].open_time_utc + duration + 1)
            assessment = policy.validate(consumed)
            if assessment.historical_fidelity == 'unsupported':
                raise ResearchError('unsupported_clock', details=assessment.evidence)
            policies[tf], assessments[tf] = policy, assessment
            previous = None
            native_rows = []
            for bar in series.bars:
                validate_bar(bar)
                t = bar.open_time_utc
                if (t % duration or (previous is not None and t <= previous)
                        or t + duration > data.data_end_utc):
                    raise ResearchError('invalid_series', 'ICT requires ordered unique closed UTC bars')
                native_rows.append(dict(time=policy.to_engine(t).isoformat(), open=bar.open, high=bar.high,
                                        low=bar.low, close=bar.close, volume=bar.tick_volume))
                previous = t
            rows[tf] = native_rows
            if tf in required:
                observed = sum(b.open_time_utc + duration <= data.evaluation.start for b in series.bars)
                if observed < resolved['window']:
                    raise ResearchError('insufficient_context', details={
                        'timeframe':tf, 'required':resolved['window'], 'observed':observed})
                reference = audit_coverage(series.key,series.bars,
                    TimeRange(data.evaluation.start-max(requirements.context_seconds,
                        requirements.min_context_bars[tf]*duration),data.evaluation.start),
                    calendar=series.calendar,closed_at_utc=data.data_end_utc)
                if reference.status != 'complete':
                    quality.append(QualityIssue('incomplete_reference_context','blocking',
                        {'required_seconds':requirements.context_seconds,'audit':reference},
                        replace(scope,series=series.key)))
                tail = audit_coverage(series.key,series.bars,
                    TimeRange(data.evaluation.end,data.evaluation.end+requirements.tail_seconds),
                    calendar=series.calendar,closed_at_utc=data.data_end_utc)
                if tail.status != 'complete':
                    quality.append(QualityIssue('insufficient_tail','blocking',
                        {'required_seconds':requirements.tail_seconds,'audit':tail,
                         'policy':'tracking horizon is not liquidation; trading minutes still required'},
                        replace(scope,series=series.key)))
            coverage = series.coverage
            dependency = TimeRange(data.evaluation.start-max(requirements.context_seconds,
                requirements.min_context_bars[tf]*duration),
                data.evaluation.end+requirements.tail_seconds)
            audit = audit_coverage(series.key,series.bars,dependency,
                calendar=series.calendar,closed_at_utc=data.data_end_utc)
            if (coverage.status != 'complete' or coverage.requested.start > series.bars[0].open_time_utc
                    or coverage.requested.end < series.bars[-1].open_time_utc+duration
                    or coverage.closed_at_utc < series.bars[-1].open_time_utc+duration
                    or coverage.errors or coverage.reasons or audit.status != 'complete'):
                quality.append(QualityIssue('incomplete_m5' if tf == 'M5' else 'incomplete_coverage',
                    'blocking', {'status':coverage.status,'report':coverage,'audit':audit,
                    'dependent_paths':('limit','m5')},replace(scope,series=series.key)))
        if data.evaluation.end > data.data_end_utc:
            raise ResearchError('invalid_data_end')
        primary = policies[resolved['htf']]
        if any(data.series[tf].clock != data.series[resolved['htf']].clock for tf in policies):
            raise ResearchError('unsupported_clock', 'one frozen clock per physical instrument is required')
        canonical = data.aliases.get(data.symbol, data.symbol)
        if not isinstance(canonical, str) or not canonical.strip():
            raise ResearchError('invalid_alias')
        native = replay.replay_symbol(data.symbol, {tf: rows[tf] for tf in required}, rows.get('M5', []),
            canonical=canonical, timeframes=list(required), htf=resolved['htf'], window=resolved['window'],
            engine_config=resolved['engine_config'], min_score=resolved['min_score'],
            min_rr_confirmed=resolved['min_rr_confirmed'], offset_for=primary.offset_for_engine,
            include_context=resolved['include_context'])
        assessment = replace(assessments[resolved['htf']], native_parity='pass')
        if assessment.historical_fidelity != 'pass':
            quality.append(QualityIssue('historical_clock_approximation','blocking',
                assessment.evidence,scope))
        if 'M5' not in rows:
            quality.append(QualityIssue('missing_m5','blocking',
                {'dependent_paths':('m5',),'limit_policy':'native coarse bars remain available'},
                replace(scope,path='m5')))
        records = tuple(r for idea in native['ideas'] for r in self._normalize(idea,data,primary,rows))
        missing_context = sum(not (i.get('features') or {}).get('context') for i in native['ideas'])
        if resolved['include_context'] and missing_context:
            quality.append(QualityIssue('missing_context','warning',{'ideas':missing_context},scope))
        counters = Counter(dict(ideas=len(native['ideas']),records=len(records),missing_context=missing_context))
        for record in records:
            counters[record.status] += 1
        return AdapterResult(records, {'resolved_config': resolved,
            'native': {k: v for k, v in native.items() if k != 'seconds'},
            'clock_by_series': assessments, 'continuous_replay': True,
            'native_parity_basis': 'same-input native function; regression-tested nonempty fixture'},
            dict(counters), tuple(quality), assessment)

    def _normalize(self, idea, data, policy, rows):
        """Translate labels without asserting unobserved intrabar execution order."""
        tf = idea['timeframe']
        key = data.series[tf].key
        decode = lambda label: policy.from_engine(datetime.fromisoformat(label))
        decision = decode(idea['detected_at'])
        opportunity = fingerprint(['ict-opportunity-v1',key,idea['idea_id']])
        levels = idea.get('levels') or {}
        result = []
        for path in ('limit','m5'):
            trade = idea.get('limit_trade' if path == 'limit' else 'trade') or {}
            native_status = trade.get('status') or idea['state']
            entry_event = exit_event = None
            entry = trade.get('entry')
            stop = levels.get('stop')
            if trade:
                if path == 'limit':
                    zone = idea['zone_entry']
                    t = decode(zone['at'])
                    entry_event = EventTime(t,t+int(zone['bar_minutes']*60))
                else:
                    t = decode((idea.get('confirmation') or {})['at'])
                    entry_event = EventTime(t,t)
            status = ('closed' if native_status in ideas.TRADE_STATES else 'open') if trade else 'not_entered'
            reason = idea.get('state_reason')
            if not trade and path == 'm5' and (not rows.get('M5') or idea.get('m5_coverage') is False):
                status,reason = 'no_data','missing_or_incomplete_m5'
            elif not trade and idea['state'] in ideas.ACTIVE_STATES:
                status,reason = 'censored','unfinished_lifecycle'
            gross = trade.get('r') if status == 'closed' else None
            exit_price = None
            if status == 'closed':
                t = decode(trade['at'])
                if native_status == 'tempo':
                    exit_event = EventTime(t,t)
                else:
                    since = datetime.fromisoformat(idea['detected_at']) if path == 'limit' else datetime.fromisoformat(idea['confirmation']['at'])
                    merged = ideas._merge(ideas._series(rows.get('M5',[]),'M5'),ideas._series(rows[tf],tf),since)
                    matched = [b for b in merged if decode(ideas._iso(b[0]))+b[4]*60 == t]
                    width = matched[-1][4]*60 if matched else TIMEFRAME_SECONDS[tf]
                    exit_event = EventTime(t-width,t)
                if (type(entry) in (int,float) and type(stop) in (int,float)
                        and type(gross) in (int,float) and all(math.isfinite(v) for v in (entry,stop,gross))
                        and abs(entry-stop)>0):
                    exit_price = entry + (1 if idea['direction']=='long' else -1)*gross*abs(entry-stop)
                else:
                    status,reason,gross = 'invalid','invalid_risk_or_result',None
            if decision < data.evaluation.start:
                sample = 'outside' if exit_event and exit_event.upper_utc < data.evaluation.start else 'carry_in'
            elif decision >= data.evaluation.end:
                sample = 'outside'
            elif entry_event and (entry_event.lower_utc < data.evaluation.start or entry_event.upper_utc >= data.evaluation.end):
                sample,reason = 'censored','boundary_crossing'
            else:
                sample = 'eligible'
            exact = lambda e: e.lower_utc if e and e.lower_utc == e.upper_utc else None
            result.append(TradeRecord(record_id=fingerprint(['ict-record-v1',key,opportunity,data.variant_id,path]),
                opportunity_id=opportunity,strategy_id=self.strategy_id,variant_id=data.variant_id,path=path,
                series=key,direction=idea['direction'],decision_time_utc=decision,
                entry_time_utc=exact(entry_event),exit_time_utc=exact(exit_event),
                decision_event=EventTime(decision,decision),entry_event=entry_event,exit_event=exit_event,
                entry=entry,initial_stop=stop,exit=exit_price,status=status,native_status=native_status,
                sample_status=sample,reason=reason,gross_r=gross,
                tags={'killzone':idea.get('killzone') or 'unknown',
                      'session':(idea.get('features') or {}).get('session') or 'unknown',
                      'tracking':bool(idea.get('tracking')),
                      'exit_price_source':'derived_from_native_r' if exit_price is not None else None},
                native_reference=idea['idea_id']))
        return tuple(result)
