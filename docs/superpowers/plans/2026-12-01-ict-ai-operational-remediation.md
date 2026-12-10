# ICT AI Operational Remediation Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkboxes for tracking. Revisão do plano e execução nativa já aprovadas; ver estado final e ledger antes de executar qualquer ação.

**Goal:** Corrigir disponibilidade, consumo e evidência do Centro de Controle IA, mantendo apenas MiniMax/Drex e excluindo definitivamente os registros operacionais de StepFun/Kimi, sem backup.

**Architecture:** SQLite é a fonte compartilhada de tentativas, orçamento e circuitos; o revisor agenda os braços independentemente. Uma projeção financeira por coorte/modelo/prompt/estágio alimenta API, UI e promoção; contexto externo é validado pelo contrato operacional real. Limpeza é uma manutenção explícita posterior à implantação, não uma migração destrutiva automática.

**Tech Stack:** Python 3.14, SQLite/WAL, FastAPI, React 19, Vite 8, pytest e `node:test`; sem dependências novas.

**Spec:** `docs/superpowers/specs/2026-12-01-ict-ai-operational-remediation-design.md`

## Global Constraints

- Sem backup dos registros a remover; preservar ideias de mercado, resultados, operações, decisões Drex e avaliações MiniMax.
- Ativos padrão: `minimaxai/minimax-m3.1-flash` e `drex-max-finance`.
- Manter `ICT_AI_GATE=false`; não mudar permissões de trading nem parâmetros de proteção.
- Limites atuais: 15000/dia global, 1000/h e 2500/dia por braço, respeitando overrides válidos.
- No máximo duas requisições de revisão simultâneas e uma por braço no revisor.
- Sem dependências novas; testes sem rede paga/trading; Python de execução: `py -3.14`.
- Não modificar `docs/forensics/2026-11-29-ict-parado-sem-progresso.md`, arquivo preexistente do usuário.

## Review Focus

- Dois processos disputam a última vaga do orçamento: apenas uma reserva pode vencer (Task 2).
- Um braço permanece bloqueado enquanto outro termina e recebe nova ideia: o rápido não fica esperando o ciclo lento (Task 3).
- Datas naive legadas, UTC explícito e virada de dia: a janela apresentada deve incluir os mesmos eventos em API e worker (Tasks 2 e 6).
- Reavaliação da mesma ideia em outro estágio ou depois do desfecho: não vira observação independente/par prospectivo (Task 5).
- Manutenção encontra relatório misto ou escritor antigo: remover somente IA autorizada, preservar mercado e impedir recriação das avaliações (Tasks 1 e 7).

## Estrutura e sequência

Manter responsabilidades nos arquivos existentes; os únicos módulos de produção novos são `services/ai/runtime.py` (política persistente de transporte), `services/context/shared_contract.py` (estado do contrato externo) e `services/ict/ai_cohorts.py` (identidade/projeção financeira). Migrações incrementais de SQLite acompanham suas funcionalidades: versão 12 para tombstones (Task 1), versão 13 para ledger/circuitos (Task 2) e versão 14 para metadados da revisão (Task 5). Nunca ampliar uma migração já aplicada na tarefa anterior. Se a versão do schema mudar antes da execução, usar os próximos números livres.

- [x] Consolidar autorização sem backup e especificação.
- [x] Mapear arquivos, interfaces e regressões.
- [x] Revisar cobertura do desenho, limites e escopo de exclusão.
- [x] Obter revisão do plano e método de execução (execução nativa aprovada em 01/12/2026).
- [x] Preparar ambiente isolado de código com `using-git-worktrees`, sem copiar base operacional ou credenciais.
- [x] Executar Tasks 1–6 com TDD e revisar integração; suíte pós-fixes: 1419 passed, 3 skipped. Aplicação da Task 7 iniciada somente após esses gates.

### Task 1: Retirada de modelos e manutenção seletiva

**Files:** modificar `config.py:248-348`, `services/ai/settings.py`, `services/ict/ai_reviewer.py:163-171`, `services/ict/ai_maintenance.py`, `services/storage/sqlite_store.py:941-959`, `.env.ai.example`, `.env.example`, `docs/IA.md`; criar `tests/test_ai_retirement.py`.

