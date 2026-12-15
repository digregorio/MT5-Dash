# Branch Consolidation Cleanup Implementation Plan (Revisão 2026-12-13 corrigida)

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Trazer a árvore para a regra da ADR-019 — pasta oficial em checkout na branch de integração com tudo mergeado, `main` preservada, e destino registrado para todo código hoje criado-e-não-mergeado ou fincado sem uso. **Inclui a feature research (`fix/research-baseline-signature`), seus artefatos ignorados e a reaprovação do manifesto sobre o HEAD final consolidado.**

**Estado desta revisão:** reescrita integral corrigida após 4 revisões somente-leitura em paralelo (documento, git/inventário, código do manifesto, prontidão de merge), 2026-12-13. Ela **substitui** o rascunho v2 defeituoso do mesmo dia. Nenhum merge, commit, checkout, push ou remoção foi executado por esta revisão documental; cada ação dessa natureza exige autorização explícita do operador **no momento da ação**. Os SHAs/contagens citados são fotografia verificada em 2026-12-13 e devem ser **re-medidos na Task 1 da execução**, porque as Tasks 2–5 movem os HEADs.

**Architecture:** Execução em seis movimentos, nesta ordem:
1. **Inventário corrigido + backup de artefatos ignorados** (branches, worktrees, árvores sujas, manifestos `*.json` ocultos pelo `.gitignore`).
2. **Correção mínima da máquina de manifesto research** (fechamento `tests/backtest` + `--output` + união no loader) e **conclusão da feature research** em sua própria branch: gates verdes, aprovação humana explícita da proposta exata, assinatura em commit separado que muta o JSON, merge na integração **somente depois disso**.
3. **Verificação (não reimplementação) de D1b–D4 já presentes na integração**, salvamento da governança suja da pasta oficial (ADR-019 existe só lá), e verificação de D1a **depois** do merge zombie.
4. **Merge de `fix/api-zombie-consolidated`** na integração resolvendo os conflitos reais **durante o merge**, com lista re-medida por `merge-tree` no momento da execução.
5. **Regeneração do manifesto research sobre o HEAD final consolidado**: manifesto aditivo datado via `--output`, testes, nova aprovação humana, assinatura em commit separado.
6. **Disposição da árvore suja oficial, remoção da worktree auxiliar, checkout oficial** somente após ancestralidade e gates verdes; destino registrado de cada branch/worktree (incluindo as fora de escopo, preservadas).

**Nenhuma feature nova é criada neste plano; ele só consolida o que já existe.**

## Caminhos absolutos (usar sempre com `git -C`)

```powershell
$Official = "C:\Users\aland\Metatrader Dash\MT5-Dash"   # pasta oficial; hoje em fix/api-zombie-consolidated @9d6bcd7, árvore suja (75 linhas --untracked-files=all: 24 M, 13 D, 38 ??)
$WtInt    = "C:\Users\aland\.local\share\opencode\worktree\459cfb\integration-consolidate"  # NOME ENGANOSO: hoje está em fix/research-baseline-signature @40a189c, NÃO na integração
```

Fatos estruturais verificados em 2026-12-13 (re-medir na Task 1):

- `integration/consolidate-features` @ `c4f1161dd09037459dc0b23e0efc8fb56bc73d06` está **checkout em nenhum lugar**; só pode ser assumida por uma worktree/pasta quando nenhuma outra a tiver.
- A pasta oficial está em `fix/api-zombie-consolidated` @ `9d6bcd7702cd77d94446b670942abf573fdc133b` (20 à frente / 158 atrás da integração; merge-base `7c518b8c21b853bfa3a2faa373256b434f77f925`).
- `fix/research-baseline-signature` @ `40a189c074b9f469fb5f6fa379d7b68c8a65ac04` está 1 à frente / 0 atrás da integração (descendente direto; 7 arquivos, sem sobreposição com os arquivos do zombie) e **não está mergeada**.
- `main` @ `a5522bf2d822446794557000a304f5dfb9d57d1e` preservada.
- 12 worktrees, 20 branches locais (ver Task 1).

---

## Spec & References

- **Norma:** `AGENTS.md` §"Estrutura de branches e definição de concluído (regra permanente)" (ADR-019).
- **ADR-019 existe hoje somente** no `docs/DECISIONS.md` **sujo da pasta oficial** (WT: ADR-001–016 + 019, sem 017/018). A integração tem ADR-001–018 (017=G2/economia, 018=DST-shadow), sem 019. O zombie não tem headings ADR. A ADR-019 entra na integração por **transplante da seção** na Task 3.5 — nunca substituindo o arquivo inteiro.
- **Preservadas:** ADR-017 (G2/economia), ADR-018 (DST-shadow), chaves de migração 17 (integração) e 18 (zombie) em `services/storage/sqlite_store.py` (não são arquivos; ver Task 4).
- **Design aprovado:** `docs/superpowers/specs/2026-12-13-consolidation-cleanup-design.md` (opção 1, reescrita integral).
- **Plano original preservado:** `.superpowers/sdd/2026-12-12-consolidation-cleanup/original-plan-2026-12-12.md` (SHA-256 `E8E33F872E6F19C66CB15F1A6A9428B0E89B381F98B1CB7033A859215D1A6522`).
- **Inventário original defeituoso preservado e supersedido** por `inventory-2026-12-13-corrected-addendum.md` (mesma pasta `inventory/`). Não reescrever o original; correções vão no adendo datado.

---

## Task 1 — Inventário corrigido & Backup (inclui artefatos ignorados)

