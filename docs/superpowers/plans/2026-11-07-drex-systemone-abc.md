# Drex System One — Fases A+B+C Implementation Plan

> **Reconciliação (2026-12-10):** `partially_integrated`. Existem commits correspondentes a D1/D3/D4; os checkboxes originais não são estado atual. Consulte `docs/STATUS.md` e a lacuna de budget Drex antes de reutilizar este plano.

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Fechar os gaps G1–G4 do doc Drex System One: persistir triplos (estado, decisão, desfecho) de toda chamada Drex, introduzir policy engine em código (SETUP_A/SETUP_B/STAND_DOWN) e calibrar as probabilidades reais do Drex contra R realizado.

**Architecture:** O adapter Drex (`services/ai/drex_adapter.py`) passa a carimbar cada chamada com `as_of`/`state_schema_version` e persistir a decisão numa tabela nova `drex_decisions` (SQLite, migration v6). A policy (`services/ai/drex_policy.py`) é função pura `(probabilidades, convicção) → ação` com limiares em `config.py`, consumida pelo scan (aditivo: campo `policy` no item, mesma API). O job de calibração (`services/ai/drex_calibration.py`) cruza decisões `review` com desfechos das ideias (`alvo`/`stop`) e publica Brier/ECE/curva de confiabilidade no kv, exposto no board da corrida.

**Tech Stack:** Python 3.14 (`py -3.14`), FastAPI, SQLite (padrão `sqlite_store.py`), pytest, React/Vite (painel aditivo no AiCommand).

**Spec:** `docs/history/PLANO_DREX_SYSTEMONE.md` (fases D1, D3, D4; ordem A→B→C acordada — policy antes da bateria).

## Global Constraints

- Nada altera comportamento de execução; executor permanece proposal-only (`AUTO_EXECUTION_DISABLED`).
- `py -3.14` para todos os comandos Python; `npm run build` para o frontend.
- Nunca persistir ou expor credenciais (`METATRADER_DASH_AI4_API_KEY`); adapter já não as inclui no state.
- Persistência de decisão é best-effort: falha de log NUNCA quebra a chamada Drex (try/except + log debug).
- Tabela nova só via `_MIGRATIONS` (executescript idempotente, todas as statements `IF NOT EXISTS`).
- Gate de calibração existente (`services/ict/calibration.py`) não é duplicado; relatório Drex é módulo próprio que segue os mesmos princípios (Brier skill, amostra mínima).
- Sem lookahead: `as_of` gravado no instante da chamada; calibração usa só desfechos anteriores ao `created_at` da decisão.

## Review Focus

1. **Falha do SQLite não pode derrubar chamada Drex** — decisão é telemetria; se `insert_drex_decision` lançar, `review_idea`/`query_asset`/`scan_symbol` precisam retornar normalmente. Teste: Task 2, `test_decision_log_failure_is_silent`.
2. **Probabilidades ausentes/malformadas na resposta do Drex** — `answers["verdict"]["probabilities"]` pode faltar ou vir não-numérico; calibração e policy devem tolerar (skip do registro de prob, não crash). Testes: Task 2 (`test_decision_without_probabilities_persists`), Task 4 (`test_policy_with_missing_probabilities`).
3. **Amostra pequena / sem desfecho** — job de calibração com <20 decisões rotuladas deve reportar `ready: false` com motivo, nunca inventar métrica. Teste: Task 6 (`test_calibration_reports_not_ready_below_min_sample`).
4. **Decisões de scan/query não têm idea_id** — não podem entrar na calibração por desfecho (seriam contadas como não rotuladas, não como erro). Teste: Task 6 (`test_calibration_uses_only_review_kind`).
5. **Cache de revisão inválida mascarando desfecho** — decisões `review` com status cached-invalid não devem virar "aguardar acertou"; calibração só usa decisões cuja idea resolveu (`alvo`/`stop`). Teste: Task 6 (já coberto pelo join — assert `resolved_outcome IS NOT NULL`).

---

### Task 1: Tabela `drex_decisions` (migration v6)

