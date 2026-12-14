# Aba de Backtesting Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Criar a aba dedicada **Backtesting** do dash ligando o cliente React ao backend genérico de backtest já mergeado na integração (execução, detalhe, histórico/comparador e matriz), sem alterar o backend.

**Architecture:** Página nova `src/pages/BacktestTab.jsx` registrada em `src/main.jsx` (lazy + hash `#backtesting`, padrão das demais abas), composta pelo formulário de execução (`POST /api/backtest/run`), painel de detalhe (`GET /api/backtest/{run_id}`), o histórico F1 já existente (`BacktestHistory.jsx`, reutilizado — não duplicado) e a matriz derivada (`GET /api/backtest/matrix`). Toda decisão de payload/formatação fica em módulos puros novos (`src/backtestRunForm.js`, `src/backtestDetail.js`) testáveis com `node --test`, no padrão de `src/backtestCompare.js`.

**Tech Stack:** React 19 + Vite 8 (sem `npm test` — Node chamado direto), FastAPI existente (bridge-only, sem MT5 na API), SQLite de runs já existente. Nenhuma dependência nova.

**Spec:** `docs/superpowers/specs/2026-12-08-backtest-contract-v1.md` (contrato canônico v1 + Sharpe v1) e `docs/superpowers/plans/2026-12-07-backtest-modular-generico.md` §F1/F3 (somente leitura — backend já executado nessas frentes). Este plano cobre apenas o front; F4/batch está fora (ver Não-objetivos).

**Status:** `planned` (revisão 2026-12-14). Checkbox marcado não prova conclusão; estado final vai para `docs/STATUS.md` na Task 6.

**Local de execução:** pasta oficial `C:\Users\aland\Metatrader Dash\MT5-Dash` (determinação do operador em 2026-12-14: sair de worktrees externas; não criar worktree nova fora da pasta original). O plano não altera branches, não limpa árvore suja e não executa merges por conta própria.

## Base obrigatória (revisada em 2026-12-14)

- **Base de código:** `integration/consolidate-features` @ `0842f0a` (código herdado de `c4f1161` + merge research `b3fda76`; conferir o HEAD real na Task 1). O backend genérico entrou pela merge commit `c9b8925` (`merge: feat/backtest-modular-generico into integration`).
- **Merge do backtest verificado em 2026-12-14:** `git merge-base --is-ancestor feat/backtest-modular-generico integration/consolidate-features` → exit `0`; `services/backtest_adapters.py`, `services/backtest_contract.py`, `services/backtest_matrix.py`, `services/backtest_batch.py`, `src/pages/BacktestHistory.jsx` e `src/backtestCompare.js` existem em `integration/consolidate-features`; as quatro rotas `/api/backtest/run`, `/api/backtest/runs`, `/api/backtest/matrix`, `/api/backtest/{run_id}` estão em `api/main.py`; busca por marcadores de conflito nos arquivos de backtest/API/front não encontrou nenhum.
- **A base antiga `feat/backtest-modular-generico` @ `01b74bf` no worktree externo `.../worktrees/459cfb/backtest-modular-generico` está supersedida.** Não implementar naquela worktree.
- **Pré-condição operacional ainda pendente:** em 2026-12-14 a pasta oficial está em `fix/api-zombie-consolidated` @ `9d6bcd7`, com árvore suja (75 entradas em `git status --porcelain --untracked-files=all`), e a branch `integration/consolidate-features` não está checkout em lugar nenhum (a worktree `integration-consolidate` está em `fix/research-baseline-signature` @ `71140b6`). Conforme ADR-019 e o plano `docs/superpowers/plans/2026-12-12-consolidation-cleanup.md`, a implementação só começa depois que a pasta oficial estiver limpa na branch de integração (ou com exceção registrada pelo operador); a Task 1 é um gate e para se não estiver.

## Global Constraints

