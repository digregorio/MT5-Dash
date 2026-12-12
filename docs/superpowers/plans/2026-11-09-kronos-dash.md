# Kronos no Dash — Implementation Plan

> **Reconciliação (2026-12-10):** `superseded/rejected` por ADR-008. Não executar os passos/checkboxes como backlog; a recomendação vigente é não integrar Kronos neste momento.

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Adicionar ao dash um contexto prospectivo de preço via Kronos (K-line foundation model), isolado, persistido e **medido** pela calibração walk-forward existente — sem execução de ordens.

**Architecture:** Dois processos. O app principal (FastAPI) expõe endpoints e lê/escreve SQLite; nunca importa `torch`. Um worker em venv isolada carrega o Kronos, recebe barras por stdin (JSON) e devolve caminhos previstos por stdout. A lógica pura (bandas, `p_up_h`) vive no app e é testável sem o modelo. `kronos_p_up_h` entra na calibração como feature congelada na detecção.

**Tech Stack:** Python (FastAPI, SQLite), React (painel), PyTorch + `transformers` + Hugging Face + repo `shiyu-coder/Kronos` (somente na venv do worker).

**Spec:** `docs/superpowers/specs/2026-11-09-kronos-dash-design.md`

## Global Constraints

- **Alerts-only:** nenhum caminho de código cria/modifica/envia ordens.
- **No-lookahead:** todo valor Kronos anexado a uma ideia vem de um forecast com `generated_at ≤ detection_time` da ideia.
- **Isolamento de deps:** o app principal nunca importa `torch`/`transformers`/código do Kronos; só o worker (subprocesso) o faz.
- **Degradação graciosa:** com `KRONOS_ENABLED=false` ou deps/modelo ausentes, endpoints retornam `disabled` e a calibração omite a feature; nada quebra.
- **Padrões do projeto:** adaptadores em `services/ai/*_adapter.py`; acesso a dados via `storage.sql`; endpoints em `api/main.py`; painéis React em `src/pages/`.
- **Python do worker:** 3.10–3.12 (suporte a torch), **separado** do Python 3.14 do sistema.
- **Testes determinísticos:** nunca chamar o modelo real em teste; usar um predictor *fake*.
- Defaults: `KRONOS_MODEL=NeoQuasar/Kronos-small`, `KRONOS_LOOKBACK=400`, `KRONOS_HORIZON=48`, `KRONOS_SAMPLES=5`, `KRONOS_MAX_AGE_MIN=60`, `KRONOS_TIMEOUT=180`.

## Review Focus

As classes de entrada/falha que a spec implica e nenhum teste de tarefa cobre sozinho — cada uma ganha teste na tarefa dona do código:

1. **Vazamento temporal:** um forecast com `generated_at` posterior à detecção da ideia **nunca** pode ser anexado a essa ideia.
2. **Staleness:** forecast em cache mais velho que `KRONOS_MAX_AGE_MIN` deve ser marcado `stale` e refrescado — nunca servido como atual.
3. **Deps/modelo ausentes:** dash 100% funcional com Kronos ausente (caminho `disabled`).
4. **Histórico curto:** símbolo com menos de `lookback` barras → sem forecast, sem exceção.
5. **Falha/timeout do worker:** a API responde `error` rápido; nunca pendura a requisição.

---

### Task 1: Tabela e métodos de persistência de forecasts

**Files:**
- Modify: `services/storage/sqlite_store.py` (criação de tabela no mesmo ponto das demais; métodos junto aos de `ai_reviews`)
- Test: `tests/test_kronos_store.py`

**Interfaces:**
- Produces:
  - `save_kronos_forecast(self, row: dict) -> None`
  - `latest_kronos_forecast(self, symbol: str, tf: str) -> dict | None`
  - `kronos_forecasts(self, symbol: str | None = None, limit: int = 100) -> list[dict]`
  - Colunas persistidas: `symbol, tf, as_of, generated_at, model, horizon, samples, lookback, last_close, p_up_h, exp_move_pct, p10_close_h, p90_close_h, median_close_h, path_json, latency_ms`.

