# Backtest Modular e Genérico — Plano para Revisão Independente

Data: 2026-12-07
Status: Proposta (não implementado — somente auditoria + plano em fases)
Escopo: tornar o backtest testável para **N estratégias × M ativos**, com **histórico persistente** e **adesão ativo × estratégia visível nas páginas das estratégias**.

## 1. Objetivo

- Sair do estado atual: só DST (`DEMA+Supertrend`) tem backtest com UI direta (`Strategies.jsx` → `GET /api/dema-supertrend/backtest`).
- Motor genérico SMC/ICT/Kalman (`services/backtest/*`) existe mas está **órfão** (sem rota, sem UI).
- Entregar: um `BacktestService` genérico + adapters finos DST/KST + persistência + UI por estratégia com ranking por ativo.

Não reimplementar DST/KST. Usar `run_backtest` existentes via adapters.

## 2. Estado atual mapeado (verificado em código)

### 2.1 Frontend — `src/pages/Strategies.jsx`
- Única UI de backtest é DST.
- Consome: `/api/dema-supertrend/backtest`, `/evaluate`, `/board`, `/ledger`, `/chart`.
- `grep backtest em src/` retorna só `Strategies.jsx`.

### 2.2 API — `api/main.py`
- Expõe DST: `evaluate`, `backtest`, `status`, `board`, `ledger`, `chart`.
- `backtest` faz: lê `storage.sql.list_bars`, chama `dst_ind.run_backtest`, gera `run_id`, salva em `storage.sql.set_value("backtest_run:{run_id}", {...input_bars, result, input_hash})`, retorna `{...safe, run_id}`.
- Não importa `BacktestService` nem `BacktestEngine`.
- `grep BacktestService|BacktestEngine em api/` = vazio (exceto leitura de `ict_backfill_report`).

### 2.3 Motores puros
- `services/dema_supertrend_indicators.py`: `run_backtest(bars, symbol, dema_length, atr_period, atr_multiplier, exit_mode, min_hold_bars)` → `{symbol, bars, config, stats, trades}`. `BtStats.as_dict()` trata `profit_factor=inf → None`. `exit_for()` testa stop por `low/high` (intrabar worst-case) e flip por `close`. É a referência correta.
- `services/kalman_supertrend_indicators.py`: `kalman_series`, `signal_series`, `KstTrade/KstStats`, `run_backtest` puro. Sem rota/UI.
- `services/ict/backfill.py`: `replay_symbol` causal só via CLI/job, resumo em `ict_backfill_report`. Sem UI de backtest.

### 2.4 Motor genérico órfão — `services/backtest/`
- `engine.py: BacktestEngine.run(...)` — loop MT5 `copy_rates_range`, warmup, MTF context cache, 4 ramos de entrada (StandardSMC, MTF registry, protocol, legacy), saída SL/TP.
- `facade.py: BacktestService.run_backtest` — wrapper fino do engine.
- `strategy_registry.py`: 9 estratégias SMC registradas (não expostas).
- `models.py`: `Trade`, `BacktestResult` canônicos.
- `metrics.py`: `calculate_metrics`, `create_empty_result`.
- `reporting.py`: `generate_report(result) → dict` efêmero.
- `data_validator.py`: `validate_backtest_data`, `validate_watchlist_for_backtest` — não integrados ao loop.
- `services/backtest_report_service.py`: JSON em `data/backtest_reports`, estratégia hardcoded `IVR`, PnL fictício por pip.
- `services/strategies/base.py`: `Strategy`/`Signal` abstratos legados.
- `services/dema_supertrend_strategy.py`: ledger/ranking live `symbol|session|killzone` vs backtest `symbol|direction` — chaves divergentes.
- Legado `legacy/streamlit-dashboard/app.py` tinha aba Backtest & Optimizer com `BacktestService`, perdida na migração React.
- Roadmap 2026-11-08 declara backtest UI explicitamente out-of-scope (contexto histórico).

### 2.5 Persistência atual
- Chaves: `backtest_run:{run_id}`, `ict_backfill_report`, `dst_history`, `data/backtest_reports/*.json`.
- Sem índice `backtest_runs`, sem catálogo estratégia×ativo, sem comparação entre runs.

## 3. Auditoria — 12 bugs / divergências críticas