- Backend somente leitura: nenhum arquivo `services/backtest*`, `services/backtest/**`, `api/main.py` ou migration é alterado por este plano. Se um endpoint faltar, registrar e parar (Task 1), não inventar rota.
- Execução na pasta oficial conforme determinação do operador; preservar alterações locais preexistentes; nunca `git add -A` (commit por arquivo, como nas tasks). Se a árvore não estiver limpa ou o HEAD não for a integração, parar na Task 1.
- Fonte de dados do run: cache de barras fechadas do worker via API (`_dst_bars`); POST síncrono com teto de **5000 barras** (`BacktestRunRequest.bars le=5000`); a API nunca inicia MT5 (ADR-001, `docs/DECISIONS.md`).
- **Custos obrigatórios:** `spread`, `commission`, `swap`, `slippage` sempre presentes no payload — zero é permitido, omissão vira run `failed` (`services/backtest_adapters.py:_validate_costs`). A UI nunca omite as quatro chaves.
- Janela = **últimas N barras do cache** (o request não tem `from`/`to`); o rótulo do formulário deve dizer isso. Warmup é separado pelo motor, não pela UI.
- Estatísticas canônicas: taxas são frações 0..1; `null` renderiza `—`/`N/D`, **nunca** `0.00`. `profit_factor=null` vem acompanhado de `pf_state` (`no_losses`/`no_trades`/`all_breakeven`). O `canonical_stats` real da integração publica `closed_trades, open_trades, wins, losses, breakeven, unrated, forced_end, win_rate, profit_factor, pf_state, gross_win, gross_loss, total, total_r` (e `unit`); `expectancy_r`/`max_drawdown_r` ficam em `native_stats` do motor (DST/KST), não em `canonical_stats` — não prometer esses campos no detalhe canônico.
- Unidade: R e moeda nunca misturados. DST/KST são unidade `R` e têm **`risk_stats: null`** por contrato (Sharpe v1 §S8 proíbe Sharpe em R) — a UI exibe "não aplicável", não um número.
- Matriz: destaque `best` só vem do backend (exige `n >= n_min` e janela única); a UI apenas reflete `best`/`note`/`mixed_window`, nunca calcula vencedora no cliente. Resposta real: `{cells:[{strategy,symbol,timeframe,direction,unit,n,total_r,total,input_hash,mixed_window,quality,sharpe,best,note}],n_min,exclusions}`.
- Falha de execução = run persistido `status:"failed"` com `error:{code,message}` e HTTP 200; erro de validação HTTP (422) e run não encontrado (404) são exceções do `api()` (`src/lib.jsx:3`, `err.status`). Nenhum dos dois casos exibe linha de zeros como se fosse resultado.
- Backtest não é execução real, ganho comprovado nem aceite operacional (regra do `AGENTS.md`); a aba mantém texto-helper explícito nesse sentido, como já faz `Strategies.jsx`.
- Validação desta entrega: `py -3.14 -m pytest -q` (subconjunto backtest nas tasks), `node --test tests/backtest_*.test.mjs` e `node --test tests/*.test.mjs`, `npm run build`. Smoke em navegador real somente com autorização do operador (não iniciar MT5/stack só para validar UI).
- Registro AEI: **não se aplica** a esta tarefa — nenhum estratégia/indicador foi analisado; é wiring de UI sobre contrato já aceito (mesmo precedente de `docs/STATUS.md:71`). Nenhum AEI novo é criado.
- Fora de escopo explícito: a CLI do laboratório ORB (`tools/orb_research.py` / `services/orb_research/**`, na branch/worktree `feat/orb-reversal-backtest-lab`) e o laboratório ORB-fade não são consumidos por esta aba; o desenho ORB proíbe UI/API nesta fase.

## Review Focus

1. **Run `failed` (200 com `error`) vs. erro HTTP:** pessoa operando espera ver *por que* falhou (`BACKTEST_ERROR` + mensagem); zeros fantasiados seriam lidos como empate. → Teste na Task 3 (`backtestDetail` devolve linhas de erro, não stats) e na Task 5 (painel mostra alerta, sem tabela canônica).
2. **`risk_stats: null` em todo run DST/KST (unidade R):** pessoa espera Sharpe; mostrar `0.00` fingiria desempenho médio. Deve aparecer "N/D — Sharpe só em moeda (contrato §S8)". → Teste na Task 3.
3. **Célula `mixed_window=true` ou `n < n_min`:** pessoa espera o rótulo "amostra insuficiente"/"janelas mistas" e **nenhum** destaque de vencedora. → formatação na Task 3; matriz consome `best` do backend na Task 5.
4. **`profit_factor: null` / `win_rate: null`** (sem losses, sem trades fechados): pessoa espera `—` com `pf_state` explicado, não `Infinity`, `NaN` ou `0%`. → Teste na Task 3 (reusa `fmtRate`/`num` de `backtestCompare.js`/`lib.jsx`).
5. **Custos vazios no formulário:** o backend rejeita omissão — a UI deve forçar as 4 chaves (0 explícito = "sem custo") e bloquear submit com erro legível, não deixar virar run `failed` silencioso. → Teste na Task 2.

---

## File Structure

Base: pasta oficial `C:\Users\aland\Metatrader Dash\MT5-Dash` em `integration/consolidate-features` limpa (ver Base obrigatória). Todos os caminhos abaixo são relativos à raiz do repositório.

| Arquivo | Ação | Responsabilidade |
|---|---|---|
| `src/backtestRunForm.js` | Criar | Módulo puro: metadados de parâmetros por estratégia, defaults, `validateRunForm`, `buildRunPayload` |
| `src/backtestDetail.js` | Criar | Módulo puro: linhas de stats canônicas, `riskStatsText`, meta do run, trades (últimos 50), linhas da matriz |
| `src/pages/BacktestTab.jsx` | Criar | Composição da aba: formulário → POST → detalhe; detalhe sob demanda; histórico; matriz |
| `src/pages/BacktestHistory.jsx` | Modificar (mínimo) | Ganhar props opcionais `onOpen(runId)` e `refreshKey` (compatível com uso atual) |
| `src/pages/Strategies.jsx` | Modificar (mínimo) | Remover import e embutimento de `<BacktestHistory/>` (histórico passa a viver só na aba); console DST legado e `BacktestView` intocados |
| `src/main.jsx` | Modificar | Lazy import, entrada em `TABS` (`backtesting`), `case` em `renderTab` |
| `tests/backtest_run_form.test.mjs` | Criar | Testes Node do módulo de formulário (Task 2) |
| `tests/backtest_detail.test.mjs` | Criar | Testes Node do módulo de detalhe/matriz (Task 3) |
| `tests/test_backtest_ui_contract.py` | Modificar | Estender o contrato de UI existente: arquivos novos + rodar os dois `.test.mjs` novos (padrão atual do arquivo) |

