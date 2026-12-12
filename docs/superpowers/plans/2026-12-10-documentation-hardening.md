# Documentation Hardening Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Tornar template, guias, histórico, relatório de resíduos e PR body coerentes com o código final da consolidação.

**Architecture:** Portar a governança já revisada e revalidar cada afirmação contra a integração. Documentos históricos recebem banners/addendums; STATUS e evidências finais são escritos somente com dados do HEAD final.

**Tech Stack:** Markdown, `.env.example`, Python stdlib para checks, pytest/Node/Vite para o gate final.

**Spec:** `docs/superpowers/specs/2026-12-10-documentation-hardening-design.md`

## Global Constraints

- Nenhum segredo em `.env*`; comandos e ntfy ficam fail-closed no template.
- Não copiar HEAD, contagens, aprovações ou aceites do checkout principal.
- Não apagar histórico nem reescrever narrativa forense original.
- PR body e STATUS só recebem resultados reais do HEAD final.
- Nenhum commit/merge/push sem confirmação específica do usuário.

## Review Focus

- Template copiado sem edição não abre comandos/ntfy: Task 1.
- Automação documentada corresponde a save/rearm/flat reais: Task 2.
- Menores anteriores também são corrigidos: Task 2.
- Relatório não mistura reconstrução histórica com baseline atual: Task 3.
- Links locais e evidência final não contêm aprovação inventada: Task 4.

---

### Task 1: Template seguro e contratos de configuração

**Files:**
- Modify: `.env.example`
- Create: `.superpowers/sdd/2026-12-10-consolidation-hardening/verify_env.py` (scratch)

**Interfaces:**
- `OPERATIONAL_ALLOW_COMMANDS=false`, `NTFY_ENABLED=false`, `NTFY_TOPIC=`, calendário 168 h e chaves documentadas presentes.

- [ ] **Step 1: Criar checagem RED**
  Parser stdlib de `KEY=VALUE` com asserts de fail-closed, ausência de `OPERATIONAL_API_OWNS_RUNTIME`, `CALENDAR_REFRESH_HOURS=168`, `ICT_AI_CANDIDATE_STATES=armada,na_zona` e 12 chaves anteriormente ausentes.

- [ ] **Step 2: Executar RED**
  Run: `py -3.14 .superpowers/sdd/2026-12-10-consolidation-hardening/verify_env.py`
  Expected: FAIL nos valores inseguros atuais.

- [ ] **Step 3: Corrigir somente o template**
  Aplicar defaults do código, comentários de auto-disable/catch-up/budget e marcação das opções ICT sem consumidor. Não alterar `.env` real.

- [ ] **Step 4: Executar GREEN**
  Run: mesmo parser.
  Expected: PASS.

### Task 2: Portar governança e corrigir guias

**Files:**
- Create: `docs/README.md`, `docs/STATUS.md`, `docs/history/README.md`
- Modify: `docs/DECISIONS.md`, `docs/AUTOMATION_STATES.md`, `docs/OFFICIAL_SOURCE_OF_TRUTH.md`, `docs/IA.md`, `docs/ICT_VALUE_PROFILE_DIAGNOSTIC.md`
- Modify: `README.md`, `QUICK_START.md`
- Move: os 13 documentos previamente classificados para `docs/history/` ou `docs/forensics/`, preservando todo o conteúdo.
- Modify: banners históricos e `docs/README.md` para cobrir os dois menores diferidos.

**Interfaces:**
- `STATUS.md` usa quatro seções e HEAD da integração final.
- `DECISIONS.md` mantém estados `accepted|rejected|pending|superseded`.
- `AUTOMATIONS_CURRENT_STRUCTURE.md` fica classificado como histórico, não guia atual.

- [ ] **Step 1: Criar checagem RED de estrutura/contratos**
  Asserts de arquivos canônicos, oito papéis, save/rearm/flat, IA v2/v3, alertas atuais, trade_history singular, links DECISIONS nos cinco banners e classificação histórica corretta.

