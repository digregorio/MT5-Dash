# Fonte oficial do projeto

`C:\Users\aland\Metatrader Dash\MT5-Dash` é a árvore oficial de desenvolvimento e execução. A referência antiga a `D:\Downloads\MetaTrader Dash` está `superseded`; documentos que ainda a mencionam são históricos.

O estado por feature e as pendências de aceite estão em [`STATUS.md`](STATUS.md); decisões e substituições estão em [`DECISIONS.md`](DECISIONS.md).

## Regras operacionais

- A API e o dashboard devem ser iniciados a partir desta árvore. Uma porta aberta não prova qual checkout está servindo o navegador.
- `services.operational_worker` é o único dono da conexão MT5. A API somente lê snapshots e enfileira comandos no bridge.
- Automação financeira usa exclusivamente `AutomationControl` + `AutomationRepository` + `AutomationWatch` no worker operacional e o console React atual. Streamlit e `TradeAutomation` estão fora de operação e não devem ser usados como referência financeira.
- Investigações de proteção começam pelo estado real do worker, `automation_events.jsonl`, snapshot e confirmação no MT5. Código no disco não prova código carregado; estado salvo não prova proteção executando.
- **Salvar um plano habilitado tenta armar** no worker contra amostra fresca e risco pré-trade. Falha de infraestrutura/instalação revoga os switches; recusa `PRE_TRADE_RISK` preserva o plano e trava o rearme automático até save/arm explícito.
- O runtime em memória começa desarmado, mas `AutomationWatch` pode rearmar plano habilitado persistido após **restart/reconnect** com amostra válida. Falha de fechamento latched não é rearmada; desarme explícito não é sobrescrito no ciclo seguinte do mesmo processo.
- **Conta flat depende do ciclo:** uma **pré-configuração** criada enquanto a conta já estava flat pode permanecer armada para a próxima operação. O desarme/limpeza ocorre quando o escopo já teve posição/fechamento ou no tratamento de plano stale da operação encerrada. Opt-out via `OPERATIONAL_AUTO_DISABLE_WHEN_FLAT=false`.
- `PRE_TRADE_MAX_POSITIONS` e `PRE_TRADE_MAX_DD_PCT` limitam o armamento, não os comandos `CLOSE_*`; o kill-switch não é bloqueado por exposição ou drawdown.
- Dados inválidos ou indisponíveis preservam o último snapshot válido e bloqueiam decisões destrutivas; desconhecido não é zero nem flat.

## ICT / SMC — fonte canônica da aba Alertas

- Fonte canônica: `services/ict/engine.py` + `services/ict/alert_worker.py` + `services/storage/sqlite_store.py` + `api/main.py:/api/ict/*` + `src/pages/IctAlerts.jsx` + contratos `shared-contracts/*.json`.
- `services/smart_money_automation/*` (`SMCEngine`, `StandardSMCStrategy`, `SMCLiquidityRaidsStrategy`) permanece legado/propostas e não alimenta a aba ICT. `TradeExecutor.auto_execution_enabled` permanece `False` nesse legado.
- `services/realtime_scanner.py` tem papel residual no runtime operacional atual, mas **também não alimenta a aba ICT**; não deve ser confundido com o motor canônico nem classificado como arquivo totalmente morto.
- Alertas ICT são identificação, nunca execução. O worker ICT envia somente comandos read-only `GET_RATES`, `GET_TICKS` e `GET_ASSETS` via bridge; modo `structural-only` em `DEGRADED` continua válido.
- O fluxo vigente emite eventos de ideia `IDEA_ARMED`, `IDEA_IN_ZONE`, `IDEA_CONFIRMED`, `IDEA_TARGET`, `IDEA_STOP`, `IDEA_TIMEOUT` e `IDEA_CANCELLED`; sweeps/MSS são feed-only. O antigo contrato de eventos de zona/proximidade não é ativo.
- `zone_id`/`setup_id` continuam definidos por `services/ict/engine.py:zone_id()`. As chaves vigentes não são o antigo `symbol|timeframe|zone_id|type` com cooldown genérico:
  - chamadas do worker ao append: `symbol|timeframe|idea_id_ou_zone_id|kind|state`;
  - eventos de ideia: `symbol|timeframe|idea_id|state|timestamp`.