Fora de escopo de arquivo: `src/backtestCompare.js` (reutilizar `fmtRate`, `num` indireto via `lib.jsx`, `compareRuns`), `src/lib.jsx`, `src/styles.css` (reutilizar `Panel`/`Table`/`Badge`/`.filters`/`.helper`/`.error`; classes verificadas em `src/styles.css`; classe nova só se a Task 4 provar ausência — grep antes).

### Contratos consumidos (verificados no HEAD da integração, não alterar)

```text
POST /api/backtest/run            body BacktestRunRequest → envelope persistido (200 sempre; falha = status "failed")
  strategy: "dst"|"kst" (Literal minúsculo) · symbol: string 1..32 · timeframe: string = "M15"
  bars: int 1..5000 = 1500 · params: {} · execution: {} · costs: {spread, commission, swap, slippage} (4 chaves obrigatórias)
GET  /api/backtest/runs?strategy=&symbol=&timeframe=&status=&limit=50&offset=0 → {items,total,limit,offset}
GET  /api/backtest/{run_id}       → envelope completo | 404 "Run {id} não encontrado"
GET  /api/backtest/matrix?n_min=10&limit=200 → {cells:[{strategy,symbol,timeframe,direction,unit,n,total_r,total,input_hash,mixed_window,quality,sharpe,best,note}], n_min, exclusions}
```

Envelope relevante ao front (de `services/backtest_adapters.py:_envelope`): `run_id, status (succeeded|failed), error {code,message}|null, strategy, symbol, timeframe, direction, unit:"R", progress, source, ranking_key, versions{engine,strategy,adapter}, params, execution, costs, input_hash, data_snapshot, data_quality{requested_bars,served_bars,truncated,coverage,warmup_covered,context_valid,gaps}, native_stats, canonical_stats{unit,closed_trades,open_trades,wins,losses,breakeven,unrated,forced_end,win_rate,profit_factor,pf_state,gross_win,gross_loss,total,total_r}, risk_stats (null em DST/KST), trades[], warnings[]`.

Parâmetros de motor aceitos hoje (o adapter repassa `params` exceto `version`): DST — `dema_length=200, atr_period=12, atr_multiplier=3.0, exit_mode="flip", min_hold_bars=0` (`services/dema_supertrend_indicators.py:run_backtest`); KST — subconjunto exposto `preset="Default", smooth_len=21, band_factor=2.0, atr_len=13, spike_proof=true` (demais chaves do motor ficam no default do engine, omitidas do payload). `execution` vai `{}`: DST/KST aplicam a própria regra de saída documentada (stop-first intrabar); a UI **não** oferece toggle de política que o motor não aplica.

---

### Task 1: Gate de base — confirmar integração e baseline verde

**Files:**
- Nenhum arquivo alterado (verificação). Se este plano não existir na árvore de execução, copiar `docs/superpowers/plans/2026-12-12-backtesting-tab.md` antes de prosseguir.

**Interfaces:**
- Consumes: `integration/consolidate-features` com o merge `c9b8925` e HEAD atual contendo o backend genérico.
- Produces: evidência de baseline (contagens) registrada no relatório da execução; desbloqueia a Task 2.

- [ ] **Step 1: Confirmar pasta oficial, branch, HEAD e arquivos do backend**

Run:
```powershell
Set-Location 'C:\Users\aland\Metatrader Dash\MT5-Dash'
git branch --show-current
git log -1 --oneline
Test-Path services/backtest_adapters.py, services/backtest_contract.py, services/backtest_matrix.py, src/pages/BacktestHistory.jsx, src/backtestCompare.js
git merge-base --is-ancestor feat/backtest-modular-generico integration/consolidate-features; $LASTEXITCODE
```
Expected: pasta oficial; branch `integration/consolidate-features`; HEAD contendo `c9b8925` (atual observado `0842f0a`); todos os `Test-Path` `True`; exit code `0`. Se a pasta não estiver limpa na integração ou faltar arquivo → **parar**: base errada (provavelmente `fix/api-zombie-consolidated` ou worktree externa); não portar backend dentro deste plano.

- [ ] **Step 2: Confirmar as quatro rotas sem iniciar MT5/stack**

Run:
```powershell
py -3.14 -c "import api.main as m; rotas=[r.path for r in m.app.routes]; print([r for r in rotas if 'backtest' in r])"
```
Expected: contém `/api/backtest/run`, `/api/backtest/runs`, `/api/backtest/matrix`, `/api/backtest/{run_id}` (e o alias legado `/api/dema-supertrend/backtest`). Importar `api.main` não carrega MetaTrader5 (há teste disso em `tests/test_backtest_api.py:test_api_import_does_not_load_mt5`).

- [ ] **Step 3: Baseline verde (backend + front atual)**

