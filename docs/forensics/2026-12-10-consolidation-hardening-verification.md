# Verificação aditiva — consolidation hardening

**Data da reconciliação:** 2026-12-12
**Branch documental desta assinatura:** `fix/research-baseline-signature`
**HEAD de código:** `c4f1161dd09037459dc0b23e0efc8fb56bc73d06`
**Estado:** a aprovação histórica do manifesto 633 está **BLOQUEADA/invalidada para entrega**. O gate global real registrou 42F+3E por uma dependência omitida; merge/produção permanecem proibidos até novo código limpo, nova proposta e nova aprovação humana.

Este documento agrega execuções registradas e verificações documentais, sem transformar gates de subsistema em suíte global verde nem registrar aceite operacional. A integração é `integration/consolidate-features` @ `c4f1161dd09037459dc0b23e0efc8fb56bc73d06`; a pasta oficial `C:\Users\aland\Metatrader Dash\MT5-Dash` está em `fix/api-zombie-consolidated` @ `9d6bcd7702cd77d94446b670942abf573fdc133b`, com alterações locais preexistentes preservadas. A feature permanece **trabalho em andamento**, sem push/merge.

**Reconciliação documental posterior:** a governança de branches na árvore oficial agora é `ADR-019`; `ADR-017`=G2/economia monetária e `ADR-018`=DST permanecem preservados nesta integração, portanto não há mais colisão de IDs. A adoção/reconciliação da `ADR-019` na integração pertence à limpeza/merge posterior. Esta assinatura não alterou `docs/DECISIONS.md` nem `AGENTS.md`.

## Novo achado do gate global — bloqueio da assinatura 633

Resultado global informado pelo controlador, não repetido pelo implementer após a remediação:

```text
py -3.14 -m pytest -q -m "not live_provider"
42 failed, 2781 passed, 2 skipped, 3 deselected, 110 warnings, 3 errors in 1024.68s
```

Há exatamente **45 ocorrências** de `unfingerprinted_dependency: scripts/audit_backtest_economics_history.py`, correspondendo às 42F+3E; nenhuma outra causa foi evidenciada nessas ocorrências. `tests/backtest/test_backtest_economics_policy.py:13` importa esse script. Fora do recorte research, o módulo permanece em `sys.modules` e `capture_code` corretamente fecha em erro porque o manifesto 633 não o contém. Research isolado, portanto, não cobriu esse import global.

A correção mínima em working tree acrescenta o script às fontes explícitas do gerador, sem tocar `capture_code`, enfraquecer `sys.modules`, excluir testes ou regenerar/alterar o manifesto aprovado. O teste permanente derivou a dependência da clausura real do consumidor G2: RED `1 failed in 11.82s`; GREEN `1 passed in 9.65s`. O gate focado final `tests/research/test_hash_basis.py tests/research/test_fingerprints.py tests/research/test_contracts.py` registrou **78 passed, 1 skipped in 44.91s**. Duas falhas intermediárias de fixture (`2 failed, 76 passed, 1 skipped in 75.79s`) foram causadas pela nova fonte explícita ausente do repositório sintético e corrigidas atualizando a fixture/expectativa de 11 para 12 fontes; não foram omitidas.

A assinatura anterior não é aceite final nem fecha o gate global. Não houve nova execução global nem regeneração do manifesto. Após revisão/autorização e um novo commit de código limpo, será obrigatório gerar nova proposta com contagens/hashes recalculados e obter nova aprovação humana.

## Identidade e baseline

| Campo | Valor |
|---|---|
| HEAD de código aprovado | `c4f1161dd09037459dc0b23e0efc8fb56bc73d06` (`c4f1161`) |
| Descrição do HEAD de código | `fix: harden consolidation economics, shadow, research and docs` |
| HEAD documental | Branch `fix/research-baseline-signature`; o commit de assinatura será criado pelo controlador somente após revisão, portanto não se exige que um commit contenha seu próprio SHA |
| `main` preservada | `a5522bf2d822446794557000a304f5dfb9d57d1e` |
| Distância do código | 275 commits (`git rev-list --count main..c4f1161dd09037459dc0b23e0efc8fb56bc73d06`) |
| Pure-merge original | `checkpoint/step8-final` = `6d2eb86bb8f9ce109193e9840f362b752f32f8ba`, 264 commits |
| Pós-step8 | Nove commits forenses/documentais (`9a6a34b`…`10a3467`), o commit funcional `6b6f1f7` e o commit de código `c4f1161` |
| Assinatura | Somente working tree nesta etapa; nenhum commit, stage, merge ou push pelo implementer |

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
| Research | `services/research/contracts.py`, `fingerprints.py`; novos `hash_basis.py`, `baseline_manifest.py`; `scripts/benchmark_research.py`; novo `scripts/build_research_baseline.py` | `tests/research/runner_fixture.py`; novo `tests/research/test_hash_basis.py` | [Addendum de resíduos](2026-12-10-consolidation-residuals-review.md); manifesto `docs/research/baselines/2026-12-10-integration-sources.json` presente/aprovado e [aprovação humana registrada](2026-12-10-research-baseline-approval.md) |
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

