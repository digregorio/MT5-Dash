# Auditoria Forense, Plano de Sinergia e Evolução — MetaTrader Dash × EdgeFinder Clone

> **Reconciliação (2026-12-10):** `historical`. Fotografia de 19/09; pendências e contagens originais não são backlog/validação atual. Consulte [STATUS](../STATUS.md) e [DECISIONS](../DECISIONS.md).

Data: 2026-09-19  
Escopo: `Downloads/MetaTrader Dash/` (console operacional MT5) e `Downloads/MetaTrader Dash/edgefinder-clone/` (inteligência de mercado read-only).  
Premissa não negociável: **os dois sistemas permanecem separados**. O EdgeFinder nunca acessa MT5 nem executa; o Dash nunca importa código do EdgeFinder como dependência. A sinergia acontece por **contratos de dados versionados** e por um **serviço de alertas ICT/SMC** que consome ambos sem acoplá-los.

---

## 0. Estado verificado no momento da auditoria

| Verificação | Resultado |
|---|---|
| Dash — `py_compile` dos módulos novos/alterados | OK |
| Dash — `pytest tests` | 20 passed (15,0s) |
| Dash — `npm run build` | OK |
| EdgeFinder — `pytest` | 279 passed (94,8s) |
| Dash — smoke real com MT5 (mercado fechado, 0 posições) | worker publicou snapshot `MONITORING`, API bridge-only respondeu, gate de comandos `403` quando desabilitado |

### 0.1 Trabalho parcial herdado (sessão anterior interrompida)

Arquivos criados/alterados no Dash e **já validados por compile/testes**, mas **sem UI e sem testes dedicados**:

- `services/instrument_identity.py` — aliases de símbolo por corretora, identidade de conta (`broker:login:server`).
- `services/trade_history_service.py` — ingestão de `history_deals_get` no worker, agrupamento por `position_id`, trades normalizados por conta.
- `services/trade_analytics_service.py` — agregações por ativo, hora de saída, dia da semana, corretora, conta, direção; curva acumulada; drawdown; `edge_candidates` e `loss_clusters`.
- `services/data_storage.py` — `save_historical_trades` (merge idempotente por `trade_id`), `load_historical_trades`, metadados de sync.
- `services/trade_journal_service.py` — registros agora carregam `broker_symbol`, `canonical_symbol`, `account_identity`.
- `services/mt5_service.py` — `account_info` inclui `broker` e `account_key`.
- `services/operational_runtime.py` — comando `SYNC_HISTORY`.
- `api/main.py` — `GET /api/trade-history`, `GET /api/trade-analytics`, `POST /api/trade-history/sync`.

Pendências desse bloco: painéis/gráficos na UI, testes de aliases e analytics, botão de sync. Estão no plano (Fase B).

---

## 1. Auditoria — MetaTrader Dash

### 1.1 O que já foi corrigido nesta série de sessões

- Worker único dono do MT5; API bridge-only (sem `MetaTrader5`, sem `OperationalRuntime`).
- Fila de comandos idempotente (`request_id` + fingerprint), auditoria, recuperação pós-restart, lock de worker com detecção de processo morto.
- Automações fail-closed: configuração persiste, execução exige `ARM_AUTOMATION`.
- `OPERATIONAL_ALLOW_COMMANDS` respeitado (default `false`).
- Persistência propaga erro em vez de logar e seguir; stale lock 10s → 60s.
- UI com polling separado (1,5s snapshot / 10s auxiliares), `AbortController`, erros visíveis.

### 1.2 Achados remanescentes

