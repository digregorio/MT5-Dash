# MT5 Operational Console

Dashboard operacional para MetaTrader 5, composto por:

- **Operational Worker** (`services.operational_worker`): único processo autorizado a acessar o MT5; publica snapshots atômicos, executa comandos idempotentes, sincroniza histórico de deals e responde a comandos read-only de barras/ticks/ativos.
- **FastAPI bridge-only** (`api.main`): não importa nem acessa o MT5; lê snapshots, enfileira comandos e lê o store SQLite.
- **ICT Alert Worker** (`services.ict.alert_worker`) + **AI Reviewer** (`services.ict.ai_reviewer`): processos próprios, sem `MetaTrader5`, que identificam estruturas ICT/SMC e sinais DEMA Supertrend e avaliam ideias em modo sombra com adaptador Drex e braços LLM configuráveis (`docs/IA.md`). **Não executam ordens.**
- **React + Vite**: interface oficial em `http://127.0.0.1:5173` com Dashboard operacional, Análise de trades, Alertas ICT/SMC, Value Profile, Centro de Comando IA, Contexto EdgeFinder, Calendário, Estratégias e Sons e alertas.
- **SQLite WAL** (`data/ops.sqlite`, schema atual 17): fonte principal para histórico, zonas, barras ICT, setups, ideias, revisões IA, decisões Drex, alertas e auditoria. **JSON/JSONL** ainda é usado no bridge, configuração e estados operacionais específicos — como diário, ciclo, sync, profit tracking e trilhas de alertas; portanto, não é correto afirmar que JSON permanece apenas para configuração.
- **EdgeFinder clone** (`edgefinder-clone/`): sistema separado, sem import cruzado. Contratos em `shared-contracts/`: produzidos pelo EdgeFinder (`instrument_aliases.v1.json`, `universe.v1.json`, `context.v1.json` via `edgefinder-clone/jobs/export_contracts.py`; quando ausentes, o Dash opera em fallback interno e `GET /api/context` retorna `unavailable`) e exportados pelo Dash (**`trade_history.v1.json`** sob demanda em `POST /api/trade-history/export`). Um eventual `shared-contracts/zones.v1.json` é artefato histórico; zonas são lidas do SQLite.

## Estado atual da resiliência e telemetria

- Se o MT5 cair, o worker mantém o processo ativo e a API entrega o último snapshot com `stale_data`, `last_ok_age` e `per_section_age`. Falhas do poll preservam as últimas seções válidas.
- `/health` diferencia disponibilidade do worker e conexão do MT5. `mt5_queues` divulga profundidade high/bulk, descartes e tempos de espera/execução.
- Alertas ICT são leitura/observação; decisões de execução seguem o worker único e o gate explícito `OPERATIONAL_ALLOW_COMMANDS`.
- **Watermark por símbolo/TF** (`ict_watermarks` + `GET /api/ict/health`): `last_attempt/last_success/last_closed_bar` separados do `state` do processo — mercado aberto e parado não pinta verde (`fresh/stale/waiting/market_closed`).
- **Outbox transacional** (`ict_outbox`): ideia + alerta + outbox na mesma transação antes de qualquer push; falha de escrita não gera push nem consome o setup (`known_setups` só avança após persistir). Transições antigas viram `catch_up` quando excedem `max(ICT_CATCHUP_MINUTES, 2 × duração do timeframe)`; ficam como histórico, nunca como alerta acionável.
- **Automações sem teto de exposição por padrão:** o gate pré-trade (`services/pre_trade_risk.py`) existe, mas os limites `PRE_TRADE_MAX_POSITIONS`/`PRE_TRADE_MAX_DD_PCT` nascem em 0 (desligados) — armar proteções e definir TP/SL nunca é recusado por contagem de posições ou drawdown, salvo opt-in explícito do operador via env. Comandos `CLOSE_*` nunca são barrados; o kill-switch sempre funciona. Recusa de risco (quando opt-in ativo) trava o rearme automático até save/arm explícito.
- **Budget dos LLMs:** `vyce_client.chat` aplica limites diário global e diário por braço (`ICT_AI_MAX_PER_ARM_PER_DAY`); `AiReviewer._hour_slot()` aplica o teto horário global no loop do reviewer. `DREX_BUDGET_UNLIMITED` permanece opt-in explícito do operador; o caminho Drex não passa pelos limites do transporte e não elimina o gate horário global — não presumir enforcement operacional do Drex.
- **Revisão de IA por estágio:** hash próprio por estágio; default de `ICT_AI_CANDIDATE_STATES` é `armada,na_zona`. **Prompts v2/v3:** `ict-review-input-v2` é o default; `ICT_REVIEW_PROMPT_VERSION=v3` seleciona `ict-review-input-v3` para braços LLM. Drex mantém sua bateria própria.
- **Sombra prospectiva + promoção pré-registrada** (Fases 3/5, `services/ict/shadow.py`): E[R](operar) vs E[R](aguardar), comparação pareada v2×v3 (`paired_v2v3`) e decisão advisory `promotion` — nunca liga o gate sozinha, exige aprovação humana. Critérios: `ICT_SHADOW_MIN_LABELLED` (100) + `ICT_SHADOW_MIN_PAIRED` (30).
- **Tester automático** (Fase 4, `services/ict/tester.py`, opt-in): replay causal de um símbolo por ciclo em round-robin (`ICT_AUTO_BACKFILL_ENABLED`, `ICT_AUTO_BACKFILL_HOURS`), relatório em `/api/ict/tester` e disparo manual `POST /api/ict/tester/run` (MT5-free). **Kill por drift** (Fase 4, `services/ict/drift.py`): E[R] recente vs baseline por (símbolo, TF) em `/api/ict/drift`; a regra `drift` em `ProtectionManager` só muta com `ICT_PROT_DRIFT_ENABLED=true` (diagnóstico sempre disponível).
- **R com custos** (Fase 4): `outcome_stats` inclui `exp_r_net` (E[R] menos `ICT_COST_R`, default 0,05R) ao lado do bruto.
- O EdgeFinder funciona isoladamente; seus contratos de contexto podem ficar desatualizados quando o worker de refresh próprio estiver offline. Consulte o estado em `edgefinder-clone/README.md`.
- `legacy/streamlit-dashboard/` é arquivo histórico e não pertence ao runtime. Não executar nem importar. `recovered-worktrees/` contém cópias de recuperação e não pertence ao runtime. Não usar como fonte de código ou validação.

