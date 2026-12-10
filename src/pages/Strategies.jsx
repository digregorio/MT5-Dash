import React, { useEffect, useMemo, useState } from 'react';
import { api, Badge, Panel, Table, num, pct } from '../lib.jsx';
import DstChart from '../dst/DstChart.jsx';
import DstShadowPanel from '../components/DstShadowPanel.jsx';
import BacktestHistory from './BacktestHistory.jsx';

const TF_OPTIONS = ['M5', 'M15', 'M30', 'H1', 'H4'];
const SHORT = s => String(s || '').toUpperCase();

const DstRow = ({ s, active, onClick }) => (
  <button type="button" className={`dst-row ${active ? 'active' : ''}`} onClick={onClick}>
    <b>{s.symbol}</b>
    <Badge tone={s.plan?.side === 'long' ? 'ok' : 'bad'}>{s.plan?.side === 'long' ? 'COMPRA' : 'VENDA'}</Badge>
    <Badge tone={s.above_dema ? 'ok' : 'muted'}>{s.above_dema ? 'acima DEMA' : 'abaixo DEMA'}</Badge>
    <span className="muted">ST {num(s.supertrend_line, 5)}</span>
    {s.open_trade && <b className={s.open_trade.profit_r >= 0 ? 'positive' : 'negative'}>{num(s.open_trade.profit_r, 2)}R aberto</b>}
    {s.entry_armed && !s.open_trade && <Badge tone="warn">armado</Badge>}
  </button>
);

function DstDetail({ s, recent, onEvaluate, onBacktest }) {
  if (!s) return null;
  const ot = s.open_trade;
  let openR = null;
  if (ot && ot.exit_price == null) {
    const entry = +ot.entry_price, stop = +ot.stop, close = +s.close;
    if (Number.isFinite(entry) && Number.isFinite(stop) && entry !== stop && Number.isFinite(close)) {
      openR = ot.direction === 'long' ? (close - entry) / (entry - stop) : (entry - close) / (stop - entry);
    }
  }
  const closed = recent.filter(t => t.exit_price != null);
  const wins = closed.filter(t => +t.profit_r > 0).length;
  const totalR = closed.reduce((a, t) => a + (+t.profit_r || 0), 0);
  return (
    <div className="dst-detail">
      <div className="facts">
        <span>Preço <b>{num(s.close, 5)}</b></span>
        <span>DEMA <b>{num(s.dema, 5)}</b> <Badge tone={s.above_dema ? 'ok' : 'muted'}>{s.above_dema ? 'acima' : 'abaixo'}</Badge></span>
        <span>Supertrend <b>{num(s.supertrend_line, 5)}</b> <Badge tone={s.trend === 1 ? 'ok' : 'bad'}>{s.trend === 1 ? 'bullish' : 'bearish'}</Badge></span>
        <span>Entrada armada <Badge tone={s.entry_armed ? 'ok' : 'muted'}>{s.entry_armed ? 'SIM' : 'aguardando'}</Badge></span>
        <span>Plano <b>{s.plan?.side === 'long' ? 'COMPRA' : 'VENDA'}</b> · stop {num(s.plan?.stop, 5)}</span>
      </div>
      {ot && (
        <div className="facts">
          <span>Trade em curso <Badge tone={ot.direction === 'long' ? 'ok' : 'bad'}>{ot.direction}</Badge> entrada {num(ot.entry_price, 5)} · stop {num(ot.stop, 5)}</span>
          {openR != null && <span>R não realizado <b className={openR >= 0 ? 'positive' : 'negative'}>{num(openR, 2)}R</b></span>}
        </div>
      )}
      <div className="facts">
        <span>Histórico do ativo: <b>{closed.length}</b> fechadas · win <b>{closed.length ? `${Math.round(100 * wins / closed.length)}%` : '—'}</b> · total <b className={totalR >= 0 ? 'positive' : 'negative'}>{num(totalR, 2)}R</b></span>
      </div>
      <Table h={['Entrada', 'Dir.', 'Entrada', 'Saída', 'Motivo', 'R']} empty="Sem trades fechadas para este ativo."
        r={closed.slice(0, 8).map(t => [
          String(t.entry_time || '').replace('T', ' ').slice(0, 16),
          <Badge tone={t.direction === 'long' ? 'ok' : 'bad'}>{t.direction}</Badge>,
          num(t.entry_price, 5), num(t.exit_price, 5), t.exit_reason,
          <b className={t.profit_r > 0 ? 'positive' : t.profit_r < 0 ? 'negative' : 'muted'}>{num(t.profit_r, 2)}</b>,
        ])} />
      <div className="actions">
        <button type="button" onClick={() => onEvaluate?.(s.symbol)}>Avaliar agora</button>
        <button type="button" onClick={() => onBacktest?.(s.symbol)}>Backtest</button>
      </div>
    </div>
  );
}

