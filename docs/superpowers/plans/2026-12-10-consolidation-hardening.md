# Consolidation Hardening Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Sanar todos os resíduos e a documentação da consolidação antes de qualquer merge, com suíte final sem falhas nem erros.

**Architecture:** Quatro subprojetos TDD em ordem de risco/dependência, seguidos de manifesto research e revisão independente. O manifesto e a assinatura são gates humanos separados do código e nunca são usados para esconder regressões.

**Tech Stack:** Python 3.14, pytest, SQLite temporário, Node test runner, Vite, Markdown e Git read-only até autorizações explícitas.

**Spec:** `docs/superpowers/specs/2026-12-10-consolidation-hardening-design.md`

## Global Constraints

- Sem novas features, coletas MT5, providers reais, alterações de buffer ou cola de compatibilidade rejeitada.
- Não inventar taxa, evidência, aprovação ou aceite operacional; não editar históricos/baselines no lugar.
- Todo trabalho ocorre apenas na worktree `integration-consolidate`; checkout principal e branches de origem ficam intactos.
- Nenhum merge/push/commit sem confirmação específica do usuário no momento da ação.
- Falha ou erro bloqueia merge; não converter em skip, filtro ou redução de cobertura.

## Review Focus

- G2 não pode produzir P&L não verificado nem contaminar matriz: `2026-12-10-g2-economics-remediation.md` Tasks 1–6.
- Shadow captura fechamento sem reativar feed/toast: `2026-12-10-dst-shadow-remediation.md` Tasks 1–2.
- `hash_basis` e assinatura protegem a árvore exata revisada: `2026-12-10-research-baseline-remediation.md` Tasks 1–5.
- Template/documentação não reintroduzem configuração insegura: `2026-12-10-documentation-hardening.md` Tasks 1–4.
- A suíte final deve ser executada no HEAD atual, não reconstruída de logs antigos: Tasks 6–7 abaixo.

---

### Task 1: Congelar baseline e registro de defeitos

**Files:**
- Create: `docs/forensics/2026-12-10-consolidation-hardening-baseline.md`
- Create: `.superpowers/sdd/2026-12-10-consolidation-hardening/` (scratch)

**Interfaces:**
- Baseline atual: 46 failed, 2723 passed, 2 skipped, 3 errors.
- Defeitos decompostos: 45 fingerprints, 1 Drex, 3 errors research.

- [ ] **Step 1: Confirmar HEAD/worktree limpa**
  Run: `git rev-parse HEAD; git status --short`
  Expected: `6b6f1f7...` ou HEAD posterior explícito; nenhuma alteração desconhecida.

- [ ] **Step 2: Registrar baseline completa**
  Run: `py -3.14 -m pytest -q -m "not live_provider"` se ainda não houver execução no HEAD atual.
  Expected: mesma classe de falhas; registrar saída real, não usar apenas logs antigos.

- [ ] **Step 3: Escrever registro de escopo**
  Mapear cada falha a G2/DST/research/higiene/documentação e às Tasks dos quatro subplanos. Qualquer item sem tarefa bloqueia a execução até ser adicionado.

### Task 2: Executar remediação G2

**Files:**
- Execute: `docs/superpowers/plans/2026-12-10-g2-economics-remediation.md`

**Interfaces:**
- Produz G2 completo: policy/gate, direcionais, resultado tipado, relatório, matriz e inventário.

- [ ] **Step 1: Executar Tasks 1–5 do subplano G2**
  Cada teste deve ser visto RED antes da implementação e GREEN depois.

- [ ] **Step 2: Executar gate G2**
  Run: `py -3.14 -m pytest tests/backtest tests/test_backtest_matrix.py tests/test_economics_policy.py -q`
  Expected: PASS; nenhuma conversão aproximada ou run contaminado.

- [ ] **Step 3: Registrar evidência e inventário**
  Documentar relatório G2, inventário histórico disponível e qualquer limite de dados.

### Task 3: Executar remediação DST-shadow e intents

**Files:**
- Execute: `docs/superpowers/plans/2026-12-10-dst-shadow-remediation.md`

**Interfaces:**
- Produz captura opened/closed, supressão de feed, guards e Drex hermético.

- [ ] **Step 1: Executar Tasks 1–4 do subplano DST**
  Preservar comportamento live e banco separado.

