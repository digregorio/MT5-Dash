# Preparação G4 ORB Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Produzir e verificar o pacote preparatório `orb-g4-preparation-v1` — fixtures adversariais declarativas, manifesto secundário candidato e registros — sem implementar motor limite ou variantes.

**Architecture:** JSON autocontido para os casos e para o manifesto, validado por um único módulo pytest de preparação. Os testes recomputam fórmulas e hashes diretamente dos artefatos, sem criar APIs de produção nem importar código G4 inexistente; AEI-004 e STATUS mantêm o gate humano/independente explícito.

**Tech Stack:** Python 3.14 (`py -3.14`), biblioteca padrão (`json`, `hashlib`, `pathlib`, `math`), pytest ≥8.0.

**Spec:** `docs/superpowers/specs/2026-12-17-orb-g4-preparation-design.md` (`pending_review`); spec herdada `2026-12-12-orb-reversal-backtest-lab-design.md` §§6–7.

## Global Constraints

- Trabalhar na árvore oficial `C:\Users\aland\Metatrader Dash\MT5-Dash`, preservando G1–G3 e toda alteração preexistente.
- `review_status=pending_review` e `implementation_gate=blocked_pending_g4_review`; testes verdes não aprovam microbordas nem liberam código G4.
- Não implementar/importar motor limite ou S1/S2/I1/J1/T1; não executar runs reais, MT5, providers, automação, paper trading ou ordens.
- Seis ativos separados, sem pooling ou `US100`; O1 de absorção permanece `blocked_missing_data`.
- `declared_only`, `calendar_unverified=true`, `documented_costs=[]`, `net=null`, `uncalibrated_bootstrap`, `inference_gate=blocked`, `promoted=[]` permanecem invariantes.
- Fixtures são sintéticas, JSON estrito (sem NaN/Inf), sem caminhos de exports nem P&L real.
- Toda análise fica na AEI-004; não apagar adendos ou razões anteriores. Nenhum commit/push sem confirmação explícita imediata do operador.

## Review Focus

1. **Fixture aparentemente válida mas semanticamente errada:** golden ATR, quartis, FVG/CE e intervalos devem ser recomputados em `test_fixture_semantic_goldens` (Task 1).
2. **Cobertura parcial da matriz:** o conjunto exato de IDs/regras obrigatórias deve falhar se qualquer borda for removida em `test_fixture_pack_schema_and_coverage` (Task 1).
3. **Manifesto aprovado acidentalmente ou autorização herdada:** `test_manifest_freezes_secondary_gate_and_provenance` deve exigir todos os bloqueios e flags negativas (Task 2).
4. **Hash que não detecta edição CRLF/conteúdo:** `test_manifest_text_lf_hashes_match` deve normalizar somente CRLF/CR para LF e recomputar SHA-256 (Task 2).
5. **Documentação transformando preparação em implementação:** `test_manifest_freezes_secondary_gate_and_provenance` cobre o gate legível por máquina; AEI-004/STATUS são confrontados pelo revisor independente, sem teste frágil de procura em prosa (Task 3).

---

### Task 1: Catálogo declarativo de fixtures adversariais

**Files:**
- Create: `tests/orb_research/fixtures/orb_g4_microedges_v1.json`
- Create: `tests/orb_research/test_orb_g4_preparation.py`

**Interfaces:**
- Consumes: regras G4-P1/O1/A1/A2/D1/F1/C1/V1/X1 da spec.
- Produces: `FIXTURE_PACK_PATH`, `load_json(path)`, `case_by_id()` e o catálogo com `schema_version=1`, `fixture_pack_id=orb-g4-microedges-v1`, `protocol_id=orb-g4-preparation-v1`, `review_status=pending_review`, `cases[]`; cada caso tem `id`, `rule`, `description`, `input`, `expected`.

- [ ] **Step 1: Write the failing schema/coverage and semantic golden tests**

Criar o teste com `REQUIRED_CASES` contendo estes IDs exatos:

```text
P1-EARLIEST-INCLUSIVE P1-LATEST-INCLUSIVE P1-TOO-OLD
P1-CONFIRMED-ON-SWEEP P1-TIE-REJECTED P1-MOST-RECENT
P1-GAP-NO-FALLBACK
O1-SWEEP-INCLUSIVE O1-TEN-BAR-OLDEST O1-ELEVEN-BARS-EXCLUDED
O1-DOJI-SKIPPED O1-LAST-OPPOSITE O1-DISPLACEMENT-EXCLUDED O1-GAP-INVALID
A1-WILDER-GOLDEN A1-FIRST-AVAILABLE-0944 A1-WARMUP-0943 A1-GAP
A2-ATR-ZERO A2-NONFINITE A2-RANGE-ZERO A2-BAR-RANGE-ZERO
D1-SHORT-EXACT-ACCEPT D1-SHORT-QUARTILE-REJECT
D1-LONG-EXACT-ACCEPT D1-LONG-QUARTILE-REJECT
D1-BODY-EXACT-ACCEPT D1-BODY-REJECT D1-DOJI-REJECT
F1-BEARISH-GAP-EXACT-ACCEPT F1-BEARISH-EQUAL-REJECT
F1-GAP-BELOW-REJECT F1-BULLISH-GAP-EXACT-ACCEPT
F1-KNOWN-ONLY-THIRD-CLOSE
C1-SELL-EQUAL-FILL C1-BUY-EQUAL-FILL C1-NO-IMPROVEMENT-SELL
C1-GEOMETRY-REJECT
V1-FIFTH-INCLUSIVE V1-SIXTH-EXCLUDED V1-CUTOFF-1029
V1-CUTOFF-1030 V1-GAP
X1-TARGET-PREFILL-CANCELS X1-FILL-SL X1-FILL-SL-TP
X1-FILL-ADVERSE-CANCELS X1-FILL-ADVERSE-SL-WINS X1-ADVERSE-EQUALITY-CONTINUES
X1-TARGET-ONLY-THEN-TP X1-TARGET-ONLY-THEN-SL
X1-TARGET-ONLY-SESSION-CLOSE X1-SENSITIVITY-TP-FIRST
X1-SENSITIVITY-TARGET-FIRST
```

Asserções de schema: IDs únicos e exatamente o conjunto acima; regras cobrem as nove; cada caso tem os cinco campos, descrição não vazia, `input/expected` objetos não vazios; todo número finito; nenhuma string contém `1M Data`, `.csv`, `MT5` ou path absoluto.

Criar também `test_fixture_semantic_goldens`, que recompute sem engine: seed/iteração Wilder; `low+0.25*(high-low)`, `low+0.75*(high-low)` e corpo `>=1.5*ATR`; gaps/zonas/CE bearish/bullish; lista de minutos da validade e precedência/flags X1. Inteiros são exatos e frações usam `math.isclose(abs_tol=1e-12)`.

- [ ] **Step 2: Run tests to verify they fail**

Run: `py -3.14 -m pytest tests/orb_research/test_orb_g4_preparation.py -q`
Expected: ambos os testes FAIL por `FileNotFoundError` do catálogo.

- [ ] **Step 3: Create the fixture pack**

Preencher cada caso com os valores mínimos e expected da spec. Fixar especialmente:

- P1: `s=40`; earliest `p=10`, latest `p=37`; `p=9` fora; `p=38` confirmado no sweep; gap em `s-32..s-1` sempre `invalid/pivot_coverage_gap`, mesmo com pivot antigo.
- O1: sweep inclusivo; `d=20` admite `i=10`, exclui `i=9`; doji é saltado; maior índice oposto vence; `i=d` não participa.
- ATR: TRs `[2]*14` dão seed `2`; TR seguinte `4` dá `15/7`; 09:44 é primeiro ATR e 09:45 primeiro middle; gap e NaN usam os motivos de precedência da spec.
- D1: com `high=112`, `low=100`, short `close=103` e long `close=109` são os quartis exatos; com `ATR=2`, corpo `3` é aceito e `2.99` rejeitado; doji rejeitado.
- FVG bearish: `low[a]=105`, `high[c]=104.8`, ATR `2` dá gap mínimo exato `0.2`, zona `[104.8,105]`, CE `104.9`; bullish espelha com `[100,100.2]`, CE `100.1`.
- C1: toque por igualdade preenche no CE; abertura acima de sell limit não melhora o preço; risco/geometria inválida não preenche.
- V1: conclusão `c=09:50` produz elegíveis 09:51–09:55, não 09:56; 10:29 é o último minuto possível e 10:30 expira; gap é invalidade.
- X1: precedência `SL → extremo adverso estrito → TP não creditado`; igualdade no extremo bruto não cancela; TP-only mantém posição e só sai posteriormente por TP/SL/session close; sensibilidades ficam nomeadas e separadas.