function DstBoard({ selected, onSelect, onEvaluate, onBacktest }) {
  const [board, setBoard] = useState(null);
  const [showClosed, setShowClosed] = useState(false);

  useEffect(() => {
    let alive = true;
    const load = () => api('/api/dema-supertrend/board').then(d => { if (alive) setBoard(d); }).catch(() => {});
    load();
    const t = setInterval(load, 30000);
    return () => { alive = false; clearInterval(t); };
  }, []);

  const symbols = board?.symbols || [];
  const armed = symbols.filter(s => s.entry_armed && !s.open_trade);
  const open = symbols.filter(s => s.open_trade);
  const idle = symbols.filter(s => !s.entry_armed && !s.open_trade);
  const sel = (board?.symbols || []).find(s => s.symbol === selected);
  const selTrades = useMemo(() => {
    if (!selected) return [];
    const recent = (board?.recent || []).filter(t => t.symbol === selected).slice(0, 8);
    const mine = sel?.open_trade ? [sel.open_trade] : [];
    return [...mine, ...recent];
  }, [board, selected, sel]);
  const tf = board?.timeframe || 'M15';
  const updated = board?.updated_at ? String(board.updated_at).replace('T', ' ').slice(0, 16) : null;

  const Group = ({ title, tone, items, empty }) => (
    <div className="dst-group">
      <div className="dst-group-title"><Badge tone={tone}>{title}</Badge> <span className="muted">({items.length})</span></div>
      {items.length ? items.map(s => <DstRow key={s.symbol} s={s} active={s.symbol === selected} onClick={() => onSelect(s.symbol)} />)
        : <div className="muted small">— {empty}</div>}
    </div>
  );

  return (
    <Panel title={`DST Board — watchlist ${tf}`}
      action={<span className="muted">atualizado {updated || 'aguardando worker'} · poll 30s</span>}>
      <div className="dst-layout">
        <div className="dst-list">
          <Group title="ARMADOS AGORA" tone="warn" items={armed} empty="nenhum sinal armado neste ciclo" />
          <Group title="EM OPERAÇÃO" tone="ok" items={open} empty="nenhum trade aberto" />
          <Group title="SEM GATILHO" tone="muted" items={idle} empty="watchlist sem sinais" />
          <details className="dst-closed" open={showClosed} onToggle={e => setShowClosed(e.target.open)}>
            <summary>Encerradas (últimas {Math.min(10, (board?.recent || []).length)})</summary>
            <Table h={['Ativo', 'Dir.', 'Entrada', 'Saída', 'Motivo', 'R']} empty="Sem trades fechadas."
              r={(board?.recent || []).slice(0, 10).map(t => [
                `${t.symbol} ${t.timeframe}`,
                <Badge tone={t.direction === 'long' ? 'ok' : 'bad'}>{t.direction}</Badge>,
                num(t.entry_price, 5),
                num(t.exit_price, 5),
                t.exit_reason,
                <b className={t.profit_r > 0 ? 'positive' : t.profit_r < 0 ? 'negative' : 'muted'}>{num(t.profit_r, 2)}</b>,
              ])} />
          </details>
        </div>
        <Panel title={selected ? `${selected} ${tf} — DEMA 200 + Supertrend(12,3)` : 'Gráfico'}
          action={sel ? <Badge tone={sel.above_dema ? 'ok' : 'bad'}>{sel.above_dema ? 'acima DEMA' : 'abaixo DEMA'}</Badge> : null}>
          {selected ? <>
            <DstChart symbol={selected} timeframe={tf} trades={selTrades} height={480} />
            <DstDetail s={sel} recent={board?.recent || []} onEvaluate={onEvaluate} onBacktest={onBacktest} />
          </> : <div className="empty small">Clique em um ativo para ver o gráfico com DEMA 200 e Supertrend(12,3).</div>}
        </Panel>
      </div>
    </Panel>
  );
}


