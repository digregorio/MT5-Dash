# Desbloqueio Operacional da Consolidação Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Colocar a pasta oficial `C:\Users\aland\Metatrader Dash\MT5-Dash` limpa em checkout na branch `integration/consolidate-features`, com o trabalho pendente de `fix/api-zombie-consolidated`, a governança ADR-019 e os documentos/evidências da árvore suja preservados via branches próprias mergeadas, e os CSVs locais de `1M Data/` ignorados pelo Git.

**Architecture:** Execução integralmente na pasta oficial, sem criar worktree externa: primeiro o backup verificado e a árvore suja são preservados fora do repositório; depois a pasta é normalizada e trocada para a integração. A partir daí cada alteração nasce em branch própria derivada de `integration/consolidate-features` e é mergeada com `--no-ff` (ADR-019), em sequência: `.gitignore` de `1M Data/` → governança/ADR-019 → documentos/evidências → merge de `fix/api-zombie-consolidated` → manifesto research consolidado (gate de aprovação humana) → STATUS final, remoção da worktree auxiliar existente e gates finais.

**Tech Stack:** Git (branches/checkout/merge), Python 3.14 + pytest, Node `--test`, Vite build, PowerShell/Windows. Sem dependência nova; nenhum MT5, provider, automação ou ordem é iniciado.

**Spec / referências:** `docs/superpowers/plans/2026-12-12-consolidation-cleanup.md` (plano-mãe, v2.1; preservado como histórico), `docs/superpowers/specs/2026-12-13-consolidation-cleanup-design.md`, `docs/superpowers/plans/2026-12-10-documentation-governance.md`, `AGENTS.md` (regra ADR-019), `docs/DECISIONS.md` (ADR-019 na árvore suja oficial), inventário corrigido em `.superpowers/sdd/2026-12-12-consolidation-cleanup/inventory/inventory-2026-12-13-corrected-addendum.md`.

**Status:** `planned` (revisão 1.1 de 2026-12-14, após revisão independente). Este plano cobre apenas o trabalho operacional pendente; não implementa a aba Backtesting.

## Estado verificado em 2026-12-14

