# Forensic G1 Simulation Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use `executing-plans` to implement this plan task-by-task, directly and sequentially, without subagents. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Implementar o contrato G1 aprovado para período causal, execução conservadora, equity e estatísticas explícitas no backtest clássico e DEMA Supertrend.

**Architecture:** Preservar `BacktestEngine.run` e as interfaces existentes, usando helpers puros apenas para métricas e preenchimento OHLC. Warmup e contexto são causais, fechamento usa uma rotina comum e dados indisponíveis ficam `None`, nunca estimados. Nenhuma alteração monetária de G2 será feita.

**Tech Stack:** Python 3.14, pytest, pandas, numpy, dataclasses, PowerShell no Windows.

**Spec:** `docs/superpowers/specs/2026-12-08-forensic-simulation-decision.md`, aprovada pelo usuário na opção A em 2026-12-08.

## Global Constraints

- Sem conta MT5, rede, ordens, migração de produção ou dependências novas; G2 não será iniciado nesta entrega.
- Não alterar conversão cambial, `target_on_first_bar`, flags operacionais ou criar endpoints.
- Não inventar trajetória intrabar, dias sem observação, PF infinito ou Sharpe sem amostra.
- Preservar alterações preexistentes fora dos hunks da tarefa e commits locais sem merge/push.
- Cada tarefa exige RED observado, implementação mínima, GREEN focado e suíte completa antes da conclusão final.

## Review Focus

1. Histórico apenas de warmup, índice não sequencial e período vazio não produzem posição herdada — Task 1.
2. Gap e SL+TP não são confundidos com trajetória intrabar conhecida — Task 2.
3. Entrada no close não recebe low retrospectivo, e falha de análise não apaga a marcação da barra — Task 3.
4. Todos breakeven, all-wins e amostra diária insuficiente têm valores/JSON definidos — Task 4.
5. Posição aberta e breakeven não inflam losses nem alteram expectancy — Task 5.

## Task 1: Período inclusivo e warmup causal (B2a / BT-01)

**Files:** Modify `services/backtest/engine.py`; Create `tests/backtest/test_engine_period.py`.

**Interfaces:** manter `run(...) -> BacktestResult`. Entradas começam em `max(50, analysis_start_position)`; warmup alimenta indicadores sem posição, sinais ou equity. Datas invertidas usam `create_empty_result(..., error=...)`.

- [ ] **1. RED:** escrever `test_warmup_only_feeds_indicators`, `test_warmup_position_is_not_carried_into_requested_period`, `test_end_boundary_is_inclusive`, `test_mtf_context_is_cut_at_end`, `test_non_sequential_index_uses_position`, `test_period_without_bars_is_empty` e `test_inverted_dates_return_error`. Fixture com sinais nas posições 55/60/71, período 60–70 e índice `[100,102,...]`.
- [ ] **2. Executar RED:** `py -3.14 -m pytest -q tests/backtest/test_engine_period.py`. Esperado: entrada55, contexto futuro, END posterior ou fallback indevido.
- [ ] **3. Implementar:** copiar/ordenar DF, cortar após end_date, localizar posição por máscara, aquecer SMC apenas no prefixo e iniciar contabilidade no início contratado. Sem barra elegível retornar vazio antes de serviço/conta; progresso cobre apenas barras elegíveis.
- [ ] **4. GREEN:** repetir o comando e `py -3.14 -m pytest -q tests/backtest/test_engine_safety.py tests/backtest/test_engine_isolation.py tests/backtest/test_engine_signals.py`.
- [ ] **5. Commit:** `fix(backtest): separate warmup from requested accounting period`.

## Task 2: Stop-first e gap-stop declarados (B3 / BT-02/BT-13)

**Files:** Modify `services/backtest/engine.py:_check_exit_conditions` e chamadas; Create `tests/backtest/test_execution_policy.py`.

**Interfaces:** `_check_exit_conditions(self, trade: Trade, high: float, low: float, close: float, *, open_price: Optional[float] = None) -> Tuple[Optional[str], Optional[float]]`; `run` sempre fornece open. Campo opcional preserva chamadas legadas.

- [ ] **1. RED:** `test_ambiguous_buy_bar_is_stop_first` exige BUY100/SL98/TP105, OHLC100/106/97/100 ⇒ SL98; espelhar SELL. `test_stop_gap_fills_at_open` exige BUY open95 ⇒ SL95 e SELL open105 ⇒ SL105. Cobrir toque exato, só TP, nenhum toque e open omitido.
- [ ] **2. Executar RED:** `py -3.14 -m pytest -q tests/backtest/test_execution_policy.py`. Esperado: TP105 no caso ambíguo e SL no nível durante gap.
- [ ] **3. Implementar:** gap adverso antes dos extremos, depois SL antes de TP; TP no nível. Aplicar o preenchimento correspondente a SL/TP customizados sem substituir o critério discricionário.
- [ ] **4. GREEN:** repetir testes e safety; `test_run_passes_open_to_fallback_exit` e `test_same_bar_reentry_is_not_stopped_retroactively` devem executar o run inteiro.
- [ ] **5. Commit:** `fix(backtest): declare conservative OHLC and stop-gap fills`.

## Task 3: Equity marcada no fechamento (B4b / BT-06)

**Files:** Modify `services/backtest/engine.py`, `services/backtest/models.py`; Expand `tests/backtest/test_equity.py`.

**Interfaces:** adicionar ao fim de `BacktestResult`: `max_ohlc_adverse_drawdown: Optional[float] = None` e `drawdown_basis: str = 'observed_close'`. Uma amostra por barra processada, com upsert por timestamp; OHLC desconhecido permanece `None`.

