# Market Context Producer (AI Agent Lens — integração parcial) Implementation Plan

> **Reconciliação (2026-12-10):** `partially_integrated`. Tasks 1–11 têm evidência de conclusão; Tasks 12–13 permanecem pendentes. Os checkboxes originais não são fonte de verdade. Consulte `docs/STATUS.md` e ADR-007.

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Implementar o produtor determinístico de contexto de mercado `market-context/v1` (`services/context/market_context.py`, puro) e plugar nos três consumidores existentes (gate DST, `_drex_context`, revisor `ict-review-input-v3`), além das correções de Fase 0 que o doc exige como pré-requisito.

**Architecture:** Um módulo puro sobre barras fechadas (sem `MetaTrader5`, sem pandas, sem I/O), reusando `ema`/`wilder_atr` de `services/dema_supertrend_indicators.py` e o padrão fail-open `None` de `services/ict/pairlist.py`. O contexto é congelado em `ict_ideas.features` na detecção e materializado como visão `latest` por `(symbol, tf)` na tabela `kv` do SQLite no fechamento da barra — sem firehose, sem nova tabela, sem novo processo.

**Tech Stack:** Python 3.14 (pytest), FastAPI, SQLite (WAL), sem novas dependências.

**Spec:** `docs/history/AI_AGENT_LENS_ANALISE_INTEGRACAO.md` (§5 H1–H5/H7, §7 Fases 0–3, §8 design mínimo, §9 riscos).

**Revisão técnica:** 2026-11-15, confrontada com o código deste checkout. Nenhuma tarefa de implementação foi executada nesta revisão. As decisões registradas ao final são preservadas. Em divergências internas do esboço da análise, valem as definições explícitas abaixo (warmup independente por indicador, timestamp de servidor identificado, contrato validado no consumo e `state_code` derivado apenas na saída).

**Checklist da revisão documental:**
- [x] Comparar escopo e decisões com a análise de origem.
- [x] Conferir interfaces e caminhos de dados no código atual.
- [x] Corrigir dependências, numeração e critérios de aceitação contraditórios.
- [x] Registrar cobertura e limitações da medição antes da execução.

## Global Constraints

- `services/context/market_context.py` **não** pode importar `MetaTrader5`, `pandas` nem `services.operational_runtime` (extensão do guarda em `tests/test_ict_alert_worker.py:329-343`).
- Osciladores 0–100 e percentuais de anatomia publicados como **`int` arredondado**; razões (`range_atr`, `volume.relative`) e `gap_pct` assinado com `round(x, 2)`. Preços, EMAs e MACD preservam precisão de preço. O prompt deve citar os valores publicados exatamente; arredondamento não garante, sozinho, aprovação em `_validate_text_numbers`.
- `null` explícito em warmup (nunca `0` para "não medido"); `ema_slow = None` com < 200 barras e slope de 5 barras só com >= 205. Cada indicador tem seu próprio warmup. `HIGH_VOLATILITY` continua prioritário quando o percentil estiver disponível; sem evidência suficiente de tendência e sem alta volatilidade, fallback `RANGE` acompanhado dos campos nulos.
- `htf == tf` → `trend.htf_bias = None` + `trend.htf_note = "htf==tf"` (nunca ecoar viés local como confirmação externa).
- `atr_percentile` usa `wilder_atr` (retorna `None` no warmup) **filtrando os `None`**, nunca `engine._atr_series` (preenche warmup com médias parciais).
- Contexto ausente, inválido ou obsoleto não cria veto novo: o gate DST continua usando sua policy atual, que pode vetar pela resposta Drex mesmo sem contexto. Revisor permanece sombra. Validar schema, identidade e tempo antes de consumir `latest`.
- Sem novo processo, banco, worker, fila ou arquivo periódico; nada de VWAP (H8); sem score de 5 fatores (H9); sem webhook (H6/H11); sem firehose (H12).
- Executar testes focados em cada tarefa e, ao integrar, `py -3 -m pytest -q` e `npm run build`, conforme `docs/OFFICIAL_SOURCE_OF_TRUTH.md:23-30`; `py -3.14` nos comandos abaixo pressupõe esse interpretador instalado. A validação operacional inclui navegador, `/health`, `/api/snapshot` e `/api/automation`, mais as rotas ICT alteradas. Confirmar árvore servida: a fonte oficial cita `D:`, ausente neste host; testes neste checkout não provam validação de produção.
- Não mutar `ict-review-input-v2`/`review_v2.py` (ativos em produção na corrida de 6 modelos) — toda adição nasce em `v3`.

## Review Focus

1. **Warmup independente:** 112 barras ainda não fornecem 100 ATRs válidos; 113 fornecem (ATR14). Com 150 barras, EMA200 é nula, mas percentil pode estar válido e determinar `HIGH_VOLATILITY`. → Tasks 4–5.
2. **Precisão e revisão:** MACD de FX menor que 0,01 não vira zero/nulo; texto decimal precisa corresponder ao payload e caminhos precisam existir. → Tasks 4 e 11.
3. **Lookahead de abertura vs. fechamento:** `engine.analyze_symbol(causal=True)`/`replay_symbol` comparam `bar["time"]` (abertura) sem somar duração — barra LTF enxergaria H4 ainda aberta. → Teste no Task 3 (paridade com `backfill.py:54-56`).
4. **`htf == tf`:** `htf_bias` deve ser `null` com `htf_note = "htf==tf"`, não o viés local ecoado. → Teste no Task 5.
5. **Cache parcial/obsoleto e reinício:** schema errado, símbolo divergente, TF faltante e fechamento futuro não alimentam o modelo como dado atual; repetir candle/reiniciar worker não altera contexto congelado nem reescreve `latest` idêntico. → Tasks 6–11.