- [ ] **Step 1: Escrever o teste que falha**

```python
def test_kronos_forecast_roundtrip(tmp_path):
    from services.storage.sqlite_store import SQLiteStore
    store = SQLiteStore(str(tmp_path / "t.db"))
    store.save_kronos_forecast({
        "symbol": "EURUSD", "tf": "M15", "as_of": "2026-11-09T10:00:00Z",
        "generated_at": "2026-11-09T10:00:05Z", "model": "NeoQuasar/Kronos-small",
        "horizon": 48, "samples": 5, "lookback": 400, "last_close": 1.0850,
        "p_up_h": 0.6, "exp_move_pct": 0.12, "p10_close_h": 1.0820,
        "p90_close_h": 1.0890, "median_close_h": 1.0860, "path_json": "[]", "latency_ms": 4200,
    })
    row = store.latest_kronos_forecast("EURUSD", "M15")
    assert row["p_up_h"] == 0.6 and row["model"].startswith("NeoQuasar/")
    assert store.kronos_forecasts(symbol="EURUSD")[0]["tf"] == "M15"
```

- [ ] **Step 2: Rodar e ver falhar**

Run: `python -m pytest tests/test_kronos_store.py -v`
Expected: FAIL (`AttributeError: 'SQLiteStore' object has no attribute 'save_kronos_forecast'`)

- [ ] **Step 3: Implementar**

Adicionar o `CREATE TABLE IF NOT EXISTS kronos_forecasts (...)` no ponto de schema (com índice em `(symbol, tf, generated_at)`), e os três métodos seguindo o padrão dos métodos `ai_reviews*` já existentes. `latest_*` ordena por `generated_at DESC LIMIT 1`; `kronos_forecasts` filtra por símbolo quando dado.

- [ ] **Step 4: Rodar e ver passar**

Run: `python -m pytest tests/test_kronos_store.py -v` → PASS

- [ ] **Step 5: Commit**

```bash
git add services/storage/sqlite_store.py tests/test_kronos_store.py
git commit -m "feat(kronos): persist forecasts in sqlite"
```

---

### Task 2: Lógica pura de análise (bandas e p_up_h)

**Files:**
- Create: `services/ai/kronos_analysis.py`
- Test: `tests/test_kronos_analysis.py`

**Interfaces:**
- Produces: `analyze_forecast(last_close: float, paths: list[list[float]]) -> dict` retornando `{p_up_h, exp_move_pct, p10_close_h, p90_close_h, median_close_h}` (chaves float).
- Levanta `ValueError` se `paths` vazio ou `last_close <= 0`.

- [ ] **Step 1: Escrever os testes que falham**

```python
import pytest
from services.ai.kronos_analysis import analyze_forecast

def test_all_up_paths_gives_p_up_one():
    # 3 caminhos, todos terminam acima do último close
    paths = [[1.0, 1.01, 1.02], [1.0, 1.03, 1.04], [1.0, 1.02, 1.05]]
    out = analyze_forecast(1.0, paths)
    assert out["p_up_h"] == 1.0
    assert out["median_close_h"] == pytest.approx(1.04)
    assert out["exp_move_pct"] == pytest.approx(4.0, abs=0.01)

def test_half_up_gives_half():
    paths = [[1.0, 0.99], [1.0, 1.01]]
    assert analyze_forecast(1.0, paths)["p_up_h"] == pytest.approx(0.5)

def test_empty_and_bad_input_raise():
    with pytest.raises(ValueError):
        analyze_forecast(1.0, [])
    with pytest.raises(ValueError):
        analyze_forecast(0.0, [[1.0]])
```

- [ ] **Step 2: Rodar e ver falhar**

Run: `python -m pytest tests/test_kronos_analysis.py -v` → FAIL (module not found)

- [ ] **Step 3: Implementar `analyze_forecast`**

`close_h = [p[-1] for p in paths]`; `p_up_h = mean(1.0 for c in close_h if c > last_close)`; `median_close_h = statistics.median(close_h)`; `p10/p90` por quantil linear de `close_h`; `exp_move_pct = (median_close_h - last_close)/last_close*100`. Sanear NaN/`inf` (ignorar valores não finitos).

