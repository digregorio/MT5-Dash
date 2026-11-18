import { useCallback, useEffect, useRef, useState } from 'react';
import { api, Panel, Table, Badge, dateTime, money } from '../lib.jsx';

/** Sound registry page: global on/off toggle, catalog of every event sound,
 *  the forensic log of what actually played, and one-click audition buttons.
 *  Also hosts the withdrawal reminder settings (its decision is the profit of
 *  the closed operation, measured by equity). */
export default function SoundSettings() {
  const [catalog, setCatalog] = useState({});
  const [log, setLog] = useState([]);
  const [err, setErr] = useState('');
  const [busy, setBusy] = useState('');
  const [lastPlayed, setLastPlayed] = useState('');
  const [soundEnabled, setSoundEnabled] = useState(null);
  const [soundBusy, setSoundBusy] = useState(false);
  const [soundNotice, setSoundNotice] = useState(null);
  const [reminder, setReminder] = useState(null);
  const [reminderState, setReminderState] = useState(null);
  const [minProfit, setMinProfit] = useState('');
  const [reminderBusy, setReminderBusy] = useState(false);
  const [reminderNotice, setReminderNotice] = useState(null);
  const minProfitDirty = useRef(false);

  const load = useCallback(async () => {
    try {
      const [cat, lg, al] = await Promise.all([
        api('/api/sounds/catalog'),
        api('/api/sounds/log?limit=200'),
        api('/api/alerts'),
      ]);
      setCatalog(cat.catalog || {});
      setLog(lg.events || []);
      if (typeof al.sound_enabled === 'boolean') setSoundEnabled(al.sound_enabled);
      else setSoundEnabled(current => current ?? true);
      setReminder(al.withdrawal_reminder || null);
      setReminderState(al.withdrawal_state || null);
      if (!minProfitDirty.current) {
        setMinProfit(String(al.withdrawal_reminder?.min_profit ?? ''));
      }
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

  const toggleSound = useCallback(async (enabled) => {
    setSoundBusy(true);
    setSoundNotice(null);
    try {
      const res = await api('/api/alerts/sound', {
        method: 'PUT',
        body: JSON.stringify({ enabled }),
      });
      const confirmed = typeof res.sound_enabled === 'boolean' ? res.sound_enabled : enabled;
      setSoundEnabled(confirmed);
      setSoundNotice({ kind: 'success', text: confirmed ? 'Alertas sonoros ativados.' : 'Alertas sonoros desativados. Nenhum som será tocado.' });
    } catch (e) {
      setSoundNotice({ kind: 'error', text: e.message || 'Não foi possível alterar os alertas sonoros.' });
    } finally {
      setSoundBusy(false);
    }
  }, []);

  const test = useCallback(async (event) => {
    setBusy(event);
    try {
      const res = await api(`/api/sounds/test/${event}`, { method: 'POST' });
      if (res?.disabled) {
        setSoundNotice({ kind: 'error', text: 'Alertas sonoros estão desativados: o teste foi suprimido.' });
      } else if (res?.played) {
        setLastPlayed(event);
      }
      setTimeout(load, 300);
    } catch (e) {
      setErr(e.message || 'Falha ao tocar som');
    } finally {
      setBusy('');
    }
  }, [load]);

  const outcomeTone = { played: 'ok', throttled: 'warn', failed: 'bad', disabled: 'muted', skipped: 'muted' };

  const saveReminder = useCallback(async (patch) => {
    setReminderBusy(true);
    setReminderNotice(null);
    try {
      const res = await api('/api/alerts/withdrawal', {
        method: 'PUT',
        body: JSON.stringify(patch),
      });
      setReminder(res.withdrawal_reminder || null);
      setReminderState(res.withdrawal_state || null);
      setMinProfit(String(res.withdrawal_reminder?.min_profit ?? ''));
      minProfitDirty.current = false;
      setReminderNotice({ kind: 'success', text: 'Lembrete de saque atualizado.' });
    } catch (e) {
      setReminderNotice({ kind: 'error', text: e.message || 'Não foi possível salvar o lembrete de saque.' });
    } finally {
      setReminderBusy(false);
    }
  }, []);

  const reminderEnabled = reminder?.enabled !== false;
  const scheduled = reminderState?.scheduled === true;
  const exhausted = reminderState?.exhausted === true;
  const dueAt = reminderState?.next_due_at;
  const firedCount = reminderState?.fired_count ?? 0;
  const totalAlerts = reminderState?.total_alerts ?? 0;

  return (
    <div className="sounds-page">
      {err && <div className="error">{err}</div>}

      <Panel title="Alertas sonoros" className="full"
        action={<Badge tone={soundEnabled === null ? 'muted' : soundEnabled ? 'ok' : 'muted'}>{soundEnabled === null ? 'Carregando…' : soundEnabled ? 'Ativos' : 'Desativados'}</Badge>}>
        <label className={`toggle ${soundEnabled ? 'toggle-on' : ''}`}>
          <span>
            Sons de alerta
            <em>{soundEnabled ? 'Ativados — eventos tocam sons' : 'Desativados — nenhum som é tocado'}</em>
          </span>
          <input
            type="checkbox"
            checked={soundEnabled === true}
            disabled={soundEnabled === null || soundBusy}
            onChange={event => toggleSound(event.target.checked)}
            aria-label="Ativar ou desativar alertas sonoros"
          />
        </label>
        <p className="helper">O toggle vale para todos os sons do painel (operacionais e ICT/SMC). A alteração é salva no servidor e vale sem reiniciar o dashboard; registros suprimidos aparecem no log forense abaixo.</p>
        {soundNotice && <div className={soundNotice.kind === 'error' ? 'error' : 'toast-inline'} role={soundNotice.kind === 'error' ? 'alert' : 'status'}>{soundNotice.text}</div>}
      </Panel>

      <Panel title="Lembrete de saque" className="full"
        action={<Badge tone={!reminderEnabled ? 'muted' : scheduled ? 'warn' : 'ok'}>
          {!reminderEnabled ? 'Desativado' : scheduled ? 'Saque pendente' : exhausted ? 'Avisos esgotados' : 'Sem pendência'}
        </Badge>}>
        <label className={`toggle ${reminderEnabled ? 'toggle-on' : ''}`}>
          <span>
            Lembrar de sacar depois de operação encerrada com lucro
            <em>{reminderEnabled ? 'Ativo — avisa por desktop, ntfy e som quando não há saque' : 'Desativado — nenhum lembrete é agendado'}</em>
          </span>
          <input
            type="checkbox"
            checked={reminderEnabled}
            disabled={reminder === null || reminderBusy}
            onChange={event => saveReminder({ enabled: event.target.checked })}
            aria-label="Ativar ou desativar o lembrete de saque"
          />
        </label>
        <p className="helper">
          O critério é o lucro da <strong>operação encerrada</strong>, medido por equity: a equity é gravada quando a
          operação abre (flat → open) e comparada com a equity já flat. O P/L do dia-calendário não decide nada —
          um dia negativo com uma operação lucrativa ainda tem dinheiro a sacar.
        </p>
        <p className="helper">
          Cadência dos avisos (definida no <code>.env</code>, em <code>WITHDRAWAL_REMINDER_PHASES</code>):{' '}
          {Array.isArray(reminder?.schedule_minutes) && reminder.schedule_minutes.length
            ? `${reminder.schedule_minutes.join(', ')} min após o fechamento — ${reminder.schedule_minutes.length} avisos no total`
            : '—'}
          . Para de avisar quando encontra um saque ou quando a cadência termina.
        </p>
        <div className="row" style={{ display: 'flex', gap: '0.75rem', alignItems: 'flex-end', flexWrap: 'wrap' }}>
          <label>
            Lucro mínimo da operação (USD)
            <input
              type="number"
              min="0"
              step="1"
              value={minProfit}
              disabled={reminder === null || reminderBusy}
              onChange={event => { minProfitDirty.current = true; setMinProfit(event.target.value); }}
            />
          </label>
          <button
            className="btn small"
            disabled={reminder === null || reminderBusy || minProfit === ''}
            onClick={() => saveReminder({ min_profit: Number(minProfit) })}
          >
            {reminderBusy ? '…' : 'Salvar limite'}
          </button>
        </div>
        <Table
          h={['Situação', 'Resultado da operação', 'Equity na abertura', 'Avisos enviados', 'Próximo aviso', 'Último aviso']}
          r={[[
            scheduled
              ? <Badge tone="warn">Aguardando saque</Badge>
              : exhausted
                ? <Badge tone="muted">Cadência esgotada</Badge>
                : <Badge tone="muted">Nada agendado</Badge>,
            reminderState?.operation_profit == null ? '—' : money(reminderState.operation_profit),
            reminderState?.operation_start_equity == null ? '—' : money(reminderState.operation_start_equity),
            totalAlerts ? `${firedCount} de ${totalAlerts}` : '—',
            scheduled && dueAt ? dateTime(new Date(dueAt * 1000).toISOString()) : '—',
            reminderState?.last_alert_at ? dateTime(new Date(reminderState.last_alert_at * 1000).toISOString()) : '—',
          ]]}
        />
        {reminderNotice && <div className={reminderNotice.kind === 'error' ? 'error' : 'toast-inline'} role={reminderNotice.kind === 'error' ? 'alert' : 'status'}>{reminderNotice.text}</div>}
      </Panel>

      <Panel title="Catálogo de sons — evento → som" className="full"
        action={<small className="muted">{Object.keys(catalog).length} eventos registrados{soundEnabled === false ? ' · teste indisponível com sons desativados' : ''}</small>}>
        <Table
          h={['Evento', 'O que significa', 'Como soa', '']}
          r={Object.entries(catalog).map(([key, info]) => [
            <><code>{key}</code>{lastPlayed === key && <> <Badge tone="ok">tocado agora</Badge></>}</>,
            info.label,
            info.sound,
            <button className="btn small" disabled={busy === key || soundEnabled === false} title={soundEnabled === false ? 'Ative os alertas sonoros para testar' : undefined} onClick={() => test(key)}>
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
