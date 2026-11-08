# DEMA Supertrend — Drex como filtro de risco (GO/NO-GO) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Drex avalia APENAS risco de mercado (news, regime, volatilidade) como filtro binário GO/NO-GO sobre o sinal mecânico DEMA Supertrend — não gera nem confirma o sinal.

**Architecture:** Bateria Drex específica para DEMA (3 perguntas de risco, sem conceitos ICT), policy `evaluate_risk_gate()` que retorna GO/NO-GO, integrada no `alert_worker._dema_supertrend_alerts()` como veto pré-alerta.

**Tech Stack:** Python 3.14, pytest, urllib (adapter Drex existente).

**Spec:** Decisão do operador — abordagem 1 (filtro de risco puro) da discussão de reavaliação do papel do Drex.

## Global Constraints

- Sinal mecânico DEMA Supertrend é a decisão PRIMÁRIA; Drex é apenas veto de risco.
- Bateria DEMA usa apenas 3 perguntas: news_risk, regime, volatility_state. Conceitos ICT (sweep_quality, zone_quality, displacement) NÃO fazem parte.
- Desligável: `DST_DREX_RISK_GATE=false` restaura comportamento atual (alerta sem filtro).
- Falha Drex → GO (fail-open: é melhor alertar sem filtro do que perder o sinal).

## Review Focus

1. Drex fora/falhando → GO (fail-open), sinal alerta normalmente. Teste: Task 3.
2. Bateria DEMA reutiliza news_risk/regime do battery principal sem duplicar definições. Teste: Task 1.
3. Risk gate não afeta a policy ICT (são funções separadas). Teste: Task 2.

---

### Task 1: Bateria DEMA específica (3 perguntas de risco)

**Files:**
- Modify: `services/ai/drex_adapter.py`
- Test: `tests/test_drex_battery.py`

**Interfaces:**
- Produces: `dst_battery_questions() -> dict` (news_risk, regime, volatility_state); `dst_extract_factors(answers) -> dict`.

- [ ] **Step 1: Write the failing test**

```python
def test_dst_battery_questions_shape():
    qs = dst_battery_questions()
    assert set(qs.keys()) == {"news_risk", "regime", "volatility_state"}
    assert qs["news_risk"]["type"] == "score"
    assert qs["regime"]["type"] == "choice"
    assert qs["volatility_state"]["type"] == "score"
```

- [ ] **Step 2: Run to verify FAIL**

- [ ] **Step 3: Implement** — `_DST_BATTERY_QUESTIONS` reutiliza news_risk/regime do battery principal + adiciona volatility_state.

- [ ] **Step 4: Run to verify PASS**

- [ ] **Step 5: Commit**

---

### Task 2: Risk gate policy (GO/NO-GO)

**Files:**
- Modify: `services/ai/drex_policy.py`
- Test: `tests/test_drex_policy.py`

**Interfaces:**
- Produces: `evaluate_risk_gate(factors: dict, thresholds=None) -> PolicyResult` — retorna GO ou NO-GO (mapeado para SETUP_A/STAND_DOWN para reuso da UI).

- [ ] **Step 1: Write the failing tests**

```python
def test_risk_gate_go_when_all_clear():
    result = evaluate_risk_gate({"news_risk": 0.1, "regime": "tendencia", "volatility_state": 2})
    assert result.action == "SETUP_A"  # GO

def test_risk_gate_no_go_on_news():
    result = evaluate_risk_gate({"news_risk": 0.9, "regime": "tendencia"})
    assert result.action == "STAND_DOWN"  # NO-GO

def test_risk_gate_no_go_on_chaotic():
    result = evaluate_risk_gate({"news_risk": 0.1, "regime": "caotico"})
    assert result.action == "STAND_DOWN"

def test_risk_gate_no_go_on_extreme_volatility():
    result = evaluate_risk_gate({"news_risk": 0.1, "regime": "tendencia", "volatility_state": 3})
    assert result.action == "STAND_DOWN"

def test_risk_gate_missing_factors_still_go():
    result = evaluate_risk_gate({})
    assert result.action == "SETUP_A"  # fail-open: sem dados = GO
```

- [ ] **Step 2: Run to verify FAIL**

- [ ] **Step 3: Implement** — função pura, não usa `evaluate()` (são gates diferentes).

- [ ] **Step 4: Run to verify PASS**

- [ ] **Step 5: Commit**

---

### Task 3: Integrar risk gate no alert worker

**Files:**
- Modify: `services/ict/alert_worker.py`
- Modify: `config.py`
- Test: `tests/test_drex_battery.py`

**Interfaces:**
- Consumes: `dst_battery_questions()` (Task 1), `evaluate_risk_gate()` (Task 2), `config.DST_DREX_RISK_GATE`.
- Produces: `_dema_supertrend_alerts()` chama Drex com a bateria DEMA ANTES de alertar; se NO-GO, log mas não toast.

- [ ] **Step 1: Write the failing test**

```python
def test_drex_risk_gate_blocks_dst_alert(monkeypatch, tmp_path):
    # Drex responde news_risk 0.9 -> NO-GO -> alerta NÃO dispara
def test_drex_risk_gate_allows_dst_alert(monkeypatch, tmp_path):
    # Drex responde news_risk 0.1 -> GO -> alerta dispara
def test_drex_failure_fails_open(monkeypatch, tmp_path):
    # Drex _systemone levanta -> GO (fail-open) -> alerta dispara
def test_drex_risk_gate_disabled_bypasses(monkeypatch, tmp_path):
    # DST_DREX_RISK_GATE=False -> alerta dispara sem chamar Drex
```

- [ ] **Step 2: Run to verify FAIL**

- [ ] **Step 3: Implement** — em `_dema_supertrend_alerts()`: após detectar sinal armado, chamar `drex_adapter._systemone` com `dst_battery_questions()`, extrair fatores, `evaluate_risk_gate()`. Se NO-GO → log e return. Se GO → alertar normalmente. `config.DST_DREX_RISK_GATE = os.getenv("DST_DREX_RISK_GATE", "true").lower() == "true"`.

- [ ] **Step 4: Run to verify PASS**

- [ ] **Step 5: Commit**

---

### Task 4: Suíte completa + push

- [ ] **Step 1:** `py -3.14 -m pytest -q` → PASS
- [ ] **Step 2:** `npm run build` → PASS
- [ ] **Step 3:** `git push origin feature/drex-integration-and-fixes`
