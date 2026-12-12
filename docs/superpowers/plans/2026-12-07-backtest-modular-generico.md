# Backtest Modular e Genérico — Plano v2 (implementação)

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Data:** 2026-12-08 · **Status:** Proposta v2, aprovação condicional (substitui a v1 de 2026-12-07, arquivada em [`2026-12-07-backtest-modular-generico-v1.md`](2026-12-07-backtest-modular-generico-v1.md)). Nada implementado.
**Nota de arquivo (fonte de verdade):** o nome do arquivo mantém `2026-12-07` por estabilidade de links; o conteúdo vigente é a **v2 de 2026-12-08**. Não citar este arquivo como "plano 12-07/v1". Em caso de divergência entre revisões avulsas e este documento, **este documento prevalece**, exceto pelo laudo forense naquilo que for evidência de código.
**Base de código:** HEAD `7c518b8`. **Fontes:** plano v1, 5 revisões independentes, adjudicação por leitura de código (Q1–Q24) e julgamento final.
**Runtime:** `py -3.14 -m pytest -q` (pytest.ini isola `tests/`); front: `node --test tests/*.test.mjs` + `npm run build`.

**Goal:** backtest testável para N estratégias × M ativos, com histórico persistente e adesão ativo × estratégia visível, **com números comparáveis entre si**.

**Architecture:** contrato canônico puro (classificação, métricas, envelope, status/erro) → adapters finos sobre os motores nativos DST/KST (sem MT5) → persistência SQLite indexada (migration nova; detalhe continua em `backtest_run:{run_id}`) → API síncrona → UI de histórico e comparador. O engine MT5 genérico (`services/backtest/`) só entra na F2, condicionado ao gate de causalidade e à decisão ADR-2.

**Tech Stack:** Python 3.14, pytest, FastAPI, SQLite (ops store, WAL), React/Vite. Sem dependências novas.

**Spec:** [Laudo forense 2026-12-06](../../forensics/2026-12-06-laudo-motores-alertas-backtest.md) — 44 entradas (BT-01…13, DST, CAL, ACC, R, X, O, I). O contrato v1 (§5) vira documento próprio no gate G3.

## 1. Objetivo e não-objetivos

Objetivo: backtest testável para N estratégias × M ativos, com histórico persistente e adesão ativo × estratégia visível, **com números comparáveis entre si**.

Não-objetivos:

- Reimplementar DST ou KST. Usar os motores puros existentes via adapters.
- Adapter ICT no MVP (`services/ict/backfill.py` produz ideas, não trades).
- Expor as estratégias SMC antes de certificadas.
- Grid search antes da paridade live × backtest.
- Usar `services/backtest_report_service.py` como base. Isolar ou aposentar. Verificado: estratégia hardcoded `'IVR'` (`backtest_report_service.py:75`) e PnL fictício por pip (`:121-135`, `pip_value_per_mini = 0.10`).

## 2. O que mudou em relação à v1

- Contrato e unidades vêm antes de qualquer correção no engine genérico. O engine é código órfão (sem chamada em `api/main.py` — verificado por grep) e a v1 gastava a F0 nele.
- A primeira entrega é uma fatia vertical DST+KST, motores corretos, que não depende do engine MT5.
- B3, B4, B2, B5, B8 e B12 foram reescritos ou rebaixados (§3). A frase da v1 §8 «não usar números atuais do DST» é retirada: vale só para o motor genérico.
- Novos achados: lookahead na SMT, bug de lógica em `swing_low`, saída bloqueada no caminho não-MTF, estado vazando entre runs, entre outros (N1–N12).
- O critério de saída da F0 da v1 (`pytest services/backtest`) não coleta nenhum teste (pytest.ini: `testpaths = tests`) e passaria por vacuidade. Os testes novos ficam em `tests/` e importam o código real.

## 3. Auditoria revisada

Estado: **R** reproduzido, **L** confirmado por leitura de código, **V** a verificar. A coluna BT é preliminar e será validada no gate G2. Referências `arquivo:linha` verificadas no HEAD `7c518b8` em 2026-12-08 (§10-O1).

### 3.1 Itens da v1