function SignalCard({ sig }) {
  if (!sig?.ready) return <div className="empty small">Indicadores ainda aquecendo neste timeframe (precisam ~{sig?.needed || 200} barras).</div>;
  const bullish = sig.trend === 1;
  return (
    <div className="facts">
      <span>Preço <b>{num(sig.close, 5)}</b></span>
      <span>DEMA <b>{num(sig.dema, 5)}</b> <Badge tone={sig.above_dema ? 'ok' : 'bad'}>{sig.above_dema ? 'acima' : 'abaixo'}</Badge></span>
      <span>Supertrend <b>{num(sig.supertrend_line, 5)}</b> <Badge tone={bullish ? 'ok' : 'bad'}>{bullish ? 'bullish' : 'bearish'}</Badge></span>
      <span>Sinal no último fechamento <Badge tone={sig.flipped_on_last_bar ? 'warn' : 'muted'}>{sig.flipped_on_last_bar ? 'sim' : 'não'}</Badge></span>
      <span>Entrada armada agora <Badge tone={sig.entry_armed ? 'ok' : 'muted'}>{sig.entry_armed ? 'SIM' : 'aguardando'}</Badge></span>
      <span>Plano <b>{sig.plan.side === 'long' ? 'COMPRA' : 'VENDA'}</b> · stop {num(sig.plan.stop, 5)} · saída {sig.plan.exit}</span>
    </div>
  );
}

function BacktestView({ bt }) {
  if (!bt) return null;
  const s = bt.stats || {};
  return <>
    <div className="metrics metrics-6">
      {[['Trades', s.trades], ['Win rate', pct(s.win_rate)], ['Expectância (R)', num(s.expectancy_r)], ['Total (R)', num(s.total_r)],
        ['Profit factor', s.profit_factor >= 1e9 ? '∞' : num(s.profit_factor)], ['Max DD (R)', num(s.max_drawdown_r)]]
        .map(([k, v]) => <div className="metric" key={k}><small>{k}</small><strong>{v}</strong></div>)}
    </div>
    <div className="dashboard-grid">
      <Panel title="Ranking por direção (R acumulado)">
        <Table h={['Chave', 'Trades', 'Vitórias', 'Total (R)']} empty="Sem trades no backtest."
          r={(s.ranking || []).map(r => [r.key, r.trades, r.wins, <b className={r.total_r >= 0 ? 'positive' : 'negative'}>{num(r.total_r)}</b>])} />
      </Panel>
      <Panel title={`Trades do backtest (últimos ${Math.min(20, (bt.trades || []).length)})`}>
        <Table h={['Entrada', 'Dir.', 'Entrada', 'Stop', 'Saída', 'Motivo', 'R']} empty="Sem trades."
          r={(bt.trades || []).slice(-20).reverse().map(t => [
            <span className="muted">{String(t.entry_time).replace('T', ' ').slice(0, 16)}</span>,
            <Badge tone={t.direction === 'long' ? 'ok' : 'bad'}>{t.direction}</Badge>,
            num(t.entry_price, 5), num(t.stop_loss, 5),
            t.exit_price != null ? num(t.exit_price, 5) : '—',
            t.exit_reason, <b className={t.profit_r > 0 ? 'positive' : t.profit_r < 0 ? 'negative' : 'muted'}>{num(t.profit_r)}</b>,
          ])} />
      </Panel>
    </div>
  </>;
}