| ID | Sev. | Achado | Evidência | Recomendação |
|---|---|---|---|---|
| D-01 | P1 | Histórico JSON read-modify-write O(n) a cada snapshot (`trading_history.json`, até 10k itens, `indent=2` + `fsync`) | `data_storage.save_trade_snapshot` | Migrar snapshots/journal/histórico/auditoria para SQLite WAL; JSON só para config e exportação |
| D-02 | P1 | `NotificationService` ainda não recebe `history_service`, `indicator_scanner`, `realtime_scanner`; `_check_tp_execution` e scans nunca rodam | `operational_runtime.create()` | Container de serviços único; teste que garante que cada automação anunciada executa ≥1 ciclo |
| D-03 | P1 | Motor SMC com incrementalidade parcial (`# NEEDS INCREMENTAL FIX`), `datetime.now()` como default em modelos (contamina timestamps de estruturas) | `smart_money_automation/engine.py`, `models_smc.py` | Reescrever detecção incremental por barra fechada; timestamps sempre da barra |
| D-04 | P1 | `SmartMoneyService` duplica a lógica do `SMCEngine` (legado) | `smart_money_service.py` | Manter apenas o engine puro; service vira orquestrador de estado |
| D-05 | P2 | Premium/Discount usa bandas de 5% (não é o modelo ICT de equilíbrio 50%) | `_calculate_premium_discount_zones` | Equilibrium = 50% do dealing range; premium > 50%, discount < 50%; OTE 62–79% |
| D-06 | P2 | Estado SMC vive só em memória; restart perde OBs/FVGs/EQH-EQL | `SMCState` | Persistir estado por `account_key/símbolo/timeframe` com `schema_version` |
| D-07 | P2 | `TradeHistoryService` importa `history_deals_get` sem filtro de conta; ao trocar de conta no terminal, o `account_key` do sync é o da conta atual (correto), mas não há proteção contra sync com terminal desconectado | `trade_history_service.sync` | Abortar sync se `account_info` vazio; gravar `status=error` |
| D-08 | P2 | Analytics usa hora de **saída** para “horário de perda/ganho”; horário de **entrada** também é relevante | `trade_analytics_service` | Adicionar `by_entry_hour` e `by_session` (Asia/London/NY/Killzone) |
| D-09 | P2 | Timestamps MT5 tratados como hora local (`datetime.fromtimestamp`) em posições e deals | `mt5_service`, `history_service`, `trade_history_service` | Registrar `server_offset` no snapshot; armazenar UTC + hora servidor |
| D-10 | P3 | Testes amplos ainda varrem `edgefinder-clone/` quando executados da raiz | `pytest` sem `tests/` | `pytest.ini` na raiz com `testpaths = tests` e `norecursedirs = edgefinder-clone` |
| D-11 | P3 | `smoke-worker.log`, `*.log` e scratch não padronizados | raiz do projeto | Diretório `logs/` com rotação |

---

## 2. Auditoria — EdgeFinder Clone

### 2.1 Pontos fortes (a preservar e reaproveitar como padrão)

- **Contratos estritos** (`api/schemas.py`, `extra="forbid"`, `Provenance` com `status`, `freshness_seconds`, `is_stale`, `data_class`).
- **Tabela de aliases única** (`api/aliases.py`) com `DISTINCT_INSTRUMENTS` (GC ≠ XAUUSD) e colisões testadas.
- **Data-health** por provider/capability; fixtures nunca se passam por live.
- **Store idempotente** por data (`data/history.py`), proveniência `provider | fixture_seed`, memoização por assinatura de arquivo.
- **Rate limiting** token-bucket no provider (`providers/twelvedata.py`).
- 279 testes, incluindo contratos, cobertura de símbolos e sincronização de docs.

### 2.2 Achados

| ID | Sev. | Achado | Evidência | Recomendação |
|---|---|---|---|---|
| E-01 | P1 | Três workers de longa duração **dentro do processo da API** (`daily-bars-refresh`, `releases-refresh`, `scorecard-warmup`) | `api/main.py:155-178` | Mesmo padrão adotado no Dash: processo `jobs/refresh_worker.py` separado; API só lê store. Já existem CLIs `jobs/persist_daily.py` e `persist_releases.py` — basta o launcher agendá-los |
| E-02 | P1 | Scraping headless Chrome (investing.com) executado a partir do processo web | `providers/investing_calendar.py`, `_releases_refresh_worker` | Mover para o worker; limitar concorrência; registrar `ingest_log` |
| E-03 | P1 | Fallback **não atômico** em `_atomic_write_json`: em `OSError` escreve direto em `path` (pode deixar arquivo parcial) | `data/store.py:28-38` | Remover fallback; propagar erro; registrar em data-health |
| E-04 | P2 | Sem lock cross-processo no store; se o worker for separado (E-01), leitura/escrita concorrente precisa de `os.replace` + leitura tolerante (já há) e de **um único escritor** | `data/history.py`, `data/store.py` | Regra: só o worker escreve; API é read-only no disco |
| E-05 | P2 | `.env` presente na pasta (gitignored, mas com chaves de providers em disco compartilhado com o Dash) | raiz | Manter fora do repositório do Dash; documentar rotação de chaves |
| E-06 | P2 | Artefatos de scratch versionáveis por padrão `_*` (`_pytest_out.txt`, `_pytest_err.txt`, logs) | raiz | Limpeza via `scripts/cleanup_repository.py` já existente; adicionar ao launcher |
| E-07 | P2 | `catalog.py` ainda serve preços fixture hard-coded quando não há provider (documentado em `DATA_GAP_REPORT G1`) | `api/catalog.py` | Manter, mas bloquear qualquer consumo por alertas: **alertas só aceitam `status in {live, delayed}`** |
| E-08 | P3 | Seasonality/scorecard dependem de janelas de 10 e 20 anos com free tier de 800 créditos/dia | `config.py` comentários | Orçamento de créditos exposto em data-health; alertas usam MT5 como fonte de barras, não o provider pago |
| E-09 | P3 | Frontend `src/main.jsx` monolítico com estado em `main_app_state.txt` (rastros de refatoração) | `src/` | Limpeza; sem impacto funcional |