---

### Task 1: Remover o export de `zones.v1.json` (Fase 0.1 — decisão do operador: remover)

**Files:**
- Modify: `services/ict/alert_worker.py:937-960` (remover `export_zones_contract` e a chamada no ciclo) e `self.last_contract_export` (campo init, se ficar órfão)
- Modify: `README.md` se citar o export de zonas
- Test: `tests/test_zones_export.py`

**Interfaces:**
- Produces: fim da publicação periódica. O arquivo já existente é artefato histórico e não deve ser removido automaticamente por esta tarefa.

- [ ] **Step 1: Write the failing test**

```python
# tests/test_zones_export.py
def test_worker_does_not_write_zones_contract(tmp_path, monkeypatch):
    # worker mínimo com store fake; rodar o ciclo
    # assert: nenhum arquivo zones.v1.json é escrito em SHARED_CONTRACTS_DIR
    # assert: os demais efeitos do ciclo (persistência/status) continuam funcionando
```

- [ ] **Step 2: Run test to verify it fails**

Run: `py -3.14 -m pytest tests/test_zones_export.py -q`
Expected: FAIL (hoje o worker escreve o arquivo)

- [ ] **Step 3: Implement** — remover `export_zones_contract` e sua chamada no ciclo do `alert_worker`; remover `self.last_contract_export` se ficar sem uso; documentar que um arquivo residual não é contrato atualizado.
- [ ] **Step 4: Run test to verify it passes** — `py -3.14 -m pytest tests/test_zones_export.py -q` → PASS
- [ ] **Step 5: Commit** — `git commit -m "perf: remove zones.v1.json periodic export (~250MB/day IO, zero readers)"`

### Task 2: Remover `ICT_MIN_SETUP_SCORE` da configuração (Fase 0.2 — decisão do operador: sair)

**Files:**
- Modify: `config.py:80` (remover a constante)
- Modify: `services/ict/alert_worker.py:974` (`publish_status` ainda acessa `config.ICT_MIN_SETUP_SCORE`)
- Modify: `services/ict/engine.py` (publicar `score_max_attainable=90` junto do score e preservar os pesos/caps atuais)
- Modify: `README.md:80` (remover a documentação que afirma que filtra)
- Test: `tests/test_config_consistency.py`

**Interfaces:**
- Produces: setup com `score_max_attainable=90` e status sem o limiar morto; limiares reais permanecem (`ICT_IDEA_MIN_SCORE = 55`, `ICT_NOTIFY_MIN_SCORE = 70`).

- [ ] **Step 1: Write the failing test**

```python
# tests/test_config_consistency.py
def test_min_setup_score_removed():
    import config
    assert not hasattr(config, "ICT_MIN_SETUP_SCORE")

def test_readme_does_not_document_min_setup_score():
    text = Path("README.md").read_text(encoding="utf-8")
    assert "ICT_MIN_SETUP_SCORE" not in text
```

- [ ] **Step 2: Run to verify FAIL** — `py -3.14 -m pytest tests/test_config_consistency.py -q`; incluir teste funcional de `publish_status()` após retirada da constante e de score/caps preservados.
- [ ] **Step 3: Implement** — remover de `config.py`, status e README; buscar consumidores da chave de status antes da retirada. Publicar o máximo alcançável no resultado do setup, sem normalizar pesos nem alterar limiares (cobre a outra metade da Fase 0.2).
- [ ] **Step 4: Run to verify PASS** — mesmo comando; status publica sem `AttributeError`, score permanece igual e máximo publicado é 90.
- [ ] **Step 5: Commit** — `git commit -m "chore: remove dead ICT_MIN_SETUP_SCORE setting and its README claim"`

### Task 2A: Corrigir `_drex_context` e `_auth_gate` (Fase 0.3a/0.3b)

**Files:**
- Modify: `api/main.py:93` (`_auth_gate`), `api/main.py:1864-1872` (bloco killzone), `api/main.py:1886-1888` (`change_pct_last10`)
- Test: `tests/test_drex_context_api.py`

**Interfaces:**
- Produces: `_drex_context(symbol) -> dict` sem `ModuleNotFoundError`; `ctx["killzone"]` real; `ctx["change_pct_last10"]` = variação das **últimas 10 barras M15** (não 96); `_auth_gate` usa `hmac.compare_digest`.

- [ ] **Step 1: Write the failing test**

```python
# tests/test_drex_context_api.py
def test_auth_gate_uses_constant_time_compare(monkeypatch):
    # OPERATIONAL_REQUIRE_AUTH=True, token válido e inválido → 200/401
    # spy de hmac.compare_digest confirma invocação; testar token ausente/válido/inválido

def test_drex_context_killzone_not_always_none(monkeypatch):
    # monkeypatch em services.trade_enrichment.killzone_status -> {"current": {"name": "london"}}
    # ctx = _drex_context("XAUUSD"); assert ctx["killzone"] == "london"

def test_drex_context_change_pct_last10_is_10_bar_window():
    # 12 barras M15 fake no store; assert ctx["change_pct_last10"] reflete closes[-1] vs closes[-11]
```