## Inicialização

No Windows, com o MetaTrader 5 aberto e conectado:

```text
run_dashboard.bat
```

O launcher usa Python 3.14, reconstrói o frontend e aguarda worker/API antes de abrir o restante da stack. Em inicialização limpa, inicia sete entry points que representam **oito papéis**, pois o supervisor ICT cria o worker filho:

| Papel | Log principal |
|---|---|
| Worker operacional MT5 | `worker.log` |
| API FastAPI | `api.log` |
| Supervisor ICT + worker ICT filho | `logs/ict_alerts.log` |
| AI reviewer | `logs/ict_ai.log` |
| Reconciliação forense | `logs/forensic.log` |
| Calendar refresh | `logs/calendar.log` |
| Frontend React/Vite | `web.log` |

Para parar a stack, `stop_dashboard.bat` tem **alcance global**: encerra todas as instâncias de Vite Preview, listeners nas portas 5173–5175/8000 e processos com os mesmos nomes de módulo, sem restringir o diretório de origem. Isso pode incluir EdgeFinder ou outro checkout; use-o somente quando essa parada ampla for intencional. A correção para PIDs/ownership registrados pelo launcher está pendente em `docs/STATUS.md`. Pré-requisitos estão em `QUICK_START.md`.

Para o contexto do EdgeFinder, inicie também `edgefinder-clone/run_edgefinder.bat`; o worker próprio exporta os contratos a cada 15 minutos.

## Execução manual de subsistemas

Estes comandos são úteis em desenvolvimento, mas **não reproduzem todos os oito papéis do launcher canônico**:

```bash
py -3.14 -m services.operational_worker    # 1) único dono do MT5
py -3.14 -m uvicorn api.main:app --host 127.0.0.1 --port 8000 --loop asyncio:SelectorEventLoop
py -3.14 -m services.ict.alert_worker      # opcional: --once para um ciclo
npm install && npm run dev -- --host 127.0.0.1
```

> **Loop do uvicorn (Windows):** o `--loop asyncio:SelectorEventLoop` é obrigatório. O padrão do uvicorn no Windows (`ProactorEventLoop`) fecha permanentemente o socket de escuta quando um cliente reseta uma conexão durante o `accept` (WinError 64): o processo continua vivo sem escutar a porta 8000 e o dash exibe “Falha na API” até reiniciar. Todos os lançadores (`.bat`) já incluem a flag; `tests/test_launchers_loop_flag.py` falha se algum comando de lançamento perder a flag.

> **Interpretador:** use Python **3.14**. Neste host, `py -3` aponta para Python 3.15 sem as dependências nem wheel do `MetaTrader5`. Se preferir, use um venv criado com 3.14.

Não execute dois workers MT5 para o mesmo diretório de bridge; o lock `worker.owner` rejeita o segundo e recupera locks de processos mortos.

## Diário automático e histórico