**Objetivo:** Capturar o estado exato de branches, worktrees, alterações não commitadas e arquivos ignorados antes de qualquer alteração. O inventário de 2026-12-13 já executado contém erros (ver adendo); esta task **re-mede** e fecha as lacunas. Nenhuma alteração no repositório nesta task, exceto escrever o adendo de inventário e cópias de backup **fora** do repo.

- [x] 1.1 Re-medir branches locais com ahead/behind vs `integration/consolidate-features` e vs `main`, e divergência vs upstream (comando por branch; não confiar só em `for-each-ref`):
      ```powershell
      git -C $Official for-each-ref --format='%(refname:short) %(objectname)' refs/heads/
      git -C $Official rev-list --left-right --count integration/consolidate-features...<branch>
      git -C $Official rev-list --left-right --count main...<branch>
      ```
      Fotografia 2026-12-13 (atrás/à frente vs integração; SHA curto): `feat/backtest-modular-generico 01b74bf 148/0` (upstream +2), `feat/orb-reversal-backtest-lab c4f1161 0/0`, `feature/drex-integration-and-fixes 0872b77 158/2` (upstream divergente: 31 atrás/4 à frente), `feature/dst-shadow-v1 27f6e34 145/0`, `feature/forensic-remediation c3861fc 118/0`, `feature/ict-ai-operational-remediation 699e104 159/0`, `feature/prophet-h4-validation ff146b8 153/0`, `fix/api-zombie-consolidated 9d6bcd7 158/20`, `fix/research-baseline-signature 40a189c 0/1`, `integration/consolidate-features c4f1161 0/0` (upstream +1), `main a5522bf 275/0`, `rescue/backtest-wip-2026-12-10 ec3b0b8 148/1`, `rescue/forensic-ai-2026-12-10 83adeb2 117/1`, `rescue/forensic-econ-2026-12-10 b4966ad 117/0`, `rescue/main-wip-2026-12-10 41ff15b 157/0`, `rescue/mt5-session-2026-12-10 6e4cc14 159/0`, `rescue/ob-proximal-2026-12-10 1550e07 157/0`, `rescue/prophet-wip-2026-12-10 4729b35 152/0`, `research/historical-offline-g1 347520c 108/0`, `review/api-zumbi-2026-12-11 6a15278 158/15`.
- [x] 1.2 Listar as 12 worktrees (`git -C $Official worktree list --porcelain`), incluindo a destacada `ict-value-profile-diagnostic` @ `f730d01` (detached, sem branch) e registrando que `$WtInt` está em `fix/research-baseline-signature`.
- [x] 1.3 Para **cada** worktree relevante: contagem e lista `git -C <path> status --porcelain --untracked-files=all`. Fotografia 2026-12-13: pasta oficial 75 linhas (24 ` M`, 13 ` D`, 38 `??`); `$WtInt` 1 linha (`?? research-output.txt`, 164 bytes, saída truncada de suíte interrompida — arquivar fora do repo antes de qualquer geração de manifesto, que exige árvore limpa).
- [x] 1.4 **Inventariar artefatos ignorados por árvore** (o diretório `docs/research/baselines/` **não existe** na pasta oficial; o aviso `could not open directory` é esperado lá):
      ```powershell
      git -C $WtInt ls-files --others --ignored --exclude-standard -- docs/research/baselines/
      git -C $Official check-ignore -v docs/research/baselines/2026-12-10-integration-sources.json
      ```
      Registrar a proposta vigente **só em `$WtInt`**: `2026-12-10-integration-sources.json`, 102.064 bytes, SHA-256 `fbc20fe7048e30efca65833182f2a34c5ca363bdc8551fef3b7bef6815f9511d`, 634 fontes (47 added / 118 superseded / 469 unchanged vs predecessor 2026-12-03), `commit=40a189c…`, `status=proposed`, `hash_basis=mixed`, `approval_reference=""`. A proposta invalidada de 633 fontes (pré-assinatura `68e88a97…`, pós-assinatura `5e046bb3…`, commit `c4f1161`) **não existe mais como arquivo** (foi sobrescrita no mesmo caminho); seu SHA sobrevive como texto no registro tracked `docs/forensics/2026-12-10-research-baseline-approval.md`. `scripts/audit_backtest_economics_history.py` está **dentro** das 634; `tests/backtest/test_backtest_economics_policy.py` está **fora** (causa raiz na Task 2).