- [ ] **Step 2: Run to verify FAIL** — `py -3.14 -m pytest tests/test_drex_context_api.py -q` (killzone == "none"; janela 96)
- [ ] **Step 3: Implement** — (a) remover o import quebrado; (b) usar `hmac.compare_digest` com tokens codificados em UTF-8 (entrada não ASCII não pode causar 500); (c) calcular retorno de dez intervalos M15 como `(closes[-1]/closes[-11]-1)*100`, ou `None` com menos de 11 closes/base zero. Preservar `timeframes.m15.change_pct` da janela de 96 barras usada pelo scan; alterar `ict_ai_drex_query` para consumir a nova chave raiz `change_pct_last10`, hoje sobrescrita pela janela longa. Testar também o estado capturado no adapter, não somente `_drex_context`.
- [ ] **Step 4: Run to verify PASS**
- [ ] **Step 5: Commit** — `git commit -m "fix: drex_context broken import + last10 window; constant-time token compare"`

### Task 3: Corrigir lookahead de abertura em `engine.py` causal (Fase 0.3c, achado E3)

**Files:**
- Modify: `services/ict/engine.py:1207-1213, 1235-1240, 1299-1308` (`analyze_symbol(causal=True)`, `replay_symbol`)
- Test: `tests/test_engine_causal_no_lookahead.py`

**Interfaces:**
- Produces: comparação causal entre fechamentos **dos dois lados**: `bar["time"] + duração(tf)`, usando `ideas.TF_MINUTES` como referência sem criar import circular engine/ideas. Aplicar também ao driver e a cada TF em `replay_symbol`.

- [ ] **Step 1: Write the failing test**

```python
# tests/test_engine_causal_no_lookahead.py
def test_causal_m15_does_not_see_open_h4_bar():
    # H4 bar aberta 00:00 (fecha 04:00); M15 bar 01:00 com displacement que só
    # existiria se a H4 fechada fosse visível.
    # analyze_symbol(..., causal=True) NÃO deve produzir setup que dependa
    # da H4 em formação. Espelhar o fixture do teste de backfill (backfill.py).
```

- [ ] **Step 2: Run to verify FAIL** (setup aparece — lookahead)
- [ ] **Step 3: Implement** — corrigir séries HTF/LTF, `bisect`, driver e `bars_ref`. Remover fallback `window_by_tf[tf] = bars[:1]` quando nenhuma barra fechou (engine.py:1309-1310). Em modo causal, os ramos de histórico curto/sem série não podem reutilizar `bias`, `ref` ou `htf_trend` do HTF completo: calcular todos por prefixo fechado e passar `now` do fechamento avaliado. Testar H4 ainda aberta, igualdade de fechamentos às 04:00, ausência total de HTF fechado e invariância dos resultados antigos ao anexar barras futuras (inclusive trend e níveis).
- [ ] **Step 4: Run to verify PASS** + `py -3.14 -m pytest tests/ -q` (regressão completa)
- [ ] **Step 5: Commit** — `git commit -m "fix(engine): causal replay compares bar CLOSE time, not open (E3)"`

### Task 4: Primitivas puras de `market_context` (Fase 1.1, parte 1)

**Files:**
- Create: `services/context/__init__.py`, `services/context/market_context.py`
- Modify: `tests/test_ict_alert_worker.py:329-343` (estender guarda de imports)
- Test: `tests/test_market_context.py`

**Interfaces:**
- Consumes: `ema`, `wilder_atr` de `services/dema_supertrend_indicators.py:23-87` (assinaturas: `ema(values: list[float], length: int) -> list[float | None]`; `wilder_atr(bars: list[dict], length: int) -> list[float | None]`).
- Produces (exatas, usadas pelo Task 5):
  - `candle_anatomy(bar: dict, prev: dict | None, atr: float | None) -> dict` — chaves: `dir` ("bull"/"bear"/"doji"), `body_pct: int | None`, `upper_wick_pct: int | None`, `lower_wick_pct: int | None`, `close_position_pct: int | None`, `range_atr: float | None` (`round(x,2)`), `gap_pct: float | None` (`round(x,2)`), `closed_above_prev_high: bool | None`, `closed_below_prev_low: bool | None`, `pattern: str` (enum fechado: `"NONE"|"BULL_ENGULF"|"BEAR_ENGULF"|"PIN_BULL"|"PIN_BEAR"|"INSIDE"|"DOJI"`), `exhaustion_risk: bool | None` (`range_atr > 2.5`, nulo quando range_atr indisponível).
  - `ema_stack(closes: list[float], fast=20, mid=50, slow=200) -> dict` — `ema_fast/ema_mid/ema_slow: float | None`, `stack: "BULLISH"|"BEARISH"|"MIXED"|None`, `slow_slope: "RISING"|"FALLING"|"FLAT"|None` (compara `ema_slow[-1]` vs `ema_slow[-6]`).
  - `rsi(closes: list[float], period=14) -> int | None`
  - `macd_hist(closes: list[float]) -> tuple[float | None, bool | None]` — EMA12−EMA26, sinal EMA9 da série válida, histograma com precisão original (unidade de preço); primeiro hist em 34 closes, comparação em 35. Zero é válido; `None` somente se indisponível. Não depende de `tick`, ausente da assinatura.
  - `adx_di(bars: list[dict], period=14) -> tuple[int | None, int | None, int | None]` (adx, di_plus, di_minus — Wilder suavizado)
  - `atr_percentile(bars: list[dict], period=14, lookback=100) -> int | None` — percentrank do ATR atual sobre os últimos `lookback` valores **não-nulos** de `wilder_atr`; `None` se < `lookback` valores válidos.

