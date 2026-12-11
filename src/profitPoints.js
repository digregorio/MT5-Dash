// Pure curve-point extraction for ProfitChart (Phase 5 / T5.4).
// Never mixes series: a missing/non-finite value for the selected mode
// drops the point instead of falling back to another field or a fake zero.
export const toFiniteOrNull = (v) => {
  if (v === null || v === undefined || v === '') return null;
  const n = Number(v);
  return Number.isFinite(n) ? n : null;
};

export function toPoints(readings, mode) {
  return (readings || [])
    .map(x => ({ value: toFiniteOrNull(x[mode]), time: x.timestamp || x.at }))
    .filter(p => p.value !== null && Number.isFinite(Date.parse(p.time)))
    .reverse(); // the API returns newest-first; the curve reads oldest to newest
}
