# Branch Consolidation Implementation Plan

> **Revisão 2026-12-10 (correção do usuário):** esta revisão substitui qualquer instrução
> abaixo que prescreva código novo, cola de compatibilidade, ports de asserções ou
> baselines novos. Regra única: merge lado-a-lado verbatim por hunk (vencedor
> novo-vs-legado da tabela na spec revisada), descarte integral do legado (com seus
> testes), zero linha autoral. Conflitos e quebras são reportados no ledger e na
> entrega, não corrigidos. Tasks 1–4 já executadas permanecem válidas; Tasks 5–11
> são reexecutadas sob esta regra a partir de `checkpoint/step1-prophet`.

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Consolidar todas as feature branches e o trabalho não-commitado dos worktrees numa única branch `integration/consolidate-features` pronta para PR, sem perda de dados e sem mover a `main`.

**Architecture:** Branch de integração a partir de `7c518b8` (tronco de 115 commits + 2 VP) em worktree isolado; merges sequenciais em ordem ancestral (prophet → research → ict-ai → dst → forensic → backtest) intercalados com rescues commitados por worktree; gates de teste focados por passo e suíte completa no fim. Branches de origem intactas até o PR mergear.

**Tech Stack:** Git (merge sequencial, worktrees, tags, bundle), Python/pytest, Node (`node --test`, `vite build`).

**Spec:** docs/superpowers/specs/2026-12-10-branch-consolidation-design.md

## Global Constraints

- `main` (a5522bf) NÃO se move; nenhum merge nas branches de origem.
- Proibido: `git reset --hard` / `git clean -fdx` / `git stash` cruzando worktrees — exceto `reset --hard` apenas na branch de integração para rollback a checkpoint.
- Usar hashes explícitos nos merges (nunca o nome `feature/drex-integration-and-fixes`, ambíguo local/remoto). Base: `7c518b8c21b853bfa3a2faa373256b434f77f925`.
- Backup completo (Task 1–2) ANTES do primeiro merge. Push só de `rescue/*`, `feature/forensic-remediation`, `feature/prophet-h4-validation` e, no fim, `integration/consolidate-features`.
- Não normalizar line-endings; revisar com `git diff --ignore-cr-at-eol` quando houver ruído CRLF.
- Não tocar refs `refs/t3/*`, nem `recovered-worktrees/codex-7b1e/`, nem apagar worktree/branch de origem neste plano (limpeza é follow-up pós-PR).
- Scan de segredos (`api_key|secret|password|token` em diffs de `.env*`) antes de pushar qualquer rescue.

## Review Focus

- `services/storage/sqlite_store.py` (merge ict-ai): schema novo não pode perder colunas/tabelas que o tronco usa; DB operacional existente deve abrir após o merge.
- `services/ict/alert_worker.py` (merge dst, base antiga): fixes de durabilidade/idempotência do tronco (pós-a8bc919) devem sobreviver — alerta duplicado ou perdido é regressão.
- Métricas de backtest (merge forensic→modular): PF exclui breakeven conforme contrato forense; Sharpe diário versionado; END profit = equity final − drawdown. Resolução que apaga asserção é rejeitada — deve-se portar a asserção.
- `api/main.py` (todos os merges): nenhum registro de rota duplicado/sombreado entre research, backtest e AI; conferir ordem de rotas (precedente: "matrix route order").
- Defaults de IA (`services/ai/settings.py`, `.env*.example` nos rescues): nenhum provider/modelo default muda silenciosamente; nenhum segredo real nos diffs.

---

### Task 1: Inventário congelado + backup de referências

**Files:**
- Create: (nenhum arquivo de produto) tags `backup/pre-consolidation-2026-12-10/<branch>` para cada branch local; bundle externo `../MT5-Dash-pre-consolidation-2026-12-10.bundle` (fora do repo)
- Test: n/a (verificação por contagens)

**Interfaces:**
- Consumes: tips atuais (forensic já em `c3861fc`).
- Produces: tags de rollback, bundle, inventário `--ignored` registrado na saída do executor.

- [ ] **Step 1: Recount da união e inventário**
Run: `git rev-list main..feature/prophet-h4-validation main..research/historical-offline-g1 main..feature/ict-ai-operational-remediation main..feature/dst-shadow-v1 main..feature/forensic-remediation main..feat/backtest-modular-generico main..7c518b8 | Sort-Object -Unique | Measure-Object` e `git status --ignored` em cada worktree (só para registro; arquivos ignorados NÃO se commitem sem leitura).
Expected: união ≈ 242; nenhuma divergência nova de topologia vs spec.