- [ ] **Step 4: Run semantic golden tests**

Run: `py -3.14 -m pytest tests/orb_research/test_orb_g4_preparation.py::test_fixture_semantic_goldens -q`
Expected: PASS após preencher os valores; inteiros exatos e `math.isclose(abs_tol=1e-12)` somente para frações.

- [ ] **Step 5: Run the complete preparation test file**

Run: `py -3.14 -m pytest tests/orb_research/test_orb_g4_preparation.py -q`
Expected: testes de fixtures PASS; nenhum teste de manifesto/registro ainda adicionado.

- [ ] **Step 6: Commit only after explicit confirmation**

Solicitar autorização para commitar somente os dois arquivos da Task 1. Se concedida:

```powershell
git add -- tests/orb_research/fixtures/orb_g4_microedges_v1.json tests/orb_research/test_orb_g4_preparation.py
git commit -m "test(orb): add declarative G4 microedge fixtures"
```

### Task 2: Manifesto secundário candidato e integridade de hashes

**Files:**
- Create: `docs/forensics/evidence/orb-reversal-g4/preparation_manifest.json`
- Modify: `tests/orb_research/test_orb_g4_preparation.py`

**Interfaces:**
- Consumes: spec e fixture pack da Task 1; manifesto G1 `docs/forensics/evidence/orb-reversal-g1/final_manifest.json`.
- Produces: `MANIFEST_PATH`, `text_lf_sha256(path)` e manifesto com entradas `{path,hash_basis="text_lf",sha256}` para spec/fixtures e hash de referência do manifesto G1.

- [ ] **Step 1: Write failing manifest tests**

`test_manifest_freezes_secondary_gate_and_provenance` deve exigir:

```text
schema_version=1
protocol_id=orb-g4-preparation-v1
manifest_stage=secondary_candidate
review_status=pending_review
implementation_gate=blocked_pending_g4_review
approved_by=null
approved_at=null
engine_sequence=[limit_engine,S1,S2,I1,J1,T1]
limit_engine_version=limit_fill_v1
variant_code_implemented=false
real_data_used=false
runtime_authorized=false
temporal_provenance=declared_only
calendar_unverified=true
documented_costs=[]
net=null
bootstrap_status=uncalibrated_bootstrap
inference_gate=blocked
promoted=[]
```

Também exigir os seis ativos existentes, `pooling=false`, ausência de `US100`, O1 `blocked_missing_data`, microbordas G4-P1/O1/A1/A2/D1/F1/C1/V1/X1 e `base_commit=6f693bd9e3ff618964e791370c975f689f00ae42`.

`test_manifest_text_lf_hashes_match` deve normalizar `read_bytes().replace(b"\r\n",b"\n").replace(b"\r",b"\n")`, recomputar SHA-256 e conferir spec, fixtures e manifesto G1. Testar também que uma mutação em memória de um byte muda o digest, sem escrever nos artefatos.

- [ ] **Step 2: Run tests to verify they fail**

Run: `py -3.14 -m pytest tests/orb_research/test_orb_g4_preparation.py -k manifest -q`
Expected: FAIL por manifesto ausente.

- [ ] **Step 3: Create the secondary manifest**

Não modificar o TOML v1 nem o manifesto G1. Registrar `created_at=2026-12-18` (data real de execução; a spec/plano permanecem datados de 2026-12-17), caminhos relativos ao repo, hashes calculados após o conteúdo final da Task 1 e campos de revisão/autorização exatamente como no teste. Não incluir hash do próprio manifesto nem campos voláteis de máquina.

- [ ] **Step 4: Run manifest and fixture tests**

Run: `py -3.14 -m pytest tests/orb_research/test_orb_g4_preparation.py -q`
Expected: todos os testes de fixtures/manifesto PASS.

- [ ] **Step 5: Commit only after explicit confirmation**

Solicitar autorização para commitar manifesto e testes. Se concedida:

```powershell
git add -- docs/forensics/evidence/orb-reversal-g4/preparation_manifest.json tests/orb_research/test_orb_g4_preparation.py
git commit -m "docs(orb): freeze G4 secondary candidate manifest"
```

### Task 3: Registro AEI/STATUS, verificação integral e revisão independente

