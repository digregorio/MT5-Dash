# Forensic Backtest and Statistics Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use `executing-plans` to implement task-by-task, directly and sequentially, without subagents. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Tornar período, isolamento, execução e métricas do backtest verificáveis, preservando as incertezas monetárias por ativo.

**Architecture:** Manter `BacktestEngine.run` como fachada e testar suas famílias de estratégias. Helpers puros pequenos para volume e métricas evitam duplicação; contexto é recalculado por run inicialmente, sem redesenhar o cache compartilhado de outros serviços. Mudanças estatísticas têm contrato versionado e aprovação G1.

**Tech Stack:** Python 3.14, pytest, pandas, numpy, dataclasses; nenhuma dependência nova.

**Spec:** `docs/forensics/2026-12-06-laudo-motores-alertas-backtest.md`; coordenador `2026-12-06-forensic-remediation.md` neste diretório. Consome fixtures de S5/S6 em `tests/backtest/conftest.py`.

## Global Constraints

- Aplicam-se as restrições do coordenador; só executar após aprovação. B2a/B3/B4b/B5 dependem de G1, B6 depende de G1 apenas para mudar a convenção de breakeven.
- Não remover conversão cambial, inventar custo, mudar o timeframe das estratégias ou expor API nova.
- Não prometer reconstrução intrabar: fechamento de barra e excursão conservadora são métricas diferentes.
- Testes usam tick_size=1, tick_value=1, volume=1 e spread=0 quando exigirem P&L numérico exato; não constituem validação de moedas/broker.

## Review Focus

1. Mesmo símbolo/TF com período, parâmetro ou conteúdo diferente não reutiliza contexto — B1.
2. Histórico fora do intervalo e índice descontínuo não produz trade de warmup — B2a.
3. Gap que atravessa SL não é confundido com SL+TP intrabar — B3.
4. Última barra, SMC ausente e erro de entrada ainda registram equity/END — B4.
5. Todos breakeven, all-wins, aberto e amostra diária insuficiente têm saída numérica/JSON definida — B5/B6.

## Mapa de arquivos

- Modify `services/backtest/engine.py`: isolamento por run, período, contadores, sizing e contabilização.
- Create `services/backtest/sizing.py`: normalização de lote pura, sem MT5.
- Modify `services/backtest/models.py`, `metrics.py`, `reporting.py`: campos aditivos, PF opcional, equity diária e apresentação de indisponibilidade.
- Modify `services/dema_supertrend_indicators.py`: agregação coerente dos buckets de replay; não substituir o ledger.
- Create `tests/backtest/test_engine_isolation.py`, `test_engine_period.py`, `test_engine_signals.py`, `test_sizing.py`, `test_execution_policy.py`, `test_equity.py`, `test_metrics_contract.py`.
- Expand `tests/test_dema_supertrend.py`, `tests/test_dema_supertrend_board.py`; preservar testes tracker de S3.

## Task B1: Isolar estados e contexto entre runs (BT-08/10)

**Files:** Modify `services/backtest/engine.py:run`, `_get_smart_money_data_for_backtest`; Create `tests/backtest/test_engine_isolation.py`.

**Interfaces:** manter `run(...) -> BacktestResult`, `clear_context_cache(cls)` e interface do cache persistente externo. Nesta entrega, `run` **não lê nem grava** `_context_cache` de classe nem indicadores contextuais persistentes; contexto fresco local a cada run evita chave incompleta. Reintrodução de cache cross-run exige plano futuro com fingerprint de dados, parâmetros, período e versão de algoritmo.

- [ ] **1. RED:** `test_changed_period_params_and_same_range_data_are_recomputed` parametriza mudança só de end_date, só de parâmetro e só de OHLC mantendo timestamps. Executar dois runs na mesma instância e comparar o segundo com instância fresca. Spy do indicador deve receber os dados atuais nas duas chamadas. `test_preseeded_disk_and_class_caches_are_not_trusted` instala sentinelas obsoletas nos dois caches e exige ausência delas. `test_smc_state_is_fresh_after_failed_run` semeia estado no primeiro run, falha controlada, e exige estado novo no segundo.
- [ ] **2. Run:** `py -3.14 -m pytest -q tests/backtest/test_engine_isolation.py`. Esperado RED por cache hit ou estado anterior reaproveitado.
- [ ] **3. Implementar:** inicializar `_backtest_states={}` no início de cada execução, antes de retornos antecipados; contexto e indicadores usam cópias locais de dados recém-obtidos. Remover somente acessos cross-run de `run`, sem invalidar caches de disco de outros consumidores. Preservar `strategy.reset()` e `finally` de S5. Não tornar a instância reentrante; documentar uma execução por instância.
- [ ] **4. GREEN:** comando anterior mais `py -3.14 -m pytest -q tests/backtest/test_engine_safety.py`. Parametrizar duas instâncias da mesma classe e DF mutado por `prepare_data`; nenhum dado enriquecido deve contaminar a fixture original.
- [ ] **5. Revisar/commit isolado:** `fix(backtest): recompute run-local context and reset SMC state`. Registrar perda de cache cross-run como tradeoff de desempenho, sem declarar benchmark não executado.

