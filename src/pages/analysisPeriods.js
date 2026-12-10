export const ANALYSIS_PERIODS = [
  ['7d', 'Últimos 7 dias'],
  ['10d', '10 dias'],
  ['30d', '30 dias'],
  ['month', 'Mês atual'],
  ['custom', 'Personalizado'],
];

const localDay = date => `${date.getFullYear()}-${String(date.getMonth() + 1).padStart(2, '0')}-${String(date.getDate()).padStart(2, '0')}`;

export function periodDates(period, now = new Date()) {
  const start = new Date(now.getFullYear(), now.getMonth(), now.getDate());
  if (period === 'month') start.setDate(1);
  else start.setDate(start.getDate() - ({ '7d': 6, '10d': 9, '30d': 29 }[period]));
  return { date_from: localDay(start), date_to: localDay(now) };
}

export const validDateRange = (from, to) => !from || !to || from <= to;
