import React, { useEffect, useRef, useState } from 'react';
import { api, Badge, num, Panel, Table } from '../lib.jsx';
import { archiveStatusLabel, decisionLabel, pageQuery, phaseLabel } from '../dst/shadowPresentation.js';

const PAGE_SIZE = 25;
const REFRESH_MS = 30_000;

const formatBrokerTime = value => value ? String(value).replace('T', ' ') : 'Sem captura com horário válido';
const decisionTone = value => value === 'kept' ? 'ok' : value === 'rejected' ? 'bad' : 'warn';

function DecisionCell({ decision, reasons }) {
  const reason = decision === 'unknown' ? Object.values(reasons || {}).filter(Boolean).join('; ') : '';
  return <span className="dst-shadow-decision">
    <Badge tone={decisionTone(decision)}>{decisionLabel(decision)}</Badge>
    {reason && <small>{reason}</small>}
  </span>;
}

function RuleSummary({ rules }) {
  const chop = rules?.chop;
  const spike = rules?.spike;
  return <div className="dst-shadow-rules" aria-label="Regras observadas pelo experimento">
    <p><b>Chop:</b> marcaria rejeição com {chop?.feature || 'flips_last_50'} {chop?.operator || '>='} {num(chop?.value, 0)} (viradas em 50 candles).</p>
    <p><b>Spike:</b> marcaria rejeição com ATR acima de {num(spike?.value, 1)}× a mediana móvel de 100 candles.</p>
    <p><b>Combinação:</b> marcaria rejeição se chop <b>ou</b> spike fosse rejeitado. Distância à DEMA é apenas diagnóstica.</p>
  </div>;
}

function Coverage({ summary }) {
  const coverage = summary?.coverage || {};
  const decisions = coverage.decisions || {};
  return <>
    <div className="dst-shadow-metrics" aria-label="Cobertura da coleta">
      <div><span>Observações canônicas</span><b>{num(coverage.canonical_observations, 0)}</b></div>
      <div><span>Registros de observação</span><b>{num(coverage.records?.observation, 0)}</b></div>
      <div><span>Revisões/conflitos</span><b>{num(coverage.conflicts, 0)}</b></div>
      <div><span>Snapshots arquivados</span><b>{num(coverage.snapshots, 0)}</b></div>
    </div>
    <p className="helper">Totais de captura; não representam a amostra elegível do holdout. Última barra arquivada: <b>{formatBrokerTime(coverage.latest_capture_at)}</b> (relógio broker).</p>
    <div className="dst-shadow-decision-counts" aria-label="Classificações canônicas por filtro">
      {['chop', 'spike', 'combined'].map(candidate => <div key={candidate}>
        <b>{candidate === 'combined' ? 'Combinação' : candidate === 'chop' ? 'Chop' : 'Spike'}</b>
        <span>Seria mantida: {num(decisions[candidate]?.kept, 0)}</span>
        <span>Seria rejeitada: {num(decisions[candidate]?.rejected, 0)}</span>
        <span>Dados insuficientes: {num(decisions[candidate]?.unknown, 0)}</span>
      </div>)}
    </div>
  </>;
}

export default function DstShadowPanel() {
  const [summary, setSummary] = useState(null);
  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  const [error, setError] = useState('');
  const [pageCursors, setPageCursors] = useState([0]);
  const [pageIndex, setPageIndex] = useState(0);
  const loaded = useRef(false);
  const afterId = pageCursors[pageIndex] ?? 0;

  useEffect(() => {
    let active = true;
    const refresh = async () => {
      if (active) {
        if (loaded.current) setRefreshing(true);
        else setLoading(true);
      }
      try {
        const query = pageQuery(afterId, PAGE_SIZE);
        const next = await api(`/api/dema-supertrend/shadow?${query}`);
        if (active) {
          setSummary(next);
          setError('');
          loaded.current = true;
        }
      } catch {
        if (active) setError('Não foi possível ler o arquivo DST Shadow. A página e os alertas DEMA continuam independentes.');
      } finally {
        if (active) {
          setLoading(false);
          setRefreshing(false);
        }
      }
    };
    refresh();
    const timer = window.setInterval(refresh, REFRESH_MS);
    return () => {
      active = false;
      window.clearInterval(timer);
    };
  }, [afterId]);

  const items = summary?.observations?.items || [];
  const nextAfterId = summary?.observations?.next_after_id;
  const phase = summary?.phase || {};

  const goNext = () => {
    if (nextAfterId == null || loading || refreshing) return;
    setPageCursors(current => [...current.slice(0, pageIndex + 1), nextAfterId]);
    setPageIndex(index => index + 1);
  };

  const rows = items.map(item => [
    <b>{item.symbol || '—'} <span className="muted">{item.timeframe || ''}</span></b>,
    item.entry_time || '—',
    item.direction || '—',
    num(item.features?.flips_last_50, 0),
    num(item.features?.atr_ratio, 2),
    <DecisionCell decision={item.decisions?.chop} reasons={item.unknown_reasons} />,
    <DecisionCell decision={item.decisions?.spike} reasons={item.unknown_reasons} />,
    <DecisionCell decision={item.decisions?.combined} reasons={item.unknown_reasons} />,
  ]);

  return <Panel title="DST Shadow — observabilidade" className="dst-shadow-panel">
    <p className="dst-shadow-notice" role="note">
      <b>Somente observação:</b> estes filtros são hipotéticos. Não bloqueiam nem alteram sinais, trades, alertas ou o gate Drex.
    </p>
    <div className="dst-shadow-status" role="status" aria-live="polite">
      <Badge tone={summary?.available ? 'ok' : summary?.status === 'not_collected' ? 'warn' : 'muted'}>
        {archiveStatusLabel(summary?.status)}
      </Badge>
      {summary?.available && <span>Fase pela última barra arquivada: <b>{phaseLabel(phase.key)}</b> · {formatBrokerTime(phase.as_of)} (relógio broker)</span>}
      {loading && <span>Carregando observabilidade…</span>}
      {!loading && refreshing && <span>Atualizando…</span>}
    </div>
    {error && <p className="dst-shadow-error" role="alert">{error}</p>}
    {summary?.status === 'not_collected' && <p className="helper">Ainda não há arquivo de coleta. Esse estado não confirma se o worker está ligado ou desligado.</p>}
    {summary?.available && <Coverage summary={summary} />}
    {summary?.rules && <RuleSummary rules={summary.rules} />}
    <Table
      h={['Ativo / TF', 'Entrada (broker)', 'Direção', 'Viradas / 50', 'ATR / mediana', 'Chop', 'Spike', 'Combinação']}
      r={rows}
      empty={loading ? 'Lendo observações arquivadas…' : summary?.available ? 'Nenhuma observação nesta página.' : 'Sem observações arquivadas.'}
    />
    <nav className="dst-shadow-pages" aria-label="Paginação das observações DST Shadow">
      <button type="button" disabled={loading || refreshing || pageIndex === 0} onClick={() => setPageIndex(index => Math.max(0, index - 1))}>Anterior</button>
      <span aria-live="polite">Página {pageIndex + 1}{nextAfterId != null ? ' · há mais observações' : ''}</span>
      <button type="button" disabled={loading || refreshing || nextAfterId == null} onClick={goNext}>Próxima</button>
    </nav>
    <p className="helper">A tabela mostra a primeira classificação canônica por entrada; revisões são contabilizadas separadamente. Este painel não exibe desempenho em R nem recomendação do experimento.</p>
  </Panel>;
}