## Task B2a: Período e warmup causal (BT-01/10; requer G1)

**Files:** Modify `services/backtest/engine.py:run`; Create `tests/backtest/test_engine_period.py`.

**Interfaces:** preservar `run`; `prepare_data(df)` recebe prefixo de warmup e dados somente até end_date. Checks de entrada começam em `max(50, analysis_start_position)`; SMC pode aquecer o prefixo sem entrada/saída/contabilidade. Datas seguem a convenção naive já existente; não resolver timezone global nesta tarefa.

- [ ] **1. RED:** fixture com 80 barras, solicitação das posições60–70, índice original `[100,102,...]`, sinais em55/60/71. `test_warmup_only_feeds_indicators` exige primeiro check de entrada em60, nunca55, e END em70; nenhum trade/equity fora do intervalo. `test_warmup_position_is_not_carried_into_requested_period` confirma ausência de posição herdada. Parametrizar período depois de todo histórico, antes de todas as barras elegíveis, e `start_date>end_date`; dois primeiros retornam vazio legítimo, último erro estruturado de S6.
- [ ] **2. Run:** `py -3.14 -m pytest -q tests/backtest/test_engine_period.py`. RED esperado por entrada55, END posterior ou fallback do índice a zero.
- [ ] **3. Implementar:** normalizar ordenação/índice antes de indicadores; cortar barras posteriores ao fim, localizar posições por máscara, não label; sem barra elegível retornar vazio antes de criar serviço/conta. Pré-aquecer SMC com prefixo até imediatamente antes do loop, sem processar barras futuras. Seed de equity no início solicitado; progresso conta apenas barras elegíveis, nunca total negativo.
- [ ] **4. GREEN:** comando anterior e safety/isolation. `test_end_boundary_is_inclusive` e `test_mtf_context_is_cut_at_end` exigem inclusão exata do fim e ausência de contexto futuro; preservar o alinhamento causal MTF das estratégias, sem garantir que `prepare_data` arbitrário esteja livre de lookahead.
- [ ] **5. Revisar/commit isolado:** `fix(backtest): separate warmup from requested accounting period`.

## Task B2b: Zero explícito e contadores consistentes (BT-07)

**Files:** Modify `services/backtest/engine.py:run`, `models.py:BacktestResult`; Create `tests/backtest/test_engine_signals.py`.

**Interfaces:** adicionar ao fim da dataclass `signals_generated: int = 0` e `signals_accepted: int = 0`. Generated = sinal não nulo de ação BUY/SELL quando motor está apto a avaliar entrada; accepted = trade efetivamente aberto após filtro/sizing. `None` usa score60; zero permanece zero. Erros de geração sem sinal não contam.

- [ ] **1. RED:** `test_zero_threshold_is_not_defaulted` usa confluence_score=0 e limiar0, esperando abertura; limiarNone rejeita. `test_counter_contract_across_strategy_interfaces` parametriza SMC, MTF, protocol, legacy `on_bar` e automation: sinais válidos aceitos ⇒ generated=1/accepted=1; SMC/automation rejeitados por score ⇒ 1/0; ausência/ação inválida ⇒ 0/0. Inspecionar também mensagens de progresso e resultado final.
- [ ] **2. Run:** `py -3.14 -m pytest -q tests/backtest/test_engine_signals.py`. RED esperado no threshold zero ou campos/contagem ausentes.
- [ ] **3. Implementar:** resolver limiar uma vez com `60 if min_confluence_score is None else min_confluence_score`; substituir todos os `or 60`. Incrementar generated antes do filtro e accepted depois da criação bem-sucedida de `Trade`, mantendo famílias sem score com seu contrato de filtro existente. Propagar campos finais sem alterar assinatura de `calculate_metrics` (atribuir no resultado do run).
- [ ] **4. GREEN:** mesmo comando mais safety/period. Volume inválido de B2c deve contar gerado, não aceito.
- [ ] **5. Revisar/commit isolado:** `fix(backtest): preserve zero threshold and define signal counters`.

