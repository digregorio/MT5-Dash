import React, { lazy, Suspense, useEffect, useState } from 'react';
import { createRoot } from 'react-dom/client';
import { AnimatePresence, motion } from 'framer-motion';
import { api, Badge, money, Panel, Table } from './lib.jsx';
import { springDefault } from './motion.js';
import { createPoller } from './poll.js';
import AutomationConsole from './components/AutomationConsole.jsx';
import ProfitChart from './components/ProfitChart.jsx';
import './tokens.css';
import './styles.css';

const Analysis = lazy(() => import('./pages/Analysis.jsx'));
const IctAlerts = lazy(() => import('./pages/IctAlerts.jsx'));
const ValueProfile = lazy(() => import('./pages/ValueProfile.jsx'));
const Strategies = lazy(() => import('./pages/Strategies.jsx'));
const Research = lazy(() => import('./pages/Research.jsx'));
const Context = lazy(() => import('./pages/Context.jsx'));
const NewsCalendar = lazy(() => import('./pages/NewsCalendar.jsx'));
const SoundSettings = lazy(() => import('./pages/SoundSettings.jsx'));
const AiCommand = lazy(() => import('./pages/AiCommand.jsx'));

const GREEN = '#62e2a2';
const RED = '#ff7777';

/** Catches any page crash so the nav and the rest of the app stay alive. */
class TabErrorBoundary extends React.Component {
  constructor(props) { super(props); this.state = { error: null }; }
  static getDerivedStateFromError(error) { return { error }; }
  componentDidCatch(error, info) { console.error('[tab crash]', error, info); }
  render() {
    if (this.state.error) {
      return (
        <div className="error" role="alert">
          <b>Esta página encontrou um erro:</b> {String(this.state.error?.message || this.state.error)}
          <div style={{ marginTop: 8 }}>
            {/* React.lazy caches rejected imports; resetting this boundary is
                insufficient after a chunk/network failure. Preserve the hash
                and explicitly reload the document to retry the module graph. */}
            <button onClick={() => window.location.reload()}>↻ Recarregar página</button>
          </div>
        </div>
      );
    }
    return this.props.children;
  }
}

const TABS = {
  operational: { label: 'Console operacional', icon: '⚙' },
  analysis: { label: 'Análise de trades', icon: '📊' },
  ict: { label: 'Alertas ICT/SMC', icon: '🎯' },
  vp: { label: 'Value Profile', icon: '📊' },
  strategies: { label: 'Estratégias', icon: '📈' },
  research: { label: 'Pesquisa histórica', icon: '◷' },
  ai: { label: 'Centro de comando IA', icon: '🧠' },
  context: { label: 'Contexto EdgeFinder', icon: '🌐' },
  calendar: { label: 'Calendário de notícias', icon: '🗓️' },
  sounds: { label: 'Sons e alertas', icon: '🔔' },
};

