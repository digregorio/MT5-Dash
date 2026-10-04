import React, { useCallback, useEffect, useState } from 'react';
import { api, dateTime, num, Panel, Table, Badge } from '../lib.jsx';

export default function Context({ watch = [] }) {
  const [ctx, setCtx] = useState(null);
  const [storage, setStorage] = useState(null);
  const [error, setError] = useState('');
  const [onlyWatch, setOnlyWatch] = useState(false);

  const load = useCallback(async () => {
    try { const [c, s] = await Promise.all([api('/api/context'), api('/api/storage')]); setCtx(c); setStorage(s); setError(''); } catch (e) { setError(e.message); }
  }, []);
  useEffect(() => { load(); const t = setInterval(load, 60000); return () => clearInterval(t); }, [load]);

  const tone = ctx?.status === 'live' ? 'ok' : ctx?.status === 'stale' ? 'warn' : 'bad';
  const items = (ctx?.items || []).filter(i => !onlyWatch || watch.some(w => w.toUpperCase().includes(String(i.symbol).toUpperCase())) ).sort((a, b) => Math.abs(b.score ?? 0) - Math.abs(a.score ?? 0));
  const age = ctx?.age_seconds != null ? `${Math.round(ctx.age_seconds / 60)} min` : '—';

  return <>
    {error && <div className="error" role="alert">{error}</div>}
    <Panel title="Contexto EdgeFinder (contrato compartilhado, somente leitura)" action={<Badge tone={tone}>{ctx?.status || '—'}</Badge>}>
      <div className="facts">
        <span>Gerado em <b>{ctx?.generated_at ? dateTime(ctx.generated_at) : '—'}</b> · idade <b>{age}</b></span>
        <span>Status da fonte <b>{ctx?.source_status || '—'}</b> · scores <b>{ctx?.scores ?? 0}</b> · eventos high-impact <b>{ctx?.events ?? 0}</b></span>
        {ctx?.path && <span className="muted">{ctx.path}</span>}
      </div>
      {ctx?.status === 'unavailable' && <div className="warning">O arquivo <code>shared-contracts/context.v1.json</code> não existe. Inicie o EdgeFinder (<code>run_edgefinder.bat</code>) — o worker de refresh exporta os contratos a cada 15 min.</div>}
      {ctx?.status === 'stale' && <div className="warning">Contrato antigo: o EdgeFinder não atualizou o contexto dentro da janela configurada. Alertas ICT ignoram contexto stale.</div>}
      {ctx?.status === 'fixture' && <div className="warning">O EdgeFinder está servindo fixtures (provider desabilitado). Este contexto é ilustrativo e nunca alimenta alertas.</div>}
      {(ctx?.warnings || []).length > 0 && <details className="details"><summary>{ctx.warnings.length} aviso(s) do EdgeFinder</summary><ul>{ctx.warnings.map((w, i) => <li key={i}>{w}</li>)}</ul></details>}
    </Panel>

    <div className="dashboard-grid">
      <section>
        <Panel title="Score e direção por ativo" action={<label className="inline"><input type="checkbox" checked={onlyWatch} onChange={e => setOnlyWatch(e.target.checked)} /><span>só watchlist</span></label>}>
          <Table h={['Ativo', 'Score', 'Direção', 'Completude', 'Último preço', 'Qualidade']} empty="Sem scores no contrato"
            r={items.map(i => [<b>{i.symbol}</b>, <b className={Number(i.score) > 0 ? 'positive' : Number(i.score) < 0 ? 'negative' : ''}>{num(i.score, 2)}</b>, <Badge tone={/bull|long|buy/i.test(i.direction) ? 'ok' : /bear|short|sell/i.test(i.direction) ? 'bad' : 'muted'}>{i.direction || '—'}</Badge>, i.completeness != null ? `${Math.round(Number(i.completeness) * 100)}%` : '—', num(i.last_price, 5), typeof i.quality === 'object' && i.quality ? (i.quality.status || JSON.stringify(i.quality)).toString().slice(0, 24) : (i.quality ?? '—')])} />
        </Panel>
      </section>
      <section>
        <Panel title="Próximos eventos de alto impacto">
          <Table h={['Quando', 'Moeda', 'Evento', 'Previsão', 'Anterior', 'Atual']} empty="Sem eventos no contrato"
            r={(ctx?.high_impact_events || []).slice(0, 40).map((e, i) => [e.scheduled_at ? dateTime(e.scheduled_at) : '—', e.currency || '—', e.title || '—', e.forecast ?? '—', e.previous ?? '—', e.actual ?? '—'])} />
        </Panel>
        <Panel title="Armazenamento e identidade">
          {storage && <div className="facts">
            <span>SQLite <b>{storage.sqlite?.path}</b> · <b>{storage.sqlite ? `${(storage.sqlite.size_bytes / 1024 / 1024).toFixed(1)} MB` : '—'}</b> · WAL</span>
            {storage.sqlite?.counts && Object.entries(storage.sqlite.counts).map(([k, v]) => <span key={k}>{k} <b>{v}</b></span>)}
            <span>Aliases <Badge tone={storage.aliases?.source === 'shared_contract' ? 'ok' : 'muted'}>{storage.aliases?.source}</Badge> <b>{storage.aliases?.canonical_count}</b> canônicos · <b>{storage.aliases?.distinct_count}</b> instrumentos distintos (nunca mesclados)</span>
            <span className="muted">{storage.contracts_dir}</span>
          </div>}
        </Panel>
      </section>
    </div>
  </>;
}
