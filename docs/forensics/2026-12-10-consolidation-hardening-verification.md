# Verificação aditiva — consolidation hardening

**Data da reconciliação:** 2026-12-12
**Branch:** `integration/consolidate-features`
**Estado:** evidência parcial; hardening na working tree, sem commits. A **suíte global não está verde** e merge/produção permanecem bloqueados.

Este documento agrega somente execuções já registradas e verificações documentais desta etapa. Não reescreve a investigação de resíduos, não transforma gates de subsistema em suíte global verde e não registra aceite operacional. A Task 4 fecha somente os contratos documentais; commit/manifesto/aprovação e os gates globais das Tasks 6–7 permanecem para suas etapas próprias e deverão atualizar este arquivo com resultados realmente observados.

## Identidade e baseline

| Campo | Valor |
|---|---|
| HEAD commitado observado | `6b6f1f70e618e4beba17555a7a08e230641c8635` (`6b6f1f7`) |
| Descrição do HEAD | `feat(dst): disable feed and external alerts for closed Supertrend trades (user-requested)` |
| `main` preservada | `a5522bf2d822446794557000a304f5dfb9d57d1e` |
| Distância atual | 274 commits (`git rev-list --count main..HEAD`) |
| Pure-merge original | `checkpoint/step8-final` = `6d2eb86bb8f9ce109193e9840f362b752f32f8ba`, 264 commits |
| Pós-step8 | Nove commits forenses/documentais (`9a6a34b`…`10a3467`) e o commit funcional `6b6f1f7` |
| Hardening | Alterações locais posteriores ao HEAD; nenhum commit, stage, merge ou push nesta reconciliação |

### Baseline congelada no HEAD

Comando único, executado antes das remediações:

```text
py -3.14 -m pytest -q -m "not live_provider"
46 failed, 2723 passed, 2 skipped, 3 deselected, 110 warnings, 3 errors in 1220.88s (0:20:20)
```

Decomposição: **45F research + 1F Drex + 3E de fixtures research**. Não são 46 falhas de fingerprint. Os 49 nodeids e o sumário real estão em [baseline](2026-12-10-consolidation-hardening-baseline.md) e [sumário](2026-12-10-consolidation-hardening-baseline-summary.txt); o log integral local está em `.superpowers/sdd/2026-12-10-consolidation-hardening/baseline-pytest-full.out`.

### Reconstrução histórica versus resultado posterior

- A reconstrução associada a `6d2eb86` somou 2685 passes de chunks em estados diferentes, com **45F+3E research + 1F Drex**. Não é uma execução única nem substitui a baseline.
- Depois de G2, DST e Research Tasks 1–4, a execução ampliada mais recente disponível foi:

```text
py -3.14 -m pytest -q
45 failed, 2777 passed, 5 skipped, 110 warnings, 3 errors in 1387.94s (0:23:07)
Exit code: 1
```

O conjunto de 48 nodeids não verdes corresponde exatamente à baseline sem o caso Drex reparado: `new_failures_or_errors=[]`, `missing_expected_failures_or_errors=[]`, `drex_still_failing=False`. O log está em `.superpowers/sdd/2026-12-10-research-baseline-remediation/task-4-full-pytest.out`.

Essa rodada não usou o marker `not live_provider`; portanto, somente os nodeids não verdes são comparados à baseline, não os totais de passes/skips/deselects. Ela também antecede o follow-up que adicionou a rejeição de fontes ignoradas ausentes de HEAD. Os gates focados desse follow-up passaram depois, mas nenhuma nova suíte global foi executada; o resultado acima não é a fotografia final da working tree atual.

## Arquivos por subprojeto

A tabela identifica os arquivos atribuídos às remediações, sem reivindicar outras alterações locais preexistentes. O inventário final de staging continua pendente.

