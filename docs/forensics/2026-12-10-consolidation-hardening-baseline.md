# Baseline e registro de defeitos — consolidation hardening

**Data:** 2026-12-10

**Estado deste registro:** baseline congelada; todos os defeitos e gates abaixo permanecem em aberto.

**Estado de merge:** **BLOQUEADO** por falhas/erros, remediações pendentes e aprovações ainda não registradas.

## 1. Identidade e execução atual

| Campo | Valor |
|---|---|
| Worktree | worktree vinculada `integration-consolidate` |
| Branch | `integration/consolidate-features` |
| HEAD | `6b6f1f70e618e4beba17555a7a08e230641c8635` |
| Comando | `py -3.14 -m pytest -q -m "not live_provider"` |
| Tipo de evidência | uma execução completa já realizada neste HEAD, em 2026-12-10 |
| Duração | `1220.88s` |

Resultado real registrado dessa execução:

```text
46 failed, 2723 passed, 2 skipped, 3 deselected, 110 warnings, 3 errors in 1220.88s
```

A decomposição dos itens não verdes é:

| Classe | Quantidade | Destino obrigatório |
|---|---:|---|
| Falhas de fingerprints/escopo research | **45 failed** | Research Tasks 3–5, com a base de hash preservada pelas Tasks 1–2 |
| Falha ambiental Drex | **1 failed** | DST Task 4 |
| Erros de fixtures research | **3 errors** | Research Tasks 3–5 |
| Passes/skip/deselect da mesma execução | **2723 passed, 2 skipped, 3 deselected** | Fotografia da baseline; não são remediações nem autorização para novos skips/deselects |

Portanto, **46F = 45F research + 1F Drex**, e os **3E research são contados separadamente**. Não existem 46 falhas de fingerprints nesta baseline.

A suíte não foi repetida nesta tarefa documental porque a execução completa neste HEAD já estava disponível; essa foi uma decisão do controlador, não uma instrução do implementer brief. O sumário real e os 49 nodeids foram preservados em `docs/forensics/2026-12-10-consolidation-hardening-baseline-summary.txt`, extraídos do log integral mantido em `.superpowers/sdd/2026-12-10-consolidation-hardening/baseline-pytest-full.out`. O resultado inclui **110 warnings** e a duração apresentada pelo pytest `(0:20:20)`.

O HEAD e a branch foram confirmados por `git rev-parse HEAD` e `git branch --show-current`. O `git status --short` inicial não estava vazio e listou exatamente estes 11 caminhos conhecidos:

- `docs/superpowers/plans/2026-12-10-consolidation-hardening.md`
- `docs/superpowers/plans/2026-12-10-documentation-hardening.md`
- `docs/superpowers/plans/2026-12-10-dst-shadow-remediation.md`
- `docs/superpowers/plans/2026-12-10-g2-economics-remediation.md`
- `docs/superpowers/plans/2026-12-10-research-baseline-remediation.md`
- `docs/superpowers/specs/2026-12-10-consolidation-hardening-design.md`
- `docs/superpowers/specs/2026-12-10-documentation-hardening-design.md`
- `docs/superpowers/specs/2026-12-10-dst-shadow-remediation-design.md`
- `docs/superpowers/specs/2026-12-10-g2-economics-remediation-design.md`
- `docs/superpowers/specs/2026-12-10-research-baseline-remediation-design.md`
- `docs/forensics/2026-12-10-consolidation-hardening-baseline.md` (o artefato-alvo da Task 1)

Não foi encontrada alteração desconhecida; os dez planos/specs não foram modificados nesta tarefa.

## 2. Execução atual versus reconstrução histórica

Os dois registros respondem a perguntas diferentes e não podem ser misturados.