Ordenados por risco. Todos verificados por leitura direta (não inferência).

### B1 — `BacktestResult` inválido no caminho de erro (crash garantido)
- Arquivo: `services/backtest/engine.py` (~linha retorno de erro `symbol_info is None`), `services/backtest/models.py`.
- `models.BacktestResult` tem: `symbol, timeframe, start_date, end_date, total_trades, winning_trades, losing_trades, win_rate, total_profit, total_profit_pct, avg_profit, avg_loss, profit_factor, max_drawdown, max_drawdown_pct, sharpe_ratio, trades, equity_curve`.
- Engine retorna no erro: `initial_balance, final_balance, total_return, total_return_pct, avg_trade_profit, avg_trade_duration, signals_generated, signals_accepted, error=...` — campos inexistentes + faltam obrigatórios.
- Efeito: `TypeError: unexpected keyword argument` exatamente quando o símbolo é inválido — máscara o erro real.
- Fix F0: alinhar ao dataclass canônico ou adicionar `error: Optional[str]=None` + `signals_*` ao modelo. Teste: mock `mt5.symbol_info → None`, assert `BacktestResult` com `total_trades==0`.

### B2 — Warmup pontuado (viés de lookahead / contaminação)
- Arquivo: `engine.py: run()`.
- Calcula `warmup_start`, `warmup_days`, `analysis_start_idx`, mas o loop é `for i in range(50, len(df))` fixo — inclui barras de warmup no P&L e sinais.
- Efeito: métricas incluem período instável de indicadores; comparação DST (que pula `dema is None`) vs genérico fica enviesada.
- Fix F0: `for i in range(max(50, analysis_start_idx), len(df))`; trades com `entry_time < user_start_date` devem ser descartados ou marcados. Teste: warmup sintético com sinal forçado no warmup → `total_trades==0`.

### B3 — Win-rate / Profit Factor inconsistentes entre motores
- Arquivo: `services/backtest/metrics.py` vs `dema_supertrend_indicators.py` vs `kalman_*`.
- Genérico: `winning = profit>0`, `losing = profit<=0` (breakeven = loss); `gross_loss = 1` se sem loss (PF artificial).
- DST: `WIN = profit_r>0`, `LOSS = profit_r<0`, `OPEN` separado; `closed_count = trades - open`; `PF = gross_win/gross_loss else (inf se gross_win else 0)`.
- KST: `WIN` se `tp1_reached` mesmo com BE (regra Pine).
- Efeito: mesma série gera 3 win-rates diferentes; ranking ativo×estratégia não comparável.
- Fix F0: unificar: `WIN: profit>0`, `LOSS: profit<0`, `BREAKEVEN: ==0` excluído de win-rate; `PF = gross_win/gross_loss ou inf/0/None padronizado`. Documentar regra KST como exceção Pine.

### B4 — Divergência stop: `close` vs `low/high`
- `engine._check_exit_conditions` no ramo fallback usa `close`? Histórico conhecido B6/G3: stop testado por `close` no backtest vs `low/high` no tracker.
- DST `exit_for` (correto): stop por `low/high` intrabar, flip por `close`, stop tem precedência.
- Efeito: backtest genérico otimista vs live.
- Fix: portar semântica `exit_for` para o engine genérico (stop intrabar primeiro).

### B5 — Chaves de ranking divergentes
- Backtest DST: `key = symbol|direction`.
- Live ledger DST: `symbol|session|killzone`.
- Efeito: UI "adesão por ativo" não conversa com ledger ao vivo.
- Fix: padronizar `symbol|timeframe|direction` no backtest + coluna `session/killzone` opcional; ledger mantém granularidade mas agrega pela mesma chave.

### B6 — Validador de dados não integrado
- `data_validator.py` existe (`coverage_pct`, gaps, `context_valid`) mas `engine.run` nunca chama `validate_backtest_data`.
- Usa `MT5DataValidator.validate_for_strategy` ad-hoc só no ramo MTF.
- Efeito: backtest roda sobre buracos de dados sem aviso.
- Fix F1: chamar `validate_backtest_data` após fetch; anexar `data_quality` ao resultado; bloquear se `total_bars<100` ou `coverage<50%`.

