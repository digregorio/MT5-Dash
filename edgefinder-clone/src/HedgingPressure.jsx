/* Hedging Pressure (file 055) — COT hedgers vs speculators.
 *
 * One page, four blocks, in the order a desk reads a spec:
 *   1. the book right now (longs / shorts / flat, weights, gross, neutrality, causality);
 *   2. the double sort table (HP per group, ranks, side);
 *   3. the gates: pre-live checks + kill switch;
 *   4. the paper tape: overlapping 6-month books and per-symbol HP history.
 * Visual language follows the COT pages (canvas #2e2d33, header #4b4952,
 * blue rgb(63,72,204) for long/bullish, red rgb(238,98,98) for short/bearish).
 */
import { useMemo } from 'react';

const BLUE = '63,72,204';
const RED = '238,98,98';

const pct = (v, digits = 1) => v == null ? '—' : `${(v * 100).toFixed(digits)}%`;
const num = v => v == null ? '—' : Number(v).toLocaleString('en-US', { maximumFractionDigits: 0 });
const signed = (v, digits = 2) => v == null ? '—' : `${v > 0 ? '+' : ''}${(v * 100).toFixed(digits)}%`;

function Stamp({ label, value, tone }) {
  return <div className={`hp-stamp ${tone || ''}`}><span>{label}</span><strong>{value}</strong></div>;
}

function Gauge({ value, color }) {
  const width = 120, height = 10;
  return <svg className="hp-gauge" viewBox={`0 0 ${width} ${height}`} role="img" aria-label={`hedging pressure ${pct(value)}`}>
    <rect x="0" y="0" width={width} height={height} fill="#3a3840" />
    <rect x="0" y="0" width={Math.max(0, Math.min(1, value ?? 0)) * width} height={height} fill={`rgba(${color},0.9)`} />
    <line x1={width / 2} x2={width / 2} y1="0" y2={height} stroke="#8f8d96" strokeDasharray="2 2" />
  </svg>;
}

function EquityCurve({ points }) {
  if (!points?.length) return <div className="hp-empty">No formations with enough stored prices for a paper tape yet.</div>;
  const width = 1160, height = 260, padL = 62, padR = 24, padT = 16, padB = 34;
  const plotW = width - padL - padR, plotH = height - padT - padB;
  const eq = points.map(p => p.equity);
  const min = Math.min(...eq, 1), max = Math.max(...eq, 1);
  const y = v => padT + (max - v) / Math.max(1e-9, max - min) * plotH;
  const x = i => padL + (i / Math.max(1, points.length - 1)) * plotW;
  const path = points.map((p, i) => `${i ? 'L' : 'M'}${x(i)},${y(p.equity)}`).join(' ');
  const dd = points.map((p, i) => `${i ? 'L' : 'M'}${x(i)},${padT + plotH - Math.max(0, -p.drawdown) / Math.max(1e-9, max - min) * plotH}`).join(' ');
  return <svg viewBox={`0 0 ${width} ${height}`} className="hp-svg" role="img" aria-label="paper equity of the hedging pressure book">
    {[0, 0.5, 1].map(t => <g key={t}>
      <line x1={padL} x2={width - padR} y1={padT + t * plotH} y2={padT + t * plotH} stroke="#4b4952" strokeDasharray="3 5" />
      <text x={padL - 8} y={padT + t * plotH + 4} textAnchor="end" fontSize="12" fill="#bdbdbd">{(max - t * (max - min)).toFixed(2)}</text>
    </g>)}
    <line x1={padL} x2={width - padR} y1={y(1)} y2={y(1)} stroke="#8f8d96" />
    <path d={dd} fill="none" stroke={`rgba(${RED},0.55)`} strokeWidth="1.5" />
    <path d={path} fill="none" stroke={`rgba(${BLUE},1)`} strokeWidth="2.5" />
    {points.filter((_, i) => i % Math.ceil(points.length / 8) === 0).map((p, i) => <text key={p.asof} x={x(points.indexOf(p))} y={height - 10} textAnchor="middle" fontSize="12" fill="#8f8d96">{p.asof.slice(0, 7)}</text>)}
  </svg>;
}