Run:
```powershell
py -3.14 -m pytest tests/test_backtest_api.py tests/test_backtest_ui_contract.py tests/test_backtest_matrix.py tests/test_backtest_runs_persistence.py tests/test_persisted_backtests.py -q
node --test tests/backtest_compare.test.mjs
npm run build
```
Expected: pytest verde, Node verde, build concluído. Registrar as contagens observadas (não reutilizar contagens de outro HEAD). Qualquer falha pré-existente é registrada como baseline (não corrigir disfarçado de feature); sem baseline, parar.

- [ ] **Step 4: Registrar `git status --porcelain --untracked-files=all`**

Anotar a contagem e os arquivos modificados preexistentes no relatório. A execução não toca neles; commits das tasks seguintes são por arquivo nomeado. Em 2026-12-14 a pasta oficial estava suja e fora da integração; se persistir, parar antes de editar.

---

### Task 2: Módulo puro do formulário de execução

**Files:**
- Create: `src/backtestRunForm.js`
- Test: `tests/backtest_run_form.test.mjs`

**Interfaces:**
- Consumes: nada (módulo puro, sem React, sem fetch).
- Produces:
  - `STRATEGY_PARAMS`: `{dst: [{key,label,type,default}...], kst: [...]}` — DST: `dema_length` (200), `atr_period` (12), `atr_multiplier` (3), `exit_mode` select `flip` (única opção v1), `min_hold_bars` (0); KST: `preset` select `Default`, `smooth_len` (21), `band_factor` (2), `atr_len` (13), `spike_proof` checkbox (true).
  - `COST_KEYS = ['spread','commission','swap','slippage']`
  - `defaultRunForm(strategy = 'dst')` → `{strategy, symbol:'XAUUSD', timeframe:'M15', bars:1500, params:{...defaults da estratégia}, costs:{spread:0,commission:0,swap:0,slippage:0}}`
  - `validateRunForm(form)` → `string[]` de erros (vazio = válido): símbolo vazio/>32; `bars` não inteiro ou fora de `1..5000`; qualquer custo ausente/`vazio`/não numérico/<0; parâmetro numérico preenchido inválido.
  - `buildRunPayload(form)` → body exato do `BacktestRunRequest`: `strategy` minúscula, símbolo `trim().toUpperCase()`, `timeframe` como selecionado, `bars` inteiro, `params` só com chaves preenchidas da estratégia escolhida (checkbox boolean vai como boolean; omitidos usam default do motor), `execution: {}`, `costs` **sempre** com as 4 chaves numéricas.

- [ ] **Step 1: Escrever o teste falhando**

```js
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { buildRunPayload, defaultRunForm, validateRunForm } from '../src/backtestRunForm.js';

test('payload dst sempre carrega os 4 custos (zero explícito)', () => {
  const p = buildRunPayload(defaultRunForm('dst'));
  assert.deepEqual(p.costs, { spread: 0, commission: 0, swap: 0, slippage: 0 });
  assert.equal(p.strategy, 'dst');
  assert.equal(p.execution && Object.keys(p.execution).length, 0);
});

test('custo vazio é erro de validação, não omissão', () => {
  const f = defaultRunForm('dst'); f.costs.spread = '';
  assert.ok(validateRunForm(f).some((e) => e.includes('spread')));
});

test('bars acima do teto 5000 é erro, não clamp silencioso', () => {
  const f = defaultRunForm('dst'); f.bars = 5001;
  assert.ok(validateRunForm(f).length > 0);
});

test('trocar estratégia troca só os params dela', () => {
  const p = buildRunPayload({ ...defaultRunForm('kst'), symbol: ' eurusd ' });
  assert.equal(p.symbol, 'EURUSD');
  assert.equal(p.params.smooth_len, 21);
  assert.equal('dema_length' in p.params, false);
});
```

- [ ] **Step 2: Rodar e ver falhar**

Run: `node --test tests/backtest_run_form.test.mjs`
Expected: FAIL (`Cannot find module '../src/backtestRunForm.js'` ou export inexistente).

- [ ] **Step 3: Implementar `src/backtestRunForm.js`**

Assinaturas e regras exatas do bloco Interfaces acima. Sem DOM, sem `fetch`, sem imports além de nenhum. Coerção numérica só depois da validação (payload assume form válido).

- [ ] **Step 4: Rodar e ver passar**

Run: `node --test tests/backtest_run_form.test.mjs`
Expected: PASS (4/4). Inclui o Review Focus 5.

- [ ] **Step 5: Commit**

```powershell
git add src/backtestRunForm.js tests/backtest_run_form.test.mjs
git commit -m "feat(backtest): pure run-form module (payload, costs, validation)"
```

---

### Task 3: Módulo puro de detalhe e matriz

**Files:**
- Create: `src/backtestDetail.js`
- Test: `tests/backtest_detail.test.mjs`