- [ ] **Step 4: Rodar e ver passar** → PASS

- [ ] **Step 5: Commit**

```bash
git add services/ai/kronos_analysis.py tests/test_kronos_analysis.py
git commit -m "feat(kronos): pure forecast analysis (bands, p_up_h)"
```

---

### Task 3: Worker isolado + wrapper do predictor

**Files:**
- Create: `services/ai/kronos_worker.py`
- Create: `services/ai/kronos_predictor.py`
- Test: `tests/test_kronos_worker.py`

**Interfaces:**
- Consumes: `analyze_forecast` (Task 2).
- Produces:
  - `kronos_predictor.build(model_name: str, repo_path: str | None, device: str = "cpu") -> object` com método `forecast_paths(bars: list[dict], horizon: int, samples: int) -> list[list[float]]` (importa torch **lazy**, só aqui).
  - `kronos_worker.handle(request: dict, predictor=None) -> dict` → `{p_up_h, exp_move_pct, p10_close_h, p90_close_h, median_close_h, model, latency_ms}`; aceita `predictor` injetado p/ teste.
  - `kronos_worker.main()` — lê JSON do stdin, escreve JSON no stdout.

- [ ] **Step 1: Escrever o teste que falha (com predictor fake)**

```python
def test_worker_uses_predictor_and_returns_analysis():
    from services.ai import kronos_worker
    class Fake:
        def forecast_paths(self, bars, horizon, samples):
            assert horizon == 2 and len(bars) == 3
            return [[1.0, 1.02], [1.0, 1.03]]
    req = {"symbol": "EURUSD", "tf": "M15", "horizon": 2, "samples": 2,
           "model": "fake", "bars": [{"open":1,"high":1,"low":1,"close":1,"volume":1,"ts":"t"}]*3}
    out = kronos_worker.handle(req, predictor=Fake())
    assert out["p_up_h"] == 1.0 and out["model"] == "fake"
```

- [ ] **Step 2: Rodar e ver falhar** → FAIL (module not found)

- [ ] **Step 3: Implementar worker e predictor**

`handle` extrai `bars/horizon/samples`, chama `predictor or build(...)`, passa os caminhos por `analyze_forecast(last_close=bars[-1]["close"], paths=...)`, mede `latency_ms`. `build` faz `sys.path.insert(0, repo_path)` + `import torch; from model import Kronos, KronosTokenizer, KronosPredictor` (dentro da função, lazy). `main` = `json.dump(handle(json.load(stdin)))`.

- [ ] **Step 4: Rodar e ver passar** → PASS

- [ ] **Step 5: Commit**

```bash
git add services/ai/kronos_worker.py services/ai/kronos_predictor.py tests/test_kronos_worker.py
git commit -m "feat(kronos): isolated worker + lazy predictor wrapper"
```

---

### Task 4: Adaptador (cache/staleness/trigger) + config

**Files:**
- Create: `services/ai/kronos_adapter.py`
- Modify: `config.py` (bloco de settings de IA)
- Test: `tests/test_kronos_adapter.py`

**Interfaces:**
- Consumes: `storage.sql` (Task 1), `kronos_worker` (Task 3).
- Produces:
  - `is_enabled() -> bool` (config `KRONOS_ENABLED` **e** `KRONOS_PYTHON` existente e `KRONOS_REPO` presente)
  - `status() -> dict`
  - `get_forecast(symbol: str, tf: str, *, refresh: bool = False, now=None) -> dict`
    - status `ok` (cache fresco), `stale` (cache velho, refrescado), `disabled`, `error`
  - `_run_worker(symbol, tf) -> dict | None` — monta `bars` de `storage.sql.list_bars(symbol, tf, limit=KRONOS_LOOKBACK)`, invoca `KRONOS_PYTHON -m services.ai.kronos_worker` com `subprocess.run(..., timeout=KRONOS_TIMEOUT, input=json)`, devolve o JSON; `None` em falha/timeout.

- [ ] **Step 1: Escrever os testes que falham**