| Subprojeto | Produção/scripts | Testes | Evidência/documentação |
|---|---|---|---|
| G2/economia | `services/backtest/engine.py`, `metrics.py`, `models.py`, `reporting.py`; `services/backtest_matrix.py`; novo `scripts/audit_backtest_economics_history.py` | `tests/backtest/test_engine_close_trade.py`, `test_engine_equity_curve.py`, novo `test_backtest_economics_policy.py`; `tests/test_backtest_engine_error_path.py`, `tests/test_backtest_matrix.py` | [G2/inventário](2026-12-10-g2-economics-remediation.md); AEI-005 e ADR-017 |
| DST/intents/Drex | `services/ict/alert_worker.py` | Novos `tests/test_dst_shadow_worker_capture.py` e `tests/test_dst_intent_inputs.py`; `tests/test_ict_ai_cohorts.py` | [DST-shadow](2026-12-10-dst-shadow-remediation.md); AEI-006 e ADR-018 |
| Research | `services/research/contracts.py`, `fingerprints.py`; novos `hash_basis.py`, `baseline_manifest.py`; `scripts/benchmark_research.py`; novo `scripts/build_research_baseline.py` | `tests/research/runner_fixture.py`; novo `tests/research/test_hash_basis.py` | [Addendum de resíduos](2026-12-10-consolidation-residuals-review.md); nenhum manifesto final criado |
| Template/guias | `.env.example` | Checkers stdlib locais `verify_env.py`, `verify_docs.py`; 111 testes focados já existentes | `README.md`, `QUICK_START.md`, `docs/README.md`, `STATUS.md`, `DECISIONS.md`, `AUTOMATION_STATES.md`, `OFFICIAL_SOURCE_OF_TRUTH.md`, `IA.md`, `ICT_VALUE_PROFILE_DIAGNOSTIC.md` |
| Taxonomia/histórico | Nenhuma produção | Verificação de preservação e links | 11 documentos em `docs/history/`, 2 relatórios movidos para `docs/forensics/`, índices e banners; corpos originais preservados |
| Task 3 | Nenhuma produção | Novo checker scratch `verify_task_3.py` | Este arquivo, o addendum de resíduos e `.superpowers/sdd/2026-12-10-branch-consolidation/pr-body.md` |
| Task 4 | Nenhuma produção | Novo checker scratch `verify_all_docs.py` | Este arquivo e `docs/STATUS.md` |

Os descartes pure-merge permanecem apenas deleções: `39908d1` 0+/127−, `4d36635` 0+/1488−, `221fd3c` 0+/26− e `6d2eb86` 0+/8−. A cobertura de hardening foi escrita para o comportamento vigente, sem restaurar automaticamente os testes legados.

## Testes por subprojeto

Todos os resultados abaixo são execuções anteriores já documentadas; a Task 4 não repetiu a suíte inteira. Comandos e REDs detalhados permanecem nos relatórios SDD de cada task.

### G2/economia

```text
py -3.14 -m pytest tests/backtest/test_backtest_economics_policy.py -q
31 passed in 5.59s

py -3.14 -m pytest tests/backtest tests/test_backtest_matrix.py tests/test_economics_policy.py -q
85 passed in 8.58s
```

Houve REDs antes das correções de campos/economia, guard e direcionais, falha tipada, matriz e inventário. Exemplos finais de revisão: `R` com legacy explícito e conflito de `run_id` falharam antes das correções e passaram depois; o gate foi repetido com 85 passes. As Tasks 1–6 têm revisão independente limpa registrada no ledger G2.

O inventário usou:

```text
py -3.14 scripts/audit_backtest_economics_history.py --root . --output docs/forensics/2026-12-10-g2-economics-remediation.md
sources=[]; total_scanned=null; total_in_scope=null; limits={"no_sources": 1}
```

Não havia fontes históricas suportadas na worktree. Isso significa **indisponível**, não zero runs, e nenhuma fonte de produção foi aberta.

### DST-shadow, intents e Drex

```text
py -3.14 -m pytest tests/test_dst_intent_inputs.py -q
RED:   2 failed, 1 passed in 1.79s
GREEN: 3 passed in 1.52s

py -3.14 -m pytest tests/test_ict_ai_cohorts.py::test_reviewer_uses_actual_drex_version -q
RED controlado: 1 failed in 1.26s (KeyError: prompt_version)
GREEN:          1 passed in 1.83s

py -3.14 -m pytest tests/test_ict_ai_cohorts.py -q
26 passed in 8.70s

py -3.14 -m pytest tests/test_dst_shadow_capture.py tests/test_dst_shadow_worker_capture.py tests/test_dst_intent_inputs.py tests/test_dema_supertrend_board.py tests/test_dst_shadow_filters.py tests/test_ict_ai_cohorts.py -q
83 passed in 15.83s; confirmações em 48.48s e 56.15s
```

O RED Drex é explicitamente controlado: a linha de monkeypatch já estava presente na entrada da Task 4; somente ela foi temporariamente removida e restaurada para observar o estado sem credencial fictícia. O mock de `drex_adapter.review_idea` foi preservado. Não houve provider, rede, `.env.ai`, skip ou alteração do gate de produção.

