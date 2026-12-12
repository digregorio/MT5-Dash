# Auditoria histórica + plano arquivado — MetaTrader Dash & Edgefinder-clone

> **Reconciliação (2026-12-10):** `historical`. Não executar como backlog nem usar suas contagens/caminhos como estado atual. Consulte [STATUS](../STATUS.md), [DECISIONS](../DECISIONS.md) e [FONTE OFICIAL](../OFFICIAL_SOURCE_OF_TRUTH.md).
**Data:** 2026-09-27 · **Escopo:** `D:\Downloads\MetaTrader Dash` (Dash) + `edgefinder-clone/` (secundário) · **Tipo:** conceitual + arquitetural + UI/UX, não apenas micro-ajustes

> Documento histórico. Não é a arquitetura operacional atual e não deve ser usado como fonte de execução ou validação financeira.

> Leitura validada em código: `services/operational_worker.py`, `services/operational_runtime.py`, `services/operational_bridge.py`, `services/mt5_service.py`, `api/main.py`, `src/main.jsx`, `src/pages/IctAlerts.jsx`, `src/pages/Analysis.jsx`, `services/ict/engine.py`, `services/ict/alert_worker.py`, `services/economic_calendar_service.py`, `services/trade_automation.py`, `edgefinder-clone/api/*`, `providers/*`, `jobs/*`, `pages/*.html` (32), `prints/` (~291 PNGs).

---

## PARTE A — AUDITORIA METATRADER DASH

### A0. Arquitetura atual (como está)

```
MT5 Terminal ──(único dono)── services/operational_worker.py
  OperationalRuntime + MT5Owner(single queue) → snapshot.json atômico (1s) via OperationalBridge
    ├─ api/main.py (bridge-only, nunca importa MT5) → lê snapshot / enfileira comandos
    ├─ services/ict/alert_worker.py (GET_RATES/GET_TICKS via bridge) → SQLite → API/UI
    └─ React+Vite src/main.jsx → /health (1.5s) + /api/snapshot+journal+alerts+watchlist+calendar+history (10s)
```

Pontos positivos a preservar: worker único dono com lock `worker.owner`, API bridge-only com regra testada (nenhum import MT5 fora do worker), `engine.py` puro/testável, `trade_analytics_service.py` determinístico, automações `armed=false` por default (fail-closed), `instrument_identity` com aliases.

### A1. [P0] Instabilidade multi-worker + crash total da página — CAUSA-RAIZ CONFIRMADA

**Sintoma relatado:** `MONITORING → worker MT5 indisponível → breves infos → indisponível`, página fica sem nada.

**Cadeia causal verificada:**

1. `services/operational_runtime.py:123-139` — `start()` publica `MT5_UNAVAILABLE` **uma vez** e retorna `False`.
2. `services/operational_worker.py:81-85` — se `start()` falha: `release_worker(); return 1`. **Processo morre, nunca mais publica heartbeat.**
3. `services/operational_bridge.py:168-171` — `read_snapshot(max_age=5)` marca `stale=True` após 5s.
4. `api/main.py:72-78,93-116` — `_worker_snapshot()` dá `503` se stale; `/health` retorna `ok=false, state=MT5_UNAVAILABLE/WORKER_UNAVAILABLE`.
5. `src/main.jsx:5 loadFast` — `if(!h.worker||!h.connected||!h.ok){setData(null);...}`. `loadSlow` é `Promise.all([snapshot, journal, alerts, watchlist, calendar, history])` onde `journal` (`api/main.py:165`) também exige snapshot vivo → **um 503 derruba 6 fetches**, inclusive `watchlist/calendar` que não precisam de MT5. `data=null` → Dashboard desmonta → `"Aguardando snapshot válido"`.
6. Agravante pisca-pisca: `_poll_loop` (`operational_runtime.py:172-179`) seta `DEGRADED` mas **não publica**; `poll_once` (`231-253`) só publica no caminho feliz. Com `SNAPSHOT_MAX_AGE=5` (`config.py:44`) vs poll `1.0s` + timeouts MT5 `2-3s` (`mt5_service.py:16,291`) + fila única, qualquer lentidão estoura 5s → `stale` → frontend alterna a cada `1500ms`.
7. Contenção `MT5Owner` single-thread (`mt5_service.py:46-99`): competem `poll_once` 1s + `TradeSafetyService` 0.5s→0.1s + `NotificationService` 1s + ICT `GET_RATES` (`alert_worker.py:159-166`, `ICT_BARS=400 × H4,H1,M15 × até 80 símbolos` ≈ 240 chamadas) + `GET_ASSETS`. ICT bloqueia head-of-line o poll → snapshot atrasa → stale.

