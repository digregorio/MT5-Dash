# Implementation Plan Revisado — MetaTrader Dash & EdgeFinder Clone

> **Data:** 2026-09-27 · **Worktree:** `C:\Users\User\.codex\worktrees\7b1e\MetaTrader Dash` · **Base:** `docs/AUDIT_AND_IMPLEMENTATION_PLAN.md` (2026-09-27) + `docs/EVOLUTION_PLAN_ICT_SMC.md` + `edgefinder-clone/implementation_plan.md` + `edgefinder-clone/docs/PAGES_PARITY_REPORT.md`
> **Natureza desta revisão:** confrontar cada achado da auditoria com o código **real** do worktree (leitura linha-a-linha via subagentes), reclassificar severidades, dar como feito o já corrigido (D0/D1-final e parciais do EdgeFinder), e produzir um plano executável só com o que resta.

---

## 1. Sumário executivo

**Dash (MT5):** 9 de 11 achados P0/P1 da auditoria original estão **corrigidos no código** (D0 worker resiliente + last-good, D1 dual-queue bulk, calendário desacoplado, ICT com gates, automação observável, ciclo operacional). O trabalho restante é acabamento P2/P3 e endurecimento de testes — ver Fase R1.

**EdgeFinder (research read-only):** store com 66×2600 bars, catálogo completo, contratos versionados e páginas paritárias (32 snapshots → 32 rotas). Dos 12 bugs listados, 1 foi totalmente corrigido (E-B4 quality por score), 5 foram mitigados (E-B1/B3/B7/B10/B11) e 6 seguem pendentes em severidade Baixa–Média — ver Fase R2.

**Ordem recomendada:** `R1 (Dash acabamento) → R2 (EdgeFinder pendências) → R3 (polimento transversal)`. Nenhuma fase bloqueia o uso atual do sistema; todas têm critério de aceite e testes.

---

## 2. Revisão dos achados — o que muda vs. a auditoria original

### 2.1 Dash — reclassificação

| ID | Achado original | Status no worktree | Evidência (linhas reais) | Ação neste plano |
|----|-----------------|---------------------|---------------------------|------------------|
| **D-P0-1** | Worker sai em `MT5_UNAVAILABLE` (`operational_worker.py:81-85`) | **FEITO** | `operational_runtime.py:175-181` publica `MT5_UNAVAILABLE` e segue vivo; `operational_worker.py:142-150` `D0: worker never exits` + watchdog | — (validar em CI) |
| **D-P0-2** | Poll não publica em falha → stale 5s | **FEITO** | `operational_runtime.py:209-230` publica em `except`; `301-325` publica `DEGRADED` com last-good; `api/main.py:81-104` `_worker_snapshot_resilient` serve last-good | — |
| **D-P0-3** | `loadSlow` fail-fast apaga dados MT5-free | **FEITO** | `src/main.jsx:5` `allSettled` + `if(s) setData(s)`; `api/main.py:169-184` MT5-free nunca 503 | — |
| **D-P0-4** | Contenção MT5Owner: ICT bulk bloqueia safety/poll | **FEITO (D1-final)** | `mt5_service.py:42-50,86-103` dual queues high/bulk; `operational_runtime.py:446-483,502-526` bulk com budget; `api/main.py` calendar/ICT via bulk | — |
| **D-P0-5** | `worker_ready()` exige `MONITORING` estrito | **FEITO** | `services/ict/alert_worker.py:181-193` aceita `DEGRADED/MT5_UNAVAILABLE` se `worker_alive`; `ticks_fresh()` isolado p/ `PRICE_*` | — |
| **D-P0-6** | Boot frágil bat/vite | **FEITO** | `run_dashboard.bat:11-47` guard + espera até 60s + health; `vite.config.js:10-13` HMR ativo | — |
| **A2** | ICT pesos 110, gates frouxos, `bias None` silencioso | **PARCIAL** | `engine.py:51-62` ainda soma 110, mas `399-527` gates duros + `suppressed_by_news` + `displacement+FVG` p/ ≥75 + `bias_state needs_htf`; `IctAlerts.jsx:108-114` tiers A+/A/watch | **R1.1** normalizar pesos p/ 100 |
| **A3** | Calendário acoplado ao loop 60s, TTL 24h, fuso triplo | **FEITO** | `economic_calendar_service.py:506-544` TTL 168h + backoff + `ensure_fresh_async` non-blocking; `jobs/calendar_refresh.py:72-83` job dedicado; `api/main.py:523-535` auto-refresh | — |
| **A4** | Automação esconde estado (`triggered_*` etc.) | **FEITO** | `operational_runtime.py:541-570` snapshot estendido; `api/main.py:341-352` + `src/main.jsx:8-81` observável | **R1.2** só polimento |
| **A5** | Analytics dedupe/debounce/paginação | **FEITO** | `api/main.py:243-281` dedupe por `(account_key, position_id, exit_time[:16])` + paginação; `Analysis.jsx:18-30` debounce 400ms + AbortController | — |
| — | Blinking + automação revertia + gráfico eterno | **FEITO (Round 3)** | `docs/ROUND3_FIXES.md`: `stable` com histerese, `Automations` dirty-guard + verify pós-save, `operation_cycle.json` + `GET /api/history?cycle=true` | — |