- O worker chama o append com `cooldown_seconds=0`. `ICT_PROXIMITY_ATR`, `ICT_ALERT_COOLDOWN_SECONDS` e `ICT_PRICE_ALERTS_PER_DAY` não têm consumidor de produção no HEAD e estão pendentes em `STATUS.md`.
- Mudanças semânticas de OB/FVG, OTE ou dealing range exigem `detection_mode` explícito e testes.
- `time` vem da barra fechada, nunca do relógio; `canonical_symbol` via `services/instrument_identity.py` com precedência `shared-contracts/instrument_aliases.v1.json > interno > bruto`. Dados `fixture`/`stale` nunca geram alerta acionável.

## ICT Value Profile — Fase A (diagnóstico)

- Fonte canônica: `services/ict/value_profile.py`, `vp_observations.py`, `vp_metrics.py`, `vp_runner.py`, `vp_api.py`, schema atual 17 em `services/storage/sqlite_store.py` (as tabelas VP foram introduzidas no schema 16), hook `maybe_vp_diagnostic()` no worker ICT, rotas `/api/ict/vp/diagnostic*`, `src/ict/ValueProfileDiagnostic.jsx`, `src/ict/vpRunSession.js`, `src/pages/ValueProfile.jsx`, registro em `src/main.jsx` e camada opcional `valueProfile` do gráfico ICT.
- O runbook normativo é `docs/ICT_VALUE_PROFILE_DIAGNOSTIC.md`; o estado de runs/aceite é reconciliado em `docs/STATUS.md`.
- A Fase A é somente diagnóstico sobre ideias existentes: não grava em `ict_ideas`, não cria pools/alvos/scores/features/ordens, não treina modelos e não altera replay ou notificações. Não existe rótulo fixo de 2R. Fases B/C permanecem **não implementadas**.
- O POST apenas congela IDs/cutoff/configuração e enfileira. Somente o worker ICT executa blocos cooperativos resumíveis com M15 cacheado. GETs não recalculam perfil nem bootstrap; `stalled` é derivação de apresentação.
- `ICT_VP_SYMBOLS={}` não tem fallback nem curinga. `price_step` e `expected_m15_bars` exigem revisão real por ativo. A sessão é 17:00→17:00 `America/New_York`, com DST e offset histórico; a cohort primária não usa fallback H1.
- A comparação primária é `live/limit`, M15, ponto médio dentro versus fora da value area, com E[R] líquido e IC95% por cluster bootstrap. Live/replay e limit/M5 nunca são misturados.
- **Runs concluídos não equivalem a aceite operacional** nem autorizam `candidate_for_phase_c` a ativar automação. Tick volume distribuído pelo range não é volume real nem liquidez de book.

### Endpoints aditivos da Fase A

- `POST /api/ict/vp/diagnostic/runs`
- `GET /api/ict/vp/diagnostic?run_id=&source=live&kind=limit`
- `GET /api/ict/vp/diagnostic/observations?run_id=&status=&group=&limit=50`
- `GET /api/ict/vp/diagnostic/observations/{idea_id}?run_id=`
- `GET /api/ict/chart?...&idea_id=...&vp_run_id=...` — `idea_id` é necessário para consultar a observação; o overlay acrescenta `value_profile` nullable.

## Validação mínima

```text
py -3.14 -m pytest -q
npm run build
node --test tests/ict_vp_chart.test.mjs tests/ict_vp_diagnostic.test.mjs tests/ict_vp_navigation.test.mjs
```

Não existe script `npm test`; os testes Node são chamados diretamente. Depois, com autorização para runtime, valide no navegador a URL servida por esta árvore e as rotas `/health`, `/api/snapshot` e `/api/automation`. HTTP 200 isolado não substitui validação visual e funcional.
