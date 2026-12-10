# Forensic Safety Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use `executing-plans` to implement task-by-task, directly and sequentially, without subagents. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Entregar a Fase 0 do laudo: tolerância a dados desconhecidos e preservação das saídas/alertas sem alterar contratos econômicos pendentes.

**Architecture:** Guardas locais e isolamento das etapas já existentes; regra de validação DST compartilhada entre replay e ledger; regressões do motor clássico com serviços MT5 substituídos. Não fazer refatoração geral dos serviços grandes.

**Tech Stack:** Python 3.14, pytest, monkeypatch/unittest.mock, pandas, SQLite temporário.

**Spec:** `docs/forensics/2026-12-06-laudo-motores-alertas-backtest.md`, §4 e §6; coordenador `docs/superpowers/plans/2026-12-06-forensic-remediation.md`.

## Global Constraints

- Aplicam-se todas as restrições do coordenador. Executar apenas após sua aprovação.
- Sem conta MT5, rede, notificação real, escrita em `data/` ou habilitação de `ENABLE_SIGNALS` fora de monkeypatch.
- Preservar baseline de primeiro boot, latch desconhecido e transação de cursor/ledger DST.
- BT-01 fica para B2 após G1, não entra silenciosamente em S5.

## Review Focus

1. `profit=None` em dicionário truthy versus timeout completo: S1/S2 testam separadamente.
2. Leitura inválida não rearma alertas financeiros já disparados: S1.
3. Stop igual à entrada, não finito e direção inversa não abrem trade/intenção: S3.
4. Thread criada não é prova de target executado: S4 usa executor síncrono de teste e scanner real.
5. `symbol_info=None` e falha SMC não deixam serviço temporário instalado: S5/S6 verificam restauração.

## Mapa de arquivos

- `services/alert_service.py`: validação de entradas no método financeiro existente.
- `services/notification_service.py`: isolamento local de etapas e correção da chamada do scanner.
- `services/dema_supertrend_indicators.py`, `services/dema_supertrend_tracker.py`: invariante de stop antes da abertura, sem alterar `exit_for`.
- `services/backtest/engine.py`, `models.py`, `metrics.py`: saída resiliente e resultado de erro compatível.
- Novos `tests/test_financial_alert_unknowns.py`, `tests/test_notification_cycle_isolation.py`, `tests/test_realtime_scanner_contract.py`.
- Novo diretório `tests/backtest/` com `conftest.py`, `test_engine_safety.py` e, no subplano B, testes específicos. Fixtures restritas a esse diretório; não mudar os autouse globais de `tests/conftest.py`.
- Expandir `tests/test_dema_supertrend.py` e `tests/test_dema_supertrend_tracker.py` sem substituir testes existentes.

## Task S1: Leitura financeira desconhecida não é zero (ACC-01)

**Files:** Modify `services/alert_service.py:1185-1220`; Create `tests/test_financial_alert_unknowns.py`.

**Interfaces:** preservar nome/chamadores; anotar `check_financial_alerts(self, current_profit: Optional[float], account_equity: Optional[float]) -> None`. Não mudar globalmente `_as_float`, que tem outros consumidores.

