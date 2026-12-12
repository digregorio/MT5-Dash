# MT5 Operational Console

Dashboard operacional para MetaTrader 5, composto por:

- **Operational Worker** (`services.operational_worker`): único processo autorizado a acessar o MT5; publica snapshots atômicos, executa comandos idempotentes, sincroniza histórico de deals e responde a comandos read-only de barras/ticks.
- **FastAPI bridge-only** (`api.main`): não importa nem acessa o MT5; lê snapshots, enfileira comandos e lê o store SQLite.
- **ICT Alert Worker** (`services.ict.alert_worker`) + **AI Reviewer** (`services.ict.ai_reviewer`): processos próprios, sem `MetaTrader5`, que identificam estruturas ICT/SMC (OB, breaker, FVG/CE, liquidez, sweeps, displacement, dealing range/OTE, killzones, PO3) e sinais DEMA Supertrend, e avaliam ideias em modo sombra com corrida multi-modelo + adaptador Drex (`docs/IA.md`). **Não executam ordens.**
- **React + Vite**: interface oficial em `http://127.0.0.1:5173` com as páginas Dashboard operacional, Análise de trades, Alertas ICT/SMC, Value Profile, Centro de Comando IA, Contexto EdgeFinder e Calendário.
- **SQLite WAL** (`data/ops.sqlite`): snapshots, histórico de trades, zonas, barras ICT, setups, ideias, revisões IA, decisões Drex, alertas e auditoria. JSON permanece apenas para configuração.
- **EdgeFinder clone** (`edgefinder-clone/`): sistema separado, sem import cruzado. Contratos em `shared-contracts/`: produzidos pelo EdgeFinder (`instrument_aliases.v1.json`, `universe.v1.json`, `context.v1.json` via `edgefinder-clone/jobs/export_contracts.py` — quando ausentes, o Dash opera em fallback interno e `GET /api/context` retorna `unavailable`) e exportados pelo Dash (`trades_history.v1.json` sob demanda em `POST /api/trade-history/export`). Um eventual arquivo residual `shared-contracts/zones.v1.json` é artefato histórico — o export periódico foi removido e a leitura de zonas é feita do SQLite.

## Estado atual da resiliência e telemetria