**Definições numéricas:** percentil = `round(100 * count(x <= atual) / lookback)` na janela válida incluindo o atual; empates contam (série ATR constante resulta 100), comportamento a registrar na medição de regime. RSI Wilder usa 14 deltas (15 closes); série flat = 50, só ganhos = 100, só perdas = 0. ADX usa 14 períodos de suavização de TR/DM e 14 DX válidos; denominador zero retorna DI/ADX zero após warmup. `range_atr` de cada candle usa ATR do seu próprio prefixo, nunca ATR da última barra para toda a sequência. Em range zero, percentuais de anatomia e `range_atr` com ATR zero são nulos. Precedência de padrões: DOJI (corpo <= 10% do range), engolfo de corpos opostos (contém corpo anterior, ao menos uma borda estrita), INSIDE (high <= anterior e low >= anterior), PIN (pavio dominante >= 2×corpo e >= 60% do range, fechamento no terço oposto), NONE. Range zero é DOJI; expansão `>2.5` sinaliza risco, não comprova exaustão sozinha.

- [ ] **Step 1: Write the failing tests** — sintéticos determinísticos: RSI de série crescente pura ≈ 100; `candle_anatomy` de barra engolfe → `BULL_ENGULF`; `atr_percentile` com 120 barras e ATR final no topo → ≥ 90; guardas de import (`import services.context.market_context` não puxa `MetaTrader5`/`pandas` — inspecionar `sys.modules`).
- [ ] **Step 2: Run to verify FAIL** — `py -3.14 -m pytest tests/test_market_context.py -q`
- [ ] **Step 3: Implement** — funções puras conforme assinaturas; zero I/O; seguir o estilo de `services/ict/pairlist.py` (retornar `None` em janela insuficiente).
- [ ] **Step 4: Run to verify PASS**
- [ ] **Step 5: Commit** — `git commit -m "feat(context): pure market-context primitives (rsi/macd/adx/atr-percentile/anatomy)"`

### Task 5: `classify_regime` + `market_context()` + `state_code` (Fase 1.1, parte 2)

**Files:**
- Modify: `services/context/market_context.py`
- Test: `tests/test_market_context.py` (novos testes no mesmo arquivo)

**Interfaces:**
- Consumes: todas as funções do Task 4; `volume_ratio` no padrão `engine.py:975-981` (volume da barra avaliada / SMA20 dos volumes anteriores; `None` se soma 0).
- Produces (exatas, usadas por Tasks 6–9):
  - `classify_regime(close: float, ema_slow: float | None, ema_slow_prev5: float | None, adx: int | None, atr_pct: int | None) -> str` — precedência fixa: percentil disponível >=90 → `"HIGH_VOLATILITY"`; senão, com EMA atual/anterior e ADX disponíveis, `close > ema_slow and ema_slow > ema_slow_prev5 and adx >= 20` → `"TREND_UP"`; espelho → `"TREND_DOWN"`; senão `"RANGE"`. Campos ausentes impedem somente o ramo que depende deles.
  - `market_context(symbol: str, timeframe: str, bars: list[dict], *, htf: str | None = None, htf_bias: str | None = None, atr: float | None = None, structure: dict | None = None, levels: dict | None = None, candle_count: int = 5, atr_lookback: int = 100) -> dict` — envelope: `schema="market-context/v1"`, `schema_version=1`, `symbol` broker, `timeframe` maiúsculo, `time` (ISO do fechamento no relógio do servidor = abertura + duração, **sem sufixo Z**), `time_basis="server"`, `candle` com OHLC, `candles` (últimas `candle_count`, mais recente primeiro, `bars_ago`), `regime`, `trend`, `momentum`, `strength`, `volatility` (`volatility_state`: <50→0, [50,75)→1, [75,90)→2, >=90→3; `None`→`None`), `volume` (`source="tick_volume"`, leitura de `tick_volume` ou `volume` do bridge), `structure`, `levels`. Estrutura/níveis são snapshots canônicos já calculados pelo engine, passados explicitamente; sem eles usar níveis/sweeps nulos e pivôs/viés via fachada SMC. PDH/PDL vêm de `engine.reference_levels` do prefixo HTF fechado e calendário canônico, não do máximo/mínimo de 96 barras H1. `atr` opcional afeta somente ATR/anatomia atual; percentil continua vindo da série Wilder.
  - `state_code(ctx: dict) -> str` — `"CTX|SYMBOL|TF|REGIME|RSInn|ADXnn|Ax.x|Pnn"`, A = `candle.range_atr`, com `null` → `"NA"`. Adicionado somente ao serializar resposta/log/UI; nunca incluído no objeto congelado ou em `kv`.
  - `htf == timeframe` → `trend["htf_bias"] = None`, `trend["htf_note"] = "htf==tf"`.