| Aspecto | Execução atual — baseline deste hardening | Reconstrução histórica |
|---|---|---|
| HEAD | `6b6f1f70e618e4beba17555a7a08e230641c8635` | fotografia associada a `6d2eb86` |
| Método | comando único da suíte completa | chunks executados em momentos/estados diferentes |
| Resultado | **46F + 3E**, 2723P, 2S, 3D, 110W, 1220.88s | **45F + 3E de fingerprints**, mais **1F Drex** fora desse subtotal |
| Uso autorizado | baseline atual e gate de remediação | identificar causa raiz, nodeids e escopo histórico |
| Uso proibido | — | substituir a execução atual ou apresentar 2685P como resultado de uma suíte completa no HEAD atual |

A reconstrução histórica em `docs/forensics/2026-12-10-consolidation-residuals-review.md` registra 2685 passes somados de chunks, mas o próprio relatório proíbe tratá-los como fotografia única: havia mudança de estado entre chunks e sobreposição com o gate de backtest. A antiga baseline de step0 (`1401 passed/5 failed`) também não representa este HEAD e não é usada aqui.

## 3. Inventário completo das 45F + 3E research e da 1F Drex

### 3.1. Identidade e assinatura dos nodeids na execução atual

Os nodeids abaixo foram extraídos de `docs/forensics/2026-12-10-consolidation-hardening-baseline-summary.txt`, o sumário da execução atual completa em `6b6f1f7`. A lista contém **45 falhas research únicas, 1 falha Drex e 3 erros**, não uma lista reconstruída de chunks. O verificador compara os conjuntos completos — incluindo parâmetros — em vez de confiar apenas nas contagens.

Cada uma das 45 falhas research contém o código `unfingerprinted_dependency`. O log inclui ocorrências de `services/dst_shadow_dashboard.py`, mas nem toda mensagem exibe o prefixo de exceção ou o caminho: algumas mostram apenas `Actual message` ou `research: unfingerprinted_dependency`. O roteamento usa o código presente em todos os blocos, sem presumir formato de stack ou módulo idêntico em todos eles.

Comparação histórica, sem usá-la como evidência da execução atual: `final-chunkD-failures.txt` contém 14 nodeids de `test_scheduling.py`, e `final-chunkD.txt` tinha 38F porque incluía dois casos `test_dst_adapter.py::test_zero_native_risk_is_invalid_not_a_breakeven[...]`. Uma inspeção AST/grep de `tests/research/test_dst_adapter.py` no HEAD atual encontrou 25 funções de teste e **nenhuma ocorrência** desse nome; portanto, os dois casos não entram na reconciliação histórica 36 + 8 + 1 = 45. Nenhum teste foi removido, reintroduzido, convertido em skip ou filtrado nesta tarefa.

### 3.2. Fingerprints — 45 falhas

Todos os grupos desta subseção têm a mesma cadeia de remediação: **Research Task 3** (loader compartilhado e união aditiva), **Research Task 4** (proposta de manifesto e clausura recalculada) e **Research Task 5** (clausura dinâmica, revisão e aprovação humana). As **Tasks 1–2** tornam `hash_basis` declarado e efetivamente consumido; não autorizam remover dependências do escopo.

- **`tests/research/test_artifacts.py` — 9F → Research Tasks 3–5**
  - `test_completed_run_is_hash_checked_and_reused_without_replay`
  - `test_campaign_is_immutable_and_failed_attempt_precedes_replay`
  - `test_reused_period_lists_previous_campaign_references`
  - `test_crash_before_rename_leaves_checkpoint_but_no_complete_run`
  - `test_checkpoint_tampering_and_incomplete_results_fail_closed`
  - `test_invalid_native_parameters_leave_no_campaign_or_artifacts[parameters3-unknown_fields]`
  - `test_invalid_native_parameters_leave_no_campaign_or_artifacts[parameters4-invalid_config]`
  - `test_partial_has_no_publishable_trade_or_metric_files`
  - `test_two_processes_publish_one_verified_result`