- Pasta oficial: `fix/api-zombie-consolidated` @ `9d6bcd7`, árvore suja com **75 entradas** (`24 M`, `13 D`, `38 ??`).
- Integração: `integration/consolidate-features` @ `0842f0a` (inclui `c4f1161`, merge research `b3fda76` e assinatura `71140b6`; manifesto research 699 fontes rastreado em `docs/research/baselines/2026-12-10-integration-sources.json`). A branch de integração **não está checkout em lugar nenhum**.
- `fix/api-zombie-consolidated` **não é ancestral** da integração (`git merge-base --is-ancestor fix/api-zombie-consolidated integration/consolidate-features` → exit `1`; 20 commits próprios ainda fora).
- `git merge-tree --write-tree --name-only --no-messages integration/consolidate-features fix/api-zombie-consolidated` → exit `1`, **9 conflitos**: `README.md`, `api/main.py`, `run_dashboard.bat`, `services/mt5_service.py`, `services/notification_service.py`, `services/storage/sqlite_store.py`, `stop_dashboard.bat`, `tests/test_ict_vp_storage.py`, `tests/test_sqlite_store.py`.
- Outros **8 arquivos mudaram dos dois lados** desde o merge-base `7c518b8` e exigem revisão semântica após o auto-merge: `.env.example`, `config.py`, `services/automation_watch.py`, `services/ict/alert_worker.py`, `src/lib.jsx`, `src/main.jsx`, `tests/test_dema_supertrend_board.py`, `tests/test_server_side_tp.py`.
- Governança: integração tem ADR-001–018 em `docs/DECISIONS.md` (ADR-017 = economia/backtest monetário; ADR-018 = DST-shadow) e não tem a seção de branches no `AGENTS.md`; a única cópia da ADR-019 e da regra ADR-019 está na árvore suja oficial (`.cursorrules`, `AGENTS.md`, `docs/DECISIONS.md`).
- Migrations: integração tem `SCHEMA_VERSION = 17` (chaves 1–17; migration 17 = `backtest_*`); zumbi tem `SCHEMA_VERSION = 18` (chaves 1–16 + 18, convergência idempotente `backtest_*` + `alert_keys_seen`). O merge precisa manter 1–18 e `SCHEMA_VERSION = 18`.
- `1M Data/` tem 6 CSVs M1, **742.027.339 bytes** no total (104–168 MB por arquivo), atualmente `??` não rastreados. **Decisão do operador (2026-12-14): incluir `/1M Data/` no `.gitignore`**; os arquivos permanecem locais e nunca entram no índice.
- Backup não destrutivo já iniciado em `C:\Users\aland\AppData\Local\Temp\mt5-dash-pre-consolidation-20261214-202718\`: `repo.bundle` (42.437.730 bytes, `git bundle verify` OK, 105 refs), 56 arquivos sujos copiados em `dirty/` (56/56 com SHA-256 idênticos), 13 deletados registrados em `dirty_manifest.json`, e cópia dos 2 JSONs ignorados de evidência em `dirty_ignored/` com `dirty_ignored_manifest.json`. Este próprio plano foi copiado para `dirty\docs\superpowers\plans\2026-12-14-consolidation-operational-unblock.md`; como foi criado depois do manifesto, permanece `??` fora do `dirty_manifest.json` até entrar na Task 4.
- Worktree auxiliar existente `C:\Users\aland\.local\share\opencode\worktree\459cfb\integration-consolidate` está limpa em `fix/research-baseline-signature` @ `71140b6` (já mergeada na integração por `b3fda76`); não será usada neste plano e será removida na Task 7.

## Global Constraints

- **ADR-019:** `main` não recebe commits; toda alteração nasce em branch própria derivada de `integration/consolidate-features` e só vale após merge `--no-ff`; a pasta oficial termina limpa em `integration/consolidate-features`. Nenhum commit direto na integração.
- **Local único de execução:** `C:\Users\aland\Metatrader Dash\MT5-Dash`. Não criar worktree nova nem executar trabalho em worktrees externas. A worktree auxiliar existente só será removida (Task 7). Trocas temporárias de branch na pasta oficial são permitidas apenas dentro das Tasks 2–7, sempre com árvore limpa antes de cada troca e retorno final à integração.
- **Preservação:** nada da árvore suja pode ser descartado antes de o backup estar verificado (bundle + `dirty/` + `dirty_ignored/`); não usar `git clean`, `git stash` ou `git reset --hard` em bloco. Nenhum `git add -A`. Commits por caminho nomeado.
- **`1M Data/`:** obrigatoriamente ignorada via `/1M Data/` no `.gitignore` da integração; nunca `git add` nos CSVs; verificar com `git check-ignore` e `git ls-files "1M Data"` vazio.
- **Autorização explícita:** commits, merges, checkout, remoção de worktree/branches e push exigem autorização do operador no momento da ação (regra do plano-mãe); este documento apenas planeja. Nunca fazer push sem autorização.
- **Gates:** `py -3.14 -m pytest -q -m "not live_provider"` (0 failed/0 errors), `node --test tests/*.test.mjs`, `npm run build`; contagens sempre observadas no HEAD atual, nunca reutilizadas de outro commit. `py -3.14` é o launcher correto; sem `&&` no PowerShell 5.1.
- **Manifesto research:** a Task 6 depende de aprovação humana explícita do SHA-256 exato da proposta; assinatura altera somente `status` e `approval_reference` do JSON e vai em commit separado com `git add -f` (JSON é ignorado por `*.json`). Nunca sobrescrever/apagar manifestos ou aprovações anteriores.
- **AEI:** esta limpeza não analisa estratégia/indicador; não criar AEI novo. Preservar as entradas AEI existentes da árvore suja (`docs/ANALISES_ESTRATEGIAS_INDICADORES.md`) sem sobrescrever as da integração.
- **Sem runtime:** não iniciar MT5, provider, automação, alerta ou ordem; não escrever em banco operacional.

## Review Focus

1. **Perda de alteração local não commitada na troca de checkout:** 75 entradas sujas incluem governança, evidências grandes e planos; todas precisam estar no backup verificado e classificadas no mapa de disposição antes de `git switch`. → Task 1 trava se contagem/hash divergir; Tasks 3–4 restauram a partir do backup.
2. **`1M Data/` entrando no índice ou bloqueando checkout:** 742 MB em 6 CSVs; precisa ser ignorada antes de qualquer `git add` e nunca aparecer em `git status`. → Task 2 verifica `check-ignore` e `git ls-files`; Task 7 verifica status limpo.
3. **Colisão de migrations 17/18 e perda de fixes zumbi no merge:** banco pode estar em 17 ou 18; manter chaves 1–18 e `SCHEMA_VERSION = 18`; migrations idempotentes testadas em fresh/v17/v18. → Task 5.
4. **Conflito de decisão ADR-012/ADR-019:** integração tem ADR-012 `pending` com divergência de margem TP (`execution_margin_rate = 0.0`); árvore oficial traz ADR-012 `accepted` com buffer 0,63636% (resíduo pré-`e26fdf1`; a revisão forense MÉDIA-1 já mostrou que o buffer superestima o alvo após a correção da causa raiz). → Task 3 preserva a estrutura da ADR-012 da integração, nunca a sobrescreve com a cópia suja, e o gate do operador é adotar `execution_margin_rate = 0.0` como vigente (recomendado) ou abrir branch posterior `fix/tp-buffer-decision`; nada muda em `services/tp_calculator.py` sem essa decisão.
5. **Checkout oficial com manifesto research inválido ou aprovação herdada:** Task 6 exige proposta nova sobre HEAD consolidado limpa, gates completos e aprovação do SHA exato; aprovação de 699 fontes não é herdada. O pacote de decisão deve trazer SHA-256, commit, delta_counts vs predecessor 2026-12-03, novos `tests/`/`tools/` atestados, `hash_basis` e contagens dos 4 gates (global pode levar ~3h04min; não usar timeout curto). Assinatura no Windows deve usar `newline="\n"` por causa de `.gitattributes` `docs/research/baselines/*.json -text`. Sem aprovação, parar na Task 6 e não declarar consolidação concluída.

---

### Task 1: Preflight, conferência do backup e normalização da árvore oficial

**Files:**
- Verify: `C:\Users\aland\AppData\Local\Temp\mt5-dash-pre-consolidation-20261214-202718\repo.bundle`
- Verify: `...\dirty_manifest.json`, `...\dirty\...`, `...\dirty_ignored_manifest.json`, `...\dirty_ignored\...`
- Não alterar git ainda nesta task antes dos checks; ao final, trocar a pasta oficial para `integration/consolidate-features`.

**Interfaces:**
- Consumes: backup de 2026-12-14; HEAD integração `0842f0a`; HEAD zumbi `9d6bcd7`.
- Produces: pasta oficial limpa na integração, com `1M Data/` ainda não ignorada (só aparece como `?? 1M Data/`), árvore suja preservada apenas no backup; evidência do estado.

- [x] **Step 1: Re-verificar backup e refs**

Run:
```powershell
Set-Location 'C:\Users\aland\Metatrader Dash\MT5-Dash'
$Bak = 'C:\Users\aland\AppData\Local\Temp\mt5-dash-pre-consolidation-20261214-202718'
git bundle verify "$Bak\repo.bundle"
$m = Get-Content "$Bak\dirty_manifest.json" -Raw | ConvertFrom-Json
"copied=$($m.copied.Count) deleted=$($m.deleted.Count) skipped=$($m.skipped.Count)"
Get-Content "$Bak\dirty_ignored_manifest.json" -Raw
git branch --show-current
git log -1 --oneline
git log -1 --oneline integration/consolidate-features
```
Expected: bundle `okay`; `copied=56 deleted=13 skipped=6`; os 2 hashes de `dirty_ignored` conferem com `Get-FileHash` dos arquivos em `dirty_ignored/`; branch atual `fix/api-zombie-consolidated`; HEAD `9d6bcd7`; integração `0842f0a`. Se o backup não conferir, criar novo backup completo (incluindo `dirty_ignored`) antes de prosseguir.

- [x] **Step 2: Re-medir conflitos do merge zumbi (não congelar lista antiga)**

Run:
```powershell
git merge-tree --write-tree --name-only --no-messages integration/consolidate-features fix/api-zombie-consolidated
```
Expected: exit `1` com exatamente os 9 arquivos listados em "Estado verificado" (além da primeira linha do OID da árvore). Se aparecer arquivo fora da lista, **parar** e consultar o operador.

- [x] **Step 3: Conferir hashes dos 56 arquivos copiados e normalizar a árvore oficial**

Run (verifica que cada arquivo sujo atual existe em `$Bak\dirty` com os mesmos bytes; se algum divergir, parar):
```powershell
@'
import hashlib, json, sys
from pathlib import Path
root = Path(r"C:\Users\aland\Metatrader Dash\MT5-Dash")
bak = Path(r"C:\Users\aland\AppData\Local\Temp\mt5-dash-pre-consolidation-20261214-202718")
m = json.loads((bak / "dirty_manifest.json").read_text(encoding="utf-8"))
bad = []
for e in m["copied"]:
    src, dst = root / e["path"], bak / "dirty" / e["path"]
    if not dst.is_file() or hashlib.sha256(src.read_bytes()).hexdigest() != hashlib.sha256(dst.read_bytes()).hexdigest():
        bad.append(e["path"])
print("mismatches:", bad)
sys.exit(1 if bad else 0)
'@ | py -3.14 -
```
Expected: `mismatches: []` exit 0. Depois, restaurar os arquivos rastreados ao HEAD e remover da árvore de trabalho somente os caminhos não rastreados do manifesto (preservados em `$Bak\dirty`), mantendo `1M Data/`:
```powershell
git restore --source=HEAD --staged --worktree -- .
@'
import json
from pathlib import Path
root = Path(r"C:\Users\aland\Metatrader Dash\MT5-Dash")
bak = Path(r"C:\Users\aland\AppData\Local\Temp\mt5-dash-pre-consolidation-20261214-202718")
m = json.loads((bak / "dirty_manifest.json").read_text(encoding="utf-8"))
for e in m["copied"]:
    if e["code"].strip() == "??" and not e["path"].startswith("1M Data/"):
        p = root / e["path"]
        if p.is_file():
            p.unlink()
'@ | py -3.14 -
git status --porcelain --untracked-files=all
```
Expected: status mostra apenas `?? "1M Data/"` (ou os 6 CSVs) **e** `?? docs/superpowers/plans/2026-12-14-consolidation-operational-unblock.md` (este plano, criado após o backup; cópia já salva em `$Bak\dirty\`); nenhum outro `M`/`D`/`??`. Não usar `git clean`.

- [x] **Step 4: Trocar a pasta oficial para a integração e confirmar base do backend**

Run:
```powershell
git switch integration/consolidate-features
git branch --show-current
git log -1 --oneline
git status --porcelain --untracked-files=all
Test-Path services/backtest_adapters.py, services/backtest_contract.py, services/backtest_matrix.py, src/pages/BacktestHistory.jsx, src/backtestCompare.js
```
Expected: branch `integration/consolidate-features`; `git status` vazio exceto `1M Data/` e este plano `?? docs/superpowers/plans/2026-12-14-consolidation-operational-unblock.md`; todos os `Test-Path` `True`. A partir daqui, toda branch temporária é criada e mergeada na pasta oficial.

---

### Task 2: Ignorar `1M Data/` no `.gitignore`

**Files:**
- Modify: `.gitignore`
- Branch: `chore/ignore-1m-data` ← `integration/consolidate-features`

**Interfaces:**
- Consumes: 6 CSVs locais em `1M Data/` (742.027.339 bytes; não copiados no backup por tamanho, permanecem no lugar).
- Produces: regra `/1M Data/` no `.gitignore` mergeada na integração; CSVs fora do índice e invisíveis no status.

- [x] **Step 1: Criar branch e adicionar a regra**

Run:
```powershell
git switch -c chore/ignore-1m-data integration/consolidate-features
```
Editar `.gitignore` acrescentando ao final:
```gitignore
# Local M1 CSV exports (hundreds of MB each; never commit)
/1M Data/
```

- [x] **Step 2: Verificar que os CSVs estão ignorados e não rastreados**

Run:
```powershell
git check-ignore -v "1M Data/XAUUSD_M1_2021-12-12_2026-12-12_MT5.csv"
git ls-files "1M Data"
git status --porcelain --untracked-files=all
```
Expected: `check-ignore` aponta `.gitignore` com `/1M Data/`; `git ls-files` vazio; status mostra no máximo `.gitignore` modificado e o plano `2026-12-14-consolidation-operational-unblock.md` como `??` — nenhum CSV listado.

- [x] **Step 3: Commit e merge na integração**

Run:
```powershell
git add .gitignore
git commit -m "chore: ignore local 1M Data exports"
git switch integration/consolidate-features
git merge --no-ff chore/ignore-1m-data -m "merge: ignore local 1M Data exports"
git check-ignore -v "1M Data/XAUUSD_M1_2021-12-12_2026-12-12_MT5.csv"
git status --porcelain --untracked-files=all
```
Expected: merge criado; `check-ignore` confirma a regra; status mostra apenas este plano como `??` (o `1M Data/` sumiu do status). Não apagar os CSVs.

---

### Task 3: Salvar governança ADR-019 e reconciliar decisões

**Files:**
- Modify: `.cursorrules`
- Modify: `AGENTS.md`
- Modify: `docs/DECISIONS.md`
- Modify: `docs/STATUS.md`
- Modify: `docs/README.md`
- Modify: `docs/OFFICIAL_SOURCE_OF_TRUTH.md`
- Modify: `docs/ANALISES_ESTRATEGIAS_INDICADORES.md` (somente união de entradas; não inventar AEI)
- Branch: `docs/governance-adr019-salvage` ← `integration/consolidate-features`

**Interfaces:**
- Consumes: cópias em `$Bak\dirty\...` (árvore suja oficial) e conteúdo atual da integração (ADR-001–018, STATUS research).
- Produces: `AGENTS.md` e `.cursorrules` com a regra ADR-019/AEI; `docs/DECISIONS.md` com ADR-001–019 coexistindo; decisão sobre ADR-012 registrada; STATUS/README reconciliados sem perder conteúdo da integração nem addenda úteis da árvore suja.

- [x] **Step 1: Criar branch e inspecionar divergências antes de editar**

Run:
```powershell
git switch -c docs/governance-adr019-salvage integration/consolidate-features
git diff --no-index -- docs/DECISIONS.md "$Bak\dirty\docs\DECISIONS.md"
git diff --no-index -- AGENTS.md "$Bak\dirty\AGENTS.md"
git diff --no-index -- .cursorrules "$Bak\dirty\.cursorrules"
```
Expected: divergências visíveis. Regra de resolução: **nunca copiar `$Bak\dirty\docs\DECISIONS.md` inteiro por cima** (ele não tem ADR-017/018). Transplantar apenas a seção `## ADR-019` para depois da ADR-018, preservando ADR-001–018 da integração.

- [x] **Step 2: Aplicar governança e registrar ADR-012**

- `docs/DECISIONS.md`: manter ADR-001–018 verbatim; acrescentar `## ADR-019 - Main preservada, integração única; feature só concluída no merge` com texto da árvore suja, atualizando referência de base/estado para a realidade pós-limpeza (sem apagar motivos históricos).
- `AGENTS.md`: manter seções da integração e acrescentar a seção `## Estrutura de branches e definição de concluído (regra permanente)` da árvore suja (itens 1–8), ajustando apenas ponteiros datados se necessário.
- `.cursorrules`: acrescentar o bloco `## Mandatory strategy/indicator analysis register`.
- **ADR-012 (Gate 1):** integração está `pending` com divergência de margem zero (`services/tp_calculator.py` declara `execution_margin_rate = 0.0` após `e26fdf1`); árvore suja está `accepted` com buffer de 0,63636% (resíduo pré-`e26fdf1`). Evidência para a decisão: `docs/forensics/2026-11-17-tp-fix-review.md` MÉDIA-1 mostra que o buffer passou a superestimar o alvo após a correção da causa raiz (entrega ~2,0128 para alvo 2,00); `fix/api-zombie-consolidated` não altera `services/tp_calculator.py` e seus testes novos são compatíveis com margem zero. **Nunca copiar a ADR-012 antiga por cima da integração.** Manter a estrutura/texto da ADR-012 da integração e aguardar confirmação explícita do operador no Gate 1: (recomendado) atualizar o estado para `accepted` registrando `execution_margin_rate = 0.0` como vigente até medição autorizada de slippage realizado em histórico pós-`e26fdf1`, mantendo a rejeição de TP parcial por grupo; ou, se o operador exigir reintroduzir 0,63636%, não mexer agora e abrir depois da Task 5 a branch `fix/tp-buffer-decision` revertendo `e26fdf1` em `services/tp_calculator.py` e nas 3 suítes afetadas (`tests/test_server_side_tp.py`, `tests/test_tp_calculator_cash_sensitivity.py`, `tests/test_tp_calculator_multi_asset.py`). Sem decisão do operador, parar antes de mergear a Task 3/5.
- `docs/README.md`, `docs/OFFICIAL_SOURCE_OF_TRUTH.md`, `docs/STATUS.md`: reconciliar por seção mantendo o estado mais novo da integração (research assinado, HEADs, docs mais recentes) e os addendos da árvore suja aplicáveis; declarar explicitamente o estado de transição até a Task 7. Não sobrescrever docs/README/STATUS/forenses com versões antigas do backup.
- `docs/ANALISES_ESTRATEGIAS_INDICADORES.md`: reconciliação bidirecional — a integração já contém AEI-001..AEI-006 (AEI-004 resumida/incompleta); o backup tem AEI-001..AEI-004, porém com o **Adendo de medição — 2026-12-12 da AEI-004**. Preservar AEI-005 e AEI-006 da integração e incorporar **apenas** o adendo/tabela de medição da AEI-004 vindo do backup, sem sobrescrever o arquivo inteiro nem alterar conclusões; não criar AEI novo.

- [x] **Step 3: Verificar coerência documental**

Run:
```powershell
git diff --check
git grep -n "^## ADR-01[789]" -- docs/DECISIONS.md
Select-String -Path AGENTS.md -Pattern 'Estrutura de branches'
Select-String -Path docs/DECISIONS.md -Pattern 'ADR-019'
git status --short
```
Expected: sem erro de whitespace; ADR-017, ADR-018 e ADR-019 presentes; regra de branches em `AGENTS.md`; apenas arquivos desta task modificados.

- [x] **Step 4: Commit e merge na integração**

Run:
```powershell
git add .cursorrules AGENTS.md docs/DECISIONS.md docs/STATUS.md docs/README.md docs/OFFICIAL_SOURCE_OF_TRUTH.md docs/ANALISES_ESTRATEGIAS_INDICADORES.md
git commit -m "docs(governance): salvage ADR-019 and reconcile integration governance"
git switch integration/consolidate-features
git merge --no-ff docs/governance-adr019-salvage -m "merge: governance ADR-019 salvage"
```
Expected: merge concluído sem conflito; `git status` limpo.

---

### Task 4: Preservar documentos históricos, evidências e o utilitário AEI-004

**Files:**
- Create (a partir de `$Bak\dirty\...` / `$Bak\dirty_ignored\...`): **somente arquivos ausentes na integração**, verificados em 2026-12-14:
  - `docs/forensics/2026-12-10-documentation-reconciliation.md`
  - `docs/forensics/2026-12-13-orb-reversal-backtest-lab-forensic-review.md`
  - `docs/forensics/evidence/aei004-event-study-2026-12-12/daily_event_rows.csv`
  - `docs/forensics/evidence/aei004-event-study-2026-12-12/report.json` (ignorado por `*.json`; usar `git add -f`)
  - `docs/forensics/2026-11-17-tp-asset-economics.json` (ignorado por `*.json`; usar `git add -f`)
  - `docs/superpowers/plans/2026-12-10-documentation-governance.md`
  - `docs/superpowers/plans/2026-12-12-backtesting-tab.md` (revisão 1.1 criada em 2026-12-14)
  - `docs/superpowers/plans/2026-12-12-consolidation-cleanup.md`
  - `docs/superpowers/plans/2026-12-12-registro-analises.md`
  - `docs/superpowers/plans/2026-12-14-consolidation-operational-unblock.md` (este plano; veio de `$Bak\dirty\` e deixa de ser `??`)
  - `docs/superpowers/specs/2026-12-10-documentation-governance-design.md`
  - `docs/superpowers/specs/2026-12-13-consolidation-cleanup-design.md`
- Create (branch própria): `tools/aei004_event_study.py`, `tests/test_aei004_event_study.py`
- Branch docs: `docs/official-tree-docs-salvage` ← `integration/consolidate-features`
- Branch código: `feat/aei004-event-study-salvage` ← `integration/consolidate-features` (após o merge docs)
- **Não modificar/sobrescrever** os 45 arquivos do backup que já existem na integração com versão igual ou mais recente (inclui `docs/history/*`, `README.md`, `QUICK_START.md`, `.env.example`, `docs/IA.md`, `docs/AUTOMATION_STATES.md`, `docs/ICT_VALUE_PROFILE_DIAGNOSTIC.md`, `docs/README.md`, `docs/STATUS.md`, `docs/ANALISES_ESTRATEGIAS_INDICADORES.md` — reconciliar só o adendo AEI-004 na Task 3; forenses já presentes como `2026-10-22`, `2026-11-22`, `2026-12-10-consolidation-residuals-review`, `2026-12-12-gezen-*`; planos/specs antigos ajustados). A integração já removeu os 13 arquivos antigos e já tem `docs/history/*`; não repetir a reorganização nem copiar por cima.

**Interfaces:**
- Consumes: backup `$Bak\dirty` e `$Bak\dirty_ignored` (inclui os 2 JSONs de evidência) e a lista fechada de 12 caminhos ausentes acima.
- Produces: somente esses documentos/evidências/planos preservados no repositório via integração, sem downgrade documental; ferramenta AEI-004 e teste no HEAD da integração.

- [x] **Step 1: Branch docs e restauração apenas dos caminhos ausentes**

Run:
```powershell
git switch -c docs/official-tree-docs-salvage integration/consolidate-features
# conferir que os 12 caminhos ainda não existem na integração (exceto este plano ainda ??)
foreach ($p in @(
  'docs/forensics/2026-12-10-documentation-reconciliation.md',
  'docs/forensics/2026-12-13-orb-reversal-backtest-lab-forensic-review.md',
  'docs/forensics/evidence/aei004-event-study-2026-12-12/daily_event_rows.csv',
  'docs/superpowers/plans/2026-12-10-documentation-governance.md',
  'docs/superpowers/plans/2026-12-12-backtesting-tab.md',
  'docs/superpowers/plans/2026-12-12-consolidation-cleanup.md',
  'docs/superpowers/plans/2026-12-12-registro-analises.md',
  'docs/superpowers/specs/2026-12-10-documentation-governance-design.md',
  'docs/superpowers/specs/2026-12-13-consolidation-cleanup-design.md')) {
  git cat-file -e "integration/consolidate-features:$p" 2>$null; if ($LASTEXITCODE -eq 0) { throw "já existe na integração: $p" }
}
```
Copiar de `$Bak\dirty\...` os 9 documentos/planos/specs listados em **Files** (incluindo `docs/superpowers/plans/2026-12-14-consolidation-operational-unblock.md`) + `docs/forensics/evidence/aei004-event-study-2026-12-12/daily_event_rows.csv`; copiar de `$Bak\dirty_ignored\` os 2 JSONs (`docs/forensics/evidence/aei004-event-study-2026-12-12/report.json` e `docs/forensics/2026-11-17-tp-asset-economics.json`). Total: exatamente os 12 caminhos de docs/evidências listados em Files. Não copiar `$Bak\dirty\AGENTS.md`, `.cursorrules`, `docs/DECISIONS.md`, `docs/ANALISES...` (já tratados na Task 3) nem `1M Data/`. Não tocar em nenhum dos 45 caminhos já existentes na integração.

- [x] **Step 2: Verificar que só houve adições e versionar os 2 JSONs explicitamente**

Run:
```powershell
git status --short
git diff --check
git add docs/forensics/2026-12-10-documentation-reconciliation.md docs/forensics/2026-12-13-orb-reversal-backtest-lab-forensic-review.md docs/forensics/evidence/aei004-event-study-2026-12-12/daily_event_rows.csv docs/superpowers/plans/2026-12-10-documentation-governance.md docs/superpowers/plans/2026-12-12-backtesting-tab.md docs/superpowers/plans/2026-12-12-consolidation-cleanup.md docs/superpowers/plans/2026-12-12-registro-analises.md docs/superpowers/plans/2026-12-14-consolidation-operational-unblock.md docs/superpowers/specs/2026-12-10-documentation-governance-design.md docs/superpowers/specs/2026-12-13-consolidation-cleanup-design.md
git add -f docs/forensics/evidence/aei004-event-study-2026-12-12/report.json docs/forensics/2026-11-17-tp-asset-economics.json
git diff --cached --name-status
```
Expected: todas as entradas do diff staged são `A` (adições), nenhum arquivo existente alterado/deletado, incluindo os 2 JSONs (forçados com `-f` pela regra do AGENTS de rastrear evidências reproduzíveis). Se aparecer `M`/`D` em caminho já existente, **parar** e revisar (não fazer downgrade).

- [x] **Step 3: Commit docs e merge**

Run:
```powershell
git commit -m "docs: salvage absent official-tree documentation evidence and plans"
git switch integration/consolidate-features
git merge --no-ff docs/official-tree-docs-salvage -m "merge: official-tree documentation salvage"
```
Expected: merge concluído; `git status --porcelain --untracked-files=all` vazio (o plano agora é rastreado; `1M Data` ignorada).

- [x] **Step 4: Branch do utilitário AEI-004, teste e merge**

Run:
```powershell
git switch -c feat/aei004-event-study-salvage integration/consolidate-features
Copy-Item "$Bak\dirty\tools\aei004_event_study.py" tools/aei004_event_study.py
Copy-Item "$Bak\dirty\tests\test_aei004_event_study.py" tests/test_aei004_event_study.py
py -3.14 -m pytest tests/test_aei004_event_study.py -q
```
Expected: teste verde (fixtures sintéticas, não lê CSV real). Ambos os arquivos são LF puro (412 e 55 linhas, sem mistura interna LF/CRLF), compatíveis com a trava de manifesto. Depois:
```powershell
git add tools/aei004_event_study.py tests/test_aei004_event_study.py
git commit -m "feat(research): salvage AEI-004 event-study CLI and tests"
git switch integration/consolidate-features
git merge --no-ff feat/aei004-event-study-salvage -m "merge: AEI-004 event-study tool salvage"
```
Expected: merge concluído; suíte do arquivo verde no HEAD da integração.

---

### Task 5: Merge de `fix/api-zombie-consolidated` na integração

**Files:**
- Conflitos a resolver manualmente: `README.md`, `api/main.py`, `run_dashboard.bat`, `services/mt5_service.py`, `services/notification_service.py`, `services/storage/sqlite_store.py`, `stop_dashboard.bat`, `tests/test_ict_vp_storage.py`, `tests/test_sqlite_store.py`
- Revisão semântica obrigatória dos auto-mergeados: `.env.example`, `config.py`, `services/automation_watch.py`, `services/ict/alert_worker.py`, `src/lib.jsx`, `src/main.jsx`, `tests/test_dema_supertrend_board.py`, `tests/test_server_side_tp.py`

**Interfaces:**
- Consumes: integração com Tasks 2–4 mergeadas; branch zumbi `9d6bcd7`.
- Produces: zumbi ancestral da integração; migrations 1–18 com `SCHEMA_VERSION = 18`; conflitos resolvidos sem `--ours`/`--theirs` em bloco; gates verdes.

- [x] **Step 1: Re-medir conflitos e iniciar merge**

Run:
```powershell
git switch integration/consolidate-features
git status --porcelain --untracked-files=all
git merge-tree --write-tree --name-only --no-messages integration/consolidate-features fix/api-zombie-consolidated
git merge --no-ff fix/api-zombie-consolidated -m "merge: api-zombie-consolidated (20 commits)"
```
Expected: árvore limpa antes do merge; conflitos exatamente os 9 arquivos previstos (mais eventual conflito documental resolvido manualmente, preservando Task 3). Se aparecer arquivo fora da lista, **parar** e consultar o operador.

- [x] **Step 2: Resolver conflitos arquivo a arquivo**

Regras mínimas:
- `services/storage/sqlite_store.py`: manter migrations 1–18 completas (17 da integração `backtest_*` + 18 de convergência `alert_keys_seen`/backtest), `SCHEMA_VERSION = 18`; conferir idempotência fresh/v17/v18.
- `api/main.py`: preservar rotas genéricas `/api/backtest/*` e fixes zumbi (history curve/slim, deadband TP? conforme arquivos), sem remover funcionalidade de nenhum lado.
- `run_dashboard.bat`/`stop_dashboard.bat`: preservar SelectorEventLoop/watchdog e melhorias de shutdown do zumbi sem quebrar launcher canônico.
- `services/mt5_service.py`, `services/notification_service.py`: preservar deadband TP/guards zumbi e correções de notificação/contrato da integração; não reintroduzir buffer antigo (ADR-012).
- `tests/test_ict_vp_storage.py`: atualizar o assert de versões para `list(range(1, 19))` (a integração testava 1..17 e a zumbi testava `[*range(1, 17), 18]`), sem relaxar asserts de dados/migração.
- `tests/test_sqlite_store.py`: atualizar expectativas para schema 18 sem relaxar asserts.
- **Revisão semântica dos 8 auto-mergeados, com atenção obrigatória a:**
  - `.env.example` × `config.py` (`PRE_TRADE_MAX_*`/`ICT_RETENTION_DAYS`): a zumbi auto-mergeia `config.py` com `PRE_TRADE_MAX_POSITIONS = 0`, `PRE_TRADE_MAX_DD_PCT = 0.0` e `ICT_RETENTION_DAYS = 7` (coberto por `tests/test_automation_arm_no_exposure_limit.py`), enquanto a integração tem `PRE_TRADE_MAX_POSITIONS=50`, `PRE_TRADE_MAX_DD_PCT=50.0` e `ICT_RETENTION_DAYS=90` em `config.py`/`.env.example`. Alinhar `.env.example` (e notas relacionadas) aos defaults 0/0.0 e retenção 7 do `config.py` resultante, para não contradizer o código; registrar o ajuste no commit de merge.
  - `services/ict/alert_worker.py`: tanto `6b6f1f7` (integração) quanto a zumbi adicionaram o bloqueio `dst_closed_alerts_disabled` perto de `if not opened:`; confirmar que não houve hunk duplicado nem perda do guard.
  - `src/main.jsx`, `src/lib.jsx`, `services/automation_watch.py`, `tests/test_dema_supertrend_board.py`, `tests/test_server_side_tp.py`: revisar hunks dos dois lados e manter ambas as funcionalidades.
- Nota de ambiente: `git merge-tree --write-tree` precisa de permissão de escrita em `.git/objects` (por isso a lista de conflitos foi medida no shell normal, não em sandbox restrito); se `py -3.14` não resolver no shell usado, usar `C:\Users\aland\AppData\Local\Programs\Python\Python314\python.exe`.

- [x] **Step 3: Gates específicos antes do commit de merge**

Run:
```powershell
py -3.14 -m pytest tests/test_sqlite_store.py tests/test_ict_vp_storage.py tests/test_backtest_api.py tests/test_persisted_backtests.py tests/test_server_side_tp.py tests/test_dema_supertrend_board.py tests/test_launchers_loop_flag.py -q
```
Expected: verde, incluindo migração fresh/v17/v18 e deadband TP. Corrigir antes de concluir o merge.

- [x] **Step 4: Concluir merge e verificar ancestralidade**

Run:
```powershell
git add <arquivos resolvidos>
git commit -m "merge: api-zombie-consolidated into integration (resolved migrations 17+18 and TP deadband)"
git merge-base --is-ancestor fix/api-zombie-consolidated integration/consolidate-features; $LASTEXITCODE
git status --porcelain --untracked-files=all
```
Expected: exit `0`; status limpo; `services/storage/sqlite_store.py` com `SCHEMA_VERSION = 18`.

---

### Task 6: Manifesto research consolidado sobre o HEAD final

**Files:**
- Create: `docs/research/baselines/2026-12-13-consolidated-sources.json` (nome exigido pelo loader `services/research/baseline_manifest.py:_CONSOLIDATED`, apesar da data)
- Create (após aprovação): `docs/forensics/2026-12-14-consolidated-baseline-approval.md`
- Branch assinatura: `fix/research-baseline-final-signature` ← `integration/consolidate-features`

**Interfaces:**
- Consumes: integração limpa e estável após Task 5; `scripts/build_research_baseline.py --output` (já implementado em `be6c20c`); loader que une `2026-12-13-consolidated-sources.json` se presente.
- Produces: proposta consolidada aprovada e assinada em commit separado, mergeada na integração; preserva aprovações anteriores de 2026-12-10 e 2026-12-14.

- [x] **Step 1: Gerar proposta sobre HEAD consolidado limpo**

Run:
```powershell
git switch integration/consolidate-features
git status --porcelain --untracked-files=all
py -3.14 scripts/build_research_baseline.py --repository "C:\Users\aland\Metatrader Dash\MT5-Dash" --output docs/research/baselines/2026-12-13-consolidated-sources.json
```
Expected: gerador aceita árvore limpa e cria novo arquivo (recusa sobrescrita); registrar SHA-256, `commit`, contagens vs predecessor 2026-12-03, `hash_basis` agregado, `approval_reference=""`; confirmar presença de `tests/backtest/test_backtest_economics_policy.py` e `scripts/audit_backtest_economics_history.py` em `source_manifest`. Arquivar cópia externa pré-assinatura com SHA.

- [x] **Step 2: Gates completos na HEAD consolidada**

Run:
```powershell
py -3.14 -m pytest -q -ra -m "not live_provider" tests/research tests/test_research_dashboard.py tests/test_research_api.py
py -3.14 -m pytest -q -m "not live_provider"
node --test tests/*.test.mjs
npm run build
```
Expected: 0 failed/0 errors em todos; registrar contagens observadas (não reutilizar 921/2843/101/459 de outra HEAD). Skips ambientais nomeados permitidos apenas se pré-existentes; não converter falha em skip.

- [x] **Step 3: Aprovação humana do SHA exato (GATE — parar e esperar)**

Apresentar ao operador **juntos**: (a) SHA-256 exato do JSON pré-assinatura, (b) `commit` do HEAD consolidado, (c) `delta_counts` contra o predecessor `2026-12-03-integration-sources.json` (`15bb796`) + lista dos novos `tests/`/`tools/` atestados (incluindo `tests/test_aei004_event_study.py`, `tools/aei004_event_study.py` e os arquivos novos trazidos pelo zumbi), (d) `hash_basis` agregado, (e) contagens reais dos 4 gates (avisar que a suíte global em `4f7ad9e` levou ~3h04min; não usar timeout curto e não citar contagens de outra HEAD). Sem aprovação explícita daquele SHA, **parar**: não assinar, não mergear e registrar o bloqueio no STATUS (não declarar consolidação concluída). A aprovação de 699 fontes de 2026-12-14 não é herdada.

- [x] **Step 4: Assinatura em commit separado e merge (LF obrigatório no Windows)**

Após aprovação explícita:
```powershell
git switch -c fix/research-baseline-final-signature integration/consolidate-features
```
Criar `docs/forensics/2026-12-14-consolidated-baseline-approval.md` com SHA pré e pós-assinatura, commit, contagens, `hash_basis`, evidência dos gates e declaração de que não é aceite operacional. Mutar somente `status: proposed → approved` e `approval_reference: "" → docs/forensics/2026-12-14-consolidated-baseline-approval.md` no JSON consolidado. **Abrir o arquivo para escrita com `newline="\n"`** (idioma de `write_manifest` em `scripts/build_research_baseline.py`), regravando `json.dumps(..., indent=2, sort_keys=True) + "\n"`, porque `.gitattributes` fixa `docs/research/baselines/*.json -text` e `Path.write_text` no Windows escreveria CRLF, alterando os bytes/SHA pós-assinatura; conferir com `git diff --check`/hash antes do commit; registrar SHA pós-assinatura no `.md`.
```powershell
git add docs/forensics/2026-12-14-consolidated-baseline-approval.md
git add -f docs/research/baselines/2026-12-13-consolidated-sources.json
git commit -m "docs(research): sign consolidated baseline (human-approval-2026-12-14-<id>)"
git switch integration/consolidate-features
git merge --no-ff fix/research-baseline-final-signature -m "merge: consolidated research baseline signed"
```
Expected: JSON consolidado rastreado (`git ls-files`), diff do commit de assinatura toca só `.md` novo + dois campos do JSON; merge concluído. Substituir `<id>` pela referência real antes do commit.

---

### Task 7: STATUS final, remoção da worktree auxiliar, checkout final e gates

**Files:**
- Modify: `docs/STATUS.md` (via branch própria `docs/status-final-reconciliation`)
- Remove (worktree): `C:\Users\aland\.local\share\opencode\worktree\459cfb\integration-consolidate`
- Branch cleanup (após confirmar ancestralidade): branches mergeadas pelas Tasks 2–6 e `fix/research-baseline-signature`, `fix/api-zombie-consolidated` (conforme autorização)

**Interfaces:**
- Consumes: integração final com Tasks 2–6 mergeadas; pasta oficial em `integration/consolidate-features`.
- Produces: `docs/STATUS.md` reconciliado no HEAD final; pasta oficial limpa na integração; worktree auxiliar removida; gates finais observados; `1M Data/` ignorada e fora do índice.

- [x] **Step 1: Atualizar STATUS final em branch própria**

Run:
```powershell
git switch -c docs/status-final-reconciliation integration/consolidate-features
```
Atualizar `docs/STATUS.md` com: HEAD consolidado, ancestralidades (`fix/api-zombie-consolidated`, `fix/research-baseline-signature`, `fix/research-baseline-final-signature`), contagens dos gates observadas, tabela de destinos de branches/worktrees (preservar `rescue/*` e branches fora de escopo sem declarar merge), confirmação de `1M Data/` ignorada e nenhuma pendência oculta. Não declarar aceite operacional. Commit e merge:
```powershell
git add docs/STATUS.md
git commit -m "docs(status): reconcile final consolidated HEAD and branch destinations"
git switch integration/consolidate-features
git merge --no-ff docs/status-final-reconciliation -m "merge: final consolidated status reconciliation"
```

- [x] **Step 2: Limpar worktree auxiliar e branches mergeadas autorizadas**

Verificar antes de remover que a worktree está limpa e não tem JSON ignorado exclusivo:
```powershell
$Wt = 'C:\Users\aland\.local\share\opencode\worktree\459cfb\integration-consolidate'
git -C $Wt status --porcelain --untracked-files=all
git -C $Wt ls-files --others --ignored --exclude-standard -- docs/research/baselines/
git worktree remove $Wt
```
Expected: worktree limpa e sem JSON exclusivo (manifesto de 2026-12-10 está rastreado na integração); remoção OK. Depois, somente com autorização, remover com `git branch -d` as branches já mergeadas/ancestrais (`chore/ignore-1m-data`, `docs/governance-adr019-salvage`, `docs/official-tree-docs-salvage`, `feat/aei004-event-study-salvage`, `fix/research-baseline-final-signature`, `fix/research-baseline-signature`, `fix/api-zombie-consolidated`, `docs/status-final-reconciliation`), preservando `rescue/*` e as branches fora de escopo listadas no plano-mãe. Conferir com `git branch --no-merged integration/consolidate-features`: após as Tasks 2–6 devem restar **4** branches não mergeadas (`feature/drex-integration-and-fixes`, `rescue/backtest-wip-2026-12-10`, `rescue/forensic-ai-2026-12-10` e `review/api-zumbi-2026-12-11`; `fix/api-zombie-consolidated` já é ancestral após a Task 5 e pode ser removida com `git branch -d`); não apagar trabalho não autorizado nem as outras worktrees listadas.

- [x] **Step 3: Confirmar pasta oficial, `.gitignore` e estado limpo**

Run:
```powershell
git branch --show-current
git log -1 --oneline
git status --porcelain --untracked-files=all
git ls-files "1M Data"
git check-ignore -v "1M Data/XAUUSD_M1_2021-12-12_2026-12-12_MT5.csv"
git merge-base --is-ancestor fix/api-zombie-consolidated integration/consolidate-features; $LASTEXITCODE
```
Expected: branch `integration/consolidate-features`; status vazio; `git ls-files` vazio; `check-ignore` aponta `/1M Data/`; ancestralidade exit `0`.

- [x] **Step 4: Gates finais na pasta oficial**

Run:
```powershell
py -3.14 -m pytest -q -m "not live_provider"
node --test tests/*.test.mjs
npm run build
```
Expected: 0 failed / 0 errors; registrar contagens observadas e limites no relatório final. Build não é aceite operacional; não iniciar MT5/stack/providers/ordens.

---

## Disposição de grupos da árvore suja (resumo auditável)

| Grupo | Origem no backup | Destino |
|---|---|---|
| Governança (ADR-019, AGENTS, `.cursorrules`, STATUS/README/OFFICIAL, AEI) | `dirty/AGENTS.md`, `.cursorrules`, `docs/{DECISIONS,STATUS,README,OFFICIAL_SOURCE_OF_TRUTH,ANALISES_ESTRATEGIAS_INDICADORES}.md` | Task 3 → `docs/governance-adr019-salvage` mergeada |
| Documentos/evidências/planos ausentes na integração (12 caminhos; não copiar os 45 já existentes) | `dirty/docs/forensics/2026-12-10-documentation-reconciliation.md`, `2026-12-13-orb-reversal-backtest-lab-forensic-review.md`, `2026-12-12-gezen-*` já presentes; `dirty/docs/superpowers/plans/*` novos e `specs/*` novos; `dirty/docs/forensics/evidence/aei004.../daily_event_rows.csv`; `dirty_ignored` 2 JSONs (`report.json`, `2026-11-17-tp-asset-economics.json`) | Task 4 → `docs/official-tree-docs-salvage` mergeada; JSONs com `git add -f` |
| Ferramenta/teste AEI-004 | `dirty/tools/aei004_event_study.py`, `dirty/tests/test_aei004_event_study.py` | Task 4 → `feat/aei004-event-study-salvage` mergeada |
| Dados locais grandes | `1M Data/*.csv` (6 arquivos, 742.027.339 bytes; não copiados) | Permanecem no disco local; `/1M Data/` no `.gitignore` (Task 2) |
| Código zumbi (20 commits) | branch `fix/api-zombie-consolidated` @ `9d6bcd7` | Task 5 → merge `--no-ff` na integração |
| Worktree auxiliar | `...\worktree\459cfb\integration-consolidate` (limpa, `fix/research-baseline-signature` @ `71140b6`) | Task 7 → remover após verificar; branch preservada até `branch -d` autorizado |

## Histórico de revisões

| Data | Versão | Resumo |
|---|---|---|
| 2026-12-14 | 1.0 | Plano específico para resolver a resalva operacional antes da implementação do front sobre o backend genérico. Incorpora a decisão do operador de ignorar `1M Data/` no `.gitignore`, o estado real da integração (`0842f0a`, research mergeado), a lista de 9 conflitos re-medida via merge-tree, a preservação de docs/evidências/ferramenta AEI-004 via branches próprias e o gate de aprovação humana do manifesto consolidated. |
| 2026-12-14 | 1.1 | Correções da revisão independente: Task 4 restrita aos 12 caminhos realmente ausentes na integração (sem sobrescrever/downgrade dos 45 existentes), `git add -f` explícito dos 2 JSONs forenses, plano `??` registrado e copiado ao backup; Task 1 expectation atualizada; Task 3 com ADR-012 recomendada (`execution_margin_rate = 0.0` como vigente) e reconciliação bidirecional da AEI-004 (preserva AEI-005/006); Task 5 com notas de `.env.example`/`config.py`, `alert_worker.py` e `tests/test_ict_vp_storage.py` (`list(range(1,19))`); Task 6 com pacote de decisão e `newline="\n"` na assinatura; Task 7 com verificação de `git branch --no-merged`. |
| 2026-12-14 | 1.2 | Ajustes editoriais da re-revisão: Task 4 com lista explícita de cópia e `git add` dos 12 caminhos (sem duplicar `daily_event_rows.csv`, nomeando este plano); Task 7 corrigida para 4 branches não mergeadas após a Task 5. Plano re-aprovado para execução, pendente apenas do Gate 1 (ADR-012) e da autorização explícita do operador para iniciar as Tasks 1–5. |

## Self-Review

- **Cobertura dos bloqueios:** guarda da árvore suja (Task 1 + tabela de disposição), `.gitignore` de `1M Data/` (Task 2), ADR-019/ADR-012/AGENTS (Task 3), docs/evidências/AEI-004 (Task 4), merge zumbi + migrations (Task 5), manifesto research + aprovação (Task 6), STATUS/checkout/worktree/gates finais (Task 7).
- **Degraus verificáveis:** cada task tem comandos e saída esperada; decisões não resolvidas (ADR-012 e aprovação do SHA do manifesto) são gates explícitos de parada, não suposições.
- **Consistência de nomes:** branch names, caminhos de backup, `2026-12-13-consolidated-sources.json` (exigido pelo loader), `SCHEMA_VERSION = 18`, `/1M Data/` e caminhos oficiais conferem com o código e o inventário medidos em 2026-12-14.
- **Proporção:** plano operacional/checks; sem código de produto novo além de salvar a ferramenta/teste AEI-004 já existente no backup.