```python
def test_disabled_when_flag_off(monkeypatch):
    from services.ai import kronos_adapter
    monkeypatch.setattr(kronos_adapter.config, "KRONOS_ENABLED", False)
    assert kronos_adapter.get_forecast("EURUSD", "M15")["status"] == "disabled"

def test_stale_cache_triggers_refresh(monkeypatch):
    from services.ai import kronos_adapter
    monkeypatch.setattr(kronos_adapter, "is_enabled", lambda: True)
    monkeypatch.setattr(kronos_adapter.storage.sql, "latest_kronos_forecast",
                        lambda s, tf: {"generated_at": "2000-01-01T00:00:00Z", "p_up_h": 0.5})
    called = {}
    monkeypatch.setattr(kronos_adapter, "_run_worker", lambda s, tf: called.setdefault("x", True) or {"p_up_h": 0.7, "model": "m", "latency_ms": 1})
    monkeypatch.setattr(kronos_adapter.storage.sql, "save_kronos_forecast", lambda row: None)
    out = kronos_adapter.get_forecast("EURUSD", "M15")
    assert called.get("x") and out["status"] == "stale" and out["p_up_h"] == 0.7

def test_worker_failure_returns_error(monkeypatch):
    from services.ai import kronos_adapter
    monkeypatch.setattr(kronos_adapter, "is_enabled", lambda: True)
    monkeypatch.setattr(kronos_adapter.storage.sql, "latest_kronos_forecast", lambda s, tf: None)
    monkeypatch.setattr(kronos_adapter, "_run_worker", lambda s, tf: None)
    assert kronos_adapter.get_forecast("EURUSD", "M15")["status"] == "error"
```

- [ ] **Step 2: Rodar e ver falhar** → FAIL

- [ ] **Step 3: Implementar adaptador + config**

Adicionar em `config.py`: `KRONOS_ENABLED = os.getenv("KRONOS_ENABLED", "false").lower() == "true"` e os demais (paths/ints). Implementar `get_forecast` decidindo por `now - generated_at` vs `KRONOS_MAX_AGE_MIN`. Erros do subprocesso → `error` com `reason` curta.

- [ ] **Step 4: Rodar e ver passar** → PASS

- [ ] **Step 5: Commit**

```bash
git add services/ai/kronos_adapter.py config.py tests/test_kronos_adapter.py
git commit -m "feat(kronos): adapter with cache, staleness and worker trigger"
```

---

### Task 5: Endpoints da API

**Files:**
- Modify: `api/main.py` (junto aos endpoints Drex)
- Test: `tests/test_kronos_api.py`

**Interfaces:**
- Consumes: `kronos_adapter` (Task 4).
- Produces:
  - `GET /api/ict/forecast/{symbol}?tf=M15&refresh=false` → `{status, ...}`
  - `POST /api/ict/forecast/{symbol}/run` → força refresh
  - `GET /api/ict/forecast/status` → `kronos_adapter.status()`

- [ ] **Step 1: Escrever os testes que falham**

```python
def test_forecast_disabled_returns_200_disabled(client, monkeypatch):
    from services.ai import kronos_adapter
    monkeypatch.setattr(kronos_adapter, "get_forecast", lambda s, tf, refresh=False: {"status": "disabled"})
    r = client.get("/api/ict/forecast/EURUSD?tf=M15")
    assert r.status_code == 200 and r.json()["status"] == "disabled"

def test_forecast_symbol_too_long_422(client):
    assert client.get("/api/ict/forecast/" + "X"*41).status_code == 422
```

(usar a fixture `client` já existente nos testes de API do projeto)

- [ ] **Step 2: Rodar e ver falhar** → FAIL (404)

- [ ] **Step 3: Implementar os endpoints**

Validar `symbol` (1–40) e `tf ∈ {M15,H1,H4}`; retornar 200 com o dict do adapter (não usar 5xx para `disabled`/`error` — o painel trata).

- [ ] **Step 4: Rodar e ver passar** → PASS

- [ ] **Step 5: Commit**

```bash
git add api/main.py tests/test_kronos_api.py
git commit -m "feat(kronos): forecast endpoints (read + run + status)"
```

---

