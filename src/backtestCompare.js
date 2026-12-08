// Pure, React-free comparison helpers for the F1 run comparator.
// Rates come from the canonical contract as fractions (0..1); UI formats them.

export const fmtRate = (value) => (value == null || !Number.isFinite(Number(value))
  ? '—'
  : `${(Number(value) * 100).toFixed(1)}%`);

export const fmtNum = (value, digits = 2) => (value == null || !Number.isFinite(Number(value))
  ? '—'
  : Number(value).toLocaleString('pt-BR', { maximumFractionDigits: digits }));

export const runLabel = (run) => `${run.strategy} · ${run.symbol} · ${run.timeframe} · ${String(run.run_id || '').slice(0, 8)}`;

// Compare two runs on the same unit/window. Values are canonical stats.
export function compareRuns(a, b) {
  const ca = a?.canonical_stats || {};
  const cb = b?.canonical_stats || {};
  const keys = ['closed_trades', 'open_trades', 'breakeven', 'unrated', 'forced_end',
    'win_rate', 'profit_factor', 'total_r', 'max_drawdown_r'];
  const rows = keys.map((key) => {
    const av = ca[key] ?? null;
    const bv = cb[key] ?? null;
    const delta = (typeof av === 'number' && typeof bv === 'number') ? bv - av : null;
    return { key, a: av, b: bv, delta };
  });
  return {
    comparable: Boolean(a && b && a.unit === b.unit),
    sameUnit: a?.unit === b?.unit,
    sameWindow: a?.input_hash != null && a?.input_hash === b?.input_hash,
    sameStrategy: a?.strategy === b?.strategy,
    rows,
  };
}

// Only meaningful to diff runs on the same unit and the same snapshot.
export function diffRows(comparison) {
  if (!comparison?.comparable) return [];
  return comparison.rows;
}