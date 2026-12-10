# Forensic ICT and Operations Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use `executing-plans` to implement task-by-task, directly and sequentially, without subagents. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Corrigir o agendamento ICT e tornar contratos e limitações visíveis sem reintroduzir os patches refutados pelo laudo.

**Architecture:** Helpers puros com relógio fixo para janelas temporais; testes de caracterização preservam lifecycle e dedupe. Mudanças de taxonomia são aditivas e observabilidade do seed DST não muda sua política de replay.

**Tech Stack:** Python 3.14, pytest, SQLite temporário; Markdown para documentação. Sem chamada a provedor, browser ou conta.

**Spec:** `docs/forensics/2026-12-06-laudo-motores-alertas-backtest.md`; coordenador `2026-12-06-forensic-remediation.md` neste diretório.

## Global Constraints

- Aplicam-se todas as restrições do coordenador. O3 requer G4; O4 requer G5; O5 libera apenas observabilidade DST-06 sem decisão de sessões.
- ICT-01 e INT-01 ficam **retirados**, não corrigidos; testes caracterizam invariantes existentes e podem começar verdes.
- CAL-01/02 dependem do desenho ponta a ponta em G3; este documento não autoriza patch parcial em shadow ou `predict`.
- Não ligar `ICT_AI_GATE`, implementar botão para ele, mudar `target_on_first_bar`, expurgar JSONL ou habilitar notificações deliberadamente ausentes.

## Review Focus

1. Instante exato da borda com offset fracionário não espera período extra — O1.
2. Zonas `partial/mitigated` e migração de banco v9 preservam contratos corretos — O2.
3. Eventos passados/próximos sobrepostos e arredondamento não estreitam/ampliam blackout — O3.
4. Estado final sem trade não vira amostra de win rate/R — O4.
5. Falha na persistência do seed não consome cursor nem informa seed concluído — O5.

## Mapa de arquivos

- Modify `services/ict/alert_worker.py:_next_close_delay`, helper de notícias e contexto, seleção de relatórios e publicação de status.
- Modify `services/ict/engine.py:build_setups` somente após G4, usando helper puro compartilhado de blackout.
- Modify `services/ict/reports.py`, `services/dema_supertrend_tracker.py` para contagens e seed observável.
- Modify `README.md`, `docs/IA.md` para contratos aprovados; não reescrever o laudo histórico.
- Create `tests/test_ict_close_schedule.py`, `tests/test_ict_forensic_preserved_contracts.py`, `tests/test_ict_news_window_contract.py`, `tests/test_ict_report_taxonomy.py`.
- Expand `tests/test_dema_supertrend_tracker.py`; reutilizar suites delivery, temporal, calibration, protections e AI existentes.

## Task O1: Agendamento na borda modular (INT-02)

**Files:** Modify `services/ict/alert_worker.py:_next_close_delay`; Create `tests/test_ict_close_schedule.py`.

**Interfaces:** manter `_next_close_delay(seconds: int, offset_hours: float, now: Optional[float] = None) -> float`. Intervalos positivos vigentes; grace=10s, mínimo=30s. Na borda exata o alvo é o fechamento recém-atingido, não o próximo período.

- [ ] **1. RED:** `test_exact_close_keeps_only_minimum_delay`: seconds300/now600/offset0 ⇒30. `test_close_schedule_preserves_grace_and_floor`: now599⇒30, now570⇒40, now601⇒309. Parametrizar offset5.5 ajustando now para mesmo resto do server clock e TF300/900/3600/14400; fixar relógio explicitamente.
- [ ] **2. Run:** `py -3.14 -m pytest -q tests/test_ict_close_schedule.py`. RED na borda, valor atual310.
- [ ] **3. Implementar:** `server_ts=now+offset_hours*3600`; `remaining=(-server_ts) % seconds`; retornar `max(30.0, remaining+10)`. Não arredondar timestamps para “perto” da borda; não mudar offsets/proteções simultaneamente.
- [ ] **4. GREEN:** comando anterior mais `py -3.14 -m pytest -q tests/test_ict_alert_worker.py`. `test_just_before_and_after_close_are_distinct` usa epsilon=.001 ⇒ antes30, depois approximately309.999 para seconds300. Isto é política da borda exata, não retry de qualquer atraso operacional.
- [ ] **5. Revisar/commit isolado:** `fix(ict): avoid an extra period at exact close boundaries`.

## Task O2: Blindar contratos refutados (ICT-01/INT-01)

**Files:** Create `tests/test_ict_forensic_preserved_contracts.py`; Reuse `tests/test_ict_audit_delivery_regressions.py`; Read `services/storage/sqlite_store.py` migração10, `list_zones`, `retire_zones_not_in`. **Sem patch de produção esperado.**

