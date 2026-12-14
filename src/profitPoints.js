// Pure curve-point extraction for ProfitChart (Phase 5 / T5.4).
// Never mixes series: a missing/non-finite value for the selected mode
// drops the point instead of falling back to another field or a fake zero.
export const toFiniteOrNull = (v) => {
  if (v === null || v === undefined || v === '') return null;
  const n = Number(v);
  return Number.isFinite(n) ? n : null;
};

export function toPoints(readings, mode) {
  // Sort by timestamp, never trust input order: spool-replayed rows carry
  // newer ids than their timestamps, so id/API order can be non-chronological.
  return (readings || [])
    .map(x => ({ value: toFiniteOrNull(x[mode]), time: x.timestamp || x.at }))
    .filter(p => p.value !== null && Number.isFinite(Date.parse(p.time)))
    .sort((a, b) => Date.parse(a.time) - Date.parse(b.time));
}