- Cada posição é registrada na abertura, acompanhada e finalizada com deals MT5, incluindo resultado líquido, MFE/MAE e sessão/killzone.
- `SYNC_HISTORY` importa `history_deals_get` e normaliza por `account_key`, `broker_symbol` e `canonical_symbol`. A importação é idempotente e preserva hora do servidor/UTC.
- A página **Análise** consolida contas e corretoras sem somar moedas incompatíveis; deduplica por `(account_key, position_id)` e dá prevalência ao histórico reconciliado.

## Alertas ICT/SMC

Configuração em `.env` (`ICT_*`). Universo = `shared-contracts/universe.v1.json` ∩ símbolos da corretora ∪ watchlist.

O fluxo vigente acompanha o ciclo das ideias e emite:

- `IDEA_ARMED`, `IDEA_IN_ZONE`, `IDEA_CONFIRMED`;
- `IDEA_TARGET`, `IDEA_STOP`, `IDEA_TIMEOUT`, `IDEA_CANCELLED`.

Sweeps/MSS são feed-only: alimentam o feed estrutural e não são o antigo contrato de alertas de proximidade. Eventos `ZONE_CREATED`, `SETUP_READY`, `PRICE_*` e `ZONE_INVALIDATED` não devem ser apresentados como alertas ativos. `ICT_PROXIMITY_ATR`, `ICT_ALERT_COOLDOWN_SECONDS` e `ICT_PRICE_ALERTS_PER_DAY` permanecem declarados, mas não têm consumidor de produção no HEAD; sua remoção/reintrodução está pendente em `docs/STATUS.md`.

Dados `fixture`/`stale` não alimentam alertas acionáveis. ICT permanece desktop-only por padrão; ntfy ICT exige opt-in separado por `ICT_NOTIFY_NTFY`.

## Diagnóstico ICT Value Profile — Fase A

A aba **Value Profile** (`#vp`) mede POC/VAH/VAL da sessão NY anterior sobre ideias ICT existentes. O POST apenas enfileira; o worker ICT processa blocos resumíveis com barras M15 cacheadas, e API/UI leem os artefatos persistidos. As tabelas VP foram introduzidas no schema 16; o schema atual do store é 17.

A Fase A não muda ideias, pools, alvos, scores, modelos, replay ou notificações e não cria rótulo fixo de 2R. O default de código `ICT_VP_SYMBOLS={}` não tem fallback; o mapa medido presente em `.env.example` ainda exige revisão por ativo e não representa aceite. Tick volume proporcional não é volume real nem liquidez de book. Fases B/C permanecem **não implementadas**.

Runs locais podem existir, mas **runs concluídos não equivalem a aceite operacional**. Nenhuma contagem de outro checkout foi importada para esta integração. Consulte os gates em `docs/STATUS.md` e `docs/ICT_VALUE_PROFILE_DIAGNOSTIC.md`.

## Endpoints principais

- `GET /health`, `GET /api/snapshot`, `GET /api/positions`, `POST /api/commands`, `GET /api/automation`.
- `GET /api/trade-journal`, `GET /api/trade-history`, `GET /api/trade-analytics`, `GET /api/trade-analytics/filters`, `POST /api/trade-history/sync`, `POST /api/trade-history/export`.
- `GET /api/ict/health`, `GET /api/ict/setups`, `GET /api/ict/zones`, `GET /api/ict/alerts`, `GET /api/ict/ideas`, `GET /api/ict/chart`, `GET /api/ict/hit-rate`.
- `POST /api/ict/vp/diagnostic/runs`, `GET /api/ict/vp/diagnostic`, `GET /api/ict/vp/diagnostic/observations`, `GET /api/ict/vp/diagnostic/observations/{idea_id}`.
- `GET /api/ict/chart?...&idea_id=...&vp_run_id=...`: `idea_id` é necessário para consultar a observação e `vp_run_id` seleciona o run; a resposta acrescenta `value_profile` nullable.
- `GET /api/ict/ai/status`, `GET /api/ict/ai/command`, `GET /api/ict/ai/reviews`, `POST /api/ict/ai/review/{idea_id}`, `POST /api/ict/ai/drex-query`, `POST /api/ict/ai/drex-scan`.
- Estratégias: família `/api/dema-supertrend/*`.
- Sons e alertas: famílias `/api/sounds/*` e `/api/alerts*`.
- `GET /api/context`, `GET /api/storage`, `GET /api/forensic-reconciliation`.

## Documentação complementar

