# Forensic G2 Track C Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use `executing-plans` to implement task-by-task, directly and sequentially, without subagents. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Implementar a regra monetária verificada e direcional no backtest, TP vivo e swap, usando somente a evidência revisada.

**Architecture:** Uma policy pura resolve um contrato versionado por servidor/moeda/símbolo. Backtest e metadados vivos exigem classificação; projeção nativa e sensibilidade observada continuam caminhos independentes e declarados.

**Tech Stack:** Python 3.14, pytest, dataclasses/JSON, MetaTrader5 apenas pelos adapters existentes; sem dependências novas.

**Spec:** `docs/superpowers/specs/2026-12-09-forensic-g2-track-c-design.md`, aprovada para execução até o final.

## Global Constraints

- Execução nativa, sem subagentes, merge ou push; preservar todas as alterações preexistentes.
- Nenhuma sessão/coleta MT5 nova, ordem, `history_deals_get`, `symbol_select` adicional ou escrita em `data/`.
- Sem login no contrato, tabela de preços/tick values, FX atual, conversão dupla ou fallback silencioso.
- Não alterar o coletor/JSONs brutos, DEMA Supertrend, G3–G8 ou custos não medidos.
- TDD: cada comportamento novo começa por teste que falha; suíte completa antes da entrega.

## Review Focus

1. Servidor, moeda ou símbolo divergente não pode herdar uma entrada verificada: Task 1, `test_policy_rejects_wrong_server_currency_and_symbol`.
2. USDJPY sem profit/loss válido não pode recair no valor único: Task 2, `test_directional_symbol_requires_both_tick_values`.
3. Cross desconhecido não pode produzir P&L plausível: Tasks 2–4, testes `unverified`/`blocked`.
4. Projeção nativa ou P&L observado deve continuar utilizável sem metadado verificado: Task 3, `test_native_and_observed_sources_remain_available`.
5. Resultado bruto não pode parecer líquido nem misturar bases sem declaração: Tasks 2–3, testes de relatório e `mixed`.

## Task 1: Policy e contrato de evidência

**Files:** Create `services/economics_policy.py`, `shared-contracts/mt5_economics.v1.json`, `tests/test_economics_policy.py`; modify `.gitignore` com exceção específica para o contrato.

**Interfaces:** `ECONOMICS_VERSION='1'`; `EconomicsPolicy(payload).resolve(symbol, server, account_currency)->dict`; `default_economics_policy()->EconomicsPolicy`. O resultado contém `economics_version`, `economics_basis`, `directional`, `evidence`, `evidence_scope` e `economics_reason`.

- [x] **1. RED:** escrever `test_policy_resolves_exact_verified_symbol`, `test_policy_rejects_wrong_server_currency_and_symbol`, `test_malformed_policy_is_blocked`, `test_default_contract_has_reviewed_matrix_and_scopes` e `test_contract_has_no_login_or_frozen_prices`.
- [x] **2. Executar RED:** `py -3.14 -m pytest -q tests/test_economics_policy.py`; esperado módulo/contrato ausentes.
- [x] **3. Implementar:** loader puro, resolução exata, blocked default e contrato com os 18 símbolos estáveis mais BTCUSD/ETHUSD; USDJPY direcional e escopos históricos explícitos.
- [x] **4. GREEN:** repetir o arquivo e validar o JSON com `json.load`.

## Task 2: Backtest com metadado verificado e direcional

**Files:** Modify `services/backtest/{models.py,engine.py,profit.py,metrics.py,reporting.py}`; modify `tests/backtest/{conftest.py,test_currency_guard.py,test_metrics_contract.py}`; create `tests/backtest/test_backtest_economics_policy.py`.

**Interfaces:** `BacktestEngine(..., economics_policy=None)`; `calculate_trade_profit(..., tick_value_profit=None, tick_value_loss=None)`; `BacktestResult.economics_version/economics_basis/costs/spread_points`.