function LiveLedger() {
  const [ledger, setLedger] = useState(null);
  const [offset, setOffset] = useState(0);
  const [symbol, setSymbol] = useState('');
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const limit = 25;
  useEffect(() => {
    let alive = true;
    setLedger(null);
    const load = async () => {
      if (alive) setLoading(true);
      try {
        const query = new URLSearchParams({ limit, offset, ...(symbol ? { symbol } : {}) });
        const result = await api(`/api/dema-supertrend/ledger?${query}`);
        if (alive) { setLedger(result); setError(''); }
      } catch {
        if (alive) setError('Não foi possível carregar o histórico. Nova tentativa em 30 segundos.');
      } finally {
        if (alive) setLoading(false);
      }
    };
    load();
    const t = setInterval(load, 30000);
    return () => { alive = false; clearInterval(t); };
  }, [offset, symbol]);
  const s = ledger?.stats || {};
  const history = ledger?.history || { items: [], total: 0 };
  return (
    <Panel title="Ranking ao vivo (ledger da estratégia)"
      action={<span className="muted">{s.closed_trades || 0} fechadas · {s.open_trades || 0} em aberto · total {s.total_r ?? 0}R</span>}>
      <div className="metrics metrics-6">
        {[['Fechadas', s.closed_trades ?? 0], ['Win rate', s.win_rate != null ? pct(s.win_rate) : '—'],
          ['Expectância (R)', s.expectancy_r != null ? num(s.expectancy_r) : '—'], ['Total (R)', num(s.total_r ?? 0)],
          ['Max DD (R)', num(s.max_drawdown_r ?? 0)], ['Em aberto', s.open_trades ?? 0]]
          .map(([k, v]) => <div className="metric" key={k}><small>{k}</small><strong>{v}</strong></div>)}
      </div>
      <div className="dashboard-grid">
        <Panel title="Ranking por ativo · timeframe · direção">
          <Table h={['Chave', 'Trades', 'Win rate', 'Expect. (R)', 'Total (R)', 'PF']} empty="Nenhum trade fechado ainda — o ledger acumula a partir do próximo sinal."
            r={(ledger?.ranking || []).map(r => [
              <b>{r.key}</b>, r.trades, pct(r.win_rate),
              <span className={r.trades < 20 ? 'muted' : r.expectancy_r >= 0 ? 'positive' : 'negative'}>{num(r.expectancy_r)}{r.trades < 20 && ' · amostra insuficiente'}</span>,
              <b className={r.total_r >= 0 ? 'positive' : 'negative'}>{num(r.total_r)}</b>,
              r.profit_factor != null ? num(r.profit_factor) : '∞',
            ])} />
        </Panel>
        <Panel title="Histórico completo por ativo">
          <label>Ativo (símbolo do broker){' '}
            <input value={symbol} onChange={e => { setSymbol(e.target.value.trim().toUpperCase()); setOffset(0); }} placeholder="Todos" />
          </label>
          {error && <p role="alert">{error}</p>}
          <p role="status">{loading ? 'Carregando histórico…' : `${history.total} trades encontrados`}</p>
          <Table h={['Ativo', 'Dir.', 'Entrada', 'Stop', 'Saída', 'R']} empty="Sem trades."
            r={history.items.map(t => [
              `${t.symbol} ${t.timeframe}`,
              <Badge tone={t.direction === 'long' ? 'ok' : 'bad'}>{t.direction}</Badge>,
              num(t.entry_price, 5), num(t.stop, 5),
              t.exit_price != null ? num(t.exit_price, 5) : <Badge tone="warn">aberto</Badge>,
              t.excluded ? <Badge tone="warn">excluído</Badge> : t.exit_price == null ? '—' : <b className={t.profit_r > 0 ? 'positive' : t.profit_r < 0 ? 'negative' : 'muted'}>{num(t.profit_r)}</b>,
            ])} />
          <nav aria-label="Páginas do histórico DST">
            <button type="button" disabled={loading || offset === 0} onClick={() => setOffset(Math.max(0, offset - limit))}>Anterior</button>{' '}
            <span>Página {Math.floor(offset / limit) + 1} de {Math.max(1, Math.ceil(history.total / limit))}</span>{' '}
            <button type="button" disabled={loading || offset + limit >= history.total} onClick={() => setOffset(offset + limit)}>Próxima</button>
          </nav>
        </Panel>
      </div>
      <p className="helper">Ledger persistido no SQLite do worker (reinício não perde trades nem repete barras). Sinais ao vivo abrem trades no ledger automaticamente quando o alert worker está rodando; resultados em R (risco = entrada → stop no sinal).</p>
    </Panel>
  );
}