- `docs/README.md` — índice e regras de governança documental.
- `docs/STATUS.md` — estado vigente, pendências, evidências e rejeições.
- `docs/DECISIONS.md` — ADRs e antipadrões que não devem ser reintroduzidos.
- `docs/OFFICIAL_SOURCE_OF_TRUTH.md` — regras operacionais e fronteiras arquiteturais canônicas.
- `docs/ICT_VALUE_PROFILE_DIAGNOSTIC.md` — runbook normativo da Fase A.
- `docs/IA.md` — camada de IA, revisão v2/v3 e integração Drex.
- `docs/history/AI_AGENT_LENS_ANALISE_INTEGRACAO.md` — análise histórica da integração parcial de contexto.
- `docs/forensics/2026-12-10-consolidation-hardening-baseline.md` — baseline falha do HEAD, não evidência de suíte verde.

## Configuração

Copie `.env.example` para `.env` e revise os valores. O template é fail-closed para comandos e ntfy; a configuração persistida/local não equivale a autorização operacional.

```env
MT5_PATH=
MT5_LOGIN=
MT5_PASSWORD=
MT5_SERVER=
OPERATIONAL_ALLOW_COMMANDS=false        # fail-closed; habilite só para operar
OPERATIONAL_AUTO_DISABLE_WHEN_FLAT=true # desarma após ciclo com posição; preserva pré-configuração flat
OPERATIONAL_SNAPSHOT_MAX_AGE=5
OPERATIONAL_COMMAND_TIMEOUT=30
NTFY_ENABLED=false
NTFY_TOPIC=
MT5_SERVER_UTC_OFFSET_HOURS=2           # corrigido por tick (DST) quando possível
CALENDAR_REFRESH_HOURS=168
SHARED_CONTRACTS_DIR=shared-contracts
ICT_ALERTS_ENABLED=true
ICT_TIMEFRAMES=H4,H1,M15
ICT_HTF_TIMEFRAME=H4
ICT_IDEA_MIN_SCORE=55                   # limiar real de criação de ideia ICT
ICT_NOTIFY_MIN_SCORE=70                 # limiar real de notificação
ICT_NOTIFY_NTFY=false                   # opt-in separado para ntfy ICT
ICT_PROXIMITY_ATR=0.5                   # legado sem consumidor no HEAD
ICT_ALERT_COOLDOWN_SECONDS=1800         # legado sem consumidor no HEAD
ICT_CATCHUP_MINUTES=360                 # efetivo: max(valor, 2 × duração do TF)
ICT_AI_CANDIDATE_STATES=armada,na_zona
ICT_AI_MAX_PER_ARM_PER_DAY=2500         # teto diário por braço de IA (0 = desligado)
PRE_TRADE_MAX_POSITIONS=0               # pré-trade risk antes de armar (0 = desligado)
PRE_TRADE_MAX_DD_PCT=0.0                # drawdown % máx. antes de armar (0 = desligado)
ICT_COST_R=0.05                         # custo por trade em R p/ exp_r_net (0 = desligado)
ICT_PROT_DRIFT_ENABLED=false            # true ativa a regra `drift` (mute por evidência)
ICT_AUTO_BACKFILL_ENABLED=false         # true agencia o tester automático (replay causal)
ICT_SHADOW_MIN_LABELLED=100             # sombra: amostra p/ E[R] operar vs aguardar
ICT_SHADOW_MIN_PAIRED=30                # paridade v2×v3 mínima p/ promoção
ICT_VP_DIAGNOSTIC_ENABLED=true          # hook da Fase A; trabalho só após fila explícita
ICT_VP_DIAGNOSTIC_MAX_SECONDS=2.0       # orçamento cooperativo por bloco
ICT_VP_MIN_COVERAGE=0.90                # cobertura M15 mínima da sessão anterior
ICT_VP_MAX_BINS=512                     # exclusão explícita acima do limite
ICT_VP_SYMBOLS={}                       # JSON por ativo; exemplos somente no runbook
OPS_SQLITE_PATH=                        # default: data/ops.sqlite
```

**Salvar um plano habilitado tenta armar** no worker. O runtime em memória começa desarmado, mas `AutomationWatch` pode rearmar um plano habilitado persistido após restart/reconnect com amostra válida; falha de fechamento latched e `risk_blocked` não rearmam automaticamente. Uma pré-configuração criada com a conta flat pode ser preservada; após um ciclo que já teve posição, leitura autoritativa flat desarma/limpa conforme a máquina de estados. Opt-out via `OPERATIONAL_AUTO_DISABLE_WHEN_FLAT=false`.

## Desenvolvimento e validação

```bash
py -3.14 -m pytest -q
npm run build
node --test tests/ict_vp_chart.test.mjs tests/ict_vp_diagnostic.test.mjs tests/ict_vp_navigation.test.mjs
```

Não existe script `npm test`; os testes Node são executados diretamente. Regras verificadas por teste: nenhum processo além do worker importa `MetaTrader5`; API, alert worker e analytics não importam `operational_runtime`; nenhum import cruzado com `edgefinder-clone`.
