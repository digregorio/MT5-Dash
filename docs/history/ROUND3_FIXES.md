# Round 3 — Blinking, automação inutilizável e gráfico eterno (2026-09-27)

> **Reconciliação (2026-12-10):** `integrated/historical`. “Sem commit” era o estado da execução original, não do HEAD atual. As causas e lições permanecem válidas como retrospectiva; validação vigente em [STATUS](../STATUS.md) e decisões em [DECISIONS](../DECISIONS.md).

Causas-raiz confirmadas em código e correções aplicadas. Sem commit.

## 1. Automação revertia ao padrão (causa: UI, não worker)
- `src/main.jsx:Automations` fazia `useEffect(()=>setF(data),[data])` com `data` renovado a cada 1.5s → **qualquer dígito era apagado no poll seguinte**.
- `save()` usava `run()` global (confirm + busy global + `wait:true` 30s): com worker degradado o comando voltava `pending` mas a UI marcava "✓ Confirmado"; o snapshot seguinte sobrescrevia com os valores antigos → "voltou aos padrões".
- **Fix:** rewrite completo do `Automations({data,health})`:
  - `dirty`-guard: refresh do worker só preenche campos **não editados**; badge "N campo(s) aguardando salvar" + botão Reverter;
  - save por cartão com pré-validação (`POST /api/automation/validate`), `request_id` com fallback, **verificação pós-save** (`GET /api/automation` comparado campo a campo, até 9s): confirmado → limpa dirty; `pending`/divergente → mantém o digitado com aviso, nunca apaga;
  - `busy` por ação (SL/TP/Seek/Equity/armar independentes), confirm só em Armar/Desativar-limpar;
  - proximidade ao trigger (folga em moeda + barra) a partir de profit/equity reais; SL aceita **valor negativo** (ex.: -50) e positivo (proteção de lucro) — a UI antiga exigia >0 e impedia o caso de uso principal;
  - log "Últimos eventos do worker" (`GET /api/automation/events`, 10s);
  - banners fail-closed (`comandos desativados`, `worker indisponível`).

## 2. Blinking (causa: flap MT5 + banner sem histerese + `load` acoplado)
- Snapshot `stale` mantém `state` antigo (`MONITORING`) → banner lia `MONITORING: worker MT5 indisponível` e alternava a cada poll de 1.5s.
- **Fix:** estado `stable` com histerese (troca de status só após 2 polls consecutivos; valores/idade sempre atuais); banner persistente por estado (`degraded` âmbar fixo com "há Xs", `dead` vermelho) em vez de piscar; `load()` desacoplado (fast e slow independentes — painéis MT5-free carregam mesmo com worker morto); sidebar usa `stable`.

## 3. Gráfico eterno + reset que não pegava (causa: curva lia tabela errada)
- `ProfitChart` lia `/api/history` = `snapshots` (10k pontos, eterno); `reset_tracking()` zerava só `profit_history`/extremos — o gráfico nunca mudava.
- **Fix:** `data/operation_cycle.json` (`save/load_operation_cycle`); `_check_new_trade_cycle` agora persiste ciclo com **motivo** (flat→open, tickets substituídos, ativos trocados, ciclo encerrado, reset manual) via `_start_operation_cycle()`; `snapshot()`/`_publish_status()` expõem `operation_cycle`; `RESET_TRACKING` retorna o ciclo; `GET /api/history?cycle=true` filtra `timestamp >= started_at` e devolve `{items, cycle, scoped}`; `ProfitChart` mostra **só o ciclo atual** com marcador ("Ciclo desde … · motivo") + toggle "Histórico completo"; `Extremes` exibe a linha do ciclo.
- Testes novos em `test_operation_cycle_reset.py`: ciclo persistido no snapshot, filtro `cycle=true`, sync async (56 passed no total). `vite build` OK.