**Files:**
- Modify: `services/storage/sqlite_store.py` (`_MIGRATIONS`, métodos da classe)
- Test: `tests/test_drex_decisions.py`

**Interfaces:**
- Produces: `insert_drex_decision(self, decision: dict) -> str` e `list_drex_decisions(self, *, call_kind: Optional[str] = None, limit: int = 5000) -> list[dict]` no `SQLiteStore`. `decision` recebe as chaves `id`(opcional), `symbol`, `timeframe`, `call_kind` ("review"|"query"|"scan"), `state`(dict), `questions`(dict), `answers`(dict|None), `probabilities`(dict|None), `error`(str|None), `latency_ms`(int|None), `request_id`(str|None), `as_of`(str ISO), `state_schema_version`(int), `model`(str|None), `idea_id`(str|None), `verdict`(str|None), `conviction`(str|None).
- Consumes: padrão `_MIGRATIONS`/`_write_many`/`_rows` existente.

- [ ] **Step 1: Write the failing test**

```python
def test_insert_and_list_drex_decision(tmp_path):
    store = SQLiteStore(tmp_path / "ops.sqlite")
    rid = store.insert_drex_decision({
        "symbol": "XAUUSD", "timeframe": "M15", "call_kind": "scan",
        "state": {"symbol": "XAUUSD"}, "questions": {"verdict": {}},
        "answers": {"verdict": {"choice": "comprar"}}, "probabilities": {"verdict": {"comprar": 0.7}},
        "error": None, "latency_ms": 120, "request_id": "req-1", "as_of": "2026-11-07T12:00:00+00:00",
        "state_schema_version": 1, "model": "drex-max-finance", "idea_id": None,
        "verdict": "comprar", "conviction": "alta",
    })
    rows = store.list_drex_decisions(call_kind="scan", limit=10)
    assert len(rows) == 1 and rows[0]["symbol"] == "XAUUSD" and rows[0]["id"] == rid
    assert rows[0]["probabilities"]["verdict"]["comprar"] == 0.7  # JSON round-trip
```

- [ ] **Step 2: Run test to verify it fails**

Run: `py -3.14 -m pytest tests/test_drex_decisions.py -v`
Expected: FAIL (`AttributeError: ... insert_drex_decision`)

- [ ] **Step 3: Implement**

`_MIGRATIONS[6]`: `CREATE TABLE IF NOT EXISTS drex_decisions (id TEXT PRIMARY KEY, idea_id TEXT, symbol TEXT, timeframe TEXT, call_kind TEXT, state TEXT NOT NULL, questions TEXT NOT NULL, answers TEXT, probabilities TEXT, error TEXT, latency_ms INTEGER, request_id TEXT, as_of TEXT NOT NULL, state_schema_version INTEGER NOT NULL DEFAULT 1, model TEXT, verdict TEXT, conviction TEXT, created_at TEXT NOT NULL);` + índices `(symbol, created_at)` e `(call_kind, created_at)`. Serializar dicts com `_dumps`, ler com `_loads`; `created_at` = `_now()`; `id` = UUID4 hex se ausente.

- [ ] **Step 4: Run test to verify it passes**

Run: `py -3.14 -m pytest tests/test_drex_decisions.py -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add services/storage/sqlite_store.py tests/test_drex_decisions.py
git commit -m "feat: drex_decisions table for decision triples"
```

---

### Task 2: Adapter persiste triplos + estado carimbado

**Files:**
- Create: `services/ai/drex_state.py`
- Modify: `services/ai/drex_adapter.py`
- Test: `tests/test_drex_decisions.py` (adicionar)

**Interfaces:**
- Consumes: `insert_drex_decision` (Task 1).
- Produces: `drex_state.STATE_SCHEMA_VERSION = 1`; `drex_state.stamp_state(state: dict) -> dict` (adiciona `as_of` UTC ISO e `state_schema_version`, idempotente). `drex_adapter.review_idea(idea, idea_id: Optional[str] = None)` (parâmetro novo com default — backward compatible); toda resposta de `review_idea`/`query_asset`/`scan_symbol` ganha chaves `idea_id` e `as_of`.