- Se o MT5 cair, o worker mantém o processo ativo e a API entrega o último snapshot com `stale_data`, `last_ok_age` e `per_section_age`. Falhas do poll preservam as últimas seções de diário, alertas e estatísticas, além de conta/posições last-good.
- `/health` diferencia disponibilidade do worker e conexão do MT5. `mt5_queues` divulga profundidade high/bulk, volume de descartes bulk e médias de tempo de espera e execução (`queue_wait_ms`/`execution_ms`). Como chamadas nativas já iniciadas não são preemptíveis, acompanhe estes números durante varreduras ICT.
- Alertas ICT são leitura/observação; decisões de execução seguem o worker único e o gate explícito `OPERATIONAL_ALLOW_COMMANDS`.
- **Watermark por símbolo/TF** (`ict_watermarks` + `GET /api/ict/health`): `last_attempt/last_success/last_closed_bar` separados do `state` do processo — mercado aberto e parado não pinta verde (`fresh/stale/waiting/market_closed`).
- **Outbox transacional** (`ict_outbox`): ideia + alerta + outbox na mesma transação antes de qualquer push; falha de escrita não gera push nem consome o setup (`known_setups` só avança após persistir). Transições antigas (`occurred_at` além de `ICT_CATCHUP_MINUTES`) viram `catch_up`: registradas como histórico, nunca como alerta acionável.
- **Automações sem teto de exposição por padrão:** o gate pré-trade (`services/pre_trade_risk.py`) existe mas os limites `PRE_TRADE_MAX_POSITIONS`/`PRE_TRADE_MAX_DD_PCT` nascem em 0 (desligados) — armar proteções e definir TP/SL nunca é recusado por contagem de posições ou drawdown, salvo opt-in explícito do operador via env. Comandos `CLOSE_*` nunca são barrados.
- **Teto diário por braço de IA** (`ICT_AI_MAX_PER_ARM_PER_DAY`): cada modelo da corrida tem orçamento próprio, além do teto global; Drex sem teto horário segue opt-in explícito do operador (`DREX_BUDGET_UNLIMITED`), agora limitado pelo teto por braço.
- **Revisão de IA por estágio** (Fase 3): o revisor avalia a ideia em cada transição de estágio (`armada`/`na_zona`/`confirmada`) com hash próprio por estágio; hoje `armada` + `confirmada` via `ICT_AI_CANDIDATE_STATES`.
- **Sombra prospectiva + promoção pré-registrada** (Fases 3/5, `services/ict/shadow.py`): E[R](operar) vs E[R](aguardar), comparação pareada v2×v3 (`paired_v2v3`) e decisão advisory `promotion` — nunca liga o gate sozinha, exige aprovação humana. Critérios: `ICT_SHADOW_MIN_LABELLED` (100) + `ICT_SHADOW_MIN_PAIRED` (30).
- **Tester automático** (Fase 4, `services/ict/tester.py`, opt-in): replay causal de um símbolo por ciclo em round-robin (`ICT_AUTO_BACKFILL_ENABLED`, `ICT_AUTO_BACKFILL_HOURS`), relatório em `/api/ict/tester` e disparo manual `POST /api/ict/tester/run` (MT5-free).
- **Kill por drift** (Fase 4, `services/ict/drift.py`): E[R] recente vs baseline por (símbolo, TF) em `/api/ict/drift`; a regra `drift` em `ProtectionManager` só muta com `ICT_PROT_DRIFT_ENABLED=true` (diagnóstico sempre disponível).
- **R com custos** (Fase 4): `outcome_stats` inclui `exp_r_net` (E[R] menos `ICT_COST_R`, default 0,05R) ao lado do bruto.
- O EdgeFinder funciona isoladamente; seus contratos de contexto podem ficar desatualizados quando o worker de refresh próprio estiver offline. Consulte o estado em `edgefinder-clone/README.md`.
- `legacy/streamlit-dashboard/` é arquivo histórico e não pertence ao runtime. Não executar nem importar.
- `recovered-worktrees/` contém cópias de recuperação e não pertence ao runtime. Não usar como fonte de código ou validação.

## Inicialização

No Windows, com o MetaTrader 5 aberto e conectado:

```text
run_dashboard.bat
```

Ordem: worker MT5 → API → ICT alert worker → frontend. Logs: `worker.log`, `api.log`, `logs/ict_alerts.log`, `web.log`.

Para o contexto do EdgeFinder (scores, calendário, aliases), inicie também `edgefinder-clone/run_edgefinder.bat`; o worker de refresh dele exporta os contratos para `shared-contracts/` a cada 15 min.

## Execução manual

```bash
py -3.14 -m services.operational_worker    # 1) único dono do MT5
py -3.14 -m uvicorn api.main:app --host 127.0.0.1 --port 8000 --loop asyncio:SelectorEventLoop
py -3.14 -m services.ict.alert_worker      # opcional: --once para um ciclo
npm install && npm run dev -- --host 127.0.0.1
```

> **Loop do uvicorn (Windows):** o `--loop asyncio:SelectorEventLoop` é obrigatório. O padrão do uvicorn no Windows (`ProactorEventLoop`) fecha permanentemente o socket de escuta quando um cliente reseta uma conexão durante o `accept` (WinError 64): o processo continua vivo sem escutar a porta 8000 e o dash exibe “Falha na API” até reiniciar. Todos os lançadores (`.bat`) já incluem a flag; `tests/test_launchers_loop_flag.py` falha se algum comando de lançamento perder a flag.

> **Interprete:** use Python **3.14**. O launcher `py`/`python` deste PC aponta para o Python 3.15, que não tem as dependências instaladas nem wheel do `MetaTrader5`. Se preferir, troque `py -3.14` por um venv criado com 3.14.

Não execute dois workers MT5 para o mesmo diretório de bridge (o lock `worker.owner` rejeita o segundo e recupera locks de processos mortos).

## Diário automático e histórico