- [ ] **Step 2: Tags de backup em todos os tips + bundle**
Run: para cada branch local: `git tag backup/pre-consolidation-2026-12-10/<slug> <branch>`; depois `git bundle create ../MT5-Dash-pre-consolidation-2026-12-10.bundle --all`.
Expected: `git tag -l "backup/pre-consolidation-2026-12-10/*"` lista 8 tags; `git bundle verify` OK.

- [ ] **Step 3: Commit docs** (spec+este plano, já escritos no worktree de integração)
```bash
git add docs/superpowers/specs/2026-12-10-branch-consolidation-design.md docs/superpowers/plans/2026-12-10-branch-consolidation.md
git commit -m "docs: branch consolidation design and plan"
git tag checkpoint/step0-docs
```

### Task 2: Rescue do trabalho não-commitado (um rescue por worktree sujo)

**Files:**
- Modify: nenhum código — apenas `git add` do que já está sujo em cada worktree + commits em branches `rescue/*`
- Test: `git status` limpo em cada worktree ao fim; scan de segredos nos diffs `.env*`

**Interfaces:**
- Consumes: inventário da Task 1; verdict diff-of-difs da spec.
- Produces: `rescue/main-wip-2026-12-10`, `rescue/forensic-econ-2026-12-10` + `rescue/forensic-ai-2026-12-10`, `rescue/prophet-wip-2026-12-10`, `rescue/backtest-wip-2026-12-10`, `rescue/research-wip-2026-12-10` (se diff real), `rescue/mt5-session-2026-12-10`, `rescue/ob-proximal-2026-12-10` — todas pushadas.

- [ ] **Step 1: Worktree principal → `rescue/main-wip-2026-12-10`**
```bash
git checkout -b rescue/main-wip-2026-12-10
git diff -- .env.example .env.ai.example | Select-String -Pattern "api_key|secret|password|token\s*=\s*\S+"  # Expected: só placeholders/exemplos
git add -A && git commit -m "wip(rescue): AI command center + automation (pre-consolidation snapshot)"
git checkout feature/drex-integration-and-fixes   # volta a branch de origem intacta
```
Expected: WT principal limpo na branch original; rescue commitada em cima de 7c518b8.

- [ ] **Step 2: Worktree forensic → dois commits por grupo**
```bash
git checkout -b rescue/forensic-econ-2026-12-10   # economics G2 primeiro (vai para integração)
git add .gitignore services/economics_policy.py shared-contracts/mt5_economics.v1.json services/backtest/engine.py services/backtest/models.py services/backtest/profit.py services/backtest/reporting.py services/market_close_service.py services/mt5_service.py services/tp_calculator.py tests/backtest/conftest.py tests/backtest/test_currency_guard.py tests/backtest/test_backtest_economics_policy.py tests/test_economics_policy.py tests/test_tp_economics_policy.py tests/test_market_close_currency_guard.py docs/forensics/2026-12-06-remediation-verification.md docs/superpowers/plans/2026-12-09-forensic-g2-track-c.md docs/superpowers/specs/2026-12-09-forensic-g2-track-c-design.md
git commit -m "wip(rescue): forensic G2 economics policy + currency guards"
git branch rescue/forensic-ai-2026-12-10           # ai-branch a partir daqui p/ o resto (versão antiga, arquivada)
git checkout rescue/forensic-ai-2026-12-10 && git add -A && git commit -m "wip(rescue): forensic AI-command snapshot (superseded by main-wip; archive only)"
git checkout feature/forensic-remediation
```
Expected: ambos rescues sobre c3861fc; WT forensic limpo na branch original.

- [ ] **Step 3: Prophet, backtest, research (mesmo padrão: checkout -b rescue/… → add -A → commit → volta)**
- Prophet: `rescue/prophet-wip-2026-12-10` sobre ff146b8.
- Backtest: `rescue/backtest-wip-2026-12-10` sobre 01b74bf (data_validator + test_data_validator_calendar.py).
- Research: se `git diff --exit-code` em tests/conftest.py for vazio (phantom EOL), apenas `git restore tests/conftest.py` e registrar; senão commitar `rescue/research-wip-2026-12-10`.

- [ ] **Step 4: Detached (mt5-session, ob-proximal)**
```bash
# em cada um: git checkout -b rescue/<nome>-2026-12-10 && git add -A && git commit -m "wip(rescue): ..."
```
Expected: código que só existia solto (ob_entry_*, test_mt5_session_recovery) agora commitado sobre 7c518b8 / 15bb796.

- [ ] **Step 5: Push backups**
```bash
git push origin feature/forensic-remediation feature/prophet-h4-validation rescue/main-wip-2026-12-10 rescue/forensic-econ-2026-12-10 rescue/forensic-ai-2026-12-10 rescue/prophet-wip-2026-12-10 rescue/backtest-wip-2026-12-10 rescue/mt5-session-2026-12-10 rescue/ob-proximal-2026-12-10
```
Expected: todas criadas no remoto (forensic/prophet são branches novas no origin). Se push falhar por auth/rede: registrar, NÃO seguir para merges até existir bundle local verificado da Task 1 + rescues locais — decisão registrada ao usuário.