- [ ] **1. RED:** criar serviço com `object.__new__`, storage fake que retorna alertas `profit`, `loss`, `profit_pct`, `loss_pct` e `_trigger_financial_alert` recorder. Parametrizar `None`, NaN, ±inf em `test_unknown_profit_does_not_trigger_or_rearm`: latch inicial `{'p'}` deve permanecer `{'p'}` e recorder vazio. `test_unknown_equity_skips_only_percentage_rules` usa profit=10, equity=None e comprova que alerta absoluto limiar=5 dispara, percentual não. Testar equity=0 e -1 como inválidos para percentuais, sem convertê-los em patrimônio positivo.
- [ ] **2. Executar:** `py -3.14 -m pytest -q tests/test_financial_alert_unknowns.py`. Esperado RED por `TypeError`, latch alterado ou disparo percentual indevido, não falha de import.
- [ ] **3. Implementar:** normalizar números finitos localmente; com profit desconhecido retornar sem tocar latches; para percentuais exigir equity finita >0. Desconhecido pula a regra antes de seu ramo de rearme. Valores conhecidos abaixo do limiar continuam rearmando como hoje.
- [ ] **4. GREEN:** executar o comando anterior e `py -3.14 -m pytest -q tests/test_position_alert_rules.py tests/test_notification_deals_contract.py`. Todos devem passar; incluir `test_known_profit_below_threshold_rearms` para provar que o latch não ficou permanente.
- [ ] **5. Revisar e commit isolado:** mensagem sugerida `fix(alerts): preserve unknown financial readings`; stage apenas hunks da tarefa conforme coordenador.

## Task S2: Isolar etapas do ciclo sem esconder falhas (ACC-01)

**Files:** Modify `services/notification_service.py:_execute_cycle`; Create `tests/test_notification_cycle_isolation.py`; preserve `tests/test_notification_deals_contract.py` e `tests/test_phantom_flat_alert.py`.

**Interfaces:** `_execute_cycle(self) -> None` permanece pública como hoje; helper privado proposto `_run_cycle_step(self, name: str, action: Callable[[], Any]) -> None` registra exceção e continua somente entre etapas independentes. Não capturar `BaseException` nem anunciar sucesso após falha.

- [ ] **1. RED:** `test_partial_account_keeps_equity_unknown` recebe `{'profit': None, 'equity': None}` e verifica argumentos crus enviados a `check_financial_alerts`; `test_financial_failure_does_not_skip_price_deals_or_calendar` injeta `TypeError` somente nessa chamada, exige execução de `_check_price_alerts_safe`, `_check_tp_execution`, `_run_signal_scan_safe`, `_check_economic_calendar` e log com `exc_info`. Parametrizar falha de uma etapa independente para confirmar execução das seguintes. `test_account_timeout_keeps_silent_baseline` exige ausência de cross/flat e continuidade de checks independentes quando `get_account_info()` retorna None.
- [ ] **2. Executar:** `py -3.14 -m pytest -q tests/test_notification_cycle_isolation.py`. RED esperado: equity vira 0 ou etapas seguintes não executam.
- [ ] **3. Implementar:** retirar `float(... or 0.0)` na passagem de equity e usar helper para fronteiras independentes. As dependências conta→snapshot→journal permanecem explícitas; erro de obtenção de conta/positions impede apenas consumidores daquele snapshot, não checks de preço/deals. Preservar `positions_valid` e nunca converter falha em conta flat.
- [ ] **4. GREEN:** `py -3.14 -m pytest -q tests/test_notification_cycle_isolation.py tests/test_notification_deals_contract.py tests/test_phantom_flat_alert.py tests/test_notification_monitor_lifecycle.py tests/test_notification_day_profit.py`.
- [ ] **5. Revisar e commit isolado:** `fix(notifications): isolate independent cycle stages`.

## Task S3: Stop DST válido antes da abertura (DST-01)

**Files:** Modify `services/dema_supertrend_indicators.py:run_backtest`, `services/dema_supertrend_tracker.py:_process_signal`; Test `tests/test_dema_supertrend.py`, `tests/test_dema_supertrend_tracker.py`.

**Interfaces:** adicionar `valid_initial_stop(direction: str, entry: float, stop: Optional[float]) -> bool` em indicators e reutilizar no tracker. `long` exige stop<entry; `short` exige stop>entry; ambos finitos, entrada/stop positivos. Preservar `exit_for` e assinaturas de replay/ledger.