**Interfaces:**
- Consumes: `fmtRate` de `src/backtestCompare.js`; envelope do run e células da matriz como dicts crus do backend.
- Produces:
  - `canonicalRows(run)` → linhas `{key,label,value}` na ordem de `compareRuns` para os campos canônicos reais (`closed_trades, open_trades, breakeven, unrated, forced_end, win_rate, profit_factor, total_r`), com `pf_state` anexado à linha do `profit_factor` quando `profit_factor == null`; valores crus (formatação fica no JSX com `num`/`fmtRate`), `null` preservado. (`max_drawdown_r`/`expectancy_r` não existem em `canonical_stats` do HEAD atual; ficam fora das linhas canônicas.)
  - `riskStatsText(run)` → se `run.risk_stats` é object com `sharpe_state`: texto com o valor/state; se `null` (unidade R): exatamente `'N/D — Sharpe só em moeda (contrato §S8)'`. Nunca string numérica a partir de null.
  - `metaRows(run)` → `[{label,value}]` com versões (`versions.engine/strategy/adapter`), `input_hash` truncado (12), `data_snapshot` truncado ou `—`, `source`, `ranking_key`, `unit`, e `data_quality`: `requested_bars`, `served_bars`, `truncated` (Sim/Não), `coverage` (`fmtRate`), `gaps` (contagem).
  - `errorText(run)` → `null` se `run.status !== 'failed'`; senão `` `${error.code}: ${error.message}` `` (sem tolerar `error` ausente — `'BACKTEST_ERROR: erro desconhecido'`).
  - `recentTrades(run, limit = 50)` → últimos `limit` trades do envelope (ordem original preservada) + campo derivado usado pelo JSX: retorno `{rows, total}`.
  - `matrixRows(matrix)` → `matrix.cells` mapeadas para `{key strategy|symbol|tf|direction|unit, strategy, symbol, timeframe, direction, unit, n, total, totalLabel ('Total R' se unit==='R' senão 'Total'), sharpe (null → 'N/D'), janela: mixed_window ? 'janelas mistas' : 'única', quality, best, note}` — **sem** recalcular vencedora: `best`/`note` copiados do backend.

- [ ] **Step 1: Escrever o teste falhando**

```js
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { canonicalRows, errorText, matrixRows, recentTrades, riskStatsText } from '../src/backtestDetail.js';

const failed = { status: 'failed', error: { code: 'BACKTEST_ERROR', message: 'custos obrigatórios ausentes: swap' } };
const rRun = { status: 'succeeded', unit: 'R', risk_stats: null,
  canonical_stats: { unit: 'R', closed_trades: 12, open_trades: 1, wins: 6, losses: 6, breakeven: 0, unrated: 2, forced_end: 0,
    win_rate: null, profit_factor: null, pf_state: 'no_losses', total_r: 3.4 } };

test('run failed expõe erro estruturado, não stats zeradas', () => {
  assert.equal(errorText(failed), 'BACKTEST_ERROR: custos obrigatórios ausentes: swap');
  assert.equal(errorText(rRun), null);
});

test('risk_stats null em unidade R vira N/D explicado', () => {
  assert.match(riskStatsText(rRun), /N\/D/);
});

test('nulos canônicos preservados com pf_state', () => {
  const pf = canonicalRows(rRun).find((r) => r.key === 'profit_factor');
  assert.equal(pf.value, null);
  assert.equal(pf.note, 'no_losses');
});

test('trades recentes limitam sem perder a contagem total', () => {
  const run = { trades: Array.from({ length: 80 }, (_, i) => ({ i })) };
  assert.equal(recentTrades(run).total, 80);
  assert.equal(recentTrades(run).rows.length, 50);
});

test('matriz não elege vencedora: best/note vêm do backend', () => {
  const rows = matrixRows({ n_min: 10, cells: [
    { strategy: 'DST', symbol: 'XAUUSD', timeframe: 'M15', direction: 'both', unit: 'R', n: 3,
      total: 1.5, total_r: 1.5, mixed_window: true, quality: 0.9, sharpe: null, best: false, note: 'amostra insuficiente' }] });
  assert.equal(rows[0].best, false);
  assert.equal(rows[0].janela, 'janelas mistas');
  assert.equal(rows[0].sharpe, 'N/D');
});
```

- [ ] **Step 2: Rodar e ver falhar**

Run: `node --test tests/backtest_detail.test.mjs`
Expected: FAIL (módulo inexistente). Cobre Review Focus 1–4 no nível puro.

- [ ] **Step 3: Implementar `src/backtestDetail.js`**

Somente as funções do bloco Interfaces; importar apenas `fmtRate` de `./backtestCompare.js` (para `coverage`). Nenhum campo novo é calculado a partir de stats (nada de totalR somado na UI). `canonicalRows` lê apenas `run.canonical_stats`; não promova `native_stats` a canônico.

- [ ] **Step 4: Rodar e ver passar**

Run: `node --test tests/backtest_detail.test.mjs`
Expected: PASS (5/5).

- [ ] **Step 5: Commit**

```powershell
git add src/backtestDetail.js tests/backtest_detail.test.mjs
git commit -m "feat(backtest): pure detail/matrix formatting (null-safe, R/money-safe)"
```

---

### Task 4: Registrar a aba e montar o shell reutilizando o histórico

**Files:**
- Create: `src/pages/BacktestTab.jsx` (shell inicial: seções Histórico + placeholder das seções das Tasks 5 — sem formulário ainda)
- Modify: `src/pages/BacktestHistory.jsx` (props opcionais, ver abaixo)
- Modify: `src/main.jsx` (lazy import + `TABS.backtesting` + `case 'backtesting'`)

