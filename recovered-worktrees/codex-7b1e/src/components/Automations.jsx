import React, { useEffect, useMemo, useState } from 'react';
import { api, dateTime, money, Panel } from '../lib.jsx';

const EMPTY = {
  schema_version: 2,
  stop_loss_enabled: false, stop_loss_value: null, stop_loss_percentage: null,
  take_profit_enabled: false, take_profit_value: null, take_profit_percentage: null,
  seek_zero_enabled: false,
  seek_zero_trigger_negative_enabled: false, seek_zero_trigger_negative_value: null,
  seek_zero_trigger_positive_enabled: false, seek_zero_trigger_positive_value: null,
  equity_seeker_enabled: false, equity_seeker_target: null,
};

const FIELDS = [
  'stop_loss_enabled', 'stop_loss_value', 'stop_loss_percentage',
  'take_profit_enabled', 'take_profit_value', 'take_profit_percentage',
  'seek_zero_enabled', 'seek_zero_trigger_negative_enabled', 'seek_zero_trigger_negative_value',
  'seek_zero_trigger_positive_enabled', 'seek_zero_trigger_positive_value',
  'equity_seeker_enabled', 'equity_seeker_target',
];

function normalize(source) {
  const next = { ...EMPTY, ...(source || {}) };
  return Object.fromEntries(FIELDS.map(key => [key, next[key] ?? (key.endsWith('_enabled') ? false : null)]));
}

function asNumber(value) {
  if (value === '' || value == null) return null;
  const number = Number(value);
  return Number.isFinite(number) ? number : NaN;
}

function validate(config) {
  const errors = [];
  const pair = (name, enabled, value, percentage, positive = false) => {
    const v = asNumber(value), p = asNumber(percentage);
    if (v !== null && p !== null) errors.push(`${name}: escolha valor ou percentual, não ambos.`);
    if (enabled && v === null && p === null) errors.push(`${name}: informe um valor ou percentual.`);
    if (enabled && (v === 0 || p === 0)) errors.push(`${name}: zero não é um gatilho válido.`);
    if (positive && enabled && v !== null && v <= 0) errors.push(`${name}: o valor deve ser maior que zero.`);
    if (positive && enabled && p !== null && p <= 0) errors.push(`${name}: o percentual deve ser maior que zero.`);
    if ([v, p].some(Number.isNaN)) errors.push(`${name}: use um número válido.`);
  };
  pair('Stop Loss', config.stop_loss_enabled, config.stop_loss_value, config.stop_loss_percentage);
  pair('Take Profit', config.take_profit_enabled, config.take_profit_value, config.take_profit_percentage, true);
  if (config.seek_zero_trigger_negative_enabled && !(asNumber(config.seek_zero_trigger_negative_value) < 0)) errors.push('Seek Zero: o gatilho de recuperação deve ser menor que zero.');
  if (config.seek_zero_trigger_positive_enabled && !(asNumber(config.seek_zero_trigger_positive_value) > 0)) errors.push('Seek Zero: o gatilho de proteção deve ser maior que zero.');
  if (config.equity_seeker_enabled && !(asNumber(config.equity_seeker_target) > 0)) errors.push('Equity Seeker: a meta deve ser maior que zero.');
  return errors;
}

function Field({ label, value, onChange, hint, disabled = false }) {
  return <label className="automation-field"><span>{label}</span><input type="number" step="0.01" value={value ?? ''} disabled={disabled} onChange={e => onChange(e.target.value)} />{hint && <small>{hint}</small>}</label>;
}

function Toggle({ label, value, onChange }) {
  return <label className="automation-toggle"><span>{label}<small>{value ? 'Ativo' : 'Desativado'}</small></span><input type="checkbox" checked={!!value} onChange={e => onChange(e.target.checked)} /></label>;
}

