import React, { memo, useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { api, money, dateTime } from '../lib.jsx';
import { springSnappy } from '../motion.js';
import './automation-console.css';
import { EMPTY_PLAN, fromPlan, inputModesFromPlan, planWithAllRulesDisabled, reconcileEditorState, sameJson, samePlan, setInputMode } from './automationConsoleState.js';

function pulseCommit() {
  if (window.matchMedia?.('(prefers-reduced-motion: reduce)').matches) return;
  try { navigator.vibrate?.(20); } catch { /* no haptic */ }
}

const n = value => value === '' || value == null || !Number.isFinite(Number(value)) ? null : Number(value);
const STATE_LABELS = {
  unconfigured: 'Não configurado', configured: 'Aguardando confirmação do worker', waiting_position: 'Aguardando posição',
  waiting_data: 'Aguardando dados da conta', waiting_direction: 'Inferindo direção', monitoring: 'Monitorando',
  triggered: 'Disparo em execução', cooldown: 'Disparo confirmado', error: 'Erro na proteção', degraded: 'MT5 desconectado',
};

function localValidation(plan) {
  const errors = [];
  if (plan.stop_loss_enabled) {
    if (n(plan.stop_loss_value) == null && n(plan.stop_loss_percentage) == null) errors.push('Informe limite ou percentual para Stop Loss.');
    if (n(plan.stop_loss_value) != null && n(plan.stop_loss_value) >= 0) errors.push('Stop Loss: valor deve ser negativo.');
    if (n(plan.stop_loss_percentage) != null && n(plan.stop_loss_percentage) <= 0) errors.push('Percentual de Stop Loss deve ser positivo.');
    if (n(plan.stop_loss_value) != null && n(plan.stop_loss_percentage) != null) errors.push('Stop Loss aceita valor ou percentual, não ambos.');
  }
  if (plan.take_profit_enabled) {
    if (n(plan.take_profit_value) == null && n(plan.take_profit_percentage) == null) errors.push('Informe limite ou percentual para Take Profit.');
    if (n(plan.take_profit_value) != null && n(plan.take_profit_value) <= 0) errors.push('Take Profit: valor deve ser positivo.');
    if (n(plan.take_profit_percentage) != null && n(plan.take_profit_percentage) <= 0) errors.push('Percentual de Take Profit deve ser positivo.');
    if (n(plan.take_profit_value) != null && n(plan.take_profit_percentage) != null) errors.push('Take Profit aceita valor ou percentual, não ambos.');
  }
  if (plan.seek_zero_enabled) {
    if (!plan.seek_zero_trigger_negative_enabled && !plan.seek_zero_trigger_positive_enabled) errors.push('Ative ao menos um gatilho do Seek Zero.');
    if (plan.seek_zero_trigger_negative_enabled && (n(plan.seek_zero_trigger_negative_value) == null || n(plan.seek_zero_trigger_negative_value) >= 0)) errors.push('Gatilho de recuperação deve ser negativo.');
    if (plan.seek_zero_trigger_positive_enabled && (n(plan.seek_zero_trigger_positive_value) == null || n(plan.seek_zero_trigger_positive_value) <= 0)) errors.push('Gatilho de proteção deve ser positivo.');
  }
  if (plan.equity_seeker_enabled && (n(plan.equity_seeker_target) == null || n(plan.equity_seeker_target) <= 0)) errors.push('A meta de equity deve ser positiva.');
  if (plan.take_profit_enabled && plan.equity_seeker_enabled) errors.push('Take Profit e Equity Seeker disputam o mesmo TP: habilite apenas um.');
  const configured = plan.stop_loss_enabled || plan.take_profit_enabled || plan.seek_zero_enabled || plan.equity_seeker_enabled;
  if (plan.enabled && !configured) errors.push('Ative e configure ao menos uma proteção.');
  return errors;
}

function statusFor(remote, key, enabled, configured, armed, hasPositions, connected) {
  const state = remote?.protections?.[key]?.state;
  if (state && STATE_LABELS[state]) return STATE_LABELS[state];
  if (!enabled || !configured) return 'Não configurado';
  if (!armed) return 'Aguardando confirmação do worker';
  if (connected === false) return 'MT5 desconectado';
  if (!hasPositions) return 'Aguardando posição';
  return 'Monitorando';
}

function workerErrorLabel(value) {
  if (!value) return '';
  const text = String(value);
  if (text.startsWith('plan_unreadable')) return 'O plano persistido não pôde ser lido. Salve o plano novamente para restaurar a proteção.';
  if (text.startsWith('auto_arm_blocked')) return 'O worker não conseguiu ativar este plano. Ajuste a configuração ou reinicie o estado.';
  if (text === 'mt5_disconnected') return 'MT5 desconectado.';
  if (text === 'account_or_positions_unavailable') return 'A conta ou as posições ainda não estão disponíveis.';
  return text;
}

function AutomationConsole({ commandsEnabled }) {
  const [editor, setEditor] = useState(() => {
    const draft = { ...EMPTY_PLAN };
    return { draft, inputModes: inputModesFromPlan(draft) };
  });
  const { draft, inputModes } = editor;
  const [remote, setRemote] = useState({});
  const [telemetry, setTelemetry] = useState(null);
  const draftTouched = useRef(false);
  const pendingSavedPlan = useRef(null);
  const serverPlanEmpty = useRef(true);
  const refreshInFlight = useRef(false);
  const mounted = useRef(true);
  const [events, setEvents] = useState([]);
  const [loadingEvents, setLoadingEvents] = useState(false);
  const [planLoaded, setPlanLoaded] = useState(false);
  const [activeAction, setActiveAction] = useState('');
  const [message, setMessage] = useState(null);
  const [serverErrors, setServerErrors] = useState([]);
  const [showValidation, setShowValidation] = useState(false);
  const [validationBusy, setValidationBusy] = useState(false);
  const persisted = useMemo(() => fromPlan(remote?.plan), [remote?.plan]);
  const dirty = !samePlan(draft, persisted);
  const errors = useMemo(() => [...localValidation(draft), ...serverErrors], [draft, serverErrors]);
  const account = telemetry?.account || {};
  const currency = account.currency || 'USD';
  const profit = n(account.profit);
  // Equity usado nas automações: o bônus (credit) não é sacável, então a
  // base de percentuais e a comparação do Equity Seeker usam equity sem
  // bônus (equity − crédito). O backend já expõe withdrawable_equity;
  // o fallback mantém a tela consistente com amostras legadas.
  const credit = n(account.credit) ?? 0;
  const equity = n(account.withdrawable_equity) ?? (n(account.equity) == null ? null : n(account.equity) - credit);
  const positions = telemetry?.positions || [];
  const hasPositions = positions.length > 0;
  const workerAlive = telemetry?.worker_alive !== false;
  const connected = telemetry?.connected ?? null;
  const recoverable = Boolean(remote?.last_error && remote?.fired_rule && !remote?.busy);
  const armed = remote?.armed === true;
  // planEnabled is DERIVED server-side from the configured rules (the redundant
  // UI toggle was removed): it is display-only state now.
  const planEnabled = Boolean(draft.stop_loss_enabled || draft.take_profit_enabled || draft.seek_zero_enabled || draft.equity_seeker_enabled);
  const backendPlanEnabled = persisted.enabled;
  // The live status is backend truth, never the draft. A draft switch that has
  // not been saved must not make the console claim protection (or its absence).
  const protectionActive = backendPlanEnabled && armed;
  const needsActivation = planEnabled && !armed;
  const actionable = commandsEnabled === true && planLoaded && workerAlive && !validationBusy && !activeAction;
  const canSave = actionable && !recoverable && (dirty || needsActivation) && (!planEnabled || connected === true);
  const workerError = remote?.last_error && !['mt5_disconnected', 'account_or_positions_unavailable'].includes(remote.last_error)
    ? workerErrorLabel(remote.last_error) : '';

  const refresh = useCallback(async (showLoading = false) => {
    if (refreshInFlight.current) return;
    refreshInFlight.current = true;
    if (showLoading) setLoadingEvents(true);
    try {
      const results = await Promise.allSettled([
        api('/api/automation'),
        api('/api/automation/events?limit=10'),
      ]);
      const [automationResult, eventsResult] = results;
      if (!mounted.current) return;
      if (automationResult.status === 'fulfilled') {
        const response = automationResult.value;
        const next = response.automation || {};
        const nextPlan = fromPlan(next.plan);
        setPlanLoaded(true);
        if (pendingSavedPlan.current && samePlan(nextPlan, pendingSavedPlan.current)) pendingSavedPlan.current = null;
        setRemote(current => sameJson(current, next) ? current : next);
        setTelemetry(current => {
          const value = {
            account: response.account || {},
            positions: response.positions || [],
            connected: response.connected === true,
            worker_alive: response.worker_alive !== false,
            stale_data: response.stale_data === true,
          };
          return sameJson(current, value) ? current : value;
        });
        // Configuration hydration is one-way while the editor is untouched.
        // Do not schedule editor state updates on every telemetry poll.
        // Special case: if the server plan was completely cleared (e.g. on auto_disarmed_flat),
        // reset the editor state so old inputs from previous trade don't linger on screen.
        const hasServerPlan = next?.plan && typeof next.plan === 'object';
        const planIsEmpty = hasServerPlan && !nextPlan.enabled && !nextPlan.stop_loss_enabled && !nextPlan.take_profit_enabled && !nextPlan.seek_zero_enabled && !nextPlan.equity_seeker_enabled;
        if (hasServerPlan) {
          // Hydrate when untouched, or when the worker auto-cleared a plan
          // because the operation ended. An already-empty server plan (or a
          // save the worker rejected and reverted) must not wipe a draft the
          // operator is editing.
          const wasEmpty = serverPlanEmpty.current;
          serverPlanEmpty.current = planIsEmpty;
          const autoCleared = !wasEmpty && planIsEmpty && next?.last_event === 'auto_disarmed_flat';
          if (!draftTouched.current || autoCleared) {
            if (autoCleared) draftTouched.current = false;
            setEditor(current => reconcileEditorState(current, nextPlan, false, pendingSavedPlan.current));
          }
        }
      }
      if (eventsResult.status === 'fulfilled') {
        const nextEvents = eventsResult.value.items || [];
        setEvents(current => sameJson(current, nextEvents) ? current : nextEvents);
      }
      // An events-only failure must not make the worker look dead or disable
      // the configuration controls. Only the automation snapshot is critical.
      if (automationResult.status === 'rejected') throw automationResult.reason;
      if (eventsResult.status === 'rejected') {
        setMessage(current => current?.kind === 'error' ? current : { kind: 'warning', text: `Atividade recente não atualizada: ${eventsResult.reason?.message || 'falha na API'}` });
      }
    } catch (error) {
      if (mounted.current) {
        setTelemetry(current => current ? { ...current, worker_alive: false, stale_data: true } : current);
        setMessage(current => current?.kind === 'error' ? current : { kind: 'warning', text: `Telemetria não atualizada: ${error.message}` });
      }
    } finally {
      refreshInFlight.current = false;
      if (showLoading && mounted.current) setLoadingEvents(false);
    }
  }, []);

  useEffect(() => {
    mounted.current = true;
    let timer;
    const tick = async () => {
      await refresh();
      if (mounted.current) timer = setTimeout(tick, 5000);
    };
    tick();
    return () => { mounted.current = false; clearTimeout(timer); };
  }, [refresh]);

  const RULE_VALUES = {
    stop_loss_enabled: ['stop_loss_value', 'stop_loss_percentage'],
    take_profit_enabled: ['take_profit_value', 'take_profit_percentage'],
    equity_seeker_enabled: ['equity_seeker_target'],
    seek_zero_enabled: ['seek_zero_trigger_negative_enabled', 'seek_zero_trigger_positive_enabled', 'seek_zero_trigger_negative_value', 'seek_zero_trigger_positive_value'],
    seek_zero_trigger_negative_enabled: ['seek_zero_trigger_negative_value'],
    seek_zero_trigger_positive_enabled: ['seek_zero_trigger_positive_value'],
  };
  const update = useCallback((key, value) => {
    draftTouched.current = true;
    setEditor(current => {
      const draft = { ...current.draft, [key]: value };
      // `enabled` is derived (server semantics). Recompute it here so a stale
      // value never disagrees with the toggles and keeps `dirty` honest.
      draft.enabled = Boolean(draft.stop_loss_enabled || draft.take_profit_enabled || draft.seek_zero_enabled || draft.equity_seeker_enabled);
      // Take Profit and Equity Seeker are alternative targets for the same
      // server-side TP. Enabling one turns the other off in the editor so the
      // invalid combination never reaches the API.
      const alternative = key === 'take_profit_enabled' ? 'equity_seeker_enabled'
        : key === 'equity_seeker_enabled' ? 'take_profit_enabled' : null;
      if (value === true && alternative) {
        draft[alternative] = false;
        for (const f of RULE_VALUES[alternative]) draft[f] = f.endsWith('_enabled') ? false : '';
      }
      // Regra desativada não guarda valor: evita ressuscitar número stale do trade anterior.
      if (value === false && RULE_VALUES[key]) for (const f of RULE_VALUES[key]) draft[f] = f.endsWith('_enabled') ? false : '';
      return { ...current, draft };
    });
    setServerErrors([]);
    setMessage(null);
  }, []);
  const fieldHandlers = useRef({});
  const onFieldChange = useCallback(key => {
    if (!fieldHandlers.current[key]) fieldHandlers.current[key] = value => update(key, value);
    return fieldHandlers.current[key];
  }, [update]);
  const onRuleChange = useCallback(key => {
    if (!fieldHandlers.current[`rule:${key}`]) fieldHandlers.current[`rule:${key}`] = value => update(key, value);
    return fieldHandlers.current[`rule:${key}`];
  }, [update]);

  const post = useCallback((url, method, body) => api(url, { method, body: JSON.stringify(body || {}) }), []);

  const savePlan = async () => {
    const clientErrors = localValidation(draft);
    if (clientErrors.length) { setShowValidation(true); setServerErrors(clientErrors); setMessage({ kind: 'error', text: 'Revise os campos destacados antes de salvar.' }); return; }
    if (planEnabled && connected !== true) {
      setMessage({ kind: 'warning', text: 'Conecte o MT5 antes de salvar um plano habilitado. Você ainda pode salvar o plano desabilitado.' });
      return;
    }
    setValidationBusy(true); setActiveAction('save'); setMessage(null); setServerErrors([]);
    try {
      const checked = await post('/api/automation/validate', 'POST', draft);
      if (!checked.valid) {
        setShowValidation(true);
        setServerErrors(checked.errors || ['O plano não passou pela validação.']);
        setMessage({ kind: 'error', text: 'Revise os campos destacados antes de salvar.' });
        return;
      }
      const response = await post('/api/automation/plan', 'PUT', draft);
      if (response.status === 'pending' || response.status === 'queued') {
        setMessage({ kind: 'warning', text: 'Comando ainda pendente no worker. O rascunho foi mantido.' });
      } else {
        const savedPlan = fromPlan(draft);
        const confirmed = response.result?.armed === true;
        // Only hold the optimistic draft while the worker actually confirmed
        // the arm. Otherwise the next snapshot must win and the UI must show
        // exactly what the backend persisted.
        pendingSavedPlan.current = confirmed ? savedPlan : null;
        draftTouched.current = false;
        setEditor({ draft: savedPlan, inputModes: inputModesFromPlan(savedPlan) });
        setShowValidation(false);
        if (confirmed) pulseCommit();
        if (!planEnabled) {
          setMessage({ kind: 'success', text: 'Plano salvo. As proteções estão desativadas.' });
        } else if (confirmed) {
          setMessage({ kind: 'success', text: 'Plano salvo e proteções armadas pelo worker.' });
        } else {
          setMessage({ kind: 'warning', text: 'Plano salvo. O worker ainda não confirmou o armamento; a proteção será ativada automaticamente quando a conta estiver disponível.' });
        }
        await refresh();
      }
    } catch (error) {
      pendingSavedPlan.current = null;
      const validationErrors = Array.isArray(error?.detail?.errors) ? error.detail.errors : [];
      setShowValidation(validationErrors.length > 0);
      setServerErrors(validationErrors);
      setMessage({ kind: 'error', text: error?.message || 'Não foi possível salvar o plano.' });
    } finally { setValidationBusy(false); setActiveAction(''); }
  };

  const deactivate = async () => {
    if (!actionable || !backendPlanEnabled) return;
    setActiveAction('disarm'); setMessage(null);
    try {
      // The backend DERIVES `enabled` from the rule flags, so sending only
      // `enabled: false` re-arms the still-enabled rules. Deactivate must
      // switch every rule off (and clear their values, like the toggles do).
      const payload = planWithAllRulesDisabled(persisted);
      const response = await post('/api/automation/plan', 'PUT', payload);
      if (response.status === 'pending' || response.status === 'queued') {
        setMessage({ kind: 'warning', text: 'Desativação pendente de confirmação do worker.' });
        return;
      }
      pendingSavedPlan.current = null;
      draftTouched.current = false;
      setEditor({ draft: fromPlan(payload), inputModes: inputModesFromPlan(payload) });
      setMessage({ kind: 'success', text: 'Proteções desativadas pelo worker.' });
      await refresh();
    } catch (error) {
      setMessage({ kind: 'error', text: error?.message || 'Não foi possível desativar as proteções.' });
    } finally { setActiveAction(''); }
  };

  const reset = async () => {
    setActiveAction('reset'); setMessage(null);
    try {
      const response = await post('/api/automation/reset', 'POST', {});
      setMessage(response.status === 'completed' ? { kind: 'success', text: 'Estado reiniciado. O plano habilitado será rearmado automaticamente.' } : { kind: 'warning', text: 'Reinício pendente de confirmação do worker.' });
      await refresh();
    } catch (error) { setMessage({ kind: 'error', text: error.message }); }
    finally { setActiveAction(''); }
  };

  const revert = () => { pendingSavedPlan.current = null; draftTouched.current = false; setEditor({ draft: persisted, inputModes: inputModesFromPlan(persisted) }); setServerErrors([]); setShowValidation(false); setMessage(null); };
  const setMoneyMode = useCallback((rule, mode) => {
    draftTouched.current = true;
    setEditor(current => ({
      draft: { ...current.draft, [`${rule}_value`]: mode === 'value' ? current.draft[`${rule}_value`] : '', [`${rule}_percentage`]: mode === 'percent' ? current.draft[`${rule}_percentage`] : '' },
      inputModes: setInputMode(current.inputModes, rule, mode),
    }));
    setServerErrors([]);
  }, []);
  const stopMode = inputModes.stop_loss;
  const takeMode = inputModes.take_profit;
  const statusTone = !planLoaded || !telemetry ? 'loading' : !workerAlive ? 'dead' : connected === false ? 'degraded' : protectionActive ? 'armed' : backendPlanEnabled || planEnabled ? 'ready' : 'off';
  const statusText = !planLoaded || !telemetry ? 'Carregando telemetria' : !workerAlive ? 'Worker indisponível' : connected === false ? 'MT5 desconectado' : protectionActive ? 'Proteções armadas' : dirty ? 'Alterações não salvas' : backendPlanEnabled ? 'Aguardando confirmação do worker' : 'Proteções desativadas';
  const saveLabel = validationBusy ? 'Salvando…' : recoverable ? 'Reinicie para continuar' : planEnabled && !armed ? 'Salvar e ativar' : planEnabled && armed && !dirty ? 'Proteções armadas' : 'Salvar alterações';
  const saveHint = commandsEnabled !== true ? 'Comandos desativados no servidor' : !planLoaded ? 'Carregando o plano persistido' : !workerAlive ? 'Worker indisponível' : recoverable ? 'O último disparo não foi confirmado. Use "Limpar erro e rearmar" no rodapé.' : planEnabled && connected !== true ? 'Conecte o MT5 para ativar a proteção' : undefined;
  const planStateLabel = dirty ? 'ALTERAÇÕES NÃO SALVAS' : protectionActive ? 'PROTEÇÃO ATIVA' : backendPlanEnabled ? 'AGUARDANDO WORKER' : 'DESABILITADO';

  return <section className="automation-console" aria-labelledby="automation-title">
    <header className="ac-header">
      <div className="ac-title-block">
        <div className="ac-heading-line"><span className="ac-kicker">GESTÃO DE RISCO</span><span className={`ac-live-state ${statusTone}`}><i aria-hidden="true" />{statusText}</span></div>
        <h2 id="automation-title">Automações de proteção</h2>
        <p>Habilite o plano, configure as regras e salve. O worker ativa a proteção imediatamente, sem uma segunda etapa. Quando a conta fica sem posições, o escopo da operação é encerrado e o plano é zerado para a próxima entrada.</p>
      </div>
      <div className="ac-account-strip" aria-label="Valores atuais da conta" aria-busy={!telemetry}>
        <div><span>Profit flutuante</span><strong className={profit == null ? '' : profit >= 0 ? 'positive' : 'negative'}>{profit == null ? 'Indisponível' : money(profit, currency)}</strong></div>
        <div><span>Equity (sem bônus)</span><strong>{equity == null ? 'Indisponível' : money(equity, currency)}</strong></div>
        {credit > 0 && <div><span>Bônus (não sacável)</span><strong>{money(credit, currency)}</strong></div>}
        <div><span>Posições</span><strong>{hasPositions ? positions.length : 'Nenhuma'}</strong></div>
      </div>
    </header>

      <div className={`ac-command-strip ${statusTone}`} style={{ transformOrigin: 'bottom center', transition: `transform ${springSnappy.duration}s var(--ease-out, cubic-bezier(0.22,1,0.36,1))` }}>
       <div className="ac-command-copy">
         <b>{protectionActive ? 'Monitoramento de risco ativo' : dirty ? 'Alterações ainda não aplicadas' : backendPlanEnabled ? 'Plano habilitado, aguardando confirmação' : 'Proteções desativadas'}</b>
         <span>{protectionActive ? (hasPositions ? 'As proteções ativas estão sendo verificadas pelo worker.' : 'Proteções ativas, aguardando abertura de posição.') : dirty ? (planEnabled ? 'Clique em Salvar e ativar para o worker aplicar e confirmar a proteção.' : 'Clique em Salvar alterações para aplicar a desativação.') : backendPlanEnabled ? 'O plano está habilitado e salvo. O worker confirma a proteção automaticamente.' : 'Habilite o plano, configure as regras e clique em Salvar e ativar.'}</span>
      </div>
     </div>

    {commandsEnabled === false && <div className="ac-notice warning" role="status"><b>Comandos bloqueados pelo servidor.</b> A configuração e a telemetria continuam disponíveis. Para alterar ou ativar, habilite os comandos operacionais na configuração do servidor.</div>}
    {telemetry && !workerAlive && <div className="ac-notice error" role="alert"><b>Worker indisponível.</b> Nenhuma mutação será enviada. Últimos valores persistidos permanecem visíveis.</div>}
    {telemetry && connected === false && workerAlive && <div className="ac-notice error" role="alert"><b>MT5 desconectado.</b> Reconecte o terminal. O plano salvo será ativado automaticamente quando a conexão voltar.</div>}
    {telemetry && workerAlive && workerError && <div className="ac-notice warning" role="status"><b>O worker reportou uma pendência.</b> {workerError}</div>}
    <div className={`ac-dirty-row ${dirty ? '' : 'is-empty'}`} aria-hidden={!dirty}>{dirty && <><span><b>Rascunho editado.</b></span><button type="button" className="ac-button ac-button-quiet" onClick={revert}>Descartar edições</button></>}</div>
    {message && <div className={`ac-message ${message.kind}`} role={message.kind === 'error' ? 'alert' : 'status'}>{message.text}</div>}

    <div className="ac-section-heading"><div><h3>Regras de saída</h3><p>Valores absolutos usam a moeda da conta. Percentuais e a meta do Equity Seeker são calculados sobre o equity sem bônus (equity − crédito), pois o bônus não é sacável.</p></div><span className="ac-last-check">Última verificação <b>{remote?.last_check_at ? dateTime(remote.last_check_at * 1000) : planLoaded ? 'Sem leitura' : 'Carregando…'}</b></span></div>

    <div className="ac-protection-grid">
      <ProtectionCard className="risk" title="Stop Loss" description="Fecha as posições quando o profit atinge o limite de perda." enabled={draft.stop_loss_enabled} onEnabled={onRuleChange('stop_loss_enabled')} disabled={!planLoaded} masterEnabled={backendPlanEnabled} state={statusFor(remote, 'stop_loss', draft.stop_loss_enabled, n(draft.stop_loss_value) != null || n(draft.stop_loss_percentage) != null, armed, hasPositions, connected)} stateCode={remote?.protections?.stop_loss?.state} active={protectionActive && persisted.stop_loss_enabled}>
        <div className="ac-input-label"><label htmlFor="stop-loss-mode">Base do limite</label><select id="stop-loss-mode" value={stopMode} onChange={event => setMoneyMode('stop_loss', event.target.value)} disabled={!planLoaded}><option value="value">Valor da conta</option><option value="percent">Percentual do equity (sem bônus)</option></select></div>
        <NumberField disabled={!planLoaded} id="stop-loss-value" label={stopMode === 'percent' ? 'Perda máxima' : 'Limite de profit'} suffix={stopMode === 'percent' ? '%' : currency} value={stopMode === 'percent' ? draft.stop_loss_percentage : draft.stop_loss_value} onChange={onFieldChange(stopMode === 'percent' ? 'stop_loss_percentage' : 'stop_loss_value')} error={showValidation && errors.some(error => error.includes('Stop Loss')) ? errors.find(error => error.includes('Stop Loss')) : null} />
        <Proximity remote={remote?.protections?.stop_loss} current={profit} threshold={stopMode === 'percent' && equity != null ? -Math.abs(equity * Number(draft.stop_loss_percentage || 0) / 100) : n(draft.stop_loss_value)} mode="lower" currency={currency} />
      </ProtectionCard>

      <ProtectionCard className="reward" title="Take Profit" description="Fecha as posições quando o resultado alcança o objetivo configurado." enabled={draft.take_profit_enabled} onEnabled={onRuleChange('take_profit_enabled')} disabled={!planLoaded} masterEnabled={backendPlanEnabled} state={statusFor(remote, 'take_profit', draft.take_profit_enabled, n(draft.take_profit_value) != null || n(draft.take_profit_percentage) != null, armed, hasPositions, connected)} stateCode={remote?.protections?.take_profit?.state} active={protectionActive && persisted.take_profit_enabled}>
        <div className="ac-input-label"><label htmlFor="take-profit-mode">Base do objetivo</label><select id="take-profit-mode" value={takeMode} onChange={event => setMoneyMode('take_profit', event.target.value)} disabled={!planLoaded}><option value="value">Valor da conta</option><option value="percent">Percentual do equity (sem bônus)</option></select></div>
        <NumberField disabled={!planLoaded} id="take-profit-value" label={takeMode === 'percent' ? 'Ganho desejado' : 'Meta de profit'} suffix={takeMode === 'percent' ? '%' : currency} value={takeMode === 'percent' ? draft.take_profit_percentage : draft.take_profit_value} onChange={onFieldChange(takeMode === 'percent' ? 'take_profit_percentage' : 'take_profit_value')} error={showValidation ? errors.find(error => error.includes('Take Profit')) || null : null} />
        <Proximity remote={remote?.protections?.take_profit} current={profit} threshold={takeMode === 'percent' && equity != null ? Math.abs(equity * Number(draft.take_profit_percentage || 0) / 100) : n(draft.take_profit_value)} mode="higher" currency={currency} />
      </ProtectionCard>

      <ProtectionCard className="zero" title="Seek Zero" description="Define uma condição de recuperação ou preservação de lucro antes de retornar ao zero." enabled={draft.seek_zero_enabled} onEnabled={onRuleChange('seek_zero_enabled')} disabled={!planLoaded} masterEnabled={backendPlanEnabled} state={statusFor(remote, 'seek_zero', draft.seek_zero_enabled, (draft.seek_zero_trigger_negative_enabled && n(draft.seek_zero_trigger_negative_value) != null) || (draft.seek_zero_trigger_positive_enabled && n(draft.seek_zero_trigger_positive_value) != null), armed, hasPositions, connected)} stateCode={remote?.protections?.seek_zero?.state} active={protectionActive && persisted.seek_zero_enabled}>
        <div className="ac-zero-grid">
          <TriggerField disabled={!planLoaded} id="zero-recovery" title="Gatilho de recuperação" detail="Ativa no resultado negativo e acompanha a volta ao zero." enabled={draft.seek_zero_trigger_negative_enabled} onEnabled={onRuleChange('seek_zero_trigger_negative_enabled')} value={draft.seek_zero_trigger_negative_value} onChange={onFieldChange('seek_zero_trigger_negative_value')} suffix={currency} error={showValidation ? errors.find(error => error.includes('recuperação')) || null : null} />
          <TriggerField disabled={!planLoaded} id="zero-protection" title="Gatilho de proteção" detail="Protege o resultado positivo quando se aproxima do zero." enabled={draft.seek_zero_trigger_positive_enabled} onEnabled={onRuleChange('seek_zero_trigger_positive_enabled')} value={draft.seek_zero_trigger_positive_value} onChange={onFieldChange('seek_zero_trigger_positive_value')} suffix={currency} error={showValidation ? errors.find(error => error.includes('proteção')) || null : null} />
        </div>
        <Proximity remote={remote?.protections?.seek_zero} current={profit} threshold={profit != null && profit < 0 ? n(draft.seek_zero_trigger_negative_value) : n(draft.seek_zero_trigger_positive_value)} mode="nearest" currency={currency} />
      </ProtectionCard>

      <ProtectionCard className="equity" title="Equity Seeker" description="Encerra as posições quando o equity sem bônus cruza a meta, acompanhando a direção identificada ao ativar." enabled={draft.equity_seeker_enabled} onEnabled={onRuleChange('equity_seeker_enabled')} disabled={!planLoaded} masterEnabled={backendPlanEnabled} state={statusFor(remote, 'equity_seeker', draft.equity_seeker_enabled, n(draft.equity_seeker_target) != null, armed, hasPositions, connected)} stateCode={remote?.protections?.equity_seeker?.state} active={protectionActive && persisted.equity_seeker_enabled}>
        <NumberField disabled={!planLoaded} id="equity-target" label="Meta de equity (sem bônus)" suffix={currency} value={draft.equity_seeker_target} onChange={onFieldChange('equity_seeker_target')} error={showValidation ? errors.find(error => error.includes('equity')) || null : null} />
        <div className="ac-equity-reading"><span>Direção observada</span><b>{remote?.equity_seeker_side === 'up' ? 'Subida até a meta' : remote?.equity_seeker_side === 'down' ? 'Queda até a meta' : protectionActive && persisted.equity_seeker_enabled ? 'Aguardando movimento para inferir' : 'Definida ao ativar'}</b></div>
        <Proximity remote={remote?.protections?.equity_seeker} current={equity} threshold={n(draft.equity_seeker_target)} mode="nearest" currency={currency} />
      </ProtectionCard>
    </div>

    <div className="ac-recalc-row">
      <label className="ac-rule-toggle ac-switch">
        <input type="checkbox" checked={draft.recalculate_on_new_operation !== false} onChange={event => update('recalculate_on_new_operation', event.target.checked)} disabled={!planLoaded} />
        <span className="ac-switch-track" aria-hidden="true"><i /></span>
        <span><b>Recalcular TP/SL em nova operação do mesmo ativo</b><small>{draft.recalculate_on_new_operation !== false ? 'Ativado: posições novas no ativo sob escopo entram no cálculo agregado do TP.' : 'Desativado: o TP instalado no armamento é mantido e posições novas no mesmo ativo não recebem o TP automático.'}</small></span>
      </label>
    </div>

    <div className="ac-save-row">
      <span className={`ac-plan-state ${protectionActive ? 'on' : ''}`}>{planStateLabel}</span>
      <div className="ac-command-buttons">
        <button className="ac-button ac-button-primary" type="button" onClick={savePlan} disabled={!canSave} title={saveHint}>
          {saveLabel}
        </button>
        <button className="ac-button ac-button-danger" type="button" onClick={deactivate} disabled={!actionable || !backendPlanEnabled} title={!backendPlanEnabled ? 'As proteções já estão desativadas' : commandsEnabled !== true ? 'Comandos desativados no servidor' : undefined}>
          {activeAction === 'disarm' ? 'Desativando…' : 'Desativar proteções'}
        </button>
      </div>
    </div>

    {showValidation && errors.length > 0 && <div className="ac-validation" role="alert"><b>O plano precisa de ajustes</b><ul>{[...new Set(errors)].map(error => <li key={error}>{error}</li>)}</ul></div>}

    <footer className="ac-footer">
      <div className="ac-footer-copy"><span>Estado do circuit breaker</span><b>{remote?.circuit_state || remote?.circuit_breaker || (connected ? 'CLOSED' : 'OPEN / MT5 OFFLINE')}</b></div>
      <div className="ac-footer-actions"><button className="ac-button ac-button-quiet" type="button" onClick={reset} disabled={!planLoaded || commandsEnabled !== true || !workerAlive || !!activeAction} title={commandsEnabled === false ? 'Comandos desativados no servidor' : undefined}>{activeAction === 'reset' ? 'Reiniciando…' : recoverable ? 'Limpar erro e rearmar' : 'Reiniciar estado'}</button></div>
    </footer>

    <section className="ac-event-section" aria-labelledby="automation-events-title">
      <div className="ac-section-heading"><div><h3 id="automation-events-title">Atividade recente</h3><p>Transições da automação e comandos auditados pelo worker.</p></div><button type="button" className="ac-refresh" onClick={() => refresh(true)} disabled={loadingEvents}>{loadingEvents ? 'Atualizando…' : 'Atualizar agora'}</button></div>
      {events.length ? <ol className="ac-events">{events.slice(0, 10).map((event, index) => <li key={`${event.at || event.recorded_at || 'event'}-${index}`} className={event.error || event.success === false ? 'failed' : ''}><span className="ac-event-marker" aria-hidden="true" /><div><b>{eventLabel(event.event || event.action)}</b><small>{event.rule ? ruleLabel(event.rule) : event.detail?.enabled_rules?.map(ruleLabel).join(', ') || event.error || event.source || 'Alteração de estado'}</small></div><time>{event.at || event.recorded_at ? dateTime(Number(event.at || event.recorded_at) * 1000) : 'Horário não informado'}</time></li>)}</ol> : <div className="ac-events-empty">{!planLoaded ? 'Carregando eventos…' : 'Nenhuma execução ou alteração registrada.'}</div>}
    </section>
  </section>;
}

export default memo(AutomationConsole);

const ProtectionCard = memo(function ProtectionCard({ className, title, description, enabled, onEnabled, state, stateCode, active, disabled, masterEnabled, children }) {
  return <article className={`ac-protection ${className} ${active ? 'is-active' : ''}`}>
    <div className="ac-protection-head"><div><span className={`ac-state-marker ${stateCode || (active ? 'monitoring' : 'configured')}`} aria-hidden="true" /><h4>{title}</h4></div><label className="ac-rule-toggle ac-switch"><input type="checkbox" checked={enabled} onChange={event => onEnabled(event.target.checked)} disabled={disabled} /><span className="ac-switch-track" aria-hidden="true"><i /></span><span>{active ? 'Proteção ativa' : enabled ? (masterEnabled ? 'Aguardando worker' : 'Plano desativado') : 'Desativada'}</span></label></div>
    <p className="ac-protection-description">{description}</p>
    <div className="ac-rule-state"><span>ESTADO ATUAL</span><b>{state}</b></div>
    <div className="ac-protection-body">{children}</div>
  </article>;
});

const NumberField = memo(function NumberField({ id, label, suffix, value, onChange, error, disabled }) {
  return <div className="ac-field"><label htmlFor={id}>{label}</label><div className="ac-number-wrap"><input id={id} type="number" inputMode="decimal" step="any" value={value} onChange={event => onChange(event.target.value)} disabled={disabled} aria-invalid={!!error} aria-describedby={error ? `${id}-error` : undefined} placeholder="0.00" /><span>{suffix}</span></div><small className="ac-field-error" id={`${id}-error`} aria-live="polite">{error || '\u00a0'}</small></div>;
});

const TriggerField = memo(function TriggerField({ id, title, detail, enabled, onEnabled, value, onChange, suffix, error, disabled }) {
  return <div className="ac-trigger-field"><label className="ac-trigger-toggle ac-switch"><input type="checkbox" checked={enabled} onChange={event => onEnabled(event.target.checked)} disabled={disabled} /><span className="ac-switch-track" aria-hidden="true"><i /></span><span><b>{title}</b><small>{detail}</small></span></label><div className="ac-number-wrap"><input id={id} aria-label={title} type="number" inputMode="decimal" step="any" value={value} onChange={event => onChange(event.target.value)} disabled={!enabled || disabled} aria-invalid={!!error} placeholder="0.00" /><span>{suffix}</span></div><small className="ac-field-error" aria-live="polite">{error || '\u00a0'}</small></div>;
});

function Proximity({ remote, current, threshold, mode, currency }) {
  const remoteMatchesDraft = remote?.threshold != null && threshold != null && Number(remote.threshold) === Number(threshold);
  const distance = remoteMatchesDraft && remote?.distance != null ? Number(remote.distance) : current != null && threshold != null ? Math.abs(threshold - current) : null;
  const remaining = remoteMatchesDraft && remote?.remaining_pct != null ? Number(remote.remaining_pct) : distance != null && threshold != null ? Math.min(100, distance / Math.max(Math.abs(threshold), Math.abs(current || 0), 1) * 100) : null;
  const ratio = remaining == null ? null : Math.max(0, Math.min(100, 100 - remaining));
  const close = current != null && threshold != null && (mode === 'lower' ? current <= threshold : mode === 'higher' ? current >= threshold : distance != null && distance <= Math.max(1, Math.abs(threshold) * 0.01));
  const width = `${ratio == null ? 0 : ratio}%`;
  return <div className="ac-proximity"><div className="ac-proximity-label"><span>Proximidade do gatilho</span><b>{close ? 'Condição atingida' : distance == null ? 'Aguardando cotação' : `Folga ${money(distance, currency)}`}</b></div><div className="ac-progress" role="progressbar" aria-label="Proximidade do gatilho" aria-valuemin="0" aria-valuemax="100" aria-valuenow={ratio == null ? 0 : Math.round(ratio)}><i style={{ width, transition: `width ${springSnappy.duration}s var(--ease-out, cubic-bezier(0.22,1,0.36,1))` }} /></div><div className="ac-proximity-values"><span>Atual {current == null ? 'Indisponível' : money(current, currency)}</span><span>Gatilho {threshold == null ? 'Não definido' : money(threshold, currency)}</span></div></div>;
}

function eventLabel(value = '') {
  const key = String(value).toLowerCase();
  const labels = { plan_saved: 'Plano salvo', armed: 'Proteções armadas', disarmed: 'Proteções desarmadas', auto_disarmed_flat: 'Proteções desarmadas (conta sem posições)', reset: 'Estado reiniciado', stop_loss_triggered: 'Stop Loss disparado', take_profit_triggered: 'Take Profit disparado', equity_seeker_triggered: 'Equity Seeker disparado', seek_zero_triggered: 'Seek Zero disparado', stop_loss_close_confirmed: 'Stop Loss confirmado', take_profit_close_confirmed: 'Take Profit confirmado', equity_seeker_close_confirmed: 'Equity Seeker confirmado', seek_zero_close_confirmed: 'Seek Zero confirmado', automation_plan_replace: 'Atualização do plano', automation_arm: 'Comando de armamento', automation_reset: 'Comando de reinício' };
  return labels[key] || String(value).replaceAll('_', ' ');
}
function ruleLabel(value = '') { return ({ stop_loss: 'Stop Loss', take_profit: 'Take Profit', equity_seeker: 'Equity Seeker', seek_zero: 'Seek Zero' })[value] || value; }