**Conceito errado:** não existe "modo degradado com last-good". `liveness` (worker vivo?) e `data freshness` (MT5 conectado?) estão colapsados num único `ok`. Endpoints MT5-free viram reféns do MT5.

| ID | Sev | Achado | Evidência |
|----|-----|--------|-----------|
| D-P0-1 | P0 | Worker sai em vez de pulsar MT5_UNAVAILABLE | `operational_worker.py:81-85`, `operational_runtime.py:135-139` |
| D-P0-2 | P0 | poll não publica em falha → stale em 5s | `operational_runtime.py:172-179,231-253` |
| D-P0-3 | P0 | loadSlow fail-fast apaga dados MT5-free | `src/main.jsx:5`, `api/main.py:164-180` |
| D-P0-4 | P0 | Contenção MT5Owner: ICT bulk bloqueia safety/poll | `mt5_service.py:60-99`, `alert_worker.py:206-221` |
| D-P0-5 | P1 | `worker_ready()` exige MONITORING estrito, mata ICT em DEGRADED | `alert_worker.py:168-170,387-390` |
| D-P0-6 | P1 | Boot frágil: bat espera snapshot mas não liveness; vite `watch:null` | `run_dashboard.bat:10-24`, `vite.config.js:8` |

### A2. [P1] Alertas ICT/SMC — filtro frouxo + UI que mostra mas não explica

**Backend `services/ict/engine.py:51-61`:** pesos somam 110 (capped 100). Bônus quase gratuitos: `bias_aligned +25`, `no_high_impact +10` (quase sempre), `killzone +10` (janela +30min futuro, `_killzone_now:389-396`). `build_setups:427-452` exige sweep+MSS+zona, mas **displacement opcional** (só perde 20pts), OTE `+15` vs discount `+8` (não é gate), killzone não veta. `MIN_SETUP_SCORE=60` passa com `25+20+8+10=63` sem displacement nem OTE. Se `bias is None` (H4 <20 bars, `analyze_timeframe:484-486`), **zero setups silencioso**. Viés H4 propagado p/ LTF sem confluência HTF×LTF real (`562-576`). Zona base `20+15+15+10+10=70` → qualquer OB/FVG já dispara `ZONE_CREATED`. Só 1 sweep por pool (`328-345`, lookback 80) mascara sweeps recentes.

**Frontend `src/pages/IctAlerts.jsx:63,70-76,101-103`:** ranking exibe `confluences.join(' · ')` como string; sem decomposição de score, sem entrada/SL/TP (só `invalidation`+1 alvo), sem filtro por killzone/OTE/displacement. Gráfico SVG próprio refeito on-the-fly via `/api/ict/chart` que **exige worker vivo** (`api/main.py:435-436`) e diverge do SQLite; zona fora das 160 barras desenha full-width (`IctAlerts.jsx:31 Math.max(0,idx)`). `Promise.all(health,setups,alerts,hit-rate)` — `hit-rate` O(trades×zones, limit 5000) pode travar painel. Cooldown `1800s` p/ `PRICE_*` sem indicador "suprimido" parece motor parado.

**Conceito faltante:** não há tiers de probabilidade (A+/A/B/watch), nem gates duros ICT (sweep+mss+displacement+FVG+OTE+killzone+HTF alinhado), nem `score_breakdown`, nem R-multiple/entry/SL/TP.

### A3. [P1] Calendário econômico — conceito e execução ruins (CONFIRMADO)

`services/economic_calendar_service.py` (singleton) consumido em `api/main.py:364-368` e `notification_service.py:628-649` (a cada 60s). `CALENDAR_REFRESH_HOURS=24` (`config.py:80-83`) mas comentário diz "só precisa semanal". `ensure_fresh_async(force=True)` a cada 60s dispara refresh em thread quando expirado: nativo MT5 via `run_serialized` (fila crítica!) → 10 páginas ForexFactory (`timeout=20` cada) → investpy. Cooldown de falha só 60s → scraping contínuo. `_normalize:138` busca hoje→+14d mas só usa hoje high-impact → over-fetch. `api/main.py:364-368` nunca chama `ensure_fresh` — depende do worker p/ atualizar mas finge independência. Fuso com 3 fontes (`economic_calendar_service:104-125`, `core/time_service:22 MT5_TZ=UTC+2`, `mt5_service:204-249`).