**Interfaces:**
- Produces: `BacktestTab({ health })` (padrão das outras páginas; `health` aceito e não usado no shell). Em `main.jsx`: `const BacktestTab = lazy(() => import('./pages/BacktestTab.jsx'))` (junto aos lazy imports atuais, linhas ~11–19), `TABS.backtesting = { label: 'Backtesting', icon: '🧪' }` logo após `strategies` (linha ~52), e `case 'backtesting': return <BacktestTab health={health} />;` no `renderTab` junto ao `case 'strategies'` (linha ~165) — o hash `#backtesting` passa a funcionar pelo `tabFromHash` genérico existente.
- `BacktestHistory` ganha props opcionais sem mudar o comportamento quando ausentes: `onOpen` (se presente, a célula do run_id vira botão "Detalhe" que chama `onOpen(run.run_id)`; sem ela, comportamento atual) e `refreshKey` (entra nas dependências do `useEffect` de carga; default `0`).

- [ ] **Step 1: Confirmar classes/tokens existentes antes de criar CSS**

Run:
```powershell
Select-String -Path src/styles.css -Pattern '\.filters|\.helper'
```
Expected: ambas encontradas (usadas por `BacktestHistory.jsx` hoje). Se faltar alguma, anotar — não criar CSS novo nesta task sem registrar o motivo.

- [ ] **Step 2: Editar `BacktestHistory.jsx` (mínimo)**

Adicionar `onOpen = null, refreshKey = 0` à desestruturação de props na linha 8 atual; incluir `refreshKey` no array de dependências do `useEffect` (linha 42 atual: `[filters, offset, refreshKey]`); na célula `run_id` (linha 96 atual), renderizar `<button type="button" onClick={() => onOpen(run.run_id)}>Detalhe</button>` quando `onOpen` existir, mantendo `<code>` quando ausente. Nenhuma outra mudança (filtros, paginação e comparador intactos).

- [ ] **Step 3: Criar o shell `src/pages/BacktestTab.jsx`**

```jsx
import React from 'react';
import BacktestHistory from './BacktestHistory.jsx';

export default function BacktestTab() {
  return <BacktestHistory />;
}
```

- [ ] **Step 4: Registrar a aba em `src/main.jsx`**

Três edições pontuais exatamente como no bloco Interfaces (import lazy ao lado dos demais, entrada em `TABS` após `strategies`, `case` no `renderTab`).

- [ ] **Step 5: Verificar**

Run:
```powershell
npm run build
node --test tests/backtest_compare.test.mjs tests/ict_lazy_pages.test.mjs
```
Expected: build OK (chunk da aba gerado), testes verdes. Aba acessível por `#backtesting` mostrando o histórico atual.

- [ ] **Step 6: Commit**

```powershell
git add src/pages/BacktestTab.jsx src/pages/BacktestHistory.jsx src/main.jsx
git commit -m "feat(backtest): register Backtesting tab with history shell"
```

---

### Task 5: Formulário de execução, detalhe do run e matriz na aba

**Files:**
- Modify: `src/pages/BacktestTab.jsx` (completa; substitui o shell da Task 4)
- Modify: `src/pages/Strategies.jsx` (remover import e `<BacktestHistory symbol={symbol} timeframe={timeframe} />` da linha 331 atual; import na linha 5 atual)

**Interfaces:**
- Consumes: `defaultRunForm`/`validateRunForm`/`buildRunPayload`/`STRATEGY_PARAMS` (Task 2); `canonicalRows`/`riskStatsText`/`metaRows`/`errorText`/`recentTrades`/`matrixRows` (Task 3); `api`, `Panel`, `Table`, `Badge`, `num` de `../lib.jsx`; `fmtRate` de `../backtestCompare.js`.
- Produces: aba com quatro seções, nesta ordem:
  1. **Novo backtest** — form controlado a partir de `defaultRunForm('dst')`: estratégia (select DST/KST; trocar reinicializa `params` da estratégia), símbolo (texto), timeframe (select `M5,M15,M30,H1,H4`), barras (número, máx. 5000, com texto "últimas N barras fechadas do cache"), parâmetros dinâmicos de `STRATEGY_PARAMS` (número/select/checkbox), custos (4 inputs numéricos, placeholder `0`, rótulo "0 = sem custo"), `execution` fixo `{}` sem UI. Erros de `validateRunForm` em lista `role="alert"` e botão desabilitado enquanto houver erro ou submit em andamento.
  2. **Resultado/detalhe** — aparece após submit ou clique em "Detalhe" no histórico: `Badge` de status + estratégia + unidade; se `errorText(run)`: alerta com o erro e **sem** tabela de stats; senão tabela canônica (`canonicalRows`, `win_rate` via `fmtRate`, demais via `num`, `null` → `—`), linha `riskStatsText`, meta (`metaRows`), e `Table` dos últimos 50 trades (`recentTrades`) com cabeçalho indicando o total. Submit usa `api('/api/backtest/run', {method:'POST', body: JSON.stringify(buildRunPayload(form))})`; o envelope retornado (200, inclusive `failed`) vai direto para o detalhe e incrementa `refreshKey` do histórico. Exceção do `api()` (422/404/rede) vira `detailError` textual — nunca stats.
  3. **Histórico de backtests** — `<BacktestHistory onOpen={openRun} refreshKey={historyKey} />` (filtros/paginação/comparador existentes, sem reimplementar).
  4. **Matriz de adesão** — carrega `GET /api/backtest/matrix?n_min=10` ao montar e após cada submit; `Table` de `matrixRows` com `best` como `Badge` "melhor (n≥10)" só quando `best===true`, `note` visível nas demais, `sharpe` nulo como `N/D`. Erro de carga mostra mensagem localizada, sem derrubar a aba.