function HpHistory({ data }) {
  if (!data) return <div className="hp-empty">Loading history…</div>;
  const points = data.points || [];
  if (!points.length) return <div className="hp-empty">No prints for {data.symbol}.</div>;
  const width = 1160, height = 220, padL = 52, padR = 24, padT = 14, padB = 30;
  const plotW = width - padL - padR, plotH = height - padT - padB;
  const x = i => padL + (i / Math.max(1, points.length - 1)) * plotW;
  const y = v => padT + (1 - (v ?? 0.5)) * plotH;
  const line = key => points.map((p, i) => `${i ? 'L' : 'M'}${x(i)},${y(p[key])}`).join(' ');
  const last = points.at(-1);
  return <>
    <div className="cot-mini-cards">
      <div className="cot-mini"><span>Speculator HP</span><strong className="cot-pos">{pct(last.hp_speculators)}</strong></div>
      <div className="cot-mini"><span>Hedger HP</span><strong className="cot-neg">{pct(last.hp_hedgers)}</strong></div>
      <div className="cot-mini"><span>Report</span><strong>{last.report_date}</strong></div>
      <div className="cot-mini"><span>Published</span><strong>{last.published_date || '—'}</strong></div>
      <div className="cot-mini"><span>Open interest</span><strong>{num(last.open_interest)}</strong></div>
    </div>
    <svg viewBox={`0 0 ${width} ${height}`} className="hp-svg" role="img" aria-label={`${data.symbol} hedging pressure history`}>
      {[0, 0.25, 0.5, 0.75, 1].map(t => <g key={t}>
        <line x1={padL} x2={width - padR} y1={padT + t * plotH} y2={padT + t * plotH} stroke="#4b4952" strokeDasharray="3 5" />
        <text x={padL - 8} y={padT + t * plotH + 4} textAnchor="end" fontSize="12" fill="#bdbdbd">{100 - t * 100}%</text>
      </g>)}
      <path d={line('hp_speculators')} fill="none" stroke={`rgba(${BLUE},1)`} strokeWidth="2" />
      <path d={line('hp_hedgers')} fill="none" stroke={`rgba(${RED},1)`} strokeWidth="2" />
      <text x={padL} y={height - 8} fontSize="12" fill="#8f8d96">{points[0].report_date}</text>
      <text x={width - padR} y={height - 8} fontSize="12" fill="#8f8d96" textAnchor="end">{last.report_date}</text>
    </svg>
    <div className="hp-legend"><span><i style={{ background: `rgb(${BLUE})` }} />Speculators (non-commercial) HP</span><span><i style={{ background: `rgb(${RED})` }} />Hedgers (commercial) HP</span><span>HP = longs / (longs + shorts) · spreading excluded</span></div>
  </>;
}

