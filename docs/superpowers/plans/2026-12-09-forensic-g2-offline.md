# Forensic G2 Offline Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use `executing-plans` to implement task-by-task, directly and sequentially, without subagents. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Implementar o coletor read-only e os patches offline fail-closed aprovados, sem abrir sessão MT5 nem iniciar a regra monetária verificada.

**Architecture:** Núcleo puro com adapter MT5 injetável e CLI que só importa `MetaTrader5` sob `--collect`. Motor e swap recusam moeda não verificada; buffer vira margem versionada zero. A coleta real e a Trilha C ficam para handoff posterior.

**Tech Stack:** Python 3.14, pytest, dataclasses/JSON, PowerShell no Windows; sem dependências novas.

**Spec:** `docs/superpowers/specs/2026-12-09-forensic-g2-offline-decision.md`, aprovada pelo usuário.

## Global Constraints

- Nenhuma sessão MT5, ordem, histórico, `symbol_select`, migração ou escrita fora de `docs/forensics/` nesta Trilha A.
- Dry-run não importa `MetaTrader5`; testes usam apenas adapter falso.
- USD é a moeda da conta nos brokers usados; isso não generaliza a semântica do tick_value por ativo/broker.
- Sem conversão aproximada, tabela fixa, zero falso, slippage/comissão inventados ou IDs declarados resolvidos sem evidência.
- Commits locais somente após confirmação; sem merge/push. G3–G8 e `history_deals_get` ficam fora do escopo.

## Review Focus

1. Símbolo ausente/invisível e preço clampado produzem `not_measured`, nunca ratio inventado; `trade_expert=True` é registrado como permissão e não bloqueia a coleta read-only.
2. `currency_digits=0` produz piso 1; `currency_digits=2` produz 0,01; P2 e sonda de 10 ticks guiam aceite.
3. Moeda diferente/ausente e tick_size zero bloqueiam P&L sem apagar o contrato de erro S6.
4. Swap com moeda divergente devolve `amount=None, exact=False`; mesma moeda preserva cálculo.
5. Margem zero mantém `protected_target_profit` e `projected_total` próximos do alvo sem apagar o conceito de margem futura.

## Task 1: Núcleo puro de economia MT5

**Files:** Create `services/mt5_economics.py`, `tests/test_mt5_economics_collector.py`.

**Interfaces:** `tolerance_floor(currency_digits:int)->float`, `collect_economics(adapter, account_login:int, candidates:Sequence[str], collected_utc:str, script_sha256:str)->dict`, `validate_report(report:dict)->None`. Sondas ±1/±10/grande, clamp por limites e status `verified/mismatch/not_measured/error`.

- [ ] **1. RED:** `test_currency_digits_tolerance`, `test_verified_and_asymmetric_probes`, `test_mismatch_and_native_zero`, `test_invisible_symbol_has_distinct_reason`, `test_price_limit_clamp`, `test_required_account_symbol_fields`, `test_login_is_hashed`.
- [ ] **2. Executar RED:** `py -3.14 -m pytest -q tests/test_mt5_economics_collector.py`; esperado módulo/campos ausentes.
- [ ] **3. Implementar:** núcleo sem import MetaTrader5, com adapter allowlist, referências ask/bid, volume por step, P1/P2/intermediária, clamp e schema `mt5-economics/1`.
- [ ] **4. GREEN:** repetir testes; confirmar `currency_digits=0` e `2`, valores direcionais e razões esperadas à mão.
- [ ] **5. Commit somente após autorização:** `feat(forensics): add pure MT5 economics collector core`.

## Task 2: CLI dry-run e segurança de execução

**Files:** Create `scripts/collect_mt5_economics.py`; Expand `tests/test_mt5_economics_collector.py`.

**Interfaces:** `main(argv=None, adapter_factory=None)->int`; sem `--collect` retorna 0 e não chama factory. `--collect` exige login igual e `--out` dentro de `docs/forensics/`; `trade_expert` é registrado como permissão, não como prova do botão Algo Trading.

- [ ] **1. RED:** `test_dry_run_never_imports_mt5`, `test_forbidden_calls_explode`, `test_account_mismatch_returns_2_without_file`, `test_trade_expert_permission_is_recorded_not_misread_as_toolbar_state`, `test_collect_writes_schema_and_hashes_script`, `test_outside_output_rejected`.
- [ ] **2. Executar RED:** `py -3.14 -m pytest -q tests/test_mt5_economics_collector.py`; esperado import indevido, chamada proibida ou arquivo inexistente.
- [ ] **3. Implementar:** import lazy apenas no ramo collect, `initialize/terminal_info/account_info`, hash de login/script, slug do servidor e códigos 0/1/2/4. Não chamar `shutdown`.
- [ ] **4. GREEN:** repetir toda a suíte do coletor e executar `py -3.14 scripts/collect_mt5_economics.py`; esperado matriz impressa, exit 0, sem sessão/arquivo.
- [ ] **5. Commit somente após autorização:** `feat(forensics): add opt-in MT5 economics collection CLI`.