## Task B2c: Limites e grade do lote (BT-09)

**Files:** Create `services/backtest/sizing.py`, `tests/backtest/test_sizing.py`; Modify `services/backtest/engine.py:validate_volume`.

**Interfaces:** `normalize_volume(volume: float, minimum: float, maximum: float, step: float) -> float` retorna volume limitado e quantizado; lança `ValueError` se metadados não finitos/positivos, max<min, solicitação não finita/<=0 ou intervalo sem ponto da grade. Grade = múltiplos de step ancorados em0; arredondar para baixo após clamp, elevando ao primeiro ponto válido se abaixo do mínimo. Usar `Decimal(str(...))`, sem defender isso como correção de grande distorção binária.

- [ ] **1. RED:** `test_volume_obeys_broker_grid_and_cap`: min=.01/max=1/step=.01, inputs .005→.01, .037→.03, 5→1. `test_non_aligned_limits_never_exceed_cap`: min=.03/max=.95/step=.1, inputs .03→.1 e1→.9. Parametrizar step0, inf, NaN, max<min e grade vazia como erros. Integração `test_run_rejects_invalid_volume_metadata` exige resultado de erro S6; `test_invalid_signal_volume_never_opens_trade` exige generated1/accepted0 e log.
- [ ] **2. Run:** `py -3.14 -m pytest -q tests/backtest/test_sizing.py tests/backtest/test_engine_signals.py`. RED por helper ausente/cap não aplicado.
- [ ] **3. Implementar:** ler `volume_max` do símbolo e validar metadados uma vez; usar helper em todas as famílias. Não substituir zero por default com `signal.volume or volume`: somente None usa volume da chamada; zero explícito é inválido. Manter validação independente do cálculo monetário G2.
- [ ] **4. GREEN:** comando anterior mais safety. Checar em cada volume aceito `min<=v<=max` e quociente Decimal integral.
- [ ] **5. Revisar/commit isolado:** `fix(backtest): enforce broker volume bounds and step`.

## Task B3: Política OHLC e gap-stop (BT-02/13; requer G1)

**Files:** Modify `services/backtest/engine.py:_check_exit_conditions` e chamadas; Create `tests/backtest/test_execution_policy.py`.

**Interfaces:** `_check_exit_conditions(self, trade: Trade, high: float, low: float, close: float, *, open_price: Optional[float] = None) -> Tuple[Optional[str], Optional[float]]`. Campo opcional preserva chamadas legadas; `run` sempre passa open. Gap adverso é avaliado antes dos extremos; depois SL antes de TP. Gap favorável mantém TP no nível, sem melhoria presumida.

- [ ] **1. RED:** `test_ambiguous_buy_bar_is_stop_first`: BUY100/SL98/TP105, open100/high106/low97/close100 ⇒ SL98. Espelhar SELL100/SL102/TP95 ⇒ SL102. `test_stop_gap_fills_at_open`: BUY open95 ⇒ SL95, SELL open105 ⇒ SL105. Testar toque exato, só TP, nenhum toque e `open_price=None`.
- [ ] **2. Run:** `py -3.14 -m pytest -q tests/backtest/test_execution_policy.py`. RED no caso ambíguo/gap.
- [ ] **3. Implementar:** aplicar helper ao ramo básico e fallbacks S5; quando saída customizada retorna SL/TP, usar política de preenchimento correspondente (gap para SL, TP no nível) sem substituir seu critério discricionário. Atualizar docstring declarando diferença entre política básica e saída customizada. Não usar high/low anterior à abertura de uma reentrada na mesma barra.
- [ ] **4. GREEN:** mesmo comando mais safety. `test_run_passes_open_to_fallback_exit` testa run inteiro; `test_same_bar_reentry_is_not_stopped_retroactively` exige que a reentrada só possa sair na próxima barra. `test_custom_discretionary_exit_remains_at_close` preserva extensão.
- [ ] **5. Revisar/commit isolado:** `fix(backtest): declare conservative OHLC and stop-gap fills`.

