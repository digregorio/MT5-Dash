import test from 'node:test';
import assert from 'node:assert/strict';
import {
  EMPTY_PLAN,
  fromPlan,
  inputModesFromPlan,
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
});