**Conclusão Dash:** nenhum P0 aberto. Resta 1 débito P2 (pesos ICT) + acabamentos P3.

### 2.2 EdgeFinder — reclassificação

| ID | Achado original | Status | Evidência | Ação neste plano |
|----|-----------------|--------|-----------|------------------|
| **E-B1** | PCR fixture contamina live | **FEITO (mitigado)** | `api/options_service.py:254-281` guard `if _adapter() is None: return` antes de `load_pcr_series` | **R2.1** reforçar com `allow_fixture_override=false` em testes |
| **E-B2** | Tolerância teste < round | **PENDENTE Baixa** | `options_service.py` `round(...,4)` vs `test_phase7_options_scorecard.py:42` `rel=1e-4` | **R2.1** fix `abs<=5e-5` |
| **E-B3** | `/api/top-setups` timeout >90s live | **PARCIAL** | `api/main.py:915-919` paginação + `scorecard_service.py:2618-2677` cache 1h; sem pré-agregação pelo `refresh_worker`, cold 66 ainda caro | **R2.2** |
| **E-B4** | `context.v1.json status:live` com 100% fixture | **FEITO** | `jobs/export_contracts.py:95-137` deriva `fixture/mixed/live` por qualidade real | — |
| **E-B5/B8** | Health×página discordam / seasonality só XAUUSD | **PENDENTE Baixa** | `api/main.py:320-321` `DEFAULT_SYMBOL` único; per-page já tem `status` próprio | **R2.2** |
| **E-B6** | COT persist sem `_atomic_write_json` | **PENDENTE Média** | `jobs/persist_daily.py:118-166` `write_text` direto vs `export_contracts.py:43-55` atômico | **R2.3** |
| **E-B7** | RateLimiter dorme na thread | **PARCIAL** | `twelvedata.py:33-63` + `market_data_service.py:84-117` já non-blocking; `providers/options_provider.py:35-51` ainda bloqueia | **R2.2** |
| **E-B9** | FX `_apply_macro_direction` quebrou ouro/FX | **FEITO (complexo)** | `scorecard_service.py:1146-1378` isolado por `is_fx_pair` + `fx_rule` | — (manter) |
| **E-B10** | Yahoo PCR 12 expirations sequenciais | **PARCIAL** | `config.py:161,165,168` 12→4/1 mas ainda sequencial (`options_provider.py:365-376`) | **R2.2** |
| **E-B11** | Carry vol placeholder | **PARCIAL** | `enrichment_service.py:769-838` vol real via `_realized_vol_annualized`; rates ainda fixture rotulado | — (rotulado é correto) |
| **E-B12** | Overview serve stale como live | **FEITO** | `market_data_service.py:213-276` `stale` explícito; `api/main.py:481-497` `cached_snapshot` first | — |

**Conclusão EdgeFinder:** 4 feitos, 4 parciais de baixo custo, 3 pendentes Baixa/Média. Nenhum bloqueia `npm run build` nem `pytest` em clone limpo (E-B1 só afeta máquina com store live pré-existente).

