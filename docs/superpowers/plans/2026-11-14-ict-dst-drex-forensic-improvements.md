# ICT + DEMA Supertrend + Drex — Correções da investigação forense — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Corrigir os defeitos de lógica que hoje invalidam os resultados do pipeline de alertas ICT e DEMA Supertrend (DST) e deixam o Drex sem efeito: ledger DST corrompido, DEMA não convergido, braço e gate Drex mortos por HTTP 422, revisor de IA travado e testes que gravam no banco de produção.

**Architecture:** Nenhum componente novo. As correções ficam nos módulos existentes (`services/dema_supertrend_*`, `services/ai/drex_*`, `services/ict/*`), cada uma coberta por um teste que falha hoje. A ordem é: isolar os testes do banco real (Fase 0), consertar o que está comprovadamente quebrado (Fases 1–4) e só então medir o que é hipótese (Fase 5).

**Tech Stack:** Python 3.14, pytest, SQLite (`services/storage/sqlite_store.py`), urllib (adapter Drex `/systemone`, modelo `drex-max-finance`).

**Spec:** Seção "Achados" deste documento. Evidência reproduzível: scripts somente leitura `forensic1.py`…`forensic11.py` em `C:\Users\aland\AppData\Local\Temp\opencode\` (saídas em `forensic{N}.out.utf8.txt`), executados em 13/11/2026 sobre `data/ops.sqlite` e `logs/`. Rodar com `$env:PYTHONIOENCODING='utf-8'; py -3.14 <script>`.

## Global Constraints

- Nenhum teste pode abrir `data/ops.sqlite` nem chamar provedor real. Até a Task 1 estar concluída, **não rodar a suíte completa** (`py -3.14 -m pytest`); rodar só os arquivos de teste citados em cada task.
- O sinal mecânico DST continua sendo a decisão primária; o Drex é apenas veto de risco e continua fail-open.
- Ao consertar o 422, o gate Drex do DST entra em **modo sombra** (`DST_DREX_RISK_GATE_MODE=shadow`): registra a decisão e não veta. Promover para `enforce` é decisão do operador, depois de ver as decisões gravadas.
- `ICT_AI_GATE=false` (revisor em sombra) não muda neste plano.
- Não apagar dados de produção sem backup: toda limpeza/reparo grava antes uma cópia no kv (`*_backup_<data>`) ou exporta as linhas removidas para JSON em `data/forensic/`.
- Há mudanças sem commit de outra sessão em `services/ict/alert_worker.py` e outros 9 arquivos. Não reverter nem reformatar; cada commit deste plano adiciona apenas os arquivos da própria task (`git add <arquivos>`, nunca `git add -A`).
- Mensagens e textos voltados ao operador em português; identificadores e comentários de código em inglês, como no restante do repositório.
- Worker em produção: `services.ict.alert_worker_supervisor`. Mudanças em `alert_worker.py`, tracker e notifier só valem após reinício do worker; o reparo do ledger (Task 4) roda com o worker parado.
- Nas Tasks 9, 10, 12, 14 e 15 os testes estão em forma resumida: o nome, o cenário (no comentário da linha `def`) e as asserções são o contrato; a montagem (`monkeypatch`, stores, ideias) segue os fixtures já existentes no arquivo de teste indicado (`FakeStore`, `FakeClient`, `make_idea`, `with_key`, `_run_gate`, `_gate_worker`). Não afrouxar asserção para fazer o teste passar.
- A pasta `scripts/` ainda não existe; as Tasks 2 e 4 a criam.

## Review Focus

1. **Reinício do worker com trade aberto** — o fechamento seguinte tem de aparecer no ledger persistido (`exit_price` preenchido) e em `stats`. Teste: Task 3.
2. **Estado kv antigo/corrompido** (`open` apontando para id que não existe em `trades`, ou trade sem `id`) — o tracker não pode levantar exceção nem perder o trade aberto. Teste: Task 3.
3. **Símbolo com menos barras que a janela nova** (cache M15 tem ~880–1300 barras; alguns símbolos <700) — sinal fica `ready=False` com motivo, sem alerta e sem trade de papel, em vez de operar com DEMA não convergido. Teste: Task 5.
4. **Resposta Drex fora do contrato** (`score` ausente, `probabilities` vazio, `legend` em lista, HTTP 422/timeout) — gate segue fail-open, a falha é gravada em `drex_decisions` e o review grava `error` preenchido. Testes: Tasks 8, 9 e 10.
5. **Toast que falha no PowerShell** — a ideia não pode ser marcada como notificada nem consumir o teto diário. Teste: Task 14.

---

## Achados

Legenda: **[C]** confirmado com dado (SQLite, log ou repro); **[L]** só leitura de código, efeito não medido. Dados até 13/11/2026.

### A. Drex

| # | Achado | Evidência |
|---|---|---|
| A1 **[C]** | Braço revisor Drex morto desde 08/11: toda chamada com a bateria devolve `HTTP 422: questions.sweep_quality.criteria.0: must be a string`. As perguntas de score da bateria usam `criteria: [0,1,2,3]` (inteiros); as que funcionam (`conviction`) usam strings. Último review válido: 06/11 22:05. | `drex_adapter.py` L64/73/83/92/102/127; `forensic2`, `forensic10` (97 reviews reais 422: 5/28/4/25/30/5 por dia de 08 a 13/11); `logs/ict_ai.log` 33 × 422 |
| A2 **[C]** | Gate Drex do DST nunca funcionou: 34 de 34 sinais de 12–13/11 caíram em fail-open por 422 (mesma bateria). Zero vetos, zero decisões gravadas (chama `_systemone` direto, sem `_log_decision`). | `logs/ict_alerts.log` (34 `DST risk gate check failed`, 34 `DST_SIGNAL`, 0 `vetoed`); `alert_worker.py` L750–781 |
| A3 **[C]** | O estado enviado ao gate é `{symbol, timeframe, trend, close, ready}` — não há dado para responder "risco de notícia", "regime" ou "volatilidade". Mesmo sem o 422 o modelo responderia sem informação. | `alert_worker.py` L761–767 |
| A4 **[C]** | O estado do review ICT é quase vazio: `swept_pool` é `repr()` de dict cortado em 120 caracteres, `entry_level` sempre `""` (lê `levels.entry`; a chave é `entry_ref`), `similar_n`/`similar_win_2r` sempre 0 (lê `idea["stats"]`, que não existe). O `query` manual envia estado bem mais rico. | `drex_adapter.py` L294–307; `forensic8` |
| A5 **[C]** | Convicção com duas réguas: `score` é valor esperado (ex.: 0,535). O rótulo arredonda para "media" (1), mas a policy compara 0,535 < `DREX_POLICY_MIN_CONVICTION=1` e aplica teto SETUP_B. Com a distribuição real, quase todo review seria rebaixado. | `drex_adapter.py` L268–276 e L347; `drex_policy.py` L93/L241; `forensic8` |
| A6 **[C]** | `drex_decisions` poluída por testes: 76 linhas `idea_id='id-1'` (59 "ok" com latência 0; 17 de erro, 16 delas 422 com latência real de 285–3544 ms — testes chamaram a API real). Reviews reais válidos na tabela: 0. Amostra de calibração: 0. | `forensic9`, `forensic10`; `tests/test_drex_battery.py` L165–213 |
| A7 **[C]** | Caminho Drex do revisor grava `error=null` nas falhas (o motivo vai para `reasons`), descarta `policy`/`factors` e engole falha de `insert_ai_review` com `except: pass`. | `ai_reviewer.py` L306–337; `forensic2` |
| A8 **[L]** | `scan_symbol` usa `stamped` no `except` antes de atribuir (`UnboundLocalError` se `stamp_state` falhar). Zero linhas `scan` no banco. | `drex_adapter.py` L526–575 |
| A9 **[L]** | Calibração fica com a decisão **mais nova** por ideia (pode ser posterior ao resultado) e marca a ideia como vista antes de checar probabilidade. | `drex_calibration.py` L39–51 |

### B. DEMA Supertrend

| # | Achado | Evidência |
|---|---|---|
| B1 **[C]** | Ledger corrompido a cada reinício: após o JSON, `trades` e `open` deixam de ser o mesmo objeto; `_close` altera só a cópia de `open`. O evento "closed" sai, mas o trade fica `open` para sempre em `trades`. Hoje: 70 trades, 30 fechados, 12 abertos, **28 órfãos** (40% do ledger). | `dema_supertrend_tracker.py` L109–115, L189; `forensic5`, `forensic11` (repro: `open_trades=1, closed_trades=0` após fechar) |
| B2 **[C]** | O teste de restart não pega B1 porque o `FakeStore` devolve os mesmos objetos Python (sem serializar). | `tests/test_dema_supertrend_tracker.py` L7–15, L82–89 |
| B3 **[C]** | DEMA(200) calculado com 400 barras não converge: o segundo EMA tem 2 amostras. Em 22 símbolos reais, lado em relação ao DEMA diverge em 262/2222 barras e `entry_armed` em 9 casos; pior erro 5,03 ATR. Com 700 barras: 15/2222, 0 e 0,23 ATR. | `alert_worker.py` L717; `forensic9`, `forensic11` |
| B4 **[C]** | `DST_TRADE_CLOSED` nunca foi gravado (0 linhas): `_alert` é chamado sem `explanation` → `TypeError`, engolido por `logger.debug`. Efeitos: sem toast de encerramento e o restante da iteração daquele símbolo é abortado (inclusive sinal novo na mesma barra). | `alert_worker.py` L727–729, L794–795; `forensic10` |
| B5 **[C]** | Estatísticas atuais não são confiáveis: 3 ganhos em 30 fechados, mas com B1 (28 resultados perdidos) e B3 (entradas com DEMA errado) o número não mede a estratégia. | `forensic5` |
| B6 **[C]** | Alertas DST consomem o teto diário do ICT (`ICT_PUSH_PER_DAY=20`): em 12/11, 19 dos envios até 16:45 foram DST e 4 notificações de ideias ICT foram descartadas por `budget`. Eventos "hard" também incrementam o contador. `dema_supertrend` não está em `SOUNDS` (toca o som de "armed"). | `logs/sound_log.jsonl`, `logs/ict_alerts.log` (`not sent: budget`); `notifier.py` L45–56, L110–115 |
| B7 **[L]** | Backtest testa stop pelo **close**, tracker pelo **low/high**; docstring do backtest proíbe reentrada na barra do flip, tracker e teste permitem. Backtest e ao vivo não são comparáveis. | `dema_supertrend_indicators.py` L192–215; tracker L157–170 |
| B8 **[L]** | `process_signal` só vê a última barra: se o worker ficar parado mais de uma barra, stops e flips intermediários são perdidos. | tracker L136–148 |
| B9 **[L]** | Backfill do board fabrica `above_dema=True`, `dema=entry-0.1`, `entry_armed=True` também para shorts. | `alert_worker.py` L808–818 |

### C. Revisor de IA e notificações

| # | Achado | Evidência |
|---|---|---|
| C1 **[C]** | `run_cycle` pula o ciclo inteiro se **qualquer** braço estiver indisponível (`any(...)`) e dá `break` no laço de braços. Status do revisor: 722 ciclos pulados, 5 reviews, 7799 respostas de cache. | `ai_reviewer.py` L414, L431; `forensic3` |
| C2 **[C]** | Erros transitórios (503, timeout, 403) ficam 24 h em cache. Erros gravados: 403 ×195, 503 ×134, 422 ×96, 400 ×74, timeout ×48. Só `stepfun` respondeu depois de 09/11. | `ai_reviewer.py` L274–295; `forensic1`, `forensic7` |
| C3 **[C]** | Payload do prompt com campos sempre nulos ou mal rotulados: `session.killzone_now` (lê chave inexistente; o real é `gates.killzone_active`), `htf.h4_leg_side` (0/153 ideias têm `dealing_range`), `zone.touches` (sempre 0), `stats.similar` (sempre `None`), `volatility.spread_atr` (sempre `None`), `atr_percentile_90d` (é `atr_ratio`), `edgefinder.score` (é o score ICT), `location.side` (tautológico). Os prompts v1/v1b mandam o modelo decidir com base em vários deles. | `review_payload.py` L108–138; `prompts/review_v1.py` L34–45; `forensic8` |
| C4 **[C]** | Nenhum braço discrimina de forma demonstrável (primeiro review `operar` por ideia: claude 2/11, deepseek 1/12, glm 1/10, minimax 2/10, drex 6/24). Amostra pequena; não é base para ligar `ICT_AI_GATE`. | `forensic4` |
| C5 **[C]** | `notify` devolve `sent: True` e consome o teto antes de saber se o toast saiu. No log de 10–11/11 foram 8/8 `toast failed` (`no package identity`, 0x80073D54) com a ideia marcada como notificada. No log de 12–13/11 não há falha de toast registrada — a causa raiz não foi investigada. | `notifier.py` L108–129; `logs/ict_supervisor_test.log` |
| C6 **[C]** | Feed inflado: `SWEEP_DETECTED` com 989 chaves repetidas (a chave `sweep:{time}` não inclui o pool; 241 reemissões idênticas). `append_alert(cooldown_seconds=0)` ignora `ICT_ALERT_COOLDOWN_SECONDS=1800`. Chaves de `KILLZONE_*` e `DAILY_SUMMARY` não têm data. | `alert_worker.py` L432, L573, L868; `forensic6`, `forensic7` |
| C7 **[C]** | O limiar `ICT_NOTIFY_MIN_EXP_R=0.15` está inativo (modelo com n=66, exige 300): vale só score ≥ 70, e o score não discrimina nesta amostra (≥70: 5 alvos/26, −5,91R; <70: 10/46, −0,16R). 10 ideias elegíveis tinham `exp_r` de grupo negativo; 5 foram notificadas. | `idea_tracker.py` L105–111; `forensic7`, `forensic9` |

---

## Estrutura de arquivos

| Arquivo | Responsabilidade neste plano |
|---|---|
| `tests/conftest.py` (novo) | Isola todo teste do banco real e da rede |
| `scripts/purge_drex_fixture_rows.py` (novo) | Remove as linhas de fixture de `drex_decisions`, com export |
| `scripts/repair_dst_ledger.py` (novo) | Reparo único dos 28 órfãos do ledger DST |
| `services/dema_supertrend_tracker.py` | Identidade `trades`×`open`, `process_bars`, registro do gate no trade |
| `services/dema_supertrend_indicators.py` | Mínimo de barras, regra de saída compartilhada, contexto de risco do sinal |
| `services/ai/drex_adapter.py` | `criteria` em string, índice de convicção, estado v2, `dst_risk_gate` |
| `services/ai/drex_calibration.py` | Primeira decisão válida por ideia |
| `services/ict/ai_reviewer.py` | Laço por braço, TTL de erro transitório, persistência do caminho Drex |
| `services/ict/review_payload.py` + `prompts/review_v2.py` (novo) | Campos corretos e prompt que só cita campos existentes |
| `services/ict/notifier.py` | Resultado real do toast, tetos separados, sons do DST |
| `services/ict/alert_worker.py` | Bloco DST (`_dema_supertrend_alerts`) e chaves do feed |
| `config.py` | `DST_BARS`, `DST_MIN_BARS`, `DST_DREX_RISK_GATE_MODE`, `DST_PUSH_PER_DAY`, `ICT_AI_TRANSIENT_CACHE_TTL_HOURS`, `DREX_SMOKE` |

---

## Fase 0 — Parar de contaminar a produção

### Task 1: Isolar a suíte do banco real e da rede

**Achados:** A6. **Por que primeiro:** todas as tasks seguintes rodam pytest; sem isto cada execução grava em `data/ops.sqlite` e pode chamar o Drex real.

**Files:**
- Create: `tests/conftest.py`
- Create: `tests/test_isolation.py`
- Modify: `tests/test_ict_ai_smoke.py:18`
- Modify: `pytest.ini` (registrar o marker)

**Interfaces:**
- Produces: fixtures autouse `_isolated_ops_store` e `_no_network`; marker `live_provider`. Um teste marcado `live_provider` só roda (e só tem rede) com a variável de ambiente `PROVIDER_SMOKE=1`.

- [ ] **Step 1: Write the failing tests** em `tests/test_isolation.py`

```python
import urllib.request
from pathlib import Path