## Task 3: BT-04 sem invenção cambial

**Files:** Modify `services/backtest/engine.py`; Create `tests/backtest/test_currency_guard.py`.

**Interfaces:** manter `create_empty_result(..., error=...)`; mesma moeda usa tick metadata sem conversão. Divergência/missing currency/tick_size zero retorna erro estruturado.

- [ ] **1. RED:** `test_foreign_profit_currency_is_rejected_without_fx_lookup`, `test_missing_account_currency_is_rejected`, `test_zero_tick_size_is_rejected`, `test_same_usd_currency_does_not_convert`, `test_same_jpy_currency_does_not_convert`.
- [ ] **2. Executar RED:** `py -3.14 -m pytest -q tests/backtest/test_currency_guard.py`; esperado conversão atual/tabela ou fallback de contract_size.
- [ ] **3. Implementar:** remover bloco FX e ler `account_info().currency`; bloquear divergência/ausência e exigir tick_size positivo antes do loop.
- [ ] **4. GREEN:** repetir guarda e todos `tests/backtest`; confirmar que nenhum `USDJPY` sintético/fallback é consultado.
- [ ] **5. Commit somente após autorização:** `fix(backtest): reject unverified profit currency`.

## Task 4: D9 swap sem moeda presumida

**Files:** Modify `services/market_close_service.py:_point_value`; Create `tests/test_market_close_currency_guard.py`.

**Interfaces:** `_point_value(info)->Optional[float]` retorna `None` para moeda ausente/divergente; `swap_one_night` retorna `exact=False` quando impossível calcular.

- [ ] **1. RED:** `test_swap_point_value_rejects_currency_mismatch`, `test_swap_point_value_rejects_missing_account_currency`, `test_swap_point_value_same_currency_is_preserved`.
- [ ] **2. Executar RED:** `py -3.14 -m pytest -q tests/test_market_close_currency_guard.py`; esperado valor numérico indevido no cross.
- [ ] **3. Implementar:** validar `account_currency` e `currency_profit` antes da fórmula, sem alterar outros modos de swap.
- [ ] **4. GREEN:** repetir guarda e testes existentes de market close; confirmar `amount=None, exact=False`.
- [ ] **5. Commit somente após autorização:** `fix(swap): reject unverified tick-value currency`.

## Task 5: DOC-05 margem versionada zero

**Files:** Modify `services/tp_calculator.py`, `tests/test_server_side_tp.py`, `tests/test_tp_calculator_multi_asset.py`.

**Interfaces:** `execution_margin_rate=0.0`; `protected_target_profit = target*(1+execution_margin_rate)` permanece na API.

- [ ] **1. RED:** atualizar os dois testes fixados para target20/22 e adicionar `test_zero_execution_margin_projects_requested_target`, comprovando `protected_target_profit==target` e `projected_total≈target` antes de alterar o cálculo.
- [ ] **2. Executar RED:** `py -3.14 -m pytest -q tests/test_server_side_tp.py tests/test_tp_calculator_multi_asset.py`; esperado buffer antigo 20,127272…/22,14.
- [ ] **3. Implementar:** substituir constante e comentário histórico por margem versionada zero; não remover `protected_target_profit` nem criar custo estimado.
- [ ] **4. GREEN:** repetir cálculo/instalação e suites TP; confirmar projeção total compatível com alvo e arredondamento.
- [ ] **5. Commit somente após autorização:** `fix(tp): replace legacy target buffer with zero execution margin`.

## Task 6: Verificação e handoff da coleta real

**Files:** Modify `docs/forensics/2026-12-06-remediation-verification.md`; Add the approved spec and this plan.

- [ ] **1. Executar:** suítes do coletor, backtest, market close e TP; depois `py -3.14 -m pytest -q` completo. Esperado zero falhas.
- [ ] **2. Verificar:** `git diff --check 7c518b8..HEAD` retorna 0; script forense original preservado; nenhuma chamada MT5 real ocorreu.
- [ ] **3. Registrar:** seção “G2 — Trilha A concluída; Trilha B pendente”, evidências offline, commits e limites. Não declarar BT-04/DOC-05/DST-04 totalmente verificados nem os 44 itens resolvidos.
- [ ] **4. Commit somente após autorização:** `docs(forensics): record G2 offline implementation and collection handoff`.
- [ ] **5. Handoff:** informar comando e checklist para login/servidor, terminal logado, algo trading desligado e Market Watch preparado. Não executar a coleta sem essa confirmação operacional concreta.

## Final Review

Revisar todo o diff G2 sem subagentes: allowlist, dry-run, fail-closed, compatibilidade TP e testes RED→GREEN. Critical/Important exigem um único passe de correção e suíte completa; Minor fica registrado. A Trilha C começa somente após duas coletas aceitas e revisão humana.