---

## 3. Plano revisado — só o que resta

> Princípios herdados: estabilidade > feature; degradar com last-good, nunca apagar; MT5-free nunca 503; rotular `quality` sempre; nenhuma página nova sem fonte.

### Fase R1 — Dash: acabamento P2/P3 (1–2 dias)

**R1.1 — ICT pesos somam 100 (P2, 2h)**
- `services/ict/engine.py:51-62` normalizar `weights` para soma 100 (ex.: `bias 20, sweep 20, displacement+fvg 20, ote 15, killzone 10, session 10, no_high_impact 5` — ou remover `no_high_impact` como bônus e mantê-lo só como veto `suppressed`). Ajustar `MIN_SETUP_SCORE` Tier B (55) proporcionalmente. Atualizar `tests/test_ict_engine.py` golden.
- **Aceite:** `sum(weights.values()) == 100`; `pytest -k ict` verde; nenhum setup muda de tier apenas por arredondamento.

**R1.2 — Automação: validação pré-armar mais visível (P3, 4h)**
- Expor `POST /api/automation/validate` já existente no banner `ALLOW_COMMANDS=false` com tooltip (já em `Automations`), e garantir que `validate_sl_tp_settings` bloqueie armar com SL/TP inválidos **antes** do `confirm`. Adicionar 1 teste `test_validate_blocks_bad_arm`.
- **Aceite:** armar com SL invalido retorna 422 antes de qualquer `window.confirm`.

**R1.3 — Testes de regressão D0/D1 (P2, 3h)**
- Novos testes isolados (sem MT5): `test_worker_publishes_when_mt5_down`, `test_api_mt5free_never_503`, `test_bulk_never_blocks_safety`, `test_calendar_no_mt5_in_hot_loop`. Rodar `pytest tests -q` na raiz (isola `edgefinder-clone` via `pytest.ini`).
- **Aceite:** 4 testes verdes; `git diff --check` limpo.

---

### Fase R2 — EdgeFinder: pendências reais (2–3 dias)

**R2.1 — Reprodutibilidade PCR (P1, 3h) — concluído nos testes disponíveis**
- `api/options_service.py:254-281` adicionar flag `allow_fixture_override` (default `false` quando `OPTIONS_API_KEY is None` ou em `conftest.py`) para não sobrescrever calibração com `pcr_history` em modo fixture/teste.
- `tests/test_phase7_options_scorecard.py:42` trocar `rel=1e-4` por `abs=5e-5` ou comparar contra `round(put/call,4)` (já correto em `test_phase7b_live_options.py:182`).
- `conftest.py` opcional: `monkeypatch` em `history_store.load_pcr_series -> []` nos testes PCR (alternativa: `tmp_path` para store — ver §6 de `PAGES_PARITY_REPORT`).
- **Validação:** guards live/fixture e arredondamento foram verificados; suíte direcionada de opções passou (119 testes R2 relacionados). A suíte completa ainda sinaliza ausência do release store CPI local, que não pertence ao PCR.

**R2.2 — Performance & Rate limiting (P2, 1 dia) — parcial**
- `/api/top-setups`: (a) pré-agregar no `jobs/refresh_worker.py:129-137` (warmup) além do on-request; (b) responder parcial `partial:true + missing[]` se exceder 50s; manter paginação `?symbols=` + `limit/offset` já existente.
- `providers/options_provider.py:35-51` adicionar `blocking=False` ao limiter de options (como em `twelvedata.py:58-60`) e `Retry-After` sem `time.sleep` na thread do request; paralelizar 4 expirations Yahoo com `ThreadPoolExecutor` (ou reduzir para 1 quando `OPTIONS_PCR_EXPIRATIONS=1`).
- `api/main.py:318-344` `/health` aceitar `?symbols=XAUUSD,EURUSD,...` e reportar `seasonality:{symbol:live|fixture|missing}` (resolve E-B5/B8).
- **Implementado:** limiter de options não bloqueia a thread e `/health?symbols=...` expõe estado de seasonality por símbolo. Pré-agregação/warmup e medição live <10s ainda precisam de validação em ambiente com provider.