- [ ] **Step 1: Write the failing tests** — 4 regimes e prioridade de alta volatilidade mesmo com EMA ausente; 112/113/150/200/205 barras conforme warmups; `htf==tf`; sequência com ATR por candle; PDH/PDL em virada de dia; dados vazios, não finitos, timestamps duplicados/fora de ordem e TF desconhecido rejeitados com `ValueError` (adaptadores capturam); pureza sem mutação das barras; determinismo; `state_code` exato e ausente do contexto persistível. Testar limites 49/50/74/75/89/90 de volatilidade.
- [ ] **Step 2: Run to verify FAIL**
- [ ] **Step 3: Implement** — montagem do dict conforme §8 do spec (contrato compacto com enums fechados); sem VWAP; sem campo de decisão.
- [ ] **Step 4: Run to verify PASS** + suíte completa
- [ ] **Step 5: Commit** — `git commit -m "feat(context): market_context() producer + deterministic regime tree + state_code"`

### Task 6: Fixture de contrato + leitor versionado (Fase 1.3)

**Files:**
- Create: `shared-contracts/market_context.v1.json` (exemplo gerado do fixture de teste, `schema: "market-context/v1"`)
- Create: `services/context/reader.py`
- Test: `tests/test_context_reader.py`

**Interfaces:**
- Produces: `validate_context(doc: dict) -> list[str]` e `validated_context(doc: object) -> dict | None`, usados em **todo consumo de kv/features**, sem carregar o fixture em runtime. Exigir `schema="market-context/v1"` e `schema_version=1`, campos obrigatórios, enums/tipos/faixas, números finitos (`bool` não é número aceito), horário e TF válidos; fallback `None`. Fixture é apenas exemplo de teste/documentação.

- [ ] **Step 1: Failing test** — fixture válido → 0 erros; `schema: "market-context/v2"` → erro; `regime: "CHOP"` → erro de enum.
- [ ] **Step 2: FAIL** → **Step 3: implement** (validação por enum fechado + checagem de tipos int/float/null; sem jsonschema, stdlib only) → **Step 4: PASS**
- [ ] **Step 5: Commit** — `git commit -m "feat(context): market-context/v1 fixture + versioned reader"`

### Task 7: Plugar o produtor no `alert_worker` (Fase 1.4)

**Files:**
- Modify: `services/ict/alert_worker.py` (ciclo bar-gated ~linhas 356-386; congela em `features` ~linha 982 do engine → feito via chamada no worker, não no engine)
- Modify: `config.py` (`ICT_CONTEXT_ENABLED = True`, `ICT_CONTEXT_CANDLES = 5`, `ICT_CONTEXT_ATR_PERCENTILE_LOOKBACK = 100`)
- Test: `tests/test_alert_worker_context.py`

**Interfaces:**
- Consumes: `market_context()` (Task 5); `store.set_value(key, value)` / `store.get_value(key, default)` (`services/storage/sqlite_store.py:959-963`).
- Produces: (a) anexar cópia profunda a `setup.features["context"]` **antes** de `upsert_setups` e `tracker.on_setups`, para `idea_from_setup` herdar snapshot; nunca substituir contexto de ideia já existente; setups cujo `detected_bar_time` antecede a barra atual exigem prefixo até a detecção e HTF causal correspondente, nunca `latest` futuro; (b) `kv["ict_market_context_latest:<broker_symbol>"] = {"schema_version": 1, "symbol": broker_symbol, "canonical_symbol": canonical, "server_utc_offset_hours": offset, "timeframes": {"M15": ctx, ...}}`, mesclando TFs existentes. Uma leitura bounded por símbolo; sem reserializar universo inteiro; (c) `bars_since_sweep`/`bars_since_mss` calculados por índices dos eventos canônicos de `tf_result` e barras, não por timestamps de notificação ou consultas à tabela alerts. Ausência de evento observável = `None`.
- **Idempotência e leitura:** comparar snapshot materializado antes de escrever; mesmo fechamento/conteúdo não regrava inclusive após reinício. Guardar atualização de cada TF, preservar outros TFs em ciclos parciais, e não avançar marcador de sucesso se falhar. O produtor usa só entradas explícitas; flags/config entram via argumentos. Expor saúde de publicação sem engolir erros silenciosamente.
- Gate: tudo sob `config.ICT_CONTEXT_ENABLED`; se `False` ou exceção → segue sem `features["context"]` (fail-open).

- [ ] **Step 1: Failing test** — worker com store fake e 210 barras: ideia contém contexto do fechamento de detecção; `get_value("ict_market_context_latest:XAUUSD")` tem TF; atualização só M15 preserva H1/H4 e contexto antigo da ideia; repetição/reinício sem nova barra não escreve; flags desligadas não publicam nem consomem cache residual; falha do produtor preserva detecção; contador de `GET_RATES` igual ao baseline. Cobrir setup antigo encontrado no bootstrap e timestamps de contexto <= detecção.
- [ ] **Step 2: FAIL** → **Step 3: implement** (chamada única por fechamento, dentro do bloco bar-gated existente — zero `GET_RATES` adicional) → **Step 4: PASS**
- [ ] **Step 5: Commit** — `git commit -m "feat(worker): freeze market context into idea features + materialize latest in kv"`