---

## 3. Plano de Sinergia (sistemas separados)

### 3.1 Princípios

1. **Direção única de dependência de código: nenhuma.** Nem Dash → EdgeFinder, nem o inverso.
2. **Integração por contrato**: arquivos JSON versionados em diretório compartilhado e/ou HTTP read-only local. Cada payload carrega `schema_version`, `generated_at`, `source`, `status`.
3. **Quem toca MT5 é só o worker do Dash.** O EdgeFinder continua com providers externos. O novo serviço de alertas usa **barras do MT5 via worker** (custo zero, símbolos da corretora real) e **contexto macro/positioning do EdgeFinder via HTTP read-only**.
4. **Alertas não executam.** Zero caminhos para `POST /api/commands`.

### 3.2 Contratos compartilhados (novo diretório `shared-contracts/`)

| Contrato | Produtor | Consumidor | Conteúdo |
|---|---|---|---|
| `instrument_aliases.v1.json` | EdgeFinder (`py -m api.aliases --export`) | Dash (`instrument_identity`), Alertas | canônico → aliases, distinct instruments |
| `universe.v1.json` | EdgeFinder (catálogo) | Alertas | lista de ativos canônicos, classe, sessão de referência |
| `context.v1.json` | EdgeFinder (`/api/scanner`, `/api/top-setups`, `/api/calendar`) | Alertas, Dash (painel “Contexto”) | score, direção, completude, próximos eventos high-impact |
| `zones.v1.json` | Serviço de Alertas | Dash UI, EdgeFinder UI (opcional) | estruturas ICT/SMC por ativo/timeframe |
| `alerts.v1.jsonl` | Serviço de Alertas | Dash UI, notificações | eventos de proximidade/confluência |
| `trade_history.v1.json` | Dash (worker) | EdgeFinder (opcional: “meu histórico neste ativo”) | trades consolidados por conta/corretora |

Regra: `instrument_identity.py` do Dash passa a **carregar** `instrument_aliases.v1.json` quando presente e cair para a tabela interna se ausente — sem import de código.

### 3.3 O que cada sistema ganha

**Dash recebe do EdgeFinder (via contrato):**
- aliases canônicos consolidados (GOLD/XAUUSD/XAUUSDm) para o diário e analytics multi-corretora;
- calendário de alto impacto para filtrar/anotar alertas e trades (“trade aberto 12 min antes de NFP”);
- score/direção do scanner como coluna de contexto no diário (“viés macro no momento da entrada”).

**EdgeFinder recebe do Dash (via contrato, opcional):**
- histórico de trades real por ativo canônico para a página de ideias (“sua expectância histórica em XAUUSD nesta sessão”).

**Ambos adotam:**
- processo worker separado da API;
- data-health com proveniência;
- store com escritor único e escrita atômica sem fallback.

---

## 4. Gestão de Dados — desenho alvo

### 4.1 Dash

```
data/
  ops.sqlite            (WAL) snapshots, journal, trade_history, commands_audit, alerts
  config/*.json         alerts_config, watchlist, automation (pequenos, schema_version)
  operational_bridge/   IPC worker↔API (inalterado)
  exports/              CSV/JSON gerados sob demanda
```

