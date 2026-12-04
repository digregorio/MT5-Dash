// Single source of truth for the chart layer toggles, shared by the ICT and
// DEMA charts. LIVES HERE (module scope), not inside a page component: the
// reset button in IdeaDetail used to reference a const defined inside the
// parent component — a temporal-dead-zone ReferenceError that killed the
// handler before onResetChart() ran, so the reset nonce never changed.
export const LAYER_LABELS = { sessions: 'Sessões', zones: 'Zonas', liquidity: 'Liquidez', structure: 'Estrutura', ideas: 'Ideias', position: 'Posição', valueProfile: 'VP anterior' };
export const DEFAULT_LAYERS = Object.freeze({ sessions: true, zones: false, liquidity: true, structure: true, ideas: false, position: true, valueProfile: false });