- **`tests/research/test_runner.py` — 7F → Research Tasks 3–5**
  - `test_cost_scenarios_do_not_repeat_simulation`
  - `test_gross_only_reaches_cost_api_and_quality`
  - `test_same_symbol_in_two_sources_has_distinct_jobs`
  - `test_failed_zero_trade_job_is_not_lost_from_quality`
  - `test_checkpoint_reuse_does_not_replay_and_checks_identity`
  - `test_quality_scope_is_preserved_for_paths`
  - `test_partial_dataset_quality_survives_no_signals`
- **`tests/research/test_scheduling.py` — 14F → Research Tasks 3–5**
  - `test_one_and_two_workers_have_same_records`
  - `test_estimated_budget_rejects_before_loading_without_truncation[1]`
  - `test_estimated_budget_rejects_before_loading_without_truncation[2]`
  - `test_worker_failure_keeps_prior_checkpoints`
  - `test_capturable_memory_error_is_structured[1]`
  - `test_capturable_memory_error_is_structured[2]`
  - `test_post_load_reestimate_refuses_without_replay`
  - `test_parallel_rejects_nonimportable_factory_without_fallback`
  - `test_post_load_growth_is_readmitted_with_global_headroom[symbols0]`
  - `test_post_load_growth_is_readmitted_with_global_headroom[symbols1]`
  - `test_registry_resource_declaration_reaches_inline_and_spawn[1]`
  - `test_registry_resource_declaration_reaches_inline_and_spawn[2]`
  - `test_undeclared_dynamic_resource_refuses_job_without_checkpoint[1]`
  - `test_undeclared_dynamic_resource_refuses_job_without_checkpoint[2]`
- **`tests/research/test_reporting.py` — 3F → Research Tasks 3–5**
  - `test_report_is_regenerated_without_replay_or_mt5`
  - `test_report_preserves_quality_for_failed_empty_jobs`
  - `test_report_keeps_all_variants_and_scenarios_not_only_best`
- **`tests/research/test_cli.py` — 1F → Research Tasks 3–5**
  - `test_offline_cli_audit_freeze_run_report_and_partial_status_without_mt5`
- **`tests/research/test_evaluation.py` — 1F → Research Tasks 3–5**
  - `test_runner_quality_index_flows_to_evaluator_without_terminal`
- **`tests/research/test_execution_isolation.py` — 1F → Research Tasks 3–5**
  - `test_execution_has_no_operational_imports_or_store_writes`
- **`tests/research/test_end_to_end.py` — 8F → Research Tasks 3–5**
  - `test_benchmark_synthetic_baseline_captures_current_dependency_closure`
  - `test_nonempty_acquire_freeze_cost_metrics_report_and_deterministic_resume[dst-None]`
  - `test_nonempty_acquire_freeze_cost_metrics_report_and_deterministic_resume[ict-native_input_parity]`
  - `test_nonempty_acquire_freeze_cost_metrics_report_and_deterministic_resume[ict-historical_verified]`
  - `test_third_registered_adapter_runs_unchanged_pipeline`
  - `test_missing_context_and_short_tail_never_become_negative_evidence`
  - `test_benchmark_measures_real_nonempty_work_and_repeatable_content[dst]`
  - `test_benchmark_measures_real_nonempty_work_and_repeatable_content[ict]`
- **`tests/test_research_dashboard.py` — 1F → Research Tasks 3–5**
  - `test_real_child_audit_freeze_run_and_verified_report`

Conferência aritmética: **9 + 7 + 14 + 3 + 1 + 1 + 1 + 8 + 1 = 45 falhas**.

### 3.3. Research — 3 erros de fixture

Os três erros são parametrizações de `tests/research/test_reporting.py::test_partial_job_counters_and_clock_evidence_remain_accessible_without_trades`:

- `[initial]`;
- `[regenerated]`;
- `[api]`.

**Mapa:** Research Tasks 3–5, na mesma cadeia de escopo/manifesto das 45F. Erro de fixture não é skip e não pode ser removido da contagem ou do gate.

### 3.4. Drex — 1 falha ambiental