| ID | Descrição corrigida | Estado | Referência | BT | Fase |
| --- | --- | --- | --- | --- | --- |
| B1 | `BacktestResult` no caminho de erro recebe campos inexistentes (`initial_balance`, `error`...) e gera `TypeError`. Fix: status e erro estruturados; `create_empty_result()` sozinho troca o crash por «0 trades» mudo | R | `engine.py:361-385` vs `models.py:25-44` | BT-11 | F0′ / F2 |
| B2 | Loop fixo `range(50, len(df))`; `analysis_start_idx` é calculado e só logado. Não é lookahead: é contaminação do período (warmup contado) | L | `engine.py:154-161` vs `:405` | BT-01 | F2 |
| B3 | Não é «BE = loss». `t.profit and t.profit <= 0` deixa BE fora de W e L, mas dentro de `total_trades`. Reais: win-rate em % vs fração; sem perdas `gross_loss=1` gera PF monetário (30.0); unidade R vs moeda; trade aberto e END contados | R | `metrics.py:35-48` | BT-05/DST-03 | F0′ |
| B4 | Defeito real: TP testado antes de SL (viés otimista); o código já usa high/low. Quatro ramos de saída; StandardSMC avalia só no close | L | `engine.py:914-922` | BT-02/13 | F2 |
| B5 | Rota live usa `DemaSupertrendTracker` (símbolo, timeframe, direção). O gap real é o timeframe ausente no agregado do backtest | L | `dema_supertrend_indicators.py:325` vs `dema_supertrend_tracker.py:45` | sem BT | F0′ |
| B6 | `validate_backtest_data` não é chamado pelo `engine.run` | L | `data_validator.py:155` sem chamador | sem BT | F2 |
| B7 | `_context_cache` e `_cache_strategy_name` por classe; chave sem período nem parâmetros; `_backtest_states` nunca zerado | L | `engine.py:66-69,216-218,937-943` | BT-08 | F2 |
| B8 | `tf_map` funciona hoje. Rebaixado a requisito: `normalize_timeframe()` único | L | `metrics.py:64-79` | sem BT | F0′ |
| B9 | Relatório efêmero, sem `run_id`, `params` ou hash | L | `reporting.py:8-34` | sem BT | F1 |
| B10 | Conversão `USD{cur}` com fallback hardcoded (JPY 1/150, EUR 1.08...), sem `order_calc_profit` e sem teste. Risco de dupla conversão | L | `engine.py:307-348` | BT-04 | F2 |
| B11 | `resample(...).dropna()` pode esvaziar o df e cair em resultado vazio silencioso | L | `engine.py:854-865` | sem BT | F2 |
| B12 | Rebaixado: já existe `progress_update_interval` (10, ou 100 acima de 10000 barras). Falta só teste | L | `engine.py:403` | sem BT | — |

### 3.2 Achados novos

| ID | Achado | Estado | Fase |
| --- | --- | --- | --- |
| N1 | SMT com lookahead: `rolling(center=True)` calculado sobre o df inteiro antes do loop | R/L | F2 (gate) |
| N2 | `swing_low` usa `.max()` onde deveria usar `.min()` (strategy\_smt\_divergence.py:183-186) | R | F2 |
| N3 | No caminho não-MTF, o `continue` por falha no cálculo SMC vem antes da gestão da posição aberta (saídas puladas) | L | F2 |
| N4 | Fechamento `END` não atualiza equity nem drawdown, mas entra em W/L | L | F2 |
| N5 | Quatro ramos de entrada e saída (StandardSMC, MTF registry, Protocol, Legacy) com semânticas diferentes | L | F2 |
| N6 | Trade sem stop gera `risk=0` e `profit_r=0`, ou seja, BE silencioso | L | F0′ |
| N7 | `if "IVR" in name` no factory captura `IVRScalpStrategy` (9 nomes, 8 classes). A scalp está marcada Deprecated | R | F2 |
| N8 | `_estimate_expected` do validador assume forex 5/7; quebra em cripto 24/7 | L | F2 |
| N9 | `create_empty_result` não tem campos `status` nem `error` | L | F0′ |
| N10 | Tracker usa string vazia quando falta timeframe e gera chave com o campo vazio. Normalizar na leitura | L | F0′ |
| N11 | DST e KST leem as últimas N barras do cache SQLite (teto 5000); o genérico lê um período no MT5. Janelas diferentes | L | F1 |
| N12 | O KV só tem get/set, sem listagem por prefixo; cada run salva todas as `input_bars` | L | F1 |

## 4. Decisões de arquitetura (ADR)

- **ADR-1, injeção de barras (decidido).** `BacktestEngine.run(..., bars=None, bars_provider=None)`; o MT5 vira apenas uma fonte de dados. É no-regret: vale se o engine for mantido ou aposentado, e permite testar sem MT5.
- **ADR-2, manter ou aposentar o engine MT5 (adiado).** Decidir depois do gate de causalidade nas 9 estratégias e da contagem de ramos que sobrevivem.
- **ADR-3, API síncrona no MVP, limite de 5000 barras.** Assíncrona só quando o engine MT5 entrar, pois não existe job manager reaproveitável. Medir 1.5k, 5k e 20k barras antes de liberar o limite.
- **ADR-4, persistência.** Tabela SQLite indexada para o índice de runs; detalhe continua em `backtest_run:{run_id}` (compatibilidade); adoção derivada na leitura, sem agregado persistido; snapshots de barras deduplicados por `input_hash`.
- **ADR-5, semântica nativa preservada nos adapters.** Cada run devolve `native_stats` e `canonical_stats` com `unit`. A regra KST `tp1_reached → WIN` é regra Pine e fica como estatística nativa.
- **ADR-6, metadados da UI.** Vêm de `services/strategy_factory.py` (não do `strategy_registry.py`), com flag `certified`.

