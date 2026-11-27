import React, { useEffect, useRef, useState } from 'react';
import { api } from '../lib.jsx';
import { createFeed } from './feed.js';

export default function IctFeed({ labels = {} }) {
  const controller = useRef(null);
  const [view, setView] = useState({ items: [], category: 'ideas', offset: 0, total: 0, range: '0 de 0', loading: true });
  useEffect(() => {
    const feed = createFeed(api);
    controller.current = feed;
    const unsubscribe = feed.subscribe(setView);
    feed.load();
    // Poll the current anchor, not a moving first page. Refresh explicitly
    // starts a new anchor so navigation cannot repeat/skip new arrivals.
    const timer = setInterval(() => feed.load(), 30000);
    return () => { clearInterval(timer); unsubscribe(); feed.destroy(); controller.current = null; };
  }, []);
  return <details className="ict-section">
    <summary>Eventos <span className="muted">{view.total}</span></summary>
    <div className="ict-seg" role="group" aria-label="Tipo de evento">
      {[['ideas', 'Ideias'], ['structure', 'Estrutura e outros'], ['all', 'Tudo']].map(([key, label]) =>
        <button key={key} type="button" aria-pressed={view.category === key} className={view.category === key ? 'selected' : ''} onClick={() => controller.current?.setCategory(key)}>{label}</button>)}
    </div>
    <div className="facts" style={{ flexWrap: 'wrap', gap: 12 }}>
      <button type="button" onClick={() => controller.current?.refresh()}>Atualizar eventos</button>
      <small className="muted">Novos eventos entram ao atualizar. Navegação mantém o recorte atual.</small>
    </div>
    {view.error && <div className="error" role="alert">{view.error} <button type="button" onClick={() => controller.current?.load()}>Tentar novamente</button></div>}
    <div className="ict-feed" aria-busy={view.loading}>
      {view.items.map(a => <div key={a.id} className={`ict-feed-row sev-${a.severity}`}>
        <time>{a.created_at ? new Date(a.created_at).toLocaleString('pt-BR', { day: '2-digit', month: '2-digit', hour: '2-digit', minute: '2-digit' }) : '—'}</time>
        <span className="ict-feed-type">{labels[a.type] || a.type}</span>
        <span className="ict-feed-msg">{a.message}{a.pushed ? ' · submetida ao canal' : ''}</span>
      </div>)}
      {!view.items.length && !view.loading && !view.error && <div className="empty small">Nenhum evento.</div>}
    </div>
    <nav className="facts" aria-label="Paginação dos eventos" style={{ flexWrap: 'wrap', gap: 12 }}>
      <button type="button" disabled={view.loading || view.offset === 0} onClick={() => controller.current?.previous()}>Anterior</button>
      <span role="status" aria-live="polite">{view.loading ? 'Carregando eventos…' : view.range}</span>
      <button type="button" disabled={view.loading || !view.has_more} onClick={() => controller.current?.next()}>Próxima</button>
    </nav>
  </details>;
}