function Protection({ title, prefix, config, set, positive, currency }) {
  const enabled = config[`${prefix}_enabled`];
  const valueKey = `${prefix}_value`, pctKey = `${prefix}_percentage`;
  const mode = config[pctKey] != null ? 'percentage' : 'value';
  return <section className={`automation-module ${enabled ? 'module-active' : ''}`}>
    <div className="module-title"><div><h3>{title}</h3><p>{positive ? 'Fecha posições quando a meta de resultado for alcançada.' : 'Limita a perda máxima definida para a operação.'}</p></div><Toggle label="Proteção" value={enabled} onChange={v => set({ [`${prefix}_enabled`]: v })} /></div>
    <div className="mode-switch"><button className={mode === 'value' ? 'selected' : ''} onClick={() => set({ [pctKey]: null })}>Valor em {currency}</button><button className={mode === 'percentage' ? 'selected' : ''} onClick={() => set({ [valueKey]: null })}>Percentual do equity</button></div>
    {mode === 'value' ? <Field label="Gatilho de resultado" value={config[valueKey]} disabled={!enabled} onChange={v => set({ [valueKey]: v, [pctKey]: null })} hint={positive ? 'Ex.: 100 fecha ao atingir 100.' : 'Ex.: -50 fecha ao atingir -50.'} /> : <Field label="Percentual do equity" value={config[pctKey]} disabled={!enabled} onChange={v => set({ [pctKey]: v, [valueKey]: null })} hint="O valor é calculado a partir do equity atual." />}
  </section>;
}