## 5. Contrato v1

### 5.1 Entrada

Estratégia, versão da estratégia e versão do adapter; símbolo; timeframe normalizado (string, ex.: M15); período `from` e `to`; `warmup_bars`; primeira barra elegível a sinal; primeira barra contabilizada; fonte dos dados (`mt5`, `cache`, `fake`) e `data_snapshot` (hash); timezone e sessão; parâmetros normalizados; política de execução; custos.

### 5.2 Política de execução

- Mesma barra tocando TP e SL: **SL vence** (padrão conservador). Configurável (`sl_first`, `tp_first`) e sempre registrada no run.
- Gap de abertura além do stop: preencher na abertura. Long: `min(open, SL)`. Short: `max(open, SL)`. Marcar `gap=True`.
- Gap favorável no TP: preencher no nível do TP, sem bônus (proposta, a confirmar).
- Saídas de preço (SL e TP) são do engine, intrabar, com política única entre estratégias. Saídas de sinal (hook da estratégia) avaliam no close.
- Custos (spread, comissão, swap, slippage) são campos obrigatórios. Zero é permitido; omitir não.

### 5.3 Trade canônico

Horário e preço de entrada e de saída; lado; quantidade; SL e TP; `exit_reason`; `exit_kind` (`price`, `signal`, `end`); `status` (`closed`, `open`, `cancelled`, `invalid`); PnL bruto e líquido com moeda; `r_multiple` (nulo se não houver stop) e `r_reason`; duração em barras; flags (`gap`, `forced_end`, `breakeven`); semântica de origem (ex.: `kst_tp1_win`).

### 5.4 Classificação

- WIN: resultado > 0. LOSS: resultado < 0. BE: resultado == 0 (tolerância a definir).
- OPEN fica separado. UNRATED (sem stop) fica fora de W, L e BE.
- `END` fica fora das estatísticas canônicas por padrão e é contado em `forced_end`.

### 5.5 Estatísticas

- Taxas sempre em **fração** (0 a 1), nunca em %.
- `win_rate = wins / (wins + losses)`; BE e UNRATED ficam fora do denominador. Nulo se o denominador for zero.
- Publicar sempre `closed_trades`, `open_trades`, `breakeven`, `unrated` e `forced_end`.
- `profit_factor` é nulo quando não há perdas, acompanhado de `pf_state` ∈ {`ok`, `no_losses`, `no_trades`, `all_breakeven`}. Proibido `gross_loss = 1` artificial.
- Expectancy, total e drawdown sempre com `unit`. R e moeda nunca se misturam em ranking ou matriz.
- Sharpe fica fora do envelope v1 até existir definição escrita: série de retornos, frequência, anualização, taxa livre de risco, amostra mínima e desvio zero → nulo.

### 5.6 Fronteiras do período

- Warmup é separado do período contabilizado. Barras de warmup não geram sinais contabilizados.
- Posição aberta antes de `from`: descartada.
- Posição aberta no fim: `status=open`, fora de W e L. PnL marcado a mercado em campo separado, sem encerramento artificial.

### 5.7 Run persistido

`run_id`; `status` (`queued`, `running`, `succeeded`, `failed`, `cancelled`; o MVP síncrono usa só `succeeded` e `failed`); progresso; timestamps; parâmetros; `input_hash`; `data_snapshot`; fonte dos dados; versões (engine, estratégia, adapter); política de execução; `data_quality` (cobertura, gaps esperados vs anômalos, cobertura do warmup, `context_valid`, **`requested_bars` vs `served_bars` + `truncated: bool`** — pedido acima do disponível nunca é silencioso); `warnings`; erro estruturado (`code`, `message`); `native_stats`; `canonical_stats`; `unit`; `ranking_key`; trades.

Regra: erro é run `failed`, nunca uma linha de zeros. `create_empty_result` só representa «0 trades legítimo», com `status=succeeded`.

### 5.8 Chave de adesão e matriz

Chave canônica: `strategy|symbol|timeframe|direction`. Session e killzone só entram quando forem populados. Compatível com o ledger do tracker (`symbol|timeframe|direction`) por agregação.

Uma célula da matriz só compara runs com mesma janela ou snapshot e mesma unidade. Cada célula mostra n, unidade e qualidade. «Melhor» só é destacado acima de uma amostra mínima `N_min` (valor a decidir).

### 5.9 Cache

A chave inclui estratégia, versão, parâmetros, símbolo, timeframe, período, hash de dados, versão do engine e versão do adapter. Escopo por run ou instância; `_backtest_states` também por run.

## 6. Fases e gates

### G1 — Baseline (Pré-F0)

**Files:** nenhum código novo; registro neste plano + commit da árvore.

