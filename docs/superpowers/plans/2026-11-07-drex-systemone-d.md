# Drex System One — Fase D (bateria atômica) Implementation Plan

> **Reconciliação (2026-12-10):** `partially_integrated`. A bateria tem implementação histórica, mas “orçamento sem teto” não deve ser confundido com enforcement dos budgets globais/por braço. Checkbox não é fonte de estado; consulte `docs/STATUS.md`.

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Substituir o veredito único do Drex por bateria de perguntas atômicas (regime, sweep_quality, displacement, zone_quality, news_risk, session_quality + direções por TF) e liberar o orçamento Drex sem teto.

**Architecture:** O adapter ganha `_battery_questions()` e `review_idea`/`scan_symbol` passam a enviar a bateria em UMA chamada (mesma latência, custo marginal ~zero por pergunta). As respostas atômicas alimentam o policy engine (D3), que ganha vetoes estruturais em código (regime caótico, news_risk alto, qualidades baixas → teto SETUP_B ou STAND_DOWN). O braço Drex do reviewer deixa de consumir o orçamento compartilhado quando `DREX_BUDGET_UNLIMITED=true`.

**Tech Stack:** Python 3.14 (`py -3.14`), pytest, React/Vite (painel DrexScan aditivo).

**Spec:** `docs/history/PLANO_DREX_SYSTEMONE.md` (fase D2 + diretriz do operador: orçamento sem teto).

## Global Constraints

- Mesma chamada `/systemone`, mesmas latências; nenhuma chamada nova por pergunta.
- O veredito `verdict` (operar/aguardar/descartar) permanece no resultado para compatibilidade com a corrida de braços.
- Bateria desligável: `DREX_BATTERY_ENABLED=false` restaura o conjunto de perguntas antigo.
- Persistência (D1) continua best-effort e nunca quebra a chamada.
- `py -3.14` para testes; `npm run build` para o frontend.

## Review Focus

1. Resposta do Drex sem alguma pergunta da bateria (ex.: sem `regime`) → policy avalia com o que tem, sem crash. Teste: Task 3, `test_policy_with_partial_factors`.
2. Bateria desligada em runtime → adapter restaura perguntas antigas e resultado sem fatores. Teste: Task 2, `test_battery_disabled_restores_legacy_questions`.
3. Fatores com valores fora do domínio (score 99, regime desconhecido) → policy ignora/trata sem levantar. Teste: Task 3, `test_policy_ignores_out_of_domain_factors`.
4. Braço Drex com orçamento ilimitado não pode liberar o orçamento dos OUTROS braços LLM. Teste: Task 5, `test_unlimited_drex_budget_does_not_free_llm_budget`.
5. Scan com bateria mantém as chaves de resposta existentes (UI não quebra). Teste: Task 4, `test_scan_battery_keeps_existing_keys`.

---

### Task 1: Config knobs da bateria e orçamento

**Files:**
- Modify: `config.py`
- Test: `tests/test_drex_battery.py`

**Interfaces:**
- Produces: `DREX_BATTERY_ENABLED` (bool, default true), `DREX_BUDGET_UNLIMITED` (bool, default true), `DREX_POLICY_NEWS_RISK_MAX` (float, 0.7), `DREX_POLICY_MIN_SWEEP_QUALITY` (int, 2), `DREX_POLICY_MIN_DISPLACEMENT` (float, 0.4), `DREX_POLICY_MIN_ZONE_QUALITY` (int, 1), `DREX_POLICY_MIN_SESSION_QUALITY` (int, 1).

- [ ] **Step 1: Write the failing test**

```python
def test_drex_battery_config_defaults():
    assert config.DREX_BATTERY_ENABLED is True
    assert config.DREX_BUDGET_UNLIMITED is True
    assert config.DREX_POLICY_NEWS_RISK_MAX == 0.7
    assert config.DREX_POLICY_MIN_SWEEP_QUALITY == 2
    assert config.DREX_POLICY_MIN_DISPLACEMENT == 0.4
    assert config.DREX_POLICY_MIN_ZONE_QUALITY == 1
    assert config.DREX_POLICY_MIN_SESSION_QUALITY == 1
```

- [ ] **Step 2: Run test to verify it fails** — `py -3.14 -m pytest tests/test_drex_battery.py -v` → FAIL (`AttributeError`)