export default function Automations({ data, health }) {
  const server = data?.automation || {};
  const [draft, setDraft] = useState(() => normalize(server));
  const [saved, setSaved] = useState(() => normalize(server));
  const [events, setEvents] = useState([]);
  const [state, setState] = useState({ kind: '', message: '' });
  const [saving, setSaving] = useState(false);
  const dirty = useMemo(() => JSON.stringify(draft) !== JSON.stringify(saved), [draft, saved]);
  const errors = useMemo(() => validate(draft), [draft]);
  const workerOk = data?.worker_alive !== false && health?.worker !== false;
  const commandsOk = health?.commands_enabled !== false;
  const currency = data?.account?.currency || 'USD';
  const profit = Number(data?.account?.profit ?? data?.profit_statistics?.current_profit);
  const equity = Number(data?.account?.equity);

  useEffect(() => {
    if (!dirty) { const next = normalize(server); setDraft(next); setSaved(next); }
  }, [data?.automation]);
  useEffect(() => {
    let active = true;
    const load = async () => { try { const response = await api('/api/automation/events?limit=8'); if (active) setEvents(response.items || []); } catch { /* status remains visible */ } };
    load(); const timer = setInterval(load, 10000); return () => { active = false; clearInterval(timer); };
  }, []);

  const set = patch => { setDraft(current => normalize({ ...current, ...patch })); setState({ kind: '', message: '' }); };
  const command = async (action, payload = {}) => api('/api/commands', { method: 'POST', body: JSON.stringify({ action, payload, confirm: true, wait: true, request_id: crypto.randomUUID?.() || `automation-${Date.now()}` }) });
  const save = async () => {
    if (errors.length) { setState({ kind: 'error', message: errors[0] }); return; }
    if (!commandsOk) { setState({ kind: 'error', message: 'Comandos estão desativados no servidor.' }); return; }
    setSaving(true); setState({ kind: '', message: '' });
    try {
      const response = await command('SET_AUTOMATION_CONFIGURATION', draft);
      const applied = normalize(response?.result?.automation || response?.automation || draft);
      setDraft(applied); setSaved(applied); setState({ kind: 'success', message: 'Configuração persistida no worker.' });
    } catch (error) { setState({ kind: 'error', message: error.message }); }
    finally { setSaving(false); }
  };
  const arm = async enabled => {
    if (enabled && (dirty || errors.length)) { setState({ kind: 'error', message: dirty ? 'Salve a configuração antes de armar.' : errors[0] }); return; }
    setSaving(true); try { await command('ARM_AUTOMATION', { enabled }); setState({ kind: 'success', message: enabled ? 'Automações armadas.' : 'Automações desarmadas.' }); } catch (error) { setState({ kind: 'error', message: error.message }); } finally { setSaving(false); }
  };
  const reset = async () => { setSaving(true); try { await command('RESET_AUTOMATION'); setState({ kind: 'success', message: 'Estados de disparo rearmados.' }); } catch (error) { setState({ kind: 'error', message: error.message }); } finally { setSaving(false); } };
  const active = Object.keys(draft).filter(k => k.endsWith('_enabled') && draft[k]).length;
  const trigger = [server.stop_loss_triggered && 'Stop Loss', server.take_profit_triggered && 'Take Profit', server.seek_zero_triggered && 'Seek Zero', server.equity_seeker_triggered && 'Equity Seeker'].filter(Boolean);

  return <Panel title="Automações e proteções" action={dirty && <button onClick={() => { setDraft(saved); setState({ kind: '', message: '' }); }}>Descartar alterações</button>}>
    <div className={`automation-overview ${server.armed ? 'armed' : ''}`}><div><span className="automation-kicker">CONTROLE OPERACIONAL</span><h3>{server.armed ? 'Automações armadas' : 'Automações desarmadas'}</h3><p>{active} módulo(s) configurado(s){trigger.length ? ` · disparado: ${trigger.join(', ')}` : ''}</p></div><div className="automation-actions"><button onClick={() => arm(true)} disabled={saving || !workerOk || !commandsOk || !!errors.length || dirty}>Armar</button><button className="danger" onClick={() => arm(false)} disabled={saving || !workerOk || !commandsOk}>Desarmar</button></div></div>
    {!workerOk && <div className="warning">Worker indisponível. A edição permanece local até a conexão voltar.</div>}
    {!commandsOk && <div className="warning">O servidor está em modo somente leitura: salvar e armar estão bloqueados.</div>}
    {dirty && <div className="automation-dirty"><b>Alterações não salvas</b><span>As atualizações automáticas não substituirão este rascunho.</span><button onClick={save} disabled={saving || !!errors.length}>{saving ? 'Salvando…' : 'Salvar tudo'}</button></div>}
    {state.message && <div className={state.kind === 'success' ? 'save-state saved' : 'field-error'} role="status">{state.message}</div>}
    {errors.length > 0 && <div className="automation-errors"><b>Revise antes de salvar</b>{errors.map(error => <span key={error}>{error}</span>)}</div>}
    <div className="automation-modules">
      <Protection title="Stop Loss" prefix="stop_loss" config={draft} set={set} currency={currency} />
      <Protection title="Take Profit" prefix="take_profit" config={draft} set={set} positive currency={currency} />
      <section className={`automation-module ${draft.seek_zero_enabled ? 'module-active' : ''}`}><div className="module-title"><div><h3>Seek Zero</h3><p>Move a proteção para o zero quando um gatilho de recuperação ou proteção for atingido.</p></div><Toggle label="Proteção" value={draft.seek_zero_enabled} onChange={v => set({ seek_zero_enabled: v })} /></div><div className="trigger-grid"><div><Toggle label="Recuperação" value={draft.seek_zero_trigger_negative_enabled} onChange={v => set({ seek_zero_trigger_negative_enabled: v })} /><Field label="Profit mínimo" value={draft.seek_zero_trigger_negative_value} disabled={!draft.seek_zero_trigger_negative_enabled} onChange={v => set({ seek_zero_trigger_negative_value: v })} hint="Use um valor negativo." /></div><div><Toggle label="Proteção de lucro" value={draft.seek_zero_trigger_positive_enabled} onChange={v => set({ seek_zero_trigger_positive_enabled: v })} /><Field label="Profit mínimo" value={draft.seek_zero_trigger_positive_value} disabled={!draft.seek_zero_trigger_positive_enabled} onChange={v => set({ seek_zero_trigger_positive_value: v })} hint="Use um valor positivo." /></div></div></section>
      <section className={`automation-module ${draft.equity_seeker_enabled ? 'module-active' : ''}`}><div className="module-title"><div><h3>Equity Seeker</h3><p>Fecha posições ao alcançar uma meta absoluta de equity.</p></div><Toggle label="Proteção" value={draft.equity_seeker_enabled} onChange={v => set({ equity_seeker_enabled: v })} /></div><Field label={`Meta de equity (${currency})`} value={draft.equity_seeker_target} disabled={!draft.equity_seeker_enabled} onChange={v => set({ equity_seeker_target: v })} hint={Number.isFinite(equity) && draft.equity_seeker_target ? `Equity atual: ${money(equity, currency)}` : 'Defina a meta absoluta.'} /></section>
    </div>
    <div className="automation-footer"><button onClick={save} disabled={saving || !dirty || !!errors.length || !commandsOk}>{saving ? 'Salvando…' : 'Salvar configuração'}</button><button onClick={reset} disabled={saving || !workerOk || !commandsOk}>Rearmar estados</button><span>Profit atual: {Number.isFinite(profit) ? money(profit, currency) : '—'} · última verificação: {dateTime(server.last_check_at)}</span></div>
    <details className="automation-history"><summary>Histórico do worker</summary>{events.length ? <ul>{events.map((event, index) => <li key={event.id || index}><small>{dateTime(event.recorded_at || event.completed_at)}</small><b>{event.action}</b><span className={event.success === false ? 'negative' : 'positive'}>{event.success === false ? event.error || 'falhou' : 'ok'}</span></li>)}</ul> : <p className="muted">Nenhum evento registrado.</p>}</details>
  </Panel>;
}
