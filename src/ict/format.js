// Formatting and wording shared by the ICT page and chart. Every time shown to the user is local.

export const STATE = {
  confirmada: { label: 'Confirmada no M5', short: 'em operação', tone: 'ok' },
  na_zona: { label: 'Na zona', short: 'aguardando M5', tone: 'warn' },
  armada: { label: 'Armada', short: 'aguardando retração', tone: 'info' },
  alvo: { label: 'Alvo atingido', short: 'alvo', tone: 'ok' },
  stop: { label: 'Stop atingido', short: 'stop', tone: 'bad' },
  tempo: { label: 'Encerrada por tempo', short: 'tempo', tone: 'muted' },
  expirada: { label: 'Expirada', short: 'expirada', tone: 'muted' },
  invalidada: { label: 'Invalidada', short: 'invalidada', tone: 'muted' },
  descartada: { label: 'Descartada', short: 'descartada', tone: 'muted' },
  sem_m5: { label: 'Sem dados M5', short: 'sem M5', tone: 'muted' },
};
export const ACTIVE = ['confirmada', 'na_zona', 'armada'];
export const SIDE = { long: 'COMPRA', short: 'VENDA' };
const KZ = { asia_kz: 'Ásia', london_kz: 'Londres', ny_am_kz: 'NY-AM', ny_pm_kz: 'NY-PM' };
export const killzoneName = k => KZ[k] || k || '';

export function digitsOf(idea, fallbackPrice) {
  // Real precision beats the heuristic: the focused idea's digits, then an
  // explicit integer passed as fallbackPrice (the chart payload's `digits`),
  // and only then the price-magnitude guess.
  if (idea && Number.isInteger(idea.digits)) return idea.digits;
  if (Number.isInteger(fallbackPrice) && fallbackPrice > 0 && fallbackPrice <= 10) return fallbackPrice;
  const v = Math.abs(Number(fallbackPrice));
  if (!Number.isFinite(v) || v === 0) return 5;
  return v >= 1000 ? 2 : v >= 10 ? 3 : v >= 1 ? 5 : 6;
}

export function price(v, digits = 5) {
  const n = Number(v);
  if (v == null || !Number.isFinite(n)) return '—';
  return n.toLocaleString('pt-BR', { minimumFractionDigits: digits, maximumFractionDigits: digits });
}

export const r = (v, signed = true) => {
  const n = Number(v);
  if (v == null || !Number.isFinite(n)) return '—';
  return `${signed && n > 0 ? '+' : ''}${n.toFixed(2).replace('.', ',')}R`;
};

export const pct = (v, d = 0) => (v == null || !Number.isFinite(Number(v)) ? '—' : `${(Number(v) * 100).toFixed(d).replace('.', ',')}%`);

export function local(utc, withDate = true) {
  if (!utc) return '—';
  const d = new Date(utc);
  if (Number.isNaN(d.getTime())) return '—';
  return withDate
    ? d.toLocaleString('pt-BR', { day: '2-digit', month: '2-digit', hour: '2-digit', minute: '2-digit' })
    : d.toLocaleTimeString('pt-BR', { hour: '2-digit', minute: '2-digit' });
}

export function relative(utc, now = Date.now()) {
  if (!utc) return '';
  const t = new Date(utc).getTime();
  if (!Number.isFinite(t)) return '';
  const minutes = Math.round((t - now) / 60000);
  const abs = Math.abs(minutes);
  const text = abs < 60 ? `${abs} min` : abs < 48 * 60 ? `${Math.floor(abs / 60)}h${String(abs % 60).padStart(2, '0')}` : `${Math.round(abs / 1440)} dias`;
  return minutes >= 0 ? `em ${text}` : `há ${text}`;
}

/** Server wall clock (naive ISO) -> real UTC epoch seconds. */
export function serverToEpoch(iso, offsetHours) {
  const m = /^(\d{4})-(\d{2})-(\d{2})[T ](\d{2}):(\d{2})(?::(\d{2}))?/.exec(String(iso || ''));
  if (!m) return null;
  return Math.floor(Date.UTC(+m[1], +m[2] - 1, +m[3], +m[4], +m[5], +(m[6] || 0)) / 1000 - Number(offsetHours || 0) * 3600);
}