**Interfaces:** `settings.is_removed_model(model: str) -> bool`; `config.ICT_AI_REMOVED_MODELS: tuple[str, ...]` contém os dois IDs exatos. Estender `SQLiteStore.retire_ai_review_models(models, *, normalize_verdicts=True, dry_run=False) -> dict` sem quebrar a chamada legada; o novo CLI `--remove-underperformers` sempre passa `normalize_verdicts=False`, e `--dry-run` não escreve. Tombstones SQLite impedem novas avaliações desses IDs após a limpeza; não instalar exclusões automáticas.

- [x] **1. Escrever regressões falhantes** `test_defaults_and_stale_overrides_cannot_activate_removed_models`, `test_retirement_is_selective_idempotent_and_not_automatic`, `test_dry_run_preserves_all_rows` e `test_tombstone_rejects_old_writer`.

  ```python
  assert active_models == ["minimaxai/minimax-m3.1-flash", "drex-max-finance"]
  assert result["deleted"] == 2
  assert ideas_after == ideas_before and remaining_models == {"drex-max-finance", "minimaxai/minimax-m3.1-flash", "historical-other"}
  assert second_run["deleted"] == 0
  ```

- [x] **2. Verificar RED:** `py -3.14 -m pytest tests/test_ai_retirement.py -q`; esperar falha de defaults/interface/guard ainda ausentes, não erro de dependência.
- [x] **3. Implementar:** retirar defaults/branches/políticas dedicadas; rejeitar explicitamente tentativa on-demand de modelo removido antes do transporte. Separar lista desta remoção da lista histórica `ICT_AI_RETIRED_MODELS`; não usar o CLI antigo de aposentadoria ampla para executar este pedido. Adicionar na migração 12 a tabela de tombstones e trigger seletiva `INSERT/UPDATE` de `ict_ai_reviews`; manutenção usa transação explícita. CLI imprime inventário e contagens, nunca payloads/segredos. Testes cobrem preservação de `guardar` Drex nesta operação.
- [x] **4. Verificar GREEN:** rodar o teste novo e `tests/test_ict_ai_reviewer.py`, `tests/test_ict_ai_api.py`; atualizar apenas expectativas realmente alteradas pelo contrato de remoção, preservando cenários genéricos de fallback.
- [x] **5. Checkpoint:** revisar `git diff --check` e diff seletivo. Commit de código somente se solicitado; nunca adicionar `.env*` reais, dados ou logs.

### Task 2: Ledger de tentativas, orçamento e circuitos compartilhados

**Files:** criar `services/ai/runtime.py`, `tests/test_ai_runtime.py`; modificar `services/storage/sqlite_store.py` (migração 13), `services/ai/vyce_client.py`, `services/ai/drex_adapter.py`, `services/ict/ai_reviewer.py:99-193`, `tests/test_fase2_pretrade_budget.py` e testes de transporte existentes em `tests/test_ict_ai_reviewer.py`.

**Interfaces:** `SQLiteStore.reserve_ai_attempt(*, arm: str, model: str, base_url: str, source: str, daily_limit: int, hourly_limit: int, per_arm_limit: int, now_epoch: float) -> str`; `finish_ai_attempt(attempt_id: str, *, status: str, latency_ms: int, tokens: int = 0) -> None`; `ai_budget_snapshot(*, now_epoch: float) -> dict`. `runtime.reserve_attempt(*, arm: str, model: str, base_url: str, source: str, daily_limit: int, hourly_limit: int, per_arm_limit: int, store: SQLiteStore | None = None, now_epoch: float | None = None) -> str` usa a reserva atômica e traduz rejeições em `AiError` com códigos estáveis. `breaker_state(base_url=None, *, model=None)` permanece chamável sem modelo, mas todos os caminhos ativos passam modelo explícito. Snapshot contém `client_calls_today`, `calls_last_hour`, `calls_by_arm`, `coverage_started_at`, `timezone="UTC"`; limites/cobertura aparecem nos endpoints da Task 6.

- [x] **1. Escrever regressões falhantes:** `test_retry_and_failed_attempts_spend_budget`, `test_two_connections_cannot_overspend_last_slot`, `test_restart_preserves_budget`, `test_drex_and_chat_share_budget`, `test_breaker_isolated_by_endpoint_and_model`, `test_utc_rollover_and_rolling_hour`, `test_storage_failure_prevents_network`.

  ```python
  assert requests_sent == snapshot["client_calls_today"] == 2  # timeout + retry válido
  assert sum(reservations_won) == 1  # duas conexões, uma vaga
  assert after_restart == before_restart
  assert breaker_a["open"] is True and breaker_b["open"] is False
  ```