- [ ] Rodar a suíte completa `py -3.14 -m pytest -q` e registrar o resultado (1514 testes coletados em 2026-12-08; até agora só um subconjunto foi executado, 7 passed). Verificação parcial de 2026-12-08: 65 testes DST/tracker/board/persisted verdes em 21 s.
- [ ] Triar a árvore suja arquivo a arquivo (referências 63/75/76 divergem por drift — **recontar `git status --porcelain` no momento da execução** e registrar os números no commit), sem `git add -A`. Nenhum arquivo modificado toca `services/backtest/` (verificado): o commit baseline é separável do trabalho em curso.
- [ ] Commit baseline com autorização do operador (envolve o working tree dele).
- Saída: resultado da suíte registrado; falhas de suíte passam a ter causa atribuível.

### G2 — Tabela B↔BT (Pré-F0)

- [ ] Mapear B1–B12 e N1–N12 para as 44 entradas do laudo `docs/forensics/2026-12-06-laudo-motores-alertas-backtest.md` (BT-01 a BT-13, mais DST, CAL, ACC, R, X, O, I). A coluna BT da §3.1 já foi corrigida nesta v2 (B2→BT-01; B6/B8/B9/B11/B12→sem BT; B7→BT-08; B10→BT-04); o G2 valida se resta algum deslocamento e congela a tabela.
- [ ] Decidir explicitamente o que fazer com entradas do laudo fora de B/N (DST-01 stop do lado errado, DST-02 `expectancy_r` nos buckets, REP-01, CAL-01/02...): entram no escopo ou ficam registrados como fora (§10-O5).
- Saída: tabela revisada neste plano ou em `docs/forensics/`; rascunho de correções pronto em §10-O2.

### G3 — Contrato v1 (Pré-F0)

**Files:** criar `docs/superpowers/specs/2026-12-08-backtest-contract-v1.md`.

- [ ] Extrair a §5 para o documento próprio, incluindo as interfaces de código propostas (§6-F0′) e as questões abertas: tolerância de BE, política de TP em gap favorável, `N_min`, definição de Sharpe, e a leitura 9 nomes × 8 classes para o gate de causalidade (§10-O9).
- [ ] Revisão independente do documento antes de codificar.

### G4 — Injeção de barras, ADR-1 (Pré-F0)

**Files:** modificar `services/backtest/engine.py`; criar `tests/test_backtest_engine_characterization.py`. Não mudar comportamento.

- [ ] Caracterização primeiro: testes que executam `BacktestEngine.run` com barras sintéticas e `services.backtest.engine.mt5` monkeypatchado (`symbol_info` fixo com `trade_tick_value>0`, `volume_min`, `volume_step`), sem depender de sessão MT5. Fixar o comportamento atual do loop, dos 4 ramos de entrada e de `_check_exit_conditions` (a política TP-antes-de-SL do B4 é caracterizada como está — só muda na F2).
- [ ] Refactor mínimo: `run(..., bars=None, bars_provider=None)`; sem `bars`, o caminho MT5 atual é preservado. `_get_historical_data` continua responsável pelo ramo `FAKE_DATA`.
- [ ] `py -3.14 -m pytest tests/test_backtest_engine_characterization.py -q` verde; suíte completa sem regressão frente ao baseline G1.
- Commit, se autorizado: `refactor(backtest): inject bars into BacktestEngine (ADR-1)`.

### F0′ — Contrato em código

**Files:** criar `services/backtest_contract.py` (módulo puro, fora do pacote `services/backtest/` — o `__init__.py` dele importa `facade → engine → MetaTrader5`, e a API não pode importar MT5); modificar `services/dema_supertrend_indicators.py`, `services/dema_supertrend_tracker.py`, `services/backtest/engine.py` (só o caminho de erro); criar `tests/test_backtest_contract.py`, `tests/test_dst_timeframe_key.py`, `tests/test_tracker_timeframe_normalize.py`, `tests/test_backtest_engine_error_path.py`.
**Ordem (fonte de verdade):** o toque no caminho de erro do engine aqui é posterior ao G4 (ADR-1) e restrito ao ponto de uso B1/N9; o fix completo do engine fica na F2. Não é exceção à regra "contrato antes do engine órfão" — é a sua aplicação.

**Interfaces (proposta, fechar no G3):** `normalize_timeframe(value: str | int) -> str`; `classify_trades(trades: list[dict], *, unit: str) -> CanonicalStats` com `pf_state`, `closed_trades`, `open_trades`, `breakeven`, `unrated`, `forced_end`, `win_rate` (fração, nulo se denominador zero); `failed_run(code: str, message: str) -> dict` e `empty_run(...) -> dict` para status/erro estruturados (§5.7). `run_backtest` do DST ganha `timeframe: str = ""` e passa a compor `key = symbol|timeframe|direction` (vazio ⇒ `symbol|direction`, compatível); o tracker normaliza `(t.get('timeframe') or '').strip().upper()` na leitura do ranking (N10), sem reescrever trades persistidos.

