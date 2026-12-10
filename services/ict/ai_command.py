"""Read-only command-centre projections; attempts and reviews are distinct units."""
from __future__ import annotations

from datetime import datetime, timezone
from itertools import combinations
import time

import config
from services.ai import runtime, settings
from services.context.shared_contract import context_status
from services.ict.ai_cohorts import financial_projection
from services.ict import shadow


def observation(store) -> dict:
    from services.ict.ai_reviewer import AiReviewer
    now = time.time()
    excluded = {str(m).lower() for m in getattr(config, "ICT_AI_REMOVED_ARMS", ())}
    names = [m for m in (config.ICT_AI_MODELS or ["drex-max-finance"]) if not settings.is_removed_model(m)
             and str(m).strip().lower() not in excluded] or ["drex-max-finance"]
    status = dict(store.get_value('ict_ai_reviewer_status', None) or AiReviewer(store=store).status())
    breakers = {}
    for name in names:
        state = runtime.breaker_state(settings.provider_for(name)[1], model=name, store=store, now_epoch=now)
        fallback = settings.fallback_model_for(name)
        fallback_ready = False
        if fallback:
            key, base = settings.provider_for(fallback)
            fallback_ready = bool(key) and not runtime.breaker_state(
                base, model=fallback, store=store, now_epoch=now)['open']
        breakers[name] = {**state, 'fallback_ready': fallback_ready}
    status['breaker'] = breakers
    status['models'] = names
    today = store.ai_review_window(since_epoch=(now // 86400) * 86400, until_epoch=now, models=names)
    counts = {'valid': 0, 'invalid': 0, 'failed': 0, 'total': 0}
    for arm in today['models'].values():
        for key in ('valid', 'invalid', 'failed'):
            counts[key] += int(arm.get(key) or 0)
        counts['total'] += int(arm.get('review_total') or 0)
    budget = {**store.ai_budget_snapshot(now_epoch=now),
              'daily_limit': config.ICT_AI_MAX_REVIEWS_PER_DAY,
              'max_per_hour': config.ICT_AI_MAX_PER_HOUR,
              'per_arm_limit': config.ICT_AI_MAX_PER_ARM_PER_DAY,
              'reviews_today': counts['total'], 'sample_unit': 'transport_attempt'}
    status['budget'] = budget
    state = context_status(config.SHARED_CONTRACTS_DIR, config.SHARED_CONTEXT_MAX_AGE_SECONDS,
                           now=datetime.fromtimestamp(now, timezone.utc))
    # The command centre diagnoses context; it need not resend the full publication.
    context = {k: v for k, v in state.items() if k not in ('payload', 'live_items')}
    return {'now': now, 'names': names, 'reviewer': status, 'budget': budget, 'counts': counts,
            'financial': financial_projection(store, models=names), 'context': context,
            'execution': {'ai_gate': bool(config.ICT_AI_GATE),
                          'operational_allow_commands': bool(config.OPERATIONAL_ALLOW_COMMANDS),
                          'enable_signals': bool(config.ENABLE_SIGNALS)}}


def _health(arm, breaker, *, current=False):
    if breaker.get('open') and not breaker.get('fallback_ready'):
        return 'pausado'
    latest = arm.get('latest') or {}
    total = int(arm.get('review_total') or 0)
    if not total:
        return 'sem amostra'
    if current:
        return 'operando' if latest.get('status') == 'valid' else 'falhando'
    bad = int(arm.get('failed') or 0) + int(arm.get('invalid') or 0)
    if total >= 3 and bad / total >= .5:
        return 'falhando'
    return 'degradado' if bad >= 2 else 'ok'


def _error(row):
    if not row or row.get('status') == 'valid':
        return None
    return str(row.get('error') or row.get('status') or 'resposta inválida')[:120]


def command_report(store, observed=None) -> dict:
    obs = observed or observation(store)
    now, names, status, financial = obs['now'], obs['names'], obs['reviewer'], obs['financial']
    week = store.ai_review_window(since_epoch=now-7*86400, until_epoch=now, models=names)
    day = store.ai_review_window(since_epoch=now-86400, until_epoch=now, models=names)
    breakers = status.get('breaker') or {}
    arms, technical, current, providers = [], [], [], {}
    for name in names:
        arm = dict(week['models'].get(name) or {})
        latest, old = arm.pop('latest', {}) or {}, arm.pop('historical_error', {}) or {}
        for key in ('valid', 'invalid', 'failed', 'tokens', 'fallback_count', 'attempts', 'review_total'):
            arm[key] = int(arm.get(key) or 0)
        total, valid = arm['review_total'], arm['valid']
        brk = breakers.get(name) or {}
        arm.update(model=name, health=_health({**arm, 'latest': latest}, brk),
                   last_review_at=latest.get('created_at'), last_payload_hash=(latest.get('input_hash') or '')[:16] or None,
                   last_error=_error(latest), last_historical_error=_error(old), last_error_at=old.get('created_at'),
                   invalid_rate=round(arm['invalid'] / (valid+arm['invalid']), 3) if valid+arm['invalid'] else None)
        errs = arm.get('errors') or {}
        arm['bad_json_rate'] = round(errs.get('bad_json', 0) / total, 3) if total else None
        for key in ('latency_ms_avg', 'latency_ms_p50', 'latency_ms_p95'):
            arm[key] = round(arm[key]) if arm.get(key) is not None else None
        arm['latency_n'] = arm.get('latency_n', 0)
        labelled = [r for r in financial['rows'] if r['model'] == name and r.get('outcome') in ('alvo', 'stop')]
        arm['operate'] = shadow._stats([r for r in labelled if r.get('verdict') == 'operar'])
        arm['skip'] = shadow._stats([r for r in labelled if r.get('verdict') in ('aguardar', 'descartar')])
        arm['financial_groups'] = [g for g in financial['shadow'].get('groups', []) if g['model'] == name]
        # Keep the compatibility field, but do not crown disjoint cohorts a winner.
        arm['operate']['score'] = None
        arms.append(arm)
        _, base = settings.provider_for(name)
        label = next((v for k, v in {'anyrouter.dev': 'Router', 'integrate.api.nvidia.com': 'NVIDIA NIM',
                                     'console.nace.ai': 'Nace / Drex'}.items() if k in base), base)
        tech = {**arm, 'provider': label, 'base_url': base, 'tech_status': arm['health'],
                'success_rate': round(valid/total, 3) if total else None, 'success_denominator': 'review_total',
                'fail_total': arm['failed'], 'fail_rate': round(arm['failed']/total, 3) if total else None,
                'timeout': errs.get('timeout', 0), 'empty_content': errs.get('empty_content', 0),
                'bad_json': errs.get('bad_json', 0)+errs.get('bad_response', 0),
                'breaker_open': brk.get('open'), 'breaker_failures': brk.get('failures'),
                'fallback_ready': brk.get('fallback_ready'), 'via_fallback_count': arm['fallback_count'],
                'last_error': _error(old)}
        technical.append(tech)
        provider = providers.setdefault(base, {'provider': label, 'base_url': base, 'models': [],
                                              'fail_total': 0, 'breaker_open': None, 'fallback_models': 0})
        provider['models'].append(name)
        provider['fail_total'] += arm['failed']
        if brk.get('open') is not None:
            provider['breaker_open'] = bool(provider['breaker_open'] or brk['open'])
        provider['fallback_models'] += int(bool(brk.get('fallback_ready')))
        d = day['models'].get(name) or {}
        last = d.get('latest') or {}
        state = str(last.get('status') or '')
        n = d.get('review_total') or 0
        current.append({'model': name, 'provider': label, 'status': _health(d, brk, current=True),
                        'attempts_24h': d.get('attempts', 0), 'reviews_24h': n,
                        'valid_24h': d.get('valid', 0), 'invalid_24h': d.get('invalid', 0), 'failed_24h': d.get('failed', 0),
                        'success_rate': round(d.get('valid', 0)/n, 3) if n else None,
                        'success_denominator': 'reviews_24h', 'last_status': state or None,
                        'last_review_at': last.get('created_at'), 'last_error': _error(last),
                        'age_seconds': max(0, int(now-last['created_at_epoch'])) if last.get('created_at_epoch') is not None else None,
                        'failure_class': state.split(':', 1)[-1] if state.startswith('error') else ('invalid_contract' if state == 'invalid' else None),
                        'fallback_recovered': bool(last.get('via_fallback') and state == 'valid'), 'breaker_open': brk.get('open')})
    by_idea = {}
    for row in week['agreement_rows']:
        key = tuple(row.get(k) for k in ('idea_id', 'review_stage', 'cohort_id', 'snapshot_hash'))
        by_idea.setdefault(key, {})[row['model']] = row.get('verdict')
    agreement = {}
    for a, b in combinations(sorted(names), 2):
        shared = [v for v in by_idea.values() if a in v and b in v]
        same = sum(v[a] == v[b] for v in shared)
        agreement[f'{a}|{b}'] = {'shared': len(shared), 'agree': same,
                                'rate': round(same/len(shared), 3) if shared else None,
                                'sample_unit': 'idea/stage/cohort/snapshot'}
    order = {'pausado': 0, 'falhando': 1, 'degradado': 2, 'sem amostra': 3, 'ok': 4}
    technical.sort(key=lambda r: (order[r['tech_status']], -r['fail_total'], r['model']))
    iso = lambda value: datetime.fromtimestamp(value, timezone.utc).isoformat(timespec='seconds')
    window = lambda seconds, data: {'since': iso(now-seconds), 'until': iso(now), 'timezone': 'UTC',
                                    'complete': True, 'population': 'stored_reviews', 'sample_unit': 'review_id',
                                    'unknown_timestamps_excluded': data['unknown_timestamps'],
                                    'latency_population': 'valid_reviews_with_latency'}
    return {'generated_at': iso(now), 'reviewer': status, 'budget': obs['budget'], 'context': obs['context'],
            'execution': obs['execution'], 'models': arms, 'current_tech': current, 'tech_ranking': technical,
            'provider_health': list(providers.values()), 'leader': None, 'agreement': agreement,
            'windows': {'technical': window(7*86400, week), 'current': window(86400, day),
                        'financial': {'cohort_id': financial['cohort_id'], 'complete': financial['complete'],
                                      'sample_unit': 'idea_id', 'scope': 'active_cohort_all_time'}},
            'gate': {'enabled': bool(config.ICT_AI_GATE), 'min_labelled': config.ICT_SHADOW_MIN_LABELLED,
                     'labelled_total': financial['shadow']['labelled'], 'sample_unit': 'idea_id',
                     'groups': financial['promotion']['groups'], 'criteria': financial['promotion']['criteria']},
            'shadow': financial['shadow'], 'paired_v2v3': financial['paired_v2v3'], 'promotion': financial['promotion'],
            'drex_calibration': store.get_value('drex_calibration_report', None)}
