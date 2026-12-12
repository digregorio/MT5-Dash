# Relatório de auditoria — instâncias e cópias com código antigo

> **Reconciliação (2026-12-10):** as correções de rollover/price alert e sua integração foram incorporadas ao HEAD principal por `f6b1be0`; portanto, os status “não corrigido” e “requer commit” abaixo são fotografia de 22/11. Na inspeção complementar, a branch `feature/dst-shadow-v1` ainda continha os padrões antigos, então a leitura por branch continua obrigatória. Consulte [STATUS](../STATUS.md) e [DECISIONS](../DECISIONS.md).
**Data:** 2026-11-22 (auditado sobre o bug de loop da notificação rollover/swap) · **Branch auditada:** `feature/drex-integration-and-fixes` (working tree)

## Resumo executivo

| # | Achado | Severidade | Status |
|---|--------|-----------|--------|
| 1 | Dedup do rollover com chave divergente (loop infinito) | **Alta** | ✅ Corrigido + verificado ao vivo |
| 2 | `clear()` do dedup em leitura desconhecida (`None`) | Média | ✅ Corrigido + verificado ao vivo |
| 3 | Price alert dispara de novo a cada restart do worker | **Média** | ⚠️ Confirmado, **não corrigido** (proposta no §3) |
| 4 | Worktree/branch `feature/dst-shadow-v1` contém o código bugado | Alta (dormente) | ⚠️ Nenhum processo rodando de lá |
| 5 | Correção **não commitada** — HEAD das branches ainda tem o bug | Alta (risco de perda) | ⚠️ Requer commit |
| 6 | `legacy/streamlit-dashboard/app.py` criaria 2ª instância do `NotificationService` | Média (dormente) | ⚠️ Não referenciado por nenhum `.bat`/script |
| 7 | Demais dedups/notificadores (sessão, TP, ICT, calendário, saque, frontend) | — | ✅ Limpos (evidências no §7) |
| 8 | Processos antigos (API/ICT/jobs, 10:06) | — | ✅ Não carregam o código alterado |
| 9 | `dist/` e `__pycache__` | Baixa/Info | ✅ Frescos; 1 artefato órfão inofensivo |

**Conclusão:** fora o worker `operational_worker` (já reiniciado com a correção), **nenhuma instância ativa roda código antigo do bug**. Os riscos reais restantes são: (a) a correção só existe na working tree, (b) a cópia dormente no worktree DST, e (c) o refire de price alerts a cada restart.

---

## 1. O bug original — dedup com chave divergente ✅ CORRIGIDO

**Local:** `services/notification_service.py::_check_market_close` (introduzido no commit `0679e40`).

Gravava `f"{today}|{ticket}|{close_at}|{milestone}"` mas consultava `f"{ticket}|{close_at}|{milestone}"` — a consulta nunca casava, então cada poll de 30s dentro da janela do marco (90min: 85–100min antes da meia-noite server) refirava a notificação. Evidência em produção: `worker.log` com rajadas de 4 a cada ~30s; `data/alert_history.json` com 4 tickets BTCUSD × 15 notificações do mesmo marco.

**Correção aplicada:** mesma chave no check e no `add` (+ comentário do formato no `__init__`). **Prova ao vivo:** após restart, exatamente 5 avisos às 21:50 (1 por ticket, marco 1h) e silêncio; novo restart às 21:55 → 5 avisos e contagem travada 80s+ (o bug geraria ~5 a cada 30s). Worker `MONITORING`, 5 posições intactas.

## 2. Segundo elo — `clear()` em leitura desconhecida ✅ CORRIGIDO

`_check_market_close(None)` (chamador passa `None` quando `account_info` dá timeout — leitura **desconhecida**, não conta zerada) limpava todo o `_alerted_market_close`. Observado ao vivo: 1 refire às 21:53:46, logo após timeout às 21:53:36. **Correção:** `None` retorna sem limpar; só snapshot vazio confirmado limpa (rearma para a próxima posição).