Tabelas mínimas: `accounts(account_key PK, broker, login, server, currency)`, `trades(trade_id PK, account_key FK, canonical_symbol, broker_symbol, direction, entry_time_utc, exit_time_utc, entry_hour_server, session, net_profit, ...)`, `journal_observations`, `zones`, `alerts`, `commands_audit`. Migração: `schema_migrations(version, applied_at)`.

### 4.2 EdgeFinder

Mantém JSON store (decisão documentada de zero dependências), mas com: escritor único (worker), remoção do fallback não atômico, `ingest_log.jsonl` como auditoria e exportação dos contratos §3.2.

### 4.3 Identidade e normalização

- `account_key = broker:login:server` em **todo** registro persistido.
- `broker_symbol` sempre preservado; `canonical_symbol` só para agregação.
- Regra de precedência: alias canônico do contrato compartilhado > tabela interna > símbolo bruto normalizado. Um símbolo desconhecido **nunca** é reescrito em conhecido (mesma regra do EdgeFinder).

---

## 5. Novas funcionalidades (desenho)

### 5.1 Diário automático completo (Dash)
- Cada trade tem ciclo: `detected → observed → closed → enriched(deals) → analyzed`.
- Enriquecimento pós-fechamento: deals MT5, sessão (Asia/London/NY/Killzone), eventos macro ±30 min, zonas ICT ativas no momento da entrada (do serviço de alertas), MFE/MAE, R múltiplo (se SL/TP definidos).
- Backfill histórico por conta (`SYNC_HISTORY`), idempotente, com metadados de cobertura (data mín/máx, deals vistos).

### 5.2 Mapa de performance (Dash UI — nova página “Análise”)
Gráficos (SVG próprio, sem novas dependências): P/L por hora de entrada e de saída; por dia da semana; por sessão; por ativo canônico (ganho × perda, barras divergentes); por corretora/conta; curva acumulada com drawdown; heatmap hora × dia; tabela `edge_candidates` (expectância, win rate, n) e `loss_clusters`. Filtros: conta, corretora, ativo, período, direção. Aviso de amostra pequena (n < 20).

### 5.3 Contexto macro no Dash (read-only)
Painel “Contexto EdgeFinder” lendo `context.v1.json`: score/direção por ativo da watchlist, próximo evento high-impact. Estado `unavailable` quando o arquivo não existe ou está stale.

### 5.4 Serviço de Alertas ICT/SMC (novo processo) — ver §6.

### 5.5 EdgeFinder
- Exportadores de contratos (§3.2).
- Worker de refresh separado (E-01/E-02).
- Página opcional “Meu histórico” lendo `trade_history.v1.json`.

---

## 6. Especificação — Sistema de Alertas ICT/SMC por Ativo

### 6.1 Objetivo
Automatizar a **identificação** de momentos de alta probabilidade segundo ICT/SMC em toda a lista de ativos do EdgeFinder, e **alertar** quando o preço se aproxima de áreas relevantes com confluência. Não executa ordens; a decisão final é humana.

### 6.2 Arquitetura

```
┌──────────────┐  barras (M1..D1)  ┌────────────────────┐  zones/alerts  ┌──────────┐
│ Dash Worker  │ ────────────────▶ │  Alert Engine      │ ─────────────▶ │ Dash UI  │
│ (único MT5)  │  via bridge cmd   │  (processo próprio)│                │ notif.   │
└──────────────┘  GET_RATES        └─────────┬──────────┘                └──────────┘
                                             │ HTTP read-only
                                    ┌────────▼─────────┐
                                    │ EdgeFinder API   │ context.v1 (score, calendário)
                                    └──────────────────┘
```

- **Processo:** `services/alerts/ict_alert_worker.py` (dentro do Dash, processo separado do worker MT5 e da API). Obtém barras enviando `GET_RATES` pelo bridge (novo comando read-only no worker). Nunca importa `MetaTrader5`.
- **Universo:** `universe.v1.json` (EdgeFinder) ∩ símbolos disponíveis na corretora (resolvidos por alias). Ativos sem símbolo na corretora ficam `status: unmapped` na data-health.
- **Timeframes:** HTF `D1/H4` (viés e dealing range), MTF `H1/M15` (estruturas e zonas), LTF `M5/M1` (gatilho de entrada — opcional, fase posterior).

### 6.3 Conceitos detectados (por ativo × timeframe)

