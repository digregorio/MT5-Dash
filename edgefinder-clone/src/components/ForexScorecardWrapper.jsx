import ForexScorecardCanvas from '../ForexScorecard.jsx';

/* The Forex Scorecard is its own 61-widget canvas (src/ForexScorecard.jsx),
   not the asset canvas: the reference page arranges the same factors into the
   three currency-comparison columns. This wrapper bridges the App-level state
   to the canvas, filtering the scanner rows to forex instruments only. */
export function ForexScorecard(props) {
  const forexRows = props.rows.filter(row => row.instrument.asset_class === 'forex');
  const symbols = forexRows.map(row => row.instrument.symbol);
  return <ForexScorecardCanvas
    pack={props.pack}
    history={props.history}
    chart={props.chart}
    symbols={symbols}
    onSelect={props.onSelect}
    error={props.packError}
    onRetry={props.onRetryPack}
  />;
}