**Files:**
- Modify: `docs/ANALISES_ESTRATEGIAS_INDICADORES.md` (índice e novo adendo AEI-004 antes de `<a id="aei-005"></a>`)
- Modify: `docs/STATUS.md` (linha ORB vigente e, se necessário, pendência G4)

**Interfaces:**
- Consumes: resultados reais das Tasks 1–2 e comandos executados.
- Produces: registro datado do pacote, decisão `pending_review`, limites e critérios de reabertura; nenhum estado `approved`/`implemented`.

- [ ] **Step 1: Confirm the machine-readable gate before documentation**

Não criar teste de procura de texto em AEI/STATUS: prosa humana não é comportamento executável e esse teste viraria detector de edição intencional. O gate executável já é coberto por `test_manifest_freezes_secondary_gate_and_provenance`; a revisão independente fará a confrontação documental.

Run: `py -3.14 -m pytest tests/orb_research/test_orb_g4_preparation.py::test_manifest_freezes_secondary_gate_and_provenance -q`
Expected: PASS, provando que a documentação será escrita sobre um manifesto ainda bloqueado.

- [ ] **Step 2: Run the pre-documentation regression gate**

Run: `py -3.14 -m pytest tests/orb_research tests/test_backtest_contract.py -q`
Expected: todos os testes PASS; registrar contagem/duração reais, sem presumir os 507 históricos.

Run: `git diff --check`
Expected: exit 0.

- [ ] **Step 3: Update AEI-004 and STATUS**

Adicionar adendo de 2026-12-18 (data real de execução; spec/plano permanecem datados de 2026-12-17) com: hipótese de valor incremental; comparação com G1–G3; alternativa somente documental rejeitada; universo (nenhum, somente fixtures); fontes; regras escolhidas; manifesto/hashes; comandos/resultados reais; revisão e limites; decisão `pending_review`; critérios de reabertura. Atualizar o índice na mesma edição.

Atualizar STATUS para informar pacote preparatório presente e gate bloqueado. Não alterar resultados G3, proveniência, custos ou aceite. Não declarar revisão independente antes de ela ocorrer.

- [ ] **Step 4: Verify registration and full package**

Run: `py -3.14 -m pytest tests/orb_research/test_orb_g4_preparation.py -q`
Expected: PASS.

Run: `git diff --check`
Expected: exit 0.

- [ ] **Step 5: Independent review and remediation**

Solicitar revisor independente READ-ONLY sobre spec, plano, fixtures, manifesto, testes, AEI/STATUS e diff completo. Exigir checagem de: microbordas contra spec herdada, cobertura/valores das fixtures, hashes, ausência de motor/variantes/runs, preservação dos gates e clareza de que aprovação ainda é necessária. Classificar Critical/Important/Minor. Corrigir Critical/Important com evidência, registrar parecer e follow-up/limitações na AEI; não alegar aprovação humana das microbordas.

- [ ] **Step 6: Final verification after review fixes**

Run: `py -3.14 -m pytest tests/orb_research tests/test_backtest_contract.py -q`
Expected: todos os testes PASS; atualizar a contagem na AEI/STATUS se mudar.

Run: `git diff --check; git status --short --branch`
Expected: diff check exit 0; somente arquivos desta preparação modificados/criados; nenhum push.

- [ ] **Step 7: Commit only after explicit confirmation**

Apresentar revisão, testes e arquivos; solicitar autorização para o commit documental/final. Se concedida:

```powershell
git add -- docs/ANALISES_ESTRATEGIAS_INDICADORES.md docs/STATUS.md docs/superpowers/specs/2026-12-17-orb-g4-preparation-design.md docs/superpowers/plans/2026-12-17-orb-g4-preparation.md docs/forensics/evidence/orb-reversal-g4/preparation_manifest.json tests/orb_research/fixtures/orb_g4_microedges_v1.json tests/orb_research/test_orb_g4_preparation.py
git commit -m "docs(orb): prepare G4 protocol for independent review"
```

## Trabalho posterior bloqueado — não faz parte desta execução

Após revisão independente **e aprovação humana explícita** do protocolo, escrever planos separados para: (1) motor `limit_fill_v1` por TDD; (2) S1/S2 com ablações; (3) I1; (4) J1; (5) T1. Nenhum desses itens tem checkbox executável aqui. O1 segue bloqueada, G5 exige tempo independente/calendário/economia/robustez, e `uncalibrated_bootstrap` impede inferência de gate no protocolo vigente.