- [ ] **Step 2: Executar RED**
  Run: `py -3.14 .superpowers/sdd/2026-12-10-consolidation-hardening/verify_docs.py`
  Expected: arquivos ausentes e contratos antigos.

- [ ] **Step 3: Portar e revalidar**
  Mover os 11 documentos para history e 2 para forensics, atualizar referências, escrever guias contra o código consolidado e incluir os dois menores antes diferidos.

- [ ] **Step 4: Executar GREEN**
  Run: `py -3.14 .superpowers/sdd/2026-12-10-consolidation-hardening/verify_docs.py`
  Expected: PASS.

### Task 3: Reconciliar relatório de resíduos e PR body

**Files:**
- Modify: `docs/forensics/2026-12-10-consolidation-residuals-review.md` por addendum
- Modify: `.superpowers/sdd/2026-12-10-branch-consolidation/pr-body.md` (scratch original; publicar conteúdo final somente no canal escolhido pelo usuário)
- Create: `docs/forensics/2026-12-10-consolidation-hardening-verification.md`

**Interfaces:**
- Relatório distingue baseline histórica 45F+3E, execução atual 46F+3E e resultados posteriores.
- PR body separa pure-merge de hardening posterior e descreve HEAD/testes reais.

- [ ] **Step 1: Escrever addendum de hardening**
  Registrar baseline atual, correções RED→GREEN, deltas corretos 118+41/469/628, aceite shadow novo e refutação da proposta Drex B.

- [ ] **Step 2: Atualizar PR body ao final**
  Corrigir 264→274 (ou valor recalculado), incluir commits posteriores, `intent_inputs` resolvido com guards, checkpoints até step8 e aprovação research separada.

- [ ] **Step 3: Iniciar evidência final**
  Registrar baseline, arquivos, testes por subprojeto, manifesto/aprovações e limites sem inventar aceite.

- [ ] **Step 4: Revisar coerência**
  Confirmar que nenhum texto chama a integração de suite verde antes do gate final.

### Task 4: Links, STATUS final e evidência de entrega

**Files:**
- Modify: `docs/STATUS.md`
- Modify: `docs/forensics/2026-12-10-consolidation-hardening-verification.md`
- Create: `.superpowers/sdd/2026-12-10-consolidation-hardening/verify_all_docs.py` (scratch)

**Interfaces:**
- Checker resolve links Markdown locais, caminhos antigos, banners obrigatórios e template.
- STATUS contém resultados reais do HEAD final e aprovação research quando existir.

- [ ] **Step 1: Executar checks finais**
  Run: `py -3.14 .superpowers/sdd/2026-12-10-consolidation-hardening/verify_all_docs.py` e `git diff --check`
  Expected: links/caminhos válidos e sem whitespace errors.

- [ ] **Step 2: Fechar STATUS e evidência**
  Registrar SHA final, resultados reais de pytest/Node/build, manifesto/aprovação, limites de produção e menores corrigidos.

- [ ] **Step 3: Repetir checks após edição**
  Run: mesmo checker.
  Expected: PASS e nenhuma aprovação humana inventada.

### Task 5: Gate de prontidão documental e operacional

**Files:**
- Review: todos os arquivos alterados pelo hardening.

**Interfaces:**
- Prontidão exige 0 failed/0 errors, Node/build verdes e revisão independente sem Critical/Important aberto.

- [ ] **Step 1: Executar suíte final**
  Run: `py -3.14 -m pytest -q -m "not live_provider"`
  Expected: 0 failed/0 errors; qualquer falha bloqueia merge.

- [ ] **Step 2: Executar Node e build**
  Run: `node --test tests/*.test.mjs` e `npm run build`
  Expected: todos os testes e build passam.

- [ ] **Step 3: Revisão independente**
  Entregar plano/spec/diff/ledger para revisor novo; corrigir Critical/Important em uma passagem TDD e repetir os gates. Menores são registrados, não escondidos.

- [ ] **Step 4: Verificação final do working tree**
  Run: `git diff --check; git status --short`
  Expected: apenas arquivos do hardening e nenhum commit não autorizado.