### Task 3: Baseline na base + prova de merges limpos

**Files:**
- Test: suíte completa em `7c518b8` (worktree de integração, antes de qualquer merge)

**Interfaces:**
- Consumes: branch `integration/consolidate-features` em 7c518b8.
- Produces: lista de falhas pré-existentes (baseline) para atribuir falhas pós-merge.

- [ ] **Step 1: Baseline pytest**
Run: `python -m pytest -q -m "not live_provider" 2>&1 | Tee-Object baseline.txt`
Expected: baseline registrado (falhas pré-existentes são aceitáveis e devem ser idênticas ao final; falha nova = regressão do merge).

- [ ] **Step 2: Baseline JS**
Run: `node --test tests/ai_command.test.mjs tests/analysis_curve.test.mjs tests/analysis_periods.test.mjs tests/analysis_ui.test.mjs` (arquivos .mjs presentes na base)
Expected: resultado registrado; se algum arquivo não existir na base, ajustar a lista aos que existirem.

### Task 4: Merge prophet (+ rescue)

**Files:**
- Test: `tests/research/prophet_h4/`

- [ ] **Step 1: Merge**
```bash
git merge --no-ff feature/prophet-h4-validation -m "merge: prophet-h4-validation into integration"
git merge --no-ff rescue/prophet-wip-2026-12-10 -m "merge: prophet wip rescue"
```
Expected: limpos, sem conflito (merge-tree exit=0).
- [ ] **Step 2: Gate** — `python -m pytest tests/research/prophet_h4 -q` PASS (ou ≡ baseline); `git tag checkpoint/step1-prophet`.

### Task 5: Merge research (traz +31 origin/drex +21)

**Files:**
- Modify (conflito esperado): `tests/test_ict_performance_api.py`
- Test: suítes de research offline + `tests/test_ict_performance_api.py`

- [ ] **Step 1: Merge pelo hash**
```bash
git merge --no-ff 347520c888f328f778a77f53eaa211dc02e15af9 -m "merge: research/historical-offline-g1 (incl. origin drex +31) into integration"
```
- [ ] **Step 2: Resolver conflito mantendo cobertura dos dois lados** — ler os dois lados do arquivo; a resolução é união de casos (nunca `-X ours/theirs` cego). Se `rescue/research-wip` existir, mergear em seguida.
- [ ] **Step 3: Gate** — testes focados PASS (ou ≡ baseline); conferir `api/main.py` sem rota duplicada (grep dos paths research). `git tag checkpoint/step2-research`.

### Task 6: Merge ict-ai-operational-remediation (+1)

**Files:**
- Modify (conflito esperado): `services/storage/sqlite_store.py`, `tests/test_sqlite_store.py`, `tests/test_ict_performance_api.py`
- Test: `tests/test_sqlite_store.py tests/test_ict_ai_api.py tests/test_ict_ai_reviewer.py`

- [ ] **Step 1: Merge** `git merge --no-ff 699e104acaae999c4bd370c0694f164810e94802`
- [ ] **Step 2: Resolver sqlite_store por leitura dos dois lados** — mapear schema/colunas de cada lado; resultado deve conter a união compatível; se houver migração, preservar caminho de upgrade para o DB atual. Proibido aceitar lado sem diff.
- [ ] **Step 3: Gate** focado PASS; `git tag checkpoint/step3-ictai`.

### Task 7: Merge dst-shadow-v1

**Files:**
- Modify (conflito esperado): `services/ict/alert_worker.py`, `services/tp_calculator.py`, possivelmente `src/pages/Strategies.jsx`
- Test: `tests/test_ict_alert_worker.py` + testes de tp/dst

- [ ] **Step 1: Merge** `git merge --no-ff 27f6e34ba2ed1b6f409ed9bd5976a9ea54992107`
- [ ] **Step 2: Resolver preservando o tronco** — nos trechos de durabilidade/idempotência pós-a8bc919, vence o tronco; nos trechos shadow/dst, vence o dst-shadow. Justificar cada bloco no commit de resolução.
- [ ] **Step 3: Gate** focado PASS; `git tag checkpoint/step4-dst`.

### Task 8: Merge forensic-remediation + rescue economics

**Files:**
- Modify (conflitos prováveis): `tests/test_ict_performance_api.py`, `alert_worker.py`/`sqlite_store.py` (eco dos merges 6–7), arquivos backtest tocados pelo rescue econ
- Test: `tests/test_ict_alert_worker.py`, `tests/backtest/`, suítes forenses (mt5 economics, currency guards)

