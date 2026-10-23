import { useState } from 'react';
import { Control, REFERENCE_DISCLAIMER } from './ScenarioBacktests.jsx';

export const OPTIONS_RANGES = [
  ['window', 'Full window'],
  ['30', 'Last 30 sessions'],
  ['90', 'Last 90 sessions'],
];

export const PCR_FALLBACK_COVERAGE = ['SPX500', 'XAUUSD', 'USOIL', 'SPY', 'GLD'];

export const fmt = (value, digits = 2) =>
  value == null ? '—' : Number(value).toLocaleString('en-US', { maximumFractionDigits: digits, minimumFractionDigits: digits });

export function fmtLongDate(value) {
  if (!value) return '—';
  return new Date(value).toLocaleDateString('en-US', { month: 'short', day: 'numeric', year: 'numeric', timeZone: 'UTC' });
}

export function fmtStamp(value) {
  if (!value) return '—';
  return new Date(value).toLocaleString('en-US', { timeZone: 'UTC' });
}

export function fmtSpan(series) {
  if (!series?.length) return 'No sessions';
  return `${fmtLongDate(series[0].date)} - ${fmtLongDate(series.at(-1).date)}`;
}

export function OptionsPage({
  title,
  info,
  note,
  symbol,
  symbolLabel,
  setSymbol,
  symbols,
  range,
  setRange,
  rangeLabel,
  series,
  retrievedAt,
  details,
  children,
}) {
  return (
    <div className="op-page">
      <p className="sb-disclaimer">{REFERENCE_DISCLAIMER}</p>
      <header className="op-banner">
        <div className="op-banner-row">
          <div className="sb-brand">
            <span className="ef-brand sb-brand-mark">A1</span>
            <span className="sb-brand-text"><span className="ef-title">{title}</span></span>
            {info ? <span className="op-info" title={info} aria-label={info}>i</span> : null}
          </div>
          <div className="sb-controls">
            {setRange ? (
              <Control label={fmtSpan(series)} ariaLabel="Date range" value={range} onChange={event => setRange(event.target.value)}>
                {OPTIONS_RANGES.map(([value, label]) => <option key={value} value={value}>{label}</option>)}
              </Control>
            ) : (
              <span className="sb-select sb-select-static"><span className="sb-select-label">{rangeLabel}</span></span>
            )}
            <Control label={`Symbol: ${symbolLabel} (1)`} ariaLabel="Symbol" value={symbol} onChange={event => setSymbol(event.target.value)}>
              {symbols.map(item => <option key={item} value={item}>{item}</option>)}
            </Control>
          </div>
        </div>
        {note ? <p className="op-note">{note}</p> : null}
      </header>
      <section className="op-panel">{children}</section>
      <div className="op-foot">
        <span>Data Last Updated: {fmtStamp(retrievedAt)}</span>
        <a href="#terms">Privacy Policy</a>
      </div>
      {details}
    </div>
  );
}

export function OptionsDetails({ summary, children }) {
  return (
    <details className="sb-parity op-details">
      <summary>{summary}</summary>
      <div className="sb-parity-body">{children}</div>
    </details>
  );
}

export function OptionsStat({ label, value }) {
  return (
    <div>
      <span className="stat-label">{label}</span>
      <div className="op-stat-value">{value}</div>
    </div>
  );
}

/* ---------------- Net Options Volume (Call-Put Volume Spread) ---------------- */