## Task B4: END e equity flutuante reconciliados (BT-06/12)

**Files:** Modify `services/backtest/engine.py:run`; Create `tests/backtest/test_equity.py`. B4a pode ser entregue antes de G1; B4b depende dele.

**Interfaces:** manter `equity_curve: List[Tuple[datetime,float]]`. B4a corrige o último ponto realizado; B4b define curva mark-to-market no fechamento de cada barra e `max_drawdown` nessa série, não drawdown intrabar observado. Campo aditivo `max_ohlc_adverse_drawdown: Optional[float] = None` registra excursão conservadora separada; seu algoritmo precisa constar de G1 antes da implementação.

- [ ] **1. RED B4a:** `test_end_loss_updates_curve_and_drawdown` usa balance1000, trade BUY100 encerrado END90 com lucro fake -10 ⇒ total_profit=-10, última equity990, drawdown10/1%. Variante END110 ⇒1010, DD0. `test_end_final_point_replaces_pre_end_sample` exige uma única amostra por timestamp final, pós-END.
- [ ] **2. Run:** `py -3.14 -m pytest -q tests/backtest/test_equity.py -k end`. Esperado RED por equity/DD não atualizados.
- [ ] **3. Implementar B4a:** compartilhar contabilização de fechamento normal e END em helper local `close_trade(trade: Trade, at: datetime, price: float, reason: str) -> None`, preservando chamada de profit e atualizando saldo/equity/DD. Não cobrar spread duas vezes. Upsert de ponto final por timestamp.
- [ ] **4. GREEN B4a/commit:** mesmo comando mais safety, mensagem `fix(backtest): reconcile END profit with final equity and drawdown`.
- [ ] **5. RED B4b, só após G1:** `test_open_trade_close_marks_show_unrealized_drawdown`: BUY100, closes100/90/100, balance1000 ⇒ curva1000/990/1000, DD10 mesmo com P&L final0. `test_no_intrabar_exposure_before_entry`: entrada no close100 com low80 na mesma barra não conta excursão80 retrospectiva. Testar SMC indisponível e exceção de entrada: barra ainda precisa de marcação.
- [ ] **6. Implementar B4b:** um ponto por barra processada no fechamento, executado em epílogo que não seja pulado por `continue`. Valorar posição com o mesmo modelo monetário, descontando custo de saída apenas uma vez conforme `profit.py`; campo OHLC conservador usa saldo e pico do fechamento da barra anterior, low para BUY/high para SELL apenas em posições já abertas no início da barra. Parar a excursão no preço de saída quando houver saída; não atribuir extremos posteriores à posição encerrada. Se ordem intrabar não permitir esse limite sem inventar caminho, deixar campo None e registrar limitação para G1, não estimar como fato.
- [ ] **7. GREEN B4b/commit:** `py -3.14 -m pytest -q tests/backtest/test_equity.py tests/backtest/test_engine_safety.py tests/backtest/test_execution_policy.py`; mensagem `fix(backtest): sample close-marked equity for open positions`. Documentar no resultado o modelo de DD, aprovado em G1; nenhum valor OHLC pode ser chamado de observado.

## Task B5: PF, breakeven, Sharpe e apresentação (BT-05/06; requer G1)

**Files:** Modify `services/backtest/models.py`, `metrics.py`, `reporting.py`; Create `tests/backtest/test_metrics_contract.py`; Read `services/backtest/facade.py` e consumidores encontrados por busca de `profit_factor`/`sharpe_ratio` antes do patch.

**Interfaces:** `BacktestResult.profit_factor: Optional[float]`; campos aditivos finais `breakeven_trades: int = 0`, `metrics_version: str = '2'`, `sharpe_basis: str = 'observed_daily_close_252'`. `sharpe_ratio: Optional[float]`; indisponível=None quando <2 retornos diários, saldo-base não positivo ou desvio zero. Helper `daily_sharpe(equity_curve: List[Tuple[datetime,float]]) -> Optional[float]` seleciona último ponto por dia, retorna `mean/std(ddof=1)*sqrt(252)` com taxa livre de risco zero, sem preencher dias ausentes.

