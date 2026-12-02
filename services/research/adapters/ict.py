"""Explicit same-input bridge to native ICT replay, never the operational CLI.

Uses the extracted pure replay, without config/store/AI definitions or effects.
"""
from collections.abc import Mapping
from copy import deepcopy
from dataclasses import replace
import math
from pathlib import Path

from services.ict import replay, engine, ideas

from ..clock import ICTClockPolicy
from ..contracts import (
    AdapterResult, ResearchError, TIMEFRAME_SECONDS, TimeRange, to_jsonable,
)
from ..validation import validate_bar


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

    def run(self, data, config):
        resolved = self.resolve_config(config)
        required = resolved['timeframes']
        if any(tf not in data.series for tf in required):
            raise ResearchError('missing_series', 'no recent-cache or timeframe fallback')
        rows, assessments, policies = {}, {}, {}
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
        return AdapterResult((), {'resolved_config': resolved,
            'native': {k: v for k, v in native.items() if k != 'seconds'},
            'clock_by_series': assessments, 'continuous_replay': True,
            'native_parity_basis': 'same-input native function; regression-tested nonempty fixture'},
            {'ideas': len(native['ideas'])}, (), assessment)