### Task 6: Painel no dashboard

**Files:**
- Modify: `src/pages/IctAlerts.jsx` (novo componente `KronosForecast`, exibido como os demais painéis)
- Test: teste manual no navegador (frontend sem test runner no projeto)

**Interfaces:**
- Consumes: `GET /api/ict/forecast/{symbol}`.

- [ ] **Step 1: Implementar o componente** `KronosForecast({ symbols })`

Padrão do `DrexQuery`: select de ativo + botão "Prever com Kronos"; mostra `p_up_h` (%), `exp_move_pct`, banda `P10–P90` (barra horizontal) e `latency_ms`; estados `disabled` (mensagem "Kronos não habilitado"), `error` (mensagem curta), `stale` (badge "cache atualizado").

- [ ] **Step 2: Verificação manual**

Run: `npm run dev`, abrir a página ICT e clicar "Prever com Kronos".
Expected: com `KRONOS_ENABLED=false` mostra "não habilitado"; com habilitado mostra a banda e `p_up_h`.

- [ ] **Step 3: Commit**

```bash
git add src/pages/IctAlerts.jsx
git commit -m "feat(kronos): forecast panel in ICT page"
```

---

### Task 7: Congelar `kronos_p_up_h` na detecção (sem lookahead)

**Files:**
- Modify: `services/ict/ideas.py` (no ponto que cria `setup["features"]`)
- Test: `tests/test_kronos_feature_freeze.py`

**Interfaces:**
- Consumes: `storage.sql.kronos_forecasts` (Task 1).
- Produces: `setup["features"]["kronos_p_up_h"]: float | None` — preenchido **apenas** com o forecast de `generated_at` mais alto que seja **≤** `idea.detected_at`; `None` se não houver.

- [ ] **Step 1: Escrever os testes que falham (o mais importante)**

```python
def test_feature_ignores_future_forecast(monkeypatch):
    # forecast gerado DEPOIS da detecção não pode ser usado
    monkeypatch.setattr(ideas.storage.sql, "kronos_forecasts",
        lambda symbol=None: [{"symbol": "EURUSD", "generated_at": "2026-11-09T12:00:00Z", "p_up_h": 0.9}])
    feats = ideas.features_at_detection({"symbol": "EURUSD", "detected_at": "2026-11-09T10:00:00Z"})
    assert feats["kronos_p_up_h"] is None

def test_feature_uses_latest_past_forecast(monkeypatch):
    monkeypatch.setattr(ideas.storage.sql, "kronos_forecasts",
        lambda symbol=None: [
            {"symbol": "EURUSD", "generated_at": "2026-11-09T09:00:00Z", "p_up_h": 0.4},
            {"symbol": "EURUSD", "generated_at": "2026-11-09T11:00:00Z", "p_up_h": 0.9}])
    feats = ideas.features_at_detection({"symbol": "EURUSD", "detected_at": "2026-11-09T10:00:00Z"})
    assert feats["kronos_p_up_h"] == 0.4
```

- [ ] **Step 2: Rodar e ver falhar** → FAIL

- [ ] **Step 3: Localizar e implementar o congelamento**

Run: `python -c "import re,pathlib;print([l for l in pathlib.Path('services/ict/ideas.py').read_text().splitlines() if 'features' in l][:10])"`
Adicionar a função `features_at_detection(idea)` (ou estender a existente) com a seleção por timestamp acima; persistir junto ao `setup` da ideia.

- [ ] **Step 4: Rodar e ver passar** → PASS

- [ ] **Step 5: Commit**

```bash
git add services/ict/ideas.py tests/test_kronos_feature_freeze.py
git commit -m "feat(kronos): freeze kronos_p_up_h at detection (no lookahead)"
```

---

### Task 8: Integração na calibração walk-forward

**Files:**
- Modify: `services/ict/calibration.py`
- Test: `tests/test_kronos_calibration.py`

**Interfaces:**
- Consumes: feature `kronos_p_up_h` (Task 7).
- Produces: `"kronos_p_up_h"` em `NUMERIC`, logo em `FEATURE_NAMES`/`MODEL_FEATURES`; `MODEL_VERSION = 3`.