- [x] **2. Verificar RED:** `py -3.14 -m pytest tests/test_ai_runtime.py -q`; confirmar ausência do ledger e semântica antiga de contagem como causas.
- [x] **3. Implementar:** tabela indexada `ai_call_attempts` com identidade do braço e modelo real, epoch UTC, status inicial `started`, conclusão, tokens e latência; reserva em `BEGIN IMMEDIATE`. Contar reserva mesmo se processo morrer após iniciá-la; sem presumir sucesso. Consultar limite antes de cada tentativa, inclusive retry/schema/fallback; cache/circuito/credencial não reservam. Integrar Drex no ponto comum `_systemone`, cobrindo seus consumidores sem contabilização dupla. Persistir circuitos por endpoint/modelo, com bloqueio de probe concorrente na recuperação. Remover `hour_marks` como autoridade de limite. `reset_state()` não pode apagar ledger real; fixtures injetam store temporário.
- [x] **4. Verificar GREEN:** teste novo, `tests/test_fase2_pretrade_budget.py`, `tests/test_ict_ai_reviewer.py`, `tests/test_drex_battery.py`, `tests/test_drex_live_contract.py`. Alterar a expectativa antiga de retry contado como apenas um sucesso; manter os testes offline. Verificar schema e orçamento ao reabrir arquivo temporário por outra instância.
- [x] **5. Checkpoint:** revisar transações, falha fechada de orçamento, ausência de segredos no ledger e compatibilidade de todos os callers de `chat`/`_systemone`.

### Task 3: Agendamento independente com concorrência limitada

**Files:** modificar `services/ict/ai_reviewer.py:85-96,240-305,307-437,440-493`, `config.py`; criar `tests/test_ict_ai_scheduler.py`.

**Interfaces:** `AiReviewer.run_cycle(limit: int = 5, *, wait: bool = True) -> int` preserva execução síncrona por padrão para `--once` e testes; `run()` chama `wait=False`. Scheduler mantém no máximo um trabalho ativo por braço, dois no total, e identidade `(idea_id, model, prompt_version, input_hash)` em voo; fila limitada aos candidatos do ciclo. Status inclui `in_flight` e `last_completed_at` por braço.

- [x] **1. Escrever regressões falhantes:** `test_drex_progresses_while_minimax_is_blocked`, `test_no_duplicate_inflight_identity`, `test_queue_and_workers_are_bounded`, `test_one_arm_exception_does_not_stop_peer`, `test_once_waits_and_shutdown_drains`. Usar `threading.Event`, não sleeps longos.

  ```python
  assert completed_drex_ideas == ["idea-1", "idea-2"] and minimax_released is False
  assert max_total_inflight <= 2 and max_inflight_by_model <= 1
  assert sent_for_identity == 1
  ```

- [x] **2. Verificar RED:** `py -3.14 -m pytest tests/test_ict_ai_scheduler.py -q`; o cenário do braço bloqueado deve expor o laço sequencial, sem travar a suíte.
- [x] **3. Implementar:** executor persistente de duas lanes, seleção e drenagem por braço independente, locks para estatísticas compartilhadas, captura de erro por future e publicação periódica enquanto há trabalho. Não usar `with ThreadPoolExecutor` por ciclo, pois sua saída aguardaria o braço lento. Reaplicar cache e limites persistentes antes de envio. No shutdown, parar de agendar, aguardar requisições em curso dentro dos timeouts de transporte e persistir resultados; não simular cancelamento de chamada HTTP já enviada.
- [x] **4. Verificar GREEN:** teste novo e `tests/test_ict_ai_reviewer.py`; garantir que `run_cycle()` ainda retorna revisões válidas recém-gravadas quando `wait=True` e mantém contratos de cache.
- [x] **5. Checkpoint:** revisar ausência de loop ocupado, crescimento de fila, starvation ou publicação de estado idle com transporte ainda ativo.

### Task 4: Contexto externo explícito e recuperável

**Files:** criar `services/context/shared_contract.py`, `tests/test_shared_context_contract.py`; modificar `services/ict/alert_worker.py:99-158`, `api/main.py:2547-2585`, `services/ict/review_payload.py`, `docs/IA.md`. Inspecionar sem reescrever o produtor existente em `edgefinder-clone/jobs/export_contracts.py:210-245` e `edgefinder-clone/jobs/refresh_worker.py`.

**Interfaces:** `context_status(directory: Path, max_age_seconds: float, *, now: datetime | None = None) -> dict` retorna `status`, `reason`, `path`, `age_seconds`, `usable` e `payload`; apenas `context.v1.json` é elegível. API mantém campos públicos existentes e acrescenta motivo/cobertura. Payload v3 só inclui contexto com `usable=True`.