**Conceito correto:** calendário é dado semanal, MT5-free, com TTL 168h+jitter, job próprio, backoff exponencial, nunca na fila prioritária, endpoint_api auto-refresh, exibir `provider+fetched_at+staleness`.

### A4. [P1] Automação de trades — UI pobre porque backend esconde estado

Backend são (`trade_automation.py` + `trade_safety_service.py:131-139,216-218`): fail-closed e armed-gate bons. Mas snapshot (`operational_runtime.py:363-380`) expõe só `armed/enabled/value/percentage/target` — **omite** `triggered_*`, `seek_zero_side`, `equity_seeker_side`, `urgency`, `circuit_breaker`, `last_check`, `last_error`. UI (`src/main.jsx:Automations`, 4 cards Toggle+Input+Save) não tem como mostrar "armado mas já disparado / esperando direção / perto do alvo". `validate_sl_tp_settings` (`trade_automation:318-383`) nunca chamado no armar nem exposto. `audit.json` (`operational_bridge:281-289`) nenhuma UI lê. `run()` com `window.confirm()` bloqueante + `busy` global (trava tudo até 30s) + erro 403 só pós-confirm se `ALLOW_COMMANDS=false` (`.env:36=true` vs default `false` — quem roda sem .env vê tudo falhar).

**Conceito faltante:** máquina de estados `configured → armed → triggered/cooldown → flat` colapsada num boolean `armed`.

### A5. [P2] Análise de trades — melhor módulo, problemas de borda/organização

Backend (`trade_analytics_service.py` + `trade_history_service.py` + `api/main.py:183-237`) é são. Bordas: merge journal+histórico dedupa por `(account_key,position_id)` mas ticket reutilizável inter-broker colide; filtro data compara string (`exit_time < date_from`) frágil ISO vs dd/mm; `Analysis.jsx:16,26` dispara 3 reqs por tecla (sem debounce/cancel); `limit=300` sem paginação; moeda pega 1ª conta não a do filtro; `SYNC_HISTORY(days=3650)` via `run(wait:true 30s)` trava página sem progresso.

---

## PARTE B — AUDITORIA EDGEFINDER-CLONE

### B0. Propósito e estado real

Research macro+técnico read-only (não executa, sem MT5, fixture-first, live por adapter). Store cheio: `data/store/daily_bars` **66/66 símbolos × 2600 bars `source=provider`**, `catalog.py:69-139` cataloga 66, `provider_registry` mapeia 66 TwelveData. **Não limitado a 1 ativo no store.** Percepção de "1 ativo" vem de **cobertura por capability + defaults de UX + agregados caros** (detalhado abaixo). Docs acima da média (`PAGES_PARITY_REPORT` 271pass/2fail, `PAGES_AUDIT`, `PAGE_CLONES`).

### B1. Por que "parece 1 ativo" (causa ordenada)

1. **Defaults single-asset:** health seasonality só `XAUUSD` (`api/main.py:319`), `/api/ideas` só XAUUSD (`:958`), UI abre `XAUUSD`, PCR/hedging default XAUUSD (`src/main.jsx:53,72,101`).
2. **Cobertura por fonte, não catálogo:** Options 4/66 (`options_service.py:45`; proxy-map tem 28 mas só serve 4), COT ~24 mapeados resto `NO_CFTC_REPORT` (`providers/cot.py:35-76`), Carry 8/66, correlações exigem ≥30 retornos alinhados.
3. **Agregado cross-asset caro:** `/api/top-setups` monta 66 packs+COT+PCR — frio 4.4s→0.41s quente TTL 1h, mas em live >90s timeout (D5). `/api/scanner` barato pois fixture puro.
4. **Store cheio ≠ página live:** seasonality/correlações leem `daily_bars`; quote/scorecard leem last-good ohlcv. Sem `refresh_worker`, um fica live outro fixture no mesmo render.
5. Gargalo: **(1) agregado sem cache/paginação > (2) rate-limit TwelveData 800/dia, 7/min com sleep bloqueante (`twelvedata.py:65`, dorme na thread FastAPI `twelvedata.py:41-49`+`market_data_service.py:92`) > (3) mapping/proxy > (4) cache parcial > (5) worker externo parado.**