- [ ] **Step 1: Write the failing tests**

```python
def test_review_idea_persists_triple(monkeypatch, tmp_path):
    # store fake + _systemone fake devolvendo answers com probabilities
    # assert: linha em list_drex_decisions(call_kind="review") com idea_id, as_of preenchido,
    #         state_schema_version == 1, probabilities serializadas, verdict/conviction preenchidos
def test_decision_log_failure_is_silent(monkeypatch, tmp_path):
    # insert_drex_decision levanta Exception -> review_idea ainda retorna resultado normal
def test_decision_without_probabilities_persists(monkeypatch, tmp_path):
    # answers sem probabilities -> linha persistida com probabilities=None, sem crash
def test_failure_call_persists_error_row(monkeypatch, tmp_path):
    # _systemone levanta HTTPError -> linha com error preenchido e answers=None
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `py -3.14 -m pytest tests/test_drex_decisions.py -v`
Expected: FAIL (as_of/idea_id ausentes; nenhuma linha persistida)

- [ ] **Step 3: Implement**

Em `drex_adapter.py`: helper privado `_log_decision(store, *, call_kind, symbol, timeframe, idea_id, state, questions, resp=None, error=None, latency_ms=None, request_id=None, verdict=None, conviction=None)` que extrai `answers`/`probabilities` (via novo helper `_extract_probabilities(answers) -> dict | None`, tolerante), monta o payload e chama `insert_drex_decision` dentro de try/except Exception → `logger.debug`. Chamar em `review_idea` (com `idea_id` do parâmetro), `query_asset`, `scan_symbol`, nos caminhos de sucesso E de falha. `_systemone` passa a receber state já carimbado por `stamp_state`. Obter store via `get_store()` lazy (import dentro da função; um único lookup por chamada).

- [ ] **Step 4: Run tests to verify they pass**

Run: `py -3.14 -m pytest tests/test_drex_decisions.py services/test_drex_adapter.py -v` (arquivo existente do adapter, se houver — senão só o primeiro)
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add services/ai/drex_state.py services/ai/drex_adapter.py tests/test_drex_decisions.py
git commit -m "feat: persist drex decision triples with as_of and schema version"
```

---

### Task 3: Policy engine puro

**Files:**
- Create: `services/ai/drex_policy.py`
- Modify: `config.py`
- Test: `tests/test_drex_policy.py`

**Interfaces:**
- Produces: `PolicyThresholds` (dataclass: `setup_a: float = config.DREX_POLICY_SETUP_A`, `setup_b: float = config.DREX_POLICY_SETUP_B`, `min_conviction: float = config.DREX_POLICY_MIN_CONVICTION`); `PolicyResult` (dataclass: `action: str` — "SETUP_A"|"SETUP_B"|"STAND_DOWN", `score: float`, `direction: str|None`, `reasons: list[str]`); `evaluate(dir_probs: dict[str, dict[str, float]], conviction: float, thresholds: PolicyThresholds | None = None) -> PolicyResult`. `dir_probs` chaves "m15"/"h1"/"h4", cada valor `{"comprar": p, "vender": p, "aguardar": p}`.
- Consumes: `config.DREX_POLICY_*` (criados neste task).

- [ ] **Step 1: Write the failing tests**