- [x] **1. Escrever regressões falhantes:** `test_missing_invalid_schema_bad_timestamp_and_stale_have_distinct_reasons`, `test_market_context_fixture_is_never_runtime_fallback`, `test_api_and_worker_agree_on_context_state`, `test_degraded_producer_is_not_reported_live`, `test_unavailable_context_does_not_block_v2_or_drex`.

  ```python
  assert result["usable"] is False and result["reason"] == "missing"
  assert stale["reason"] == "stale" and "context" not in fresh_only_payload
  assert api_context["status"] == worker_context["status"]
  ```

- [x] **2. Verificar RED:** `py -3.14 -m pytest tests/test_shared_context_contract.py -q`.
- [x] **3. Implementar:** validação compartilhada com timestamps aware/naive tratados de forma documentada, idade negativa/futuro inválida e limiar existente `SHARED_CONTEXT_MAX_AGE_SECONDS`. Não mudar contrato de aliases/universo ou confundir com `services/context/reader.py`. Documentar comando do produtor e diagnóstico do refresh worker; não transformar fixture em fonte viva nem iniciar produtor nos testes/API.
- [x] **4. Verificar GREEN:** teste novo, `tests/test_context_endpoint.py`, `tests/test_context_reader.py`, `tests/test_ict_ai_reviewer.py`, `tests/test_ict_alert_worker.py` e `tests/test_config_consistency.py`.
- [x] **5. Checkpoint:** revisar comportamento degradado e explicação visível; recuperação real do produtor fica condicionada à evidência na Task 7.

### Task 5: Coortes prospectivas, estágio e validação por modelo

**Files:** criar `services/ict/ai_cohorts.py`, `tests/test_ict_ai_cohorts.py`; modificar `services/storage/sqlite_store.py` (migração 14 e projeção `ai_reviews_for_training`), `services/ict/ai_reviewer.py`, `services/ict/shadow.py`, `services/ict/reports.py`, `config.py`.

**Interfaces:** novas colunas `cohort_id`, `review_stage`, `comparison_id`, `created_at_epoch` em avaliações; legado tem coorte/estágio `legacy` e nenhum par prospectivo. `ai_cohorts.select_rows(rows, *, models: set[str], cohort_id: str) -> list[dict]` seleciona e deduplica por ideia/modelo/prompt/estágio/coorte. Estender `ai_reviews_for_training(limit: int | None = 2000, *, models=None, cohort_id=None, since_epoch=None)` com filtros SQL antes do limite. Estender `promotion_decision(..., paired_models: set[str] | None = None)` preservando semântica conservadora para chamadas legadas.

- [x] **1. Escrever regressões falhantes:** `test_duplicates_do_not_inflate_sample`, `test_legacy_prompt_and_stage_cannot_qualify_active_cohort`, `test_resolved_or_mismatched_snapshots_cannot_form_pair`, `test_drex_pairing_is_not_applicable_but_financial_gate_still_applies`, `test_minimax_without_pairs_cannot_promote_v3`, `test_no_auto_gate_even_with_sufficient_evidence`.

  ```python
  assert report["labelled"] == 1  # várias revisões da mesma ideia
  assert active_groups == {(active_model, active_prompt, active_stage, active_cohort)}
  assert mismatched["pairs"] == 0
  assert decision["requires_human"] is True and decision["auto_gate"] is False
  ```

- [x] **2. Verificar RED:** `py -3.14 -m pytest tests/test_ict_ai_cohorts.py -q`.
- [x] **3. Implementar:** coorte configurável `ICT_AI_COHORT_ID="ict-shadow-2026-12-01"`, persistida sem reset em reinício; capturar estágio antes da chamada. Preservar `created_at` original e normalizar epoch de avaliações conforme relógio do produtor, validado antes de backfill; não converter horários de candle. Usar mesma projeção para estatística de cartões, relatórios e gate. Separar grupos por estágio/prompt; não somar amostras para qualificar. Preparar `ICT_AI_PAIRED_PROMPTS=false`: quando explicitamente ligado, criar pares MiniMax v2/v3 no mesmo snapshot elegível com contexto fresco, antes do desfecho e dentro dos limites existentes. Pares históricos sem identidade prospectiva não qualificam coorte nova. Drex usa versão real da bateria e critérios financeiros/calibração, sem falso requisito LLM v2×v3. Não afrouxar mínimos 100/30, custo ou IC existentes; readiness por grupo com motivos.
- [x] **4. Verificar GREEN:** teste novo, `tests/test_ict_audit_shadow_regressions.py`, `tests/test_fase3_shadow_stages.py`, `tests/test_ict_review_p1_regressions.py`, `tests/test_ict_training_source_regressions.py`, `tests/test_auditoria_2026_11_26_regressao.py` e `tests/test_ict_reports.py`.
- [x] **5. Checkpoint:** conferir que histórico continua consultável separadamente e que nenhuma amostra legada recebe estágio/snapshot inventado; coletor pareado e gate permanecem desligados nesta aplicação.