- [ ] **Step 3: Implement** em `config.py` (padrão `os.getenv` existente).

- [ ] **Step 4: Run test to verify it passes** — PASS

- [ ] **Step 5: Commit** — `git commit -m "feat: drex battery and unlimited budget config"`

---

### Task 2: Bateria de perguntas atômicas no adapter

**Files:**
- Modify: `services/ai/drex_adapter.py`
- Test: `tests/test_drex_battery.py`

**Interfaces:**
- Consumes: `config.DREX_BATTERY_ENABLED` (Task 1).
- Produces: `battery_questions() -> dict` (regime/sweep_quality/displacement_strength/zone_quality/news_risk/session_quality — types choice/score coerentes com `_systemone`); `extract_factors(answers) -> dict` (tolerante a perguntas ausentes); `review_idea(idea, idea_id=None)` retorna chaves novas `factors` (dict) quando bateria ligada; `scan_symbol` idem.

- [ ] **Step 1: Write the failing tests**

```python
def test_battery_questions_shape():
    qs = battery_questions()
    assert qs["regime"]["type"] == "choice"
    assert set(qs["regime"]["criteria"]) == {"tendencia", "reversao", "caotico"}
    assert qs["news_risk"]["type"] == "score"

def test_review_idea_with_battery_returns_factors(monkeypatch, tmp_path):
    # _systemone fake devolve answers com verdict + conviction + regime + sweep_quality...
    # assert result["factors"]["regime"] == "tendencia" e result["factors"]["news_risk"] é float
def test_battery_disabled_restores_legacy_questions(monkeypatch, tmp_path):
    # DREX_BATTERY_ENABLED=False -> questions só têm verdict+conviction; result sem "factors"
def test_battery_missing_answer_is_tolerated(monkeypatch, tmp_path):
    # answers sem "regime" -> factors sem regime, status valid, sem crash
```

- [ ] **Step 2: Run to verify FAIL** — `py -3.14 -m pytest tests/test_drex_battery.py -v` → FAIL (`battery_questions` não existe)

- [ ] **Step 3: Implement** em `drex_adapter.py`: `_BATTERY_QUESTIONS` (dict), `battery_questions()`, `extract_factors(answers)`; `review_idea`/`scan_symbol` fundem `**_BATTERY_QUESTIONS` nas questions quando `config.DREX_BATTERY_ENABLED`; `extract_factors` alimenta `factors` no retorno.

- [ ] **Step 4: Run to verify PASS**

- [ ] **Step 5: Commit** — `git commit -m "feat: atomic question battery in drex adapter"`

---

### Task 3: Policy engine consome fatores atômicos

**Files:**
- Modify: `services/ai/drex_policy.py`
- Test: `tests/test_drex_policy.py`

**Interfaces:**
- Consumes: `config.DREX_POLICY_*` (Task 1).
- Produces: `evaluate(dir_probs, conviction, factors: Optional[dict] = None, thresholds=None) -> PolicyResult` — assinatura retrocompatível (factors opcional).

- [ ] **Step 1: Write the failing tests**

```python
def test_chaotic_regime_caps_at_setup_b():      # regime caotico + alinhamento forte -> SETUP_B
def test_high_news_risk_stands_down():          # news_risk 0.9 >= 0.7 -> STAND_DOWN mesmo com SETUP_A
def test_weak_sweep_caps_at_setup_b():          # sweep_quality 1 < 2 -> max SETUP_B
def test_weak_displacement_caps_at_setup_b():   # displacement 0.2 < 0.4 -> max SETUP_B
def test_policy_with_partial_factors():         # só regime presente -> avalia sem crash
def test_policy_ignores_out_of_domain_factors(): # sweep_quality 99, regime "xpto" -> ignora
```

- [ ] **Step 2: Run to verify FAIL** — FAIL (`evaluate() got an unexpected keyword argument 'factors'`)

- [ ] **Step 3: Implement** — `evaluate` ganha `factors=None`; ordem dos vetos: news_risk → STAND_DOWN; caps de teto: regime caótico, sweep/displacement/zone/session abaixo dos mínimos; fatores ausentes ou fora do domínio são ignorados (reasons explicam).