```python
def test_h4_aguardar_stands_down():            # h4 top = aguardar -> STAND_DOWN
def test_aligned_m15_h4_with_confidence_is_setup_a():
    # h4 comprar .70, m15 comprar .75, h1 comprar .60, conviction 2 -> SETUP_A, score ~= .70*.75
def test_h1_conflict_caps_at_setup_b():        # h1 vender quando h4/m15 comprar -> max SETUP_B
def test_m15_against_h4_stands_down():         # m15 vender, h4 comprar -> STAND_DOWN
def test_low_conviction_caps_at_setup_b():     # conviction 0 -> max SETUP_B
def test_policy_with_missing_probabilities():  # tf ausente -> STAND_DOWN com motivo (sem crash)
def test_thresholds_from_config_are_respected():  # monkeypatch config -> muda ação na fronteira
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `py -3.14 -m pytest tests/test_drex_policy.py -v`
Expected: FAIL (módulo não existe)

- [ ] **Step 3: Implement**

Em `config.py`: `DREX_POLICY_SETUP_A = float(os.getenv("DREX_POLICY_SETUP_A", "0.60"))`, `DREX_POLICY_SETUP_B = float(os.getenv("DREX_POLICY_SETUP_B", "0.45"))`, `DREX_POLICY_MIN_CONVICTION = float(os.getenv("DREX_POLICY_MIN_CONVICTION", "1"))`. Em `drex_policy.py`: `_top(probs) -> (choice, p)` ignora chaves não numéricas; lógica: h4 top "aguardar" ⇒ STAND_DOWN; m15 top != h4 top ⇒ STAND_DOWN; `score = p_h4[d] * p_m15[d]`; h1 top != d ⇒ cap SETUP_B; conviction < min ⇒ cap SETUP_B; score >= setup_a ⇒ SETUP_A; score >= setup_b ⇒ SETUP_B; senão STAND_DOWN. `reasons` sempre lista de strings curtas em pt (ex.: "h1 em conflito: teto SETUP_B").

- [ ] **Step 4: Run tests to verify they pass**

Run: `py -3.14 -m pytest tests/test_drex_policy.py -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add services/ai/drex_policy.py config.py tests/test_drex_policy.py
git commit -m "feat: drex policy engine with per-action thresholds"
```

---

### Task 4: Policy no scan (aditivo, mesma API)

**Files:**
- Modify: `services/ai/drex_adapter.py` (`scan_symbol`)
- Test: `tests/test_drex_policy.py` (adicionar) + teste existente do scan

**Interfaces:**
- Consumes: `drex_policy.evaluate` (Task 3).
- Produces: item de `scan_symbol(...)` ganha chave `policy: {"action", "score", "direction", "reasons"}` quando os 3 TFs têm probabilidades; ordenação dos grupos no endpoint `/api/ict/ai/drex-scan` passa a usar `policy.score` (SETUP_A antes de SETUP_B antes de STAND_DOWN, score desc) mantendo as chaves de grupo existentes (bias H4) — zero mudança de contrato na UI.

- [ ] **Step 1: Write the failing test**

```python
def test_scan_item_carries_policy(monkeypatch):
    # _systemone fake com 3 vereditos alinhados + conviction 2
    # assert result["timeframes"] presente e result["policy"]["action"] in ("SETUP_A","SETUP_B","STAND_DOWN")
```

- [ ] **Step 2: Run test to verify it fails**

Run: `py -3.14 -m pytest tests/test_drex_policy.py -v`
Expected: FAIL (chave `policy` ausente)

- [ ] **Step 3: Implement**

Em `scan_symbol`, após montar `out_tfs` com probabilidades: chamar `evaluate({tf: probs["verdict_<tf>"]...}, conviction)` (probabilidades dos choices de direção; se um TF não tiver probabilidades, passar `{}` e deixar a policy decidir STAND_DOWN com motivo). Anexar `policy` ao retorno. No endpoint `/api/ict/ai/drex-scan` (`api/main.py`), ordenar itens dentro de cada grupo por `(-policy.score, -prob h4)` com fallback para a ordenação atual quando `policy` ausente.

- [ ] **Step 4: Run tests to verify they pass**

Run: `py -3.14 -m pytest tests/test_drex_policy.py tests/test_drex_decisions.py -v` + suíte de scan existente
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add services/ai/drex_adapter.py api/main.py tests/test_drex_policy.py
git commit -m "feat: scan items carry policy action and are ranked by policy score"
```

---

### Task 5: Calibração Brier/ECE contra R realizado

**Files:**
- Create: `services/ai/drex_calibration.py`
- Modify: `api/main.py` (endpoint + injeção no `/api/ict/ai/status`)
- Test: `tests/test_drex_calibration.py`

