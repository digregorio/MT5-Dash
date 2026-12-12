# Research Baseline Remediation Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Restaurar a prova fail-closed de research com `hash_basis` consumido, manifesto aditivo e aprovação humana separada.

**Architecture:** `CodeBaseline` declara a base EOL opcionalmente; `capture_code` classifica todos os bytes. Um helper compartilhado une baselines sem reescrever histórico, e a assinatura ocorre somente após o commit de código final limpo.

**Tech Stack:** Python 3.14 stdlib, dataclasses, pytest, Git read-only até os gates de commit explícitos.

**Spec:** `docs/superpowers/specs/2026-12-10-research-baseline-remediation-design.md`

## Global Constraints

- `hash_basis=""` preserva legado; novos manifests declaram base explícita.
- Arquivo com LF+CRLF no mesmo conteúdo falha quando houver base declarada; arquivo sem quebra é neutro.
- Não editar `2026-12-01.json` nem predecessor; não normalizar bytes ou EOL.
- Manifesto fica por último após G2/DST/código final.
- Geração não é aprovação; assinatura exige SHA de código limpo e commit separado autorizado.
- Nenhum merge/push/commit sem confirmação específica do usuário no momento da ação.

## Review Focus

- Base vazia antiga não pode quebrar testes existentes: Task 1.
- LF/CRLF/misto/neutro precisam de cobertura por arquivo e agregada: Task 1.
- A checagem ocorre antes de concluir a captura, sem leitura tardia escondida: Task 2.
- Fixture e benchmark compartilham a mesma união: Task 3.
- O SHA aprovado deve corresponder à árvore revisada, não a um rascunho anterior: Task 5.

---

### Task 1: Classificador EOL e compatibilidade de `CodeBaseline`

**Files:**
- Create: `services/research/hash_basis.py`
- Modify: `services/research/contracts.py:613-618`
- Create: `tests/research/test_hash_basis.py`

**Interfaces:**
- `classify_file_hash_basis(data: bytes) -> "lf"|"crlf"|"mixed"|"none"`
- `detect_hash_basis(items: dict[str, bytes]) -> "lf"|"crlf"|"mixed"|"none"`
- `CodeBaseline(..., hash_basis: str = "")`.

- [ ] **Step 1: Escrever testes RED**
  Criar `test_file_modes_lf_crlf_mixed_and_neutral`, `test_aggregate_mixed_modes` e `test_legacy_baseline_has_unknown_hash_basis`.

- [ ] **Step 2: Executar RED**
  Run: `py -3.14 -m pytest tests/research/test_hash_basis.py -q`
  Expected: módulo/campo ausentes.

- [ ] **Step 3: Implementar classificador puro e campo default**
  Classificar cada arquivo e agregar sem normalizar bytes. Documentar vazio como legado desconhecido.

- [ ] **Step 4: Executar GREEN**
  Run: `py -3.14 -m pytest tests/research/test_hash_basis.py tests/research/test_contracts.py -q`
  Expected: PASS.

### Task 2: Consumo de `hash_basis` em `capture_code`

**Files:**
- Modify: `services/research/fingerprints.py:173-227`
- Modify: `tests/research/test_hash_basis.py`

**Interfaces:**
- `ResearchError("incompatible_hash_basis", detalhe)` quando base declarada é incompatível.
- `mixed` no mesmo arquivo sempre falha com base declarada; vazio legado é aceito.

- [ ] **Step 1: Escrever testes RED do consumidor**
  Criar `test_capture_rejects_incompatible_hash_basis`, `test_capture_accepts_neutral_file`, `test_capture_rejects_mixed_file` e `test_capture_allows_legacy_unknown_basis`.

- [ ] **Step 2: Executar RED**
  Run: `py -3.14 -m pytest tests/research/test_hash_basis.py -q`
  Expected: captura não valida a base atualmente.

- [ ] **Step 3: Implementar validação no loop de bytes**
  Reutilizar os bytes lidos para hash e classificação; validar todos os arquivos antes de concluir `capture_code`, sem segunda leitura oculta.

- [ ] **Step 4: Executar GREEN**
  Run: `py -3.14 -m pytest tests/research/test_hash_basis.py tests/research/test_fingerprints.py -q`
  Expected: PASS.