- [ ] **Step 4: Run to verify PASS** (17 testes existentes de policy continuam verdes)

- [ ] **Step 5: Commit** — `git commit -m "feat: policy engine consumes atomic battery factors"`

---

### Task 4: Scan e review alimentam a policy com fatores

**Files:**
- Modify: `services/ai/drex_adapter.py`, `api/main.py`
- Test: `tests/test_drex_battery.py`

**Interfaces:**
- Consumes: `evaluate(..., factors=...)` (Task 3), fatores do retorno (Task 2).
- Produces: `scan_symbol` retorna `policy` calculada COM fatores; `/api/ict/ai/drex-scan` unchanged (payload aditivo); `review_idea` retorna `policy` também (braço Drex da corrida ganha ação da policy).

- [ ] **Step 1: Write the failing tests**

```python
def test_scan_policy_uses_battery_factors(monkeypatch, tmp_path):
    # answers com news_risk 0.9 -> result["policy"]["action"] == "STAND_DOWN"
def test_review_idea_policy_field(monkeypatch, tmp_path):
    # review_idea retorna "policy" com a ação composta
def test_scan_battery_keeps_existing_keys(monkeypatch, tmp_path):
    # chaves antigas intactas: status/symbol/timeframes/conviction/state/latency_ms/request_id/as_of/policy
```

- [ ] **Step 2: Run to verify FAIL**

- [ ] **Step 3: Implement** — adapter passa `factors=extract_factors(answers)` ao `drex_policy.evaluate` em review e scan; review_idea anexa `policy` ao retorno.

- [ ] **Step 4: Run to verify PASS**

- [ ] **Step 5: Commit** — `git commit -m "feat: scan and review feed policy with battery factors"`

---

### Task 5: Orçamento Drex sem teto no reviewer

**Files:**
- Modify: `services/ict/ai_reviewer.py`
- Test: `tests/test_drex_battery.py`

**Interfaces:**
- Consumes: `config.DREX_BUDGET_UNLIMITED` (Task 1).
- Produces: braço `drex-*` não consome `hour_marks` quando `DREX_BUDGET_UNLIMITED` (chamadas Drex não contam contra o teto horário compartilhado); braços LLM continuam contando.

- [ ] **Step 1: Write the failing tests**

```python
def test_unlimited_drex_budget_bypasses_hourly_cap(monkeypatch, with_key):
    # ICT_AI_MAX_PER_HOUR=1; primeira revisão drex ok; segunda drex NÃO vira rate_limited
def test_unlimited_drex_budget_does_not_free_llm_budget(monkeypatch, with_key):
    # após esgotar o teto com braço LLM, revisão LLM continua rate_limited
def test_limited_drex_budget_counts_marks(monkeypatch, with_key):
    # DREX_BUDGET_UNLIMITED=False -> drex volta a consumir hour_marks (comportamento antigo)
```

- [ ] **Step 2: Run to verify FAIL**

- [ ] **Step 3: Implement** — no caminho drex de `review_idea`, `hour_marks.append` só quando `not config.DREX_BUDGET_UNLIMITED`; o check `_hour_slot()` permanece para braços LLM.

- [ ] **Step 4: Run to verify PASS**

- [ ] **Step 5: Commit** — `git commit -m "feat: unlimited drex budget bypasses shared hourly cap"`

---

### Task 6: Painel DrexScan exibe fatores da bateria

**Files:**
- Modify: `src/pages/IctAlerts.jsx`
- Test: `npm run build`

**Interfaces:**
- Consumes: `policy` e `factors` no item do scan (Tasks 2/4).

- [ ] **Step 1: Implement** — card do ativo no `DrexScan` mostra badges dos fatores (regime, sweep, displacement, news_risk) quando presentes; painel da policy mostra reasons.

- [ ] **Step 2: Run `npm run build`** → PASS

- [ ] **Step 3: Commit** — `git commit -m "feat: drex scan panel shows atomic battery factors"`

---

### Task 7: Suíte completa + push

- [ ] **Step 1:** `py -3.14 -m pytest -q` → PASS (smoke externo pode falhar por 503 do provedor — anotar)
- [ ] **Step 2:** `npm run build` → PASS
- [ ] **Step 3:** `git push origin feature/drex-integration-and-fixes`
