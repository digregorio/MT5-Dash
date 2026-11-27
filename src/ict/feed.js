/** The transport may ignore abort: sequence guards remain the authority. */
export function createFeed(request, { limit = 50 } = {}) {
  let state = { items: [], category: 'ideas', offset: 0, total: 0, limit, snapshot_id: null, has_more: false, loading: false, error: '', range: '0 de 0' };
  let sequence = 0, controller, destroyed = false;
  const listeners = new Set();
  const publish = patch => {
    if (destroyed) return;
    state = { ...state, ...patch };
    state.range = state.items.length ? `${state.offset + 1}–${state.offset + state.items.length} de ${state.total}` : `0 de ${state.total}`;
    for (const listener of listeners) listener(state);
  };
  async function load() {
    if (destroyed) return;
    const current = ++sequence;
    controller?.abort();
    controller = new AbortController();
    const params = new URLSearchParams({ category: state.category, limit: String(limit), offset: String(state.offset) });
    if (state.snapshot_id !== null) params.set('snapshot_id', String(state.snapshot_id));
    publish({ loading: true, error: '' });
    try {
      const page = await request(`/api/ict/alerts?${params}`, { signal: controller.signal });
      if (destroyed || current !== sequence) return;
      if (state.offset > 0 && state.offset >= page.total) {
        publish({ items: [], total: page.total, offset: page.total ? Math.floor((page.total - 1) / limit) * limit : 0, snapshot_id: page.snapshot_id });
        return load();
      }
      publish({ ...page, loading: false, error: '' });
    } catch (error) {
      if (!destroyed && current === sequence) publish({ loading: false, error: error?.message || 'Falha ao carregar eventos' });
    }
  }
  function move(offset) {
    publish({ offset, items: [] });
    return load();
  }
  return {
    load,
    getSnapshot: () => state,
    subscribe(listener) { listeners.add(listener); listener(state); return () => listeners.delete(listener); },
    setCategory(category) {
      publish({ category, offset: 0, items: [], total: 0, has_more: false, snapshot_id: null });
      return load();
    },
    next: () => state.has_more ? move(state.offset + limit) : Promise.resolve(),
    previous: () => move(Math.max(0, state.offset - limit)),
    refresh() {
      publish({ offset: 0, snapshot_id: null, items: [], total: 0, has_more: false });
      return load();
    },
    destroy() { destroyed = true; sequence++; controller?.abort(); listeners.clear(); },
  };
}