// "#ict" or "#ict/<idea>" opens a tab directly (the ICT toast links here).
const tabFromHash = () => {
  const key = (window.location.hash || '').replace(/^#/, '').split('/')[0];
  return TABS[key] ? key : 'operational';
};

function App() {
  const [snapshot, setSnapshot] = useState(null);
  const [health, setHealth] = useState(null);
  // Per-poller errors (T5.3): each poller clears only its own, so a healthy
  // telemetry cycle never erases a standing "Histórico indisponível".
  const [telemetryError, setTelemetryError] = useState('');
  const [historyError, setHistoryError] = useState('');
  const error = [telemetryError, historyError].filter(Boolean).join(' ');
  const [tab, setTabState] = useState(tabFromHash);
  const [watchlist, setWatchlist] = useState([]);
  const [history, setHistory] = useState([]);
  const [cycle, setCycle] = useState(null);
  const [closeInfo, setCloseInfo] = useState(null);
  const currency = snapshot?.account?.currency || 'USD';

  const setTab = key => {
    setTabState(key);
    if (tabFromHash() !== key) {
      try { window.history.replaceState(null, '', key === 'operational' ? window.location.pathname : `#${key}`); } catch { /* sandboxed */ }
    }
  };

  useEffect(() => {
    const onHash = () => setTabState(tabFromHash());
    window.addEventListener('hashchange', onHash);
    return () => window.removeEventListener('hashchange', onHash);
  }, []);

  useEffect(() => {
    // Same overlap-safe engine as the history poller (T5.2 completed):
    // single-flight, 8s abort timeout, backoff on failure, hidden-tab pause.
    const poller = createPoller(async (signal) => {
      const results = await Promise.allSettled([
        api('/health', { signal }),
        api('/api/snapshot', { signal }),
        api('/api/watchlist', { signal }),
        api('/api/positions/market-close-info', { signal }),
      ]);
      const [healthResult, snapshotResult, watchlistResult, closeResult] = results;
      if (healthResult.status === 'fulfilled') setHealth(healthResult.value);
      if (snapshotResult.status === 'fulfilled') setSnapshot(snapshotResult.value);
      if (watchlistResult.status === 'fulfilled') setWatchlist(watchlistResult.value?.items ?? watchlistResult.value?.symbols ?? []);
      if (closeResult.status === 'fulfilled') setCloseInfo(closeResult.value);
      else if (closeResult.reason?.status === 502) setCloseInfo(null);
      if (signal.aborted) throw new Error('Falha ao atualizar a telemetria: timeout');
      const failed = results.find(result => result.status === 'rejected'
        && result !== closeResult && result.reason?.name !== 'AbortError');
      if (failed) throw failed.reason;
      setTelemetryError('');
    }, {
      intervalMs: 2000,
      timeoutMs: 8000,
      pauseHidden: true,
      onError: e => setTelemetryError(e?.message || 'Falha ao atualizar a telemetria'),
    });
    const onVisible = () => { if (!document.hidden) poller.kick(); };
    document.addEventListener('visibilitychange', onVisible);
    poller.start();
    return () => { document.removeEventListener('visibilitychange', onVisible); poller.stop(); };
  }, []);

  useEffect(() => {
    // Overlap-safe poller (T5.2): chained timeout, per-request abort timeout,
    // backoff on failure, paused while the tab is hidden.
    const poller = createPoller(
      signal => api('/api/history?limit=500&cycle=true', { signal }),
      {
        intervalMs: 5000,
        pauseHidden: true,
        onOk: data => {
          setHistory(data.items || []);
          setCycle(data.cycle || null);
          setHistoryError('');
        },
        onError: e => setHistoryError(`Histórico indisponível: ${e?.message || e}`),
      },
    );
    const onVisible = () => { if (!document.hidden) poller.kick(); };
    document.addEventListener('visibilitychange', onVisible);
    poller.start();
    return () => { document.removeEventListener('visibilitychange', onVisible); poller.stop(); };
  }, []);

  const account = snapshot?.account || {};
  const positions = snapshot?.positions_last_good || snapshot?.positions || [];
  const workerLabel = !health ? 'AGUARDANDO TELEMETRIA' : health.worker_alive === false ? 'WORKER INDISPONÍVEL' : health.connected ? 'MT5 ONLINE' : 'MODO DEGRADADO';

  const [resetNotice, setResetNotice] = useState('');
  const [resetBusy, setResetBusy] = useState(false);

  const handleResetMetrics = async () => {
    if (resetBusy) return;
    setResetBusy(true);
    setResetNotice('');
    try {
      const result = await api('/api/commands', {
        method: 'POST',
        body: JSON.stringify({ action: 'RESET_TRACKING', payload: {}, confirm: true, wait: true }),
        headers: { 'Content-Type': 'application/json' },
      });
      const cycleStarted = result?.result?.cycle?.started_at || result?.cycle?.started_at;
      if (cycleStarted) {
        setCycle({
          started_at: cycleStarted,
          reason: result?.result?.cycle?.reason || result?.cycle?.reason || 'reset manual pelo operador',
        });
      }
      setHistory([]);
      setResetNotice('Métricas e curva reiniciadas.');
      // Let polling propagate the updated snapshot/cycle; clear notice after a few seconds.
      setTimeout(() => setResetNotice(''), 5000);
    } catch (e) {
      setResetNotice(e.status === 403 ? 'Comandos desativados no servidor (OPERATIONAL_ALLOW_COMMANDS=false).' : `Não foi possível reiniciar: ${e.message}`);
    } finally {
      setResetBusy(false);
    }
  };

  const renderTab = () => {
    switch (tab) {
      case 'analysis': return <Analysis health={health} busy={!health?.worker_alive} />;
      case 'ict': return <IctAlerts health={health} />;
      case 'vp': return <ValueProfile health={health} />;
      case 'strategies': return <Strategies health={health} />;
      case 'research': return <Research />;
      case 'ai': return <AiCommand />;
      case 'context': return <Context watch={watchlist} />;
      case 'calendar': return <NewsCalendar />;
      case 'sounds': return <SoundSettings />;
      default: return <>
        <EconomicEventBanner alert={health?.economic_alert} />
        <Metrics account={account} />
        <Extremes data={snapshot} resetBusy={resetBusy} onReset={handleResetMetrics} resetNotice={resetNotice} />
        <ProfitChart history={history} cycle={cycle} currency={currency} />
        <AutomationConsole commandsEnabled={health ? health.commands_enabled === true : null} />
        <Panel title={`Posições abertas (${positions.length})`}>
          <Table h={['Ativo', 'Tipo', 'Volume', 'P/L']} r={positions.map(position => [position.symbol, position.type, position.volume, money(Number(position.profit || 0) + Number(position.swap || 0), account.currency || 'USD')])} />
        </Panel>
      </>;
    }
  };

  return <div className="app">
    <aside>
      <div className="brand">MT5 / CONTROL</div>
      <nav className="nav-tabs">
        {Object.entries(TABS).map(([key, { label, icon }]) => <button key={key} className={tab === key ? 'active' : ''} onClick={() => setTab(key)}>{icon} {label}</button>)}
      </nav>
      <div className="side-status">
        <i className={health?.connected ? 'on' : ''} />
        {workerLabel}
      </div>
    </aside>
    <main>
      <header>
        <div>
          <span className="eyebrow">CONSOLE OPERACIONAL</span>
          <h1>Execução sob controle</h1>
          <p className="subhead">Leitura de conta, posições e proteções em uma superfície única.</p>
        </div>
        <span className="stale-badge">{snapshot?.state || 'OFFLINE'}</span>
      </header>
      {error && <div className="error" role="alert">{error}</div>}
      {snapshot?.stale_data && <div className="warning" role="status">Última leitura válida preservada{snapshot.last_ok_age != null ? ` há ${Math.round(snapshot.last_ok_age)}s` : ''}. Nenhuma proteção foi armada por esta tela.</div>}
      <KillzoneBanner kz={health?.killzone} />
      <MarketCloseBanner closeInfo={{ ...closeInfo, account_currency: currency }} />
      <RolloverBanner health={health} />
      <AnimatePresence mode="wait">
        <motion.div
          key={tab}
          initial={{ opacity: 0, y: 8, scale: 0.98 }}
          animate={{ opacity: 1, y: 0, scale: 1 }}
          exit={{ opacity: 0, y: -8, scale: 0.98 }}
          transition={springDefault}
          style={{ transformOrigin: 'top center', willChange: 'transform, opacity' }}
        >
          <TabErrorBoundary key={tab}>
            <Suspense fallback={<div role="status" aria-live="polite" className="empty">Carregando página…</div>}>
              {renderTab()}
            </Suspense>
          </TabErrorBoundary>
        </motion.div>
      </AnimatePresence>
      <DayBriefingModal />
    </main>
  </div>;
}

const KZ_LABEL = { asia_kz: 'Ásia', london_kz: 'Londres', ny_am_kz: 'Nova York (AM)', ny_pm_kz: 'Nova York (PM)' };

/** Operational console banner: killzone session in progress + next boundary. */
function KillzoneBanner({ kz }) {
  if (!kz || (!kz.current && !kz.next)) return null;
  const current = kz.current ? `${KZ_LABEL[kz.current] || kz.current} em andamento` : 'Fora de killzone';
  const next = kz.next ? `próxima: ${kz.next.event === 'close' ? 'encerramento' : 'abertura'} de ${(KZ_LABEL[kz.next.name] || kz.next.name)} em ${kz.next.label}` : '';
  return (
    <div className={`kz-banner ${kz.current ? 'in-session' : ''}`} role="status">
      <span className="kz-dot" aria-hidden="true" />
      <b>{current}</b>
      {next && <small className="muted"> · {next}</small>}
    </div>
  );
}

const closeCountdown = minutes => {
  if (minutes == null) return '';
  if (minutes <= 0) return 'fechando agora';
  if (minutes < 60) return `fecha em ${minutes} min`;
  const h = Math.floor(minutes / 60), m = minutes % 60;
  return m ? `fecha em ${h}h${String(m).padStart(2, '0')}` : `fecha em ${h}h`;
};

const fmtMoney = (v, ccy) =>
  v == null ? '—' : `${v > 0 ? '+' : ''}${Number(v).toFixed(2)} ${ccy || ''}`.trim();

/** Banner: open positions approaching a market close/rollover, with the projected swap.
 *
 * Shown only when there is something actionable: a position whose market
 * closes (or, for 24/7 crypto, whose swap rollover happens) within 3 hours
 * (the classic pre-midnight rollover window) or whose carry is triple tonight.
 * Below the killzone banner on every tab. Crypto is 24h: no close, only the
 * nightly rollover boundary.
 */
function MarketCloseBanner({ closeInfo }) {
  const rows = (closeInfo?.positions || []).filter(p => {
    const mc = p?.market_close;
    return mc && mc.close_in_minutes != null && mc.close_in_minutes <= 180;
  });
  if (!rows.length) return null;
  const ccy = closeInfo?.account_currency || 'USD';
  return (
    <div className="kz-banner market-close-banner" role="status" style={{ borderColor: '#f2c879' }}>
      <span aria-hidden="true">⏰</span>
      <div style={{ display: 'flex', flexDirection: 'column', gap: 2 }}>
        {rows.map(p => {
          const mc = p.market_close;
          const swap = mc.swap_amount;
          const tone = swap == null ? 'muted' : swap > 0 ? 'positive' : 'negative';
          const is24h = mc.trades_24_7 === true || mc.close_kind === 'rollover';
          const timing = is24h
            ? `rollover ${closeCountdown(mc.close_in_minutes).replace('fecha em', 'em').replace('fechando agora', 'agora')} · 24h sem fechamento`
            : `${closeCountdown(mc.close_in_minutes)}${mc.close_kind === 'weekend' ? ' · fim de semana' : ''}${mc.reopen_minutes ? ` · reabre ~${mc.reopen_minutes} min depois` : ''}`;
          return (
            <span key={p.ticket} style={{ display: 'flex', gap: 8, flexWrap: 'wrap', alignItems: 'baseline' }}>
              <b>{p.symbol} {String(p.type).toUpperCase()}</b>
              <small className="muted">{timing}</small>
              <small className={tone}>
                swap {swap == null ? 'desconhecido' : `${fmtMoney(swap, ccy)} / noite`}{mc.triple_swap_night ? ' · 3× hoje' : ''}
              </small>
              {!mc.swap_exact && <small className="muted">(estimativa)</small>}
            </span>
          );
        })}
      </div>
    </div>
  );
}

/** Rollover hint: 3h before server-midnight swap time (independent of positions). */
function RolloverBanner({ health }) {
  const offset = Number(health?.worker?.server_utc_offset_hours ?? NaN);
  if (!Number.isFinite(offset)) return null;
  const nowUtcMinutes = (Date.now() / 60000) % 1440; // minutes since UTC midnight
  const serverMinutes = (nowUtcMinutes + offset * 60 + 1440) % 1440;
  const toMidnight = 1440 - serverMinutes;
  if (toMidnight > 180) return null;
  const weekday = new Date().getUTCDay();
  // Wednesday night (3) is the classic 3x rollover for FX brokers.
  const triple = weekday === 3;
  return (
    <div className="kz-banner rollover-banner" role="status" style={{ borderColor: '#76b7ff' }}>
      <span aria-hidden="true">🌙</span>
      <b>{triple ? 'Virada de swap 3× ' : 'Virada do dia '}em {Math.floor(toMidnight / 60)}h{String(Math.round(toMidnight % 60)).padStart(2, '0')}</b>
      <small className="muted"> · horário da corretora para swap/rollover — posições carregadas pagam/Recebem o carry</small>
    </div>
  );
}

const econCountdown = minutes => {
  if (minutes == null) return '';
  if (minutes <= 0) return 'saindo agora';
  if (minutes < 60) return `em ${minutes} min`;
  const h = Math.floor(minutes / 60), m = minutes % 60;
  if (minutes < 24 * 60) return m ? `em ${h}h${String(m).padStart(2, '0')}` : `em ${h}h`;
  return `em ${Math.floor(minutes / 1440)}d ${h % 24}h`;
};

const briefingDismissKey = () => `econ_briefing_dismissed_${new Date().toISOString().slice(0, 10)}`;

/** Startup popup: today's market-moving releases (tier-1 only).
 *
 * Two distinct exits, on purpose:
 * - "Não mostrar mais hoje" persists a per-day dismissal (localStorage) —
 *   the popup stays closed for the rest of that calendar day.
 * - Plain close (✕ / backdrop) only hides it now — it reopens the next time
 *   the dashboard is opened on the same day.
 */
function DayBriefingModal() {
  const [items, setItems] = useState(null);
  const [open, setOpen] = useState(false);

  useEffect(() => {
    let alive = true;
    api('/api/calendar/day-briefing').then(d => {
      if (!alive) return;
      const list = (d.items || []).filter(e => e.minutes >= -90);
      setItems(list);
      let dismissed = null;
      try { dismissed = localStorage.getItem(briefingDismissKey()); } catch { /* sandboxed */ }
      if (list.length && dismissed !== '1') setOpen(true);
    }).catch(() => {});
    return () => { alive = false; };
  }, []);

  const dismissToday = () => {
    try { localStorage.setItem(briefingDismissKey(), '1'); } catch { /* sandboxed */ }
    setOpen(false);
  };

  if (!open || !items?.length) return null;
  return (
    <div className="econ-modal-backdrop" onClick={() => setOpen(false)}>
      <div className="econ-modal" onClick={e => e.stopPropagation()} role="dialog" aria-modal="true" aria-label="Agenda de hoje">
        <header className="econ-modal-head">
          <h3>🗓️ Agenda de hoje — o que move o mercado</h3>
          <button type="button" className="econ-modal-close" onClick={() => setOpen(false)} aria-label="Fechar">✕</button>
        </header>
        <Table
          h={['Hora (NY)', 'Evento', 'Moeda', 'Status', 'Prév.']}
          r={items.map(e => [
            <b>{e.time}</b>,
            <span>{e.event}</span>,
            <span className="muted">{e.currency}</span>,
            e.minutes <= 0
              ? <Badge tone="muted">saiu {e.actual ? `· real ${e.actual}` : ''}</Badge>
              : <Badge tone={e.tier === 'us_tier1' ? 'bad' : 'warn'}>{econCountdown(e.minutes)}</Badge>,
            <span className="muted">{e.forecast || '—'}</span>,
          ])}
        />
        <footer className="econ-modal-foot">
          <small className="muted">Somente eventos de alto impacto real: dados críticos dos EUA (payroll, FOMC, CPI…) e bancos centrais/CPI globais.</small>
          <button type="button" onClick={dismissToday}>Não mostrar mais hoje</button>
        </footer>
      </div>
    </div>
  );
}

/** Market-moving release banner (payroll/FOMC/CPI first), below the killzone banner. */
function EconomicEventBanner({ alert }) {
  if (!alert?.event) return null;
  const isUS = alert.tier === 'us_tier1';
  return (
    <div className={`econ-banner ${isUS ? 'econ-us' : 'econ-global'}`} role="status">
      <span aria-hidden="true">{isUS ? '🇺🇸' : '🌍'}</span>
      <b>{alert.event}</b>
      <small className="muted"> · {alert.currency} · {econCountdown(alert.minutes)}</small>
      {isUS && <small className="econ-flag">alto impacto</small>}
    </div>
  );
}

function Metrics({ account }) {
  const margin = Number(account.margin || 0);
  const freeMargin = Number(account.free_margin || 0);
  // Margem usada como % do equity (equity = margem + margem livre).
  const equity = margin + freeMargin;
  const usedPct = equity > 0 ? (margin / equity) * 100 : 0;
  const freePct = Math.max(0, 100 - usedPct);
  const pct = v => (Number.isFinite(v) ? `${v.toFixed(1).replace('.', ',')}%` : '—');
  return <div className="metrics">{[
    ['Equity', account.equity],
    ['Saldo', account.balance],
    ['Profit', account.profit],
    ['Margem livre', account.free_margin],
  ].map(([label, value]) => (
    <div className="metric" key={label}>
      <small>{label}</small>
      <strong>{money(value, account.currency || 'USD')}</strong>
      {label === 'Margem livre' && Number.isFinite(freeMargin) && equity > 0
        ? <small className="muted">{pct(freePct)} do equity · {pct(usedPct)} em uso</small> : null}
    </div>
  ))}</div>;
}

function Extremes({ data, onReset, resetBusy, resetNotice }) {
  const p = data?.profit_statistics || {};
  const a = data?.account_statistics || {};
  const currency = data?.account?.currency || 'USD';
  return (
    <div className="extremes-block">
      <div className="extremes-toolbar">
        <div>
          <span className="eyebrow">OPERAÇÃO ATUAL</span>
          <h3>Métricas e extremos da sessão</h3>
        </div>
        <button
          className="reset-btn"
          onClick={onReset}
          disabled={resetBusy}
          title="Zerar maior/menor lucro, maior/menor equity e reiniciar curva da operação"
        >
          ↻ Zerar métricas
        </button>
      </div>
      {resetNotice && <div className="helper">{resetNotice}</div>}
      <CycleLine cycle={data?.operation_cycle} />
      <div className="extremes-grid">
        <Extreme title="Maior lucro" value={p.max_profit} at={p.max_profit_at} currency={currency} />
        <Extreme title="Maior loss" value={p.min_profit} at={p.min_profit_at} currency={currency} />
        <Extreme title="Maior equity" value={a.max_equity} at={a.max_equity_at} currency={currency} />
        <Extreme title="Menor equity" value={a.min_equity} at={a.min_equity_at} currency={currency} />
      </div>
    </div>
  );
}

const when = value => (value ? new Date(value).toLocaleString() : '—');

// One operation = the period with at least one position open. The worker
// decides it from the position tickets; this line only reports its state.
function CycleLine({ cycle }) {
  if (!cycle) return null;
  const symbols = (cycle.symbols || []).join(', ');
  if (cycle.status === 'open') {
    const count = Number(cycle.open_positions || 0);
    return (
      <div className="cycle-line cycle-open">
        <span><i className="cycle-dot" aria-hidden="true" />Operação em andamento desde <b>{when(cycle.started_at)}</b>
          {` · ${count} ${count === 1 ? 'posição aberta' : 'posições abertas'}`}{symbols ? ` em ${symbols}` : ''}</span>
        {cycle.start_reason && <small>Início: {cycle.start_reason}</small>}
      </div>
    );
  }
  if (cycle.status === 'closed') {
    const manualFlat = cycle.start_kind === 'manual_reset' && cycle.closed_at === cycle.started_at;
    return (
      <div className="cycle-line cycle-closed">
        {manualFlat
          ? <span>Sem posições abertas · métricas zeradas em <b>{when(cycle.started_at)}</b></span>
          : <span>Sem posições abertas · operação encerrada em <b>{when(cycle.closed_at)}</b>
              {cycle.started_at ? ` (iniciada em ${when(cycle.started_at)})` : ''}{symbols ? ` · ${symbols}` : ''}</span>}
        <small>Os valores abaixo zeram sozinhos quando a próxima operação abrir.</small>
      </div>
    );
  }
  if (cycle.status === 'none') {
    return <div className="cycle-line"><span>Nenhuma operação registrada. As métricas começam na próxima abertura de posição.</span></div>;
  }
  // Snapshot from a worker that predates the cycle tracker.
  if (!cycle.started_at) return null;
  return (
    <div className="cycle-line">
      <span>Ciclo atual desde <b>{when(cycle.started_at)}</b>{cycle.reason ? ` · ${cycle.reason}` : ''}</span>
    </div>
  );
}

function Extreme({ title, value, at, currency }) {
  const known = value !== null && value !== undefined && value !== '' && Number.isFinite(Number(value));
  const numValue = Number(value);
  return (
    <div className="extreme">
      <small>{title}</small>
      <strong className={!known ? '' : numValue >= 0 ? 'positive' : 'negative'}>{known ? money(numValue, currency) : '—'}</strong>
      <span>{known ? when(at) : 'aguardando a próxima operação'}</span>
    </div>
  );
}

createRoot(document.getElementById('root')).render(<App />);