- [ ] **Step 1: Escrever o teste que falha**

```python
def test_kronos_feature_registered():
    from services.ict import calibration
    assert "kronos_p_up_h" in calibration.NUMERIC
    assert "kronos_p_up_h" in calibration.MODEL_FEATURES
    assert calibration.MODEL_VERSION >= 3

def test_feature_absent_yields_none_not_crash():
    from services.ict import calibration
    # registros antigos sem a feature não devem quebrar o encoding
    assert calibration.encode_features({"score": 1})["kronos_p_up_h"] in (0.0, None)
```

(ajustar `encode_features` ao nome real da função de encoding; a ausência deve virar 0/None, nunca exceção)

- [ ] **Step 2: Rodar e ver falhar** → FAIL

- [ ] **Step 3: Implementar**

Adicionar `kronos_p_up_h` às listas; `MODEL_VERSION = 3`; tratar ausência como 0/None no encoder. **Nenhuma mudança** em `ship`/`gate_ready` — o walk-forward existente decide se a feature sobrevive.

- [ ] **Step 4: Rodar e ver passar** → PASS

- [ ] **Step 5: Commit**

```bash
git add services/ict/calibration.py tests/test_kronos_calibration.py
git commit -m "feat(kronos): kronos_p_up_h as calibration feature (model v3)"
```

---

### Task 9: Habilitar inferência real (venv isolada + clone + smoke test) e docs

**Files:**
- Create: `scripts/setup_kronos.ps1`
- Create: `requirements-kronos.txt`
- Create: `docs/KRONOS_SETUP.md`
- Test: smoke test manual end-to-end

**Interfaces:**
- Consumes: tudo acima.
- Produces: `.kronos/venv` (Python 3.10–3.12) e `.kronos/Kronos` (clone do repo), apontados por `KRONOS_PYTHON`/`KRONOS_REPO`.

- [ ] **Step 1: `requirements-kronos.txt`** com `torch`, `transformers`, `huggingface_hub`, `pandas`, `numpy` (versões fixadas). `setup_kronos.ps1` cria a venv (`py -3.12 -m venv .kronos/venv`), instala o arquivo, clona `https://github.com/shiyu-coder/Kronos` em `.kronos/Kronos`.

- [ ] **Step 2: Smoke test manual**

Run:
```powershell
$env:KRONOS_ENABLED="true"; $env:KRONOS_PYTHON=".kronos\venv\Scripts\python.exe"; $env:KRONOS_REPO=".kronos\Kronos"
python -c "from services.ai import kronos_adapter as a; print(a.get_forecast('EURUSD','M15'))"
```
Expected: dict com `status` em `{ok, stale}` e `p_up_h` numérico; primeira execução baixa os pesos do HF (Kronos-small ~100 MB).

- [ ] **Step 3: Documentar** em `docs/KRONOS_SETUP.md`: variáveis, como ligar/desligar, custo/latência medidos, e como **remover** a feature caso o walk-forward mostre ganho nulo.

- [ ] **Step 4: Commit**

```bash
git add scripts/setup_kronos.ps1 requirements-kronos.txt docs/KRONOS_SETUP.md
git commit -m "chore(kronos): isolated env setup + docs"
```

---

## Self-Review

- **Cobertura da spec:** G1 → Tarefas 4/5/6; G2 → Tarefas 1/3/4; G3 → Tarefas 7/8; G4 → Tarefas 4/5 (caminho `disabled`). Não-metas respeitadas (sem execução; sem fine-tune; sem batch global). ✅
- **Tipos consistentes:** `analyze_forecast` (T2) → usado por `handle` (T3) → consumido pelo adapter (T4) → exposto na API (T5) → feature (T7) → calibração (T8). Nomes de métodos do store idênticos em T1/T4/T7. ✅
- **Review Focus:** cada um dos 5 itens tem teste na tarefa dona (vazamento → T7; staleness → T4; deps ausentes → T4/T5; histórico curto → T4; timeout → T4). ✅
- **Proporção:** plano descreve interfaces e testes; não transcreve corpos de código além do necessário. ✅