### Task 6: API/UI coerentes, sem indicadores enganosos

**Files:** modificar `api/main.py:1732-2070`, `src/pages/AiCommand.jsx`, `services/storage/sqlite_store.py`; criar `tests/test_ict_ai_command_regressions.py`, `tests/ai_command.test.mjs`; modificar testes relacionados em `tests/test_ict_ai_api.py` e `tests/test_fase345_api.py`.

**Interfaces:** `/api/ict/ai/command` e `/api/ict/ai/status` usam `ai_budget_snapshot` da Task 2. `gate.labelled_total` vem da projeção financeira da Task 5, com `sample_unit="idea_id"`, grupos e critérios explícitos. Adicionar `execution` com flags de comandos existentes, `context` com estado da Task 4 e `windows` com limites/cobertura; preservar campos públicos úteis. Agregações técnicas SQL não podem depender de `latest_ai_reviews(limit=4000)` para afirmar totais de 7d.

- [x] **1. Escrever regressões falhantes:** `test_newest_review_hash_error_and_agreement_are_not_overwritten`, `test_command_and_status_share_persistent_utc_budget`, `test_gate_progress_matches_unique_shadow_sample`, `test_one_open_circuit_does_not_pause_peer`, `test_sql_window_totals_survive_more_than_4000_reviews`. No frontend, verificar rótulos/unidades, ausência dos modelos retirados e estado de amostra/contexto desconhecido sem sinal saudável falso.

  ```python
  assert arm["last_review_at"] == newest_timestamp
  assert command["budget"]["client_calls_today"] == status["reviewer"]["budget"]["client_calls_today"]
  assert command["gate"]["labelled_total"] == command["shadow"]["labelled"]
  assert healthy_peer["health"] != "pausado"
  ```

- [x] **2. Verificar RED:** `py -3.14 -m pytest tests/test_ict_ai_command_regressions.py -q` e `node --test tests/ai_command.test.mjs`.
- [x] **3. Implementar:** selecionar latest por timestamp normalizado/desempate, último erro separado de estado atual e concordância apenas em snapshots/estágios comparáveis. Usar SQL completo para janelas técnicas e explicitar população da latência. UI remove apelidos StepFun/Kimi, identifica MiniMax/Drex, mostra UTC/cobertura e tentativas versus revisões. Distinguir gate IA de comandos operacionais, exibir motivos de promoção e `não aplicável` Drex no pareamento. Remover texto que promete vencedor apenas por n≥100 ou confunde líder parcial com evidência incremental. Preservar atualização estável, sem remontagem/flicker; não adicionar controles de trading.
- [x] **4. Verificar GREEN automatizado:** testes novos e `tests/test_ict_ai_api.py`, `tests/test_fase345_api.py`; `node --test tests/ict_ui_races.test.mjs tests/ai_command.test.mjs`; `npm run build`. Skills `ui-ux-pro-max` e `tabbit` consultadas. Aceite visual bloqueado por `CLI_REGISTRATION_UNAVAILABLE`, sem reiniciar/reparar navegador; não se afirma validação visual.
- [x] **5. Checkpoint:** revisar compatibilidade dos endpoints, mesma janela/denominador de métricas e ausência de promessa de lucro/promoção.

### Task 7: Verificação integrada e aplicação sem backup

**Files:** ampliar `services/ict/ai_maintenance.py`, `tests/test_ai_retirement.py`; criar `docs/forensics/2026-12-01-ict-ai-remediation-verification.md` somente com resultados reais. Escopo de dados: base efetiva `OPS_SQLITE_PATH`/`data/ops.sqlite`, chaves `ict_ai_reviewer_status`/seção IA de `ict_weekly_report`, `data/ict/weekly-report-*.json` e logs dedicados `logs/ict_ai*.log` efetivamente identificados. Não tocar em `drex_decisions`, operações, ideias ou resultados.