O gate comprova offline checkpoint→ledger→captura→retry, abertura/fechamento no banco shadow separado, fechamento sem feed/toast, fail-open, disabled sem I/O, retry idempotente e `open_sig` sem `time` inactionable sem abortar o próximo símbolo. `DST_SHADOW_FILTERS_ENABLED=false` continua default.

### Research — suporte, não aprovação de escopo

Sequência RED→GREEN registrada:

1. classificador/campo ausentes → `ModuleNotFoundError`; GREEN inicial de **32 passed, 1 skipped** com contracts;
2. captura sem validação EOL → **2 failed, 5 passed**; após consumo e correção do bypass por truthiness, **44 passed** com fingerprints;
3. helper ausente → **1 failed, 10 passed**; helper GREEN com **11 passed**; o gate ponta a ponta ficou em **18 passed, 8 failed**, todas as oito por escopo ainda não aprovado;
4. gerador ausente → `ModuleNotFoundError`; follow-ups de CLI, sobrescrita e fonte ignorada tiveram REDs próprios.

Gates finais após o follow-up de proveniência:

```text
py -3.14 -m pytest tests/research/test_hash_basis.py -q
14 passed in 28.47s

py -3.14 -m pytest tests/research/test_fingerprints.py tests/research/test_contracts.py -q
63 passed, 1 skipped in 59.15s

py -3.14 -m pytest tests/research/test_hash_basis.py tests/research/test_fingerprints.py tests/research/test_contracts.py -q
77 passed, 1 skipped in 84.89s
```

Esses passes não eliminam as 45F+3E research da suíte ampliada. O manifesto real continua ausente e nenhuma dependência foi removida do escopo para obter GREEN.

### Documentação e template

Tasks 1–2 registraram:

- template: 18 contratos violados no RED → `PASS: fail-closed template, deprecated option absent, calendar=168, ICT candidates and all 12 documented keys match code defaults`;
- governança/guias: 12 grupos violados no RED → `PASS: 12 documentation contract groups; 13 moves, 8 roles, current guides and five banners verified`;
- comportamentos documentados: **111 passed in 15.68s**;
- preservação: 13/13 corpos originais mantidos, com somente banners e atualizações revisadas de caminhos;
- revisões das Tasks 1–2 limpas no ledger documental.

A Task 3 usa um checker stdlib adicional para exigir identidade, separação pure-merge/hardening, deltas, testes e limites nos três documentos. Seu RED/GREEN e os checks de whitespace ficam no relatório da task; esse checker não substitui o verificador global da Task 4.

Na execução inicial da Task 4, `verify_all_docs.py` resolveu **170 links locais em 159 arquivos Markdown** sem links quebrados e confirmou as 13 movimentações/banners e os checkers de template/guias. O RED restante foi de **14 contratos de fechamento** ausentes neste arquivo/STATUS (caminhos e estados de manifesto/aprovação, comandos pytest/Node/build e menores), não de links ou template. `git diff --check` terminou com exit code 0, emitindo somente avisos LF→CRLF.

Os **dois menores** documentais diferidos permanecem corrigidos: os **cinco banners** explicitados na Task 2 têm links Markdown para STATUS e DECISIONS, e `AUTOMATIONS_CURRENT_STRUCTURE.md` está classificado como histórico, fora dos guias atuais. O checker global também verifica os links de reconciliação nos 13 destinos movidos.

Após o fechamento de STATUS/evidência, a primeira execução verde da Task 4 terminou com exit code 0:

```text
py -3.14 .superpowers/sdd/2026-12-10-consolidation-hardening/verify_all_docs.py
CHECK: 159 Markdown files; 170 local links resolved
PASS: 159 Markdown files, 170 local links, 13 old paths, 13 banners, template and final evidence verified

git diff --check
exit code 0; somente avisos informativos LF→CRLF
```

Esse PASS cobre links/caminhos, banners, template, identidade do HEAD e estados explícitos de aprovação/gates. Não é execução de pytest, Node ou build e não altera os bloqueios de merge/produção.

## Manifesto e aprovações

### Deltas e base de hash