- `tests/test_ict_ai_cohorts.py::test_reviewer_uses_actual_drex_version` — **1F**.
- Manifestação registrada: `KeyError: 'prompt_version'` quando a configuração de provider ausente produz `status='not_configured'` antes do roteamento Drex.
- **Mapa:** **DST Task 4**; tornar o teste hermético com `METATRADER_DASH_AI4_API_KEY=sk-test` via `monkeypatch`, mantendo `review_idea` mockado e nenhuma rede. Não remover gate de provider, não usar `.env.ai`, não usar skip e não alterar produção para essa finalidade.
- **Mapa documental relacionado:** Documentation Task 3 registra por addendum por que a antiga proposta “Drex sem provider” não faz parte desta correção.

## 4. As 17 dependências locais fora do escopo

Cada entrada abaixo é um item de escopo research, não um defeito funcional autônomo. **Todas as 17** estão atribuídas a **Research Task 3** (união pelo helper), **Task 4** (proposta com hashes/clausura reais) e **Task 5** (descoberta dinâmica e aprovação). Nenhuma pode ser escondida para fazer a captura passar.

| ID | Caminho | Tasks e remissão |
|---|---|---|
| DEP-01 | `services/ai/runtime.py` | Research 3, 4, 5 |
| DEP-02 | `services/dst_shadow_dashboard.py` | DST 1–2 como consumidor da captura; Research 3, 4, 5 |
| DEP-03 | `services/backtest_adapters.py` | Research 3, 4, 5; API preservada por G2 |
| DEP-04 | `services/economics_policy.py` | G2 Task 2 como consumidor da policy; Research 3, 4, 5 |
| DEP-05 | `services/backtest_contract.py` | Research 3, 4, 5; G2 Task 4 preserva o envelope, sem editá-lo |
| DEP-06 | `services/ict/ai_cohorts.py` | Research 3, 4, 5 |
| DEP-07 | `services/backtest_matrix.py` | G2 Task 5 e Research 3, 4, 5 |
| DEP-08 | `services/ict/ai_command.py` | Research 3, 4, 5 |
| DEP-09 | `services/context/shared_contract.py` | Research 3, 4, 5 |
| DEP-10 | `services/ict/value_profile.py` | Research 3, 4, 5 |
| DEP-11 | `services/ict/vp_api.py` | Research 3, 4, 5 |
| DEP-12 | `services/ict/vp_observations.py` | Research 3, 4, 5 |
| DEP-13 | `services/ict/vp_runner.py` | Research 3, 4, 5 |
| DEP-14 | `services/ict/vp_metrics.py` | Research 3, 4, 5 |
| DEP-15 | `services/dst_shadow_filters.py` | DST 1–2 como dependência da captura; Research 3, 4, 5 |
| DEP-16 | `services/storage/dst_shadow_store.py` | DST 1–2 como arquivo separado; Research 3, 4, 5 |
| DEP-17 | `tests/test_ict_vp_storage.py` | Research 3, 4, 5 |

Remissão cruzada significa consumo/alteração comportamental, não necessariamente edição do arquivo: G2 Tasks 1–5 modificam engine/modelos/métricas/matriz, enquanto `economics_policy.py` e `backtest_contract.py` são preservados. A contagem de substituídos será recalculada sobre o diff final, não inferida desses nomes.

Essas 17 ausências são relativas ao escopo do fixture. Elas não devem ser confundidas com o delta final contra o predecessor de 587 entradas: **118 substituídos + 41 novos + 469 idênticos = 628 entradas são metas do plano, a recalcular** sobre o código final, nunca números aprovados nesta baseline.

## 5. Mapa completo dos demais defeitos para os quatro subplanos

As falhas da suíte não esgotam o escopo. G2 e parte de DST não têm todas as regressões ativas na baseline porque testes antigos foram descartados durante a integração; isso não reduz sua prioridade nem os transforma em aprovação.

### 5.1. `2026-12-10-g2-economics-remediation.md`