**Interfaces:**
- Consumes: `SQLiteStore.list_drex_decisions` (Task 1), `store.list_ideas`/`get_idea` (desfechos).
- Produces: `calibrate(store, *, min_sample: int = 20, now: datetime | None = None) -> dict` com `{ready: bool, reason: str|None, sample: int, brier: float|None, ece: float|None, reliability: [{bucket, predicted, observed, n}], by_conviction: {...}, generated_at: str}`; publica em kv `drex_calibration_report`; `POST /api/ict/ai/drex-calibrate` (força reexecução); `/api/ict/ai/status` ganha chave aditiva `drex_calibration` (lê o kv; `None` se vazio).

- [ ] **Step 1: Write the failing tests**

```python
def test_calibration_uses_only_review_kind(store):
    # decisões scan/query são ignoradas; só review com idea que resolveu entra
def test_calibration_brier_matches_hand_computed(store):
    # 2 decisões: p(operar)=.9 desfecho alvo (1.0), p=.2 desfecho stop (0.0)
    # brier = ((.9-1)^2 + (.2-0)^2)/2 == 0.025
def test_calibration_reports_not_ready_below_min_sample(store):
    # 3 decisões rotuladas, min_sample=20 -> ready False com reason
def test_calibration_ignores_unresolved_ideas(store):
    # idea sem outcome não conta na amostra
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `py -3.14 -m pytest tests/test_drex_calibration.py -v`
Expected: FAIL (módulo não existe)

- [ ] **Step 3: Implement**

Join: decisões `call_kind="review"` com `idea_id` ↔ idea do store com `outcome in ("alvo","stop")`; `y = 1.0 if alvo else 0.0`; `p = probabilities["verdict"]["operar"]` (decisão sem essa prob → skip, contabilizado em `skipped`). Brier = média de `(p-y)²`; ECE = Σ n_b/n × |obs_b - pred_b| em 5 buckets igualmente espaçados; `by_conviction` agrupa por `conviction` da decisão. Amostra < min_sample ⇒ `{"ready": False, "reason": "amostra insuficiente (n=X < 20)"}`. Publicar no kv `drex_calibration_report` com `generated_at`.

- [ ] **Step 4: Run tests to verify they pass**

Run: `py -3.14 -m pytest tests/test_drex_calibration.py -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add services/ai/drex_calibration.py api/main.py tests/test_drex_calibration.py
git commit -m "feat: drex calibration report (brier/ece vs realized R)"
```

---

### Task 6: Painel de calibração no board da corrida

**Files:**
- Modify: `src/pages/AiCommand.jsx`
- Test: `npm run build` (sem testes JS no projeto; validação por build + inspeção)

**Interfaces:**
- Consumes: chave `drex_calibration` do `/api/ict/ai/status` (Task 5).

- [ ] **Step 1: Implementar painel aditivo**

No componente de corrida, seção compacta "Calibração Drex": estado (`ready`/reason), Brier, ECE, n, mini-tabela `reliability` (bucket → previsto/observado/n). Renderiza apenas quando `drex_calibration` existir — zero impacto nos braços LLM.

- [ ] **Step 2: Run build to verify it passes**

Run: `npm run build`
Expected: PASS

- [ ] **Step 3: Commit**

```bash
git add src/pages/AiCommand.jsx
git commit -m "feat: drex calibration panel on the race board"
```

---

### Task 7: Suíte completa + verificação final

- [ ] **Step 1: Run full test suite**

Run: `py -3.14 -m pytest -q`
Expected: PASS (todas as suítes, incluindo as 341+ existentes)

- [ ] **Step 2: Run frontend build**

Run: `npm run build`
Expected: PASS

- [ ] **Step 3: Push**

```bash
git push origin feature/drex-integration-and-fixes
```

## Follow-up (fora deste plano)

- **Fase D (bateria atômica)**: novo plano; `DREX_*` de orçamento sobem sem teto (decisão do operador: tokens/liberação de orçamento conforme necessário).
- **Fase E (escada + vetoes + bar deadline)**: novo plano após C validar calibração.
- **Platt scaling**: só se a curva de confiabilidade dobrar; coeficientes versionados em config.
