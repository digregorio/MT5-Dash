import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { api, money, num, pct, shortDate, Panel, Table, Badge, DivergentBars, CategoryBars, Heatmap, EquityLine } from '../lib.jsx';
import { ANALYSIS_PERIODS, periodDates, validDateRange } from './analysisPeriods.js';

const SESSION_LABEL = { asia: 'Ásia', london: 'Londres', overlap: 'Overlap L/NY', new_york: 'Nova York', off_hours: 'Fora de sessão', unknown: 'Desconhecida' };
const DIMENSION_LABEL = { asset: 'Ativo', entry_hour: 'Hora de entrada', exit_hour: 'Hora de saída', session: 'Sessão', killzone: 'Killzone', weekday: 'Dia da semana', direction: 'Direção', duration: 'Duração' };
const PERIOD_LABEL = { today: 'Hoje', week: 'Semana atual', month: 'Mês atual', year: 'Ano atual' };
const moneyIn = (value, currency) => /^[A-Z]{3}$/.test(currency || '')
  ? money(value, currency)
  : `${num(value)} ${currency || 'moeda não informada'}`;

/* ------------------------------------------------------------- P&L strip */
function PeriodStrip({ periods, currency, onOpenAi, busy }) {
  if (!periods) return null;
  return (
    <Panel title="Visão de calendário — histórico geral"
      action={<button type="button" className="ai-cta" onClick={onOpenAi} disabled={busy}>🤖 Análise de IA</button>}>
      <div className="period-strip">
        {Object.entries(PERIOD_LABEL).map(([key, label]) => {
          const p = periods[key] || {};
          const net = Number(p.net_profit || 0);
          return (
            <div key={key} className={`period-card ${net > 0 ? 'is-win' : net < 0 ? 'is-loss' : ''}`}>
              <small>{label}</small>
              <strong className={net > 0 ? 'positive' : net < 0 ? 'negative' : ''}>{p.mixed_currencies ? 'Várias moedas' : money(net, currency)}</strong>
              <span className="muted">{p.trades ?? 0} trade(s) · win rate {p.win_rate != null ? pct(p.win_rate) : '—'}</span>
              {(p.by_currency || []).map(row => <small key={row.currency} className="muted">{row.currency}: <b className={Number(row.net_profit) > 0 ? 'positive' : Number(row.net_profit) < 0 ? 'negative' : ''}>{moneyIn(row.net_profit, row.currency)}</b> · {row.trades} trade(s)</small>)}
            </div>
          );
        })}
      </div>
      <p className="helper">Histórico geral, independente dos filtros abaixo. Semana começa na segunda-feira; mês no dia 1; ano em 1/1. Datas de saída do trade no MT5.</p>
    </Panel>
  );
}

/* --------------------------------------------------- best / worst assets */
function AssetExtremes({ byAsset, currency }) {
  const ranked = [...(byAsset || [])].filter(a => Number(a.trades || 0) > 0).sort((a, b) => Number(b.net_profit || 0) - Number(a.net_profit || 0));
  const best = ranked.filter(a => Number(a.net_profit) > 0).slice(0, 5);
  const worst = ranked.filter(a => Number(a.net_profit) < 0).reverse().slice(0, 5);
  if (!ranked.length) return null;
  const rows = (list, tone) => list.map(a => (
    <div key={a.asset} className={`asset-row ${tone}`}>
      <b>{a.asset}</b>
      <span className="asset-bar"><i style={{ width: `${Math.min(100, Math.abs(Number(a.net_profit)) / Math.max(...ranked.map(r => Math.abs(Number(r.net_profit)) || 1)) * 100)}%` }} /></span>
      <b className={Number(a.net_profit) >= 0 ? 'positive' : 'negative'}>{money(a.net_profit, currency)}</b>
      <small className="muted">{a.trades} trades · {pct(a.win_rate)}</small>
    </div>
  ));
  return (
    <div className="dashboard-grid">
      <Panel title="🏆 Ativos que mais trazem resultado">
        {best.length ? rows(best, 'win') : <div className="empty small">Nenhum ativo com resultado positivo no recorte.</div>}
      </Panel>
      <Panel title="🔻 Ativos que mais sangram">
        {worst.length ? rows(worst, 'loss') : <div className="empty small">Nenhum ativo com resultado negativo no recorte.</div>}
      </Panel>
    </div>
  );
}

