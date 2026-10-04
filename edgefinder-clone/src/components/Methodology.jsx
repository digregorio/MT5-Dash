import { PageHeader } from './ui.jsx';

export function Methodology() {
  return <div className="page">
    <PageHeader eyebrow="Transparent by default" title="Methodology" description="The score is an original development model — it is not presented as the private formula behind any reference product." />
    <section className="card">
      <div className="card-header"><div><span className="caption">Factor model</span><h2>What contributes to the score</h2></div><span className="caption">edgefinder-v0 · −10..+10</span></div>
      <div className="table-wrap"><table className="data-table">
        <thead><tr><th>Factor</th><th className="num">Weight</th><th>Formula</th><th>Source</th></tr></thead>
        <tbody>{[['Technical trend', '35%', 'Daily chart SMA(3) vs SMA(14) crossover', 'Price history'], ['Momentum', '15%', 'RSI and rolling return normalized to −1..+1', 'Price history'], ['Volatility regime', '15%', 'ATR and realized volatility; direction-neutral', 'Price history'], ['Macro context', '25%', 'Asset-specific rates, dollar, and event relationships', 'FRED / fixture'], ['Positioning & sentiment', '10%', 'Disabled until an approved source is connected', 'Not connected']].map(row => <tr key={row[0]} style={{ cursor: 'default' }}><td><span className="asset-cell"><strong>{row[0]}</strong></span></td><td className="num">{row[1]}</td><td>{row[2]}</td><td>{row[3]}</td></tr>)}</tbody>
      </table></div>
    </section>
    <div className="grid cols-2" style={{ marginTop: 16 }}>
      <section className="card card-pad"><span className="caption" style={{ color: 'var(--muted)', fontSize: 12 }}>Data policy</span><h2 style={{ margin: '8px 0', fontWeight: 500 }}>Missing is not neutral</h2><p style={{ color: 'var(--muted)', fontSize: 13, lineHeight: 1.6 }}>A missing sentiment feed is not interpreted as zero sentiment. The score shows completeness and lists every excluded factor.</p></section>
      <section className="card card-pad"><span className="caption" style={{ color: 'var(--muted)', fontSize: 12 }}>Instrument policy</span><h2 style={{ margin: '8px 0', fontWeight: 500 }}>Map before comparing</h2><p style={{ color: 'var(--muted)', fontSize: 13, lineHeight: 1.6 }}>XAUUSD is the leading instrument — a spot metal mapped explicitly per provider before being combined with positioning data.</p></section>
    </div>
  </div>;
}