| ID | Defeito/risco em aberto | Task responsável |
|---|---|---|
| G2-01 | USD fixo, bid atual, tabela de fallback e dupla conversão podem produzir P&L plausível incorreto | Task 2 — remover FX/fallback e aplicar policy fail-closed |
| G2-02 | Policy aprovada não é consumida; runs precisam bloquear mesmo com mesma moeda, bem como diante de servidor/moeda/símbolo inválido ou metadata ausente | Task 2 |
| G2-03 | `account_info`/`symbol_info`, tick metadata e snapshot do início do run não são capturados/propagados com contrato completo; tick size/value ou moeda inválida exige falha | Tasks 1–2 |
| G2-04 | Direcionais não chegam ao fechamento por TP/SL/sinal | Task 3 |
| G2-05 | MTM, adverse excursion, posições abertas e fechamento END não recebem os mesmos direcionais verificados | Task 3 |
| G2-06 | `BacktestResult`/relatório não expõem status, economia, custos, spread e snapshot; bloqueado/ausente não pode virar `$0.00` | Task 1 |
| G2-07 | Falha alterna `BacktestResult` e envelope dict (`failed_run`), inclusive em `SYMBOL_INFO_UNAVAILABLE` | Task 4 — engine somente com resultado tipado; fachada preserva contrato |
| G2-08 | Matriz agrega rankings/`best` com runs falhos, bloqueados ou monetários sem base; runs R precisam manter sua regra distinta | Task 5 |
| G2-09 | Runs monetários antigos sem economia precisam ser `legacy_unverified`, com exclusões/motivos visíveis | Tasks 5–6 |
| G2-10 | Inventário read-only de runs/matrizes/relatórios não-USD desde 2025-12-25 ainda não foi produzido; ausência de banco não pode ser relatada como universo zero | Task 6 |

### 5.2. `2026-12-10-dst-shadow-remediation.md`

| ID | Defeito/risco em aberto | Task responsável |
|---|---|---|
| DST-01 | Worker não faz checkpoint/captura dos eventos do ledger antes do retry | Task 1 |
| DST-02 | Fechamento precisa chegar ao shadow sem reativar feed/toast e mantendo `suppressed/dst_closed_alerts_disabled`; abertura permanece inalterada | Task 2 |
| DST-03 | Falha de captura/manifesto inválido não pode alterar ledger, alertas ou retry; disabled não pode fazer I/O e retry não pode duplicar eventos | Tasks 1–2 |
| DST-04 | Ramo `else` morto após o `continue` de fechamento permanece no fluxo | Task 2 |
| DST-05 | Regressões permanentes para stub real com `time` e stub injetado sem `time` ainda são exigidas | Task 3 |
| DST-06 | `open_sig` sem `time` pode selecionar prefixo errado/abortar fluxo; deve retornar intent inactionable, não chamar provider e não derrubar demais símbolos | Task 3 |
| DST-07 | Teste Drex depende de configuração externa/`.env.ai` | Task 4; mesma 1F descrita na seção 3.4 |

### 5.3. `2026-12-10-research-baseline-remediation.md`

| ID | Defeito/risco em aberto | Task responsável |
|---|---|---|
| RES-01 | 45F + 3E por escopo/fingerprint e as 17 dependências fora do fixture | Tasks 3–5; inventário nas seções 3–4 |
| RES-02 | `CodeBaseline` não declara `hash_basis`; LF/CRLF/misto/neutro e legado vazio precisam de contrato | Task 1 |
| RES-03 | `capture_code` não consome/valida `hash_basis` sobre todos os bytes já hasheados | Task 2 |
| RES-04 | Fixture e benchmark duplicam carregamento/união de baseline | Task 3 — helper compartilhado |
| RES-05 | Manifesto aditivo, predecessor, hashes, `commit`, `review_range` e deltas ainda precisam ser gerados sobre código final limpo/commitado | Task 4; geração final e validação na Task 5 |
| RES-06 | Texto editorial mistura 522/468/54/106 com 587/469/118/41 | Task 4 e Documentation Task 3, somente por addendum |
| RES-07 | Clausura estática pode omitir dependências dinâmicas carregadas em `sys.modules` | Task 5 — suíte real e registro de qualquer dependência restante como bloqueio |
| RES-08 | Geração e aprovação ainda precisam permanecer separadas; proposta sem `approval_reference` não é autorização de produção | Tasks 4–5 |
| RES-09 | Assinatura precisa referenciar a árvore exata revisada e ocorrer em commit separado, com evidência append-only | Task 5; nenhum commit/assinatura autorizado por este registro |

