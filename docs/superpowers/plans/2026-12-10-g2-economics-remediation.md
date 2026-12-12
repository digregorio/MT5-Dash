# G2 Economics Remediation Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Eliminar P&L não verificado e inconsistente no backtest modular, com policy fail-closed, direcionais completos, erros tipados e matriz sem runs contaminados.

**Architecture:** A policy aprovada resolve servidor/moeda/símbolo antes do loop. O engine propaga direcionais e economia por todos os cálculos; `BacktestResult` é o único retorno clássico, enquanto a matriz exclui falhas/bloqueados.

**Tech Stack:** Python 3.14, dataclasses, pytest, MetaTrader5 somente por mocks nos testes.

**Spec:** `docs/superpowers/specs/2026-12-10-g2-economics-remediation-design.md`

## Global Constraints

- Usar somente `shared-contracts/mt5_economics.v1.json` e seu escopo aprovado; sem nova coleta ou alteração da policy.
- Proibido FX atual, pares sintéticos, tabela de fallback, default USD ou conversão dupla.
- Todo símbolo exige `verified_metadata`; símbolo/moeda/servidor inválido retorna `blocked`.
- Direcionais são obrigatórios em fechamento, MTM, adverse e END.
- Não alterar buffer, TP vivo, JSONs brutos ou adapters DST/KST.
- TDD obrigatório e nenhum commit sem confirmação específica do usuário.

## Review Focus

- Mesma moeda sem policy não pode produzir P&L: Task 2.
- `open_sig`/metadata com tick size zero ou moeda ausente não pode virar número plausível: Tasks 2 e 4.
- Direcionais BUY×SELL e profit×loss precisam chegar a todos os caminhos: Task 3.
- Runs R sem economia permanecem elegíveis; runs monetários sem base são `legacy_unverified`: Task 5.
- `BacktestResult` e dict não podem alternar conforme a falha: Task 4.

---

### Task 1: Contrato de resultado e relatório econômico

**Files:**
- Modify: `services/backtest/models.py`
- Modify: `services/backtest/metrics.py`
- Modify: `services/backtest/reporting.py`
- Create: `tests/backtest/test_backtest_economics_policy.py`

**Interfaces:**
- `create_empty_result(..., error=None, error_code=None, economics=None) -> BacktestResult`
- Novos campos aditivos: `status`, `error`, `error_code`, `economics_*`, `costs`, `spread_points`, `account_currency`, `symbol_info_snapshot`.

- [ ] **Step 1: Escrever testes RED de contrato**
  Criar `test_empty_result_declares_blocked_economics_and_error` e `test_report_uses_nd_for_blocked_and_exposes_costs_snapshot`. Exigir campos ausentes no modelo atual.

- [ ] **Step 2: Executar RED**
  Run: `py -3.14 -m pytest tests/backtest/test_backtest_economics_policy.py -q`
  Expected: FAIL por argumentos/campos inexistentes.

- [ ] **Step 3: Implementar campos aditivos e propagação**
  Adicionar defaults compatíveis, aceitar economia em `calculate_metrics`/`create_empty_result` e publicar `N/D` para valores ausentes. Não alterar cálculos ainda.

- [ ] **Step 4: Executar GREEN**
  Run: mesmo comando e `py -3.14 -m pytest tests/backtest/test_metrics_contract.py -q`
  Expected: PASS sem quebrar contratos de Sharpe.

### Task 2: Gate de policy e captura de metadados no engine

**Files:**
- Modify: `services/backtest/engine.py:71-76,323-408`
- Modify: `tests/backtest/test_backtest_economics_policy.py`

**Interfaces:**
- `BacktestEngine(..., economics_policy=None)`
- `EconomicsPolicy.resolve(symbol, server, account_currency)`.

- [ ] **Step 1: Escrever testes RED do gate**
  Criar `test_verified_foreign_metadata_runs_without_fx`, `test_unverified_symbol_is_blocked_even_same_currency`, `test_wrong_server_or_currency_is_blocked`, `test_zero_tick_size_is_rejected` e `test_directional_symbol_requires_both_tick_values`. Mockar `account_info`, `symbol_info` e policy; proibir `symbol_info` de pares FX.

- [ ] **Step 2: Executar RED**
  Run: `py -3.14 -m pytest tests/backtest/test_backtest_economics_policy.py -q`
  Expected: falhas por ausência de policy/FX atual/falta de direcionais.

- [ ] **Step 3: Implementar gate fail-closed**
  Injetar policy, ler conta/servidor/moeda reais, capturar tick metadata e snapshot, resolver policy e remover todo FX/fallback. Retornar `create_empty_result` com códigos definidos no spec.

- [ ] **Step 4: Executar GREEN**
  Run: `py -3.14 -m pytest tests/backtest/test_backtest_economics_policy.py tests/test_economics_policy.py -q`
  Expected: PASS.

### Task 3: Direcionais em fechamento, MTM, adverse e END

