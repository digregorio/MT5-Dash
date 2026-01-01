"""
Before/After Analytics Comparison
=================================
Compares signal performance metrics between:
- BEFORE: data/smart_money_signals_pre_pruning.json
- AFTER:  data/smart_money_signals.json
"""

import json
from collections import defaultdict

BEFORE_PATH = 'data/smart_money_signals_pre_pruning.json'
AFTER_PATH = 'data/smart_money_signals.json'

def analyze_signals(signals, label):
    """Calculate analytics for a signal set."""
    total = len(signals)
    completed = [s for s in signals if s.get('status') == 'completed']
    active = [s for s in signals if s.get('status') != 'completed']
    
    # Outcomes
    tp_count = len([s for s in completed if s.get('outcome') == 'tp'])
    sl_count = len([s for s in completed if s.get('outcome') == 'sl'])
    
    # Win Rate
    win_rate = (tp_count / len(completed) * 100) if completed else 0
    
    # PnL
    total_pnl = sum(s.get('pnl_pct', 0) or 0 for s in completed)
    avg_pnl = total_pnl / len(completed) if completed else 0
    
    # By Strategy
    by_strategy = defaultdict(lambda: {'total': 0, 'tp': 0, 'sl': 0, 'pnl': 0})
    for s in signals:
        strat = s.get('strategy_name', 'Unknown')
        by_strategy[strat]['total'] += 1
        if s.get('status') == 'completed':
            if s.get('outcome') == 'tp':
                by_strategy[strat]['tp'] += 1
            elif s.get('outcome') == 'sl':
                by_strategy[strat]['sl'] += 1
            by_strategy[strat]['pnl'] += s.get('pnl_pct', 0) or 0
    
    return {
        'label': label,
        'total': total,
        'completed': len(completed),
        'active': len(active),
        'tp': tp_count,
        'sl': sl_count,
        'win_rate': win_rate,
        'total_pnl': total_pnl,
        'avg_pnl': avg_pnl,
        'by_strategy': dict(by_strategy)
    }

def print_analytics(stats):
    """Pretty print analytics."""
    print(f"\n{'='*60}")
    print(f"  {stats['label']}")
    print(f"{'='*60}")
    print(f"  Total Signals:     {stats['total']}")
    print(f"  Completed:         {stats['completed']}")
    print(f"  Active:            {stats['active']}")
    print(f"  ────────────────────────────────────────")
    print(f"  TP (Wins):         {stats['tp']}")
    print(f"  SL (Losses):       {stats['sl']}")
    print(f"  Win Rate:          {stats['win_rate']:.1f}%")
    print(f"  ────────────────────────────────────────")
    print(f"  Total PnL%:        {stats['total_pnl']:.2f}%")
    print(f"  Avg PnL/Trade:     {stats['avg_pnl']:.2f}%")
    print(f"\n  By Strategy:")
    for strat, data in stats['by_strategy'].items():
        completed = data['tp'] + data['sl']
        wr = (data['tp'] / completed * 100) if completed else 0
        print(f"    {strat}:")
        print(f"      Total: {data['total']} | TP: {data['tp']} | SL: {data['sl']} | WR: {wr:.0f}% | PnL: {data['pnl']:.2f}%")

def main():
    print("\n" + "="*60)
    print("  BEFORE vs AFTER ANALYTICS COMPARISON")
    print("="*60)
    
    # Load data
    with open(BEFORE_PATH, 'r') as f:
        before_signals = json.load(f)
    
    with open(AFTER_PATH, 'r') as f:
        after_signals = json.load(f)
    
    # Analyze
    before_stats = analyze_signals(before_signals, "📊 BEFORE (Pre-Pruning)")
    after_stats = analyze_signals(after_signals, "📊 AFTER (Post-Pruning)")
    
    # Print
    print_analytics(before_stats)
    print_analytics(after_stats)
    
    # Comparison Summary
    print(f"\n{'='*60}")
    print("  📈 IMPROVEMENT SUMMARY")
    print(f"{'='*60}")
    
    signals_removed = before_stats['total'] - after_stats['total']
    wr_change = after_stats['win_rate'] - before_stats['win_rate']
    pnl_change = after_stats['total_pnl'] - before_stats['total_pnl']
    
    print(f"  Signals Removed:   {signals_removed} ({signals_removed/before_stats['total']*100:.0f}%)")
    print(f"  Win Rate Change:   {before_stats['win_rate']:.1f}% → {after_stats['win_rate']:.1f}% ({wr_change:+.1f}%)")
    print(f"  Total PnL Change:  {before_stats['total_pnl']:.2f}% → {after_stats['total_pnl']:.2f}% ({pnl_change:+.2f}%)")
    
    # Check VB specifically
    vb_before = before_stats['by_strategy'].get('VolatilityBreakoutStrategy', {})
    vb_after = after_stats['by_strategy'].get('VolatilityBreakoutStrategy', {})
    
    print(f"\n  VolatilityBreakout Specific:")
    print(f"    Signals: {vb_before.get('total', 0)} → {vb_after.get('total', 0)}")
    
    vb_before_completed = vb_before.get('tp', 0) + vb_before.get('sl', 0)
    vb_after_completed = vb_after.get('tp', 0) + vb_after.get('sl', 0)
    vb_before_wr = (vb_before.get('tp', 0) / vb_before_completed * 100) if vb_before_completed else 0
    vb_after_wr = (vb_after.get('tp', 0) / vb_after_completed * 100) if vb_after_completed else 0
    
    print(f"    Win Rate: {vb_before_wr:.0f}% → {vb_after_wr:.0f}%")
    print(f"    PnL: {vb_before.get('pnl', 0):.2f}% → {vb_after.get('pnl', 0):.2f}%")

if __name__ == "__main__":
    main()