- Rodapé-helper obrigatório (cópia adaptada da já usada em `Strategies.jsx`): "Backtest sobre barras fechadas do cache, em múltiplos de R — leitura histórica, não execução real nem promessa de resultado."

- [ ] **Step 1: Remover o histórico embutido em `Strategies.jsx`**

Apagar a linha do import (`import BacktestHistory from './BacktestHistory.jsx';`, linha 5 atual) e o elemento `<BacktestHistory symbol={symbol} timeframe={timeframe} />` (linha 331 atual). Não tocar no console DST, `BacktestView`, `evaluate`/`backtest` legados nem no alias `/api/dema-supertrend/backtest`. Confirmar com `Select-String -Path src/pages/Strategies.jsx -Pattern BacktestHistory` → nenhuma ocorrência.

- [ ] **Step 2: Implementar `BacktestTab.jsx` completo**

Estrutura única de componente com estado: `form`, `errors`, `submitting`, `detail`, `detailError`, `matrix`, `historyKey`. Handlers: `onStrategy` (troca params via `defaultRunForm`), `onField`/`onParam`/`onCost` (atualizam e revalidam), `submit` (POST acima), `openRun(runId)` (`api(`/api/backtest/${runId}`)`, 404 → `detailError`), `loadMatrix`. Sem polling (o POST é síncrono; nada de `createPoller`). Sem estado global: recarregar a aba recarrega histórico/matriz do backend.

- [ ] **Step 3: Verificar build e testes puros**

Run:
```powershell
npm run build
node --test tests/backtest_compare.test.mjs tests/backtest_run_form.test.mjs tests/backtest_detail.test.mjs
py -3.14 -m pytest tests/test_backtest_api.py tests/test_persisted_backtests.py -q
```
Expected: tudo verde. (Renderização/listagem fina é manual, Task 6 — não há infra de teste de componente neste repo.)

- [ ] **Step 4: Commit**

```powershell
git add src/pages/BacktestTab.jsx src/pages/Strategies.jsx
git commit -m "feat(backtest): run form, run detail and matrix in the Backtesting tab"
```

---

### Task 6: Contrato de UI, suíte completa e fechamento documental

**Files:**
- Modify: `tests/test_backtest_ui_contract.py` (estender, não substituir o teste existente)
- Modify: `docs/superpowers/plans/2026-12-12-backtesting-tab.md` (status — este arquivo, na árvore de execução)
- Modify: `docs/STATUS.md` (somente na árvore de execução, se existir lá com a mesma estrutura de seções)

**Interfaces:**
- Consumes: tasks 2–5 concluídas.
- Produces: `test_backtest_tab_wiring_and_pure_modules` em `tests/test_backtest_ui_contract.py` afirmando: `src/backtestRunForm.js`, `src/backtestDetail.js`, `src/pages/BacktestTab.jsx` existem; `src/main.jsx` contém `backtesting` e `BacktestTab`; `src/pages/Strategies.jsx` **não** contém `BacktestHistory`; e os dois arquivos Node novos (`tests/backtest_run_form.test.mjs`, `tests/backtest_detail.test.mjs`) passam via `subprocess.run(["node","--test",...])` (mesmo padrão do teste atual). É um teste de fiação — o comportamento rico continua nos `.test.mjs`.

- [ ] **Step 1: Estender `tests/test_backtest_ui_contract.py`**

Adicionar o teste acima, preservando `test_compare_module_and_node_tests_exist` intacto. Rodar até verde:

Run: `py -3.14 -m pytest tests/test_backtest_ui_contract.py -q`
Expected: PASS (2 testes).

- [ ] **Step 2: Suíte completa da frente**

Run:
```powershell
py -3.14 -m pytest tests/test_backtest_api.py tests/test_backtest_ui_contract.py tests/test_backtest_matrix.py tests/test_backtest_runs_persistence.py tests/test_persisted_backtests.py -q
node --test tests/backtest_*.test.mjs
node --test tests/*.test.mjs
npm run build
```
Expected: tudo verde, com as contagens anotadas para o relatório (não reutilizar contagem de outro commit).

- [ ] **Step 3: Smoke manual (somente com autorização do operador)**

Com a stack já autorizada em execução: abrir `#backtesting`; rodar um DST pequeno (ex.: XAUUSD M15, 300 barras, custos 0) e conferir: envelope no detalhe, histórico atualizado, matriz recarregada; abrir o run pelo "Detalhe"; provocar um erro de validação (símbolo vazio) e conferir que nada vira zeros. Se não houver autorização, registrar "smoke não executado" — build+testes não são aceite operacional, e o status final deve dizer isso.

- [ ] **Step 4: Fechamento documental no padrão do repo**