import pytest

import config


def test_default_store_is_not_the_production_database():
    from services.storage.sqlite_store import get_store
    assert Path(get_store().path).resolve() != (Path(config.DATA_DIR) / "ops.sqlite").resolve()


def test_each_test_gets_a_fresh_default_store(tmp_path):
    from services.storage.sqlite_store import get_store
    assert Path(get_store().path).resolve().is_relative_to(tmp_path.resolve())


def test_network_is_blocked_by_default():
    with pytest.raises(RuntimeError, match="network blocked in tests"):
        urllib.request.urlopen("http://127.0.0.1:9", timeout=1)
```

- [ ] **Step 2: Run to verify FAIL**

Run: `py -3.14 -m pytest tests/test_isolation.py -q`
Expected: 3 falhas (o store padrão aponta para `data/ops.sqlite`; `urlopen` levanta `URLError`, não `RuntimeError`).

- [ ] **Step 3: Implement `tests/conftest.py`**

- `_isolated_ops_store(tmp_path, monkeypatch)` (autouse): `monkeypatch.setenv("OPS_SQLITE_PATH", str(tmp_path / "ops.sqlite"))` e `monkeypatch.setattr(sqlite_store, "_DEFAULT", None)`.
- `_no_network(request, monkeypatch)` (autouse): substitui `urllib.request.urlopen` por função que levanta `RuntimeError("network blocked in tests")`, exceto quando o teste tem o marker `live_provider` **e** `os.getenv("PROVIDER_SMOKE") == "1"`.
- `pytest_collection_modifyitems`: pula testes `live_provider` quando `PROVIDER_SMOKE != "1"`.
- Em `pytest.ini`: `markers = live_provider: chama provedor real; exige PROVIDER_SMOKE=1`.
- Em `tests/test_ict_ai_smoke.py`: trocar o `skipif` por `@pytest.mark.live_provider`.

- [ ] **Step 4: Run to verify PASS**

Run: `py -3.14 -m pytest tests/test_isolation.py -q`
Expected: 3 passed.

- [ ] **Step 5: Rodar a suíte completa (agora é seguro) e consertar quem dependia da rede**

Run: `py -3.14 -m pytest -q`
Expected: linha de base ≈ 510 passed, 1 skipped (smoke). Todo teste que falhar com `network blocked in tests` estava chamando provedor real: fazer o mock de `drex_adapter._systemone` (ou do cliente) **no próprio teste**; não afrouxar o bloqueio. Candidatos conhecidos: `tests/test_drex_battery.py::test_limited_drex_budget_counts_marks` e os testes das linhas 165–213, que usam `FakeStore` no revisor mas deixavam o `_log_decision` gravar no store padrão.

- [ ] **Step 6: Provar que o banco real não é mais tocado**

Run antes e depois da suíte: `py -3.14 -c "import sqlite3;c=sqlite3.connect('file:data/ops.sqlite?mode=ro',uri=True);print(c.execute('select count(*) from drex_decisions').fetchone())"`
Expected: mesma contagem antes e depois (com o worker parado; com o worker rodando, comparar apenas `WHERE idea_id='id-1'`).

- [ ] **Step 7: Commit**

```bash
git add tests/conftest.py tests/test_isolation.py tests/test_ict_ai_smoke.py pytest.ini tests/test_drex_battery.py
git commit -m "test: isolate suite from production ops.sqlite and real providers"
```

---

### Task 2: Remover as linhas de fixture de `drex_decisions`

**Achados:** A6 (76 linhas `idea_id='id-1'`; a calibração Drex e qualquer estatística da tabela as leem como se fossem produção).

**Files:**
- Create: `scripts/purge_drex_fixture_rows.py`
- Test: `tests/test_purge_drex_fixture_rows.py`

**Interfaces:**
- Produces: `purge(db_path: Path, export_dir: Path, *, apply: bool = False) -> dict` devolvendo `{"matched": int, "deleted": int, "export": str | None}`. Critério único: `idea_id = 'id-1'`. Sem `apply` não escreve nada. CLI: `py -3.14 scripts/purge_drex_fixture_rows.py [--apply]`, com `db_path` padrão `config.DATA_DIR/ops.sqlite` e `export_dir` padrão `config.DATA_DIR/forensic`.

- [ ] **Step 1: Write the failing tests**

```python
def test_dry_run_reports_and_deletes_nothing(tmp_path):
    db = _seed(tmp_path, fixture_rows=3, real_rows=2)   # helper: SQLiteStore(tmp) + insert_drex_decision
    report = purge(db, tmp_path / "out")
    assert report == {"matched": 3, "deleted": 0, "export": None}
    assert _count(db) == 5