/* ------------------------------------------------------------ AI insight */
const AI_PERIODS = [[30, 'Últimos 30 dias'], [90, 'Últimos 90 dias'], [180, 'Últimos 6 meses'], [365, 'Últimos 12 meses']];

function AiInsightModal({ open, onClose, currency }) {
  const [days, setDays] = useState(30);
  const [loading, setLoading] = useState(false);
  const [data, setData] = useState(null);
  const [error, setError] = useState('');

  const run = useCallback(async (force = false) => {
    setLoading(true); setError('');
    try {
      const r = await api(`/api/trade-analytics/ai-insights?days=${days}${force ? '&force=true' : ''}`, { method: 'POST' });
      setData(r);
    } catch (e) { setError(e.message); } finally { setLoading(false); }
  }, [days]);

  useEffect(() => { if (open && !data) run(false); }, [open]); // eslint-disable-line react-hooks/exhaustive-deps

  if (!open) return null;
  const i = data?.insights || {};
  return (
    <div className="econ-modal-backdrop" onClick={onClose}>
      <div className="econ-modal ai-modal" onClick={e => e.stopPropagation()} role="dialog" aria-modal="true" aria-label="Análise de IA">
        <header className="econ-modal-head">
          <h3>🤖 Análise de IA do histórico</h3>
          <button type="button" className="econ-modal-close" onClick={onClose} aria-label="Fechar">✕</button>
        </header>
        <div className="ai-controls">
          <label><span>Período</span>
            <select value={days} onChange={e => { setDays(Number(e.target.value)); setData(null); }}>
              {AI_PERIODS.map(([v, l]) => <option key={v} value={v}>{l}</option>)}
            </select>
          </label>
          <button type="button" onClick={() => run(false)} disabled={loading}>Reavaliar</button>
          <button type="button" onClick={() => run(true)} disabled={loading}>Regenerar (nova análise)</button>
          {data && <small className="muted">gerado {data.generated_at?.replace('T', ' ')?.slice(0, 16)} · modelo {data.model} · {data.period?.trades} trades · {data.period?.date_from} → {data.period?.date_to}{data.cached ? ' · em cache' : ''}</small>}
        </div>
        {loading && <div className="toast-inline" role="status">Analisando o histórico com IA… leva até um minuto. A página segue utilizável.</div>}
        {error && <div className="error" role="alert">{error}</div>}
        {data?.insights && <>
          <p className="ai-overview">{i.overview}</p>
          {(i.highlights || []).length > 0 && <div className="ai-highlights">
            {i.highlights.map((h, idx) => <div className="ai-highlight" key={idx}><b>{h.title}</b><span>{h.detail}</span></div>)}
          </div>}
          <div className="dashboard-grid">
            <Panel title="O que está funcionando"><ul className="ai-list">{(i.patterns_win || []).map((t, idx) => <li key={idx} className="positive">✓ {t}</li>)}{(i.patterns_win || []).length === 0 && <li className="muted">—</li>}</ul></Panel>
            <Panel title="O que está custando dinheiro"><ul className="ai-list">{(i.patterns_loss || []).map((t, idx) => <li key={idx} className="negative">✗ {t}</li>)}{(i.patterns_loss || []).length === 0 && <li className="muted">—</li>}</ul></Panel>
          </div>
          {(i.risks || []).length > 0 && <Panel title="Riscos detectados"><ul className="ai-list">{i.risks.map((t, idx) => <li key={idx}>⚠ {t}</li>)}</ul></Panel>}
          {(i.actions || []).length > 0 && <Panel title="Ações recomendadas"><ol className="ai-list ai-actions">{i.actions.map((t, idx) => <li key={idx}>{t}</li>)}</ol></Panel>}
          <p className="helper">Valores em {currency}. A análise usa apenas os agregados do recorte — nenhum dado sai do seu servidor além do resumo estatístico enviado ao provedor de IA.</p>
        </>}
      </div>
    </div>
  );
}