- [ ] **Step 2: Executar gate DST**
  Run: `py -3.14 -m pytest tests/test_dst_shadow_capture.py tests/test_dst_shadow_worker_capture.py tests/test_dst_intent_inputs.py tests/test_dema_supertrend_board.py tests/test_dst_shadow_filters.py tests/test_ict_ai_cohorts.py -q`
  Expected: PASS.

- [ ] **Step 3: Registrar evidência**
  Confirmar fechamento no shadow sem feed/toast, falha fail-open e Drex sem `.env.ai`.

### Task 4: Implementar consumidor research e helper

**Files:**
- Execute: `docs/superpowers/plans/2026-12-10-research-baseline-remediation.md` Tasks 1–4.

**Interfaces:**
- Produz `hash_basis`, captura validada, helper compartilhado e gerador de proposta.

- [ ] **Step 1: Executar Tasks 1–3**
  RED→GREEN para EOL, captura e helper compartilhado.

- [ ] **Step 2: Implementar gerador e addendum editorial**
  Preparar clausura e corrigir referências 118+41/469/628 sem reescrever histórico.

- [ ] **Step 3: Executar testes research de suporte**
  Run: `py -3.14 -m pytest tests/research/test_hash_basis.py tests/research/test_fingerprints.py tests/research/test_contracts.py -q`
  Expected: PASS; falhas de escopo restantes ficam para o manifesto final, nunca removidas.

### Task 5: Completar documentação e template

**Files:**
- Execute: `docs/superpowers/plans/2026-12-10-documentation-hardening.md` Tasks 1–4.

**Interfaces:**
- Produz template fail-closed, taxonomia, guias reconciliados, relatório e evidência final inicial.

- [ ] **Step 1: Corrigir template e documentação**
  Portar/revalidar histórico, guias, menores e referências sem copiar status cegamente.

- [ ] **Step 2: Atualizar relatório de resíduos e PR body**
  Registrar baseline atual e resultados por subprojeto; não declarar prontidão antes dos gates.

- [ ] **Step 3: Executar checks documentais**
  Run: `py -3.14 .superpowers/sdd/2026-12-10-consolidation-hardening/verify_all_docs.py; git diff --check`
  Expected: PASS.

### Task 6: Commit de código e aprovação research

**Files:**
- Execute: `docs/superpowers/plans/2026-12-10-research-baseline-remediation.md` Task 5.

**Interfaces:**
- `commit=<SHA real do código final>`, `review_range=15bb796..<SHA real>`, assinatura separada.

- [ ] **Step 1: Solicitar autorização para o commit de código**
  Apresentar diff e gates. Se negado, preservar trabalho e parar sem merge.

- [ ] **Step 2: Gerar manifesto sobre o commit limpo**
  Recalcular hashes/clausura e apresentar 118+41, base EOL e diff exato.

- [ ] **Step 3: Solicitar aprovação do manifesto**
  Se não aprovado, o projeto permanece não pronto para merge; nenhum campo é falsificado.

- [ ] **Step 4: Assinar em commit separado**
  Após confirmação específica, alterar somente metadados de aprovação e anexar SHA à evidência append-only.

### Task 7: Gate final e revisão independente

**Files:**
- Modify: `docs/STATUS.md` e `docs/forensics/2026-12-10-consolidation-hardening-verification.md`.
- Execute: `docs/superpowers/plans/2026-12-10-documentation-hardening.md` Task 5.

**Interfaces:**
- Merge só é discutido depois de todos os gates verdes e revisão sem Critical/Important aberto.

- [ ] **Step 1: Executar suíte completa**
  Run: `py -3.14 -m pytest -q -m "not live_provider"`
  Expected: **0 failed/0 errors**. Qualquer falha bloqueia a entrega.

- [ ] **Step 2: Executar Node e build**
  Run: `node --test tests/*.test.mjs` e `npm run build`
  Expected: todos os testes e build passam.

- [ ] **Step 3: Revisar independentemente**
  Entregar plano/spec/diff/ledger e os cinco focos de review. Corrigir Critical/Important com TDD e repetir todos os gates.

- [ ] **Step 4: Fechar evidência e STATUS**
  Registrar resultados reais, HEAD, manifesto/aprovação e limites. Apresentar opções de integração somente depois disso; nenhum merge é executado automaticamente.