Esses gates históricos não eliminavam as 45F+3E research da suíte ampliada. Depois do commit de código `c4f1161`, a proposta real foi gerada, revisada e exercitada sem remover dependências: **904 passed, 2 skipped in 3592.81s (0:59:52)** no escopo `tests/research tests/test_research_dashboard.py tests/test_research_api.py` com `-m "not live_provider"`. Os skips foram `test_real_prophet_smoke` (`prophet` ausente) e `test_symlink_escape_is_resolved` (privilégio de symlink ausente). O fechamento dinâmico direcionado passou; a repetição pós-assinatura tem resultado próprio registrado neste documento e no relatório da Task 5. Nenhum desses resultados é a suíte global.

#### Repetição research no estado aprovado

Comando iniciado sem timeout artificial no shell `sh_26a4a5f08001294c7VufAKtkkZ`:

```text
py -3.14 -m pytest -q -ra -m "not live_provider" tests/research tests/test_research_dashboard.py tests/test_research_api.py
```

**Resultado pós-assinatura:** `1 failed, 903 passed, 2 skipped in 2693.47s (0:44:53)`. O nodeid `tests/research/test_artifacts.py::test_two_processes_publish_one_verified_result` falhou porque um dos dois processos recebeu `ResearchError: unsafe_path` em `research_path/_path_components` ao adquirir `.catalog.lock`; o outro publicou. A repetição isolada diagnóstica passou em 43,07 s, mas não apaga a falha nem prova correção da concorrência. Os dois skips continuaram Prophet ausente e privilégio de symlink.

### Node e build no código final

- `node --test tests/*.test.mjs` → **101/101 testes aprovados**.
- `npm run build` → **459 módulos transformados**, concluído com sucesso.

Esses resultados pertencem ao código `c4f1161dd09037459dc0b23e0efc8fb56bc73d06`; não substituem o pytest global final nem representam aceite de browser/UI real.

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
| Código aprovado `c4f1161` | Predecessor 03/12 | 46 | 118 | 469 | 633 | `mixed`; 625 CRLF/4 LF/4 neutros |

Em linguagem explícita: a referência do HEAD é **118 substituídos + 41 novos + 469 idênticos = 628**; a leitura preliminar atual é **46 novos + 118 substituídos + 469 idênticos = 633**. Os cinco caminhos adicionais na clausura que explicam a diferença são `scripts/build_research_baseline.py`, `services/dst_shadow_capture.py`, `services/research/baseline_manifest.py`, `services/research/hash_basis.py` e `tests/research/test_hash_basis.py`; `dst_shadow_capture.py` entra pelo hook do worker, não por ter sido criado nesta etapa.

Esses números são medições de estados distintos, não cotas. A proposta final recalculou clausura, hashes, deltas e base EOL no commit limpo `c4f1161`, sem preservar artificialmente 41/628 ou 46/633. A proposta revisada tem SHA-256 `68e88a97fc00580e115631e08d08edddc976a730e0aeab1fb59b3960276ff0e7`; após somente os dois metadados de aprovação, o manifesto tem SHA-256 `5e046bb367f802887c7a30d8103293aeafa51d0f3d9829eba073b6268767cabf`.

### Estado dos gates de aprovação

- `docs/research/baselines/2026-12-10-integration-sources.json`: **presente**, com os campos históricos `commit=c4f1161dd09037459dc0b23e0efc8fb56bc73d06`, `review_range=15bb796..c4f1161dd09037459dc0b23e0efc8fb56bc73d06`, `status=approved` e `approved_patch_hashes=[]` inalterados, mas **BLOQUEADO/invalidado para entrega** pelo novo achado global.
- `docs/forensics/2026-12-10-research-baseline-approval.md`: **presente**; a aprovação humana explícita está **registrada** nesse caminho e gravada em `approval_reference`.
- A assinatura modificou somente `status` e `approval_reference`; os 633 hashes e demais campos foram verificados como semanticamente idênticos à proposta aprovada.
- Commit de código final: `c4f1161dd09037459dc0b23e0efc8fb56bc73d06`, previamente autorizado e criado. O commit separado de assinatura foi autorizado para o controlador, mas não foi criado pelo implementer nesta etapa.
- Revisões de G2 Tasks 1–6, DST Tasks 1–4, Research Tasks 1–4 e Documentação Tasks 1–2 não foram confundidas com a aprovação humana separada do manifesto nem com aceite operacional.
- Aceite MT5/browser/providers/Value Profile: **não executado/não registrado**. Não houve ordens, sessão MT5, navegador, provider real, desktop/ntfy, restart/soak ou validação de quota/custos.