def test_apply_exports_then_deletes_only_fixture_rows(tmp_path):
    db = _seed(tmp_path, fixture_rows=3, real_rows=2)
    report = purge(db, tmp_path / "out", apply=True)
    assert report["matched"] == 3 and report["deleted"] == 3
    exported = json.loads(Path(report["export"]).read_text(encoding="utf-8"))
    assert len(exported) == 3 and all(r["idea_id"] == "id-1" for r in exported)
    assert _count(db) == 2
```

- [ ] **Step 2: Run to verify FAIL** — `py -3.14 -m pytest tests/test_purge_drex_fixture_rows.py -q` → `ModuleNotFoundError`.

- [ ] **Step 3: Implement** — exportar as linhas completas para `export_dir/drex_fixture_rows_<YYYYMMDD-HHMMSS>.json` **antes** do `DELETE`; tudo em uma transação.

- [ ] **Step 4: Run to verify PASS**

- [ ] **Step 5: Executar em produção**

Run: `py -3.14 scripts/purge_drex_fixture_rows.py` → Expected: `matched: 76, deleted: 0`.
Run: `py -3.14 scripts/purge_drex_fixture_rows.py --apply` → Expected: `deleted: 76` e o caminho do export.
Conferir: `forensic10.py` não lista mais linhas `id-1`.

- [ ] **Step 6: Commit** — `git add scripts/purge_drex_fixture_rows.py tests/test_purge_drex_fixture_rows.py` · `git commit -m "chore: purge test fixture rows from drex_decisions"`

---

## Fase 1 — DEMA Supertrend: ledger e sinal corretos

### Task 3: Tracker mantém `trades` e `open` como o mesmo objeto após reinício

**Achados:** B1, B2. Causa raiz: `__init__` carrega `trades` e `open` do JSON como objetos distintos; `_close` altera o de `open`, que é descartado em seguida.

**Files:**
- Modify: `services/dema_supertrend_tracker.py:109-115`
- Test: `tests/test_dema_supertrend_tracker.py`

**Interfaces:**
- Produces: invariante — para toda chave `k`, `tracker.open[k] is` o elemento de `tracker.trades` com o mesmo `id`. Assinaturas públicas inalteradas.

- [ ] **Step 1: Write the failing tests** — acrescentar ao arquivo um store que serializa, como o SQLite real:

```python
import json


class JsonStore:
    """Round-trips through JSON like the real kv store (FakeStore hides identity bugs)."""

    def __init__(self):
        self.kv: dict = {}

    def get_value(self, key, default=None):
        return json.loads(self.kv[key]) if key in self.kv else default

    def set_value(self, key, value):
        self.kv[key] = json.dumps(value)


def test_close_after_restart_is_persisted_in_the_ledger():
    store = JsonStore()
    DemaSupertrendTracker(store).process_signal(
        "XAUUSD", "M15", _sig("t1", trend=1, armed=True, close=100.0, low=99.5, high=100.5, stop=98.0))
    restarted = DemaSupertrendTracker(store)
    events = restarted.process_signal(
        "XAUUSD", "M15", _sig("t2", trend=1, armed=False, close=97.5, low=97.4, high=98.2, stop=98.0))
    assert [k for k, _ in events] == ["closed"]
    state = store.get_value("dst_trades_state")
    assert state["open"] == {}
    assert state["trades"][0]["exit_reason"] == "stop_loss" and state["trades"][0]["exit_price"] == 98.0
    stats = restarted.snapshot()["stats"]
    assert stats["closed_trades"] == 1 and stats["open_trades"] == 0 and stats["total_r"] == -1.0


def test_open_entry_missing_from_trades_is_readopted_not_lost():
    store = JsonStore()
    orphan_open = {"id": "dst-9", "symbol": "XAUUSD", "timeframe": "M15", "direction": "long",
                   "entry_time": "t1", "entry_price": 100.0, "stop": 98.0,
                   "exit_time": None, "exit_price": None, "exit_reason": "open", "profit_r": 0.0}
    store.set_value("dst_trades_state", {"trades": [], "open": {"XAUUSD|M15": orphan_open}, "last_bar": {}, "seq": 9})
    tracker = DemaSupertrendTracker(store)
    assert tracker.open["XAUUSD|M15"] is tracker.trades[0]


def test_malformed_state_does_not_raise():
    store = JsonStore()
    store.set_value("dst_trades_state", {"trades": [{"symbol": "X"}, "garbage"], "open": {"X|M15": None}, "seq": "7"})
    tracker = DemaSupertrendTracker(store)
    assert tracker.open == {} and tracker._seq == 7