## 3. Price alerts refiram a cada restart ⚠️ CONFIRMADO, NÃO CORRIGIDO

**Local:** `services/price_alert_service.py::check_price_alerts` (~l.113):

```python
already_triggered = alert.get('triggered', False)   # persistido no SQLite
if already_triggered and alert_id in self._triggered_alerts:  # set em memória
    continue
```

Após restart, `_triggered_alerts` está vazio → a condição é falsa mesmo com `triggered=True` persistido → se o preço ainda estiver além do limiar, **o alerta refire 1× por restart** e sobrescreve `triggered_at`. Dentro do mesmo processo o loop é prevenido (o set é populado), por isso não é loop infinito — mas qualquer restart do worker (watchdog, crash, deploy) repete o alerta. É a mesma classe do bug original: *dedup em memória + flag persistida ignorada*.

**Proposta (não aplicada neste relatório):** `if already_triggered: continue` — o reset manual já grava `triggered=False` + `discard`, então a flag persistida sozinha é suficiente e restart-safe.

## 4. Cópia dormente com o bug — worktree `dst-shadow-v1` ⚠️

`git worktree list` mostra 2 checkouts: a árvore principal e `~/.local/share/opencode/worktree/459cfb/dst-shadow-v1` (`feature/dst-shadow-v1`, commit `27f6e34`). O `services/notification_service.py` **desse worktree contém o bug original** (mesma linha `add(f"{today}|{key}")` vs check sem prefixo). **Nenhum processo roda de lá** (verificado via `Win32_Process`), mas rodar o worker a partir desse worktree recria o loop. **Recomendação:** aplicar a correção lá ou remover o worktree/branch após o merge.

## 5. Correção não commitada ⚠️

`git status`: `services/notification_service.py` e `tests/test_market_close_service.py` modificados, **não commitados**. O HEAD de `feature/drex-integration-and-fixes` e de `feature/dst-shadow-v1` ainda contêm o bug. A branch `main` **não tem a feature** (`_check_market_close` não existe lá — foi criada no `0679e40` só na branch de feature). Qualquer `git checkout`/`stash`/reset ou novo clone perde a correção. **Recomendação:** commitar (e portar para `dst-shadow-v1` ou descartá-la).

## 6. Instância duplicada dormente — `legacy/streamlit-dashboard/app.py` ⚠️

Importa o `NotificationService` **atual** (`from services.notification_service import ...`) e chama `start()` — se alguém rodar o Streamlit legado, nasce uma **segunda instância** do serviço brigando pelo bridge MT5 (não é código antigo; é instância duplicada). Hoje: nenhum `.bat`, script ou doc o referencia e nenhum processo Streamlit roda. **Recomendação:** remover ou arquivar a pasta `legacy/`, ou documentar “não executar”.

## 7. Verificados e LIMPOS