- [ ] **1. RED:** `test_initial_stop_must_be_on_risk_side` parametriza `(long,100,99,True)`, `(long,100,101,False)`, `(short,100,101,True)`, `(short,100,99,False)`, igualdade, None e NaN. `test_wrong_side_stop_never_opens_ledger_or_intent` fornece sinal pronto/armado inválido e exige nenhum `opened`, trade ou intent, mas cursor da barra persistido. No replay, fixtures seeds 25/29 e gerador completos vêm do script forense, copiados para helper de teste sem importá-lo em produção; exigir lado correto em todas as aberturas e nenhum `stop_loss` positivo com stop inicial fixo.
- [ ] **2. Executar:** `py -3.14 -m pytest -q tests/test_dema_supertrend.py tests/test_dema_supertrend_tracker.py`. RED pela guarda ausente ou trade inválido.
- [ ] **3. Implementar:** validar candidato antes de atribuir `open_trade`/incrementar `_seq`/criar intent. Não usar `point.up or close` como substituto de stop ausente. Se a barra fecha trade anterior e candidata abertura inválida, manter fechamento e sua intenção; não perder o evento válido.
- [ ] **4. GREEN:** comando anterior mais `py -3.14 -m pytest -q tests/test_dst_alert_audit.py`. Adicionar `test_valid_close_survives_rejected_reentry` e `test_rejected_entry_write_failure_rolls_back_cursor` para preservar a transação atual. Seeds são regressões qualitativas, não expectativa de manter contagens defeituosas do laudo.
- [ ] **5. Revisar e commit isolado:** `fix(dst): reject invalid initial stops in replay and ledger`.

## Task S4: Executar o target real do scanner (SIG-03)

**Files:** Modify `services/notification_service.py:_run_signal_scan_safe`; Create `tests/test_realtime_scanner_contract.py`; Read `services/realtime_scanner.py:82-93`.

**Interfaces:** manter `RealtimeScanner.run_watchlist_tasks(self) -> None`; scanner continua dono do carregamento da watchlist. Remover o argumento posicional da thread, em vez de mudar a interface para aceitar um parâmetro ignorado.

- [ ] **1. RED:** `test_notification_thread_executes_scanner_watchlist_tasks` usa scanner real com três etapas substituídas por recorders e MT5 fake connected; `Thread` fake chama `target(*args, **kwargs)` em `start()`. Com `ENABLE_SIGNALS=True`, watchlist `['X']` e throttle vencido, exigir três etapas com `['X']`, nenhuma exceção, nenhum fallback legado. Também testar flag false, watchlist vazia e MT5 desconectado sem scan.
- [ ] **2. Executar:** `py -3.14 -m pytest -q tests/test_realtime_scanner_contract.py`. RED esperado: TypeError de assinatura ao executar o target, não simplesmente assert sobre argumentos.
- [ ] **3. Implementar:** remover `args=(watchlist,)` da thread. Preservar throttle, daemon e default false; não implementar simultaneamente dedupe, lock ou nova política de scan. A watchlist do scanner é a leitura autoritativa, podendo ter mudado desde o precheck.
- [ ] **4. GREEN:** mesmo comando. Acrescentar `test_watchlist_changed_after_precheck_is_loaded_by_scanner` para documentar a escolha. Planejar SIG-01/02 via G6 antes de rollout maior.
- [ ] **5. Revisar e commit isolado:** `fix(scanner): call watchlist task with its actual signature`.

## Task S5: Saída não depende do sucesso do SMC (BT-03/10)

**Files:** Modify `services/backtest/engine.py:run`; Create `tests/backtest/conftest.py`, `tests/backtest/test_engine_safety.py`.

**Interfaces:** preservar `BacktestEngine.run(...) -> BacktestResult` e `_check_exit_conditions(trade, high, low, close)` nesta tarefa. Fixture `engine_env` fornece engine, DataFrame e recorders; adapta o setup completo de R14, sem importar/executar o script histórico.