**Interfaces:** usar APIs reais de SQLiteStore já reproduzidas em R6/R7 do anexo, copiando fixtures completas para o teste, sem importar o script executável. Banco sempre em tmp_path.

- [ ] **1. Caracterização:** `test_retired_zone_contract_preserves_current_and_expires_missing` parametriza terceira zona active/mitigated/partial, current={z1}, retired={z2}, zonas existentes z1/z2/z3. Rodar as chamadas reais de R6 e exigir z1active/z2invalidated/z3expired. `test_lifecycle_uniqueness_does_not_forbid_recurring_generic_alerts` exige insert IDEA_TARGET `[True,False,False]`, PRICE_IN_ZONE `[True,True,True]`; não chamar isso de teste de cooldown, que está na suíte existente.
- [ ] **2. Run:** `py -3.14 -m pytest -q tests/test_ict_forensic_preserved_contracts.py tests/test_ict_audit_delivery_regressions.py`. Esperado GREEN já no código atual; não fabricar RED para um achado retirado.
- [ ] **3. Revisar:** se falhar, comparar fixture/anexo e trabalho atual antes de concluir regressão. Não aplicar o patch invertido ou UNIQUE global. Confirmar execução dos testes `test_generic_alert_key_can_recur_after_cooldown` e `test_existing_v9_database_gets_lifecycle_alert_dedup_migration`.
- [ ] **4. Commit isolado:** `test(ict): preserve zone lifecycle and partial alert uniqueness`.

## Task O3: Janela anterior/posterior independente (DOC-03; requer G4)

**Files:** Create `services/ict/news_windows.py`, `tests/test_ict_news_window_contract.py`; Modify `services/ict/alert_worker.py:minutes_to_next_event`, `_context_for`, `services/ict/engine.py:build_setups`; Read chamadores de `minutes_to_next_event` antes de mudar tipo.

**Interfaces propostas para aprovação G4:** helper puro `in_news_blackout(minutes_to_event: Optional[float], *, before_min: float = 30, after_min: float = 30) -> bool`, intervalo inclusivo `-after_min <= delta <= before_min`, None/não finito=False. `minutes_to_next_event(..., after_min: float = 30) -> Optional[float]` passa a preservar fração; contexto adiciona `news_blackout_before_min`, `news_blackout_after_min`, sem importar config global no motor puro. Chamador direto sem chaves usa30/30, preservando compatibilidade.

- [ ] **1. RED:** `test_after_window_above_thirty_is_not_truncated`: after60/delta-45 ⇒True; after10/delta-15 ⇒False. `test_before_window_is_independent`: before30/after60/delta31⇒False. Testar bordas -60/+30 e epsilon fora. Fixture de setups válida existente deve mostrar mudança real de `suppressed_by_news`, não só retorno do helper.
- [ ] **2. Run:** `py -3.14 -m pytest -q tests/test_ict_news_window_contract.py`. RED por helper ausente/literal ±30.
- [ ] **3. Implementar:** compartilhar helper entre contexto e `build_setups`; seleção considera eventos de moedas relevantes que ainda estão no after, escolhendo menor delta válido como hoje. Se um passado ainda está na janela, um evento futuro distante não o oculta. Preservar frações ao transmitir contexto; UI que exija inteiro formata só na apresentação.
- [ ] **4. GREEN:** mesmo comando mais alert_worker/ideas/temporal. `test_overlapping_event_windows_do_not_hide_active_blackout` usa passado-45 e futuro+120 com after60 ⇒True; `test_fractional_minutes_do_not_expand_window` usa evento futuro30min30s ⇒False. Testar evento passado fora do after e contexto indisponível sem supressão sintética.
- [ ] **5. Revisar/commit isolado:** `fix(ict): honor independent before and after news windows`. Não criar BEFORE configurável em config/env sem decisão explícita de G4; o default30 é suficiente para esta proposta.

## Task O4: Finais, trades e status honesto (REP-01/DOC-01/02; requer G5)

**Files:** Modify `services/ict/reports.py`, `services/ict/alert_worker.py` seleção diária/status, `README.md`, `docs/IA.md`; Create `tests/test_ict_report_taxonomy.py`; Read `tests/test_alert_worker_context.py`, `tests/test_ict_ai_api.py` e testes que afirmam não emissão.

**Interfaces propostas G5:** preservar `daily_summary(...) -> dict` e `weekly_report(...) -> dict`; acrescentar `final_count`, `traded_count`, `terminal_without_trade_count`. Final = state em `ideas.FINAL_STATES`; traded = outcome M5 em `ideas.TRADE_STATES`; terminal_without_trade = final sem outcome negociado. Não inferir outcome a partir do state. Campos antigos `resolved`/`ideas_resolved` mantêm regra antiga durante compatibilidade, marcada explicitamente; notificações passam a usar a nova contagem final com texto `finalizada(s)`.