```

- [ ] **Step 2: Run to verify FAIL**

Run: `py -3.14 -m pytest tests/test_dema_supertrend_tracker.py -q`
Expected: o primeiro falha com `exit_reason == 'open'` (mesmo resultado de `forensic11.py`); os outros dois falham por identidade / exceção.

- [ ] **Step 3: Implement** — em `__init__`, depois de carregar `trades`, indexar por `id` e reconstruir `self.open` apontando para os objetos de `self.trades`; entrada de `open` cujo `id` não está em `trades` é anexada a `trades` (readotada); entradas que não são dict ou não têm `id` são descartadas com `logger.warning`. Também trocar `self.trades[-500:]` em `_persist` por uma seleção que **nunca** corta um trade ainda aberto (manter todos os abertos + os 500 fechados mais recentes).

- [ ] **Step 4: Run to verify PASS** — `py -3.14 -m pytest tests/test_dema_supertrend_tracker.py -q` → todos passam, inclusive os 6 antigos.

- [ ] **Step 5: Commit** — `git add services/dema_supertrend_tracker.py tests/test_dema_supertrend_tracker.py` · `git commit -m "fix(dst): keep ledger and open map as the same objects across restarts"`

---

### Task 4: Reparo único dos 28 órfãos do ledger

**Achados:** B1, B5. Os órfãos (dst-2…9, 11–16, 18, 20–22, 26–30, 38–42) são trades cujo fechamento aconteceu e foi perdido. O resultado real é recuperável das barras M15 em cache, com a mesma regra de saída do tracker.

**Files:**
- Create: `scripts/repair_dst_ledger.py`
- Test: `tests/test_repair_dst_ledger.py`

**Interfaces:**
- Consumes: invariante da Task 3; `latest_signal` de `services/dema_supertrend_indicators.py`.
- Produces: `repair(store, *, mode: str = "quarantine", apply: bool = False) -> dict` com `{"orphans": int, "replayed": int, "quarantined": int, "backup_key": str | None}`.
  - Órfão = trade em `trades` com `exit_price is None` cujo `id` não está em nenhum valor de `open`.
  - `mode="quarantine"` (padrão): marca `exit_reason="unknown_restart"`, `exit_time=entry_time`, `exit_price=entry_price`, `profit_r=0.0`, `excluded=True`.
  - `mode="replay"`: percorre as barras em cache posteriores a `entry_time`; primeira barra com low/high tocando o stop → `stop_loss` em −1R; primeira barra com tendência do Supertrend contrária → `supertrend_exit` no close. Sem barras suficientes para decidir → quarentena.
  - Com `apply=True`, grava antes o estado original em `dst_trades_state_backup_<YYYYMMDD-HHMMSS>`.
- Também nesta task: `overall_stats`, `compute_ranking` e `compute_ranking_full` ignoram trades com `excluded=True`.

- [ ] **Step 1: Write the failing tests**

```python
def test_dry_run_counts_orphans_and_writes_nothing(tmp_path):
    store = _store_with(orphans=2, open_trades=1, closed=1)        # helper local
    before = json.dumps(store.get_value("dst_trades_state"), sort_keys=True)
    assert repair(store)["orphans"] == 2
    assert json.dumps(store.get_value("dst_trades_state"), sort_keys=True) == before


def test_quarantine_marks_orphans_and_keeps_real_open_trades(tmp_path):
    store = _store_with(orphans=2, open_trades=1, closed=1)
    report = repair(store, apply=True)
    state = store.get_value("dst_trades_state")
    assert report["quarantined"] == 2 and store.get_value(report["backup_key"]) is not None
    assert sum(1 for t in state["trades"] if t.get("excluded")) == 2
    assert len(state["open"]) == 1


def test_excluded_trades_do_not_count_in_stats():
    trades = [_closed(profit_r=2.0), {**_closed(profit_r=0.0), "excluded": True}]
    stats = overall_stats(trades)
    assert stats["closed_trades"] == 1 and stats["total_r"] == 2.0 and stats["open_trades"] == 0


def test_replay_closes_an_orphan_at_the_stop(tmp_path):
    store = _store_with_bars_hitting_stop()      # long entry 100, stop 98, a later bar with low 97.5
    repair(store, mode="replay", apply=True)
    trade = store.get_value("dst_trades_state")["trades"][0]
    assert trade["exit_reason"] == "stop_loss" and trade["profit_r"] == -1.0 and not trade.get("excluded")
```

- [ ] **Step 2: Run to verify FAIL** — `ModuleNotFoundError` / `stats["closed_trades"] == 2`.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run to verify PASS** — `py -3.14 -m pytest tests/test_repair_dst_ledger.py tests/test_dema_supertrend_tracker.py -q`.

- [ ] **Step 5: Executar em produção, com o worker parado**

Run: `py -3.14 scripts/repair_dst_ledger.py` → Expected: `orphans: 28`.
Decisão do operador entre `--mode replay --apply` (recupera o resultado; **recomendado**, mas lembrar que as entradas foram geradas com DEMA de 400 barras — B3) e `--mode quarantine --apply` (descarta os 28 das estatísticas).
Conferir: `forensic5.py` → `ORPHANS=0`.

- [ ] **Step 6: Commit** — `git add scripts/repair_dst_ledger.py tests/test_repair_dst_ledger.py services/dema_supertrend_tracker.py` · `git commit -m "fix(dst): one-off ledger repair for trades orphaned by restarts"`

---

### Task 5: Janela de barras suficiente para o DEMA(200) convergir

**Achados:** B3. Com 400 barras o segundo EMA tem 2 amostras; o erro só cai abaixo de 0,25 ATR a partir de 700 barras (`forensic9`). O cache M15 já guarda 880–1300 barras por símbolo, então não é preciso buscar mais dados do MT5.

**Files:**
- Modify: `config.py` (junto de `DST_ALERT_TIMEFRAME`, L134)
- Modify: `services/ict/alert_worker.py:717-719`
- Modify: `api/main.py:838` (`dst_evaluate`)
- Test: `tests/test_dema_supertrend.py`, `tests/test_dema_supertrend_board.py`

**Interfaces:**
- Produces: `config.DST_BARS = int(os.getenv("DST_BARS", "1000"))`; `config.DST_MIN_BARS = int(os.getenv("DST_MIN_BARS", "700"))`. O worker lê `list_bars(symbol, tf, limit=config.DST_BARS)` e pula o símbolo quando `len(bars) < config.DST_MIN_BARS`.

- [ ] **Step 1: Write the failing tests**

Em `tests/test_dema_supertrend.py` (fixa o porquê das constantes; valores medidos em `forensic11.py`):

```python
def test_dema_200_needs_a_long_window_to_converge():
    import random
    rng = random.Random(7)
    closes, price = [], 1000.0
    for _ in range(3000):
        price += rng.gauss(0.0, 1.0)
        closes.append(price)
    full = dema(closes, 200)[-1]
    assert abs(dema(closes[-400:], 200)[-1] - full) > 0.1     # medido: 0.2161
    assert abs(dema(closes[-1000:], 200)[-1] - full) < 0.01   # medido: 0.0054


def test_dst_window_config_defaults():
    import config
    assert config.DST_BARS == 1000 and config.DST_MIN_BARS == 700
```

Em `tests/test_dema_supertrend_board.py`: mudar `KvStore.list_bars` para devolver `limit` barras (hoje devolve sempre 400) e registrar o `limit` recebido em `self.limits`; acrescentar:

```python
def test_worker_reads_the_configured_window(monkeypatch):
    _, _, store = _run_gate(monkeypatch, gate_enabled=False)
    assert store.limits == [1000]


def test_symbol_below_min_bars_is_skipped_without_alert_or_trade(monkeypatch):
    import config
    monkeypatch.setattr(config, "DST_BARS", 699)          # KvStore devolve `limit` barras
    notified, _, store = _run_gate(monkeypatch, gate_enabled=False)
    assert notified == []
    assert (store.get_value("dst_trades_state") or {}).get("trades", []) == []