- [ ] Escrever a tabela de verdade das métricas (§8, linha 1): `[10,-5,0]`, `[10,20]`, `[0,0]`, `[]`, só BE, trade sem SL (UNRATED, N6), END (`forced_end`), trade aberto. Esperar RED.
- [ ] Escrever teste do caminho de erro: com ADR-1, `symbol_info=None` ⇒ run `failed` com `error={code,message}`, sem `TypeError` (B1/N9 no ponto de uso; a máquina de status completa do engine fica para a F2). Esperar RED.
- [ ] Escrever testes DST: chave com timeframe presente; `timeframe=""` preserva a chave legada; `test_backtest_stats_are_consistent` continua válido (não fixa formato de chave). Esperar RED.
- [ ] Escrever teste do tracker: trade sem `timeframe` não produz chave com campo vazio (N10). Esperar RED.
- [ ] Implementar `services/backtest_contract.py` (puro: zero import de MetaTrader5 — verificação no teste com `sys.modules`), a chave com timeframe no DST, a normalização no tracker e o caminho de erro estruturado no engine.
- [ ] `py -3.14 -m pytest tests/test_backtest_contract.py tests/test_dst_timeframe_key.py tests/test_tracker_timeframe_normalize.py tests/test_backtest_engine_error_path.py tests/test_dema_supertrend.py tests/test_dema_supertrend_tracker.py tests/test_persisted_backtests.py -q` — zero falhas; suíte completa sem regressão frente ao baseline.
- Atende os critérios 4, 6, 7, 8 (e 5 no nível de contrato).
- Commit, se autorizado: `feat(backtest): canonical metrics contract, DST timeframe key, structured errors`.

### F1 — Fatia vertical DST + KST

**Files:** criar `services/backtest_adapters.py` (puro; importa `backtest_contract`, `dema_supertrend_indicators`, `kalman_supertrend_indicators` — nenhum importa MT5, verificado); modificar `services/storage/sqlite_store.py` (migration 17 + CRUD do índice); modificar `api/main.py`; UI em `src/pages/Strategies.jsx` ou novo `src/pages/StrategyBacktest.jsx` (decidir na execução; extrair lógica pura comparável para `src/` + `node --test`); criar `tests/test_backtest_adapters.py`, `tests/test_backtest_runs_persistence.py`, `tests/test_backtest_api.py`.

**Interfaces:** `run_dst_backtest(bars, *, symbol, timeframe, params, execution, costs) -> envelope` e `run_kst_backtest(...) -> envelope`, ambos com `native_stats` (dict original do motor, ADR-5), `canonical_stats` (via `classify_trades`), `unit` (`"R"` nos dois motores), `ranking_key` = `strategy|symbol|timeframe|direction`, `source` (`cache|fake|mt5`), `versions` (engine/estratégia/adapter), `input_hash`, `data_quality`, `costs` (obrigatórios, zero permitido). Migration 17: tabela `backtest_runs` (run_id PK, strategy, symbol, timeframe, status, unit, input_hash, created_at, colunas-resumo de stats, payload JSON) com índice `(strategy, symbol, timeframe, created_at)` — precedente: migration 16 (`ict_vp_runs` + índice único parcial). Snapshot de barras deduplicado: `backtest_bars_snapshot:{input_hash}` gravado uma vez; o payload do run referencia o hash (N12). Runs antigos com `input_bars` inline continuam legíveis.

- [ ] Escrever testes dos adapters RED: DST e KST sobre as mesmas barras sintéticas ⇒ `native_stats` idêntico ao retorno direto do motor; `canonical_stats` derivado pela tabela de verdade; KST `tp1_reached → WIN` preservado no nativo e classificado pelo sinal do resultado no canônico com `kst_tp1_win` (ADR-5); `ranking_key` com timeframe.
- [ ] Escrever testes de persistência RED: mesmo input + mesmo snapshot ⇒ envelopes idênticos (critério 1); dois runs com barras idênticas gravam um único snapshot (dedup); runs listáveis após "reinício" (nova instância de `SQLiteStore`, critério 10); paginação e filtros por estratégia/símbolo/timeframe.
- [ ] Escrever testes de API RED: `POST /api/backtest/run` (strategy=dst|kst) síncrono (ADR-3) com teto de 5000 barras; `GET /api/backtest/{run_id}`; `GET /api/backtest/runs?strategy=&symbol=&timeframe=&limit=&offset=`; erro ⇒ run `failed` persistido, nunca 500 com linha de zeros; **alias** `GET /api/dema-supertrend/backtest` sem regressão mantendo `result.stats`, `result.trades` e `run_id` (contrato de compatibilidade — `Strategies.jsx` hoje consome `stats`/`trades` e ainda não exibe `run_id`, §10-O7); a resposta não pode exigir import de MT5 no processo da API.
- [ ] Implementar adapters, migration 17, CRUD do índice e as três rotas + alias.
- [ ] Comparação canônico vs nativo com tolerância e unidade explícitas registradas no run (critério 12): DST nativo é inteiro em R; conferir `win_rate`/`expectancy_r` nativos (denominador `closed`) contra o canônico (denominador `wins+losses`) e documentar a diferença no envelope, não "corrigir" o motor.
- [ ] UI: seletor DST/KST, histórico de runs (tabela paginada com filtro) e comparador de 2 runs lado a lado (stats + diferenças). Sem matriz ainda. `npm run build` sem erro; teste `node --test` para o módulo puro extraído.
- [ ] Suíte completa sem regressão.
- Atende os critérios 1, 10, 11, 12, 13.
- Commit, se autorizado: `feat(backtest): DST+KST vertical slice — persisted runs, generic API, history UI`.