Atualizar a linha **Status:** deste plano (`implemented_offline` — nunca `accepted` sem smoke) e acrescentar a `docs/STATUS.md` (árvore de execução) uma linha na tabela de vigentes: item "Aba de Backtesting — front sobre o backend genérico (`integration/consolidate-features`)", evidência = comandos/contagens do Step 2 + commit, limite = "sem smoke/aceite operacional". Não criar ADR (nenhuma decisão arquitetural nova) nem AEI (ver Global Constraints).

- [ ] **Step 5: Commit final**

```powershell
git add tests/test_backtest_ui_contract.py docs/superpowers/plans/2026-12-12-backtesting-tab.md docs/STATUS.md
git commit -m "docs(backtest): close front tab plan with offline evidence"
```
(omitir `docs/STATUS.md` do `git add` se, na árvore de execução, o arquivo não tiver a estrutura esperada — registrar o motivo no relatório).

---

## Não-objetivos (com critério de reabertura)

- **Batch/otimização (F4):** `services/backtest_batch.py:run_matrix` existe, mas **não há endpoint** — UI de batch exigiria rota nova (mudança de backend, fora deste plano). Reabrir quando existir `POST /api/backtest/batch` serializado com limite de combinações.
- **Engine genérico/F2** (`services/backtest/facade.py`): estratégias além de DST/KST só entram quando o factory as marcar `certified` (ADR-6 do plano-mãe §F2); o `<select>` de estratégia desta aba lista somente `dst`/`kst` enquanto o request literal for esse.
- **Sharpe na UI para DST/KST:** proibido pelo contrato §S8 (`risk_stats: null`); reabrir somente para runs em moeda com `sharpe_state:"ok"`.
- **Exportar/compartilhar run, equity chart, replay barra a barra:** nenhum endpoint atual sustenta; reabrir com o endpoint correspondente.
- **Remover o console legado em `Strategies.jsx`:** (`/api/dema-supertrend/backtest`): continua como atalho rápido da estratégia; esta aba não o substitui nem o remove (compatibilidade já testada em `tests/test_backtest_api.py:test_dst_alias_keeps_stats_trades_and_run_id`).
- **CLI/UI do laboratório ORB-fade:** `tools/orb_research.py` e `services/orb_research/**` pertencem à frente `feat/orb-reversal-backtest-lab` (offline research G1–G3; o desenho proíbe UI/API nessa fase). Não são importados, chamados nem exibidos por esta aba; reabrir somente com decisão própria de produto/API e merge separado.

## Histórico de revisões do plano

| Data | Versão | Resumo |
|---|---|---|
| 2026-12-12 | 1.0 | Plano inicial do front ligado ao backend genérico; base obrigatória era o worktree externo `feat/backtest-modular-generico` @ `01b74bf`. |
| 2026-12-14 | 1.1 | Base atualizada para `integration/consolidate-features` @ `0842f0a` após verificar que o merge `c9b8925` de `feat/backtest-modular-generico` já está na integração (ancestralidade exit 0, rotas/arquivos presentes, sem conflitos). Removida a base em worktree externa; Task 1 vira gate da pasta oficial na integração limpa; contrato de `canonical_stats` corrigido para os campos reais do HEAD (`expectancy_r`/`max_drawdown_r` ficam em `native_stats`); referências de linha atualizadas; ORB CLI explicitamente fora de escopo. Nenhuma implementação foi feita nesta revisão. |

## Self-Review

- **Cobertura da spec:** contrato v1 §Input→formulário (Task 2/5, com a limitação janela-por-N explicitada); §Statistics→detalhe null-safe (Task 3/5, limitado aos campos canônicos realmente emitidos); §Run persisted→meta/versões/qualidade (Task 3/5); §Adhesion key/matriz→Task 5; Sharpe v1→`riskStatsText` N/D para R (Task 3) e consumo passivo de `ok`. F1/F3 do plano-mãe: histórico+comparador (reuso), matriz (Task 5). F4: fora, registrado acima.
- **Step scan:** todo step verificável com comando+saída esperada ou texto de UI literal; nenhuma linha "TBD/tratar edge cases". A única decisão deixada ao implementador é a cosmética interna do JSX (classes existentes), que não muda contrato.
- **Consistência de tipos:** `strategy` minúscula no payload (`dst`/`kst`) vs. maiúscula no envelope (`DST`/`KST`) — usado assim nas Tasks 2/3/5; filtros do histórico já usam maiúsculas no backend (aceitos). Nomes: `buildRunPayload`, `validateRunForm`, `defaultRunForm`, `canonicalRows`, `riskStatsText`, `metaRows`, `errorText`, `recentTrades`, `matrixRows` — idênticos entre Interfaces, testes e Tasks 5/6.
- **Review Focus:** 5 itens mapeados — (1) Task 3 `errorText` + Task 5 sem tabela em erro; (2) Task 3 `riskStatsText`; (3) Task 3 `matrixRows` + Task 5 `best` passivo; (4) Task 3 `canonicalRows.pf_state`; (5) Task 2 custos obrigatórios.
- **Proporção:** plano ≈ código novo de uma página + 2 módulos puros (~400 linhas de produto); os blocos de código aqui são testes e assinaturas, não a implementação.