- Cada posição é registrada na abertura, acompanhada e finalizada com deals MT5 (resultado líquido, MFE/MAE, sessão/killzone de entrada e saída).
- `SYNC_HISTORY` (botão “Sincronizar histórico MT5” na página Análise) importa `history_deals_get` e normaliza por `account_key = broker:login:server`, `broker_symbol` e `canonical_symbol` (GOLD / XAUUSDm / XAUUSD.pro → XAUUSD). Idempotente; horários em hora do servidor e UTC.
- A página **Análise** consolida contas e corretoras: P/L por ativo, hora de entrada/saída, sessão, killzone, dia da semana, direção, duração, mês; heatmap; curva acumulada com drawdown; candidatos a edge e clusters de perda (com aviso de amostra pequena).

## Alertas ICT/SMC

Configuração em `.env` (`ICT_*`). Universo = `shared-contracts/universe.v1.json` ∩ símbolos da corretora (resolvidos por alias) ∪ watchlist. Alertas: `ZONE_CREATED`, `SETUP_READY`, `PRICE_APPROACHING`, `PRICE_IN_ZONE`, `PRICE_AT_CE`, `SWEEP_DETECTED`, `MSS_CONFIRMED`, `ZONE_INVALIDATED`, `KILLZONE_OPEN`; dedupe e cooldown por zona; alertas `PRICE_*` exigem tick fresco e snapshot válido; dados `fixture`/`stale` nunca alimentam alertas. Notificações usam os providers existentes (desktop / ntfy).

## Diagnóstico ICT Value Profile — Fase A

A aba dedicada **Value Profile** (`#vp`) mede POC/VAH/VAL da sessão NY anterior sobre ideias ICT já existentes. A aba **Alertas ICT/SMC** permanece focada em ideias, gráfico, resultado medido e feed. O POST apenas enfileira; o worker ICT processa blocos resumíveis de até 2 s com barras M15 cacheadas, e API/UI leem os artefatos persistidos no schema 16. Progresso e comparação primária ficam visíveis; observações, diagnósticos secundários e histórico/Fases B/C começam recolhidos. Ao abrir uma observação, a UI retorna à ideia em `#ict/<idea_id>` e preserva a execução selecionada para a camada opcional **VP anterior** no gráfico.

A Fase A não muda ideias, pools, alvos, scores, modelos, replay ou notificações e não cria rótulo fixo de 2R. `ICT_VP_SYMBOLS={}` é o padrão seguro: sem configuração revisada por ativo, as observações são excluídas explicitamente. Tick volume proporcional não é volume real nem liquidez de book. Fases B/C permanecem não implementadas. Operação, métricas, exclusões e gates completos: `docs/ICT_VALUE_PROFILE_DIAGNOSTIC.md`.

## Endpoints principais

- `GET /health`, `GET /api/snapshot`, `GET /api/positions`, `POST /api/commands`
- `GET /api/trade-journal`, `GET /api/trade-history`, `GET /api/trade-analytics`, `GET /api/trade-analytics/filters`, `POST /api/trade-history/sync`, `POST /api/trade-history/export`
- `GET /api/ict/health`, `GET /api/ict/setups`, `GET /api/ict/zones`, `GET /api/ict/alerts`, `GET /api/ict/ideas`, `GET /api/ict/chart`, `GET /api/ict/hit-rate`
- `POST /api/ict/vp/diagnostic/runs`, `GET /api/ict/vp/diagnostic`, `GET /api/ict/vp/diagnostic/observations`, `GET /api/ict/vp/diagnostic/observations/{idea_id}`
- `GET /api/ict/chart?...&vp_run_id=...` aceita o run VP opcional e acrescenta `value_profile` nullable; o relatório GET do diagnóstico também expõe as chaves aditivas `source` e `kind`.
- `GET /api/ict/ai/status`, `GET /api/ict/ai/command`, `GET /api/ict/ai/reviews`, `POST /api/ict/ai/review/{idea_id}`, `POST /api/ict/ai/drex-query`, `POST /api/ict/ai/drex-scan`
- `GET /api/context`, `GET /api/storage`

