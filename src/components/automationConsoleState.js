export const EMPTY_PLAN = {
  enabled: false,
  stop_loss_enabled: false,
  stop_loss_value: '',
  stop_loss_percentage: '',
  take_profit_enabled: false,
  take_profit_value: '',
  take_profit_percentage: '',
  seek_zero_enabled: false,
  seek_zero_trigger_negative_enabled: false,
  seek_zero_trigger_negative_value: '',
  seek_zero_trigger_positive_enabled: false,
  seek_zero_trigger_positive_value: '',
  equity_seeker_enabled: false,
  equity_seeker_target: '',
  recalculate_on_new_operation: true,
};

const PLAN_FIELDS = Object.keys(EMPTY_PLAN);

export function fromPlan(plan) {
  const value = plan || {};
  const stop = value.stop_loss_value ?? value.stop_loss;
  const take = value.take_profit_value ?? value.take_profit;
  const equity = value.equity_seeker_target ?? value.equity_target;
  const recovery = value.seek_zero_trigger_negative_value ?? value.zero_recovery;
  const protection = value.seek_zero_trigger_positive_value ?? value.zero_protection;
  // Mirror the persisted flags exactly. Only compact legacy payloads that do
  // not carry a flag may infer it from a present value; an explicit `false`
  // must never be turned back on by a remembered (disabled) value.
  const flag = (key, legacyValue) => value[key] === true || (value[key] == null && legacyValue != null);
  const stopLossEnabled = flag('stop_loss_enabled', stop);
  const takeProfitEnabled = flag('take_profit_enabled', take);
  const seekZeroEnabled = flag('seek_zero_enabled', recovery ?? protection);
  const equitySeekerEnabled = flag('equity_seeker_enabled', equity);
  return {
    // `enabled` is DERIVED from the rule flags, exactly as the backend does
    // (AutomationPlan.parse). Trusting a stale `enabled` here made a draft
    // look dirty forever after a save and let the editor disagree with the
    // server about whether the plan is on.
    enabled: stopLossEnabled || takeProfitEnabled || seekZeroEnabled || equitySeekerEnabled,
    stop_loss_enabled: stopLossEnabled,
    stop_loss_value: stop ?? '',
    stop_loss_percentage: value.stop_loss_percentage ?? '',
    take_profit_enabled: takeProfitEnabled,
    take_profit_value: take ?? '',
    take_profit_percentage: value.take_profit_percentage ?? '',
    seek_zero_enabled: seekZeroEnabled,
    seek_zero_trigger_negative_enabled: flag('seek_zero_trigger_negative_enabled', recovery),
    seek_zero_trigger_negative_value: recovery ?? '',
    seek_zero_trigger_positive_enabled: flag('seek_zero_trigger_positive_enabled', protection),
    seek_zero_trigger_positive_value: protection ?? '',
    equity_seeker_enabled: equitySeekerEnabled,
    equity_seeker_target: equity ?? '',
    // Recálculo automático TP/SL em nova operação do mesmo ativo: ativado
    // por padrão; somente um `false` explícito do servidor desliga.
    recalculate_on_new_operation: value.recalculate_on_new_operation !== false,
  };
}

export function planWithAllRulesDisabled(plan) {
  const value = plan || {};
  return {
    enabled: false,
    stop_loss_enabled: false,
    stop_loss_value: '',
    stop_loss_percentage: '',
    take_profit_enabled: false,
    take_profit_value: '',
    take_profit_percentage: '',
    seek_zero_enabled: false,
    seek_zero_trigger_negative_enabled: false,
    seek_zero_trigger_negative_value: '',
    seek_zero_trigger_positive_enabled: false,
    seek_zero_trigger_positive_value: '',
    equity_seeker_enabled: false,
    equity_seeker_target: '',
    recalculate_on_new_operation: value.recalculate_on_new_operation !== false,
  };
}

export function samePlan(left, right) {
  return PLAN_FIELDS.every(key => {
    const a = left?.[key], b = right?.[key];
    // empty-string and null/undefined are equivalent (empty field), but
    // non-empty values must match exactly — String() would collapse 0/false
    const norm = v => (v == null || v === '' ? '' : String(v));
    // numeric fields: coerce via Number when both look numeric to avoid "0" vs 0 mismatch
    const sa = norm(a), sb = norm(b);
    if (sa === '' && sb === '') return true;
    return sa === sb;
  });
}

export function inputModesFromPlan(plan) {
  return {
    stop_loss: plan?.stop_loss_percentage != null && plan.stop_loss_percentage !== '' ? 'percent' : 'value',
    take_profit: plan?.take_profit_percentage != null && plan.take_profit_percentage !== '' ? 'percent' : 'value',
  };
}

export function setInputMode(modes, rule, mode) {
  return { ...modes, [rule]: mode === 'percent' ? 'percent' : 'value' };
}

export function sameJson(left, right) {
  return JSON.stringify(left) === JSON.stringify(right);
}

/** Reconcile a remote plan without replacing a touched draft or a just-saved plan awaiting snapshot propagation. */
export function reconcileEditorState(editor, serverPlan, touched, pendingSavedPlan = null) {
  if (touched || (pendingSavedPlan && !samePlan(serverPlan, pendingSavedPlan)) || samePlan(editor.draft, serverPlan)) return editor;
  const modes = inputModesFromPlan(serverPlan);
  // The draft must follow the persisted plan even when the input mode did not
  // change. Returning the old editor because only the mode matched left the
  // UI showing an empty/stale plan after the worker loaded a saved one.
  return { draft: serverPlan, inputModes: sameJson(editor.inputModes, modes) ? editor.inputModes : modes };
}