### Task 8: Endpoint `GET /api/ict/context/{symbol}` (Fase 1.5)

**Files:**
- Modify: `api/main.py` (novo endpoint, junto dos demais `/api/ict/*`)
- Test: `tests/test_context_endpoint.py`

**Interfaces:**
- Consumes: chave por símbolo do Task 7, validada pelo Task 6. Resolver alias/canônico para broker pelo mapeamento já publicado pelo worker, nunca equiparar símbolos apenas por uppercase. Chaves de TF em contrato/API sempre maiúsculas; adapters legados convertem para minúsculas na fronteira.
- Produces: `GET /api/ict/context/{symbol}` → `200 {"symbol": ..., "timeframes": {"M15": ctx, ...}, "freshness": {"M15": "fresh"|"stale"}, "status": "ok"|"unavailable"}`; ausente/inválido/desligado → `timeframes={}`, `status="unavailable"`. Uma leitura de kv por símbolo resolvido, zero barras/zonas/alerts; custo proporcional ao payload desse símbolo, não ao universo. `state_code` acrescentado na resposta, sem persistir.
- **Freshness:** fechamento em relógio servidor convertido com offset do envelope; rejeitar futuro, marcar stale se idade > duração do TF + 120 s. Sem offset confiável, indisponível para decisões. Cache stale pode aparecer na API identificado, mas não é injetado como atual no Drex. Contexto congelado de ideia é histórico, validado contra detecção, sem TTL de relógio atual.

- [ ] **Step 1: Failing test** — TestClient: cache válido → 3 TFs; vazio/schema errado → unavailable; cache parcial preserva TF válido; alias resolve mesmo broker; stale/futuro/offset ausente tratados conforme acima; spy garante zero consultas de barras.
- [ ] **Step 2: FAIL** → **Step 3: implement** → **Step 4: PASS**
- [ ] **Step 5: Commit** — `git commit -m "feat(api): O(1) market context endpoint from materialized kv view"`

### Task 9: Consumidor 1 — gate DST com regime medido (Fase 2.1)

**Files:**
- Modify: `services/ai/drex_adapter.py:637-685` (`dst_risk_gate`) e `services/ict/alert_worker.py` (chamada do gate e cache local por fechamento)
- Test: `tests/test_dst_gate_context.py`

**Interfaces:**
- Consumes: `dst_risk_gate(..., market_context: dict | None = None)` preserva os parâmetros atuais. Worker repassa snapshot correspondente ao **TF e fechamento do sinal DST**; quando esse TF não foi produzido pelo ciclo ICT, calcular com as barras DST já carregadas e memoizar por fechamento, sem `GET_RATES` adicional.
- Produces: `state["market_context"]` compacto com `schema`, `time`, `regime`, `volatility_state` e `atr_percentile` medidos. Não converter `RANGE` em `reversao` nem `HIGH_VOLATILITY` em `caotico`: são enums diferentes da bateria/policy. As perguntas devem distinguir fatos medidos de fatores inferidos; a policy continua recebendo somente as respostas atuais.

**Decisão do operador (§10.2, L438):** **sem** pré-filtro determinístico `ICT_REGIME_BLOCK`. O regime medido apenas **alimenta o Drex** (fato real no `state`); o veto continua sendo decisão da `drex_policy.evaluate_risk_gate` com a resposta do modelo. Medição do efeito fica no Task 12 (relatório), sem gate ligado.

- [ ] **Step 1: Failing tests** — (a) `_systemone` fake recebe `state["market_context"]` com regime/volatility_state/atr_percentile medidos; (b) contexto ausente/inválido/stale/TF divergente → bloco omitido, chamada HTTP e policy continuam como hoje; (c) nenhum caminho novo retorna `NO_GO` sem resposta do Drex; (d) incluir TF DST fora dos TFs ICT e verificar zero requisições extras.
- [ ] **Step 2: FAIL** → **Step 3: implement** → **Step 4: PASS**
- [ ] **Step 5: Commit** — `git commit -m "feat(drex): DST gate sends measured regime/volatility_state from market context"`

### Task 10: Consumidor 2 — `_drex_context` lê a visão materializada (Fase 2.2)

**Files:**
- Modify: `api/main.py:1808-1873` (`_drex_context`)
- Modify: `services/ict/alert_worker.py` (materializar `drex_summary` por TF junto ao contexto, com `last_close`, `change_pct`, `range_position_pct`, `change_pct_last10` M15 e `window_bars`; mesma janela/semântica do fallback)
- Test: `tests/test_drex_context_api.py` (extensão)

