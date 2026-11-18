import test from 'node:test';
import assert from 'node:assert/strict';
import {
  EMPTY_PLAN,
  fromPlan,
  inputModesFromPlan,
  planWithAllRulesDisabled,
  reconcileEditorState,
  samePlan,
  setInputMode,
} from '../src/components/automationConsoleState.js';

test('automation console draft isolation', async t => {
  await t.test('keeps a touched draft unchanged when server polling returns the persisted plan', () => {
    const draft = { ...EMPTY_PLAN, enabled: true, stop_loss_enabled: true, stop_loss_value: '1' };
    const serverPlan = fromPlan({ enabled: false, stop_loss_enabled: true, stop_loss_value: -100 });
    const editor = { draft, inputModes: inputModesFromPlan(draft) };

    assert.equal(reconcileEditorState(editor, serverPlan, true), editor);
  });

  await t.test('hydrates a clean draft only when a different saved plan arrives', () => {
    const draft = { ...EMPTY_PLAN };
    const serverPlan = fromPlan({ enabled: true, take_profit_enabled: true, take_profit_value: 125 });
    const reconciled = reconcileEditorState({ draft, inputModes: inputModesFromPlan(draft) }, serverPlan, false);

    assert.deepEqual(reconciled.draft, serverPlan);
    assert.equal(reconcileEditorState(reconciled, serverPlan, false), reconciled);
    assert.equal(samePlan(draft, serverPlan), false);
  });

  await t.test('keeps percentage mode selected even while its field is still empty', () => {
    const draft = fromPlan({ stop_loss_enabled: true, stop_loss_value: -50 });
    const initialEditor = { draft, inputModes: inputModesFromPlan(draft) };
    const changedEditor = {
      draft: { ...draft, stop_loss_value: '', stop_loss_percentage: '' },
      inputModes: setInputMode(initialEditor.inputModes, 'stop_loss', 'percent'),
    };
    const polledPlan = fromPlan({ stop_loss_enabled: true, stop_loss_value: -50 });

    assert.equal(changedEditor.inputModes.stop_loss, 'percent');
    assert.equal(reconcileEditorState(changedEditor, polledPlan, true), changedEditor);
  });

  await t.test('mirrors explicit false flags even when a rule value is retained', () => {
    const plan = fromPlan({
      enabled: false,
      stop_loss_enabled: false, stop_loss_value: -50,
      take_profit_enabled: false, take_profit_value: 100,
      seek_zero_enabled: false,
      seek_zero_trigger_negative_enabled: false, seek_zero_trigger_negative_value: -10,
      equity_seeker_enabled: false, equity_seeker_target: 160,
    });

    assert.equal(plan.enabled, false);
    assert.equal(plan.stop_loss_enabled, false);
    assert.equal(plan.take_profit_enabled, false);
    assert.equal(plan.seek_zero_enabled, false);
    assert.equal(plan.seek_zero_trigger_negative_enabled, false);
    assert.equal(plan.equity_seeker_enabled, false);
    assert.equal(plan.stop_loss_value, -50);
    assert.equal(plan.take_profit_value, 100);
    assert.equal(plan.equity_seeker_target, 160);
  });

  await t.test('infers flags only for legacy payloads without an explicit flag', () => {
    const plan = fromPlan({
      enabled: true,
      stop_loss: -50,
      take_profit: 100,
      zero_recovery: -10,
      equity_target: 160,
    });

    assert.equal(plan.stop_loss_enabled, true);
    assert.equal(plan.take_profit_enabled, true);
    assert.equal(plan.seek_zero_enabled, true);
    assert.equal(plan.seek_zero_trigger_negative_enabled, true);
    assert.equal(plan.equity_seeker_enabled, true);
  });

  await t.test('derives enabled from the rule flags, never from a stale value', () => {
    // A stale enabled=false must not hide configured rules, and a stale
    // enabled=true must not claim an empty plan is on (dirty-loop fix).
    assert.equal(fromPlan({ enabled: false, stop_loss_enabled: true, stop_loss_value: -50 }).enabled, true);
    assert.equal(fromPlan({ enabled: true, stop_loss_enabled: false }).enabled, false);
    assert.equal(fromPlan({ enabled: true, equity_seeker_enabled: true, equity_seeker_target: 125 }).enabled, true);
  });

  await t.test('deactivate clears every rule flag and value', () => {
    const persisted = fromPlan({ enabled: true, stop_loss_enabled: true, stop_loss_value: -50, equity_seeker_enabled: true, equity_seeker_target: 125 });
    const payload = planWithAllRulesDisabled(persisted);
    assert.equal(payload.enabled, false);
    assert.equal(payload.stop_loss_enabled, false);
    assert.equal(payload.stop_loss_value, '');
    assert.equal(payload.equity_seeker_enabled, false);
    assert.equal(payload.equity_seeker_target, '');
    const roundTripped = fromPlan(payload);
    assert.equal(roundTripped.enabled, false);
    assert.equal(roundTripped.stop_loss_enabled, false);
    assert.equal(roundTripped.equity_seeker_enabled, false);
    // Only `enabled:false` with flags still on would re-arm server-side; the
    // flags themselves must be off.
    assert.equal(payload.stop_loss_enabled || payload.take_profit_enabled || payload.seek_zero_enabled || payload.equity_seeker_enabled, false);
  });

  await t.test('recalc on new operation defaults on and mirrors explicit false', () => {
    const legacy = fromPlan({ enabled: true, take_profit_enabled: true, take_profit_value: 100 });
    assert.equal(legacy.recalculate_on_new_operation, true);
    const off = fromPlan({ enabled: true, take_profit_enabled: true, take_profit_value: 100, recalculate_on_new_operation: false });
    assert.equal(off.recalculate_on_new_operation, false);
    const draft = { ...off, recalculate_on_new_operation: false };
    assert.equal(samePlan(draft, off), true);
    assert.equal(samePlan(draft, legacy), false);
  });
});