export function NetOptionsVolumePage({ data, coverage, symbol, setSymbol, range, setRange }) {
  const covered = coverage?.covered_symbols || PCR_FALLBACK_COVERAGE;
  if (!data) return <div className="page"><div className="loading"><div /><div /><div /></div></div>;
  if (data.error) {
    return (
      <OptionsPage
        title="Net Options Volume (Call-Put Volume Spread)"
        symbol={symbol}
        symbolLabel={symbol}
        setSymbol={setSymbol}
        symbols={covered}
        range={range}
        setRange={setRange}
        series={[]}
        retrievedAt={null}
        details={<OptionsDetails summary="No sessions for this instrument">No captured session and no collected session exist for the symbol's option chain, so there is no call/put spread to plot. The page never estimates one: pick a symbol whose book has been captured (XAUUSD = the GOLD/GLD calibration) or enable a live chain.</OptionsDetails>}
      >
        <div className="op-empty">No options volume series for {symbol}.</div>
      </OptionsPage>
    );
  }
  const all = data.series || [];
  const days = range === 'window' ? all.length : Math.min(all.length, Number(range));
  const series = all.slice(Math.max(0, all.length - days));
  const latest = data.latest || all.at(-1) || {};
  const zone = latest.zone === 'bullish' ? 'Bullish' : latest.zone === 'bearish' ? 'Bearish' : 'Neutral';
  return (
    <OptionsPage
      title="Net Options Volume (Call-Put Volume Spread)"
      info="(call − put) / (call + put) of one session's option-chain volume for the symbol's proxy — the same book the Put-Call Ratio page reads, expressed as a signed spread."
      note="Note: Put-Call volume updates around 4-5 AM EST daily"
      symbol={symbol}
      symbolLabel={data.console_symbol || symbol}
      setSymbol={setSymbol}
      symbols={covered}
      range={range}
      setRange={setRange}
      series={series}
      retrievedAt={data.retrieved_at}
      details={
        <OptionsDetails summary={`${zone} options volume on ${fmtLongDate(latest.date)} · ${data.status === 'fixture' ? 'labeled calibration' : 'provider data'}`}>
          <p>{data.method_note}</p>
          <p>{data.note} · {data.source}</p>
          <div className="op-stats">
            <OptionsStat label="Latest spread" value={fmt(latest.net_volume_spread, 3)} />
            <OptionsStat label="Call volume" value={latest.call_volume == null ? '—' : fmt(latest.call_volume, 0)} />
            <OptionsStat label="Put volume" value={latest.put_volume == null ? '—' : fmt(latest.put_volume, 0)} />
            <OptionsStat label="Option proxy" value={data.underlying_symbol} />
            <OptionsStat label="Live sessions" value={fmt(data.live_sessions ?? 0, 0)} />
          </div>
        </OptionsDetails>
      }
    >
      <NetVolumeChart series={series} />
    </OptionsPage>
  );
}

export function NetVolumeChart({ series }) {
  if (!series.length) return <div className="empty-state">No net volume data available.</div>;
  const width = 980, height = 430, padL = 46, padR = 46, padTop = 26, padBottom = 64;
  const yMax = 0.3;
  const x = index => padL + (index / Math.max(1, series.length - 1)) * (width - padL - padR);
  const bodyTop = padTop + 18, bodyBottom = height - padBottom - 18;
  const y = value => bodyTop + (1 - Math.max(-yMax, Math.min(yMax, value)) / yMax) * (bodyBottom - bodyTop) / 2;
  const zeroY = y(0);
  const barWidth = Math.max(3, (width - padL - padR) / series.length - 3);
  const ticks = [0.3, 0.2, 0.1, 0, -0.1, -0.2, -0.3];
  const meanLine = series.map((point, index) => {
    if (index < 4) return null;
    const window = series.slice(index - 4, index + 1);
    const mean = window.reduce((sum, item) => sum + item.net_volume_spread, 0) / 5;
    return { x: x(index), y: y(mean) };
  }).filter(Boolean);
  const fmtDay = value => new Date(value).toLocaleDateString('en-US', { month: 'short', day: 'numeric', timeZone: 'UTC' });
  const labelEvery = Math.max(1, Math.ceil(series.length / 22));
  return (
    <div className="chart-box">
      <svg viewBox={`0 0 ${width} ${height}`} role="img" aria-label="Net options volume divergent bar chart">
        <defs>
          <linearGradient id="nv-bull" x1="0" y1="0" x2="0" y2="1">
            <stop offset="0%" stopColor="#2c3e8f" stopOpacity="0.9" />
            <stop offset="100%" stopColor="#121528" stopOpacity="0.9" />
          </linearGradient>
          <linearGradient id="nv-bear" x1="0" y1="0" x2="0" y2="1">
            <stop offset="0%" stopColor="#2a1214" stopOpacity="0.9" />
            <stop offset="100%" stopColor="#8f3040" stopOpacity="0.9" />
          </linearGradient>
        </defs>
        <rect x={padL} y={padTop} width={width - padL - padR} height={14} fill="#2c3e8f" opacity="0.95" />
        <text x={width - padR - 4} y={padTop + 10.5} fontSize="9.5" textAnchor="end" fill="#c9d2f2">Bullish options volume</text>
        <rect x={padL} y={height - padBottom} width={width - padL - padR} height={14} fill="#8f3040" opacity="0.95" />
        <text x={width - padR - 4} y={height - padBottom + 10.5} fontSize="9.5" textAnchor="end" fill="#f4d4d8">Bearish options volume</text>
        {ticks.map(tick => (
          <g key={tick}>
            <line x1={padL} x2={width - padR} y1={y(tick)} y2={y(tick)} stroke="var(--axis)" strokeWidth={tick === 0 ? 1.2 : 0.5} />
            <text x={padL - 6} y={y(tick) + 3} fontSize="10" textAnchor="end" fill="var(--tick)" fontFamily="Roboto Mono">{fmt(tick, 1)}</text>
            <text x={width - padR + 6} y={y(tick) + 3} fontSize="10" fill="var(--tick)" fontFamily="Roboto Mono">{fmt(tick, 1)}</text>
          </g>
        ))}
        {series.map((point, index) => {
          const spread = point.net_volume_spread;
          const barY = spread >= 0 ? y(spread) : zeroY;
          const barH = Math.max(1, Math.abs(y(spread) - zeroY));
          return (
            <rect
              key={point.date}
              x={x(index) - barWidth / 2}
              y={barY}
              width={barWidth}
              height={barH}
              fill={spread >= 0 ? 'url(#nv-bull)' : 'url(#nv-bear)'}
              stroke={spread >= 0 ? '#4963c6' : '#d25368'}
              strokeWidth="0.5"
            />
          );
        })}
        {meanLine.length >= 2 && (
          <polyline
            points={meanLine.map(p => `${p.x},${p.y}`).join(' ')}
            fill="none"
            stroke="var(--ink)"
            strokeWidth="2.2"
            vectorEffect="non-scaling-stroke"
          />
        )}
        {series.map((point, index) =>
          index % labelEvery === 0 ? (
            <text key={`x-${point.date}`} x={x(index)} y={height - padBottom + 26} fontSize="9" textAnchor="middle" fill="var(--tick)" fontFamily="Roboto Mono">
              {fmtDay(point.date)}
            </text>
          ) : null
        )}
      </svg>
      <div className="pcr-legend">
        <span><i className="swatch" style={{ background: '#2c3e8f' }} /> Bullish session volume</span>
        <span><i className="swatch" style={{ background: '#8f3040' }} /> Bearish session volume</span>
        <span><i className="swatch line" style={{ background: 'var(--ink)' }} /> 5-session smoothed spread</span>
      </div>
    </div>
  );
}

/* ---------------- Put & Call Walls ---------------- */

export function PutCallWallsPage({ data, coverage, symbol, setSymbol }) {
  const covered = coverage?.covered_symbols || PCR_FALLBACK_COVERAGE;
  if (!data) return <div className="page"><div className="loading"><div /><div /><div /></div></div>;
  const strikes = data.strikes || [];
  const empty = !strikes.length;
  const bookDate = fmtLongDate((data.retrieved_at || '').slice(0, 10));
  const wallText = wall =>
    wall ? `${fmt(wall.strike, 2)} (${fmt(wall.open_interest, 0)} OI${wall.distance_pct == null ? '' : `, ${wall.distance_pct > 0 ? '+' : ''}${fmt(wall.distance_pct, 2)}%`})` : 'none in window';
  return (
    <OptionsPage
      title="Put & Call Walls"
      info={`Per-strike open interest of the ${data.underlying_symbol} chain around spot. ${data.method_note}`}
      symbol={symbol}
      symbolLabel={data.console_symbol || symbol}
      setSymbol={setSymbol}
      symbols={covered}
      rangeLabel={bookDate}
      series={[]}
      retrievedAt={data.retrieved_at}
      details={
        <OptionsDetails
          summary={empty ? (data.status_note || 'No open-interest book available') : `Put wall ${wallText(data.put_wall)} · Call wall ${wallText(data.call_wall)} · ${data.strikes.length} strikes · ${data.expirations} expirations`}
        >
          <p>{data.method_note}</p>
          <p>Source: {data.source}. Spot: {data.spot == null ? 'unavailable' : fmt(data.spot, 2)} — {data.spot_source || 'no quote in the chain response'}.</p>
          {data.status_note && <p>{data.status_note}</p>}
          {data.warnings?.length ? <p>Provider notices: {data.warnings.join(' · ')}.</p> : null}
          <div className="op-stats">
            <OptionsStat label="Put wall" value={wallText(data.put_wall)} />
            <OptionsStat label="Call wall" value={wallText(data.call_wall)} />
            <OptionsStat label="Total put OI" value={fmt(data.total_put_oi, 0)} />
            <OptionsStat label="Total call OI" value={fmt(data.total_call_oi, 0)} />
            <OptionsStat label="Put/call OI" value={data.put_call_oi_ratio == null ? '—' : fmt(data.put_call_oi_ratio, 3)} />
          </div>
          {!empty && (
            <table className="sb-parity-table">
              <thead><tr><th>Side</th><th>Strike</th><th>Open interest</th><th>Volume</th><th>Distance</th></tr></thead>
              <tbody>
                {(data.put_levels || []).map(level => (
                  <tr key={`p-${level.strike}`}>
                    <td>Put</td><td className="sb-num">{fmt(level.strike, 2)}</td><td className="sb-num">{fmt(level.open_interest, 0)}</td>
                    <td className="sb-num">{fmt(level.volume, 0)}</td><td className="sb-num">{level.distance_pct == null ? '—' : `${fmt(level.distance_pct, 2)}%`}</td>
                  </tr>
                ))}
                {(data.call_levels || []).map(level => (
                  <tr key={`c-${level.strike}`}>
                    <td>Call</td><td className="sb-num">{fmt(level.strike, 2)}</td><td className="sb-num">{fmt(level.open_interest, 0)}</td>
                    <td className="sb-num">{fmt(level.volume, 0)}</td><td className="sb-num">{level.distance_pct == null ? '—' : `${fmt(level.distance_pct, 2)}%`}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </OptionsDetails>
      }
    >
      <WallsChart strikes={strikes} spot={data.spot} putWall={data.put_wall} callWall={data.call_wall} statusNote={data.status_note} />
    </OptionsPage>
  );
}

export function WallsChart({ strikes, spot, putWall, callWall, statusNote }) {
  if (!strikes?.length) return <div className="op-empty">{statusNote || 'No open-interest book available.'}</div>;
  const rows = [...strikes].sort((a, b) => b.strike - a.strike);
  const putMax = Math.max(1, ...rows.map(row => row.put_oi));
  const callMax = Math.max(1, ...rows.map(row => row.call_oi));
  const width = 980, rowH = 20, padTop = 34, padBottom = 34, padL = 16, padR = 16, labelW = 104;
  const height = padTop + rows.length * rowH + padBottom;
  const plotLeft = padL, plotRight = width - padR, plotWidth = plotRight - plotLeft;
  const span = (plotWidth - labelW) / 2;
  const putRight = plotLeft + span, callLeft = putRight + labelW, labelX = plotLeft + plotWidth / 2;
  const barH = Math.max(5, rowH - 7);
  const spotY = spot == null ? null : padTop + rows.filter(row => row.strike >= spot).length * rowH;
  const wallHit = (wall, row) => Boolean(wall && wall.strike === row.strike);
  const fmtOi = value => (value >= 1000 ? `${fmt(value / 1000, 0)}k` : fmt(value, 0));
  return (
    <div className="chart-box op-walls">
      <svg viewBox={`0 0 ${width} ${height}`} role="img" aria-label="Put and call open interest by strike">
        <text x={plotLeft} y={14} fontSize="10" fill="var(--tick)" fontFamily="Roboto Mono">← Put open interest</text>
        <text x={plotRight} y={14} fontSize="10" textAnchor="end" fill="var(--tick)" fontFamily="Roboto Mono">Call open interest →</text>
        <rect x={putRight} y={padTop - 8} width={labelW} height={rows.length * rowH + 8} fill="#26252a" />
        {rows.map((row, index) => {
          const y = padTop + index * rowH;
          const putWidth = (row.put_oi / putMax) * span;
          const callWidth = (row.call_oi / callMax) * span;
          const putWallHit = wallHit(putWall, row);
          const callWallHit = wallHit(callWall, row);
          return (
            <g key={row.strike}>
              <text x={labelX} y={y + barH - 1} fontSize="9.5" textAnchor="middle" fill={putWallHit || callWallHit ? '#fff' : 'var(--tick)'} fontFamily="Roboto Mono">
                {fmt(row.strike, 2)}
              </text>
              <rect x={putRight - putWidth} y={y} width={Math.max(1, putWidth)} height={barH} fill="#ef6261" opacity={putWallHit ? 1 : 0.8} />
              <rect x={callLeft} y={y} width={Math.max(1, callWidth)} height={barH} fill="#5b8def" opacity={callWallHit ? 1 : 0.8} />
              {putWallHit && <rect x={putRight - putWidth - 2} y={y - 1} width={putWidth + 2} height={barH + 2} fill="none" stroke="#fff" strokeWidth="1" />}
              {callWallHit && <rect x={callLeft - 1} y={y - 1} width={callWidth + 2} height={barH + 2} fill="none" stroke="#fff" strokeWidth="1" />}
              {putWallHit && <text x={putRight - 6} y={y + barH - 1} fontSize="9" textAnchor="end" fill="#fff" fontFamily="Roboto Mono">PUT WALL {fmtOi(row.put_oi)}</text>}
              {callWallHit && <text x={callLeft + 6} y={y + barH - 1} fontSize="9" fill="#fff" fontFamily="Roboto Mono">CALL WALL {fmtOi(row.call_oi)}</text>}
            </g>
          );
        })}
        {spotY != null && (
          <>
            <line x1={plotLeft} x2={putRight} y1={spotY} y2={spotY} stroke="#f4f2f7" strokeWidth="1.4" strokeDasharray="5 4" />
            <line x1={callLeft} x2={plotRight} y1={spotY} y2={spotY} stroke="#f4f2f7" strokeWidth="1.4" strokeDasharray="5 4" />
            <text x={labelX} y={spotY - 5} fontSize="10" textAnchor="middle" fill="#f4f2f7" fontFamily="Roboto Mono">Spot {fmt(spot, 2)}</text>
          </>
        )}
        <text x={plotLeft} y={height - 8} fontSize="10" fill="var(--tick)" fontFamily="Roboto Mono">{fmtOi(putMax)}</text>
        <text x={labelX} y={height - 8} fontSize="10" textAnchor="middle" fill="var(--tick)" fontFamily="Roboto Mono">open interest</text>
        <text x={plotRight} y={height - 8} fontSize="10" textAnchor="end" fill="var(--tick)" fontFamily="Roboto Mono">{fmtOi(callMax)}</text>
      </svg>
      <div className="pcr-legend">
        <span><i className="swatch" style={{ background: '#ef6261' }} /> Put open interest</span>
        <span><i className="swatch" style={{ background: '#5b8def' }} /> Call open interest</span>
        <span><i className="swatch line" style={{ background: '#f4f2f7' }} /> Spot</span>
        <span><i className="swatch" style={{ background: 'transparent', border: '1px solid #fff' }} /> Wall</span>
        <span>put side scaled to {fmtOi(putMax)} · call side to {fmtOi(callMax)}</span>
      </div>
    </div>
  );
}

/* ---------------- Phase 7: Put-Call Ratio (5-day MA) ---------------- */

export function PcrPage({ data, positioning, coverage, symbol, setSymbol, range, setRange }) {
  if (!data) return <div className="page"><div className="loading"><div /><div /><div /></div></div>;
  const covered = coverage?.covered_symbols || PCR_FALLBACK_COVERAGE;
  const all = data.series || [];
  const days = range === 'window' ? all.length : Math.min(all.length, Number(range));
  const series = all.slice(Math.max(0, all.length - days));
  const thresholds = data.thresholds;
  const building = data.latest_pcr_5d_ma == null;
  const latest = all.at(-1) || {};
  const zone = (data.current_sentiment || '').replaceAll('_', ' ');
  const zoneLabel = building ? 'History building' : zone ? zone.charAt(0).toUpperCase() + zone.slice(1) : 'No zone';
  return (
    <OptionsPage
      title="Put-Call Ratio (5 day MA)"
      info={`Daily put/call volume ratio plotted against the reference sentiment thresholds. ${data.method_note}`}
      symbol={symbol}
      symbolLabel={data.console_symbol || symbol}
      setSymbol={setSymbol}
      symbols={covered}
      range={range}
      setRange={setRange}
      series={series}
      retrievedAt={data.retrieved_at}
      details={
        <OptionsDetails summary={`${zoneLabel} · High Put ≥ ${fmt(thresholds.high_put_volume, 2)} · High Call ≤ ${fmt(thresholds.high_call_volume, 2)}`}>
          <p>{data.method_note}</p>
          <p>Thresholds: {data.thresholds_basis || 'the reference levels used provisionally'}. Source: {data.source}{data.provider ? ` · ${data.provider.name} (${data.provider.environment}) · ${data.provider.history_rows} stored sessions` : ''}.</p>
          {building && <p>Live collection started recently: the 5-day average and the sentiment zone appear after five stored sessions — a partial window is never averaged.</p>}
          {data.warnings?.length ? <p>Provider notices: {data.warnings.join(' · ')}.</p> : null}
          <div className="op-stats">
            <OptionsStat label="Current PCR (5d MA)" value={data.latest_pcr_5d_ma == null ? '—' : fmt(data.latest_pcr_5d_ma, 3)} />
            <OptionsStat label="Sentiment zone" value={zone || '—'} />
            <OptionsStat label="Latest session PCR" value={fmt(latest.pcr_raw, 3)} />
            <OptionsStat label="Put volume" value={latest.put_volume == null ? '—' : fmt(latest.put_volume, 0)} />
            <OptionsStat label="Call volume" value={latest.call_volume == null ? '—' : fmt(latest.call_volume, 0)} />
          </div>
          {positioning && (
            <div className="op-stats">
              <OptionsStat label="Call share" value={positioning.positioning.call_share_pct == null ? '—' : `${fmt(positioning.positioning.call_share_pct, 2)}%`} />
              <OptionsStat label="Put share" value={positioning.positioning.put_share_pct == null ? '—' : `${fmt(positioning.positioning.put_share_pct, 2)}%`} />
              <OptionsStat label="Net PCR" value={positioning.positioning.net_pcr == null ? '—' : fmt(positioning.positioning.net_pcr, 3)} />
              <OptionsStat label="Positioning window" value={positioning.positioning.window} />
            </div>
          )}
        </OptionsDetails>
      }
    >
      <PcrChart series={series} thresholds={thresholds} />
    </OptionsPage>
  );
}

export function PcrChart({ series, thresholds }) {
  const [hoverIndex, setHoverIndex] = useState(null);
  if (!series.length) return <div className="empty-state">No PCR data available.</div>;
  const width = 960, height = 420, padL = 46, padR = 46, padTop = 30, padBottom = 30;
  const yMax = 1.6;
  const x = index => padL + (index / Math.max(1, series.length - 1)) * (width - padL - padR);
  const y = value => padTop + (1 - Math.max(0, Math.min(yMax, value)) / yMax) * (height - padTop - padBottom);
  const maPoints = series.map((point, index) => ({ ...point, index })).filter(point => point.pcr_5d_ma != null);
  const rawPoints = series.map((point, index) => ({ ...point, index })).filter(point => point.pcr_5d_ma == null);
  const line = maPoints.map(point => `${x(point.index)},${y(point.pcr_5d_ma)}`).join(' ');
  const ticks = [0.0, 0.2, 0.4, 0.6, 0.8, 1.0, 1.2, 1.4, 1.6];
  const fmtDay = value => value.toLocaleDateString('en-US', { month: 'short', day: 'numeric', timeZone: 'UTC' });
  const labelEvery = Math.max(1, Math.ceil(series.length / 8));

  const handleMouseMove = (e) => {
    const rect = e.currentTarget.getBoundingClientRect();
    const svgX = ((e.clientX - rect.left) / rect.width) * width;
    if (svgX < padL || svgX > width - padR) {
      setHoverIndex(null);
      return;
    }
    const ratio = (svgX - padL) / (width - padL - padR);
    const index = Math.max(0, Math.min(series.length - 1, Math.round(ratio * (series.length - 1))));
    setHoverIndex(index);
  };

  const hovered = hoverIndex != null ? series[hoverIndex] : null;

  return (
    <div className="chart-box pcr-chart" style={{ position: 'relative' }}>
      <svg
        viewBox={`0 0 ${width} ${height}`}
        role="img"
        aria-label="Put-Call Ratio 5-day moving average chart"
        onMouseMove={handleMouseMove}
        onMouseLeave={() => setHoverIndex(null)}
        style={{ cursor: 'crosshair' }}
      >
        <defs>
          <linearGradient id="pcr-bg" x1="0" y1="0" x2="0" y2="1">
            <stop offset="0%" stopColor="var(--pcr-zone-top)" stopOpacity="0.95" />
            <stop offset="52%" stopColor="var(--pcr-zone-mid)" stopOpacity="0.9" />
            <stop offset="100%" stopColor="var(--pcr-bull-bottom)" stopOpacity="0.95" />
          </linearGradient>
        </defs>
        <rect x={padL} y={y(yMax)} width={width - padL - padR} height={y(0) - y(yMax)} fill="url(#pcr-bg)" />
        {ticks.map(tick => (
          <g key={tick}>
            <line x1={padL} x2={width - padR} y1={y(tick)} y2={y(tick)} stroke="var(--axis)" strokeWidth={tick === 0 ? 1 : 0.5} />
            <text x={padL - 6} y={y(tick) + 3} fontSize="10" textAnchor="end" fill="var(--tick)" fontFamily="Roboto Mono">{fmt(tick, 1)}</text>
            <text x={width - padR + 6} y={y(tick) + 3} fontSize="10" fill="var(--tick)" fontFamily="Roboto Mono">{fmt(tick, 1)}</text>
          </g>
        ))}
        <line x1={padL} x2={width - padR} y1={y(thresholds.high_put_volume)} y2={y(thresholds.high_put_volume)} stroke="var(--red)" strokeDasharray="6 4" strokeWidth="1.5" />
        <line x1={padL} x2={width - padR} y1={y(thresholds.high_call_volume)} y2={y(thresholds.high_call_volume)} stroke="var(--blue)" strokeDasharray="6 4" strokeWidth="1.5" />
        
        {/* Threshold tags */}
        <g className="pcr-badge" transform={`translate(${padL}, ${y(thresholds.high_put_volume) - 20})`}>
          <rect width="116" height="16" rx="2" fill="var(--red)" opacity="0.95" />
          <text x="6" y="11.5" fontSize="9.5" fill="#fff">High Put Volume</text>
        </g>
        <g className="pcr-badge" transform={`translate(${padL}, ${y(thresholds.high_call_volume) - 20})`}>
          <rect width="122" height="16" rx="2" fill="var(--blue)" opacity="0.95" />
          <text x="6" y="11.5" fontSize="9.5" fill="#fff">High Call Volume</text>
        </g>
        
        {/* Zone captions */}
        <g className="pcr-badge" transform={`translate(${width - padR - 132}, ${y(yMax) + 8})`}>
          <rect width="132" height="16" rx="2" fill="#8f2c22" opacity="0.9" />
          <text x="66" y="11.5" fontSize="9.5" textAnchor="middle" fill="#f4d8d4">BEARISH SENTIMENT</text>
        </g>
        <g className="pcr-badge" transform={`translate(${width - padR - 128}, ${y(0) - 22})`}>
          <rect width="128" height="16" rx="2" fill="#2f5bbf" opacity="0.9" />
          <text x="64" y="11.5" fontSize="9.5" textAnchor="middle" fill="#dbe4f8">BULLISH SENTIMENT</text>
        </g>

        {maPoints.length >= 2 && <polyline points={line} fill="none" stroke="var(--ink)" strokeWidth="2.5" vectorEffect="non-scaling-stroke" />}
        {maPoints.map(point => <circle key={point.date} cx={x(point.index)} cy={y(point.pcr_5d_ma)} r={maPoints.length < 12 ? 3 : 2.2} fill="var(--ink)" />)}
        {rawPoints.filter(point => point.pcr_raw != null).map(point => <circle key={point.date} cx={x(point.index)} cy={y(point.pcr_raw)} r="2" fill="var(--tick)" opacity="0.7" />)}
        {!maPoints.length && <text x={width / 2} y={height / 2} fontSize="13" textAnchor="middle" fill="var(--muted)">5-day MA appears after 5 stored sessions — raw PCR shown as dots</text>}
        {series.map((point, index) =>
          index % labelEvery === 0 ? (
            <text key={`x-${point.date}`} x={x(index)} y={height - 8} fontSize="10" textAnchor="middle" fill="var(--tick)" fontFamily="Roboto Mono">{fmtDay(new Date(point.date))}</text>
          ) : null
        )}

        {/* Interactive Hover Crosshair and Card Tooltip */}
        {hovered && (
          <g className="pcr-hover-overlay" pointerEvents="none">
            <line x1={x(hoverIndex)} x2={x(hoverIndex)} y1={padTop} y2={height - padBottom} stroke="#ffffff" strokeDasharray="3 3" strokeWidth="1.2" opacity="0.75" />
            {hovered.pcr_5d_ma != null && (
              <circle cx={x(hoverIndex)} cy={y(hovered.pcr_5d_ma)} r="5.5" fill="#fff" stroke="#1c1f2e" strokeWidth="2.5" />
            )}
            {hovered.pcr_raw != null && (
              <circle cx={x(hoverIndex)} cy={y(hovered.pcr_raw)} r="4" fill="#a0aec0" stroke="#1c1f2e" strokeWidth="2" />
            )}
            <g transform={`translate(${Math.min(width - padR - 190, Math.max(padL + 10, x(hoverIndex) - 95))}, ${padTop + 24})`}>
              <rect width="190" height="96" rx="6" fill="#131622" fillOpacity="0.94" stroke="#33384f" strokeWidth="1" />
              <text x="12" y="19" fontSize="11" fontWeight="bold" fill="#fff">{fmtLongDate(hovered.date)}</text>
              <text x="12" y="37" fontSize="10.5" fill="#a0aec0">5d MA: <tspan fill="#fff" fontWeight="600">{hovered.pcr_5d_ma != null ? fmt(hovered.pcr_5d_ma, 3) : 'pending'}</tspan></text>
              <text x="12" y="53" fontSize="10.5" fill="#a0aec0">Raw PCR: <tspan fill="#fff">{hovered.pcr_raw != null ? fmt(hovered.pcr_raw, 3) : '—'}</tspan></text>
              <text x="12" y="69" fontSize="10" fill="#718096">Put: {hovered.put_volume != null ? fmt(hovered.put_volume, 0) : '—'} · Call: {hovered.call_volume != null ? fmt(hovered.call_volume, 0) : '—'}</text>
              <text x="12" y="86" fontSize="10" fontWeight="600" fill={hovered.sentiment_zone === 'bearish' ? 'var(--red)' : hovered.sentiment_zone === 'bullish' ? 'var(--blue)' : '#a0aec0'}>
                Zone: {hovered.sentiment_zone ? hovered.sentiment_zone.toUpperCase() : 'NEUTRAL'}
              </text>
            </g>
          </g>
        )}
      </svg>
      <div className="pcr-legend">
        <span><i className="swatch" style={{ background: 'var(--pcr-zone-top)' }} /> Bearish sentiment</span>
        <span><i className="swatch" style={{ background: 'var(--pcr-bull-bottom)' }} /> Bullish sentiment</span>
        <span><i className="swatch line" style={{ background: 'var(--ink)' }} /> PCR 5-day MA</span>
        <span><i className="swatch" style={{ background: 'var(--tick)' }} /> Raw session PCR</span>
      </div>
    </div>
  );
}