**R2.3 — Atomicidade COT (P2, 1h) — implementado, falta teste de falha**
- `jobs/persist_daily.py:157` trocar `path.write_text` por `_atomic_write_json` (mesmo helper de `jobs/export_contracts.py:43-55` / `data/history.py:36-49`).
- **Implementado:** escrita COT usa arquivo temporário + `fsync` + `os.replace`; falta adicionar/executar o teste que injeta `OSError` no ponto de replace.

**R2.4 — Paridade NAV/rotas (P3, 4h) — só com fonte existente**
- Reconstruir `NAV_TREE` 14 grupos/44 itens em `src/main.jsx` (já iniciado: `NAV_TREE` acordeão); faltam: `CA/NZ/CH heatmap` (estender `REGION_CATALOG` + séries), `Manufacturing PMI / Retail Sales / Consumer Confidence / Balance of Trade` (expor `releases/` já em disco), `Real Yield Curve` (DGS10/DGS2/T10YIE já em FRED). Manter alias redirects. Sem inventar dado: sem fonte → `sem fonte` declarado.
- **Aceite:** 0 404 nas 44 rotas (ou "sem fonte" explícito); `docs/PARITY_AFTER.md` com screenshots lado-a-lado (opcional).

---

### Fase R3 — Transversal: docs, contratos, QA (contínuo, 0,5 dia)

- `shared-contracts/*.v1.json` já versionados; manter `zones.v1.json` separado (Dash→fora); `CONTRACTS_REFRESH_MINUTES=15` com alerta se >6h (Dash UI "EdgeFinder desatualizado" já em `Context.jsx`).
- Arquivar `edgefinder-clone/Datasources/` (scrapers TradingView/Finviz) — boundary licenciado, não plugar.
- CI: `pytest -q` isolado por repo (`pytest.ini` já isola); `npm run build` + `_audit.cjs` overflow no pipeline.
- Ordem final: **R1 → R2.1 → R2.2/R2.3 ∥ R2.4 → R3**. R2.1 desbloqueia reprodutibilidade; R2.2 dá cobertura total multi-ativo.

---

## 4. Mapa de arquivos a tocar (só o restante)

**Dash:** `services/ict/engine.py`, `services/ict/alert_worker.py`, `api/main.py`, `src/main.jsx`, `tests/test_ict_engine.py`, novos `tests/test_worker_resilience.py`.
**EdgeFinder:** `api/main.py`, `api/options_service.py`, `api/scorecard_service.py`, `providers/options_provider.py`, `providers/twelvedata.py`, `jobs/persist_daily.py`, `jobs/refresh_worker.py`, `jobs/export_contracts.py`, `src/main.jsx`, `conftest.py`, `tests/test_phase7_options_scorecard.py`.

---

## 5. Critérios globais de done (revisados)

1. MT5 down → Dash degradado com last-good, nunca vazio. ✅ já atendido — validar em R1.3
2. Calendário sem chamada MT5 em loop, com `fetched_at`. ✅ já atendido
3. Setup ICT ≥75 só com todos gates + breakdown visível. ✅ já atendido — R1.1 só normaliza soma
4. Automação com estados e log auditável. ✅ já atendido — R1.2 polimento
5. EdgeFinder: 66 ativos navegáveis, top-setups <10s, 0 dado inventado, contratos com `quality` por score. Parcial — R2.2 fecha.
6. Suíte reprodutível com store live pré-existente. Pendente — R2.1 fecha.

---

## 6. Apêndice — o que foi deliberadamente retirado do plano original

As Fases **D0, D1, D2-backend, D3, D4, E0, E1-parcial** do `AUDIT_AND_IMPLEMENTATION_PLAN.md` já estão implementadas no worktree e foram removidas deste plano revisado para não duplicar trabalho. Referências de validação: `docs/ROUND3_FIXES.md`, `docs/EVOLUTION_PLAN_ICT_SMC.md §7.1`, `PAGES_PARITY_REPORT §5–7`. Manter este apêndice como trilha de auditoria.
