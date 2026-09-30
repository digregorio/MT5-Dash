import React, { useCallback, useEffect, useMemo, useState } from 'react';
import { api, money, num, pct, shortDate, Panel, Table, Badge, DivergentBars, CategoryBars, Heatmap, EquityLine } from '../lib.jsx';

const SESSION_LABEL = { asia: 'Ásia', london: 'Londres', overlap: 'Overlap L/NY', new_york: 'Nova York', off_hours: 'Fora de sessão', unknown: 'Desconhecida' };
const DIMENSION_LABEL = { asset: 'Ativo', entry_hour: 'Hora de entrada', exit_hour: 'Hora de saída', session: 'Sessão', killzone: 'Killzone', weekday: 'Dia da semana', direction: 'Direção', duration: 'Duração' };

export default function Analysis({ health, busy }) {
  const [filters, setFilters] = useState({ broker: '', account_key: '', asset: '', session: '', direction: '', date_from: '', date_to: '' });
  const [options, setOptions] = useState(null);
  const [report, setReport] = useState(null);
  const [trades, setTrades] = useState([]);
  const [error, setError] = useState('');
  const [loading, setLoading] = useState(false);
  const [message, setMessage] = useState('');

  const query = useMemo(() => Object.entries(filters).filter(([, v]) => v).map(([k, v]) => `${k}=${encodeURIComponent(v)}`).join('&'), [filters]);

  const load = useCallback(async (signal) => {
    setLoading(true); setError('');
    try {
      const [f, a, t] = await Promise.all([api('/api/trade-analytics/filters', { signal }), api(`/api/trade-analytics?${query}`, { signal }), api(`/api/trade-history?limit=100&${query}`, { signal })]);
      setOptions(f); setReport(a); setTrades(t.items || []);
    } catch (e) { if (e.name !== 'AbortError') setError(e.message); } finally { setLoading(false); }
  }, [query]);

  useEffect(() => {
    const c = new AbortController();
    const h = setTimeout(() => load(c.signal), 400);
    return () => { clearTimeout(h); c.abort(); };
  }, [load]);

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
            setSyncing(null); await load(undefined); return;
          }
        } catch (e) { setSyncing({ job_id: q.job_id, started: Date.now(), note: e.message }); }
      }
      setMessage('Sync ainda pendente no worker — tente Atualizar em instantes.');
    } catch (e) { setError(e.message); } finally { setSyncing(null); }
  };
  const exportContract = async () => {
    try { const r = await api('/api/trade-history/export', { method: 'POST' }); setMessage(`Contrato exportado: ${r.exported}`); } catch (e) { setError(e.message); }
  };

  const set = (k, v) => setFilters(x => ({ ...x, [k]: v }));
  const currency = options?.accounts?.find(a => a.account_key === filters.account_key)?.currency || options?.accounts?.[0]?.currency || 'USD';
  const s = report?.summary || {};
  const sync_ = report?.coverage?.sync || options?.sync || {};

  return <>
    <Panel title="Fonte de dados" action={<div className="actions"><button type="button" onClick={sync} disabled={syncing || busy || !health?.commands_enabled} title={health?.commands_enabled ? 'Comando de leitura executado pelo worker MT5' : 'Comandos desativados no servidor'}>Sincronizar histórico MT5</button><button type="button" onClick={exportContract} disabled={busy}>Exportar trade_history.v1.json</button><button type="button" onClick={load} disabled={loading}>Atualizar</button></div>}>
      <div className="facts">
        <span>Sync <Badge tone={sync_.status === 'ok' ? 'ok' : sync_.status === 'error' ? 'bad' : 'muted'}>{sync_.status || 'nunca'}</Badge></span>
        <span>Conta do último sync <b>{sync_.account?.account_key || '—'}</b></span>
        <span>Cobertura <b>{sync_.coverage?.first_exit ? `${shortDate(sync_.coverage.first_exit)} → ${shortDate(sync_.coverage.last_exit)}` : '—'}</b></span>
        <span>Deals lidos <b>{sync_.deals_seen ?? '—'}</b> · trades <b>{sync_.trades_imported ?? '—'}</b></span>
        <span>Offset servidor <b>{sync_.server_utc_offset_hours != null ? `UTC${sync_.server_utc_offset_hours >= 0 ? '+' : ''}${sync_.server_utc_offset_hours}` : '—'}</b></span>
        <span>Aliases <Badge tone={options?.aliases?.source === 'shared_contract' ? 'ok' : 'muted'}>{options?.aliases?.source || '—'} · {options?.aliases?.canonical_count ?? 0} canônicos</Badge></span>
        {sync_.error && <span className="negative">{sync_.error}</span>}
      </div>
      {syncing && <div className="toast-inline" role="status">Sincronizando… job {syncing.job_id.slice(0, 8)} · a página segue utilizável.</div>}{message && <div className="toast-inline">{message}</div>}
      {error && <div className="error" role="alert">{error}</div>}
      <div className="filters">
        <label><span>Corretora</span><select value={filters.broker} onChange={e => set('broker', e.target.value)}><option value="">Todas</option>{(options?.brokers || []).map(b => <option key={b} value={b}>{b}</option>)}</select></label>
        <label><span>Conta</span><select value={filters.account_key} onChange={e => set('account_key', e.target.value)}><option value="">Todas</option>{(options?.accounts || []).map(a => <option key={a.account_key} value={a.account_key}>{a.broker} · {a.login} ({a.currency})</option>)}</select></label>
        <label><span>Ativo (canônico)</span><select value={filters.asset} onChange={e => set('asset', e.target.value)}><option value="">Todos</option>{(options?.assets || []).map(a => <option key={a} value={a}>{a}</option>)}</select></label>
        <label><span>Sessão de entrada</span><select value={filters.session} onChange={e => set('session', e.target.value)}><option value="">Todas</option>{(options?.sessions || []).map(x => <option key={x} value={x}>{SESSION_LABEL[x] || x}</option>)}</select></label>
        <label><span>Direção</span><select value={filters.direction} onChange={e => set('direction', e.target.value)}><option value="">Ambas</option><option value="buy">Buy</option><option value="sell">Sell</option></select></label>
        <label><span>De</span><input type="date" value={filters.date_from} onChange={e => set('date_from', e.target.value)} /></label>
        <label><span>Até</span><input type="date" value={filters.date_to} onChange={e => set('date_to', e.target.value)} /></label>
      </div>
    </Panel>

    {report?.status === 'empty' && <div className="empty">Nenhum trade fechado no recorte. Sincronize o histórico do MT5 ou ajuste os filtros.</div>}

    {report?.status === 'ready' && <>
      {report.coverage?.small_sample && <div className="warning">Amostra pequena ({s.trades} trades): estatísticas abaixo não são evidência de edge. Mínimo sugerido: 20 por recorte.</div>}
      <div className="metrics metrics-6">
        {[['Trades', s.trades], ['Win rate', pct(s.win_rate)], ['Resultado líquido', money(s.net_profit, currency)], ['Expectância', money(s.expectancy, currency)], ['Profit factor', s.profit_factor === null ? '∞' : num(s.profit_factor)], ['Max drawdown', money(s.max_drawdown, currency)],
          ['Média gain', money(s.average_win, currency)], ['Média loss', money(s.average_loss, currency)], ['Payoff', num(s.payoff_ratio)], ['Melhor', money(s.best_trade, currency)], ['Pior', money(s.worst_trade, currency)], ['Sequências', `${s.max_consecutive_wins}W / ${s.max_consecutive_losses}L`]]
          .map(([k, v]) => <div className="metric" key={k}><small>{k}</small><strong>{v}</strong></div>)}
      </div>
      <div className="facts"><span>Contas <b>{report.coverage.accounts.length}</b></span><span>Corretoras <b>{report.coverage.brokers.join(', ') || '—'}</b></span><span>Ativos <b>{report.coverage.assets.length}</b></span>{report.coverage.multi_account_assets.length > 0 && <span>Consolidados entre contas <b>{report.coverage.multi_account_assets.join(', ')}</b></span>}</div>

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

      <Panel title="Curva acumulada e drawdown (por saída)"><EquityLine points={report.equity_curve} currency={currency} /></Panel>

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
          <Panel title="Por mês (saída)"><CategoryBars rows={report.by_month} labelKey="month" currency={currency} /></Panel>
        </section>
      </div>
    </>}

    <Panel title={`Trades históricos (${trades.length} mais recentes no recorte)`}>
      <Table h={['Saída', 'Conta', 'Símbolo', 'Canônico', 'Dir.', 'Sessão', 'Entrada', 'Saída', 'Vol.', 'Líquido', 'Resultado']} empty="Nenhum trade histórico. Use “Sincronizar histórico MT5”."
        r={trades.map(t => [shortDate(t.exit_time), `${t.account?.broker || '—'} ${t.account?.login || ''}`, t.broker_symbol, t.canonical_symbol, t.direction, SESSION_LABEL[t.entry_session] || t.entry_session || '—', num(t.entry_price, 5), num(t.exit_price, 5), num(t.volume), <b className={Number(t.net_profit) >= 0 ? 'positive' : 'negative'}>{money(t.net_profit, t.account?.currency || currency)}</b>, <Badge tone={t.outcome === 'WIN' ? 'ok' : t.outcome === 'LOSS' ? 'bad' : 'muted'}>{t.outcome}</Badge>])} />
    </Panel>
  </>;
}