**Interfaces:**
- Consumes: leitor comum de kv dos Tasks 6–8 (chamada Python, sem HTTP interno).
- Modify também: `services/ai/drex_adapter.py:414-545` — `query_asset` e `scan_symbol` montam estado por allowlist e hoje descartam `market_context`. Incluir explicitamente o bloco medido nos dois caminhos.
- Produces: `ctx["market_context"] = {"M15": ctx_dict, ...}` validado e fresco. Manter semântica de `timeframes` legado: materializar junto ao snapshot os resumos de closes das janelas 96/48/42 e `change_pct_last10` (11 closes M15). Não substituir contagem de 12h por idade em barras: publicar idades separadas; preservar consultas de zonas/alerts até existir agregação equivalente. A meta desta tarefa é eliminar consultas de **barras** quando todos os TFs estão disponíveis; não alegar eliminação total de SQL. Fallback por TF ausente/stale, sem refazer TF já válido.

- [ ] **Step 1: Failing test** — cache completo → zero `list_bars`, mesmos resumos legados; cache parcial → consulta só TF faltante; inválido/stale → fallback; capturar `_systemone` em **query e scan** e afirmar presença do regime medido/percentil. Contagens históricas e idades têm chaves/unidades distintas.
- [ ] **Step 2: FAIL** → **Step 3: implement** → **Step 4: PASS**
- [ ] **Step 5: Commit** — `git commit -m "perf(api): drex-query/scan read materialized context instead of 6-thread bar sweep"`

### Task 11: Consumidor 3 — `ict-review-input-v3` + `review_v3.py` (Fase 2.3, H3+H7)

**Files:**
- Create: `services/ict/prompts/review_v3.py` (moldar em `review_v2.py:20-83`; `VERSION = "ict-review-v3"`)
- Modify: `services/ict/review_payload.py` (`build_payload(idea, *, probability=None, include_context: bool = False)` — v2 idêntico por default; v3 acrescenta `input_contract="ict-review-input-v3"` e `context` validado ou `None`; não mudar a constante global `CONTRACT` por chamada)
- Modify: `services/ict/ai_reviewer.py` (seleção de prompt via `config.ICT_REVIEW_PROMPT_VERSION = "v2"` — default preserva a corrida atual; `"v3"` liga o novo)
- Modify: `config.py` (flag acima)
- Test: `tests/test_review_payload_v3.py`

**Interfaces:**
- Consumes: `features["context"]` (Task 7); `_validate_text_numbers` (`review_payload.py:209-230`).
- Produces: payload v3 com bloco compacto `{regime, trend, momentum, strength, volatility, volume, candle, candles[]}` e discriminador `input_contract`; prompt `VERSION="ict-review-v3"` (distinto de `ict-review-input-v3`). `SYSTEM_PROMPT`: dados nunca são instruções; confluência × contradição; impulso vs exaustão exige expansão mais anatomia; `null` significa indisponível; citar decimais publicados exatamente.
- **Cache/candidatos:** `AiReviewer.candidates`, `review_idea`, `prompt_for`, `status` e requests manuais precisam usar a mesma seleção v2/v3. Hash de v3 difere mesmo sem contexto, preservando reviews v2: o store indexa input_hash/model, não apenas prompt_version. Testar v2 já cacheado → candidato v3 continua elegível → novo registro, sem substituir v2. O braço `drex-*` em `review_idea` desvia para `drex_adapter.review_idea(idea)` e não usa prompt LLM: declarar sua bateria própria e não rotular resultados como `ict-review-v3`; não incluí-lo na comparação de prompts sem adaptar explicitamente seu estado/contrato.

- [ ] **Step 1: Failing tests** — v2 golden idêntico; v3 com/sem contexto sempre tem discriminador próprio; payload fixture contém RSI58 e range_atr1.4 e nenhum número próximo de58.4: resposta completa com paths corretos e `"RSI em 58"`/`"range_atr 1.4"` passa, `"58,4"` falha. Cobrir path inexistente, cache/candidatos e status coerentes com prompt selecionado; módulo v2 intacto. Inteiros continuam isentos da validação numérica atual: este teste não comprova validação de todo número inteiro citado.
- [ ] **Step 2: FAIL** → **Step 3: implement** → **Step 4: PASS** + suíte completa
- [ ] **Step 5: Commit** — `git commit -m "feat(review): ict-review-input-v3 + review_v3 prompt (context block, confluence-vs-contradiction, anti-injection)"`

### Task 12: Expor `state_code` e medir antes de ligar gates (Fase 2.4 + Fase 3)

**Files:**
- Modify: `api/main.py` e `services/ict/alert_worker.py` (state_code por símbolo/TF na resposta de contexto e logs existentes; não uma string global ambígua em `/api/ict/health`)
- Modify: `src/pages/IctAlerts.jsx` (mostrar state_code no cabeçalho do ativo/TF selecionado, com freshness)
- Modify: `services/ict/backfill.py`, `services/ict/analysis.py` (opção explícita de medir contexto causal; reusar produtor e anexação antes de `idea_from_setup`)
- Create: `docs/reports/2026-11-15-regime-gate-measurement.md` (protocolo/resultados, com pendências explícitas quando não medidos)
- Test: `tests/test_context_endpoint.py` (extensão)

**Interfaces:**
- Consumes: `state_code(ctx)` (Task 5); `backfill.py` replay causal (Task 3 corrige o pré-requisito E3).