### B2. Divergências vs `pages/` (32 HTML) + `prints/` (~291 PNGs)

`pages/` = snapshots Looker Studio Free Week 8/31-9/7/2026 (runtime Google, não componentes) — evidência, não spec. `PAGES_PARITY_REPORT` declara 32 rotas com categorias honestas live/fixture/template/sem-fonte. Divergências estruturais: referência tem **14 grupos + 44 itens**; clone tem `REPORT_PAGES` plano 33 chaves + `NAV` 7 grupos 14 itens — hierarquia `Macro Scanners, Economic Heatmaps (9 regiões), Economic Data (5 subgrupos), Market Spreads, Seasonality/Technical` não reproduzida. Sem rota no clone: `CA/NZ/CH heatmap` (404 `api/main.py:579`), `Manufacturing PMI, Retail Sales, Consumer Confidence, Balance of Trade` (dado já em `releases/` sem endpoint), `BTC/GOLD Ratio, Credit Spreads, Annual Seasonality, AI News, Geopolitical Risk, Help`.

Conceituais por página (resumo): Scorecard fixture sem provider + `Surprise=Actual−Forecast` só fecha com arquivo semanal; ForexScorecard risco direção par vs moeda + `_apply_macro_direction` quebrou 4 testes; Top Setups colunas macro = bloco US global repetido `±1/0`, Macro Only sem regra backend, timeout live; COT board 23 contratos com proxies (`USD=ICE, US10T=CBOT, SPX=e-mini`) sem tooltip; PCR/NetVol só prints (Chrome claro vs print escuro + faixas BULLISH/BEARISH, sem seletor intervalo); Walls/AAII/Retail corretamente desabilitados; Carry sempre fixture `retrieved_at=2026-09-07` + vol placeholder; Heatmaps `momentum_rows:2, volatility_rows:1, status:fixture` com quote live (endpoint centrado em símbolo, não universo); Calendar 4 fixture vs health `live`; Real Yield OK; Backtests trigger proxy 10d (não ler como estratégia).

UI: densidade Looker replicada (21 col, 1519px, scroll interno 647px, `min-width:1483px`), 0 overflow; faltam por página (`DESIGN_VALIDATION §3`): `source/observed_at/retrieved_at/timezone/unidade/frequência/qualidade` fora do hover, tooltip crosshair PCR, seletor intervalo, traço observado/forecast/revisão.

### B3. Bugs críticos Edgefinder (arquivo:linha)

| ID | Sev | Achado | Evidência |
|----|-----|--------|-----------|
| E-B1 | Crítica | Leitura PCR fixture contamina com live sem guarda → suíte não reprodutível (271/2fail) | `options_service.py:264-269`, `tests/test_phase7_options_scorecard.py:42,59` |
| E-B2 | Alta | Tolerância teste < arredondamento serviço | `test_phase7...:42 rel=1e-4` vs `round(...,4)` |
| E-B3 | Alta | `/api/top-setups` timeout >90s live | `scorecard_service:get_top_setups`, `src/main.jsx:281 timeout 60s` |
| E-B4 | Alta | `context.v1.json status:live` com 100% `quality:fixture` → Dash aceita por status | `jobs/export_contracts.py:92-120` fixture puro; `ContractReader` checa status não quality |
| E-B5 | Alta | Health×página discordam (calendar, heatmap, idea quote, options coverage Tradier vs Yahoo delayed) | `api/main.py:322-336`, `providers/calendar.py:223`, `options_service.py:92-107` |
| E-B6 | Média | COT persist sem `_atomic_write_json` | `jobs/persist_daily.py:157` vs `data/history.py:36-49` |
| E-B7 | Média | RateLimiter dorme na thread do request | `twelvedata.py:41-49` + `market_data_service.py:92` |
| E-B8 | Média | Health seasonality só DEFAULT_SYMBOL | `api/main.py:319` |
| E-B9 | Média | FX `_apply_macro_direction standalone` quebrou ouro/FX | `scorecard_service:1120-1347`, 4 testes |
| E-B10 | Média | Yahoo PCR 12 expirações sequenciais + crumb sem renew | `options_provider:121,312`, `.env OPTIONS_MAX_EXPIRATIONS=12` |
| E-B11 | Baixa | Carry vol placeholder + rates hardcoded | `enrichment_service:45-54,773-800` |
| E-B12 | Baixa | overview serve stale como live; day_bars por igualdade de data frágil | `market_data_service:232-264`, `api/main.py:486-488` |