```

- [ ] **Step 2: Run to verify FAIL** — `py -3.14 -m pytest tests/test_dema_supertrend.py tests/test_dema_supertrend_board.py -q` → `AttributeError: DST_BARS`, `limits == [400]`.

- [ ] **Step 3: Implement** — os dois knobs em `config.py`; no worker trocar `limit=400` e `< 210`; emitir **um** `logger.warning` por símbolo (guardar em `self._dst_short_history: set[str]`), não um por ciclo. Em `dst_evaluate`, default `bars=1000` e incluir no retorno `"converged": len(rows) >= config.DST_MIN_BARS`.

- [ ] **Step 4: Run to verify PASS.**

- [ ] **Step 5: Conferir em dados reais** — `py -3.14 forensic9.py` (seção "DEMA(200): janela N"): a linha da janela 1000 deve ter divergência de lado ≤ a da janela 800 (9/2222) e 0–1 divergência de `entry_armed`. Se algum símbolo de `DST_ALERT_SYMBOLS` tiver menos de 700 barras M15 em cache, anotar quais — eles ficam sem sinal até o cache encher.

- [ ] **Step 6: Commit** — `git add config.py services/ict/alert_worker.py api/main.py tests/test_dema_supertrend.py tests/test_dema_supertrend_board.py` · `git commit -m "fix(dst): use a 1000-bar window so DEMA(200) converges"`

---

### Task 6: Bloco DST do worker — encerramento registrado e falhas visíveis

**Achados:** B4, B9. O teste existente não pegou o `TypeError` porque `_gate_worker` troca `_alert` por `lambda *a, **k`, que aceita qualquer assinatura.

**Files:**
- Modify: `services/ict/alert_worker.py:727-729` (chamada sem `explanation`), `:794-795` (`logger.debug`), `:803-818` (backfill do board)
- Modify: `tests/test_dema_supertrend_board.py` (`_gate_worker`)

**Interfaces:**
- Consumes: `IctAlertWorker._alert(kind, symbol, canonical, tf, *, zone, message, explanation, extra=None)` (assinatura real, L854).
- Produces: alerta `DST_TRADE_CLOSED` com `explanation=[f"Entrada {entry_price} · saída {exit_price} · {exit_reason}"]`; falhas do bloco DST em `logger.warning(..., exc_info=True)`.

- [ ] **Step 1: Write the failing tests** — em `_gate_worker`, trocar o lambda por um stub com a assinatura real, e acrescentar os testes:

```python
def _strict_alert(alerted):
    def _alert(kind, symbol, canonical, tf, *, zone, message, explanation, extra=None):
        alerted.append({"kind": kind, "symbol": symbol, "zone": zone, "message": message, "explanation": explanation})
    return _alert


def test_closed_trade_is_recorded_in_the_feed_and_toasted(monkeypatch):
    # 1º ciclo abre o trade; 2º ciclo (barra seguinte, low abaixo do stop) fecha.
    notified, alerted = _run_two_cycles(monkeypatch, second=_stopped_sig())   # helper local, gate desligado
    closed = [a for a in alerted if a["kind"] == "DST_TRADE_CLOSED"]
    assert len(closed) == 1 and closed[0]["explanation"]
    assert any("encerrada" in n[1] for n in notified)


def test_failure_inside_the_dst_block_is_logged_as_warning(monkeypatch, caplog):
    import services.dema_supertrend_indicators as dst_ind
    monkeypatch.setattr(dst_ind, "latest_signal", lambda bars: (_ for _ in ()).throw(RuntimeError("boom")))
    with caplog.at_level("WARNING", logger="ict_alert_worker"):
        _run_gate(monkeypatch, gate_enabled=False, patch_signal=False)   # novo parâmetro do helper
    assert "dema supertrend alert failed for XAUUSD" in caplog.text


def test_board_backfill_does_not_fabricate_indicator_values(monkeypatch):
    # trade short aberto, símbolo sem sinal neste ciclo
    board = _board_after_cycle_with_open_short(monkeypatch)             # helper local
    rec = board["symbols"]["XAUUSD"]
    assert rec["trend"] == -1 and rec["entry_armed"] is False
    assert rec["dema"] is None and rec["above_dema"] is None
```

- [ ] **Step 2: Run to verify FAIL** — o primeiro falha com `TypeError: _alert() missing 1 required keyword-only argument: 'explanation'` capturado → `closed == []`.

- [ ] **Step 3: Implement** — passar `explanation`; `logger.warning(..., exc_info=True)` nos três `except` do bloco DST; no backfill gravar `above_dema=None`, `dema=None`, `entry_armed=False`, `flipped_on_last_bar=False` e acrescentar `"stale": True`. Conferir que `build_dst_board_snapshot` e a rota `/api/dema-supertrend/board` aceitam `None` nesses campos (`tests/test_dema_supertrend_board.py::test_board_shows_open_trades_missing_from_snapshot` cobre a rota).

- [ ] **Step 4: Run to verify PASS** — `py -3.14 -m pytest tests/test_dema_supertrend_board.py -q`.

- [ ] **Step 5: Commit** — `git add services/ict/alert_worker.py tests/test_dema_supertrend_board.py` · `git commit -m "fix(dst): record trade-closed alerts and surface worker failures"`

> Atenção: `services/ict/alert_worker.py` tem alterações sem commit de outra sessão (inclui a correção parcial do `explanation` em `DST_SIGNAL`, L783–786). Antes do `git add`, rodar `git diff services/ict/alert_worker.py` e confirmar com o operador se essas alterações entram neste commit ou se ele as commita antes.

---

### Task 7: Uma só regra de saída para backtest e ao vivo, e recuperação de barras perdidas

**Achados:** B7, B8. Hoje o backtest decide o stop pelo close e o tracker pelo low/high, então o número do backtest não prevê o do ledger. E o tracker só olha a última barra: se o worker ficar parado 2+ barras, um stop tocado no intervalo não é registrado.

**Decisão do operador necessária (reentrada na barra do flip):** o docstring de `run_backtest` proíbe; o tracker ao vivo e `test_supertrend_flip_exits_at_close_with_positive_r` permitem; o script Pine (`strategies/dema_supertrend.strategy`, `strategy.entry` invertendo a posição) também permite. **Padrão deste plano: permitir** (alinha backtest ao tracker e ao Pine). Se o operador preferir proibir, inverter a asserção do teste de reentrada abaixo e o teste antigo do tracker.

**Files:**
- Modify: `services/dema_supertrend_indicators.py` (`run_backtest` L183–239, `latest_signal` L275–305)
- Modify: `services/dema_supertrend_tracker.py` (`process_signal` L136–187)
- Modify: `services/ict/alert_worker.py:720-723`
- Test: `tests/test_dema_supertrend.py`, `tests/test_dema_supertrend_tracker.py`

**Interfaces:**
- Produces (indicators):
  - `exit_for(direction: str, stop: float, *, low: float, high: float, close: float, trend: int) -> Optional[tuple[str, float]]` — devolve `("stop_loss", stop)`, `("supertrend_exit", close)` ou `None`. Stop tem precedência e é testado por **low/high** (pior caso intrabarra, como os dois docstrings já dizem).
  - `signal_series(bars, *, dema_length=200, atr_period=12, atr_multiplier=3.0) -> list[dict]` — um dict por barra, no mesmo formato de `latest_signal` (`{"ready": False}` enquanto os indicadores não existem). `latest_signal(bars, ...)` passa a ser `signal_series(bars, ...)[-1]` (ou `{"ready": False}` para lista vazia).
- Produces (tracker): `process_bars(symbol: str, timeframe: str, signals: list[dict]) -> list[tuple[str, dict]]` — aplica `process_signal` em ordem a toda barra com `time` maior que `last_bar[key]`. Sem `last_bar` para a chave (primeira vez), processa só a última barra — não fabrica trades históricos.

- [ ] **Step 1: Write the failing tests**

```python
# tests/test_dema_supertrend.py
def test_exit_rule_stop_uses_the_wick_not_the_close():
    assert exit_for("long", 98.0, low=97.9, high=100.5, close=100.0, trend=1) == ("stop_loss", 98.0)
    assert exit_for("short", 102.0, low=99.0, high=102.1, close=100.0, trend=-1) == ("stop_loss", 102.0)


def test_exit_rule_stop_wins_over_flip_and_flip_exits_at_close():
    assert exit_for("long", 98.0, low=97.0, high=100.0, close=97.5, trend=-1) == ("stop_loss", 98.0)
    assert exit_for("long", 98.0, low=99.0, high=104.5, close=104.0, trend=-1) == ("supertrend_exit", 104.0)
    assert exit_for("long", 98.0, low=99.0, high=101.0, close=100.5, trend=1) is None


def test_signal_series_last_item_equals_latest_signal():
    bars = _trend_bars(400)                      # helper local novo, montado com `_bar` (o arquivo só tem `_bar`)
    assert signal_series(bars, dema_length=30)[-1] == latest_signal(bars, dema_length=30)