| Conceito | Definição operacional | Fonte no código |
|---|---|---|
| Swing High/Low | pivô com `n` barras à esquerda e direita (n configurável; default 5 interno, 20 swing) | `SMCEngine._calculate_structure` (refatorar para pivôs confirmados) |
| BOS / CHoCH (MSS) | fechamento além do último swing na direção da tendência (BOS) ou contra (CHoCH) | existente |
| Order Block | última vela contrária antes do deslocamento que gera BOS/CHoCH; invalidado ao fechar além do extremo | existente (ajustar invalidação por **fechamento**, não por pavio) |
| FVG / Imbalance | gap entre `high[i-2]` e `low[i]` (bull) / `low[i-2]` e `high[i]` (bear); CE = 50% do gap | existente |
| Breaker Block | OB violado que passa a atuar na direção oposta | novo |
| Liquidity (EQH/EQL, PDH/PDL, PWH/PWL, session H/L) | pools óbvios; sweep = pavio além + fechamento de volta | EQH/EQL existente; PD/PW/session novos |
| Dealing Range / Equilibrium / OTE | range entre swing extremo válido; EQ 50%; OTE 62–79% da perna | novo (substitui bandas 5%) |
| Displacement | vela(s) com corpo ≥ `k×ATR` (default 1,5) criando FVG | novo |
| Killzones | Asia 01–08, London 09–18, NY 15:30–22 (hora MT5), overlap 15:30–18 | `session_service` existente |
| Judas swing / Power of 3 (opcional) | acumulação (Asia) → manipulação (sweep London) → distribuição | fase posterior |

### 6.4 Modelo de setup (confluência)

Um **setup candidato** existe quando, num ativo:
1. viés HTF definido (`swing_trend` D1/H4 ≠ NEUTRAL);
2. houve **sweep de liquidez** contra o viés nas últimas `N` barras MTF;
3. seguido de **displacement + MSS** a favor do viés;
4. gerando **zona de interesse** (OB e/ou FVG) **em discount (bull) / premium (bear)** do dealing range, preferencialmente na OTE.

Score de confluência (0–100), transparente e configurável:
- viés HTF alinhado: +25
- sweep de pool relevante (PDH/PDL/EQH/EQL/session): +20
- displacement com FVG: +20
- zona em OTE: +15
- killzone ativa/próxima: +10
- ausência de evento high-impact nos próximos 30 min (EdgeFinder): +10
- score do EdgeFinder alinhado ao viés: +0/+10 (bônus opcional, marcado como `context`)

### 6.5 Alertas

| Tipo | Gatilho | Severidade |
|---|---|---|
| `ZONE_CREATED` | nova zona com score ≥ 60 | info |
| `PRICE_APPROACHING` | distância ao topo/fundo da zona ≤ `proximity_atr × ATR(14)` (default 0,5) **ou** ≤ `proximity_pct` | warning |
| `PRICE_IN_ZONE` | preço dentro da zona | high |
| `PRICE_AT_CE` | toca o Consequent Encroachment do FVG | high |
| `SWEEP_DETECTED` | sweep de pool relevante | info |
| `MSS_CONFIRMED` | CHoCH/BOS após sweep | warning |
| `ZONE_INVALIDATED` | fechamento além da zona | info |
| `KILLZONE_OPEN` | início de sessão com setups ativos ≥ 1 | info |

Regras: dedupe por `(account_key, symbol, timeframe, zone_id, alert_type)`; cooldown por zona (default 30 min); sem alertas para dados `stale`, `fixture` ou barra não fechada (exceto `PRICE_APPROACHING`, que usa o último tick e exige snapshot válido). Cada alerta carrega `explanation[]` (lista de confluências) e `chart_ref` (barras + estruturas para o desenho).

### 6.6 Persistência
- `zones` (`zone_id`, `account_key`, `canonical_symbol`, `broker_symbol`, `timeframe`, `kind`, `top`, `bottom`, `ce`, `bias`, `created_bar_time_utc`, `status: active|mitigated|invalidated`, `score`, `confluences[]`, `schema_version`).
- `alerts` (append-only; `alerts.v1.jsonl` + tabela).
- Estado do engine por `symbol×timeframe` com `last_closed_bar_time` para incrementalidade real (D-03).