Conceituais: vol direction-neutral já agregada ao score no passado; `completeness 0.9` com 4/5 parece 100% se UI hard-coda; `US10Y/US02Y/DXY` incomparáveis no mesmo catálogo sem tooltip proxy/inversão; macro Top Setups lida como score por ativo; backtest sem custos; `Datasources/` (scraper TradingView/Finviz) fora do boundary licenciado — manter arquivado.

### B4. Integração shared-contracts (funciona, com defeito de rotulagem)

Exportador atômico (`export_contracts:168-179`, `CONTRACTS_REFRESH_MINUTES=15`); consumidores pai bons (`instrument_identity:89-92` aliases+refresh 30s; `alert_worker:100-115` rejeita fixture/stale e idade >6h; `/api/context`+`/api/storage` expõem `effective:stale`). **Furo:** B4 acima — status live com scores fixture passa no `ContractReader`. Riscos: worker parado → >6h vira stale e ICT zera universo silencioso; `zones.v1.json` direção Dash→fora, não versionar junto.

---

## PARTE C — IMPLEMENTATION PLAN COMPLETO

Princípios: (1) estabilidade antes de feature; (2) degradar com last-good, nunca apagar; (3) MT5-free nunca 503 por MT5; (4) rotular quality sempre; (5) gates duros ICT; (6) nenhuma página nova sem fonte; (7) cada fase entrega testável com critério de aceite.

### FASE D0 — Estabilização P0 Dash: worker resiliente + UI não apaga (2–3 dias) [BLOQUEANTE]

**Objetivo:** eliminar pisca-pisca e crash total.
**Specs:**
- D0.1 `services/operational_runtime.py`: `start()` nunca retorna False fatal em `MT5_UNAVAILABLE`; entra em loop publicando a cada 1s `state, connected, worker_alive:true, last_ok_age, account_last_good, positions_last_good[]`, `stale_data:true`. `poll_once`/`_poll_loop`: publicar SEMPRE (try/finally), mesmo em exceção, com `error` e `per_section_age {account, positions, ticks}`.
- D0.2 `services/operational_worker.py:81-85`: remover `return 1` em MT5 indisponível; continuar loop + `_process_commands` (comandos read-only seguem; mutações rejeitadas com `MT5_UNAVAILABLE`).
- D0.3 `api/main.py`: separar liveness de dados — `/health` retorna `{ok, worker_alive, mt5_connected, snapshot_age, per_section_age}` sem 503; `_worker_snapshot(allow_stale)` com `allow_stale=true` para MT5-free; `/api/watchlist, /api/calendar, /api/alerts, /api/context` NUNCA 503 por snapshot (ler SQLite/cache + `effective:stale` + `warnings[]`).
- D0.4 `src/main.jsx`: trocar `Promise.all` por `allSettled` em `loadSlow`; `loadFast` só atualiza banner, nunca `setData(null)`; cada painel com erro isolado + banner tri-estado `LIVE (verde) / DEGRADED last-good + idade (âmbar) / WORKER MORTO (vermelho)` + botão "Tentar reconectar" (`POST /api/commands {reconnect}`); `Dashboard` renderiza com `positions_last_good` + faixa "dados de Xs atrás".
- D0.5 `run_dashboard.bat`: checar liveness (`/health worker_alive`) não só arquivo; `vite.config.js`: reativar HMR (`watch`).
**Aceite:** matar MT5 → banner âmbar com last-good visível, nenhuma tela vazia; log sem `return 1`; `pytest tests/test_operational_*` verde. **Testes novos:** `test_worker_publishes_when_mt5_down`, `test_api_mt5free_never_503`, `test_ui_degraded_renders_last_good`.

### FASE D1 — Fila MT5 priorizada + ICT com budget + calendário fora do crítico (3–4 dias)