def test_backtest_and_tracker_agree_on_the_same_bars():
    bars = _whipsaw_bars(600)                    # helper local: série com vários flips e pavios que tocam o stop
    bt = run_backtest(bars, symbol="X", dema_length=30, atr_period=10, atr_multiplier=2.0)
    tracker = DemaSupertrendTracker(JsonStore())
    for sig in signal_series(bars, dema_length=30, atr_period=10, atr_multiplier=2.0):
        tracker.process_signal("X", "M15", sig)
    live = [(t["entry_time"], t["exit_reason"], t["profit_r"]) for t in tracker.trades if t["exit_price"] is not None]
    back = [(t["entry_time"], t["exit_reason"], round(t["profit_r"], 3)) for t in bt["trades"] if t["exit_price"] is not None]
    assert live == back and len(live) >= 3


# tests/test_dema_supertrend_tracker.py
def test_process_bars_catches_a_stop_hit_while_the_worker_was_down():
    store = JsonStore()
    t = DemaSupertrendTracker(store)
    t.process_signal("XAUUSD", "M15", _sig("t1", trend=1, armed=True, close=100.0, low=99.5, high=100.5, stop=98.0))
    missed = [_sig("t1", trend=1, armed=True, close=100.0, low=99.5, high=100.5, stop=98.0),
              _sig("t2", trend=1, armed=False, close=99.0, low=97.5, high=100.0, stop=98.0),   # stop tocado aqui
              _sig("t3", trend=1, armed=False, close=101.0, low=100.0, high=101.5, stop=98.0)]
    events = DemaSupertrendTracker(store).process_bars("XAUUSD", "M15", missed)
    assert [(k, tr["exit_time"]) for k, tr in events] == [("closed", "t2")]


def test_process_bars_first_sight_only_uses_the_last_bar():
    t = DemaSupertrendTracker(JsonStore())
    history = [_sig("t1", trend=1, armed=True, close=100.0, low=99.5, high=100.5, stop=98.0),
               _sig("t2", trend=1, armed=False, close=101.0, low=100.5, high=101.5, stop=98.0)]
    assert t.process_bars("XAUUSD", "M15", history) == [] and t.trades == []
```

- [ ] **Step 2: Run to verify FAIL** — `ImportError: exit_for` / `AttributeError: process_bars`.

- [ ] **Step 3: Implement** — `exit_for` e `signal_series` em indicators; `run_backtest` passa a usar `exit_for` com `low/high` da barra e, após fechar um trade, **não** dá `continue` (a mesma barra pode abrir o oposto), atualizando o docstring; `process_signal` usa `exit_for`; no worker, `sigs = signal_series(bars)`, `sig = sigs[-1]`, `events = self._dst_tracker.process_bars(symbol, tf, sigs)`. Os alertas de entrada continuam saindo só do `sig` da última barra (lógica de `seen` inalterada).

- [ ] **Step 4: Run to verify PASS** — `py -3.14 -m pytest tests/test_dema_supertrend.py tests/test_dema_supertrend_tracker.py tests/test_dema_supertrend_board.py -q`. Os testes antigos de backtest podem mudar de contagem de trades por causa do stop no pavio; ajustar só asserções de contagem exata, nunca as de direção/filtro DEMA.

- [ ] **Step 5: Commit** — `git add services/dema_supertrend_indicators.py services/dema_supertrend_tracker.py services/ict/alert_worker.py tests/test_dema_supertrend.py tests/test_dema_supertrend_tracker.py` · `git commit -m "fix(dst): single exit rule for backtest and live ledger, replay missed bars"`

---

## Fase 2 — Drex volta a funcionar e passa a ser mensurável

### Task 8: Bateria aceita pela API, convicção com uma só régua

**Achados:** A1, A5, A8. A correção do 422 é **inferida** da mensagem de erro e da única pergunta de score que funciona (`conviction`: `criteria` = rótulos do `legend`, em ordem). Só o Step 5 prova.

**Files:** Modify `services/ai/drex_adapter.py` (L64, 73, 83, 92, 102, 127, 268–276, 347, 526–529, 541) · Test `tests/test_drex_battery.py`, `tests/test_drex_live_contract.py` (novo)

**Interfaces:**
- Produces: toda pergunta `score` tem `criteria == list(legend.values())` (strings). `conviction_index(answer: dict) -> int` = `round(score)` limitado a 0–2 (0 se ausente/inválido); usado para o rótulo **e** como `conviction` passado a `drex_policy`.

- [ ] **Step 1: Failing tests**

```python
def test_every_score_question_uses_string_criteria_matching_its_legend():
    for qs in (battery_questions(), dst_battery_questions()):
        for name, q in qs.items():
            if q["type"] == "score":
                assert q["criteria"] == list(q["legend"].values()), name
                assert all(isinstance(c, str) for c in q["criteria"]), name

def test_conviction_label_and_policy_use_the_same_index():
    answer = {"type": "score", "score": 0.535}              # resposta real (forensic8)
    assert conviction_index(answer) == 1 and _conviction_label(answer) == "media"
    assert drex_policy.evaluate_factors_only({}, conviction_index(answer)).action == "SETUP_A"

def test_scan_symbol_returns_error_when_stamping_fails(monkeypatch):
    monkeypatch.setattr(adapter, "stamp_state", lambda s: (_ for _ in ()).throw(ValueError("x")))
    assert adapter.scan_symbol("XAUUSD", {})["status"] == "error"
```

`tests/test_drex_live_contract.py`, marcado `@pytest.mark.live_provider`: para `battery_questions()` e `dst_battery_questions()`, chamar `_systemone({"symbol": "EURUSD"}, qs, settings.api_key_4(), timeout=30)` e exigir que não levante e que cada pergunta tenha `score` ou `choice` na resposta.

- [ ] **Step 2: FAIL** — `py -3.14 -m pytest tests/test_drex_battery.py -q`.
- [ ] **Step 3: Implement** — trocar os seis `criteria`; `review_idea` e `scan_symbol` passam `conviction_index(...)` à policy; em `scan_symbol`, `stamped = stamp_state(state)` dentro de um `try` próprio antes da chamada, devolvendo `status: error`.
- [ ] **Step 4: PASS.**
- [ ] **Step 5: Prova real (consome 2 chamadas)** — `$env:PROVIDER_SMOKE='1'; py -3.14 -m pytest tests/test_drex_live_contract.py -q` → 2 passed. Se ainda der 422, **parar**: ler o corpo do erro e ajustar o formato antes de seguir para as Tasks 9–10.
- [ ] **Step 6: Commit** — `fix(drex): string criteria for score questions, single conviction index`.

### Task 9: Estado do review ICT com dados reais e falhas persistidas

**Achados:** A4, A7.

**Files:** Modify `services/ai/drex_adapter.py:294-307`, `services/ai/drex_state.py:13`, `services/ict/ai_reviewer.py:306-337` · Test `tests/test_drex_decisions.py`, `tests/test_ict_ai_reviewer.py`

**Interfaces:**
- Produces: `STATE_SCHEMA_VERSION = 2`. `_state_from_idea(idea) -> dict` com chaves: `symbol, timeframe, direction, h4_bias, score, entry` (`levels.entry_ref`), `stop, rr` (`features.rr`), `sweep: {pool, pool_class, wick_atr, raid_bars}`, `structure: {mss_type, displacement_atr, displacement_fvg}`, `zone: {kind, height_atr, retracement, in_ote}`, `killzone, killzone_active` (`gates.killzone_active`), `minutes_to_event` (`features.news_minutes`), `similar: {n, win_rate, exp_r}` (de `idea["probability"]`: `group_n`, `p`, `exp_r`). Só escalares; nenhum `str(dict)`.
- Linha do revisor no caminho Drex: `error = result.get("reason")` quando `status != "valid"`; `summary = f"policy {action}"` e as razões da policy anexadas a `reasons`; falha de `insert_ai_review` vira `logger.warning`. (Fatores não ganham coluna: são deriváveis de `drex_decisions.answers`.)

- [ ] **Step 1: Failing tests** — usar um `REAL_IDEA` copiado da ideia `701c35ec6173c3df` (formato em `forensic8.out.utf8.txt`):

```python
def test_review_state_carries_real_setup_data():
    s = adapter._state_from_idea(REAL_IDEA)
    assert s["entry"] == 61450.2 and s["sweep"]["pool"] == "NYPM_L" and s["rr"] == 2.21
    assert s["killzone_active"] is True and s["similar"] == {"n": 42, "win_rate": 0.2143, "exp_r": -0.312}
    assert "{" not in str(s["sweep"]["pool"]) and stamp_state(s)["state_schema_version"] == 2

def test_review_state_tolerates_a_bare_idea():
    assert adapter._state_from_idea({"symbol": "X"})["entry"] is None

