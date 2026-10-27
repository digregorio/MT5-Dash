import { useCallback, useEffect, useState } from 'react';
import { api, Panel, Table, Badge, dateTime } from '../lib.jsx';

/** Sound registry page: catalog of every event sound, the forensic log of
 *  what actually played, and one-click audition buttons. */
export default function SoundSettings() {
  const [catalog, setCatalog] = useState({});
  const [log, setLog] = useState([]);
  const [err, setErr] = useState('');
  const [busy, setBusy] = useState('');
  const [lastPlayed, setLastPlayed] = useState('');

  const load = useCallback(async () => {
    try {
      const [cat, lg] = await Promise.all([
        api('/api/sounds/catalog'),
        api('/api/sounds/log?limit=200'),
      ]);
      setCatalog(cat.catalog || {});
      setLog(lg.events || []);
      setErr('');
    } catch (e) {
      setErr(e.message || 'Falha ao carregar sons');
    }
  }, []);

  useEffect(() => {
    load();
    const id = setInterval(load, 5000); // live log
    return () => clearInterval(id);
  }, [load]);

  const test = useCallback(async (event) => {
    setBusy(event);
    try {
      await api(`/api/sounds/test/${event}`, { method: 'POST' });
      setLastPlayed(event);
      setTimeout(load, 300);
    } catch (e) {
      setErr(e.message || 'Falha ao tocar som');
    } finally {
      setBusy('');
    }
  }, [load]);

  const outcomeTone = { played: 'ok', throttled: 'warn', failed: 'bad', disabled: 'muted', skipped: 'muted' };

  return (
    <div className="sounds-page">
      {err && <div className="error">{err}</div>}

      <Panel title="Catálogo de sons — evento → som" className="full"
        action={<small className="muted">{Object.keys(catalog).length} eventos registrados</small>}>
        <Table
          h={['Evento', 'O que significa', 'Como soa', '']}
          r={Object.entries(catalog).map(([key, info]) => [
            <><code>{key}</code>{lastPlayed === key && <> <Badge tone="ok">tocado agora</Badge></>}</>,
            info.label,
            info.sound,
            <button className="btn small" disabled={busy === key} onClick={() => test(key)}>
              {busy === key ? '…' : '▶ Testar'}
            </button>,
          ])}
        />
      </Panel>

      <Panel title="Log forense — que som foi aquele?" className="full"
        action={<button className="btn small" onClick={load}>↻ Atualizar</button>}>
        <Table
          h={['Quando', 'Evento', 'Descrição', 'Origem', 'Resultado', 'Detalhe']}
          empty="Nenhum som tocado ainda nesta sessão."
          r={log.map((e, i) => [
            dateTime(e.at),
            <code>{e.event}</code>,
            e.description,
            e.source,
            <Badge tone={outcomeTone[e.outcome] || 'muted'}>{e.outcome}</Badge>,
            <span className="muted">{e.detail}</span>,
          ])}
        />
      </Panel>
    </div>
  );
}