- [x] **1. RED:** escrever `test_verified_foreign_metadata_runs_without_fx`, `test_unverified_symbol_is_blocked_even_same_currency`, `test_directional_symbol_requires_both_tick_values`, `test_profit_selects_directional_values` e `test_result_report_declare_economics_and_gross_cost`.
- [x] **2. Executar RED:** `py -3.14 -m pytest -q tests/backtest/test_backtest_economics_policy.py tests/backtest/test_currency_guard.py tests/backtest/test_metrics_contract.py`; esperado argumentos/campos/comportamento ausentes.
- [x] **3. Implementar:** policy injetável, gate fail-closed, valores direcionais e campos aditivos; atualizar somente fixtures que consomem a nova interface.
- [x] **4. GREEN:** repetir os arquivos e `py -3.14 -m pytest -q tests/backtest`.

## Task 3: TP vivo com bases declaradas

**Files:** Modify `services/mt5_service.py`, `services/tp_calculator.py`; modify `tests/test_server_side_tp.py`, `tests/test_tp_calculator_multi_asset.py`, `tests/test_tp_calculator_cash_sensitivity.py`; create `tests/test_tp_economics_policy.py`.

**Interfaces:** `MT5Service(economics_policy=None)`; linhas recebem o dicionário de `EconomicsPolicy.resolve`; cada linha e o agregado TP expõem `economics_version/economics_basis/economics_bases`.

- [x] **1. RED:** escrever `test_metadata_fallback_requires_verified_basis`, `test_verified_foreign_metadata_does_not_require_native_projection`, `test_native_and_observed_sources_remain_available`, `test_blocked_metadata_cannot_infer_entry_price`, `test_mixed_basket_declares_per_symbol_bases` e `test_mt5_service_economics_fields_use_account_server`.
- [x] **2. Executar RED:** `py -3.14 -m pytest -q tests/test_tp_economics_policy.py`; esperado campos/falha fechada ausentes.
- [x] **3. Implementar:** campos nas posições, prioridade nativa→observada→verificada, bloqueio de inferência e sumário mixed; adaptar fixtures ao novo contrato obrigatório.
- [x] **4. GREEN:** repetir o novo arquivo e `py -3.14 -m pytest -q tests/test_server_side_tp.py tests/test_tp_calculator_multi_asset.py tests/test_tp_calculator_cash_sensitivity.py tests/test_tp_economics_policy.py`.

## Task 4: Swap cross com evidência

**Files:** Modify `services/market_close_service.py`, `services/notification_service.py`, `services/operational_runtime.py`; modify `tests/test_market_close_currency_guard.py`.

**Interfaces:** o payload existente recebe os campos de `EconomicsPolicy.resolve`; `_point_value` aceita cross somente com versão/base verificadas.

- [x] **1. RED:** adicionar `test_swap_point_value_allows_verified_cross_metadata` e `test_swap_point_value_rejects_missing_or_blocked_cross_evidence`.
- [x] **2. Executar RED:** `py -3.14 -m pytest -q tests/test_market_close_currency_guard.py`; esperado cross verificado ainda recusado.
- [x] **3. Implementar:** gate por policy e propagação nos dois produtores de payload, sem mudar outros modos de swap.
- [x] **4. GREEN:** `py -3.14 -m pytest -q tests/test_market_close_currency_guard.py tests/test_market_close_service.py`.

## Task 5: Registro e verificação final

**Files:** Modify `docs/forensics/2026-12-06-remediation-verification.md`, spec/plan desta Trilha C e ledger próprio.

- [x] **1. Executar:** todos os testes focados e `py -3.14 -m pytest -q`; esperado zero falhas.
- [x] **2. Verificar:** `git diff --check`; JSON válido; somente arquivos da Trilha C alterados por esta execução; nenhuma chamada MT5 real.
- [x] **3. Registrar:** interfaces, evidência, limitações de ETHUSD/USDJPY, resultados e trabalho ainda fora do escopo.
- [x] **4. Entregar:** reportar arquivos e verificação. Commit somente se o usuário der a confirmação específica exigida pelo ambiente; caso contrário, deixar o diff preservado na worktree.