| Estado medido | Comparação | Novos | Substituídos | Idênticos | Total | Base |
|---|---|---:|---:|---:|---:|---|
| HEAD `6b6f1f7` | Predecessor 03/12, 587 entradas | 41 | 118 | 469 | 628 | Não congelada nesta reconstrução |
| HEAD `6b6f1f7` | Baseline 01/12, 522 entradas | 106 | 54 | 468 | 628 | Não congelada nesta reconstrução |
| Worktree pós-hardening, preliminar | Predecessor 03/12 | 46 | 118 | 469 | 633 | `mixed`; `mixed_within_file=[]` |
| Worktree pós-hardening, preliminar | Baseline 01/12 | 111 | 54 | 468 | 633 | `mixed`; `mixed_within_file=[]` |

Em linguagem explícita: a referência do HEAD é **118 substituídos + 41 novos + 469 idênticos = 628**; a leitura preliminar atual é **46 novos + 118 substituídos + 469 idênticos = 633**. Os cinco caminhos adicionais na clausura que explicam a diferença são `scripts/build_research_baseline.py`, `services/dst_shadow_capture.py`, `services/research/baseline_manifest.py`, `services/research/hash_basis.py` e `tests/research/test_hash_basis.py`; `dst_shadow_capture.py` entra pelo hook do worker, não por ter sido criado nesta etapa.

Esses números são medições de estados distintos, não cotas. A proposta final deve recalcular clausura, hashes, deltas e base EOL no commit limpo, sem ocultar dependências para preservar 41/628 ou 46/633.

### Estado dos gates de aprovação

- `docs/research/baselines/2026-12-10-integration-sources.json`: **ausente**. O gerador recusou corretamente a working tree suja e também foi testado contra sobrescrita e fontes ausentes de HEAD.
- `docs/forensics/2026-12-10-research-baseline-approval.md`: **ausente**.
- **Aprovação humana do manifesto: pendente.** O gate de aprovação do manifesto research permanece separado; nenhum `approval_reference`, identidade de aprovador, SHA de manifesto assinado ou evidência append-only foi inventado.
- Commit de código final: **não autorizado/não realizado**. O SHA final e `review_range=15bb796..<SHA real>` ainda não podem ser congelados.
- Revisões de G2 Tasks 1–6, DST Tasks 1–4, Research Tasks 1–4 e Documentação Tasks 1–2 estão registradas como limpas nos respectivos ledgers. Elas não são a aprovação humana separada do manifesto research nem aceite operacional.
- Aceite MT5/browser/providers/Value Profile: **não executado/não registrado**. Não houve ordens, sessão MT5, navegador, provider real, desktop/ntfy, restart/soak ou validação de quota/custos.

## Limites e gates pendentes

1. **Gate global obrigatório:** executar no estado final `py -3.14 -m pytest -q -m "not live_provider"` e obter 0 failed/0 errors sem reduzir cobertura. A execução ampliada disponível continua 45F+3E.
2. **Research:** gerar a proposta somente após commit limpo, revisar os deltas reais, exercitar dependências dinâmicas/`sys.modules` pela suíte research e aguardar aprovação humana; assinatura somente em commit separado autorizado.
3. **Front-end/gate global:** `node --test tests/*.test.mjs` e `npm run build` finais continuam pendentes, assim como a revisão independente de toda a integração. O histórico JS 105/105 e `vite build` OK pertence ao pure-merge, não ao hardening. O verificador global de links/caminhos e o fechamento documental pertencem à Task 4 e não substituem esses gates.
4. **G2:** o inventário real precisa ser repetido somente em uma cópia aprovada que contenha os artefatos; ausência local não prova universo zero. O snapshot é capturado após aquisição das barras e representa o início da simulação, não necessariamente a entrada de `run()`. Cobertura adicional de leitores legados ficou diferida.
5. **DST:** ampliar para um segundo símbolo após falha de captura ficou diferido. O gate atual usa fixtures/fakes/mocks e não prova comportamento live nem ganho de filtros; enforcement permanece desligado.
6. **Drex:** o teste hermético não valida API, credencial, latência, quota ou disponibilidade. A proposta de isentar `drex-*` do gate foi refutada pelo `review_idea` real, que exige `api_key_4` e chama `_systemone`/HTTP.
7. **Estado da árvore:** o HEAD citado não contém o hardening local. Antes de publicar o PR ou fechar STATUS, recalcular HEAD, contagem de commits, inventário, clausura e todos os testes; não atribuir resultados da working tree retroativamente ao commit.
8. **Revisão final:** nenhuma prontidão de merge é declarada enquanto houver falha/erro, aprovação ausente, gate não executado ou achado Critical/Important aberto.