- [ ] **Step 1: Merge** `git merge --no-ff feature/forensic-remediation -m "merge: forensic-remediation (incl. G2) into integration"`
- [ ] **Step 2: Merge rescue economics** `git merge --no-ff rescue/forensic-econ-2026-12-10`
- [ ] **Step 3: Gate** — backtest + forensics + alert focados PASS ou ≡ baseline. **Não** mergear `rescue/forensic-ai` (arquivo morto; versão antiga do AI work).
- [ ] **Step 4:** `git tag checkpoint/step5-forensic`.

### Task 9: Merge backtest-modular-generico + rescue (+ o merge mais delicado)

**Files:**
- Modify (conflito certo, 6 arquivos): `services/backtest/{engine,metrics,models,reporting}.py`, `services/dema_supertrend_indicators.py`, `tests/backtest/test_metrics_contract.py`
- Test: `tests/backtest/` inteiro (inclui contract, calendar validator do rescue)

- [ ] **Step 1: Merge** `git merge --no-ff 01b74bf2cf4fcbfa2ae098c283f03683a4c4b140 -m "merge: feat/backtest-modular-generico into integration"`
- [ ] **Step 2: Merge** `git merge --no-ff rescue/backtest-wip-2026-12-10`
- [ ] **Step 3: Resolução semântica guiada pelos dois lados de testes** — para cada arquivo conflitado: (a) identificar a intenção do lado forensic (PF breakeven versionado, Sharpe diário, END=equity−DD, close-marked equity, volume bounds); (b) identificar a intenção do lado modular (engine modular, Sharpe v1 per-bar MTM, causality gate); (c) resultado = implementação modular onde ela supersede, **portando** as asserções forenses ausentes. Registrar a tabela de decisão (arquivo × intenção × resolução) no corpo do merge commit.
- [ ] **Step 4: Gate** — `tests/backtest/` PASS com as asserções portadas presentes (conferir contagem de testes ≥ maior lado). `git tag checkpoint/step6-backtest`.

### Task 10: Merges dos rescues restantes

**Files:**
- Test: conforme cada rescue (ai_command/cohorts/scheduler/retirement; mt5 session; ob entry)

- [ ] **Step 1:** `git merge --no-ff rescue/main-wip-2026-12-10` — conflitos esperados nos arquivos de IA (`api/main.py`, `settings`, `ai_reviewer`, `alert_worker`, `AiCommand.jsx`, testes) contra ict-ai já mergeado; resolução = versão do rescue principal (canônica pelo diff-of-difs) preservando o que o ict-ai tem de único (remoção StepFun/Kimi).
- [ ] **Step 2:** `git merge --no-ff rescue/mt5-session-2026-12-10` e `git merge --no-ff rescue/ob-proximal-2026-12-10` (aditivos; conflitos só se tocados).
- [ ] **Step 3: Gate por merge** — suítes próprias PASS/≡baseline. `git tag checkpoint/step7-rescues`.

### Task 11: Verificação completa e entrega

**Files:**
- Push: `integration/consolidate-features`; PR via `gh` se disponível/autenticado

- [ ] **Step 1: Suíte completa**
Run: `python -m pytest -q -m "not live_provider"`
Expected: falhas ⊆ baseline da Task 3. Falha nova = parar, corrigir na branch de integração, re-rodar.
- [ ] **Step 2: JS** — `node --test tests/*.test.mjs`; **build** — `npm ci` (se node_modules ausente) + `npm run build`. Expected: PASS/build OK.
- [ ] **Step 3: Auditoria final** — `git log --oneline main..HEAD` (contagem ≈ união da Task 1 + merges + docs), `git diff --stat main...HEAD` revisado nos 5 arquivos quentes, nenhum segredo no diff (`git log -p` filtrado em `.env*`).
- [ ] **Step 4: Push + PR**
```bash
git push -u origin integration/consolidate-features
gh pr create --base main --head integration/consolidate-features --title "Consolidação: features + rescues (branch única)" --body-file <resumo>
```
Expected: branch no remoto; PR aberto **ou** comando do PR entregue ao usuário se `gh` indisponível. `main` intocada (conferir `git rev-parse main origin/main` = a5522bf).

### Task 12 (follow-up pós-PR, NÃO executar agora): Limpeza

Só após o PR mergear e o usuário confirmar: remover worktrees via `git worktree remove`, apagar branches mergeadas (local+remoto), remover clone aninhado `recovered-worktrees/codex-7b1e` (identidade já provada), descartar WT detached `ict-value-profile-diagnostic` após `git diff f730d01 b24a128` vazio, expirar tags `backup/*` e `checkpoint/*` após período de guarda. Refs `refs/t3/*` permanecem intocadas.
