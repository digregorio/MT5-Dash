# Fonte oficial do projeto

`C:\Users\aland\Metatrader Dash\MT5-Dash` é a árvore oficial de desenvolvimento e execução (verificada em 27/11/2026; a antiga referência a `D:\Downloads\MetaTrader Dash` estava desatualizada).

## Regras operacionais

- A API e o dashboard devem ser iniciados a partir de `C:\Users\aland\Metatrader Dash\MT5-Dash`. Uma porta aberta não prova qual árvore está servindo o navegador.
- O processo `services.operational_worker` é o único dono da conexão MT5. A API somente lê snapshots e enfileira comandos no bridge.
- Automação financeira usa exclusivamente `AutomationControl` + `AutomationRepository` + `AutomationWatch` no worker operacional e o console React atual. O código legado de Streamlit e `TradeAutomation` está fora de operação, não deve ser iniciado, alterado, testado ou usado como referência para diagnóstico, validação ou decisões financeiras.
- Qualquer investigação de proteção financeira deve começar pelo estado real do worker, pelo `automation_events.jsonl`, pelo snapshot do bridge e pela confirmação do fechamento no MT5. Métricas de lucro ou estado salvo, isoladas, não comprovam que uma proteção estava executando.
- Configuração persistida não equivale a autorização: o processo começa desarmado e o armamento exige plano válido, worker vivo, MT5 conectado e leitura autoritativa de posições.
- Proteções armadas são escopadas à operação: uma leitura autoritativa com `positions_count == 0` desarma o plano automaticamente (evento `auto_disarmed_flat`), impedindo que limites do trade anterior fechem a próxima posição. Opt-out apenas via `OPERATIONAL_AUTO_DISABLE_WHEN_FLAT=false`.
- Dados inválidos ou indisponíveis preservam o último snapshot válido e bloqueiam decisões destrutivas.

## ICT / SMC — fonte canônica da aba Alertas

- Fonte canônica: `services/ict/engine.py` + `services/ict/alert_worker.py` + `services/storage/sqlite_store.py` + `api/main.py:/api/ict/*` + `src/pages/IctAlerts.jsx` + contratos `shared-contracts/*.json`. É o único caminho que a aba consome.
- `services/smart_money_automation/*` (`SMCEngine`, `StandardSMCStrategy`, `SMCLiquidityRaidsStrategy`, `RealtimeScanner`) permanece legado/propostas; não alimenta a aba ICT até decisão explícita e review de normalização (spread, timezone, replay). `TradeExecutor.auto_execution_enabled` deve permanecer `False` nesse legado.
- Alertas ICT são identificação, nunca execução: o worker ICT só envia `GET_RATES`/`GET_TICKS` via bridge. `PRICE_*` exige `ticks_fresh()`; modo `structural-only` em `DEGRADED` continua válido.
- `zone_id`/`setup_id` via `services/ict/engine.py:zone_id()` e `alert_key = symbol|timeframe|zone_id|type` com cooldown são o contrato estável. Mudanças semânticas (OB/FVG, OTE, dealing range) exigem `detection_mode` explícito e testes.
- Time/canonicalização: `time` vem da barra fechada, nunca do relógio; `canonical_symbol` via `services/instrument_identity.py` com precedência `shared-contracts/instrument_aliases.v1.json > interno > bruto`. Dados `fixture`/`stale` nunca geram alerta.

## ICT Value Profile — Fase A (diagnóstico)

- Fonte canônica: `services/ict/value_profile.py` + `vp_observations.py` + `vp_metrics.py` + `vp_runner.py` + `vp_api.py`, schema 16 em `services/storage/sqlite_store.py`, hook `maybe_vp_diagnostic()` no worker ICT, rotas `/api/ict/vp/diagnostic*`, `src/ict/ValueProfileDiagnostic.jsx` e camada opcional `valueProfile` do gráfico ICT. O runbook normativo é `docs/ICT_VALUE_PROFILE_DIAGNOSTIC.md`.
- A Fase A é somente diagnóstico sobre ideias existentes: não grava em `ict_ideas`, não cria pools/alvos/scores/features/ordens, não treina modelos e não altera replay ou notificações. Não existe rótulo fixo de 2R. Fases B/C permanecem não implementadas e seus gates humanos estão registrados no runbook.
- O POST `/api/ict/vp/diagnostic/runs` apenas congela IDs/cutoff/configuração e enfileira. Somente o worker ICT executa blocos cooperativos resumíveis, mesmo sem MT5 pronto, usando M15 cacheado. Os GETs não recalculam perfil nem bootstrap; `stalled` é derivação de apresentação, nunca estado persistido.
- `ICT_VP_SYMBOLS={}` não tem fallback nem curinga. `price_step` e `expected_m15_bars` exigem revisão real por ativo antes de aceite operacional; exemplos documentados são sintéticos. A sessão é exclusivamente 17:00→17:00 `America/New_York`, com DST e offset histórico, e a cohort primária não usa fallback H1.
- A comparação primária é exclusivamente `live/limit`, M15, ponto médio dentro versus complemento fora da value area, com E[R] líquido e IC95% por cluster bootstrap. Live/replay e limit/M5 nunca são misturados. Resultado parcial não tem IC nem conclusão de promoção; `candidate_for_phase_c` não ativa automação.
- Tick volume distribuído pelo range é aproximação, não volume real nem liquidez de book. Testes de implementação não comprovam utilidade estatística. Aceite com banco/serviços reais e checkpoint/resume operacional continua pendente de aprovação explícita e configuração revisada.

### Endpoints aditivos da Fase A

- `POST /api/ict/vp/diagnostic/runs`
- `GET /api/ict/vp/diagnostic?run_id=&source=live&kind=limit` — o relatório inclui as chaves aditivas `source` e `kind`, além de `run`, `runs`, `summary`, `roadmap`, `effective_status` e `worker_heartbeat`.
- `GET /api/ict/vp/diagnostic/observations?run_id=&status=&group=&limit=50`
- `GET /api/ict/vp/diagnostic/observations/{idea_id}?run_id=`
- `GET /api/ict/chart?...&idea_id=...&vp_run_id=...` — acrescenta `value_profile` nullable; observação ausente/excluída não produz aproximação.

## Validação mínima

```text
py -3 -m pytest -q
npm run build
```

Depois, valide no navegador a URL servida por esta árvore e as rotas `/health`, `/api/snapshot` e `/api/automation`. HTTP 200 isolado não substitui a validação visual e funcional.