### 6.7 Exposição
- Dash API (bridge-only): `GET /api/ict/zones?symbol=&timeframe=`, `GET /api/ict/alerts?since=`, `GET /api/ict/setups` (ranking por score), `GET /api/ict/health`.
- Dash UI: página “Alertas ICT” com ranking de setups, desenho SVG de barras + OB/FVG/EQH-EQL/dealing range/OTE, filtros por sessão/score; notificações (desktop/ntfy já existentes em `services/notifications`).

### 6.8 Não-objetivos
- Sem execução automática; sem SL/TP automáticos derivados de zonas.
- Sem dependência do provider pago do EdgeFinder para barras.
- Sem “backtest” do modelo nesta entrega (fase futura usando `trade_history` + `zones` para medir hit-rate real das zonas).

### 6.9 Riscos e mitigação
- **Falsos positivos**: score transparente + amostra mínima antes de considerar `edge`.
- **Símbolo divergente por corretora**: `broker_symbol` e `canonical_symbol` sempre juntos; unmapped explícito.
- **Carga no MT5**: `GET_RATES` cacheado por barra fechada; ciclo por timeframe (M15 a cada 15 min, H1 a cada hora); nunca no thread de safety.
- **Fuso horário**: barras em hora servidor; armazenar `server_offset` e UTC.

---

## 7. Implementation Plan

### Fase A — Higiene e fundação (1–2 dias)
1. `pytest.ini` raiz do Dash (`testpaths=tests`, `norecursedirs=edgefinder-clone`). (D-10)
2. EdgeFinder: remover fallback não atômico em `data/store.py`; teste. (E-03)
3. EdgeFinder: `jobs/refresh_worker.py` que agenda `persist_daily` e `persist_releases`; `run_edgefinder.bat` inicia worker → API → web; API sem threads de refresh (flag `EF_API_EMBEDDED_WORKERS=0` default). (E-01/E-02)
4. `shared-contracts/` + exportador `py -m api.aliases --export-json` no EdgeFinder; `instrument_identity` do Dash carrega o arquivo se existir. (§3.2)

Aceite: ambas as suítes verdes; API do EdgeFinder sem `threading.Thread` em `lifespan`.

### Fase B — Diário e analytics completos (2–3 dias)
1. Testes: aliases (`GOLD`→`XAUUSD`, `XAUUSDm`, símbolo desconhecido preservado), `TradeHistoryService._build_trades` com deals sintéticos multi-conta, `TradeAnalyticsService.analyze` (buckets, drawdown, edge).
2. D-07/D-08/D-09: abortar sync sem conta; `by_entry_hour`, `by_session`; UTC + hora servidor.
3. UI: página “Análise” (§5.2) + botão “Sincronizar histórico” (via `POST /api/trade-history/sync`, respeita gate de comandos).
4. Enriquecimento pós-fechamento no journal (sessão, evento macro, zonas ativas).

Aceite: analytics com duas contas fictícias consolida por `canonical_symbol` e separa por `account_key`.

### Fase C — SQLite operacional (2–3 dias)
1. `services/storage/sqlite_store.py` (WAL, migrações, escritor único = worker).
2. Migrar `trade_history`, `journal`, `commands_audit`, `alerts`, `zones`; manter JSON para config.
3. Importador one-shot dos JSON atuais; exportação CSV/JSON.

Aceite: `save_trade_snapshot` deixa de reescrever arquivo inteiro; testes de migração idempotente.

### Fase D — Motor ICT/SMC (3–5 dias)
1. Refatorar `SMCEngine`: pivôs confirmados, incrementalidade por barra fechada, timestamps de barra, invalidação por fechamento. (D-03/D-04)
2. Novos detectores: dealing range/EQ/OTE, displacement, breaker, PDH/PDL/PWH/PWL/session H/L, sweep.
3. Sequenciador de setup + score de confluência (§6.4) com pesos em config.
4. Testes golden com séries sintéticas (sweep→displacement→FVG em discount deve gerar setup; sem displacement não gera).

### Fase E — Alert worker + API + UI (3–4 dias)
1. Comando read-only `GET_RATES` no worker MT5 (cache por barra fechada).
2. `ict_alert_worker.py`: universo, agendamento por timeframe, proximidade, dedupe/cooldown, persistência, notificações.
3. Endpoints `/api/ict/*` (bridge-only, leitura do store).
4. UI “Alertas ICT”: ranking, gráfico SVG com zonas, filtros; integração com `context.v1.json`.
5. Data-health: por ativo (`mapped/unmapped`, idade da última barra, último alerta).