export function probabilityText(p) {
  if (!p || p.p == null) return { main: 'Sem histórico suficiente', detail: 'O grupo desta ideia ainda não tem trades resolvidos.' };
  if (p.source === 'model') {
    const rank = p.gate_ready ? 'O modelo também separa ganhadores e decide as notificações.'
      : 'Calibrada, mas o melhor quinto por E[R] ainda perde fora da amostra: as notificações seguem o tier.';
    return {
      main: `${pct(p.p)} de chegar ao alvo antes do stop`,
      detail: `Probabilidade validada fora da amostra${p.bin_n ? ` (faixa observada ${pct(p.bin_observed)} em ${p.bin_n} ideias)` : ''}. ${rank}`,
      expR: p.exp_r,
    };
  }
  const ci = p.ci95 ? ` (IC 95% ${pct(p.ci95[0])}–${pct(p.ci95[1])})` : '';
  return {
    main: `${pct(p.p)} no histórico do grupo ${String(p.group || '').replace('|', ' · ').replace('*', 'todos')}`,
    detail: `${p.n} ideias resolvidas${ci}. Taxa do grupo, não do caso: o modelo ainda não passou na validação.`,
    expR: p.exp_r,
  };
}

const POOL_TEXT = { htf: 'liquidez diária/semanal', session: 'máxima/mínima de sessão', equal: 'topos/fundos iguais', external: 'extremo do período' };

/** Reasons for and against, from the features frozen at detection. */
export function prosCons(idea) {
  const f = idea.features || {};
  const pros = [], cons = [];
  if (f.htf_bias_source === 'htf') pros.push('Viés do H4 a favor');
  else cons.push('Sem viés do H4: usa a tendência do próprio timeframe');
  if (idea.sweep?.pool) {
    const text = `Sweep de ${idea.sweep.pool} (${POOL_TEXT[f.pool_class] || 'liquidez'})`;
    (f.pool_class === 'htf' || f.pool_class === 'session' ? pros : cons).push(text);
  }
  if (f.disp_fvg) pros.push(`Displacement ${Number(f.disp_atr || 0).toFixed(1).replace('.', ',')}× ATR com FVG`);
  else if (f.disp) cons.push('Displacement sem FVG');
  else cons.push('Sem displacement');
  if (f.in_ote) pros.push('Zona no OTE da perna (62–79%)');
  else cons.push('Zona só no desconto/prêmio, fora do OTE');
  if (f.killzone_at_mss) pros.push(`MSS na killzone ${killzoneName(f.killzone_at_mss)}`);
  else cons.push('MSS fora de killzone');
  if (f.edgefinder === 'aligned') pros.push('EdgeFinder a favor');
  else if (f.edgefinder === 'against') cons.push('EdgeFinder contra');
  if ((idea.confluent || []).length) pros.push(`${idea.confluent.length} setup(s) sobrepostos (${[...new Set(idea.confluent.map(c => c.timeframe))].join(', ')})`);
  if (Number(f.rr) > 4) cons.push(`Alvo distante (${Number(f.rr).toFixed(1).replace('.', ',')}R): a taxa de acerto cai com a distância`);
  if (f.target_class === 'external') cons.push('Alvo é o extremo da janela, não uma liquidez nomeada');
  if (Number(f.targets_before) > 0) cons.push(`${f.targets_before} liquidez(es) mais perto que o alvo, abaixo de 1,5R`);
  if (f.news_minutes != null) cons.push(`Notícia de alto impacto a ${f.news_minutes} min`);
  return { pros, cons };
}

export function stateLine(idea, now = Date.now(), withLeft = true) {
  const live = idea.live || {};
  const left = withLeft && idea.deadline?.remaining_label ? ` · restam ${idea.deadline.remaining_label}` : '';
  if (idea.state === 'armada') {
    const away = live.from_entry_r != null ? `preço a ${Math.abs(live.from_entry_r).toFixed(2).replace('.', ',')}R da zona` : 'aguardando retração';
    return `${away}${left}`;
  }
  if (idea.state === 'na_zona') return `aguardando fechamento M5 de confirmação${left}`;
  if (idea.state === 'confirmada') return `aberta ${live.open_r != null ? r(live.open_r) : ''} · entrada ${local(idea.events?.find(e => e.state === 'confirmada')?.at_utc, false)}${left}`;
  return idea.state_reason || STATE[idea.state]?.label || idea.state;
}
