import React, { useEffect, useMemo, useState } from 'react';
import { api, Badge, Panel, Table, num, pct } from '../lib.jsx';
import { compareRuns, diffRows, fmtRate, runLabel } from '../backtestCompare.js';

const TF_OPTIONS = ['M5', 'M15', 'M30', 'H1', 'H4'];

/** F1 history + two-run comparator. No matrix yet; the matrix is F3. */
export default function BacktestHistory({ symbol = 'XAUUSD', timeframe = 'M15' }) {
  const [items, setItems] = useState([]);
  const [total, setTotal] = useState(0);
  const [offset, setOffset] = useState(0);
  const [filters, setFilters] = useState({ strategy: '', symbol: '', timeframe: '' });
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');
  const [selected, setSelected] = useState([null, null]);
  const [compare, setCompare] = useState(null);
  const limit = 10;

  useEffect(() => {
    let alive = true;
    const load = async () => {
      setLoading(true);
      try {
        const params = new URLSearchParams({ limit: String(limit), offset: String(offset) });
        for (const key of ['strategy', 'symbol', 'timeframe']) {
          if (filters[key]) params.set(key, filters[key]);
        }
        const result = await api(`/api/backtest/runs?${params}`);
        if (alive) {
          setItems(result.items || []);
          setTotal(result.total || 0);
          setError('');
        }
      } catch (exc) {
        if (alive) setError(exc.message || 'Falha ao carregar histórico');
      } finally {
        if (alive) setLoading(false);
      }
    };
    load();
    return () => { alive = false; };
  }, [filters, offset]);

  const toggleSelect = (run) => {
    setSelected((current) => {
      const index = current.findIndex((r) => r?.run_id === run.run_id);
      if (index >= 0) {
        const next = [...current];
        next[index] = null;
        return next;
      }
      if (!current[0]) return [run, current[1]];
      if (!current[1]) return [current[0], run];
      return [current[1], run];
    });
  };

  const doCompare = async () => {
    if (!selected[0] || !selected[1]) return;
    const cmp = compareRuns(selected[0], selected[1]);
    setCompare(cmp);
  };

  return (
    <Panel title="Histórico de backtests"
      action={<span className="muted">{total} runs · {loading ? 'Carregando…' : 'persistidos'}</span>}>
      <div className="filters">
        <label><span>Estratégia</span>
          <select aria-label="Filtro estratégia" value={filters.strategy}
            onChange={(e) => { setFilters({ ...filters, strategy: e.target.value }); setOffset(0); }}>
            <option value="">Todas</option>
            <option value="DST">DST</option>
            <option value="KST">KST</option>
          </select>
        </label>
        <label><span>Símbolo</span>
          <input aria-label="Filtro símbolo" value={filters.symbol} placeholder={symbol}
            onChange={(e) => { setFilters({ ...filters, symbol: e.target.value.trim().toUpperCase() }); setOffset(0); }} />
        </label>
        <label><span>Timeframe</span>
          <select aria-label="Filtro timeframe" value={filters.timeframe}
            onChange={(e) => { setFilters({ ...filters, timeframe: e.target.value }); setOffset(0); }}>
            <option value="">Todos</option>
            {TF_OPTIONS.map((tf) => <option key={tf} value={tf}>{tf}</option>)}
          </select>
        </label>
        <button type="button" onClick={doCompare} disabled={!selected[0] || !selected[1]}>Comparar 2 runs</button>
      </div>
      {error && <p className="error" role="alert">{error}</p>}
      <Table
        h={['Comparar', 'Run', 'Estratégia', 'Ativo', 'TF', 'Status', 'Fechados', 'Win rate', 'Total R', 'Criado em']}
        empty="Nenhum run persistido ainda — rode um backtest."
        r={items.map((run) => [
          <input type="checkbox" aria-label={`Selecionar ${run.run_id}`}
            checked={selected.some((r) => r?.run_id === run.run_id)} onChange={() => toggleSelect(run)} />,
          <code>{String(run.run_id).slice(0, 12)}</code>,
          <Badge tone={run.strategy === 'KST' ? 'warn' : 'ok'}>{run.strategy}</Badge>,
          run.symbol,
          run.timeframe,
          <Badge tone={run.status === 'failed' ? 'bad' : 'ok'}>{run.status}</Badge>,
          run.canonical_stats?.closed_trades ?? '—',
          run.canonical_stats?.win_rate != null ? fmtRate(run.canonical_stats.win_rate) : '—',
          num(run.canonical_stats?.total_r),
          run.created_at ? String(run.created_at).replace('T', ' ').slice(0, 16) : '—',
        ])}
      />
      <nav aria-label="Páginas do histórico de backtests">
        <button type="button" disabled={offset === 0 || loading}
          onClick={() => setOffset(Math.max(0, offset - limit))}>Anterior</button>
        <span> Página {Math.floor(offset / limit) + 1} de {Math.max(1, Math.ceil(total / limit))} </span>
        <button type="button" disabled={offset + limit >= total || loading}
          onClick={() => setOffset(offset + limit)}>Próxima</button>
      </nav>
      {compare && (
        <section className="panel" aria-label="Comparação de runs">
          <div className="panel-head"><h2>Comparador</h2></div>
          <p>{selected[0] && runLabel(selected[0])} × {selected[1] && runLabel(selected[1])}</p>
          {!compare.sameUnit && <p className="error">Unidades diferentes não são comparáveis.</p>}
          {!compare.sameWindow && <p className="helper">Aviso: snapshots diferentes — as diferenças não são comparáveis como mesma janela.</p>}
          {compare.comparable && (
            <Table h={['Métrica', 'Run A', 'Run B', 'Δ']} r={diffRows(compare).map((row) => [
              row.key,
              row.key === 'win_rate' ? fmtRate(row.a) : num(row.a),
              row.key === 'win_rate' ? fmtRate(row.b) : num(row.b),
              row.delta == null ? '—' : (row.key === 'win_rate' ? fmtRate(row.delta) : num(row.delta)),
            ])} />
          )}
        </section>
      )}
      <p className="helper">Cada run persiste estatísticas nativas e canônicas, custos, versões e snapshot de barras. Comparação só na mesma unidade e snapshot; «melhor» sem amostra mínima não é destacado.</p>
    </Panel>
  );
}