### 5.4. `2026-12-10-documentation-hardening.md`

O template inseguro e a documentação incoerente **estão explicitamente dentro do escopo bloqueante**, embora não apareçam como falhas da suíte.

| ID | Defeito/risco em aberto | Task responsável |
|---|---|---|
| DOC-01 | `.env.example` copiado sem edição permite comandos e ntfy: `OPERATIONAL_ALLOW_COMMANDS=true`, `NTFY_ENABLED=true`, `NTFY_TOPIC=mt5-dash` | Task 1 — defaults fail-closed |
| DOC-02 | Template contém opção deprecada `OPERATIONAL_API_OWNS_RUNTIME`, usa `CALENDAR_REFRESH_HOURS=24` e não contém o contrato `ICT_AI_CANDIDATE_STATES=armada,na_zona` | Task 1 |
| DOC-03 | Chaves documentadas/ausentes e comentários de auto-disable, catch-up, budget e opções ICT sem consumidor estão desalinhados; o plano exige validar as 12 chaves anteriormente ausentes | Task 1 |
| DOC-04 | README, quick start e fonte oficial não refletem oito papéis, Python 3.14, alertas `IDEA_*`, catch-up com piso de dois TFs, `trade_history.v1.json`, JSON residual e limites reais | Task 2 |
| DOC-05 | Automação documentada não corresponde a save tentando armar, watch rearmando após restart/reconnect, falha latched, flat por ciclo e aviso global de `stop_dashboard.bat` | Task 2 |
| DOC-06 | IA/Value Profile desatualizados: v2 default/v3 selecionável, candidatos, limites, horário, ausência de promessa de enforcement Drex e runs locais sem equivalência a aceite; Fases B/C fora | Task 2 |
| DOC-07 | Taxonomia vigente/histórica, `docs/README.md`, `STATUS.md`, `DECISIONS.md`, índices e os 13 documentos classificados precisam ser portados/revalidados sem apagar histórico | Task 2 |
| DOC-08 | Dois menores antes diferidos: cinco banners sem links para STATUS/DECISIONS e `AUTOMATIONS_CURRENT_STRUCTURE.md` ainda listado como guia atual | Task 2 |
| DOC-09 | Relatório de resíduos mistura HEAD/contagens históricas e atuais, deltas, aceite shadow e proposta Drex B | Task 3 por addendum; RES-06 também pertence a Research Task 4 |
| DOC-10 | `pr-body.md` não separa pure-merge/hardening e contém HEAD, contagem de commits, checkpoints e testes desatualizados | Task 3, somente com dados reais ao final |
| DOC-11 | Evidência final e STATUS ainda não podem declarar prontidão; precisam de HEAD/testes/limites/aprovações reais e links locais válidos | Tasks 3–4 |
| DOC-12 | Gate documental e operacional ainda não executado: links, `git diff --check`, suíte 0F/0E, Node, build e revisão sem Critical/Important aberto | Tasks 4–5 |

### 5.5. Os cinco resíduos e a categoria higiene

| Resíduo | Mapeamento explícito |
|---|---|
| 1. Fingerprints research | Research Tasks 1–5: `hash_basis`, captura, helper, manifesto e aprovação. |
| 2. Captura DST-shadow | DST Tasks 1–2: checkpoint, eventos opened/closed, fail-open e banco separado. |
| 3. `intent_inputs`/warmup | Bug original já presente no código; DST Task 3 adiciona os guards e trata `open_sig` sem `time`. Não reaplicar uma segunda correção. |
| 4. Guard de moeda G2 | G2 Tasks 1–6: policy, direcionais, erros, relatório, matriz e inventário. |
| 5. `drex_version` ambiental | DST Task 4: chave fictícia via monkeypatch e mock, sem provider real nem skip. |