## Limites e gates pendentes

1. **Gate global obrigatório:** o resultado real é 42F+3E, com 45 ocorrências do mesmo script ausente; não está verde e não foi repetido após a remediação. Uma nova execução somente após revisão/autorização, código limpo e nova proposta/aprovação, sem reduzir cobertura.
2. **Research:** a suíte da proposta registrou 904 passed/2 skipped e a pós-assinatura 1 failed/903 passed/2 skipped. O recorte não cobre todos os imports da suíte global; os skips e a falha de concorrência não são passes. A assinatura 633 está bloqueada e precisa ser substituída, sem apagar seu histórico.
3. **Front-end/gate global:** `node --test tests/*.test.mjs` registrou 101/101 e `npm run build` transformou 459 módulos no código `c4f1161`. A revisão independente de toda a integração e o pytest global continuam pendentes; Node/build não validam browser real nem produção.
4. **G2:** o inventário real precisa ser repetido somente em uma cópia aprovada que contenha os artefatos; ausência local não prova universo zero. O snapshot é capturado após aquisição das barras e representa o início da simulação, não necessariamente a entrada de `run()`. Cobertura adicional de leitores legados ficou diferida.
5. **DST:** ampliar para um segundo símbolo após falha de captura ficou diferido. O gate atual usa fixtures/fakes/mocks e não prova comportamento live nem ganho de filtros; enforcement permanece desligado.
6. **Drex:** o teste hermético não valida API, credencial, latência, quota ou disponibilidade. A proposta de isentar `drex-*` do gate foi refutada pelo `review_idea` real, que exige `api_key_4` e chama `_systemone`/HTTP.
7. **Estado das árvores:** a assinatura está na feature `fix/research-baseline-signature`, ainda não mergeada; a integração está em `c4f1161`. A pasta oficial está em `fix/api-zombie-consolidated` @ `9d6bcd7702cd77d94446b670942abf573fdc133b` com alterações locais preexistentes. A governança oficial é `ADR-019`; `ADR-017`=G2 e `ADR-018`=DST ficam preservados e não há mais colisão de IDs. A adoção/reconciliação da `ADR-019` na integração pertence à limpeza/merge posterior; esta assinatura não alterou ADRs/AGENTS.
8. **Revisão final:** nenhuma prontidão de merge é declarada enquanto houver falha/erro, aprovação ausente, gate não executado ou achado Critical/Important aberto.

## Adendo de 2026-12-13 — propostas posteriores e revisão independente

As afirmações de “presente”, “working tree” e “não regenerado” acima pertencem às medições de 2026-12-10/12 e não descrevem o artefato posterior no mesmo caminho. O manifesto assinado de 633 fontes com SHA-256 `5e046bb367f802887c7a30d8103293aeafa51d0f3d9829eba073b6268767cabf` não foi encontrado nas 10 cópias JSON das localizações de preservação conhecidas; a busca é limitada, não autoriza recriar os bytes e não permite continuar afirmando que o artefato assinado está preservado em disco. O registro humano e seus motivos de invalidação permanecem preservados neste documento e em `2026-12-10-research-baseline-approval.md`.

A clausura foi ampliada para 699 fontes. Sobre `789779d22b5152d208a5648e261db3b78ab8e98d`, a proposta não assinada SHA-256 `fbf13db289dcc7a6853244c0f6aa78b0b62f2b0e728290d20680276d557a2ff2` registrou research `913 passed, 2 skipped in 4020.24s`, global `2835 passed, 2 skipped, 3 deselected, 110 warnings in 4517.14s`, Node `101/101` e build de 459 módulos. A revisão independente posterior encontrou uma condição Windows que podia anular a fronteira de escrita do repositório e uma criação check-then-write não atômica, além de lacunas documentais e de validação do output. A remediação desses achados torna essa proposta e esses gates históricos: nenhum resultado é transferido para outra HEAD.

A ordem obrigatória, reconciliada com o plano v2.1, é **proposta limpa → research/global/Node/build completos com 0 failed/0 errors → apresentação do SHA e das evidências → aprovação humana explícita do SHA exato → commit separado de assinatura (`status` + `approval_reference`) → merge separadamente autorizado**. A sequência antiga que condicionava o gate a uma nova aprovação fica substituída operacionalmente por este adendo, sem apagar as medições ou conclusões históricas.