### B7 — Cache de contexto global mutável
- `BacktestEngine._context_cache` + `_cache_strategy_name` são class-level.
- Efeito: batch N estratégias × M ativos contamina indicadores entre runs; teste paralelo flaky.
- Fix F1: cache por instância ou chave `(strategy_name, symbol, tf, input_hash)`; `clear_context_cache()` em F0 como paliativo documentado.

### B8 — `BacktestResult.timeframe` str vs int
- `models` declara `timeframe: str`, engine recebe `int` (const MT5), `metrics` mapeia para label (`M15`).
- Rota DST usa `str` (`M15`). Sem conversor central.
- Efeito: filtro ativo×timeframe quebra ao comparar runs.
- Fix: tipo canônico `timeframe: str` + `normalize_timeframe()` único.

### B9 — Relatório efêmero
- `reporting.generate_report` retorna dict sem `run_id`, `strategy`, `params`, `input_hash`, `data_quality`.
- `backtest_report_service` escreve JSON com `IVR` hardcoded e PnL por pip fictício.
- Efeito: sem reprodutibilidade, sem histórico.
- Fix F2: envelope persistente (ver §5).

### B10 — Moeda de lucro sem conversão testada
- Engine tenta `currency_profit → USD` via `USD{cur}` ou fallback hardcoded (`JPY 1/150`).
- Sem teste; `tick_value` errado = P&L errado em `BTCJPY` etc.
- Fix F1: logar `profit_currency, conversion_rate, fonte`; teste com `FAKE_DATA`.

### B11 — `FAKE_DATA` resample com `dropna` silencioso
- `_get_historical_data` gera M15 base e resample; `dropna` pode esvaziar sem erro claro.
- Fix F1: assert `len(df)>min_bars` + report.

### B12 — Progress callback sem contrato
- `progress_callback(processed, total, msg)` sem throttle garantido; `progress_update_interval` dinâmico mas sem teste.
- Efeito menor; fix F3 ao expor via SSE/WS.

## 4. Arquitetura-alvo (genérica, sem reimplementar motores)

```
UI por estratégia (Strategies.jsx + nova StrategyBacktest.jsx)
  → GET/POST /api/backtest/run?strategy={dst|kst|smc_...}&symbol=&timeframe=
  → BacktestService.run_backtest(strategy_name, symbol, timeframe, params, bars_limit)
      → Adapter DST: dst_ind.run_backtest(bars...) → envelope canônico
      → Adapter KST: kalman run_backtest(bars...) → envelope canônico
      → Adapter SMC/ICT: BacktestEngine.run(...) (MT5/fetch) → envelope canônico
  → Persistência: backtest_runs índice + backtest_run:{run_id} detalhe
  → UI: histórico por estratégia, ranking por ativo, comparador de runs
```

Princípios:
1. Motores puros (DST/KST) não mudam; só adapters.
2. Métricas unificadas (§3-B3) aplicadas no envelope, não dentro de cada motor.
3. Reprodutibilidade: `input_hash`, `params`, `bars_range`, `data_quality` em todo run.
4. Chave de adesão: `{strategy}|{symbol}|{timeframe}|{direction}`.

## 5. Persistência proposta

```json
{
  "run_id": "uuid",
  "strategy": "DST | KST | SMC_STD | IVR | ...",
  "symbol": "EURUSD",
  "timeframe": "M15",
  "params": {"dema_length": 200, "atr_period": 12, "atr_multiplier": 3.0},
  "period": {"from": "2024-01-01", "to": "2024-12-31", "bars": 1500},
  "input_hash": "sha256(...)",
  "data_quality": {"coverage_pct": 98.2, "gaps": 0, "context_valid": true},
  "stats": {"trades": 42, "wins": 22, "losses": 18, "breakeven": 2, "win_rate": 0.55, "profit_factor": 1.8, "expectancy_r": 0.3, "total_r": 12.6, "max_drawdown_r": 3.1},
  "ranking_key": "DST|EURUSD|M15|long",
  "created_at": "2026-12-07T..."
}
```

- Detalhe: `backtest_run:{run_id}` (já existe para DST — estender com `strategy`, `params`, `data_quality`).
- Índice: `backtest_runs` (lista paginável: `run_id, strategy, symbol, timeframe, created_at, stats_resumo`).
- Catálogo adesão: `backtest_adoption` = agregado `strategy×symbol → {trades, win_rate, expectancy, last_run_id}` para a UI destacar "melhor ativo por estratégia" e "melhor estratégia por ativo".