**Specs:**
- D1.1 `services/mt5_service.py`: duas filas `priority (safety/poll/comandos)` vs `bulk (GET_RATES/GET_TICKS/calendar-nativo)`; bulk com budget (max N/min, `count` adaptativo 400→200→100, `timeout` curto 3s, cancel se safety espera >500ms). Cache `_get_rates` por `last_closed_time` não só TTL.
- D1.2 `services/ict/alert_worker.py`: em `DEGRADED` manter ciclo estrutural (barras fechadas), pausar só `poll_ticks`/`PRICE_*`; `worker_ready()` → `worker_alive && bars_fresh_enough`; expor `mode: full|structural-only` no `/api/ict/health`.
- D1.3 Calendário: novo `jobs/calendar_refresh.py` (cron 24h + jitter, TTL default **168h** `config.py:CALENDAR_REFRESH_HOURS`, backoff exponencial 1h→6h→24h, `force` só manual); remover `ensure_fresh_async(force=True)` do loop 60s `notification_service.py:645`; `GET /api/calendar` chama `ensure_fresh_async(force=False)` ele mesmo e retorna `{items, provider, fetched_at, stale, warnings}`; nativo MT5 com timeout 2s e prioridade bulk-baixa; unificar fuso em `core/time_service.py` (única fonte, remover `MT5_TZ` duplicado).
**Aceite:** ICT varredura completa sem snapshot stale >5s; calendário sem chamada MT5 em loop; `fetched_at` visível. **Testes:** `test_bulk_never_blocks_safety`, `test_calendar_no_mt5_in_hot_loop`.

### FASE D2 — ICT/SMC v2: score honesto + página intuitiva de alta probabilidade (5–7 dias)

**Specs backend (`services/ict/engine.py`, `alert_worker.py`, `api/main.py`):**
- Gates duros: sem `sweep` OU sem `MSS` OU zona contra HTF → sem setup (não só pontos). `displacement+FVG` obrigatório p/ `score>=75`. OTE/killzone como **multiplicador** (×1.1/×0.9 fora de killzone sem veto total, configurável) não bônus somado. Rebalancear pesos (soma 100, sem `no_high_impact +10` gratuito — virar veto: high-impact <30min → `suppressed:true`).
- `bias None` → `setup.status=needs_htf` + motivo, não silêncio; confluência HTF×LTF real (exigir `bias_htf == bias_ltf` ou `lft pullback em zona htf`).
- Contrato setup estendido: `{setup_id, symbol, tf_htf, tf_ltf, direction, entry, sl, tp1/tp2, r_multiple, score, score_breakdown[{rule,points,max}], gates{sweep,mss,displacement,fvg,ote,killzone,htf_aligned}, dealing_range{high,low,eq,ote}, invalidation, killzone_state, bars_ref{htf_time,ltf_time}, quality:live|stale|fixture}`. `MIN_SETUP_SCORE` default 60→**70** p/ Tier A, Tier B 55–69 como watch.
- `/api/ict/chart`: servir barras cacheadas do SQLite quando worker down (`allow_stale`), nunca 503 MT5-free; incluir `generated_at`.
**Specs UI (`src/pages/IctAlerts.jsx` rewrite):**
- Layout 3 blocos: (1) **Fila A+ (score≥75, todos gates verdes)** com entry/SL/TP/R + botão "Ver gráfico"; (2) **Watch (55–74 ou 1 gate âmbar)**; (3) **Suprimidos/cooldown** (transparência, não "motor parado"). Filtros: killzone agora/abre em Xmin, OTE sim/não, displacement sim/não, sessão, símbolo. Barra de decomposição de score por setup (stacked). Gráfico: corrigir `idx==-1` (não desenhar zona fora da janela + badge "fora da janela"), legenda EQ/OTE/CE, marcadores sweep/MSS clicáveis.
- `hit-rate` com paginação/lazy (não bloquear `Promise.all` — fetch separado com skeleton).
**Aceite:** setup sem displacement nunca ≥75; cada setup exibe breakdown + R; filtros funcionam; gráfico abre com worker down (dados cacheados). **Testes:** `test_setup_gates_hard`, `test_score_breakdown_sums`, `test_chart_serves_cached_when_down`.

### FASE D3 — Automação observável + UI profissional (3–4 dias)