def test_drex_failure_row_has_error_filled(monkeypatch, with_key):
    monkeypatch.setattr(adapter, "_systemone", lambda *a, **k: (_ for _ in ()).throw(TimeoutError()))
    row = AiReviewer(store=FakeStore(), client=FakeClient([])).review_idea(make_idea(), model="drex-max-finance")
    assert row["status"] == "error:timeout" and row["error"]

def test_drex_valid_row_carries_policy_summary(monkeypatch, with_key):   # _systemone -> _battery_answers()
    assert row["summary"].startswith("policy ") and any("SETUP" in r or "STAND_DOWN" in r for r in row["reasons"])
```

- [ ] **Step 2: FAIL** · **Step 3: Implement** · **Step 4: PASS** — `py -3.14 -m pytest tests/test_drex_decisions.py tests/test_ict_ai_reviewer.py tests/test_drex_battery.py -q`.
- [ ] **Step 5: Commit** — `fix(drex): review state v2 from real idea fields, persist failures`.

### Task 10: Gate de risco do DST com contexto, registro e modo sombra

**Achados:** A2, A3. Consertar o 422 (Task 8) faz o gate começar a vetar pela primeira vez, sem nenhuma evidência de que o veto ajuda. Por isso: sombra por padrão, e a decisão fica gravada no trade de papel para comparar depois o R dos GO com o dos NO-GO.

**Files:** Modify `services/dema_supertrend_indicators.py`, `services/ai/drex_adapter.py`, `services/dema_supertrend_tracker.py`, `services/ict/alert_worker.py:747-781`, `config.py:157` · Test `tests/test_dema_supertrend.py`, `tests/test_drex_battery.py`, `tests/test_dema_supertrend_board.py`

**Interfaces:**
- Consumes: `signal_series` (Task 7); `minutes_to_next_event`, `relevant_currencies` (`alert_worker.py` L181); `self.contracts.context()`.
- Produces:
  - `dst_risk_context(bars, sigs) -> dict`: `{"atr_ratio": ATR(12) atual ÷ mediana do ATR das últimas 100 barras, "dema_distance_atr": |close − dema| ÷ ATR, "flips_last_50": int}` (valores `None` se faltar histórico).
  - `drex_adapter.dst_risk_gate(symbol, timeframe, sig, *, risk: dict, minutes_to_event: Optional[int], timeout: float = 15) -> dict` → `{"status": "ok"|"skipped"|"error", "action": "GO"|"NO_GO", "reasons": list[str], "factors": dict}`. Estado enviado: `symbol, timeframe, side, close, minutes_to_high_impact_event` + as três chaves de `risk`. Sempre chama `_log_decision(call_kind="dst_gate", ...)`. Erro ou chave ausente → `action="GO"`.
  - `config.DST_DREX_RISK_GATE_MODE = os.getenv("DST_DREX_RISK_GATE_MODE", "shadow")` (`shadow` | `enforce`).
  - `DemaSupertrendTracker.annotate(trade_id: str, **fields) -> bool` — grava campos no trade e persiste.
- Worker: chama o gate para todo sinal armado; `self._dst_tracker.annotate(trade["id"], gate={"action", "status", "reasons", "mode"})` no trade recém-aberto; só suprime alerta e toast quando `mode == "enforce"` e `action == "NO_GO"`. O trade de papel abre nos dois casos (é a amostra de controle).

- [ ] **Step 1: Failing tests**

```python
def test_risk_context_has_the_three_measures():
    ctx = dst_risk_context(bars, signal_series(bars, dema_length=30))
    assert set(ctx) == {"atr_ratio", "dema_distance_atr", "flips_last_50"} and ctx["atr_ratio"] > 0

def test_gate_sends_risk_state_and_logs_the_decision(tmp_path, monkeypatch):      # _systemone -> news_risk 0.9
    out = adapter.dst_risk_gate("XAUUSD", "M15", _armed_sig(), risk=RISK, minutes_to_event=12)
    assert out["action"] == "NO_GO" and seen_state["minutes_to_high_impact_event"] == 12 and "atr_ratio" in seen_state
    assert get_store().list_drex_decisions(call_kind="dst_gate")[0]["symbol"] == "XAUUSD"

def test_gate_error_is_go_and_logged(tmp_path, monkeypatch):                      # _systemone levanta
    assert out["status"] == "error" and out["action"] == "GO"
    assert get_store().list_drex_decisions(call_kind="dst_gate")[0]["error"]

def test_shadow_mode_never_suppresses_but_records_the_veto(monkeypatch):          # mode=shadow, NO_GO
    assert len(notified) == 1 and store.get_value("dst_trades_state")["trades"][0]["gate"]["action"] == "NO_GO"

def test_enforce_mode_suppresses_the_alert_and_keeps_the_paper_trade(monkeypatch):
    assert notified == [] and store.get_value("dst_trades_state")["trades"][0]["gate"]["mode"] == "enforce"
```

`_run_gate` ganha o parâmetro `mode="enforce"`; `test_risk_gate_blocks_dst_alert` passa a usá-lo.

- [ ] **Step 2: FAIL** · **Step 3: Implement** · **Step 4: PASS** — `py -3.14 -m pytest tests/test_dema_supertrend.py tests/test_drex_battery.py tests/test_dema_supertrend_board.py -q`.
- [ ] **Step 5: Commit** — `feat(dst): risk gate with real context, decision log and shadow mode`.

### Task 11: Calibração usa a primeira decisão válida de cada ideia

**Achados:** A9. **Files:** Modify `services/ai/drex_calibration.py:35-55` · Test `tests/test_drex_calibration.py`

- [ ] **Step 1: Failing tests** — `test_calibration_uses_the_earliest_decision_per_idea` (mesma ideia, p=0.2 antiga e p=0.9 nova → entra 0.2); `test_error_row_does_not_consume_the_idea` (linha de erro mais antiga + linha válida → amostra 1, `skipped_no_prob == 0`). Atualizar `test_calibration_deduplicates_re_reviews_of_the_same_idea` para a nova regra.
- [ ] **Step 2–4:** percorrer `reversed(decisions)`; só marcar a ideia como vista depois de ter probabilidade válida e outcome `alvo`/`stop`.
- [ ] **Step 5: Commit** — `fix(drex): calibrate on the earliest valid decision per idea`.

---

## Fase 3 — Revisor de IA

### Task 12: Um braço fora do ar não para os outros; erro transitório não fica 24 h em cache

**Achados:** C1, C2. **Files:** Modify `services/ict/ai_reviewer.py:274-295, 414-417, 431`, `config.py:198` · Test `tests/test_ict_ai_reviewer.py`

**Interfaces:** `config.ICT_AI_TRANSIENT_CACHE_TTL_HOURS = float(os.getenv(..., "1"))`. Transitórios: `error:timeout`, `error:upstream`, `error:empty_content`, `error:http_429`, `error:http_5xx`. Demais erros seguem `ICT_AI_INVALID_CACHE_TTL_HOURS`.

- [ ] **Step 1: Failing tests**

```python
def test_unavailable_arm_does_not_block_the_others(monkeypatch, with_key):   # 2 braços; breaker aberto só no 1º
    assert reviewer.run_cycle(limit=1) == 1 and store.reviews[0]["model"] == "arm-b"

def test_transient_error_is_retried_after_one_hour(monkeypatch, with_key):   # cache error:timeout de 2 h atrás
    assert reviewer.review_idea(make_idea()).get("cached") is not True

def test_deterministic_error_stays_cached(monkeypatch, with_key):            # cache error:http_422 de 2 h atrás
    assert reviewer.review_idea(make_idea())["cached"] is True