### Task 3: Helper compartilhado de manifesto

**Files:**
- Create: `services/research/baseline_manifest.py`
- Modify: `tests/research/runner_fixture.py:21-30`
- Modify: `scripts/benchmark_research.py:14-28`
- Modify: `tests/research/test_hash_basis.py`

**Interfaces:**
- `load_research_baseline(root: Path, *, approval_reference: str) -> CodeBaseline`.
- União opcional de `docs/research/baselines/2026-12-10-integration-sources.json`, sem alterar os arquivos antigos.

- [ ] **Step 1: Escrever teste RED da união**
  Criar `test_shared_loader_unifies_integration_manifest_and_preserves_synthetic_reference`, incluindo os sete caminhos explícitos e o rglob de research.

- [ ] **Step 2: Executar RED**
  Run: `py -3.14 -m pytest tests/research/test_hash_basis.py -q`
  Expected: helper ausente.

- [ ] **Step 3: Implementar helper e migrar consumidores**
  Calcular hashes sobre bytes atuais, unir escopo aditivo e preservar as referências sintéticas exatas de fixture/benchmark.

- [ ] **Step 4: Executar GREEN**
  Run: `py -3.14 -m pytest tests/research/test_hash_basis.py tests/research/test_end_to_end.py -q`
  Expected: testes do helper passam; falhas restantes são apenas o escopo ainda não aprovado.

### Task 4: Gerador de proposta e correção editorial

**Files:**
- Create: `scripts/build_research_baseline.py`
- Modify: `docs/forensics/2026-12-10-consolidation-residuals-review.md` por addendum, sem reescrever a investigação original.
- Create: `docs/research/baselines/2026-12-10-integration-sources.json` somente quando o código final estiver limpo/commitado.

**Interfaces:**
- Proposta com `commit=<SHA real>`, `review_range=15bb796..<SHA real>`, `approval_reference=""`, `hash_basis` detectado e deltas recalculados.

- [ ] **Step 1: Escrever teste RED do gerador**
  Criar `test_manifest_generator_preserves_predecessor_and_records_real_commit_and_deltas` e `test_unsigned_manifest_is_not_production_approval`.

- [ ] **Step 2: Executar RED**
  Run: `py -3.14 -m pytest tests/research/test_hash_basis.py -q`
  Expected: gerador ausente.

- [ ] **Step 3: Implementar gerador aditivo e addendum**
  Recalcular clausura e hashes, verificar predecessor, registrar 118+41/469/628 reais e deixar aprovação vazia. Corrigir o texto editorial por referência/addendum.

- [ ] **Step 4: Executar GREEN**
  Run: `py -3.14 -m pytest tests/research/test_hash_basis.py -q`
  Expected: proposta sem aprovação não é aceita em produção e históricos ficam intactos.

### Task 5: Gate humano de código, manifesto e assinatura

**Files:**
- Modify: `docs/research/baselines/2026-12-10-integration-sources.json` somente metadados de aprovação após revisão.
- Create: `docs/forensics/2026-12-10-research-baseline-approval.md`

**Interfaces:**
- `commit` e `review_range` identificam o código final limpo.
- O commit de assinatura altera somente metadados de aprovação e anexa SHA à evidência append-only.

- [ ] **Step 1: Solicitar confirmação para o commit de código**
  Apresentar diff e testes. Não executar commit sem resposta explícita do usuário.

- [ ] **Step 2: Gerar proposta sobre o commit limpo**
  Executar o gerador e a suíte research para descobrir dependências dinâmicas. Registrar qualquer dependência restante como bloqueio, não removê-la do escopo.

- [ ] **Step 3: Apresentar 118+41 para aprovação humana**
  Fornecer SHA real, lista/diff e `hash_basis`. Aguardar aprovação explícita; não marcar aprovação automaticamente.

- [ ] **Step 4: Assinar em commit separado**
  Após confirmação específica do usuário, preencher somente metadados de aprovação, atualizar helper/evidência e executar a suíte research completa. Se não houver aprovação, marcar o projeto como não pronto para merge e parar.