**Specs:**
- `operational_runtime.py:_automation_snapshot`: adicionar `{triggered_*, side, urgency, circuit_state, last_check_at, last_error, configured_vs_armed}`. Novo `GET /api/automation/events` lendo `audit.json` + SQLite (últimos 200, paginado). Expor `POST /api/automation/validate` (dry-run `validate_sl_tp_settings`) antes de armar.
- UI `Automations` rewrite: cards por proteção com **status vivo** (poll 5s): `CONFIGURADO/DESARMADO → ARMADO → MONITORANDO (distância ao trigger %) → DISPARADO/COOLDOWN → ERRO`; barra de proximidade; log de eventos inline (últimos 10); `busy` por ação não global; `confirm` só p/ `CLOSE_*`/destrutivos; validação inline antes de salvar; banner `ALLOW_COMMANDS=false` desabilita com tooltip (não 403 pós-click).
- Máquina de estados documentada em `docs/AUTOMATION_STATES.md`.
**Aceite:** armado mas flat exibe "aguardando posição"; disparo aparece <5s no log; armar inválido bloqueado pré-submit. **Testes:** `test_automation_snapshot_states`, `test_validate_blocks_bad_arm`.

### FASE D4 — Análise de trades: organização + performance (2–3 dias)

**Specs:** dedupe por `(account_key, position_id, close_time)` (não só ticket); datas ISO normalizadas server-side (remover comparação string); `GET /api/trade-analytics` com paginação (`limit/offset`, default 100) + `currency` do filtro; `Analysis.jsx`: debounce 400ms + AbortController + skeletons por seção + `SYNC_HISTORY` async com progresso (`POST` retorna `job_id`, `GET /api/trade-history/sync/:id` poll, barra %); consolidar "candidatos a edge / clusters perda" com `n` e aviso amostra.
**Aceite:** digitar filtro não dispara storm; sync 10 anos com progresso sem travar. **Testes:** `test_dedupe_interbroker`, `test_analytics_pagination`.

### FASE E0 — Edgefinder: rotulagem/qualidade + reprodutibilidade (2 dias) [BLOQUEANTE p/ integração]

**Specs:** `jobs/export_contracts.py`: `context.v1.json` com `status:fixture|live|mixed` + `quality` **por score** + `warnings[]`; nunca `status:live` se 100% fixture. Dash `ContractReader`: filtrar por `quality`, não só `status` (`services/ict/alert_worker.py:100-115`). `options_service.py:264-269`: isolar fixture vs live (flag `allow_fixture_override`, default false em testes); corrigir tolerância `1e-4` vs `round 4` (usar `abs<=5e-5` ou comparar não-arredondado). Padronizar `health` vs página: todo endpoint retorna `{data, provenance{provider, observed_at, retrieved_at, quality, unit, freq, tz}}`; UI exibe fora do hover.
**Aceite:** `context.v1.json` atual rotulado corretamente; suíte 273/273 determinística; Dash ignora scores fixture. **Testes:** `test_context_quality_per_score`, `test_pcr_no_fixture_contamination`.

### FASE E1 — Performance + cobertura total multi-ativo (4–5 dias)

**Specs:** `/api/top-setups`: cache 1h + paginação (`page, per_page`, default 20) + `symbols` param + pré-agregado pelo `refresh_worker` (não on-request 66×); timeout 60s→ responder parcial `partial:true` + `missing[]`. `providers/twelvedata.py`: limiter async (sem sleep na thread FastAPI — background prefetch + `Retry-After`); reduzir `OPTIONS_MAX_EXPIRATIONS 12→4` default; `PERSIST/SCENARIO` stores unificados ou documentados. Defaults UI: seletor universo + multi-symbol health (`/health` com `symbols:[...]` não só XAUUSD); `/api/ideas` com `symbol` param (não só default); PCR/hedging com dropdown 28 proxies (não só 4) + badge proxy/inversão.
**Aceite:** top-setups live <10s (quente <1s); sweep 66 sem bloquear requests; qualquer dos 66 abre scorecard. **Testes:** `test_topsetups_paginated_cached`, `test_limiter_nonblocking`.

### FASE E2 — Paridade páginas/prints + páginas faltantes com fonte (4–6 dias)