**Files:**
- Modify: `services/backtest/engine.py:418-584,799-823,945-980,1015-1031`
- Modify: `tests/backtest/test_backtest_economics_policy.py`
- Modify: `tests/backtest/test_engine_close_trade.py`
- Modify: `tests/backtest/test_engine_equity_curve.py`

**Interfaces:**
- `calculate_trade_profit(..., tick_value_profit=None, tick_value_loss=None)` já existente e agora obrigatório em todos os chamadores do engine.

- [ ] **Step 1: Escrever testes RED de propagação**
  Criar `test_directional_values_reach_close_mtm_adverse_and_end`, com valores assimétricos que produzem resultados diferentes quando ignorados. Adaptar fixtures existentes para policy/conta válidas, sem enfraquecer asserts originais.

- [ ] **Step 2: Executar RED**
  Run: `py -3.14 -m pytest tests/backtest/test_backtest_economics_policy.py tests/backtest/test_engine_close_trade.py tests/backtest/test_engine_equity_curve.py -q`
  Expected: direcionais ignorados em pelo menos um caminho.

- [ ] **Step 3: Propagar valores por todos os chamadores**
  Passar os mesmos valores verificados para `_close_trade`, `_record_bar_close`, `_update_intrabar_adverse`, `_mark_to_market` e END, sem duplicação de lógica cambial.

- [ ] **Step 4: Executar GREEN**
  Run: mesmo comando.
  Expected: PASS e sem regressões de equity/Sharpe.

### Task 4: Unificação de erro e tipo de retorno

**Files:**
- Modify: `services/backtest/engine.py:391-408`
- Modify: `services/backtest/facade.py`
- Modify: `tests/backtest/test_backtest_economics_policy.py`

**Interfaces:**
- Toda falha do engine retorna `BacktestResult(status="failed", error_code=..., error=...)`.
- `BacktestService.run_backtest()` continua retornando `BacktestResult`.

- [ ] **Step 1: Escrever teste RED de tipo**
  Criar `test_symbol_info_unavailable_returns_typed_failed_result`, cobrindo `symbol_info=None`, `trade_tick_value=0` e `tick_size=0`.

- [ ] **Step 2: Executar RED**
  Run: `py -3.14 -m pytest tests/backtest/test_backtest_economics_policy.py -q`
  Expected: envelope dict atual ou tipo/código incorreto.

- [ ] **Step 3: Unificar falha**
  Substituir `failed_run` no engine por `create_empty_result` e verificar fachada/relatório sem mudança de API dos adapters canônicos.

- [ ] **Step 4: Executar GREEN**
  Run: `py -3.14 -m pytest tests/backtest tests/test_backtest_contract.py -q`
  Expected: PASS.

### Task 5: Matriz sem runs falhos ou não verificados

**Files:**
- Modify: `services/backtest_matrix.py`
- Modify: `tests/test_backtest_matrix.py`

**Interfaces:**
- Runs R sem economia continuam elegíveis.
- Runs monetários sem `economics_basis` tornam-se `legacy_unverified` e são excluídos com contadores/motivos.

- [ ] **Step 1: Escrever testes RED da matriz**
  Criar `test_matrix_excludes_failed_blocked_and_legacy_money_but_keeps_r_runs` e `test_matrix_best_is_never_contaminated`.

- [ ] **Step 2: Executar RED**
  Run: `py -3.14 -m pytest tests/test_backtest_matrix.py -q`
  Expected: runs contaminados agregados/marcados como best.

- [ ] **Step 3: Implementar filtro e contadores**
  Excluir `failed/error/blocked/legacy_unverified`; classificar ausência de base somente quando `unit != "R"`; publicar exclusões sem alterar agregação dos elegíveis.

- [ ] **Step 4: Executar GREEN**
  Run: `py -3.14 -m pytest tests/test_backtest_matrix.py -q`
  Expected: PASS.

### Task 6: Inventário histórico e gate G2

**Files:**
- Create: `scripts/audit_backtest_economics_history.py`
- Create: `docs/forensics/2026-12-10-g2-economics-remediation.md`
- Test: inventário de bancos disponíveis na worktree, se existirem.

**Interfaces:**
- Script read-only classifica runs não-USD desde 2025-12-25 como `legacy_unverified` quando não houver base aprovada e nunca edita banco/histórico.

- [ ] **Step 1: Escrever teste RED do classificador**
  Criar teste com runs antigos `money`, `R`, `blocked` e `verified_metadata`, verificando filtros e contagens sem depender de produção.

- [ ] **Step 2: Executar RED**
  Run: `py -3.14 -m pytest tests/backtest/test_backtest_economics_policy.py -q`
  Expected: classificador ausente.

- [ ] **Step 3: Implementar inventário read-only**
  Suportar JSON/SQLite disponível, imprimir resumo e opcionalmente escrever relatório apenas em `docs/forensics/` quando solicitado. Não alegar universo zero se o banco estiver ausente.

- [ ] **Step 4: Executar gate G2**
  Run: `py -3.14 -m pytest tests/backtest tests/test_backtest_matrix.py tests/test_economics_policy.py -q`
  Expected: PASS; registrar inventário/limites e comandos no relatório G2.