### F2 — Engine genérico (condicional)

**Entrada obrigatória:** gate de causalidade rodado nas 8 classes testáveis (9 nomes no registry; `IVRScalpStrategy` é shim deprecated capturado por `if "IVR" in name` e fica fora do gate — N7), com resultado por classe (causal, não causal, não testável). Contagem canônica: 9 nomes / 8 classes; fechar no G3.

**Files:** criar `services/backtest/causality.py` (recebe instâncias de estratégia; roda fora do processo da API), `tests/test_backtest_causality_gate.py`, `tests/test_backtest_engine_fixes.py`, `tests/test_smt_swings.py`; modificar `services/backtest/engine.py` (B1 completo, B2, B4, B6, B7, B10, B11, N3, N4, N5), `services/backtest/data_validator.py` (B6/N8), `services/backtest/metrics.py` (B3/N9 para o legado), `services/strategy_factory.py` (N7 + flag `certified`), `services/smart_money_automation/strategy_smt_divergence.py` (N1/N2).

- [ ] **Gate de causalidade primeiro.** Instância nova por chamada; sinal em `i` com histórico truncado vs completo igual; subamostragem de índices (custo O(n²)); casos próximos ao fim da série. Teste nas 9 estratégias com barras sintéticas (injeção ADR-1). Nenhum resultado tratado como causal sem o teste.
- [ ] N1: `rolling(center=True)` da SMT (`strategy_smt_divergence.py:176-185,394-401`) vira cálculo causal (janela só com passado).
- [ ] N2: `swing_low` usa `.min()` (`strategy_smt_divergence.py:182-185`); fixture de vale óbvio (§8).
- [ ] B2 + §5.6: loop começa em `max(50, analysis_start_idx)`; warmup separado da contabilidade; posição aberta antes de `from` descartada; trade no fim fica `open` com PnL a mercado em campo separado. Teste: warmup com sinal forçado ⇒ zero trades contabilizados.
- [ ] B4 + §5.2: política única SL-vence no empate TP/SL; gap de abertura preenche em `min(open, SL)` (long) / `max(open, SL)` (short) com `gap=True`; separação explícita entre saídas de preço (intrabar) e saídas de sinal (close) nos 4 ramos (N5); StandardSMC-only-close documentado como semântica do ramo. Testes: barra com TP e SL ⇒ SL vence; gap long com `open=90`, `SL=100` ⇒ fill em 90.
- [ ] N3: no ramo não-MTF, gestão da posição aberta antes do `continue` por falha de SMC (`engine.py:422-429`; laudo BT-03 delimita o defeito à trilha não-MTF — manter o teste MTF do laudo como contrato de não regressão).
- [ ] N4: fechamento `END` atualiza equity/drawdown e vira `forced_end` fora das estatísticas canônicas.
- [ ] B6: `validate_backtest_data` integrado ao `run` com calendário por classe de ativo (N8: forex 5/7 vs cripto 24/7) e limites configuráveis; `data_quality` anexado ao run.
- [ ] B7 + §5.9: cache por instância/run com chave (estratégia, versão, parâmetros, símbolo, tf, período, hash de dados, versões); `_backtest_states` por run. Testes: `end=T1` seguido de `end=T2>T1`; duas instâncias com parâmetros diferentes.
- [ ] B10: oráculo `order_calc_profit` ou fixtures por instrumento; registrar moeda, taxa e fonte; sem fallback silencioso (laudo BT-04: decisão por ativo/broker — não remover a conversão genericamente).
- [ ] B11: `dropna` que esvazia o df vira erro estruturado, não resultado vazio (§8).
- [ ] B1 completo: `BacktestResult`/status alinhados ao contrato; `create_empty_result` com `status=succeeded` só para «0 trades legítimo» (N9).
- [ ] N7: factory usa casamento exato por classe (não substring `"IVR"`); scalp deprecated fora do registro de backtest; flag `certified` nos metadados (ADR-6). **Nota verificada (§10-O3):** `services/strategy_factory.py` carrega `MetaTrader5` por import transitivo (`smart_money_automation/__init__` → `services.backtest.engine`; `strategy_ivr.py:24`) e `api/main.py` é auditado sem MT5 por `tests/test_bridge_contract.py:70-80`. Resolver a exposição dos metadados sem puxar MT5 para a API (módulo puro de metadados ou import lazy) antes de qualquer rota consumir o factory.
- [ ] Certificação por estratégia: causal + testes + `certified` no factory; só certificadas aparecem na UI.
- [ ] Comparação em R exige stop; sem stop, a estratégia é ranqueada à parte, em moeda.
- [ ] **Decidir ADR-2** (manter ou aposentar o engine MT5) com o resultado do gate e a contagem de ramos sobreviventes; registrar a decisão neste plano.
- Atende os critérios 2, 3, 9, 15.
- Commit, se autorizado: `fix(backtest): engine corrections after causality gate`.