- [ ] **1. RED:** `test_final_states_are_not_trade_outcomes` usa sete ideias, uma por FINAL_STATES: alvo/stop/tempo com outcomes correspondentes e R +2/-1/-.5; expirada/invalidada/descartada/sem_m5 sem outcome/R. Exigir final7/traded3/terminal_without_trade4; estatísticas econômicas calculadas só com três R negociados, sem preencher os demais com zero. Variante state=expirada/outcome=tempo conta traded, não non-trade. `test_daily_worker_does_not_prefilter_out_terminal_nontrades` cobre seleção no worker.
- [ ] **2. Run:** `py -3.14 -m pytest -q tests/test_ict_report_taxonomy.py`. RED por campos ausentes/filtro anterior.
- [ ] **3. Implementar:** coletar finais canônicos para campos novos e estatísticas por outcome; campo legado computado em separado, mantendo cancelada legada somente no compat. Weekly/daily usam mesma regra e documentam limites de paginação atuais, sem prometer exaustividade acima de2000/5000. Atualizar notification_lines e consumidores conforme inventário G5, sem mudar automaticamente denominadores antigos.
- [ ] **4. Documentação/status:** corrigir README para descrever emissões atuais comprovadas, não ativá-las para fazer caber o texto. Publicar no status existente `ai_gate_configured` e `ai_gate_applied: false`, preservando chave antiga; motivo literal `Flag publicada; sem aplicação no caminho de elegibilidade.` Distinguir de `gate_ready` estatístico. `test_ai_flag_status_does_not_change_eligibility` com flag false/true exige mesmo resultado de eligible e status aplicado false. Marcar checkpoint econômico pendente G3, sem alegar CAL resolvido.
- [ ] **5. GREEN:** `py -3.14 -m pytest -q tests/test_ict_report_taxonomy.py tests/test_ict_alert_worker.py tests/test_alert_worker_context.py tests/test_ict_ai_api.py tests/test_ict_performance_api.py`. Snapshot de textos não deve passar com emissão nova indevida. Se UI lê apenas flag antiga, documentar lacuna e incluir alteração do consumidor no inventário G5 antes de encerrar DOC-02.
- [ ] **6. Revisar/commit isolado:** `fix(ict): distinguish terminal ideas trades and advisory gate status`.

## Task O5: Seed DST observável sem replay fictício (DST-06)

**Files:** Modify `services/dema_supertrend_tracker.py:process_bars`, `services/ict/alert_worker.py` logging DST; Test `tests/test_dema_supertrend_tracker.py`. DST-05 continua em G5, sem sessão inventada.

**Interfaces:** preservar `process_bars(...) -> List[tuple[str,Dict[str,Any]]]`. Registrar log estruturado `dst_seed` com symbol/timeframe, `received_bars`, `ignored_bars=max(0,n-1)`, `processed_bars`; para retomada sem cursor no lote, log `dst_resume_cursor_missing`, sem alterar seleção atual. Não adicionar tabela nem escrever estado de diagnóstico fora da transação.

- [ ] **1. RED:** `test_first_seen_seed_logs_ignored_history_without_replay` fornece100 sinais fechados, caplog exige received100/ignored99/processed1 e somente última barra processada. `test_seed_write_failure_has_no_success_log_or_advanced_cursor` força `_persist` falhar e exige cursor/intents/trades restaurados e nenhum log de seed bem-sucedido. `test_restart_with_cursor_replays_only_new_bars` mantém comportamento existente e não anuncia novo seed.
- [ ] **2. Run:** `py -3.14 -m pytest -q tests/test_dema_supertrend_tracker.py`. RED esperado só na observabilidade ausente; proteção de replay já deve passar.
- [ ] **3. Implementar:** log de sucesso após `process_signal` retornar/persistir; erro continua propagado ao tratamento existente. Input vazio não avança cursor nem registra processamento fictício. Cursor ausente no lote recebe aviso distinguível da primeira visão. Não contar sinais não prontos como trade aberto.
- [ ] **4. GREEN:** mesmo comando mais `py -3.14 -m pytest -q tests/test_dst_alert_audit.py tests/test_dema_supertrend_board.py`. Confirmar nenhum evento/notificação extra por causa do log.
- [ ] **5. Revisar/commit isolado:** `chore(dst): report skipped seed history without fabricating replay`.

## Entrega e pendências intencionais

- [ ] Rodar suíte-base do coordenador e testes O1–O5 efetivamente liberados; registrar resultado e gates não executados.
- [ ] CAL-01/02, durabilidade/retenção e hipóteses têm investigações G2/G3/G6/G7/G8, não tarefas de produção aprovadas neste subplano. Uma decisão aprovada gera seu plano específico antes de codificar.
- [ ] Confirmar laudo/script inalterados e `git diff --check`; nenhuma execução de provider, migração de produção ou purge é parte da entrega.