- [ ] **1. RED:** `test_open_trade_close_marks_show_unrealized_drawdown`: BUY100, closes100/90/100, balance1000 ⇒ curva1000/990/1000, DD10 com P&L final zero. `test_no_intrabar_exposure_before_entry`: entrada close100 com low80 na mesma barra não gera excursão retrospectiva. `test_failed_analysis_still_marks_open_trade_close` e `test_entry_error_still_marks_bar`.
- [ ] **2. Executar RED:** `py -3.14 -m pytest -q tests/backtest/test_equity.py`. Esperado: curva apenas com saldo realizado ou excursão anterior à entrada.
- [ ] **3. Implementar:** marcar posição aberta no close com `calculate_trade_profit`, sem spread duplicado; calcular DD na curva de fechamentos e preservar END/helper comum. Não preencher `max_ohlc_adverse_drawdown` sem sequência causal.
- [ ] **4. GREEN:** repetir equity, safety e `test_execution_policy.py`; confirmar uma amostra por timestamp e spread cobrado uma única vez.
- [ ] **5. Commit:** `fix(backtest): sample close-marked equity for open positions`.

## Task 4: PF, breakeven e Sharpe diário versionados (B5 / BT-05/BT-06)

**Files:** Modify `services/backtest/models.py`, `metrics.py`, `reporting.py`, `engine.py`; Create `tests/backtest/test_metrics_contract.py`.

**Interfaces:** `profit_factor` e `sharpe_ratio` tornam-se `Optional[float]`; campos aditivos `breakeven_trades=0`, `metrics_version='2'`, `sharpe_basis='observed_daily_close_252'`. Helper `daily_sharpe(equity_curve) -> Optional[float]` usa último ponto por dia, `ddof=1`, sqrt252.

- [ ] **1. RED:** `test_profit_factor_and_breakeven_contract`: +10/0 ⇒ PFNone/winrate50; +10/-5/0 ⇒ PF2/winrate100/3; só zeros ⇒ PF0. `test_daily_sharpe_ignores_intraday_sample_density`: closes100/110/99/108.9 ⇒ retornos .1/-.1/.1 e mesmo resultado após pontos intradiários. Testar curta, constante e base zero ⇒ None.
- [ ] **2. Executar RED:** `py -3.14 -m pytest -q tests/backtest/test_metrics_contract.py`. Esperado: PF10, Sharpe irregular, campos ausentes ou formatação de None.
- [ ] **3. Implementar:** separar profit>0/<0/==0; avg_loss só negativos; PF conforme contrato; Sharpe sem preencher dias. Relatório mostra `N/D (sem perdas)` e `N/D`, mantém `error` e não formata None com `.2f`.
- [ ] **4. GREEN:** repetir métricas e `py -3.14 -m pytest -q tests/backtest`. `test_result_and_report_use_strict_json` usa `allow_nan=False`; `test_all_wins_report_does_not_raise` cobre facade.
- [ ] **5. Commit:** `fix(backtest): version PF breakeven and daily Sharpe semantics`.

## Task 5: Convenção global de breakeven DST (DST-03)

**Files:** Modify `services/dema_supertrend_indicators.py:BtStats`, `run_backtest`; Test `tests/test_dema_supertrend.py`, `tests/test_dema_supertrend_tracker.py`, `tests/test_dema_supertrend_board.py`.

**Interfaces:** adicionar `BtStats.closed_trades: int = 0` e `BtStats.breakevens: int = 0`; `trades = closed_trades + open_trades`, `closed_trades = wins + losses + breakevens`. Win rate/expectancy usam closed.

- [ ] **1. RED:** `test_breakeven_is_separate_from_losses`: +1/-1/0 e um aberto ⇒ wins1/losses1/breakevens1/closed3/open1/winrate1/3. Atualizar a identidade prévia para a convenção aprovada; manter bucket expectancy/ranking de B6.
- [ ] **2. Executar RED:** `py -3.14 -m pytest -q tests/test_dema_supertrend.py tests/test_dema_supertrend_board.py tests/test_dema_supertrend_tracker.py`. Esperado: identidade antiga ou campo ausente.
- [ ] **3. Implementar:** contar breakeven separadamente, excluir open do denominador e preservar PF JSON-safe, totais R e aviso bruto existente. Não alterar o tracker já coerente.
- [ ] **4. GREEN:** repetir o comando e verificar ranking determinístico, open fora da expectancy e `json.dumps(..., allow_nan=False)`.
- [ ] **5. Commit:** `fix(dst): separate breakeven from closed-trade losses`.

## Task 6: Verificação e documentação G1

**Files:** Modify `docs/forensics/2026-12-06-remediation-verification.md`; Add the approved spec and this plan.

- [ ] **1. Executar:** `py -3.14 -m pytest -q` completo; esperado zero falhas. Executar também a suíte-base do coordenador e todos os testes G1.
- [ ] **2. Verificar:** `git diff --check 7c518b8..HEAD` deve retornar 0; SHA-256 do script forense permanece `1C00552F576C38F5C135645C12017E1970E5ADF31F92B80DB52048DDF027FF19`.
- [ ] **3. Registrar:** comandos/resultados reais, IDs concluídos e limites restantes de G2. Não declarar G2 nem os 44 itens resolvidos.
- [ ] **4. Commit:** `docs(forensics): record G1 contract and verification`.

## Final Review

Revisar o diff completo G1 e as interfaces compartilhadas, sem subagentes. Critical/Important exigem um único passe RED→GREEN e suíte completa; Minor fica registrado. G2 começa apenas após essa revisão e o relatório verde.
