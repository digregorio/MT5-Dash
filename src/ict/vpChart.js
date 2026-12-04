const GOLD = '#f2c879', BLUE = '#76b7ff';

const emptyShapes = () => ({ bands: [], lines: [], prices: [], note: '' });

/** Previous-session value shapes for the existing ICT overlay primitive. */
export function valueProfileShapes(profile, { serverToEpoch, enabled } = {}) {
  if (!enabled || !profile || profile.status === 'excluded' || profile.exclusion_reason) return emptyShapes();
  const levels = [profile.poc, profile.vah, profile.val];
  if (levels.some(value => value == null
    || (typeof value !== 'number' && typeof value !== 'string')
    || (typeof value === 'string' && !value.trim()))) return emptyShapes();
  const [poc, vah, val] = levels.map(Number);
  if (![poc, vah, val].every(Number.isFinite)) return emptyShapes();
  // Persisted validity fields are explicitly UTC, unlike naive MT5 bar times.
  const from = serverToEpoch(profile.valid_from_utc, 0);
  const to = serverToEpoch(profile.valid_until_utc, 0);
  if (from == null || to == null) return emptyShapes();

  const partial = Boolean(profile.partial || profile.run_status === 'running');
  const partialNote = partial
    ? profile.run_status === 'failed'
      ? ' parcial (execução falhou; dados parciais preservados)'
      : ' parcial (execução em andamento)'
    : '';
  const note = `VP anterior${partialNote} · tick volume proporcional · diagnóstico, não liquidez de book.`;
  return {
    bands: [{
      from, to, top: vah, bottom: val,
      fill: 'rgba(118,183,255,.09)', stroke: 'rgba(118,183,255,.35)', width: 1,
      label: 'Value area', text: 'rgba(118,183,255,.85)',
    }],
    lines: [
      { price: poc, from, to, color: GOLD, width: 1.5, dash: [2, 2], label: 'POC', labelAt: 'start' },
      { price: vah, from, to, color: BLUE, width: 1, dash: [6, 4], label: 'VAH', labelAt: 'start' },
      { price: val, from, to, color: BLUE, width: 1, dash: [6, 4], label: 'VAL', labelAt: 'start' },
    ],
    prices: [poc, vah, val],
    note,
  };
}