export default function Analysis({ health, busy }) {
  const [filters, setFilters] = useState(() => ({ broker: '', account_key: '', asset: '', session: '', direction: '', ...periodDates('30d') }));
  const [period, setPeriod] = useState('30d');
  const [options, setOptions] = useState(null);
  const [result, setResult] = useState(null);
  const [periods, setPeriods] = useState(null);
  const [error, setError] = useState('');
  const [loading, setLoading] = useState(false);
  const [message, setMessage] = useState('');
  const [aiOpen, setAiOpen] = useState(false);
  const requestId = useRef(0);
  const pendingTimer = useRef(null);
  const currentQuery = useRef('');

  const query = useMemo(() => Object.entries(filters).filter(([, v]) => v).map(([k, v]) => `${k}=${encodeURIComponent(v)}`).join('&'), [filters]);
  currentQuery.current = query;
  const validRange = validDateRange(filters.date_from, filters.date_to);
  const report = result?.query === query ? result.report : null;
  const trades = result?.query === query ? result.trades : [];

  const load = useCallback(async (signal) => {
    // Never let a callback for an older selection publish a result.
    if (currentQuery.current !== query || !validRange || signal?.aborted) return;
    clearTimeout(pendingTimer.current);
    const id = ++requestId.current;
    const isCurrent = () => id === requestId.current && currentQuery.current === query && !signal?.aborted;
    setLoading(true); setError('');
    try {
      const [f, a, t, p] = await Promise.all([
        api('/api/trade-analytics/filters', { signal }),
        api(`/api/trade-analytics?${query}`, { signal }),
        api(`/api/trade-history?limit=100&${query}`, { signal }),
        api('/api/trade-analytics/periods', { signal }),
      ]);
      if (!isCurrent()) return;
      setOptions(f); setResult({ query, report: a, trades: t.items || [] }); setPeriods(p);
    } catch (e) {
      if (isCurrent() && e.name !== 'AbortError') setError(e.message);
    } finally { if (isCurrent()) setLoading(false); }
  }, [query, validRange]);
  const latestLoad = useRef(load);
  latestLoad.current = load;

  useEffect(() => {
    setError('');
    if (!validRange) { setLoading(false); return; }
    setLoading(true);
    const c = new AbortController();
    pendingTimer.current = setTimeout(() => load(c.signal), 250);
    return () => { clearTimeout(pendingTimer.current); c.abort(); ++requestId.current; };
  }, [load, validRange]);

  const [syncing, setSyncing] = useState(null);
  const sync = async () => {
    setMessage(''); setError('');
    if (!window.confirm('Sincronizar o histórico de trades do MT5 (leitura)? O job roda no worker sem travar a página.')) return;
    try {
      const q = await api('/api/trade-history/sync?days=3650', { method: 'POST' });
      setSyncing({ job_id: q.job_id, started: Date.now() });
      setMessage(`Sync enfileirado (${q.job_id.slice(0, 8)}…). Consultando o worker…`);
      for (let i = 0; i < 40; i++) {
        await new Promise(r => setTimeout(r, 3000));
        try {
          const st = await api(`/api/trade-history/sync/${q.job_id}`);
          if (st.status === 'completed') {
            const r = st.result || {};
            setMessage(`Histórico sincronizado: ${r.trades_imported ?? '?'} trades (${r.deals_seen ?? '?'} deals).`);
            setSyncing(null); await latestLoad.current(undefined); return;
          }
        } catch (e) { setSyncing({ job_id: q.job_id, started: Date.now(), note: e.message }); }
      }
      setMessage('Sync ainda pendente no worker — tente Atualizar em instantes.');
    } catch (e) { setError(e.message); } finally { setSyncing(null); }
  };
  const exportContract = async () => {
    try { const r = await api('/api/trade-history/export', { method: 'POST' }); setMessage(`Contrato exportado: ${r.exported}`); } catch (e) { setError(e.message); }
  };

  const updateFilters = patch => {
    if (Object.entries(patch).every(([key, value]) => filters[key] === value)) return;
    ++requestId.current;
    setError('');
    setFilters(x => ({ ...x, ...patch }));
  };
  const set = (k, v) => {
    if (k === 'date_from' || k === 'date_to') setPeriod('custom');
    updateFilters({ [k]: v });
  };
  const selectPeriod = key => {
    setPeriod(key);
    if (key !== 'custom') updateFilters(periodDates(key));
  };
  const currency = options?.accounts?.find(a => a.account_key === filters.account_key)?.currency || report?.coverage?.currency || options?.accounts?.[0]?.currency || 'USD';
  const s = report?.summary || {};
  const sync_ = report?.coverage?.sync || options?.sync || {};

  return <div className="trade-analysis">
    <Panel title="Fonte de dados" action={<div className="actions"><button type="button" onClick={sync} disabled={syncing || busy || !health?.commands_enabled} title={health?.commands_enabled ? 'Comando de leitura executado pelo worker MT5' : 'Comandos desativados no servidor'}>Sincronizar histórico MT5</button><button type="button" onClick={exportContract} disabled={busy}>Exportar trade_history.v1.json</button><button type="button" onClick={() => load(undefined)} disabled={loading || !validRange}>Atualizar</button></div>}>
      <div className="facts">
        <span>Sync <Badge tone={sync_.status === 'ok' ? 'ok' : sync_.status === 'error' ? 'bad' : 'muted'}>{sync_.status || 'nunca'}</Badge></span>
        <span>Cobertura <b>{sync_.coverage?.first_exit ? `${shortDate(sync_.coverage.first_exit)} → ${shortDate(sync_.coverage.last_exit)}` : '—'}</b></span>
        <span>Trades no histórico <b>{sync_.trades_imported ?? '—'}</b></span>
        {sync_.error && <span className="negative">{sync_.error}</span>}
      </div>
      {syncing && <div className="toast-inline" role="status">Sincronizando… job {syncing.job_id.slice(0, 8)} · a página segue utilizável.</div>}{message && <div className="toast-inline">{message}</div>}
      {error && <div className="error" role="alert">{error}</div>}
    </Panel>

    <PeriodStrip periods={periods} currency={currency} onOpenAi={() => setAiOpen(true)} busy={busy} />
    <AiInsightModal open={aiOpen} onClose={() => setAiOpen(false)} currency={currency} />

    <Panel title="Período e filtros da análise" className="analysis-filters">
      <div className="analysis-periods" role="group" aria-label="Atalhos de período">
        {ANALYSIS_PERIODS.map(([key, label]) => <button key={key} type="button" className={period === key ? 'active' : ''} aria-pressed={period === key} onClick={() => selectPeriod(key)}>{label}</button>)}
      </div>
      <div className="filters">
        <label><span>Corretora</span><select value={filters.broker} onChange={e => set('broker', e.target.value)}><option value="">Todas</option>{(options?.brokers || []).map(b => <option key={b} value={b}>{b}</option>)}</select></label>
        <label><span>Conta</span><select value={filters.account_key} onChange={e => set('account_key', e.target.value)}><option value="">Todas</option>{(options?.accounts || []).map(a => <option key={a.account_key} value={a.account_key}>{a.broker} · {a.login} ({a.currency})</option>)}</select></label>
        <label><span>Ativo (canônico)</span><select value={filters.asset} onChange={e => set('asset', e.target.value)}><option value="">Todos</option>{(options?.assets || []).map(a => <option key={a} value={a}>{a}</option>)}</select></label>
        <label><span>Sessão de entrada</span><select value={filters.session} onChange={e => set('session', e.target.value)}><option value="">Todas</option>{(options?.sessions || []).map(x => <option key={x} value={x}>{SESSION_LABEL[x] || x}</option>)}</select></label>
        <label><span>Direção</span><select value={filters.direction} onChange={e => set('direction', e.target.value)}><option value="">Ambas</option><option value="buy">Buy</option><option value="sell">Sell</option></select></label>
        <label><span>De</span><input type="date" value={filters.date_from} aria-invalid={!validRange} aria-describedby={!validRange ? 'analysis-date-error' : undefined} onChange={e => set('date_from', e.target.value)} /></label>
        <label><span>Até</span><input type="date" value={filters.date_to} aria-invalid={!validRange} aria-describedby={!validRange ? 'analysis-date-error' : undefined} onChange={e => set('date_to', e.target.value)} /></label>
      </div>
      {!validRange && <div id="analysis-date-error" className="error" role="alert">A data inicial deve ser anterior ou igual à data final.</div>}
      <p className="helper">Os filtros se aplicam ao gráfico, aos indicadores e à lista de trades. Períodos em dias incluem hoje; datas de saída no servidor MT5.</p>
    </Panel>

    <Panel title="Evolução do resultado no período" className="analysis-evolution" action={<label className="analysis-chart-period"><span>Período</span><select aria-label="Período do gráfico" value={period} onChange={e => selectPeriod(e.target.value)}>{ANALYSIS_PERIODS.map(([key, label]) => <option key={key} value={key}>{label}</option>)}</select></label>}>
      <div className="analysis-result">
        <div><small>Intervalo selecionado</small><span><time dateTime={filters.date_from || undefined}>{filters.date_from ? filters.date_from.split('-').reverse().join('/') : 'Início do histórico'}</time> → <time dateTime={filters.date_to || undefined}>{filters.date_to ? filters.date_to.split('-').reverse().join('/') : 'Último trade'}</time></span></div>
        {report?.status === 'ready' && <div><small>Resultado líquido · {currency}</small><strong className={Number(s.net_profit) >= 0 ? 'positive' : 'negative'}>{moneyIn(s.net_profit, currency)}</strong></div>}
      </div>
      {loading && validRange && <div className="toast-inline" role="status">Carregando análise do período…</div>}
      {!validRange && <div className="empty small">Ajuste as datas para visualizar a evolução.</div>}
      {validRange && !loading && !report && <div className="empty small">Não foi possível carregar o período. Use Atualizar para tentar novamente.</div>}
      {report?.status === 'ready' && <EquityLine points={report.equity_curve} currency={currency} dateFrom={filters.date_from} dateTo={filters.date_to} />}
      {report?.status === 'empty' && <div className="empty small">Nenhum trade fechado no recorte. Ajuste o período ou os filtros.</div>}
      {report?.status === 'mixed_currency' && <div className="warning">Sem curva consolidada: o período contém moedas diferentes. Selecione uma conta ou consulte o resultado separado por moeda abaixo.</div>}
      <p className="helper">Resultado dos trades fechados; não representa o saldo da conta.</p>
    </Panel>

    {report?.status === 'mixed_currency' && <Panel title="Resultado separado por moeda">
      <div className="warning">O recorte contém {report.coverage.currencies.join(', ')}. Valores em moedas diferentes não são somados sem conversão cambial. Selecione uma conta/corretora para habilitar os demais indicadores.</div>
      <div className="facts"><span>Trades <b>{s.trades}</b></span><span>Win rate <b>{pct(s.win_rate)}</b></span><span>Duplicidades removidas <b>{report.coverage.duplicates_removed}</b></span></div>
      <Table h={['Moeda', 'Trades', 'Resultado líquido', 'Win rate', 'Profit factor']} r={(report.by_currency || []).map(row => [row.currency, row.trades, moneyIn(row.net_profit, row.currency), pct(row.win_rate), row.profit_factor === null ? '∞' : num(row.profit_factor)])} />
    </Panel>}

    {report?.status === 'ready' && <>
      {report.coverage?.small_sample && <div className="warning">Amostra pequena ({s.trades} trades): estatísticas abaixo não são evidência de edge. Mínimo sugerido: 20 por recorte.</div>}
      <Panel title="Resumo do recorte (filtros aplicados)">
        <div className="metrics metrics-6">
          {[['Trades', s.trades], ['Win rate', pct(s.win_rate)], ['Resultado líquido', money(s.net_profit, currency)], ['Expectância por trade', money(s.expectancy, currency)], ['Profit factor', s.profit_factor === null ? '∞' : num(s.profit_factor)], ['Drawdown máximo', money(s.max_drawdown, currency)],
            ['Média de ganho', money(s.average_win, currency)], ['Média de perda', money(s.average_loss, currency)], ['Payoff (ganho/perda)', num(s.payoff_ratio)], ['Melhor trade', money(s.best_trade, currency)], ['Pior trade', money(s.worst_trade, currency)], ['Sequências', `${s.max_consecutive_wins} ganhos / ${s.max_consecutive_losses} perdas`]]
            .map(([k, v]) => <div className="metric" key={k}><small>{k}</small><strong>{v}</strong></div>)}
        </div>
        <div className="facts"><span>Contas <b>{report.coverage.accounts.length}</b></span><span>Corretoras <b>{report.coverage.brokers.join(', ') || '—'}</b></span><span>Ativos <b>{report.coverage.assets.length}</b></span>{report.coverage.multi_account_assets.length > 0 && <span>Consolidados entre contas <b>{report.coverage.multi_account_assets.join(', ')}</b></span>}</div>
      </Panel>

      <AssetExtremes byAsset={report.by_asset} currency={currency} />

      <div className="dashboard-grid">
        <section>
          <Panel title="Onde está o edge (expectância positiva, n ≥ 5)"><Table h={['Dimensão', 'Valor', 'Expectância', 'Resultado', 'Win rate', 'PF', 'n']} empty="Nenhum recorte com amostra suficiente"
            r={report.edge_candidates.map(c => [DIMENSION_LABEL[c.dimension] || c.dimension, c.dimension === 'session' ? SESSION_LABEL[c.value] || c.value : c.value, <b className="positive">{money(c.expectancy, currency)}</b>, money(c.net_profit, currency), pct(c.win_rate), c.profit_factor === null ? '∞' : num(c.profit_factor), <span>{c.sample_size}{c.small_sample ? ' ⚠' : ''}</span>])} /></Panel>
        </section>
        <section>
          <Panel title="Maiores erros (clusters de perda, n ≥ 5)"><Table h={['Dimensão', 'Valor', 'Resultado', 'Expectância', 'Win rate', 'n']} empty="Nenhum cluster de perda com amostra suficiente"
            r={report.loss_clusters.map(c => [DIMENSION_LABEL[c.dimension] || c.dimension, c.dimension === 'session' ? SESSION_LABEL[c.value] || c.value : c.value, <b className="negative">{money(c.net_profit, currency)}</b>, money(c.expectancy, currency), pct(c.win_rate), <span>{c.sample_size}{c.small_sample ? ' ⚠' : ''}</span>])} /></Panel>
        </section>
      </div>

      <div className="dashboard-grid">
        <section>
          <Panel title="Ganho × perda por ativo (canônico)"><DivergentBars rows={report.by_asset} labelKey="asset" currency={currency} /></Panel>
          <Panel title="P/L por hora de entrada (hora do servidor MT5)"><CategoryBars rows={report.by_entry_hour} labelKey="entry_hour" currency={currency} /></Panel>
          <Panel title="P/L por hora de saída"><CategoryBars rows={report.by_exit_hour} labelKey="exit_hour" currency={currency} /></Panel>
        </section>
        <section>
          <Panel title="Por sessão de entrada"><CategoryBars rows={report.by_session.map(r => ({ ...r, session: SESSION_LABEL[r.session] || r.session }))} labelKey="session" currency={currency} /></Panel>
          <Panel title="Por killzone ICT"><CategoryBars rows={report.by_killzone} labelKey="killzone" currency={currency} /></Panel>
          <Panel title="Por dia da semana"><CategoryBars rows={report.by_weekday} labelKey="weekday" currency={currency} /></Panel>
        </section>
      </div>

      <Panel title="Heatmap hora de entrada × dia da semana"><Heatmap cells={report.heatmap} currency={currency} /></Panel>

      <div className="dashboard-grid">
        <section>
          <Panel title="Por conta / corretora"><DivergentBars rows={report.by_account} labelKey="account" currency={currency} /></Panel>
          <Panel title="Símbolo da corretora → canônico"><Table h={['Corretora:símbolo', 'Trades', 'Resultado', 'Win rate']} r={report.by_broker_symbol.map(r => [r.broker_symbol, r.trades, money(r.net_profit, currency), pct(r.win_rate)])} /></Panel>
        </section>
        <section>
          <Panel title="Direção"><DivergentBars rows={report.by_direction} labelKey="direction" currency={currency} /></Panel>
          <Panel title="Tempo em posição"><CategoryBars rows={report.by_duration} labelKey="duration" currency={currency} /></Panel>
          <Panel title="Resultado por mês (saída)"><CategoryBars rows={report.by_month} labelKey="month" currency={currency} /></Panel>
        </section>
      </div>
    </>}

    <Panel title={`Trades históricos (${trades.length} mais recentes no recorte)`}>
      <Table h={['Saída', 'Conta', 'Símbolo', 'Canônico', 'Dir.', 'Sessão', 'Entrada', 'Saída', 'Vol.', 'Líquido', 'Resultado']} empty="Nenhum trade histórico. Use “Sincronizar histórico MT5”."
        r={trades.map(t => [shortDate(t.exit_time), `${t.account?.broker || '—'} ${t.account?.login || ''}`, t.broker_symbol, t.canonical_symbol, t.direction, SESSION_LABEL[t.entry_session] || t.entry_session || '—', num(t.entry_price, 5), num(t.exit_price, 5), num(t.volume), <b className={Number(t.net_profit) >= 0 ? 'positive' : 'negative'}>{money(t.net_profit, t.account?.currency || currency)}</b>, <Badge tone={t.outcome === 'WIN' ? 'ok' : t.outcome === 'LOSS' ? 'bad' : 'muted'}>{t.outcome}</Badge>])} />
    </Panel>
  </div>;
}