## 6. UI proposta (adesão em destaque)

- `Strategies.jsx`: manter DST Board; adicionar aba genérica por estratégia.
- Novo `StrategyBacktest.jsx` (ou seção):
  - Seletores: estratégia (9 do registry + DST + KST), símbolo (watchlist), timeframe, barras/parâmetros.
  - Botão Rodar → `POST /api/backtest/run` → poll `GET /api/backtest/{run_id}`.
  - Tabela Histórico (runs persistidos, filtro por estratégia/símbolo).
  - Tabela Adesão: linhas=ativos, colunas=estratégias, célula=expectancy/win-rate; destaque verde no melhor por linha/coluna.
  - Comparador: 2 runs lado a lado (stats + equity sparkline).

## 7. Plano em fases (F0–F5)

### F0 — Correção crítica (sem feature nova) — PRÓXIMO
- [ ] B1: corrigir `BacktestResult` no caminho de erro (alinhar ao dataclass ou adicionar `error`).
- [ ] B2: excluir warmup do loop (`analysis_start_idx`).
- [ ] B3: unificar PF/win-rate (WIN>0, LOSS<0, BE separado).
- Testes dedicados: erro `symbol_info=None`, warmup com sinal forçado, PF sem loss, BE não conta como loss.
- Critério de saída: `pytest services/backtest` verde + 3 testes novos.

### F1 — Validação e determinismo
- [ ] Integrar `data_validator` ao `engine.run` (anexar `data_quality`, bloquear <100 bars / <50% coverage).
- [ ] B7: cache por instância/chave composta.
- [ ] B10/B11: log de conversão cambial + assert `FAKE_DATA`.
- [ ] `normalize_timeframe()` central.

### F2 — Envelope + persistência + API genérica
- [ ] Adapters DST/KST → envelope canônico (§5).
- [ ] `POST /api/backtest/run`, `GET /api/backtest/{run_id}`, `GET /api/backtest/runs?strategy=&symbol=`.
- [ ] Índice `backtest_runs` + `backtest_adoption`.
- [ ] Preservar rota DST legada como alias.

### F3 — UI adesão ativo×estratégia
- [ ] `StrategyBacktest.jsx`: seletores, histórico, matriz adesão, comparador.
- [ ] Destaque "melhor ativo por estratégia" nas páginas das estratégias.

### F4 — Batch N×M + otimização
- [ ] Job `run_matrix(strategies[], symbols[], timeframes[])` com throttle MT5.
- [ ] Grid search de parâmetros (ex.: `dema_length`, `atr_mult`) com ranking por expectancy.

### F5 — Convergência live vs backtest
- [ ] B4/B5: `exit_for` único compartilhado; chaves `symbol|tf|direction` alinhadas ao ledger.
- [ ] Shadow mode: sinal live vs replay bar-a-bar; relatório de divergência.

## 8. Riscos e notas para o revisor

- Maior risco: B1+B2+B3 invalidam qualquer comparação atual — não usar números atuais para decisão live.
- KST regra `tp1_reached → WIN` é intencional (Pine); manter como exceção documentada, não "corrigir".
- MT5 é dono dos dados no engine genérico; DST/KST usam `ict bar cache` (SQLite) — o adapter deve registrar `source: mt5|cache|fake`.
- Sem migração destrutiva: `backtest_run:{run_id}` existentes continuam legíveis (campos novos opcionais).

## 9. Como verificar (checklist independente)

1. `code_search "BacktestService|BacktestEngine" em api/` → vazio (órfão confirmado).
2. `read services/backtest/models.py` vs `engine.py` retorno de erro → campos divergentes (B1).
3. `read services/backtest/metrics.py: winning/losing` → `<=0` inclui BE; `gross_loss=1` (B3).
4. `read engine.py: for i in range(50, len(df))` vs `analysis_start_idx` calculado e não usado (B2).
5. `GET /api/dema-supertrend/backtest?symbol=...` funciona; `GET /api/kalman.../backtest` não existe.
6. `src/pages/Strategies.jsx` é o único com `backtest` em `src/`.

---
Gerado para revisão independente. Nenhum fix aplicado neste documento.
