import React, { useEffect, useState } from 'react';
import { createRoot } from 'react-dom/client';
import { AnimatePresence, motion } from 'framer-motion';
import { api, money, Panel, Table } from './lib.jsx';
import { springDefault } from './motion.js';
import AutomationConsole from './components/AutomationConsole.jsx';
import ProfitChart from './components/ProfitChart.jsx';
import Analysis from './pages/Analysis.jsx';
import IctAlerts from './pages/IctAlerts.jsx';
import Context from './pages/Context.jsx';
import './tokens.css';
import './styles.css';

const GREEN = '#62e2a2';
const RED = '#ff7777';

const TABS = {
  operational: { label: 'Console operacional', icon: '⚙' },
  analysis: { label: 'Análise de trades', icon: '📊' },
  ict: { label: 'Alertas ICT/SMC', icon: '🎯' },
  context: { label: 'Contexto EdgeFinder', icon: '🌐' },
};

function App() {
  const [snapshot, setSnapshot] = useState(null);
  const [health, setHealth] = useState(null);
  const [error, setError] = useState('');
  const [tab, setTab] = useState('operational');
  const [watchlist, setWatchlist] = useState([]);
  const [history, setHistory] = useState([]);
  const [cycle, setCycle] = useState(null);
  const currency = snapshot?.account?.currency || 'USD';

  useEffect(() => {
    let active = true;
    const refresh = async () => {
      const results = await Promise.allSettled([api('/health'), api('/api/snapshot'), api('/api/watchlist')]);
      if (!active) return;
      const [healthResult, snapshotResult, watchlistResult] = results;
      if (healthResult.status === 'fulfilled') setHealth(healthResult.value);
      if (snapshotResult.status === 'fulfilled') setSnapshot(snapshotResult.value);
      if (watchlistResult.status === 'fulfilled') setWatchlist(watchlistResult.value?.items ?? watchlistResult.value?.symbols ?? []);
      const failed = results.find(result => result.status === 'rejected');
      if (failed) setError(failed.reason?.message || 'Falha ao atualizar a telemetria');
      else setError('');
    };
    refresh();
    const timer = setInterval(refresh, 2000);
    return () => { active = false; clearInterval(timer); };
  }, []);

  useEffect(() => {
    let active = true;
    const loadHistory = async () => {
      try {
        const data = await api('/api/history?limit=500&cycle=true');
        if (!active) return;
        setHistory(data.items || []);
        setCycle(data.cycle || null);
      } catch (e) { if (e?.name !== 'AbortError') setError(`Histórico indisponível: ${e?.message || e}`); }
    };
    loadHistory();
    const timer = setInterval(loadHistory, 5000);
    return () => { active = false; clearInterval(timer); };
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
      case 'context': return <Context watch={watchlist} />;
      default: return <>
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
      <AnimatePresence mode="wait">
        <motion.div
          key={tab}
          initial={{ opacity: 0, y: 8, scale: 0.98 }}
          animate={{ opacity: 1, y: 0, scale: 1 }}
          exit={{ opacity: 0, y: -8, scale: 0.98 }}
          transition={springDefault}
          style={{ transformOrigin: 'top center', willChange: 'transform, opacity' }}
        >
          {renderTab()}
        </motion.div>
      </AnimatePresence>
    </main>
  </div>;
}

function Metrics({ account }) {
  return <div className="metrics">{[['Equity', account.equity], ['Saldo', account.balance], ['Profit', account.profit], ['Margem livre', account.free_margin]].map(([label, value]) => <div className="metric" key={label}><small>{label}</small><strong>{money(value, account.currency || 'USD')}</strong></div>)}</div>;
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
      {data?.operation_cycle?.started_at && (
        <div className="cycle-line">
          <span>Ciclo atual desde <b>{new Date(data.operation_cycle.started_at).toLocaleString()}</b>
            {data.operation_cycle.reason ? ` · ${data.operation_cycle.reason}` : ''}</span>
        </div>
      )}
      <div className="extremes-grid">
        <Extreme title="Maior lucro" value={p.max_profit} at={p.max_profit_at} currency={currency} />
        <Extreme title="Maior loss" value={p.min_profit} at={p.min_profit_at} currency={currency} />
        <Extreme title="Maior equity" value={a.max_equity} at={a.max_equity_at} currency={currency} />
        <Extreme title="Menor equity" value={a.min_equity} at={a.min_equity_at} currency={currency} />
      </div>
    </div>
  );
}

function Extreme({ title, value, at, currency }) {
  const numValue = Number(value);
  return (
    <div className="extreme">
      <small>{title}</small>
      <strong className={numValue >= 0 ? 'positive' : 'negative'}>{money(value, currency)}</strong>
      <span>{at ? new Date(at).toLocaleString() : '—'}</span>
    </div>
  );
}

createRoot(document.getElementById('root')).render(<App />);