## Documentação complementar

- `docs/OFFICIAL_SOURCE_OF_TRUTH.md` — regras operacionais e fronteiras arquiteturais canônicas
- `docs/ICT_VALUE_PROFILE_DIAGNOSTIC.md` — runbook da Fase A, configuração sintética, sessão/cobertura, métricas, exclusões, limitações e gates B/C
- `docs/forensics/2026-12-02-ict-value-profile-diagnostic-verification.md` — evidência da regressão e aceite operacional pendente
- `docs/IA.md` — camada de IA revisora (`ict-review-input-v2` / `review_v2.py`), corrida sombra multi-modelo e integração Drex
- `docs/AI_AGENT_LENS_ANALISE_INTEGRACAO.md` — auditoria forense da arquitetura e plano de integração de contexto técnico determinístico (`market-context.v1` / `ict-review-input-v3`)

## Configuração

Copie `.env.example` para `.env`:

```env
MT5_PATH=
MT5_LOGIN=
MT5_PASSWORD=
MT5_SERVER=
OPERATIONAL_ALLOW_COMMANDS=false        # fail-closed; habilite só para operar
OPERATIONAL_SNAPSHOT_MAX_AGE=5
OPERATIONAL_COMMAND_TIMEOUT=30
MT5_SERVER_UTC_OFFSET_HOURS=2           # corrigido por tick (DST) quando possível
SHARED_CONTRACTS_DIR=                   # default: ./shared-contracts
ICT_ALERTS_ENABLED=true
ICT_TIMEFRAMES=H4,H1,M15
ICT_HTF_TIMEFRAME=H4
ICT_IDEA_MIN_SCORE=55                   # limiar real de criação de ideia ICT
ICT_NOTIFY_MIN_SCORE=70                 # limiar real de notificação
ICT_PROXIMITY_ATR=0.5
ICT_ALERT_COOLDOWN_SECONDS=1800
ICT_CATCHUP_MINUTES=360          # além disto, transição vira histórico (sem push)
ICT_AI_MAX_PER_ARM_PER_DAY=2500  # teto diário por braço de IA (0 = desligado)
PRE_TRADE_MAX_POSITIONS=0       # pré-trade risk antes de armar (0 = desligado)
PRE_TRADE_MAX_DD_PCT=0.0        # drawdown % máx. antes de armar (0 = desligado)
ICT_COST_R=0.05                  # custo por trade em R p/ exp_r_net (0 = desligado)
ICT_PROT_DRIFT_ENABLED=false     # true ativa a regra `drift` (mute por evidência)
ICT_AUTO_BACKFILL_ENABLED=false  # true agencia o tester automático (replay causal)
ICT_SHADOW_MIN_LABELLED=100      # sombra: amostra p/ E[R] operar vs aguardar
ICT_SHADOW_MIN_PAIRED=30         # paridade v2×v3 mínima p/ promoção
ICT_VP_DIAGNOSTIC_ENABLED=true   # hook da Fase A; trabalho só após fila explícita
ICT_VP_DIAGNOSTIC_MAX_SECONDS=2.0 # orçamento cooperativo por bloco
ICT_VP_MIN_COVERAGE=0.90         # cobertura M15 mínima da sessão anterior
ICT_VP_MAX_BINS=512              # exclusão explícita acima do limite
ICT_VP_SYMBOLS={}                # JSON por ativo; exemplos somente no runbook
OPS_SQLITE_PATH=                        # default: data/ops.sqlite
```

Automações iniciam sempre **desarmadas** após restart. Ao salvar um plano habilitado, o worker obtém uma amostra fresca e tenta armá-lo; a UI só informa proteção ativa após confirmação do worker. O botão de armamento permanece disponível para rearmamento explícito.

## Desenvolvimento

```bash
npm run build
py -3.14 -m pytest -q      # pytest.ini isola tests/ do edgefinder-clone
```

Regras verificadas por teste: nenhum processo além do worker importa `MetaTrader5`; API, alert worker e analytics não importam `operational_runtime`; nenhum import cruzado com `edgefinder-clone`.
