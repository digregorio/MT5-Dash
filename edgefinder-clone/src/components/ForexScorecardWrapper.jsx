import ForexScorecardCanvas from '../ForexScorecard.jsx';

/* The Forex Scorecard is its own canvas (src/ForexScorecard.jsx), not the asset
   canvas. Every reading it prints travels in `pack.fx_scorecard` — the pair's
   row of the shared Top Setups table — so the wrapper only bridges the pack,
   its error state and the selection. The catalog's forex symbols are passed
   for the fallback picker shown when a pack carries no forex row. */
export function ForexScorecard(props) {
  const symbols = props.rows
    .filter(row => row.instrument.asset_class === 'forex')
    .map(row => row.instrument.symbol);
  return <ForexScorecardCanvas
    pack={props.pack}
    symbols={symbols}
    onSelect={props.onSelect}
    error={props.packError}
    onRetry={props.onRetryPack}
  />;
}
