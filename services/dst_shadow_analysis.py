"""Aggregate, pre-registered inference and descriptive replay metrics."""
from collections import defaultdict
from datetime import date, timedelta
import json
import math
import random
import statistics

from services.dst_shadow_filters import CANDIDATES, broker_time, finite
from services.dst_shadow_replay import VARIANTS


def _percentile(values, p):
    if not values:
        return None
    values = sorted(values)
    position = (len(values) - 1) * p
    low = math.floor(position)
    high = math.ceil(position)
    return values[low] if low == high else values[low] * (high - position) + values[high] * (position - low)


def date_block_samples(dates, *, block_days, replicates, seed):
    """Moving-block bootstrap on calendar dates; empty dates remain in the frame."""
    if block_days < 1 or replicates < 0 or not dates:
        return []
    parsed = sorted({date.fromisoformat(str(d)[:10]) for d in dates})
    start, end = parsed[0], parsed[-1]
    frame = [(start + timedelta(days=i)).isoformat() for i in range((end - start).days + 1)]
    rng = random.Random(seed)
    result = []
    target = max(block_days, math.ceil(len(parsed) / block_days) * block_days)
    for _ in range(replicates):
        sample = []
        while len(sample) < target:
            first = rng.randrange(len(frame))
            sample.extend(frame[(first + offset) % len(frame)] for offset in range(block_days))
        result.append(sample[:target])
    return result


def _r(trade):
    value = trade.get('profit_r')
    return float(value) if finite(value) else None


def _mean(trades):
    values = [v for t in trades if (v := _r(t)) is not None]
    return statistics.fmean(values) if values else None


def _ci(values, alpha):
    if len(values) < 2:
        return None
    return [_percentile(values, alpha / 2), _percentile(values, 1 - alpha / 2)]


def _bootstrap(groups, manifest):
    all_trades = [t for c in CANDIDATES for k in ('kept', 'rejected') for t in groups[c][k]]
    all_dates = sorted({broker_time(t['entry_time']).date().isoformat() for t in all_trades})
    cfg = manifest['bootstrap']
    draws = date_block_samples(all_dates, block_days=cfg['block_days'], replicates=cfg['replicates'], seed=cfg['seed'])
    by_candidate = {}
    # Sample the same calendar date multiplicities for every candidate.
    for candidate in CANDIDATES:
        indexed = {key: defaultdict(list) for key in ('kept', 'rejected')}
        for key in ('kept', 'rejected'):
            for trade in groups[candidate][key]:
                value = _r(trade)
                if value is not None:
                    indexed[key][broker_time(trade['entry_time']).date().isoformat()].append(value)
        reps = {k: ([], []) for k in ('delta', 'kept_mean', 'rejected_mean')}
        for sample in draws:
            kept = [v for d in sample for v in indexed['kept'].get(d, ())]
            rejected = [v for d in sample for v in indexed['rejected'].get(d, ())]
            if not kept or not rejected:
                continue
            km, rm = statistics.fmean(kept), statistics.fmean(rejected)
            reps['delta'][0].append(km - rm)
            reps['kept_mean'][0].append(km)
            reps['rejected_mean'][0].append(rm)
        by_candidate[candidate] = {k: v[0] for k, v in reps.items()}
    return by_candidate, len(all_dates)


def analyze_primary(partition, manifest):
    groups = partition['groups']
    boot, n_dates = _bootstrap(groups, manifest)
    cfg = manifest['bootstrap']
    alpha = cfg['alpha']
    minimum = manifest['sample_minimums']
    result = {}
    for c in CANDIDATES:
        selected = groups[c]
        kept, rejected, unknown = selected['kept'], selected['rejected'], selected['unknown']
        means = {'kept': _mean(kept), 'rejected': _mean(rejected)}
        delta = means['kept'] - means['rejected'] if all(v is not None for v in means.values()) else None
        reps = boot[c]
        valid = len(reps['delta'])
        ci = {'kept': _ci(reps['kept_mean'], alpha), 'rejected': _ci(reps['rejected_mean'], alpha)}
        family = _ci(reps['delta'], alpha / cfg['family_size'])
        reasons = []
        if partition['eligible'] < minimum['total']:
            reasons.append('below minimum total eligible trades')
        if len(kept) < minimum['kept']:
            reasons.append('below minimum kept trades')
        if len(rejected) < minimum['rejected']:
            reasons.append('below minimum rejected trades')
        if n_dates < cfg['min_dates']:
            reasons.append('too few distinct entry dates')
        if valid < cfg['min_valid']:
            reasons.append('too few valid bootstrap replicates')
        if family is None:
            reasons.append('family-wise interval is not estimable')
        elif family[0] <= 0:
            reasons.append('family-wise interval touches or crosses zero')
        if means['rejected'] is None:
            reasons.append('rejected mean is not estimable')
        result[c] = dict(counts=dict(total=partition['eligible'], kept=len(kept), rejected=len(rejected),
                                      unknown=len(unknown)), means=means, delta_mean_r=delta,
                         ci95=ci, family_ci=family, valid_bootstraps=valid,
                         status='inconclusive' if reasons else 'descriptive_improvement', reasons=reasons,
                         negative_rejected_mean=means['rejected'] < 0 if means['rejected'] is not None else None,
                         decision_unit='aggregate', direction_role='secondary_only', distinct_dates=n_dates,
                         unknown_features=partition.get('unknown_features', {}).get(c, 0),
                         exclusions=partition.get('exclusions', {}),
                         language={'rejected': ('rejected mean is negative; this describes removal of negative expectancy, not that every rejected trade loses'
                                                if means['rejected'] is not None and means['rejected'] < 0
                                                else 'positive difference does not establish absolute profitability or automatic promotion')})
    return result