**Specs:** Reconstruir `NAV_TREE` 14 grupos/44 itens (alias redirects `setups→top-setups` etc. mantidos). Novas rotas só com fonte existente: `Manufacturing PMI / Retail Sales / Consumer Confidence / Balance of Trade` (de `releases/`+FRED), `CA/NZ/CH heatmap` (estender `REGION_CATALOG`), `CPI YoY` (expor `?page=cpi-year` na NAV), `Real Yield Curve` (DGS10/DGS2/T10YIE), `Correlations board` (expor `/api/assets/{s}/correlations` com UI), `Hedging Pressure` (publicar `/api/hedging-pressure`), `Releases Coverage/Data Quality` (`/api/releases`+`identity_report`). Calibração visual vs prints: PCR dark + faixas + seletor intervalo + crosshair tooltip; Top Setups cores `#3f48cc/#4b4952/#ef6261` + nota "macro = bloco US global"; COT tooltips proxy (`USD=ICE` etc.); footnote metodológica global (proxy/inversão).
**Não fazer** (sem licença): Eco Strength/Surprise próprio, Stock Surprise, GDP Forecast, AI News, Geopolítico, BTC/GOLD, Credit Spreads, Walls por strike.
**Aceite:** 0 404 nas 44 rotas (ou "sem fonte" declarado, nunca inventado); screenshots lado-a-lado em `docs/PARITY_AFTER.md`. **Testes:** `test_nav_no_404_or_declared_nosource`.

### FASE E3 — Novas páginas macro×técnico (3–4 dias, só com fonte existente)

1. `Volatility Regime` (realized-vol do store, tirar placeholder). 2. `Carry Detail` (rates reais + vol realizada → tirar fixture). 3. `Market Breadth` (a partir de heatmap universo). 4. `Scenario Matrix por símbolo` (backend já existe + paginação E1). 5. `Session/Killzone map` (de `trade_enrichment` + contexto). Cada uma: spec `docs/PAGE_<nome>.md` (fonte, fórmula, refresh, qualidade) antes do código.
**Aceite:** cada página exibe provenance + refresh; nenhuma lê retorno de ação como earnings.

### FASE TRANSVERSAL — Contratos, docs, QA (contínuo)

- `shared-contracts/*.v1.json`: versionar, `zones.v1.json` separado (Dash→fora); `CONTRACTS_REFRESH_MINUTES=15` com alerta se >6h (Dash UI mostra "EdgeFinder desatualizado").
- Arquivar `Datasources/` (não plugar scrapers TradingView/Finviz — boundary licenciado).
- CI: `pytest -q` nos dois repos isolados (`pytest.ini` já isola); adicionar `npm run build` + `_audit.cjs` overflow + `PAGES_PARITY` no pipeline.
- Ordem de execução recomendada: **D0 → E0 → D1 → D2 → D3/D4 ∥ E1 → E2 → E3**. D0+E0 desbloqueiam todo o resto; D2 (ICT) é o maior valor percebido; E1/E2 dão cobertura total.

---

## APÊNDICE — Mapa de arquivos a tocar (para execução)

**Dash:** `services/operational_runtime.py`, `services/operational_worker.py`, `services/mt5_service.py`, `services/operational_bridge.py`, `services/ict/engine.py`, `services/ict/alert_worker.py`, `services/economic_calendar_service.py`, `services/notification_service.py`, `services/trade_automation.py`, `api/main.py`, `src/main.jsx`, `src/pages/IctAlerts.jsx`, `src/pages/Analysis.jsx`, `src/pages/Context.jsx`, `src/lib.jsx`, `config.py`, `run_dashboard.bat`, `vite.config.js`, novo `jobs/calendar_refresh.py`, novo `docs/AUTOMATION_STATES.md`.
**Edgefinder:** `api/main.py`, `api/catalog.py`, `api/scorecard_service.py`, `api/market_data_service.py`, `api/enrichment_service.py`, `api/options_service.py`, `api/provider_registry.py`, `providers/twelvedata.py`, `providers/options_provider.py`, `jobs/export_contracts.py`, `jobs/refresh_worker.py`, `jobs/persist_daily.py`, `src/main.jsx`, `src/components/*`, `config.py`, `docs/PAGES_PARITY_REPORT.md` (atualizar).

## Critérios globais de done

1. MT5 down → Dash degradado com last-good, nunca vazio. 2. Calendário sem chamada MT5 em loop, com `fetched_at`. 3. Setup ICT ≥75 só com todos gates + breakdown visível. 4. Automação com estados e log auditável. 5. Edgefinder: 66 ativos navegáveis, top-setups <10s, 0 dado inventado, contratos com quality por score.