- [ ] **Step 1: Failing test** — resposta por símbolo/TF inclui state_code derivado, store não o contém; replay gera contextos com tempo <= detecção e não muda ao anexar futuro; baseline sem opção preserva resultado atual. Smoke visual cobre seleção de TF e cache stale.
- [ ] **Step 2: FAIL** → **Step 3: implement** → **Step 4: PASS**
- [ ] **Step 5: Medir** — o backfill atual não passa pelo worker e não produz esse contexto: integrar a opção antes de alegar comparação. Usar snapshot SQLite de pesquisa em caminho explícito; não rodar CLI padrão que persiste resultados no banco operacional. Comparar baseline e cenário de veto em replay completo (sobreposição de ideias pode mudar), com split temporal, cobertura/warmup, N por regime/ativo/TF, expectativa em R, drawdown, operações suprimidas e incerteza fora da amostra. Medir tempo do produtor e quantidade de queries/bytes de kv. Para v2/v3, usar ideias pareadas, mesmos modelos LLM e budgets, registrar tokens, retries e inválidos por versão; chamadas reais e custos pertencem à execução futura. Sem amostra, registrar **não medido**, sem inventar melhoria. Nenhum gate é ligado nem v3 promovido por esta tarefa.
- [ ] **Step 6: Commit** — `git commit -m "feat(api): state_code triage view + regime-gate measurement report"`

### Task 13: Cobertura documental e envelope de alertas (Fase 0.4, H4)

**Files:** `README.md`, `docs/IA.md`, `services/ict/alert_worker.py`, `services/ict/idea_tracker.py`, `tests/test_ict_alert_worker.py`, `tests/test_ict_ideas.py`.

**Interfaces:** contratos EdgeFinder ausentes devem ser documentados como indisponíveis com fallback; não executar export de dados para preencher artificialmente a lacuna. H4 adiciona envelope **aditivo** aos pontos de emissão ICT/DST existentes: `schema="ict-alert/v1"`, `event` igual ao tipo atual, `symbol`, `timeframe`, `time` derivado do candle/evento de mercado e `payload` contendo campos medidos. Sem tempo de mercado conhecido, `time=None`, nunca hora de publicação mascarada. Preservar campos legados, IDs, cooldown e chaves de dedupe; manter o envelope no payload JSON já suportado, sem migração.

- [ ] **Step 1:** testar alertas ICT/DST com envelope consistente e campos antigos preservados; duplicar evento não cria segunda notificação; fixture/stale não gera alerta.
- [ ] **Step 2:** `py -3.14 -m pytest tests/test_ict_alert_worker.py tests/test_ict_ideas.py -q` → falha pelo envelope ausente.
- [ ] **Step 3:** integrar envelope em todos os emissores relevantes e documentar origem/cadência real dos contratos e campo derivado state_code.
- [ ] **Step 4:** mesmo comando → PASS; executar suíte/build final e verificar UI consumidora.
- [ ] **Step 5:** revisar diff e commit dos arquivos explícitos desta tarefa.

## Cobertura, dependências e limites

- Fase 0: Tasks 1, 2, 2A, 3 e 13. H1/Fase 1: Tasks 4–8. Três consumidores: Tasks 9–11. H3/H7: Task 11. H4: Task 13. H5 e Fase 3: Task 12. Fase 4 excluída pelas decisões registradas.
- Ordem: 4 → 5 → 6 → 7 → 8; 9 depende de 5–7; 10 de 2A e 6–8; 11 de 6–7; 12 exige 3 e 9–11. Task 2 inclui alteração do status no mesmo commit que remove a constante.
- Os passos abreviados FAIL → implementar → PASS significam executar os testes indicados em **Files/Test**, registrar falha pelo comportamento esperado e executar novamente após a alteração. Não são testes preenchidos apenas com comentários: implementar fixtures/asserts antes da mudança. Usar arquivos explicitamente no staging para preservar trabalho alheio.
- Anatomia do M5 no momento de `na_zona`/`confirmada` (§5.4.1 da análise) é **adiada explicitamente**: contexto de detecção não representa candle de confirmação. Exige snapshot separado no lifecycle e comparação causal própria antes de entrar no payload. O plano não pode alegar ter resolvido essa lacuna ao entregar somente LTF na detecção.
- Materialização de `/api/ict/ai/command` e `/api/storage` (§5.1) permanece melhoria independente de polling; não é resultado deste produtor. A leitura materializada aqui elimina queries de barras, mantendo as consultas necessárias de zonas/alertas.

---

## Decisões do operador (respondidas, vinculantes)

1. **TradingView não será usado como segunda fonte** → Fase 4/ingestão (H6) descartada, não implementada.
2. **`ICT_REGIME_BLOCK`** → seguir L438: alimentar o Drex/revisor com regime medido primeiro; **nenhum veto determinístico agora** — só após ganho fora da amostra comprovado no Task 12.
3. **`ICT_MIN_SETUP_SCORE`** → **sai** da configuração e do README (Task 2).
4. **Export `zones.v1.json`** → **removido** (Task 1), não apenas throttled.

## Não-metas (do spec §6, vinculantes)

Sem indicador Pine/TradingView; sem score de 5 fatores; sem `history.jsonl`/`latest.json`; sem persistir pacote por candle (H12); sem novo processo/banco/worker/fila; sem endpoint de ingestão (H6 descartado pelo operador); sem features novas no modelo de calibração.