### F3 — Matriz de adesão e paridade live

**Files:** modificar `api/main.py` (endpoint derivado da matriz/adoção), UI (matriz); criar serviço de shadow/replay bar a bar + relatório de divergência; testes correspondentes.

- [ ] Matriz derivada do índice (ADOção calculada na leitura, ADR-4), com n, unidade, janela e qualidade por célula; células só comparam runs de mesma janela/snapshot e mesma unidade (§5.8); sem destaque «melhor» abaixo de `N_min` (§9). R e moeda nunca misturados (critério 16).
- [ ] Shadow/replay bar a bar: sinal live vs backtest com relatório de divergência (chave `symbol|timeframe|direction` compatível com o ledger do tracker por agregação).
- Atende os critérios 16 e completa a adesão visível do objetivo.

### F4 — Batch e otimização

- [ ] `run_matrix(strategies[], symbols[], timeframes[])` **serializado** (`copy_rates_range` é global ao processo e não há single-flight), com limite de combinações, cancelamento e resultados parciais.
- [ ] Execução assíncrona entra aqui, com job manager novo (ADR-3). Precedentes no repo: bridge worker-only (`submit_command`/`read_result`) serve ações do worker, não da API — por isso o MVP síncrono.
- [ ] Grid search só em estratégias certificadas e depois da paridade (F3), com limites e reprodutibilidade (critério 14).
- [ ] Validação fora da amostra no ranking de otimização (adição da revisão v2, não vinda das revisões da v1), para não otimizar ruído.

## 7. Critérios de aceitação

| # | Critério | Fase |
| --- | --- | --- |
| 1 | Mesmo input normalizado e mesmo snapshot dão o mesmo resultado | F1 |
| 2 | Desempate TP/SL e gap determinísticos e testados | F2 |
| 3 | Warmup separado do período contabilizado | F2 |
| 4 | Trades de fronteira com comportamento documentado e testado | F0′ |
| 5 | Custos, slippage, gaps e conversão cambial no contrato | F0′ / F2 |
| 6 | W, L e BE conforme a semântica; nativo preservado | F0′ |
| 7 | Sem `gross_loss = 1` artificial | F0′ |
| 8 | Erro vira falha estruturada, sem novo `TypeError` | F0′ |
| 9 | Cache invalida quando parâmetros, dados ou versões mudam | F2 |
| 10 | Runs listados, paginados, filtrados e recuperados após reinício | F1 |
| 11 | Versões de engine, estratégia e adapter registradas | F1 |
| 12 | DST e KST conferidos contra os motores nativos | F1 |
| 13 | Modo síncrono ou assíncrono decidido antes da API | ADR-3 |
| 14 | Batch e otimização com limites e reprodutibilidade | F4 |
| 15 | Causalidade comprovada por estratégia antes da certificação | F2 |
| 16 | R e moeda nunca misturados em ranking | F3 |

## 8. Testes obrigatórios (em `tests/`)

Nenhum teste novo em `services/` (pytest.ini não coleta lá — lição da v1). Mapeamento por fase:

- Tabela de verdade das métricas: `[10,-5,0]`, `[10,20]`, `[0,0]`, `[]`, só BE, trade sem SL, END, trade aberto. → F0′
- Erro com `symbol_info=None`: run `failed`, sem `TypeError`. → F0′ (com ADR-1)
- Warmup com sinal forçado: zero trades contabilizados. → F2
- Barra com TP e SL: SL vence. Gap long com `open=90` e `SL=100`: fill em 90. → F2
- Causalidade: sinal em `i` igual com histórico truncado e completo, nas 8 classes testáveis (9 nomes; scalp deprecated fora — N7). → F2 (gate de entrada)
- `swing_low` com fixture de vale óbvio. → F2
- Cache: `end=T1` seguido de `end=T2>T1`; duas instâncias com parâmetros diferentes. → F2
- `FAKE_DATA` com `dropna` vazio vira erro, não resultado vazio. → F2
- Alias DST sem regressão; persistência e listagem após reinício; canônico vs nativo. → F1

## 9. Pendências e riscos

Não medido ou não decidido:

- `N_min` da matriz, tolerância de BE e política de TP em gap favorável.
- Definição de Sharpe.
- Contagem e tamanho médio de `backtest_run:*`.
- Watchlist e moeda de lucro por símbolo; risco de dupla conversão (BT-04, parcial).
- N efetivo e janela real de barras por símbolo em DST e KST (medido em 2026-12-08: o cache mantém `max(2000, ICT_BARS*2)` = 2000 barras por timeframe não-M15 e até `ICT_VP_BARS_KEEP=10000` em M15; a rota DST aceita até 5000 mas o cache pode ter menos — pedido de 5000 em H1 volta ~2000).
- Tempo e memória com 1.5k, 5k e 20k barras.
- Resultado da suíte completa (baseline) — fecha no G1.
- Gate de causalidade nas 8 classes testáveis (9 nomes; scalp deprecated fora — N7): nenhuma está certificada hoje.

Riscos:

- Construir a matriz sobre janelas ou unidades diferentes dá aparência de comparabilidade sem equivalência.
- Corrigir o engine antes do ADR-2 pode consumir esforço em código que será aposentado.
- O working tree está sujo (75 arquivos no v2; 76 medidos em 2026-12-08); sem baseline, falhas de suíte não têm causa clara.

## 10. Observações de verificação (2026-12-08, HEAD `7c518b8`)

Registro do planejador; não altera decisões do revisor — alimenta G2/G3.

- **O1. Referências.** Todas as citações `arquivo:linha` da §3 foram confirmadas por leitura direta. N1/N2 moram em `services/smart_money_automation/strategy_smt_divergence.py` (o caminho `services/strategies/` da v1 não existe). O mecanismo do N6 está em `dema_supertrend_indicators.py:289` (`stop_loss=point.up or close` em `:298/:301` pode zerar o risco) e `kalman_supertrend_indicators.py:845`; o tratamento canônico (UNRATED via `r_reason`) é F0′; a guarda de stop do lado errado no motor é DST-01 do laudo e não faz parte do escopo v2.
- **O2. Coluna BT — aplicada nesta v2; G2 congela.** Correções aplicadas na §3.1: B2→BT-01; B6/B8/B9/B11/B12→sem BT; B7→BT-08; B10→BT-04. Racional: BT-06 é equity/Sharpe, BT-07 é `min_confluence_score`/contadores, BT-09 é volume, BT-10 é ausência de testes, BT-03 é o N3 (trilha não-MTF). O laudo prevalece como evidência; divergência residual resolve-se no G2.
- **O3. Fronteira MT5 × ADR-6.** `services.strategy_factory` puxa `MetaTrader5` por import transitivo (verificado com `sys.modules`); `api.main` não puxa e há guarda por AST em `tests/test_bridge_contract.py:70-80` (sobre `api/main.py` sozinho). A rota nova (`/api/backtest/*`) e a UI (ADR-6) devem consumir só módulos puros — por isso `backtest_contract.py` e `backtest_adapters.py` ficam fora do pacote `services/backtest/`. O mesmo vale para o factory: metadados puros ou import lazy, decidido no G3/F2.
- **O4. Órfão confirmado.** `BacktestService|BacktestEngine` sem chamador em `api/`, `services/`, `tests/` (só `legacy/streamlit-dashboard/app.py:130` e o re-export em `smart_money_automation/__init__.py`); `validate_backtest_data` sem chamador; `backtest_report_service` sem chamador.
- **O5. Lacunas do laudo fora de B/N.** DST-01 (stop do lado errado +1R), DST-02 (`expectancy_r` ausente nos buckets), DST-04 (sem custos, já divulgado na UI `Strategies.jsx:323`), REP-01, CAL-01/02 não aparecem em B1–B12/N1–N12. O G2 precisa declará-los dentro ou fora do escopo; DST-02 em particular colide com o objetivo de «números comparáveis» se a matriz DST usar os buckets nativos.
- **O6. Estado da suíte e da árvore.** 1514 testes coletados (`py -3.14 -m pytest --collect-only`, 17,7 s); 65 testes DST/tracker/board/persisted passam em 21 s; árvore 38 `M` + 38 `??`.
- **O7. `run_id` na UI.** `Strategies.jsx` consome `bt.stats` e `bt.trades` e não exibe `run_id` hoje; o contrato de compatibilidade do alias (F1) mantém o campo na resposta e a UI passa a mostrá-lo no histórico.
- **O8. Precedentes de persistência.** Migration 16 (`ict_vp_runs`, índice único parcial de um run ativo) é o molde da migration 17 do ADR-4; o KV (`kv` get/set, `sqlite_store.py:2042-2048`) confirma o N12.
- **O9. Contagem canônica (resolvida nesta revisão).** Padrão vigente: **9 nomes / 8 classes testáveis** (N7 — `IVRScalpStrategy` é shim deprecated). F2, §8 e §9 já usam esse padrão; G3 apenas registra o fechamento.
- **O10. `py -3.14`.** Launcher tem 3.15 default e 3.14 instalado; README e planos usam `py -3.14 -m pytest`. Usar sempre `py -3.14`.

---

Gerado para execução fase a fase. Nenhum fix aplicado neste documento; a aprovação condicional do v2 vale com os gates G1–G4 antes da F0′.