def _drawdown(trades):
    exits = defaultdict(float)
    for t in trades:
        if t.get('exit_price') is not None and _r(t) is not None:
            exits[str(t.get('exit_time'))] += _r(t)
    equity = peak = drawdown = 0.0
    for stamp in sorted(exits):
        equity += exits[stamp]
        peak = max(peak, equity)
        drawdown = max(drawdown, peak - equity)
    return drawdown


def analyze_replays(replays, manifest):
    output = {}
    for variant in VARIANTS:
        trades = replays.get(variant, [])
        closed = [t for t in trades if t.get('exit_price') is not None and _r(t) is not None]
        values = [_r(t) for t in closed]
        wins = sum(v for v in values if v > 0)
        losses = -sum(v for v in values if v < 0)
        output[variant] = dict(trades=len(trades), closed=len(closed), open=len(trades) - len(closed),
                               total_r=sum(values), expectancy_r=statistics.fmean(values) if values else None,
                               profit_factor=wins / losses if losses else None,
                               max_drawdown_r=_drawdown(trades), replay_only=0)
    return output


def render_report(result):
    manifest = result['manifest']
    lines = ['# DST shadow v1 — relatório', '', '## Protocolo',
             f"- Manifesto: `{manifest['manifest_sha256']}`; janelas e regras congeladas.",
             '- `flips_last_50` e `atr_ratio` são proxies, não KSTS.',
             '- O protocolo não valida nem refuta o KSTS completo; o spike-proof do KSTS modifica sinais, não apenas entradas.',
             '- nenhum filtro aplicado em produção; a captura é opt-in e fail-open.', '', '## Cobertura',
             f"```json\n{json.dumps(result.get('coverage', {}), ensure_ascii=False, indent=2, allow_nan=False)}\n```",
             '', '## Partição baseline', 'Trades baseline reais fechados; todos os candidatos usam os mesmos R realizados.', '',
             '## Inferência agregada', 'Unidade primária: agregado. Um delta positivo não implica rentabilidade absoluta nem promoção automática.', '']
    for name, row in result.get('primary', {}).items():
        lines.append(f"### {name}: {row['status']}")
        lines.append(f"- N total/kept/rejected/unknown: {row['counts']['total']}/{row['counts']['kept']}/{row['counts']['rejected']}/{row['counts']['unknown']}")
        lines.append(f"- Means kept/rejected: {row['means']}; delta: {row['delta_mean_r']}; CI 95%: {row['ci95']}; family CI: {row['family_ci']}")
        lines.append(f"- Bootstraps válidos: {row['valid_bootstraps']}; motivo(s): {', '.join(row['reasons']) or 'nenhum'}")
        lines.append(f"- {row['language']['rejected']}")
    lines += ['', '## Direção', 'Somente secundária/descritiva; não conduz decisão.', '',
              '## Símbolos descritivos', 'Não ranquear símbolos para selecionar um vencedor.', '',
              '## Replay operacional', 'replay secundário; análise secundária, não substitui a comparação pareada dos trades reais baseline.',
              f"```json\n{json.dumps(result.get('replays', {}), ensure_ascii=False, indent=2, allow_nan=False)}\n```",
              '', '## Limitações', 'Proxy de chop/spike; sem custos, spread, slippage ou execução real. Evidência insuficiente permanece inconclusiva.']
    return '\n'.join(lines) + '\n'