Aceite: com MT5 conectado em mercado fechado, worker gera zonas a partir de barras históricas e nenhum alerta `PRICE_*` (ticks stale); testes de dedupe/cooldown.

### Fase F — Contexto macro e fechamento do ciclo (2 dias)
1. Painel “Contexto EdgeFinder” no Dash; alertas anotados com evento/score.
2. Exportação `trade_history.v1.json` para o EdgeFinder (opcional).
3. Medição: hit-rate real de zonas × trades executados (base para fase futura de backtest).

### Ordem de prioridade
A → B → D → E → C → F. (C pode correr em paralelo a D/E, pois o store SQLite é consumido por ambos; se houver restrição de tempo, D/E podem iniciar em JSON e migrar na C.)

---

## 7.1 Status de implementação (2026-09-19)

| Fase | Status | Evidência |
|---|---|---|
| A — Higiene/fundação | ✅ | `pytest.ini` raiz; `data/store.py` sem fallback não atômico; `jobs/refresh_worker.py` (único escritor) + `EF_API_EMBEDDED_WORKERS=0`; `jobs/export_contracts.py` → `shared-contracts/{instrument_aliases,universe,context}.v1.json`; `instrument_identity` carrega o contrato (precedência contrato > interno > bruto; `distinct_instruments` nunca mesclados) |
| B — Diário/analytics | ✅ | `trade_enrichment.py` (servidor/UTC, sessão, killzone); `TradeHistoryService` v2 (abort sem conta, offset por tick); `TradeAnalyticsService` v2 (entrada/saída/sessão/killzone/duração/mês/heatmap/streaks); página **Análise**; `tests/test_trade_history_analytics.py` |
| C — SQLite WAL | ✅ | `services/storage/sqlite_store.py` (snapshots, trades, zones, setups, alerts, audit, kv); import one-shot dos JSON; export `trade_history.v1.json`; `tests/test_sqlite_store.py` |
| D — Motor ICT/SMC | ✅ | `services/ict/engine.py`: pivôs confirmados, BOS/CHoCH, OB (invalidação por fechamento), breaker, FVG/CE, EQH/EQL/PDH/PDL/PWH/PWL/session H/L, sweeps, displacement, dealing range EQ 50% + OTE 62–79%, killzones, sequenciador + score transparente; `tests/test_ict_engine.py` (golden) |
| E — Alert worker/API/UI | ✅ | `GET_RATES`/`GET_TICKS` (read-only, cache por barra) no runtime; `services/ict/alert_worker.py` (universo, dedupe/cooldown, tick fresco, notificações, `zones.v1.json`, data-health por ativo); `/api/ict/*`; página **Alertas ICT**; launcher; `tests/test_ict_alert_worker.py` |
| F — Contexto/fechamento | ✅ | `/api/context` + página **Contexto**; `POST /api/trade-history/export`; `/api/ict/hit-rate` (zonas × trades) |
| Extra — Hedging Pressure (EdgeFinder) | ✅ | `api/hedging_pressure_service.py` (HP por grupo, mapa de campos Legacy: commercial=hedgers / non-commercial=speculators, spreading excluído, causalidade por `published_date`, double sort, livro zero-cost Σ|w|=1 Σw=0, hold 126d, custos, kill switch), `jobs/persist_hedging_pressure.py`, `/api/hedging-pressure`, página **Hedging Pressure**; `tests/test_hedging_pressure.py` |

Pendências deliberadas: backtest de hit-rate das zonas depende de acumular zonas a partir de agora; o preço-proxy do estudo de Hedging Pressure é spot/CFD (sem roll yield), declarado no payload.

## 8. Critérios globais de aceite
- Nenhum import cruzado entre `edgefinder-clone/` e o restante do Dash (teste AST em ambos).
- Nenhum processo além do worker MT5 importa `MetaTrader5` (teste AST existente estendido ao alert worker).
- Todo payload persistido/compartilhado carrega `schema_version` e proveniência.
- Alertas nunca derivam de dados `fixture`/`stale`.
- Suítes: Dash `tests/` e EdgeFinder verdes; `npm run build` em ambos.