- [x] 1.5 Backup **fora do repositório**, verificado por tamanho/SHA (nunca literal não expandido):
      - `git -C $Official bundle create <TEMP>\mt5-dash-backup-<stamp>.bundle --all` e `git bundle verify`. Fotografia 2026-12-13: bundle existente `…\Temp\mt5-dash-backup-20261213-090628.bundle`, **42.409.600 bytes**, verificado.
      - **Cópia externa da proposta de 634 fontes** a partir de `$WtInt` (feita em 2026-12-13: `C:\Users\aland\AppData\Local\Temp\mt5-dash-ignored-backup-corrected-20261213-095339\2026-12-10-integration-sources.json`, SHA idêntico `fbc20fe7…f9511d`). O diretório antigo `mt5-dash-ignored-backup-20261213-090643` está **VAZIO** — a afirmação anterior de que os ignorados foram copiados era falsa. Re-verificar a cópia antes de remover `$WtInt`.
      - Governança: `…\Temp\mt5-dash-gov-backup-20261213-090643\` contém `STATUS.md`, `DECISIONS.md`, `ANALISES_ESTRATEGIAS_INDICADORES.md` (cópias da WT suja).
- [x] 1.6 Escrever/atualizar **adendo datado** em `.superpowers/sdd/2026-12-12-consolidation-cleanup/inventory/inventory-2026-12-13-corrected-addendum.md` (nunca editar o inventário original). Cada seção com timestamp próprio de medição.

**Critério de conclusão:** adendo registrado, bundle verificado, cópia externa do JSON de 634 com SHA conferido, nenhuma alteração no repo além do adendo.

---

## Task 2 — Máquina de manifesto research: correção mínima + conclusão da feature (bloqueante)

**Objetivo:** Corrigir o fechamento do manifesto para o gate global ficar verde, regenerar a proposta sobre HEAD limpo, obter aprovação humana da proposta exata, assinar em commit separado (mutando o JSON), e só então mergear a branch research na integração.

**Causa raiz (evidência):** `services/research/fingerprints.py:226-235` varre `sys.modules` e rejeita qualquer módulo `.py` do repo fora das fontes (`unfingerprinted_dependency`). Em suíte global, `tests/backtest/test_backtest_economics_policy.py` é importado (ele importa `scripts/audit_backtest_economics_history.py`), mas esse módulo de teste **não está** na clausura: o gerador declara só as pastas `services/research` + `tests/research` (`scripts/build_research_baseline.py:93`) e o loader repete o mesmo (`services/research/baseline_manifest.py:30`), além de o loader omitir `scripts/audit_backtest_economics_history.py` de `_EXPLICIT_SOURCES` (`:11-19`) que o gerador já tem (`:23-33`). Correção: atestar a pasta `tests/backtest` nos dois lados e espelhar o script no loader. **Não** excluir módulos de teste da varredura.

### 2.1 Correção de código na branch research existente (TDD, em `$WtInt`)

Pré-condições: árvore de `$WtInt` limpa — arquivar `research-output.txt` para TEMP (cópia, depois remover o arquivo da worktree) e confirmar `git -C $WtInt status --porcelain --untracked-files=all` vazio **sem** apagar a cópia externa do JSON de 634 (Task 1.5; o JSON é ignorado, não aparece no status, mas bloqueia regeneração por recusar sobrescrita).

- [x] 2.1.1 (RED) Em `tests/research/test_hash_basis.py`, adicionar asserções que falham hoje: (a) `tests/backtest/test_backtest_economics_policy.py` pertence à clausura do gerador e aos nomes do loader; (b) `scripts/audit_backtest_economics_history.py` pertence aos nomes do loader; (c) um manifesto consolidado datado presente é incluído na união do loader (2.1.3). Rodar só esses testes e confirmar RED.
- [x] 2.1.2 (GREEN mínimo) Editar, somente nestes pontos:
      - `scripts/build_research_baseline.py:93` — incluir `"tests/backtest"` na tupla de pastas declaradas (a pasta tem 5 `.py`: `test_backtest_economics_policy.py`, `test_engine_close_trade.py`, `test_engine_equity_curve.py`, `test_metrics_contract.py`, `test_sharpe_v1.py`; a clausura expande imports a partir deles).
      - `scripts/build_research_baseline.py:21,144-163` — parametrizar a saída: manter `OUTPUT` como **default** (compatibilidade) e aceitar `--output <caminho sob docs/research/baselines/>`; `write_manifest(repository, output=None)` mantém a recusa de sobrescrever arquivo existente (hoje `:149-150`). A Task 5 depende disto; sem isto, gerar `2026-12-13-…json` é inexequível.
      - `services/research/baseline_manifest.py:30` — incluir `"tests/backtest"` na tupla de pastas; `:11-19` — adicionar `"scripts/audit_backtest_economics_history.py"` a `_EXPLICIT_SOURCES` (espelho do gerador).
      - `services/research/baseline_manifest.py:10,26-29` — unir também, se presente, `docs/research/baselines/2026-12-13-consolidated-sources.json` (mesmo padrão de `if is_file(): names.update(...)`). **Declarado explicitamente:** o loader ignora os campos `commit`/`status`/`hash_basis` do JSON e re-hasheia os bytes atuais; ele não valida assinatura. Assinatura é registro de governança, não portão do loader.
- [x] 2.1.3 (GREEN) Rodar os testes novos + suíte research relevante afetada; confirmar verde. Nenhuma mudança de produção além de 2.1.2; nenhum skip novo.
- [x] 2.1.4 Commit pequeno e separado **na branch `fix/research-baseline-signature`** (branch de feature existente derivada da integração; não criar branch nova para isto), com mensagem indicando o fechamento `tests/backtest`. Sem `git add -A`:
      ```powershell
      git -C $WtInt add scripts/build_research_baseline.py services/research/baseline_manifest.py tests/research/test_hash_basis.py
      git -C $WtInt commit -m "fix(research): attest tests/backtest closure and parameterize manifest output"
      ```
      (Autorização do operador exigida antes do commit.)

### 2.2 Regeneração da proposta sobre HEAD limpo

- [x] 2.2.1 Confirmar cópia externa do JSON de 634 verificada (Task 1.5) e árvore limpa em `$WtInt`. Remover a cópia **ignorada** da worktree (o gerador recusa sobrescrever `OUTPUT`): primeiro confirmar SHA da cópia externa == `fbc20fe7…f9511d`, só então remover o arquivo da worktree.
- [x] 2.2.2 Gerar a nova proposta (caminho default, compatível com o loader atual):
      ```powershell
      py -3.14 scripts/build_research_baseline.py --repository $WtInt
      ```
      (executar com `$WtInt` como diretório de trabalho). Registrar: novo SHA-256 do JSON, contagens **recalculadas** (esperado total > 634 pela pasta `tests/backtest`; não reutilizar 47/118/469), `hash_basis` agregado, `commit` = HEAD pós-2.1.4. Os deltas são vs predecessor `2026-12-03-integration-sources.json` (review base `15bb796`, `build_research_baseline.py:20-22,83`), **não** vs a proposta de 634. Guardas existentes valem: árvore limpa obrigatória (`:42-45`), fontes precisam estar no HEAD (`:102-105`), LF/CRLF misto dentro de um arquivo falha (`:108-110`).
- [x] 2.2.3 Arquivar cópia externa datada da nova proposta (pré-assinatura) com SHA registrado. Ela é a identidade que será pedida em aprovação.

### 2.3 Gates sobre a nova proposta (HEAD limpo, em `$WtInt`)

- [x] 2.3.1 Research: `py -3.14 -m pytest -q -ra -m "not live_provider" tests/research tests/test_research_dashboard.py tests/test_research_api.py` → **0 failed, 0 errors** (skips pré-existentes nomeados, se houver).
- [x] 2.3.2 Global: `py -3.14 -m pytest -q -m "not live_provider"` → **0 failed, 0 errors**. As 42F+3E anteriores eram `unfingerprinted_dependency` da causa raiz acima; se restar qualquer ocorrência, **parar** (não prosseguir para aprovação). Suíte global é longa (~1000s na evidência anterior): rodar sem timeout artificial e sem citá-la pela metade.
- [x] 2.3.3 Node/build (comandos reais; `package.json` só tem `dev/build/preview/start` — **não existe `npm test`**):
      ```powershell
      node --test tests/*.test.mjs
      npm run build
      ```
      Critério: 0 falhas; contagens **observadas** registradas (fotografia anterior 101/101 e 459 módulos era sobre outro HEAD; pós-mudanças podem diferir).

### 2.4 Aprovação humana da proposta exata

- [x] 2.4.1 Apresentar ao operador: SHA-256 pré-assinatura, `commit`, contagens, `hash_basis`, e evidência 2.3. Pedir autorização **explícita para aquele SHA**.
- [x] 2.4.2 Sem aprovação explícita: **travar** — nenhum commit de assinatura, merge ou checkout. A aprovação de 633 fontes (invalidada) ou de qualquer outro HEAD **não** é herdada.

### 2.5 Assinatura em commit separado (muta o JSON; branch research)

Mecânica correta (padrão da assinatura invalidada, `docs/forensics/2026-12-10-research-baseline-approval.md`): a assinatura muda **somente** dois campos do JSON — `status: proposed → approved` e `approval_reference: "" → <caminho do .md de aprovação>` — mantendo `source_manifest`, `commit`, deltas e `hash_basis` semanticamente idênticos. O `.md` sozinho **não** entrega o manifesto: o JSON está ignorado por `.gitignore:54 (*.json)` e nunca foi trackeado; o commit de assinatura precisa de `git add -f` no JSON.

- [x] 2.5.1 Criar **novo** registro `docs/forensics/2026-12-13-research-baseline-approval.md` (não sobrescrever o registro de 633). Conteúdo mínimo: SHA pré-assinatura, `commit`, contagens, `hash_basis`, evidência 2.3, declaração de que a aprovação cobre exatamente aqueles bytes e não é aceite operacional/live.
- [x] 2.5.2 Mutar o JSON (script curto): carregar, alterar só os dois campos, regravar com `json.dumps(..., indent=2, sort_keys=True) + "\n"` (mesma forma do gerador `:151-154`). Calcular e registrar o SHA **pós-assinatura** no `.md` antes de commitar (mutação determinística).
- [x] 2.5.3 Commit separado, só assinatura (autorização explícita; substituir `<id>` por referência real antes):
      ```powershell
      git -C $WtInt add docs/forensics/2026-12-13-research-baseline-approval.md
      git -C $WtInt add -f docs/research/baselines/2026-12-10-integration-sources.json
      git -C $WtInt commit -m "docs(research): sign baseline proposal (human-approval-2026-12-13-<id>)"
      ```
- [x] 2.5.4 Verificar `git -C $WtInt ls-files docs/research/baselines/` lista o JSON trackeado e que o diff do commit tocou só o `.md` novo + os dois campos do JSON.

### 2.6 Merge da feature research na integração

Hoje a integração está **sem checkout**. Sequência exequível (cada passo com `-C $WtInt`; autorização explícita antes do merge):

- [x] 2.6.1 Confirmar JSONs seguros fora da worktree (cópia externa 1.5 + JSON agora trackeado). Confirmar `$WtInt` limpo.
- [x] 2.6.2 Assumir a integração em `$WtInt` e mergear `--no-ff`:
      ```powershell
      git -C $WtInt switch integration/consolidate-features
      git -C $WtInt merge --no-ff fix/research-baseline-signature -m "merge: research baseline signed (human-approval-2026-12-13-<id>)"
      ```
      A branch research fica temporariamente sem checkout (correto; commits preservados).
- [x] 2.6.3 Confirmar ancestralidade (`git -C $WtInt merge-base --is-ancestor fix/research-baseline-signature integration/consolidate-features`) e rodar gates rápidos pós-merge (research + node/build; global completo roda na Task 4/6 — se rodar aqui, registrar o resultado integral, nunca parcial).

**Critério da Task 2:** correção 2.1 commitada, proposta regenerada aprovada por SHA exato, assinatura separada entregue (`.md` + JSON via `-f`), research mergeado na integração, gates sem failed/errors.

---

## Task 3 — Verificação D1b–D4, salvamento de governança (D5), D1a pós-merge

**Objetivo:** Não reimplementar o que a integração `c4f1161` já contém. Verificar com evidência; só abrir branch `fix/*` para item que **falhar** na verificação.

### 3.1 Verificações sobre a integração pós-Task 2 (HEAD contém `c4f1161`)

- [x] **D1b (G2/economia):** `services/economics_policy.py` — `resolve(symbol, server, account_currency)` com igualdade normalizada exata de server/currency e bloqueio `symbol_not_verified`/mismatch (fail-closed, sem FX aproximado). Testes: `tests/backtest/test_backtest_economics_policy.py` verdes dentro do gate global da Task 2.3.2.
- [x] **D2 (DST-shadow):** `config.py:202` — `DST_SHADOW_FILTERS_ENABLED` default `"false"` (opt-in). Captura só de closed trades sem feed/toast é comportamento de `services/ict/alert_worker.py`/serviços correlatos já na integração (commit `6b6f1f7`); verificar por teste existente nomeado, não por inspeção solta.
- [x] **D3 (open_sig):** `services/ict/alert_worker.py` `intent_inputs(open_sig)` (~`:1364-1369`) trata `open_sig` sem `time` como inacionável/expira sem chamar provider; teste correspondente nomeado e verde.
- [x] **D4 (Drex):** testes `tests/test_drex_*.py` na integração usam chave fake + mocks, sem alteração de produção e sem skips novos (evidência da integração `c4f1161`); confirmar contagem de skipped inalterada no gate global.
- [x] Se qualquer item falhar: criar **uma** branch `fix/<slug>` derivada da integração **em `$WtInt`** (`git -C $WtInt switch -c fix/<slug> integration/consolidate-features`), corrigir com TDD, merge `--no-ff` autorizado, gates. Não abrir as quatro branches preventivamente. **Nao acionado: nenhum item falhou; nenhuma branch de correcao foi necessaria.**

### 3.2 D5 — Salvamento da governança (branch própria, escopo fechado)

Fonte: árvore **suja** da pasta oficial. Destino: branch `docs/governance-adr019-salvage` criada em `$WtInt` a partir da integração pós-Task 2.

- [x] 3.2.1 **Transplantar** o texto da ADR-019 de `$Official\docs\DECISIONS.md` (único lugar onde existe) para o `docs/DECISIONS.md` da integração, **depois** da ADR-018, como seção nova. Não copiar o arquivo WT por cima (ele não tem ADR-017/018).
- [x] 3.2.2 Reconciliar ADR-012: comparar o corpo ADR-012 da WT suja com o da integração (diff por seção); em divergência, registrar a divergência no commit/PR da branch e aplicar a regra vigente (integração prevalece, salvo deliberação contrária registrada). Idem para a seção de governança de branches em `AGENTS.md`: comparar WT (untracked na pasta oficial) com a versão da integração e transplantar somente o que falta, sem apagar regras da integração.
- [x] 3.2.3 Atualizar `docs/STATUS.md` da branch registrando: integração pós-research, ADR-019 transplantada, estado sujo da pasta oficial e ponteiro para a Task 6 (disposição completa). Não declarar checkout oficial concluído.
- [x] 3.2.4 Gates documentais cabíveis verdes, commit e merge `--no-ff` autorizados na integração (em `$WtInt`).

### 3.3 D1a — deadband TP (verificação pós-merge, Task 4)

O deadband (`services/mt5_service.py` `_tp_tolerance()`, `tests/test_server_side_tp.py`) existe **só no zombie** (confirmado: ausente na integração). **Não** criar branch pré-merge para D1a. Após a Task 4: confirmar testes de deadband verdes e ausência da lógica antiga de TP fixo concorrente; se falhar, corrigir em branch `fix/tp-deadband-decision` derivada da integração já mergeada.

**Critério da Task 3:** D1b–D4 verificados por evidência nomeada (ou corrigidos em branch própria), D5 mergeado com ADR-019 transplantada e ADR-001–019 coexistindo, nenhum commit direto na integração.

---

## Task 4 — Merge de `fix/api-zombie-consolidated` (conflitos resolvidos durante o merge)

**Objetivo:** Trazer os 20 commits do zombie para a integração. **Não** há branches pré-merge de remediação (4.2/4.3 do rascunho anterior eram inúteis: resolução prévia não resolve nada). Conflitos se resolvem no merge real, em `$WtInt` com a integração assumida, com autorização explícita.

### 4.1 Re-medir conflitos (no momento da execução, não congelar a lista)

```powershell
git -C $WtInt merge-tree --write-tree --name-only --no-messages integration/consolidate-features fix/api-zombie-consolidated
```

Primeira linha = OID da árvore; demais = arquivos conflitantes; exit 1 esperado havendo conflito. Fotografia 2026-12-13 (sobre `c4f1161`): **9 conflitos** —
`README.md`, `api/main.py`, `run_dashboard.bat`, `services/mt5_service.py`, `services/notification_service.py`, `services/storage/sqlite_store.py`, `stop_dashboard.bat`, `tests/test_ict_vp_storage.py`, `tests/test_sqlite_store.py`.
Além deles, 17 arquivos mudaram dos dois lados desde o merge-base; os 8 auto-mergeados exigem **revisão semântica** (não são conflito textual): `.env.example`, `config.py`, `services/automation_watch.py`, `services/ict/alert_worker.py` (conferir sobreposição entre o guard `open_sig` da integração e as mudanças do zombie — sem duplicar hunks), `src/lib.jsx`, `src/main.jsx`, `tests/test_dema_supertrend_board.py`, `tests/test_server_side_tp.py`.
Se a re-medição mostrar arquivo **fora** dessas listas: parar e consultar o operador antes de resolver.

### 4.2 Resolução `sqlite_store.py` (migrações são chaves de dicionário, não arquivos)

Estado verificado: integração tem chaves 1–17, `SCHEMA_VERSION=17`; zombie tem 1–16 + **18** (DDL de convergência que re-executa DDLs backtest + backfill `alert_keys_seen`), `SCHEMA_VERSION=18`. Não há colisão de número. Resolução obrigatória no merge: manter **1–18 completos** (17 da integração + 18 do zombie) e `SCHEMA_VERSION=18`; conferir idempotência da 18 sobre banco já na 17.

- [x] Testes nomeados verdes sobre: banco novo (fresh), banco na v17 com upgrade, banco na v18: `tests/test_sqlite_store.py`, `tests/test_ict_vp_storage.py` (ambos na lista de conflitos).

### 4.3 Merge principal

- [x] 4.3.1 Em `$WtInt` (integração assumida, limpa), com autorização explícita:
      ```powershell
      git -C $WtInt merge --no-ff fix/api-zombie-consolidated -m "merge: api-zombie-consolidated (20 commits)"
      ```
- [x] 4.3.2 Resolver os 9 conflitos arquivo a arquivo, manualmente (nunca `--ours`/`--theirs` em bloco). Se surgir conflito em `docs/DECISIONS.md`, preservar ADR-001–019 e parar em divergência não coberta por 3.2.2.
- [x] 4.3.3 Revisar semanticamente os 8 auto-mergeados de 4.1.
- [x] 4.3.4 Gates pós-merge **integrais** (comandos separados; PowerShell 5.1 não aceita `&&`):
      ```powershell
      py -3.14 -m pytest -q -m "not live_provider"
      node --test tests/*.test.mjs
      npm run build
      ```
      Critério: 0 failed / 0 errors; contagens de Node/build **observadas** (não 101/459 por decreto). Não existe `tests/test_links.py`; não inventar gate de links — checagem de links, se exigida, é script separado localizado por busca e citado pelo caminho real. `py -3.14` é o launcher correto no Windows (`python -3.14` falha com `Unknown option: -3`).
- [x] 4.3.5 Verificar D1a (Task 3.3).
- [x] 4.3.6 Se gate falhar: **não** declarar concluído. Merge não publicado: ou abortar antes do commit de merge (`git -C $WtInt merge --abort`, só com conflitos por resolver) ou, já mergeado localmente, reverter por decisão registrada do operador. Sem push em nenhum caso sem autorização. **Nao acionado: os gates passaram; nenhum abort/revert foi necessario.**

**Critério da Task 4:** zombie ancestral da integração, 9 conflitos resolvidos com evidência, chaves 1–18/`SCHEMA_VERSION=18` íntegros, gates integrais verdes, D1a verificado.

---

## Task 5 — Manifesto research final (HEAD consolidado) + nova aprovação/assinatura

**Objetivo:** Sobre o HEAD final (research + governança + zombie mergeados), gerar manifesto **aditivo datado**, testar, aprovar por SHA exato distinto, assinar em commit separado. Depende da Task 2.1.2 (`--output` + união no loader); sem ela, esta task é inexequível.

- [x] 5.1 Pré-condições: integração em `$WtInt`, árvore limpa (`status --porcelain --untracked-files=all` vazio; JSONs trackeados da Task 2 não sujam), gates da Task 4 verdes.
- [x] 5.2 Gerar (arquivo **novo**, recusa sobrescrita; não apaga o de 2026-12-10 nem aprovações anteriores):
      ```powershell
      py -3.14 scripts/build_research_baseline.py --repository $WtInt --output docs/research/baselines/2026-12-13-consolidated-sources.json
      ```
      Registrar SHA-256, `commit` (HEAD consolidado), contagens vs predecessor 2026-12-03 (review base `15bb796` — **não** vs proposta de 634), `hash_basis` agregado, `approval_reference=""`. Confirmar que `tests/backtest/test_backtest_economics_policy.py` e `scripts/audit_backtest_economics_history.py` estão em `source_manifest`. Arquivar cópia externa pré-assinatura com SHA.
- [x] 5.3 Gates: research e global (`-m "not live_provider"`, 0F/0E), `node --test tests/*.test.mjs`, `npm run build` (contagens observadas).
- [x] 5.4 Nova aprovação humana explícita **deste SHA** (distinta das anteriores). Sem ela: travar; manifesto permanece proposta não assinada.
- [x] 5.5 Assinatura: novo registro `docs/forensics/2026-12-13-consolidated-baseline-approval.md`; mutar **somente** `status`+`approval_reference` do JSON consolidado (padrão 2.5, SHA pós-assinatura registrado no `.md`); branch própria a partir da integração em `$WtInt`:
      ```powershell
      git -C $WtInt switch -c fix/research-baseline-final-signature integration/consolidate-features
      git -C $WtInt add docs/forensics/2026-12-13-consolidated-baseline-approval.md
      git -C $WtInt add -f docs/research/baselines/2026-12-13-consolidated-sources.json
      git -C $WtInt commit -m "docs(research): sign consolidated baseline (human-approval-2026-12-13-<id>)"
      ```
      (autorização explícita; `<id>` substituído). Merge `--no-ff` autorizado de volta à integração. Nota declarada: o `commit` dentro do JSON refere-se ao HEAD pré-assinatura; a assinatura adiciona só `.md`+JSON (não-`.py`, fora da clausura), logo os hashes de fontes permanecem válidos sobre o HEAD pós-merge — mesmo padrão aceito na assinatura invalidada de 633.

**Critério da Task 5:** manifesto consolidado datado aprovado e assinado, gates verdes, histórico com as assinaturas de 2026-12-10 (Task 2) e consolidada preservadas.

---

## Task 6 — Disposição da árvore oficial, checkout oficial, limpeza e STATUS final

**Objetivo:** Colocar a pasta oficial em `integration/consolidate-features` limpa, remover só o que foi incorporado, e registrar destino de **tudo** (inclusive o que fica preservado fora de escopo).

### 6.1 Disposição da árvore suja oficial (pré-condição bloqueante)

A pasta oficial tem 75 entradas (Task 1.3): 24 modificados, 13 deletados, 38 untracked (inclui `1M Data/`, `AGENTS.md`, `docs/STATUS.md`, `docs/DECISIONS.md`, `docs/ANALISES_ESTRATEGIAS_INDICADORES.md`, evidências AEI, tools). Checkout para a integração só é seguro após disposição **grupo a grupo** decidida pelo operador; referência de destino por grupo:

| Grupo na pasta oficial | Destino nesta consolidação |
|---|---|
| `docs/DECISIONS.md`, `AGENTS.md`, `docs/STATUS.md`, `docs/ANALISES_ESTRATEGIAS_INDICADORES.md` (governança) | Resolvido na Task 3.2 (transplante/reconciliação mergeados). Restante da WT nesses arquivos: descartar/restaurar só com registro, após backup da Task 1.5 conferido. |
| Deletados/modificados de docs (auditorias/planos antigos) | Disposição do operador por arquivo/grupo (commit em branch docs própria **ou** restauração), com backup prévio. Nunca `git add -A`, nunca stash em bloco sem registro de conteúdo. |
| Forensics/evidence novos, `tests/test_aei004_event_study.py`, `tools/aei004_event_study.py` | Branch docs/feat própria ou arquivamento fora do repo, por decisão registrada. Fora do escopo automático desta task. |
| `1M Data/` e demais untracked volumosos | Arquivar fora do repo ou manter fora do índice com registro; nunca commitar por acidente. |

Sem essa disposição completa e árvore limpa, **não** há checkout (6.3).

### 6.2 STATUS final (antes do checkout, em branch própria)

- [x] 6.2.1 Branch `docs/status-final-reconciliation` em `$WtInt` a partir da integração: atualizar `docs/STATUS.md` com HEAD consolidado, ancestralidades, gates observados, tabela de destinos (6.4) e ressalva de que o checkout oficial é o passo seguinte. Commit + merge `--no-ff` autorizados. (Nunca commit direto na integração; nunca editar STATUS pós-checkout fora de branch própria mergeada.)

### 6.3 Ordem de checkout (a ordem importa: JSONs fora da worktree antes de removê-la)

- [x] 6.3.1 Backup refrescado (bundle `--all` verificado + cópias externas dos JSONs de 2026-12-10 e consolidado com SHA conferido vs `git -C $WtInt ls-files`).
- [x] 6.3.2 Confirmar em `$WtInt`: limpo, integração assumida, gates da Task 5 verdes.
- [x] 6.3.3 Ancestralidade:
      ```powershell
      git -C $WtInt merge-base --is-ancestor fix/api-zombie-consolidated integration/consolidate-features
      git -C $WtInt merge-base --is-ancestor fix/research-baseline-signature integration/consolidate-features
      ```
      (exit 0 = ancestral; sem `&&`).
- [x] 6.3.4 Remover a worktree auxiliar (só agora, com JSONs seguros):
      ```powershell
      git -C $Official worktree remove $WtInt
      ```
      A partir daqui a integração está checkout em nenhum lugar.
- [x] 6.3.5 Confirmar pasta oficial limpa após 6.1 e então:
      ```powershell
      git -C $Official switch integration/consolidate-features
      git -C $Official status --porcelain --untracked-files=all
      git -C $Official branch --show-current
      ```
- [x] 6.3.6 Gates finais **na pasta oficial**: global `-m "not live_provider"`, `node --test tests/*.test.mjs`, `npm run build` (contagens observadas registradas no STATUS via branch docs se divergirem).

### 6.4 Destino registrado (20 branches + detached + 12 worktrees)

Remover com `git branch -d` **somente** branches confirmadas ancestrais/mergeadas (autorização explícita; `-d` recusará se não mergeada):

| Item | Destino |
|---|---|
| `fix/api-zombie-consolidated` | mergeado (Task 4) → remover |
| `fix/research-baseline-signature` | mergeado (Task 2.6) → remover |
| `fix/research-baseline-final-signature` | mergeada (Task 5) → remover |
| `docs/governance-adr019-salvage`, `docs/status-final-reconciliation` | mergeadas (Tasks 3.2/6.2) → remover |
| `feat/orb-reversal-backtest-lab` (@ `c4f1161`, ancestral) | absorvida sem merge novo → remover após confirmar ancestralidade |
| `rescue/*` (7) | **preservadas**, snapshots de preservação (ADR-019) |
| `feat/backtest-modular-generico`, `feature/drex-integration-and-fixes`, `feature/dst-shadow-v1`, `feature/forensic-remediation`, `feature/ict-ai-operational-remediation`, `feature/prophet-h4-validation`, `research/historical-offline-g1`, `review/api-zumbi-2026-12-11` | **preservadas, fora de escopo desta limpeza** — destino/merging exigem decisões próprias futuras; registrar dono e motivo no STATUS sem declarar merge |
| Worktree detached `ict-value-profile-diagnostic` @ `f730d01` | **preservada** até decisão própria (não é branch; `-d` não se aplica) |
| Demais 10 worktrees auxiliares | **preservadas**; remoção é decisão separada do operador. Só `$WtInt` é removida (6.3.4) |

Expectativa de estado final **corrigida**: pasta oficial em `integration/consolidate-features` limpa; `main` e `integration/consolidate-features` preservadas; `rescue/*` e branches fora de escopo **permanecem** até decisões próprias — não prometer "só restam 3 branches".

**Critério de conclusão do plano:** pasta oficial na integração com árvore limpa, gates finais verdes nela, ancestralidade confirmada, destinos acima registrados no STATUS, e nenhuma remoção além do autorizado.

---

## Regras de Execução (não negociáveis)

1. **ADR-019:** pasta oficial só em `integration/consolidate-features` ao final; `main` intocável; merges só `--no-ff` na integração a partir de branch própria.
2. **Nenhum commit direto na integração** — inclusive `docs/STATUS.md` final (branch docs + merge).
3. **Uma branch, um checkout.** A integração começa sem checkout; `$WtInt` (nome enganoso) é a worktree de trabalho até a Task 6.3.4. Sempre `git -C <caminho absoluto>`.
4. **`py -3.14` é o launcher correto**; `python -3.14` está errado. Pytest sempre com `-m "not live_provider"`; nunca iniciar MT5/providers/automações/ordens.
5. **Comandos reais:** Node é `node --test tests/*.test.mjs` (não há `npm test`); build é `npm run build`; contagens são observadas, nunca hardcodadas como critério. PowerShell 5.1: comandos separados em linhas (sem `&&`).
6. **Nenhuma falha atual vira baseline aceita.** Gates 0F/0E em cada task; suíte interrompida não é evidência.
7. **JSON ignorado não entra em bundle:** inventariar por árvore, copiar para fora com SHA conferido **antes** de remover worktree ou regenerar (o gerador recusa sobrescrever).
8. **Assinatura research = mutação do JSON** (`status`+`approval_reference`) + novo `.md` de aprovação + `git add -f` no JSON, em commit separado, após aprovação humana do SHA pré-assinatura exato. Aprovação não é herdada entre HEADs. Placeholders como `<id>` devem ser substituídos por referência real antes de qualquer commit.
9. **Manifestos aditivos:** nunca sobrescrever/apagar aprovações ou JSONs assinados anteriores; correções históricas por adendo datado.
10. **Conflitos:** lista re-medida por `merge-tree` na execução (fotografia: 9 arquivos + 8 auto-mergeados para revisão). Arquivo fora da lista = parar e consultar o operador. Nunca `--ours`/`--theirs` em bloco.
11. **Migrações:** chaves 1–18 em `services/storage/sqlite_store.py`, `SCHEMA_VERSION=18`; testar fresh/v17/v18.
12. **Sem `git add -A`**; preservar alterações locais de terceiros; árvore suja oficial só sai por disposição grupo a grupo registrada (6.1).
13. **Nenhuma ação destrutiva (push, merge, commit, checkout, remoção) sem autorização explícita no momento da ação.**
14. **AEI só se escopo mudar.** Este plano não analisa estratégia/indicador.

---

## Histórico de Revisões do Plano

| Data | Versão | Autor | Resumo |
|------|--------|-------|--------|
| 2026-12-12 | 1.0 | Operador + Agente | Plano original: ADR-019, migrations 17+18, D1a/D1b–D5, merge `fix/api-zombie-consolidated`. |
| 2026-12-13 | 2.0 | Agente | Reescrita integral (rascunho defeituoso): adicionava research/ignorados/reaprovação, mas com comandos inexequíveis, assinatura errada, branches redundantes D1–D4/4.2/4.3 e ordem de worktree impossível. Superseded pela 2.1. |
| 2026-12-13 | 2.1 | Agente (esta revisão) | **Correção pós-revisão paralela:** Task 2 ganha a Etapa 2.1 de correção da máquina de manifesto (`tests/backtest` no gerador+loader, script no loader, `--output`, união do consolidado no loader); assinatura reescrita como mutação do JSON com `git add -f` e `.md` novo; D1b–D4 viram verificação sobre `c4f1161`, D5 vira salvamento/transplante da ADR-019 da WT suja, D1a pós-merge; removidas branches pré-merge 4.2/4.3; lista de conflitos re-medida (9 + 8 semânticos) e resolução `sqlite_store` 1–18 detalhada; Task 6 reordenada (disposição da árvore suja → JSONs fora → remover worktree auxiliar → checkout) com destino para as 20 branches, detached e 12 worktrees. Original preservado em `.superpowers/sdd/2026-12-12-consolidation-cleanup/original-plan-2026-12-12.md` (SHA256 `E8E33F872E6F19C66CB15F1A6A9428B0E89B381F98B1CB7033A859215D1A6522`). |

---

## Próximo Passo Imediato

Executar **Task 1** (re-medição + adendo de inventário corrigido + verificação das cópias externas) e reportar ao operador antes de avançar. Nenhuma das Tasks 2–6 está autorizada por este documento.