A categoria **higiene** do brief cobre os demais itens não funcionais: template fail-closed, documentação/taxonomia, relatório editorial, PR body, links, evidência, menores e gates documentais (Documentation Tasks 1–5). Ela não é um sexto resíduo nem uma categoria dispensável.

### 5.6. Testes descartados na integração

Os testes descartados por decisão pure-merge **não serão restaurados automaticamente**: o descarte foi intencional e não é um convite a reintroduzir contratos legados. A cobertura atual será recriada para o comportamento vigente:

- guards monetários novos em G2 Tasks 1–4, em vez dos antigos testes de engine/sizing;
- captura e fechamento shadow em DST Tasks 1–3, em vez dos antigos testes de worker inline;
- testes de escopo/EOL em Research Tasks 1–5, sem rebaixar ou remover dependências;
- o descarte permanece registrado como decisão em `docs/superpowers/plans/2026-12-10-branch-consolidation.md` e no relatório de resíduos.

Portanto, nenhum teste legado fica “sem dono”: a decisão de não restaurar é explícita e suas regressões atuais têm Tasks específicas.

## 6. Cobertura e regras bloqueantes

### 6.1. Regra de cobertura da execução

Neste inventário, todas as **45F + 1F + 3E**, as **17 dependências** e os itens G2/DST/research/documentação têm pelo menos uma Task nos quatro subplanos. Isso significa apenas que o escopo conhecido tem dono; **não significa que os defeitos foram corrigidos**.

**Qualquer defeito, falha, erro, dependência ou achado sem uma Task explícita bloqueia imediatamente a execução.** O item deve ser registrado e adicionado ao subplano adequado antes de continuar; é proibido omiti-lo, agrupá-lo de forma invisível, convertê-lo em skip/deselect ou declarar prontidão enquanto não houver dono e remediação verificada.

### 6.2. Regra de falha e merge

**Qualquer falha ou erro presente bloqueia merge; qualquer verificação exigida e ainda não executada também bloqueia merge.** Em particular, a baseline atual **46F + 3E** bloqueia merge agora. O gate final precisa executar novamente, no HEAD final:

```text
py -3.14 -m pytest -q -m "not live_provider"
```

e obter **0 failed / 0 errors**, sem reduzir cobertura. Node, build, checks documentais e revisão independente também permanecem gates conforme o plano global e Documentation Task 5.

### 6.3. Regra de aprovação e merge

**Qualquer aprovação exigida e ausente bloqueia merge.** Em especial:

- gerador executado não equivale a aprovação research;
- `approval_reference` vazio/ausente ou falta de aprovação humana explícita mantém o projeto não pronto para merge;
- a proposta precisa identificar o SHA real do código final limpo e `review_range=15bb796..<SHA real>`;
- assinatura somente após revisão explícita dos 118+41, hashes, clausura e diff, em commit separado e autorizado;
- aceites MT5/browser/providers/Value Profile não podem ser inventados nem inferidos de testes locais.

## 7. Limites deste registro

- Este arquivo é aditivo e não reescreve a investigação histórica.
- Nenhum código de produção, teste, template, manifesto ou baseline anterior foi alterado nesta tarefa.
- Nenhum serviço/provider foi iniciado, nenhum dado secreto foi usado e nenhum commit foi criado.
- O log bruto completo está preservado em `.superpowers/sdd/2026-12-10-consolidation-hardening/baseline-pytest-full.out`; o sumário real também foi anexado em `docs/forensics/2026-12-10-consolidation-hardening-baseline-summary.txt` para evidência portátil. Os logs de chunks são usados somente para reconciliação histórica.
- Nenhuma remediação, aprovação, suíte verde ou prontidão para merge é declarada por este documento.