export function HedgingPressurePage({ data, history, symbol, onSelectSymbol }) {
  if (!data) return <div className="cot-page"><div className="cot-loading">Loading Hedging Pressure study…</div></div>;
  const rows = data.rows || [];
  const book = data.book || {};
  const bt = data.backtest;
  const kill = data.kill_switch || {};
  const sideTone = side => side === 'long' ? 'hp-long' : side === 'short' ? 'hp-short' : '';
  const ordered = useMemo(() => [...rows].sort((a, b) => (b.hp_speculators ?? -1) - (a.hp_speculators ?? -1)), [rows]);
  const statusTone = data.status === 'live' ? 'ok' : data.status === 'fixture' ? 'bad' : 'warn';
  return <div className="cot-page hp-page">
    <div className="cot-head">
      <div className="cot-head-main">
        <h1>Hedging Pressure</h1>
        <span className="cot-sub">{data.study} · {data.horizon}</span>
      </div>
      <div className="cot-stamps">
        <Stamp label="Data" value={data.status?.toUpperCase()} tone={statusTone} />
        <Stamp label="Newest public report" value={book.newest_public_report || '—'} />
        <Stamp label="As of (formation)" value={book.asof} />
      </div>
    </div>

    <p className="hp-mechanism">{data.mechanism} Field map: <b>{data.field_map?.hedgers?.label}</b> = hedgers, <b>{data.field_map?.speculators?.label}</b> = speculators · {data.field_map?.report}. Clock: {data.field_map?.clock}.</p>

    <section className="hp-grid">
      <div className="hp-card">
        <h3>Zero-cost book</h3>
        <div className="hp-book">
          <div><span className="hp-long">LONG · speculators long, hedgers short</span>{book.longs?.length ? book.longs.map(s => <b key={s}>{s} {signed(book.weights?.[s], 1)}</b>) : <em>none</em>}</div>
          <div><span className="hp-short">SHORT · speculators short, hedgers long</span>{book.shorts?.length ? book.shorts.map(s => <b key={s}>{s} {signed(book.weights?.[s], 1)}</b>) : <em>none</em>}</div>
          <div><span>FLAT</span>{book.flat?.length ? <em>{book.flat.join(', ')}</em> : <em>—</em>}</div>
        </div>
        <div className="hp-facts">
          <span>Σ|w| = <b>{book.gross?.toFixed(2)}</b></span>
          <span>Σw = 0: <b className={book.dollar_neutral ? 'ok' : 'bad'}>{book.dollar_neutral ? 'yes' : 'no'}</b></span>
          <span>Causal: <b className={book.causal ? 'ok' : 'bad'}>{book.causal ? 'every report public before fill' : 'LOOK-AHEAD'}</b></span>
          {book.reason ? <span className="warn">{book.reason}</span> : null}
          {!book.longs?.length || !book.shorts?.length ? <span className="warn">One side is empty → the book is flat (no zero-cost pair exists this formation).</span> : null}
        </div>
      </div>
      <div className={`hp-card hp-kill ${kill.triggered ? 'triggered' : ''}`}>
        <h3>Kill switch {kill.triggered ? '· TRIGGERED — book flat' : '· armed'}</h3>
        <ul>
          {(kill.reasons || []).map(r => <li key={r}>{r}</li>)}
          {!kill.reasons?.length ? <li>No trigger: report age ≤ {kill.max_report_age_days} d, paper drawdown within {pct(kill.max_drawdown, 0)}.</li> : null}
        </ul>
        <h3>Pre-live gates</h3>
        <ul className="hp-gates">
          {(data.pre_live_checks || []).map(c => <li key={c.question} className={c.passed === true ? 'ok' : c.passed === false ? 'bad' : ''}>
            <b>{c.passed === true ? '✓' : c.passed === false ? '✕' : '·'} {c.question}</b><span>{c.answer}</span>
          </li>)}
        </ul>
      </div>
    </section>

    <div className="cot-table-wrap">
      <table className="cot-table hp-table">
        <thead><tr>
          <th>Name</th><th>Side</th><th>Weight</th><th>Speculator HP</th><th>Spec rank</th><th>Hedger HP</th><th>Hedger rank</th>
          <th>Spec long</th><th>Spec short</th><th>Hedger long</th><th>Hedger short</th><th>Open interest</th><th>Report → published</th>
        </tr></thead>
        <tbody>
          {ordered.map(r => <tr key={r.symbol} className={sideTone(r.side)} onClick={() => onSelectSymbol?.(r.symbol)} style={{ cursor: 'pointer' }}>
            <td><b>{r.symbol}</b>{r.status === 'missing' ? <small> · missing: {r.reason}</small> : null}</td>
            <td className={sideTone(r.side)}>{r.side.toUpperCase()}</td>
            <td>{r.weight ? signed(r.weight, 1) : '—'}</td>
            <td><div className="hp-cell"><Gauge value={r.hp_speculators} color={BLUE} />{pct(r.hp_speculators)}</div></td>
            <td>{r.spec_rank == null ? '—' : r.spec_rank.toFixed(2)}</td>
            <td><div className="hp-cell"><Gauge value={r.hp_hedgers} color={RED} />{pct(r.hp_hedgers)}</div></td>
            <td>{r.hedger_rank == null ? '—' : r.hedger_rank.toFixed(2)}</td>
            <td>{num(r.spec_long)}</td><td>{num(r.spec_short)}</td><td>{num(r.hedger_long)}</td><td>{num(r.hedger_short)}</td><td>{num(r.open_interest)}</td>
            <td>{r.report_date || '—'} → {r.published_date || '—'}</td>
          </tr>)}
        </tbody>
      </table>
    </div>

    {bt ? <section className="hp-card">
      <h3>Paper tape · overlapping {bt.hold_days}-day books formed every {bt.formation_step_days} trading days · {bt.cost_bps} bps per unit gross each way</h3>
      <div className="cot-mini-cards">
        <div className="cot-mini"><span>Formations</span><strong>{bt.formations} ({bt.traded_formations} traded · {bt.flat_formations} flat)</strong></div>
        <div className="cot-mini"><span>Mean net / hold</span><strong className={bt.mean_net_return_per_hold >= 0 ? 'cot-pos' : 'cot-neg'}>{signed(bt.mean_net_return_per_hold)}</strong></div>
        <div className="cot-mini"><span>Hit rate</span><strong>{bt.hit_rate == null ? '—' : pct(bt.hit_rate, 0)}</strong></div>
        <div className="cot-mini"><span>Sharpe-like (ann.)</span><strong>{bt.sharpe_like ?? '—'}</strong></div>
        <div className="cot-mini"><span>Max drawdown</span><strong className="cot-neg">{signed(bt.max_drawdown)}</strong></div>
        <div className="cot-mini"><span>Kill switch fired</span><strong>{bt.kill_switch_triggered_at || 'never'}</strong></div>
      </div>
      <EquityCurve points={bt.equity_curve} />
      <p className="hp-note">{bt.price_proxy_note}</p>
      {bt.recent?.length ? <div className="cot-table-wrap"><table className="cot-table hp-table hp-recent">
        <thead><tr><th>Formation</th><th>Longs</th><th>Shorts</th><th>Gross return</th><th>Costs</th><th>Net</th><th>Legs</th></tr></thead>
        <tbody>{[...bt.recent].reverse().map(f => <tr key={f.asof}>
          <td>{f.asof}</td><td className="hp-long">{f.longs.join(', ') || '—'}</td><td className="hp-short">{f.shorts.join(', ') || '—'}</td>
          <td>{f.flat ? 'flat' : signed(f.gross_return)}</td><td>{f.flat ? '—' : signed(-f.costs)}</td><td className={f.net_return >= 0 ? 'cot-pos' : 'cot-neg'}>{f.flat ? '—' : signed(f.net_return)}</td>
          <td><small>{f.legs.map(l => `${l.symbol} ${l.entry_date}→${l.exit_date} ${signed(l.leg_return, 1)}`).join(' · ')}</small></td>
        </tr>)}</tbody>
      </table></div> : null}
    </section> : null}

    <section className="hp-card">
      <div className="cot-symbol-row">
        <h3>HP history</h3>
        <label className="cot-picker"><span>Symbol :</span>
          <select value={symbol} onChange={e => onSelectSymbol?.(e.target.value)}>{(data.universe || []).map(s => <option key={s} value={s}>{s}</option>)}</select>
        </label>
      </div>
      <HpHistory data={history} />
    </section>

    <div className="cot-foot">
      <span>{data.field_map?.report} · {data.license_scope}</span>
      <span>{data.disclaimer}</span>
    </div>
  </div>;
}

export default HedgingPressurePage;