**Interfaces:** `py -3.14 -m services.ict.ai_maintenance --remove-underperformers --dry-run` inventaria sem alterar; sem `--dry-run`, aplica somente lista autorizada. Arquivos mistos são sanitizados por estrutura conhecida, não busca/replace cega; se estrutura desconhecida contiver referências, abortar esse arquivo e relatar em vez de descartá-lo. Saída informa contagens antes/depois e itens não tratados.

- [x] **1. Escrever regressões falhantes de aplicação:** `test_mixed_report_market_section_is_unchanged`, `test_log_pruning_preserves_peer_lines`, `test_unknown_report_schema_is_not_destroyed`, `test_cleanup_does_not_create_backup`, `test_purged_status_cannot_reintroduce_removed_models`. Comparar conteúdo de ideias/resultados e não apenas quantidade.
- [x] **2. Verificar RED e implementar a limpeza de derivados:** testar contra diretório/SQLite temporários; incluir simulação, idempotência, arquivo temporário sanitizado para replace atômico sem arquivo de backup e preservação do conteúdo não autorizado. Não usar `--retire-abandoned` para excluir outros modelos históricos.
- [x] **3. Gate de release:** revisão independente integrada, três Important RED→GREEN, suíte offline1419 passed/3 skipped; frontend25 passed, build/diff-check GREEN. Testes isolados, sem smoke live opt-in; nenhuma exclusão anterior ao gate.
- [x] **4. Pré-aplicação:** base/config/PIDs reconfirmados; drenados somente supervisor/worker ICT, revisor e API. Worker operacional8000 e web16512 preservados; baseline de hashes capturado após saída dos escritores antigos, sem backup/payloads/credenciais.
- [x] **5. Aplicar:** manifesto41 arquivos aplicado com preimages/hashes verificados; schema15 instalado; simulação preservou3489 avaliações; aplicação removeu819 (StepFun643/Kimi176), normalizações0. Digest imediato confirmou2670 avaliações dos demais modelos e todo conteúdo protegido idêntico. Relatórios IA W46/W48/W49/KV recalculados na janela original; um registro de log atribuível removido; unhandled0. Sem backup.
- [x] **6. Reiniciar e verificar:** somente API, supervisor/worker ICT e revisor retomados com Python3.14/logs em append; MT5/worker operacional8000 e web16512 preservados. Seis GETs200; mesmo revisor16780 avançou dos ciclos1→3→8. Flags/modelos/ledger UTC/tombstones corretos; zero avaliações retiradas recriadas. Digests integrais idênticos imediatamente após limpeza; após retomada,2670 avaliações legadas,840 decisões Drex e históricos de trades/auditoria conferem. Ideias são mutáveis pelo worker retomado; não se afirma igualdade posterior. HTML/assets servidos idênticos ao novo dist; ver relatório forense.
- [x] **7. Diagnosticar contexto e registrar limite do aceite visual:** produtor real ausente e builder disponível fixture-derived; nenhum export/scanner adicional iniciado. Contexto permanece unavailable/missing. Tabbit CLI_REGISTRATION_UNAVAILABLE; navegador não reiniciado/reparado. **Aceite visual continua não comprovado**, explicitamente registrado; build/testes não são substitutos.
- [x] **8. Entrega documental:** relatório atualizado com exclusões819, preservação e sua ressalva pós-retomada, serviços/PIDs, ledger desde2026-12-01T10:24:56Z e pendências externas. Gate/coleta pareada permanecem false; sem commit/push/merge. Documentação final sincronizada por hashes, sem reaplicar código ou limpeza.

## Revisão do plano

Cobertura: remoção/configuração/UI/registros (1, 6, 7); consumo real/UTC/Drex (2, 6); disponibilidade e isolamento (2, 3); amostra/datas/coortes/promoção (5, 6); contexto (4, 7); segurança e aplicação verificada sem backup (7). Mudanças de UI não introduzem novas ações financeiras. Pareamento controlado é entregue como capacidade opt-in, não um experimento pago ativado implicitamente.

**Estado:** implementação e aplicação operacional concluídas, com limites externos explícitos: QA visual não comprovado e contexto real indisponível. Task7 encerrou com58 regressões e25 testes frontend; suíte completa pós-fixes1419 passed/3 skipped. Evidências e decisões em `.superpowers/sdd/2026-12-01-ict-ai-operational-remediation/progress.md`. Nenhum commit/push/merge autorizado ou realizado; não repetir limpeza/restart.