- **Transições de sessão** (`_alerted_session_transitions`): mesma `alert_key` (com prefixo de data) no check e no `add`; prune consistente. ✅
- **TP/SL** (`_processed_tp_tickets`): chave = ticket nos dois lados; prune por idade (900s) em vez de contagem; baseline silencioso no boot (`TP/SL history baseline seeded`) impede refire após restart. ✅
- **ICT `IdeaTracker.known_setups`**: persistido via `store.known_setup_ids("live")` no `reload()` — restart-safe. `m5_seeded`/`short_history` são só seed de barras (sem notificação). ✅
- **Calendário econômico** (`_alerted_events`): persistido em `data/calendar_alerts_state.json` com comentário explícito “restart cannot replay”. ⚠️ Ressalva menor: `refresh` bem-sucedido faz `clear()` (~l.508) — se um refresh cair dentro de uma janela de alerta já disparada, aquele marco pode refirar 1× (refresh é semanal; janela rara). Comportamento `DataStorage`/`AlertService` análogo apenas em ações manuais (`disable_all`/`clear_all`). Baixa.
- **Lembrete de saque**: gate por `withdrawal_check_due()` + estado em `data/withdrawal_reminder.json`. ✅
- **Profit cross-zero**: latch persistido (chave `profit_cross_zero`, coberta por testes). ✅
- **Frontend** (`src/main.jsx::MarketCloseBanner/RolloverBanner`): render puro a partir do payload da API, sem timer/som/loop. Ressalva cosmética: `RolloverBanner` usa dia da semana **UTC** para o selo “3×”, não o dia server — pode rotular errado perto da meia-noite. Baixa.
- **Banner backend** (`operational_runtime._market_close_info`): somente leitura, chamado por poll — sem dedup/notificação. ✅
- **Supervisor ICT** (`alert_worker_supervisor.py`): respawna o filho do disco com backoff — sempre carrega código atual. ✅
- **`recovered-worktrees/codex-7b1e`**: **não contém** `notification_service.py`/`market_close` nem `_alerted_market_close` (grep em todo o repo só encontra o arquivo atual). ✅
- **`edgefinder-clone`** (app separada, portas 8174/5174): `swap` = posições COT (`swap_positions_long_all`) e valores sintéticos de enriquecimento — sem rollover/notificação. ✅
- **Cache de 5min da API** (`api/main.py::_market_close_cache`, 300s): dado potencialmente defasado por até 5min no banner — limitado e documentado, não é código antigo. Baixa.

## 8. Processos rodando × código carregado

| Processo (início) | Importa `notification_service`? | Risco de código antigo |
|---|---|---|
| `operational_worker` (21:55, **reiniciado**) | Sim (único consumidor real) | ✅ Com a correção |
| API uvicorn :8000 (10:06) | Não — delega via bridge `GET_MARKET_CLOSE_INFO` ao worker | ✅ Nenhum arquivo importado por ela mudou após 10:06 (só `notification_service.py`+teste, que ela não importa) |
| ICT supervisor/worker, AI reviewer, forensic, calendar (10:06) | Não | ✅ Idem |
| Vite preview :5173 (10:06) | Serve `dist/` | ✅ `dist/assets/index-*.js` (10:06) é **mais novo** que `src/main.jsx` (17/11) — bundle atual |
| Hermes python (20/11, fora do projeto) | Não | ✅ Irrelevante |

- **`__pycache__`**: `notification_service.cpython-314.pyc` (21:54:40) mais novo que o `.py` corrigido — regenerado pelo worker reiniciado. Existe um `.cpython-315.pyc` órfão (21:27, do `python3.15` sem deps) — inofensivo, pois os `.bat` fixam `py -3.14`.
- **Risco futuro:** `start_services.bat` **não** faz rebuild do frontend (só `run_dashboard.bat` faz) — quem usa o primeiro após mexer no front serve bundle velho. Recomendação: unificar ou avisar no script.
- **Sem** `.mq5/.ex5`, Docker ou EA externo que pudesse rodar lógica antiga.

## 9. Recomendações priorizadas

1. **Commitar** a correção (arquivos já modificados) e decidir o destino de `feature/dst-shadow-v1` (portar a correção ou remover worktree/branch).
2. **Corrigir o price alert** (§3): `if already_triggered: continue` + teste de restart.
3. **Remover/arquivar** `legacy/streamlit-dashboard/` (risco de 2ª instância) e limpar `data/operational_bridge/results/` (8.457 arquivos; 243 payloads históricos com “rollover” — lixo acumulado, não código).
4. Opcional: alinhar `start_services.bat` com o rebuild do `run_dashboard.bat`; corrigir o dia UTC do selo “3×” no `RolloverBanner`.

---
*Método: `grep` por `_alerted/_processed/_seen/clear()` e imports em todo o repo (incl. `recovered-worktrees`, `legacy`, `edgefinder-clone`, worktree DST), inspeção de processos Windows (`Win32_Process` com `CreationDate`), `git worktree/branch/log`, mtimes de `dist/`/`__pycache__`, e leitura dos caminhos de dedup de cada notificador. Alteração pré-existente não commitada em `services/alert_service.py` (anterior ao start da API) não foi tocada.*