- [ ] **1. Preparar fixture:** 52 barras M15 a partir de `2026-01-01`, OHLC 100/101/99/100; fake entra BUY100/SL95/TP110 na posição50; barra51 low94. Mockar normalização de símbolo, todas as leituras MT5, `_get_historical_data`, validadores, cache persistente e notificações de zero trades. `monkeypatch` restaura tudo, inclusive flags; fixture não chama `clear_context_cache` com disco habilitado. Variantes MTF e não-MTF fornecem mesmos sinais.
- [ ] **2. RED:** `test_non_mtf_smc_failure_still_closes_at_stop` retorna SMC válido na50 e None na51; resultado exige `[('SL',95.0)]`. `test_missing_smc_state_has_basic_exit_fallback` cobre `StandardSMCStrategy` sem estado acessível. `test_mtf_stop_exit_remains_independent_of_smc` caracteriza o ramo já correto, que deve começar verde.
- [ ] **3. Executar:** `py -3.14 -m pytest -q tests/backtest/test_engine_safety.py`. RED esperado no não-MTF: END ou falta de saída, enquanto MTF continua SL.
- [ ] **4. Implementar:** não executar `continue` antes da gestão da posição. Com SMC indisponível, aplicar proteção básica SL/TP, pular entrada e saída discricionária dependentes de estado novo; não usar estado velho como sinal novo. Com SMC válido, preservar a lógica customizada atual. Restaurar `self.smart_money_service` em `finally` ao redor de toda substituição, inclusive exceções/retornos antecipados. Não mudar desempate, período ou P&L cambial aqui.
- [ ] **5. GREEN:** mesmo comando, incluindo `test_failed_analysis_does_not_open_new_trade`, `test_mtf_does_not_call_smc` e `test_original_service_restored_after_exception`. Rever resultado de todas as famílias de estratégia, não só helper isolado.
- [ ] **6. Revisar e commit isolado:** `fix(backtest): protect open trades when SMC analysis fails`.

## Task S6: Resultado de erro compatível com dataclass (BT-11/10)

**Files:** Modify `services/backtest/models.py`, `services/backtest/metrics.py:create_empty_result`, `services/backtest/engine.py:ramo symbol_info inválido`; Test `tests/backtest/test_engine_safety.py`.

**Interfaces:** acrescentar **ao fim** de `BacktestResult` o campo aditivo `error: Optional[str] = None`. Estender `create_empty_result(symbol: str, timeframe: int, start_date: datetime, end_date: datetime, *, error: Optional[str] = None) -> BacktestResult`. Demais campos/calls existentes permanecem válidos.

- [ ] **1. RED:** `test_missing_symbol_info_returns_structured_error` executa `run` com fixture e `symbol_info=None`: exige `BacktestResult`, `total_trades==0`, `total_profit==0`, `error` não vazio, período solicitado preservado e serviço original restaurado. Parametrizar `trade_tick_value=0` e comparar com histórico vazio legítimo (`error is None`). Testar serialização `dataclasses.asdict` via JSON estrito.
- [ ] **2. Executar:** `py -3.14 -m pytest -q tests/backtest/test_engine_safety.py`. RED esperado: constructor keyword inválido.
- [ ] **3. Implementar:** usar `create_empty_result(..., error=error_msg)` em vez de montar campos inexistentes; não adicionar `initial_balance`, `avg_trade_duration`, `signals_generated` e outros apenas para acomodar o trecho quebrado. Propagar erro como dado, não lucro plausível. Garantir `finally` de S5 também nesse retorno.
- [ ] **4. GREEN:** comando anterior e suíte-base do coordenador. S5/S6 precisam executar `run`, não somente instanciar dataclass.
- [ ] **5. Revisar e commit isolado:** `fix(backtest): return valid results for missing symbol metadata`.

## Saída da Fase 0

- [ ] Executar todos os testes novos acima e os existentes explicitados; registrar resultados reais na verificação de remediação.
- [ ] Revisar diff, confirmar ausência de alteração cambial, UNIQUE global, primeira barra ICT ou flags ativadas.
- [ ] Entregar S1–S6 concluídos e BT-01/G1 ainda pendentes, sem declarar os 44 itens resolvidos.
