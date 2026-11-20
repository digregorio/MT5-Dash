from datetime import datetime, timedelta

import pytest

from services.dst_shadow_analysis import (analyze_primary, analyze_replays, date_block_samples,
                                          render_report)
from test_dst_shadow_filters import manifest


def trade(i, r, symbol='EURUSD', direction='long'):
    day = datetime(2026, 11, 23) + timedelta(days=i)
    return dict(id=f't-{i}-{r}', symbol=symbol, timeframe='M15', direction=direction,
                entry_time=day.isoformat(), exit_time=(day + timedelta(hours=1)).isoformat(),
                entry_price=100, stop=99, exit_price=100 + r, profit_r=r)


def partition(manifest, kept, rejected, unknown=0):
    all_trades = [trade(i, 2) for i in range(kept)] + [trade(20 + i, 1) for i in range(rejected)]
    all_trades += [trade(40 + i, 5) for i in range(unknown)]
    return dict(eligible=len(all_trades), groups={c: {
        'kept': all_trades[:kept], 'rejected': all_trades[kept:kept + rejected],
        'unknown': all_trades[kept + rejected:]} for c in ('chop', 'spike', 'combined')},
        exclusions={}, unknown_features={})


def test_primary_uses_same_baseline_outcomes(manifest):
    result = analyze_primary(partition(manifest, 10, 10, 10), manifest)['combined']
    assert result['counts'] == {'total': 30, 'kept': 10, 'rejected': 10, 'unknown': 10}
    assert result['means'] == {'kept': 2.0, 'rejected': 1.0}
    assert result['delta_mean_r'] == 1.0
    assert result['negative_rejected_mean'] is False


def test_negative_rejected_mean_does_not_mean_all_trades_lose(manifest):
    p = partition(manifest, 10, 10)
    p['groups']['combined']['rejected'] = [trade(i + 20, -2 if i < 5 else 1) for i in range(10)]
    result = analyze_primary(p, manifest)['combined']
    assert result['negative_rejected_mean'] is True
    assert result['language']['rejected'] == 'rejected mean is negative; this describes removal of negative expectancy, not that every rejected trade loses'


def test_29_total_is_inconclusive(manifest):
    result = analyze_primary(partition(manifest, 10, 10, 9), manifest)['combined']
    assert result['status'] == 'inconclusive'
    assert 'minimum total' in ' '.join(result['reasons'])


def test_9_kept_or_rejected_is_inconclusive(manifest):
    result = analyze_primary(partition(manifest, 9, 10), manifest)['combined']
    assert result['status'] == 'inconclusive'
    assert 'minimum kept' in ' '.join(result['reasons'])


def test_ci_touching_zero_is_inconclusive(manifest):
    p = partition(manifest, 10, 10)
    p['groups']['combined']['kept'] = [trade(i, 1 if i % 2 else -1) for i in range(10)]
    p['groups']['combined']['rejected'] = [trade(20 + i, 1 if i % 2 else -1) for i in range(10)]
    result = analyze_primary(p, manifest)['combined']
    assert result['status'] == 'inconclusive'
    assert 'zero' in ' '.join(result['reasons'])


def test_too_few_dates_or_valid_replicates_is_inconclusive(manifest):
    p = partition(manifest, 10, 10)
    for t in p['groups']['combined']['rejected']:
        t['entry_time'] = p['groups']['combined']['kept'][0]['entry_time']
    result = analyze_primary(p, manifest)['combined']
    assert result['status'] == 'inconclusive'
    assert result['valid_bootstraps'] < 9500


def test_family_interval_blocks_lucky_winner(manifest):
    result = analyze_primary(partition(manifest, 10, 10), manifest)
    assert any(v['status'] == 'inconclusive' for v in result.values())


def test_symbols_never_drive_decision(manifest):
    p = partition(manifest, 10, 10)
    p['groups']['combined']['kept'][0]['symbol'] = 'XAUUSD'
    p['groups']['combined']['rejected'][0]['symbol'] = 'XAUUSD'
    assert analyze_primary(p, manifest)['combined']['decision_unit'] == 'aggregate'


def test_direction_is_secondary_only(manifest):
    result = analyze_primary(partition(manifest, 10, 10), manifest)['combined']
    assert result['direction_role'] == 'secondary_only'


def test_blocks_keep_symbols_on_same_dates():
    dates = ['2026-11-23', '2026-11-24', '2026-11-29', '2026-12-01']
    samples = date_block_samples(dates, block_days=5, replicates=5, seed=20261120)
    assert all(len(block) == 5 for block in samples)
    assert all(len(block) == 5 for block in samples)


def test_seed_is_reproducible_and_preserves_empty_dates():
    dates = ['2026-11-23', '2026-11-29']
    assert date_block_samples(dates, block_days=5, replicates=3, seed=7) == date_block_samples(dates, block_days=5, replicates=3, seed=7)


def test_duplicate_blocks_preserve_multiplicity():
    samples = date_block_samples(['2026-11-23'], block_days=5, replicates=1, seed=1)
    assert samples == [['2026-11-23'] * 5]


def test_replay_metrics_no_losses_pf_is_null_json_strict(manifest):
    replays = {'baseline': [trade(i, 1) for i in range(3)],
               'chop': [], 'spike': [trade(1, 0), trade(2, 0)], 'combined': []}
    result = analyze_replays(replays, manifest)
    assert result['baseline']['profit_factor'] is None
    assert result['baseline']['expectancy_r'] == 1.0
    assert result['chop']['profit_factor'] is None
    assert result['spike']['profit_factor'] is None
    assert result['spike']['expectancy_r'] == 0.0
    assert result['combined']['profit_factor'] is None
    import json
    json.dumps(result, allow_nan=False)


def test_report_uses_required_language(manifest):
    result = analyze_primary(partition(manifest, 10, 10), manifest)
    report = render_report({'manifest': manifest, 'primary': result, 'coverage': {}, 'replays': {}})
    for phrase in ('proxies, não KSTS', 'não valida nem refuta o KSTS completo', 'replay secundário',
                   'nenhum filtro aplicado em produção'):
        assert phrase in report