export default function Strategies({ health }) {
  const symbols = useMemo(
    () => (health?.symbols || []).filter(s => s.status === 'mapped').map(s => s.symbol),
    [health],
  );
  const [symbol, setSymbol] = useState('XAUUSD');
  const [timeframe, setTimeframe] = useState('M15');
  const [bars, setBars] = useState(1500);
  const [demaLength, setDemaLength] = useState(200);
  const [atrPeriod, setAtrPeriod] = useState(12);
  const [atrMult, setAtrMult] = useState(3.0);
  const [sig, setSig] = useState(null);
  const [bt, setBt] = useState(null);
  const [error, setError] = useState('');
  const [loading, setLoading] = useState('');

  useEffect(() => {
    if (!symbol && symbols.length) setSymbol(symbols[0]);
  }, [symbols, symbol]);

  const evaluate = async (sym = symbol) => {
    if (typeof sym !== 'string') sym = symbol;  // guard: a future onClick={evaluate} must not send [object Object]
    setLoading('eval'); setError(''); setSig(null);
    const p = `symbol=${encodeURIComponent(sym)}&timeframe=${timeframe}&bars=${bars}&dema_length=${demaLength}&atr_period=${atrPeriod}&atr_multiplier=${atrMult}`;
    try { setSig(await api(`/api/dema-supertrend/evaluate?${p}`)); }
    catch (e) { setError(e.message); }
    finally { setLoading(''); }
  };

  const backtest = async (sym = symbol) => {
    if (typeof sym !== 'string') sym = symbol;  // same guard
    setLoading('bt'); setError(''); setBt(null);
    const p = `symbol=${encodeURIComponent(sym)}&timeframe=${timeframe}&bars=${bars}&dema_length=${demaLength}&atr_period=${atrPeriod}&atr_multiplier=${atrMult}`;
    try { setBt(await api(`/api/dema-supertrend/backtest?${p}`)); }
    catch (e) { setError(e.message); }
    finally { setLoading(''); }
  };

  return <>
    <Panel title="DEMA Supertrend — regras">
      <div className="facts">
        <span>Entrada <b>compra</b>: preço acima da DEMA(200) e Supertrend(12, 3.0) vira bullish</span>
        <span>Entrada <b>venda</b>: preço abaixo da DEMA(200) e Supertrend(12, 3.0) vira bearish</span>
        <span>Stop <b>na banda do Supertrend no sinal</b></span>
        <span>Saída: fechamento do lado oposto do Supertrend</span>
      </div>
    </Panel>

    <DstBoard selected={symbol} onSelect={setSymbol}
      onEvaluate={sym => { setSymbol(sym); evaluate(sym); }}
      onBacktest={sym => { setSymbol(sym); backtest(sym); }} />

    <DstShadowPanel />

    <Panel title="Console ao vivo"
      action={<div className="actions">
        <button type="button" onClick={() => evaluate()} disabled={!!loading || !symbol}>{loading === 'eval' ? 'Avaliando…' : 'Avaliar agora'}</button>
        <button type="button" onClick={() => backtest()} disabled={!!loading || !symbol}>{loading === 'bt' ? 'Backtest…' : 'Backtest'}</button>
      </div>}>
      <div className="filters">
        <label><span>Ativo</span>
          <input aria-label="Símbolo" list="dst-symbols" value={symbol} onChange={e => setSymbol(SHORT(e.target.value))} />
          <datalist id="dst-symbols">{symbols.map(s => <option key={s} value={s} />)}</datalist>
        </label>
        <label><span>Timeframe</span><select value={timeframe} onChange={e => setTimeframe(e.target.value)}>{TF_OPTIONS.map(t => <option key={t}>{t}</option>)}</select></label>
        <label><span>Barras</span><input type="number" min={250} max={5000} step={100} value={bars} onChange={e => setBars(Number(e.target.value) || 1500)} /></label>
        <label><span>DEMA len</span><input type="number" min={5} max={500} value={demaLength} onChange={e => setDemaLength(Number(e.target.value) || 200)} /></label>
        <label><span>ATR per.</span><input type="number" min={2} max={100} value={atrPeriod} onChange={e => setAtrPeriod(Number(e.target.value) || 12)} /></label>
        <label><span>ATR mult</span><input type="number" min={0.5} max={10} step={0.1} value={atrMult} onChange={e => setAtrMult(Number(e.target.value) || 3.0)} /></label>
      </div>
      {error && <div className="error" role="alert">{error}</div>}
      {sig && <SignalCard sig={sig} />}
    </Panel>

    {bt && <Panel title={`Backtest DEMA Supertrend — ${bt.symbol} ${timeframe} (${bt.bars} barras)`}>
      <BacktestView bt={bt} />
      <p className="helper">Resultados em múltiplos de R (risco = entrada → stop no sinal). Backtest em barras fechadas do cache; sem slippage/custo — use como leitura de comportamento, não como promessa de resultado.</p>
    </Panel>}

    <LiveLedger />
    <BacktestHistory symbol={symbol} timeframe={timeframe} />
  </>;
}
