import { useCallback, useEffect, useMemo, useState } from 'react';
import { api, Panel, Table, Badge } from '../lib.jsx';

/** Calendário da semana: todas as divulgações relevantes (mesma classificação
 *  de relevância dos banners/alertas) de segunda a sexta, agrupadas por dia. */

const TIER_LABEL = {
  us_tier1: 'EUA · alto impacto',
  us_tier2: 'EUA',
  global_tier1: 'Global · alto impacto',
  us_holiday: 'EUA · feriado (mercado fechado)',
};
const TIER_TONE = { us_tier1: 'bad', us_tier2: 'warn', global_tier1: 'warn', us_holiday: 'bad' };

const countdown = minutes => {
  if (minutes == null) return '';
  if (minutes <= 0) return 'saiu';
  if (minutes < 60) return `em ${minutes} min`;
  const h = Math.floor(minutes / 60), m = minutes % 60;
  if (minutes < 24 * 60) return m ? `em ${h}h${String(m).padStart(2, '0')}` : `em ${h}h`;
  return `em ${Math.floor(minutes / 1440)}d ${h % 24}h`;
};

/** "17/11/2026" -> "segunda-feira, 17/11" (pt-BR). */
const dayLabel = date => {
  const [dd, mm, yyyy] = String(date || '').split('/').map(Number);
  if (!dd || !mm || !yyyy) return String(date || '');
  const weekday = new Date(yyyy, mm - 1, dd).toLocaleDateString('pt-BR', { weekday: 'long' });
  return `${weekday}, ${String(dd).padStart(2, '0')}/${String(mm).padStart(2, '0')}`;
};

export default function NewsCalendar() {
  const [items, setItems] = useState(null);
  const [meta, setMeta] = useState(null);
  const [err, setErr] = useState('');
  const [tierFilter, setTierFilter] = useState('all');

  const load = useCallback(async () => {
    try {
      const data = await api('/api/calendar/week-briefing');
      setItems(data.items || []);
      setMeta(data);
      setErr('');
    } catch (e) {
      setErr(e.message || 'Falha ao carregar o calendário');
    }
  }, []);

  useEffect(() => {
    load();
    const id = setInterval(load, 60000);
    return () => clearInterval(id);
  }, [load]);

  const filtered = useMemo(
    () => (items || []).filter(e => tierFilter === 'all' || e.tier === tierFilter),
    [items, tierFilter],
  );

  const days = useMemo(() => {
    const grouped = new Map();
    for (const e of filtered) {
      if (!grouped.has(e.date)) grouped.set(e.date, []);
      grouped.get(e.date).push(e);
    }
    return [...grouped.entries()];
  }, [filtered]);

  const next = useMemo(() => (items || []).find(e => e.minutes >= 0) || null, [items]);

  return (
    <div className="calendar-page">
      {err && <div className="error" role="alert">{err}</div>}

      <Panel title="Calendário da semana — notícias que movem o mercado" className="full"
        action={<>
          <label className="calendar-filter">
            <span>Impacto</span>
            <select value={tierFilter} onChange={event => setTierFilter(event.target.value)}>
              <option value="all">Todos os relevantes</option>
              <option value="us_tier1">EUA · alto impacto</option>
              <option value="us_tier2">EUA (rotina)</option>
              <option value="global_tier1">Global · alto impacto</option>
              <option value="us_holiday">EUA · feriado (mercado fechado)</option>
            </select>
          </label>
          <button className="btn small" onClick={load}>↻ Atualizar</button>
        </>}>
        <p className="helper">
          {items == null
            ? 'Carregando…'
            : `${items.length} ${items.length === 1 ? 'divulgação relevante' : 'divulgações relevantes'} de segunda a sexta. Horários em Nova York. Apenas eventos classificados como relevantes para o mercado (payroll, FOMC, CPI, decisões de bancos centrais etc.).`}
          {next && <> Próxima: <b>{next.event}</b> ({TIER_LABEL[next.tier] || next.tier}) — {countdown(next.minutes)}.</>}
          {meta?.stale === true && <> <span className="muted">Cache do calendário indisponível no momento.</span></>}
          {meta?.provider && <> <span className="muted">Fonte: {meta.provider}{meta.fetched_at ? ` · atualizado ${meta.fetched_at}` : ''}.</span></>}
        </p>

        {items != null && days.length === 0 && (
          <div className="empty small">Nenhuma divulgação relevante encontrada para este filtro na semana.</div>
        )}

        {days.map(([date, events]) => (
          <section key={date} className="calendar-day">
            <h3>{dayLabel(date)} <span className="muted">· {events.length} {events.length === 1 ? 'evento' : 'eventos'}</span></h3>
            <Table
              h={['Hora (NY)', 'Evento', 'Moeda', 'Impacto', 'Status', 'Prévia', 'Anterior', 'Real']}
              r={events.map(e => [
                <b>{e.time}</b>,
                <span>{e.event}</span>,
                <span className="muted">{e.currency}</span>,
                <Badge tone={TIER_TONE[e.tier] || 'muted'}>{TIER_LABEL[e.tier] || e.tier}</Badge>,
                e.tier === 'us_holiday'
                  ? <Badge tone="bad">{e.minutes <= 0 ? 'fechado hoje' : `fechado ${countdown(e.minutes)}`}</Badge>
                  : e.minutes <= 0
                  ? <Badge tone="muted">saiu{e.actual ? ` · real ${e.actual}` : ''}</Badge>
                  : <Badge tone={e.tier === 'us_tier1' ? 'bad' : 'warn'}>{countdown(e.minutes)}</Badge>,
                <span>{e.forecast || '—'}</span>,
                <span className="muted">{e.previous || '—'}</span>,
                <span>{e.actual || '—'}</span>,
              ])}
            />
          </section>
        ))}
      </Panel>
    </div>
  );
}