- [ ] **1. RED:** `test_profit_factor_and_breakeven_contract`: lucros +10/0 ⇒ wins1/loss0/breakeven1/win_rate50/PFNone; +10/-5/0 ⇒ PF2/win_rate100/3; só zeros ⇒ PF0/win_rate0. `test_daily_sharpe_ignores_intraday_sample_density` usa closes100/110/99/108.9 ⇒ retornos .1/-.1/.1, compara fórmula acima e exige igualdade ao inserir amostras intradiárias extras. Testar amostra curta, curva constante e base zero ⇒ None.
- [ ] **2. Run:** `py -3.14 -m pytest -q tests/backtest/test_metrics_contract.py`. RED por PF10, Sharpe por amostra irregular ou ausência dos campos.
- [ ] **3. Implementar:** classificar profit>0, <0 e ==0 explicitamente; `avg_loss` não inclui breakeven. Preservar win rate sobre todos fechados, agora nomeado/documentado. `create_empty_result` usa os mesmos defaults; `reporting.generate_report` exibe PF sem perdas como `N/D (sem perdas)` e Sharpe indisponível como `N/D`, nunca formata None com `.2f`. Curva precisa de B4b antes de alegar Sharpe diário sobre equity flutuante.
- [ ] **4. GREEN:** mesmo comando mais `py -3.14 -m pytest -q tests/backtest`. `test_result_and_report_use_strict_json` aplica `json.dumps(asdict(result), allow_nan=False, default=str)` e verifica None→null, sem inf/NaN; datas não são o alvo do teste. `test_all_wins_report_does_not_raise` cobre facade/reporting. Atualizar consumidores reais encontrados, sem criar UI para motor não exposto.
- [ ] **5. Revisar/commit isolado:** `fix(backtest): version PF breakeven and daily Sharpe semantics`.

## Task B6: Expectancy e ranking DST (DST-02/03/04)

**Files:** Modify `services/dema_supertrend_indicators.py:BtStats`, `run_backtest`; Test `tests/test_dema_supertrend.py`, `tests/test_dema_supertrend_board.py`; Preserve `src/pages/Strategies.jsx` aviso bruto.

**Interfaces:** cada bucket de `BtStats.by_key` passa a expor `closed_trades`, `open_trades`, `breakevens`, `expectancy_r`. Closed=exit_price não None; expectancy=total_r/closed_trades, ou0 sem fechados. `ranking` mantém formato/key, ordena expectancy desc, total_r desc, key asc para desempate determinístico. Não modificar a representação PF DST, já protegida por `as_dict`, sem necessidade.

- [ ] **1. RED:** `test_bucket_expectancy_drives_ranking` usa bucket `X|long` com -0.16R e `X|short` com +0.13R, um fechado em cada ⇒ short primeiro e expectancy correspondente. `test_open_trade_is_not_a_closed_bucket_sample` acrescenta aberto e exige expectancy inalterada; `test_ranking_ties_are_deterministic` insere chaves em ordens diferentes e compara ranking.
- [ ] **2. Run:** `py -3.14 -m pytest -q tests/test_dema_supertrend.py tests/test_dema_supertrend_board.py`. RED por campo ausente/ordem de inserção.
- [ ] **3. Implementar parte segura:** finalizar agregados por bucket após replay, sem usar número total de trades abertos como divisor e sem refatorar o tracker já coerente. Testar consistência total_r com soma dos fechados. Revisar consumidores: `trades` continua incluindo abertos onde já incluía.
- [ ] **4. Após G1, RED/GREEN da convenção:** `test_breakeven_is_separate_from_losses` usa +1/-1/0 e um aberto ⇒ wins1/loss1/breakevens1/closed3/open1/win_rate1/3; expandir `BtStats` com `breakevens: int = 0` e atualizar identidade nos testes para closed=wins+losses+breakevens. Run do passo2 mais tracker. Não mudar resultados líquidos, pois custos permanecem não medidos; preservar aviso “sem slippage/custo”.
- [ ] **5. Revisar/commit isolado por parte aprovada:** `fix(dst): calculate closed-trade bucket expectancy and ranking`; convenção breakeven em commit separado se G1 chegar depois.

## Entrega

- [ ] Rodar `py -3.14 -m pytest -q tests/backtest tests/test_dema_supertrend.py tests/test_dema_supertrend_tracker.py tests/test_dema_supertrend_board.py` e suíte-base do coordenador.
- [ ] Registrar gates não aprovados e limitação de BT-04/custos. Verificar `git diff --check`, interfaces adicionadas e que o script forense original permaneceu intacto.
