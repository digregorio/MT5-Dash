# DST Shadow Remediation Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Religar a captura DST-shadow com abertura e fechamento, preservar a supressão de alertas de fechamento e tornar intents/Drex determinísticos offline.

**Architecture:** Checkpoint antes do ledger, eventos capturados antes do retry e arquivo separado fail-open. O comportamento live permanece inalterado e disabled continua sem I/O.

**Tech Stack:** Python 3.14, pytest, SQLite temporário, fakes de worker/tracker.

**Spec:** `docs/superpowers/specs/2026-12-10-dst-shadow-remediation-design.md`

## Global Constraints

- `DST_SHADOW_FILTERS_ENABLED=false` por default e nenhuma ativação nesta tarefa.
- Captura sempre separada do banco operacional e fail-open.
- Fechamento não volta a emitir feed/toast; abertura permanece inalterada.
- Não remover gates de provider nem usar skip para Drex.
- Nenhum commit sem confirmação específica do usuário.

## Review Focus

- Fechamento deve existir no shadow sem existir no feed: Task 2.
- Exceção na captura não pode alterar ledger/retry: Task 2.
- `open_sig` sem `time` não pode abortar o símbolo nem chamar provider: Task 3.
- Stubs reais precisam de regressão permanente: Task 3.
- `.env.ai` ausente não pode alterar o resultado do teste Drex: Task 4.

---

### Task 1: Hook de captura no worker

**Files:**
- Modify: `services/ict/alert_worker.py:1358-1400`
- Create: `tests/test_dst_shadow_worker_capture.py`

**Interfaces:**
- Antes: `before = checkpoint(tracker, symbol, timeframe)`.
- Depois: `events = process_bars(...)`; `capture_from_worker(..., before=before, events=events)` antes de `_retry_dst_intents()`.

- [ ] **Step 1: Escrever teste RED do hook**
  Criar `test_worker_captures_events_with_pre_ledger_checkpoint_before_retry`, usando worker fake e spy de `capture_from_worker`.

- [ ] **Step 2: Executar RED**
  Run: `py -3.14 -m pytest tests/test_dst_shadow_worker_capture.py -q`
  Expected: captura ausente ou `process_bars` com retorno descartado.

- [ ] **Step 3: Implementar hook mínimo**
  Importar `checkpoint`/`capture_from_worker`, capturar `before`, reter `events` e chamar a captura na ordem do spec sem alterar o retry.

- [ ] **Step 4: Executar GREEN**
  Run: `py -3.14 -m pytest tests/test_dst_shadow_worker_capture.py tests/test_dst_shadow_capture.py -q`
  Expected: PASS.

### Task 2: Fechamento, falha e disabled no fluxo real

**Files:**
- Modify: `services/ict/alert_worker.py:1289-1305`
- Modify: `tests/test_dst_shadow_worker_capture.py`

**Interfaces:**
- Evento fechado capturado, enquanto `dst_closed_alerts_disabled` permanece terminal no intent.
- Remoção do `else` morto após `continue`.

- [ ] **Step 1: Escrever testes RED de comportamento**
  Criar `test_closed_event_reaches_shadow_without_feed_or_toast`, `test_capture_failure_does_not_change_ledger_or_retry` e `test_disabled_capture_does_no_io`.

- [ ] **Step 2: Executar RED**
  Run: `py -3.14 -m pytest tests/test_dst_shadow_worker_capture.py tests/test_dema_supertrend_board.py -q`
  Expected: fechamento ausente no hook/falha de prova de contrato.

- [ ] **Step 3: Preservar política e remover dead code**
  Manter supressão e alerta de abertura; eliminar somente o ramo inalcançável. Garantir que exceções externas à captura também não interrompam o ciclo.

- [ ] **Step 4: Executar GREEN**
  Run: `py -3.14 -m pytest tests/test_dst_shadow_worker_capture.py tests/test_dema_supertrend_board.py tests/test_dst_shadow_capture.py -q`
  Expected: PASS, incluindo o teste de fechamento já existente.

### Task 3: Guards de intents e `open_sig` sem `time`

**Files:**
- Modify: `services/ict/alert_worker.py:1370-1397`
- Create: `tests/test_dst_intent_inputs.py`

**Interfaces:**
- `open_sig` sem `time` retorna `{"enabled": False, "mode": "shadow", "actionable": False, "risk": None, "market_context": None, "minutes_to_event": None}` sem chamar provider.

- [ ] **Step 1: Escrever testes RED**
  Criar `test_real_signal_series_stub_carries_time`, `test_intent_inputs_tolerates_stub_without_time` e `test_open_sig_without_time_is_inactionable_and_does_not_abort_other_symbols`.

- [ ] **Step 2: Executar RED**
  Run: `py -3.14 -m pytest tests/test_dst_intent_inputs.py -q`
  Expected: guards ausentes/comportamento inseguro.

- [ ] **Step 3: Implementar retorno inactionable**
  Fazer early return antes de `next()` para timestamp vazio; preservar stubs e comportamento para entradas válidas.

- [ ] **Step 4: Executar GREEN**
  Run: `py -3.14 -m pytest tests/test_dst_intent_inputs.py tests/test_dst_shadow_filters.py tests/test_dema_supertrend_board.py -q`
  Expected: PASS.

### Task 4: Drex hermético e gate DST

**Files:**
- Modify: `tests/test_ict_ai_cohorts.py:128-140`
- Create: `docs/forensics/2026-12-10-dst-shadow-remediation.md`

**Interfaces:**
- `monkeypatch.setenv("METATRADER_DASH_AI4_API_KEY", "sk-test")`, com `review_idea` mockado e nenhuma rede.

- [ ] **Step 1: Executar RED sem credencial**
  Run: `py -3.14 -m pytest tests/test_ict_ai_cohorts.py::test_reviewer_uses_actual_drex_version -q`
  Expected: `KeyError: prompt_version` no ambiente limpo.

- [ ] **Step 2: Tornar o teste hermético**
  Adicionar somente a chave fictícia via monkeypatch e manter o mock; não alterar produção nem remover o gate.

- [ ] **Step 3: Executar GREEN**
  Run: mesmo teste e `py -3.14 -m pytest tests/test_ict_ai_cohorts.py -q`
  Expected: PASS sem `.env.ai`.

- [ ] **Step 4: Gate DST completo**
  Run: `py -3.14 -m pytest tests/test_dst_shadow_capture.py tests/test_dst_shadow_worker_capture.py tests/test_dst_intent_inputs.py tests/test_dema_supertrend_board.py tests/test_dst_shadow_filters.py tests/test_ict_ai_cohorts.py -q`
  Expected: PASS; registrar evidência e limites.