```

- [ ] **Step 2–4:** remover o `any(...)` global; no laço, `continue` para braço indisponível e `return written` quando acabar o orçamento da hora.
- [ ] **Step 5 (operador):** tirar de `ICT_AI_MODELS` os braços mortos — `experientiallabs/hy4` (0 válidos em 92) e `wusrouter/*` (nunca gravaram).
- [ ] **Step 6: Commit** — `fix(ai-reviewer): skip only the unavailable arm, short TTL for transient errors`.

### Task 13: Payload sem campos falsos + prompt v2

**Achados:** C3. Mudar o payload muda o `input_hash`: todas as ideias ativas serão revisadas de novo (custo aceito; é o efeito desejado).

**Files:** Modify `services/ict/review_payload.py:105-139`, `services/ict/ai_reviewer.py:254-265, 272` · Create `services/ict/prompts/review_v2.py` · Test `tests/test_ict_ai_reviewer.py` (os testes de payload já ficam lá, L263–383; atualizar `test_build_payload_contract` e `test_prompt_cited_paths_exist_in_payload` para o payload v2)

**Interfaces:** `session.killzone_now = gates.killzone_active`; novo `session.killzone = idea["killzone"]`; `zone.touches` → `zone.entered = bool(idea.get("zone_entry"))`; `volatility = {"atr_ratio": features.atr_ratio}`; `edgefinder = {"direction": ...}` e novo `setup_score = idea["score"]`; removidos `htf.h4_leg_side`, `location.side`, `volatility.spread_atr`. Revisor chama `build_payload(idea, probability=idea.get("probability"))`. `review_v2.VERSION = "ict-review-v2"`, mesmo contrato de saída do v1; `prompt_for` devolve `review_v2` (v1/v1b ficam só para o histórico).

- [ ] **Step 1: Failing tests**

```python
def test_payload_reads_the_real_idea_fields():
    p = build_payload(REAL_IDEA, probability=REAL_IDEA["probability"])
    assert p["session"]["killzone_now"] is True and p["session"]["killzone"] == "asia_kz"
    assert p["zone"]["entered"] is False and p["stats"]["similar"]["n"] == 42 and p["setup_score"] == REAL_IDEA["score"]
    assert "h4_leg_side" not in p["htf"] and "side" not in p["location"] and "spread_atr" not in p["volatility"]

def test_every_field_the_v2_prompt_cites_exists_in_the_payload():
    cited = set(re.findall(r"\b[a-z_0-9]+(?:\.[a-z_0-9]+)+\b", review_v2.SYSTEM_PROMPT))
    assert cited and cited <= _paths(build_payload(REAL_IDEA, probability=REAL_IDEA["probability"]))
```

- [ ] **Step 2–4** · **Step 5: Commit** — `fix(ai-reviewer): payload v2 with real fields and a prompt that only cites them`.

---

## Fase 4 — Notificação e feed

### Task 14: `sent` verdadeiro só se a mensagem saiu; DST com teto e som próprios

**Achados:** C5, B6. **Files:** Modify `services/ict/notifier.py:45-56, 108-155`, `services/ict/alert_worker.py:730, 787`, `config.py` · Test `tests/test_ict_notifier.py` (novo; instanciar como em `tests/test_ict_idea_tracker.py:144` — `IctNotifier(desktop=True, sound=True, per_day=1, ntfy=False)`; o contador do teto é `n.count`)

**Interfaces:**
- `_toast(...) -> bool`: espera o PowerShell até 8 s; `returncode != 0` → `False` (warning); sucesso → `True` com `logger.info("toast ok")`; timeout → `True` e o reaper continua em thread.
- `notify(...)` → `{"sent": bool, "reason": ..., "channels": {"toast", "sound", "ntfy"}}`. `sent` = toast ou ntfy entregue; só som conta apenas quando desktop e ntfy estão desligados. Falha → `reason="toast_failed"`, sem consumir teto.
- Kinds novos `dst_signal` e `dst_closed`, com entradas próprias em `SOUNDS`, contados em teto separado `config.DST_PUSH_PER_DAY = 30`. Kinds de `HARD_KINDS` deixam de incrementar o contador do teto ICT.

- [ ] **Step 1: Failing tests**

```python
def test_failed_toast_is_not_sent_and_spends_no_budget(monkeypatch):     # _toast -> False, sound on
    out = n.notify("in_zone", "t", ["l"]); assert out == {**out, "sent": False, "reason": "toast_failed"} and n.count == 0

def test_dst_kinds_do_not_spend_the_ict_budget(monkeypatch):             # per_day=1; 3x dst_signal; depois in_zone
    assert n.notify("in_zone", "t", ["l"])["sent"] is True

def test_hard_kinds_do_not_spend_the_soft_budget(monkeypatch):           # per_day=1; target; depois in_zone -> sent
    assert n.notify("in_zone", "t", ["l"])["sent"] is True               # o kind "hard" vem de HARD_KINDS

def test_dst_kinds_have_their_own_sounds():
    assert SOUNDS["dst_signal"] != SOUNDS["armed"] and "dst_closed" in SOUNDS
```

- [ ] **Step 2–4** · **Step 5: Commit** — `fix(notifier): report real delivery, separate DST budget and sounds`.
- [ ] **Step 6: Investigar a causa do toast (sem chute)** — rodar `py -3.14 -m services.ict.notifier` (a) em terminal interativo e (b) do jeito que `run_dashboard.bat` sobe o supervisor; comparar resultado, `powershell.exe` usado e sessão do processo. Registrar o que reproduz o `0x80073D54` antes de propor correção. O log de 12–13/11 não tem nenhuma linha `ict_notifier`: sucesso não era logado, então não dá para afirmar que o problema sumiu.

### Task 15: Chaves do feed sem colisão nem reemissão

**Achados:** C6. **Files:** Modify `services/ict/alert_worker.py:427-435, 573, 861-869` · Test `tests/test_ict_alert_feed_keys.py` (novo, com `SQLiteStore(tmp_path)`)

**Interfaces:** `zone_id` do sweep = `f"sweep:{time}:{pool}"`; do resumo = `f"daily:{day}"`. Para `SWEEP_DETECTED` e `MSS_CONFIRMED`, `_alert` não grava se `self.store.last_alert_at(key)` já existir.

- [ ] **Step 1: Failing tests** — `test_two_pools_swept_on_the_same_bar_get_two_rows`; `test_same_sweep_after_restart_is_not_recorded_twice` (dois workers, mesmo store → 1 linha); `test_daily_summary_key_carries_the_day`.
- [ ] **Step 2–4** · **Step 5: Commit** — `fix(ict): unique feed keys for sweeps and daily summary`.
- [ ] **Step 6:** após reiniciar, `forensic6.py` → sem novas duplicatas de `SWEEP_DETECTED`; conferir se `KILLZONE_*` ainda repete chave (o código atual já inclui o dia; corrigir só se o dado mostrar).

---

## Fase 5 — Fechamento e o que ainda é hipótese

### Task 16: Verificação final

- [ ] `py -3.14 -m pytest -q` → tudo passa; contagem de `drex_decisions WHERE idea_id='id-1'` continua 0.
- [ ] Reiniciar o worker e o revisor. Após 24 h: `forensic5.py` → `ORPHANS=0`; `forensic10.py` → `DST_TRADE_CLOSED` > 0 e nenhum 422 novo; `forensic1.py` → linhas `dst_gate` e `review` válidas em `drex_decisions`; `logs/ict_alerts.log` sem `DST risk gate check failed`.
- [ ] Zerar a leitura de desempenho do DST a partir da data do reparo: os 30 trades fechados anteriores foram gerados com DEMA de 400 barras.

### Backlog — medir antes de mexer

| Hipótese | Como verificar | Critério |
|---|---|---|
| O veto do gate Drex melhora o DST | Comparar R dos trades `gate.action=GO` × `NO_GO` (Task 10) | ≥ 30 trades em cada grupo antes de `enforce` |
| Algum braço de IA discrimina (C4) | Reexecutar `forensic4.py` com payload v2, primeiro review por ideia | ≥ 30 `operar` decididos por braço; `ICT_AI_GATE` fica `false` até lá |
| Score ≥ 70 não seleciona (C7) | `forensic9.py` por faixa de score, com amostra maior | Se continuar sem diferença, trocar o critério de `eligible()` |
| `exp_r` de grupo superestima RR alto (45 ideias com `exp_r>1`) | `forensic7.py`/`forensic9.py`: R realizado por faixa de RR | Limitar RR no cálculo se rr>5 não entregar |
| M15 e H4 perdem, H1 ganha (−7,71R / −7,72R / +9,35R) | Mesmo recorte com mais ideias decididas | Não filtrar timeframe com n < 50 |
| `evaluate` do scan tende a STAND_DOWN (`p_h4 × p_m15` contra 0,60) | Rodar scans reais após a Task 8 e ver a distribuição de ações | — |
| Mute de proteção suprime alvo/stop de ideia já notificada | Teste em `idea_tracker._publish` com ideia notificada e par mutado | Corrigir se o teste confirmar |
| Alerta DST passa pelo mute ICT, mas o toast sai | Teste no bloco DST com `prot_mgr.is_muted=True` | Decidir: DST fora das proteções ICT |
| Vazamento treino/serviço em `confluent`; walk-forward sem purge | Revisão de `services/ict/calibration.py` com teste de data | Antes de o modelo chegar a n=300 |
| `validate_review` (±1e-4) invalida arredondamentos | Contar `status='invalid'` por motivo em `ict_ai_reviews` | — |
| Pine `strategies/dema_supertrend.strategy` diverge do Python (usa `close`, não `hl2`; stop em `close[1]`) | Comparar com o script que o operador usa no TradingView | Decidir qual é a referência |
