# Review independente — resíduos da consolidação de branches (2026-12-10)

**Para quem revisa sem acesso ao histórico da sessão.** Este relatório descreve,
com evidência e exemplos de código, os 5 problemas conhecidos que sobraram na
branch `integration/consolidate-features` (HEAD `6d2eb86`, 264 commits à frente
da `main` `a5522bf`, que **não** foi movida), como resolvê-los e por quê.
Nada disto foi aplicado: a integração foi feita por merge puro (lado existente
verbatim por hunk, legado descartado); tudo abaixo é **proposta** para os donos
de cada subsistema aprovarem e implementarem.

Contexto mínimo: o repo é o MT5-Dash (dashboard/trading). Sete branches de
feature nasceram de um tronco comum (`15bb796`, 2026-11-27) e foram mergeadas
em sequência. Onde os dois lados divergiam, ficou o lado **mais novo** segundo
datas e specs do próprio repo; o legado foi descartado com seus testes.

| # | Resíduo | Severidade | Tipo | Dono natural |
|---|---|---|---|---|
| 1 | Fingerprints do research falham fechados (45F+3E) | Alta p/ research, zero p/ produção | baseline vencido | research |
| 2 | Captura DST-shadow não ligada ao worker | Média (subssistema morto em produção) | fiação perdida no merge | DST |
| 3 | `intent_inputs` quebrava com stubs de warmup | **Resolvido na árvore final** (ver seção 3) | bug pré-existente já corrigido pelo merge forense | ICT/DST |
| 4 | Guard de moeda G2 não ligado no engine modular | **Alta** (P/L em moeda errada silencioso) | fiação perdida no merge | backtest/forense |
| 5 | Teste `drex_version` depende de `.env.ai` presente | Baixa (higiene de teste) | ambiental | IA |

Ordem recomendada de ataque: **4 → 2 → 1 → 5** (correção de dinheiro
primeiro; habilitação do research depois). O item 3 já está resolvido na
árvore final — só falta o teste de guarda descrito na seção 3.

---

## 1. Fingerprints do research: manifesto de 01/12 não cobre o código mergeado

### Sintoma (evidência)

```
E   services.research.contracts.ResearchError: unfingerprinted_dependency: services/ict/vp_runner.py
E   services.research.contracts.ResearchError: unfingerprinted_dependency: services/dst_shadow_dashboard.py
```

45 testes falhando + 3 erros de fixture, todos com essa assinatura:
`test_artifacts` (9), `test_runner` (7), `test_scheduling` (12), `test_reporting`
(3F+3E), `test_cli` (1), `test_evaluation` (1), `test_execution_isolation` (1),
`test_end_to_end` (8), `test_research_dashboard` (1). Os outros ~786 testes de
research passam.

### Como o mecanismo funciona (o suficiente para decidir)

`services/research/fingerprints.py::capture_code` (linha 173) prova a identidade
do código antes de qualquer run de pesquisa — desenho **fail-closed**:

```python
for name in sorted(baseline.source_manifest):          # escopo aprovado
    sources[name] = _hash(p)                            # re-hash de tudo que foi aprovado
    parsed[name] = _imports_and_resources(name, ...)    # AST: imports + leituras de recurso
...
for local in resolved[key]:
    if local not in sources:
        raise ResearchError('unfingerprinted_dependency', local)   # linha 208
```

Ao final, todo módulo local já carregado em `sys.modules` também precisa estar
no escopo. A lista aprovada mora em `docs/research/baselines/2026-12-01.json`
(schema: `{commit: "15bb796…", source_manifest: {path: sha256}, approval_reference,
approved_patch_hashes}` — 522 arquivos, aprovada em 01/12). Os testes montam o
escopo assim (`tests/research/runner_fixture.py:21-30`):

```python
def baseline():
    original = json.loads((ROOT/'docs/research/baselines/2026-12-01.json').read_text(...))
    names = set(original['source_manifest'])
    for d in ('services/research', 'tests/research'):
        names.update(p.relative_to(ROOT).as_posix() for p in (ROOT/d).rglob('*.py'))
    names.update(('services/ict/replay.py', 'scripts/benchmark_research.py',
                  'api/research.py', 'services/research_dashboard.py',
                  'scripts/research_dashboard.py', 'tests/test_research_dashboard.py',
                  'tests/test_research_api.py'))
    return CodeBaseline(original['commit'], {n: sha256(...) for n in sorted(names)}, ...)
```

### Causa raiz

O merge trouxe código **posterior a 01/12** para dentro do fecho de imports de
fontes já aprovadas (ex.: `api/main.py` e `services/ict/*` passaram a importar os
módulos de Value Profile; o dashboard pesquisa importa `dst_shadow_dashboard`).
Recalculando a clausura sobre a árvore final, faltam declarar **17 arquivos**:

```
services/ai/runtime.py            services/dst_shadow_dashboard.py
services/backtest_adapters.py     services/economics_policy.py
services/backtest_contract.py     services/ict/ai_cohorts.py
services/backtest_matrix.py       services/ict/ai_command.py
services/context/shared_contract.py
services/ict/value_profile.py     services/ict/vp_api.py
services/ict/vp_observations.py   services/ict/vp_runner.py
services/ict/vp_metrics.py        services/dst_shadow_filters.py
services/storage/dst_shadow_store.py
tests/test_ict_vp_storage.py
```

Nenhum deles é defeito: são features legítimas mergeadas. O desenho fail-closed
está se comportando como especificado — falta **reaprovar o escopo**.

### Proposta (conforme a convenção do próprio repo)

O histórico do repo já resolveu isso três vezes com **manifestos aditivos**:
`2026-12-02-offline-7-9.json`, `2026-12-02-offline-metrics.json`,
`2026-12-03-*.json` — sempre preservando o baseline anterior intacto e ligando
o novo a ele ("does not retroactively rewrite earlier approvals",
`docs/superpowers/plans/2026-12-03-historical-evaluation.md:44`). Seguir o mesmo
ritual:

```bash
# 1) gerar o manifesto aditivo: 522 hashes herdados VERBATIM + 6..17 novos com sha256 atual
python - <<'EOF'
import json, hashlib, subprocess
from pathlib import Path
base = json.loads(Path('docs/research/baselines/2026-12-01.json').read_text(encoding='utf-8'))
novos = [ ...17 arquivos acima... ]
man = dict(base['source_manifest'])                      # herdados intocados
for p in novos:
    man[p] = hashlib.sha256(Path(p).read_bytes()).hexdigest()
out = {
  'approval_reference': 'branch-consolidation:2026-12-10:integration-additive-superset',
  'approved_patch_hashes': [],
  'commit': subprocess.run(['git','rev-parse','HEAD'],capture_output=True,text=True).stdout.strip(),
  'schema_version': 1,
  'source_manifest': man,
  'predecessor': 'docs/research/baselines/2026-12-01.json',
  'added_sources': sorted(novos),
}
Path('docs/research/baselines/2026-12-10-integration-sources.json').write_text(
    json.dumps(out, indent=1, sort_keys=True) + '\n', encoding='utf-8')
EOF
git add -f docs/research/baselines/2026-12-10-integration-sources.json   # *.json é ignorado no .gitignore
```

```python
# 2) fixture: união aditiva das chaves (tests/research/runner_fixture.py, após a linha 23)
additive = json.loads((ROOT/'docs/research/baselines/2026-12-10-integration-sources.json').read_text(encoding='utf-8'))
names.update(additive['source_manifest'])
```

### Alternativas rejeitadas

- **Editar `2026-12-01.json` no lugar:** `docs/research/evidence/2026-12-02-offline-metrics-sha256.csv:39`
  registra tamanho+sha256 desse arquivo; mutá-lo quebra a cadeia de evidência G1.
- **Imports preguiçosos/esconder os arquivos do scanner:** muda código de produção
  para caber no teste — inverte a prioridade (a prova é que deve valer para o código).
- **Aceitar os 45 vermelhos:** o pipeline offline (G1–G5) não executa mais sobre a
  árvore integrada; é exatamente o cenário que o fail-closed existe para bloquear.

### Verificação

```bash
python -m pytest tests/research/test_scheduling.py::test_undeclared_dynamic_resource_refuses_job_without_checkpoint -q  # era o caso mínimo
python -m pytest tests/research tests/test_research_dashboard.py -q    # 45F+3E -> 0
```

Risco se não fizer: research offline parado; risco se fizer errado: declarar
arquivo errado no escopo afrouxa a prova — por isso a lista deve vir do cálculo
de clausura (repetir o script acima), nunca manual.

---

## 2. Captura DST-shadow não ligada ao worker

### Sintoma

O subsistema shadow existe e seus testes unitários passam
(`services/dst_shadow_capture.py`, `dst_shadow_filters.py`, `dst_shadow_analysis.py`,
`dst_shadow_replay.py`, `dst_shadow_dashboard.py`, `services/storage/dst_shadow_store.py`,
`tests/test_dst_shadow_*.py`), mas **nada o alimenta em produção**: o gancho no
worker vivia no fluxo antigo de alertas DST, descartado como legado.

### Evidência (antes/depois)

Havia (branch `feature/dst-shadow-v1`, commit `cf912d8`, 2026-11-20), em
`_dema_supertrend_alerts`, ao redor de `self._dst_tracker.process_bars(...)`:

```python
shadow_before = None
if getattr(config, "DST_SHADOW_FILTERS_ENABLED", False):
    try:
        from services.dst_shadow_capture import checkpoint, capture_from_worker
        shadow_before = checkpoint(self._dst_tracker, symbol, tf)
    except Exception as exc:
        logger.warning("DST shadow checkpoint failed for %s (fail-open): %s", symbol, exc)
events = self._dst_tracker.process_bars(symbol, tf, sigs)
if shadow_before is not None:
    try:
        capture_from_worker(self, symbol=symbol, timeframe=tf, bars=bars, signals=sigs,
                            before=shadow_before, events=events)
    except Exception as exc:
        logger.warning("DST shadow capture failed for %s (fail-open): %s", symbol, exc)
```

Ficou o fluxo ledger durável (tronco `15bb796`, 2026-11-27 — posterior):
`services/ict/alert_worker.py:1365` define `intent_inputs(...)` e `:1392` chama
`self._dst_ledger().process_bars(symbol, tf, sigs, intent_factory=intent_inputs)`.
`_dst_ledger()` (`:1228`) retorna o mesmo `DemaSupertrendTracker` guardado em
`self._dst_tracker`, e `process_bars` (`services/dema_supertrend_tracker.py:254`)
retorna a lista de eventos `(kind, trade)` **mesmo com** `intent_factory` —
portanto o contrato que `capture_from_worker` consome continua existindo.

### Proposta

Reaplicar o gancho em volta da chamada ao ledger (mesmo espírito fail-open;
alertas/gate continuam sendo do fluxo ledger, o shadow só observa):

```python
                shadow_before = None
                if getattr(config, "DST_SHADOW_FILTERS_ENABLED", False):
                    try:
                        from services.dst_shadow_capture import checkpoint
                        shadow_before = checkpoint(self._dst_ledger(), symbol, tf)
                    except Exception as exc:
                        logger.warning("DST shadow checkpoint failed for %s (fail-open): %s", symbol, exc)
                events = self._dst_ledger().process_bars(symbol, tf, sigs, intent_factory=intent_inputs)
                if shadow_before is not None:
                    try:
                        from services.dst_shadow_capture import capture_from_worker
                        capture_from_worker(self, symbol=symbol, timeframe=tf, bars=bars, signals=sigs,
                                            before=shadow_before, events=events)
                    except Exception as exc:
                        logger.warning("DST shadow capture failed for %s (fail-open): %s", symbol, exc)
```

Detalhes que sustentam a compatibilidade: `checkpoint(tracker, symbol, timeframe)`
(`dst_shadow_capture.py:14`) faz `deepcopy` de `tracker.last_bar/open` — atributos
do tracker do ledger; `capture_from_worker(worker, ...)` (`:92`) usa
`worker._dst_tracker` e `worker.store`, ambos presentes; `tracker.annotate(trade_id, **fields)`
existe no tracker mantido. Flag desligada por padrão (`getattr(..., False)`) e
import dentro do `try` — desligado nem importa o módulo.

### Alternativas rejeitadas

- **Restaurar o fluxo inline antigo:** ele é anterior à auditoria de durabilidade
  (intents com write-ahead, retry idempotente) — voltar perderia essas garantias.
- **Ligar dentro do tracker:** `capture_from_worker` espera o worker (store/config);
  mover o gancho para dentro do tracker exigiria plumbar dependências novas.

### Verificação

Restaurar adaptados os testes de worker do dst (estão no commit `39908d1` do
lado descartado, para referência): habilitado grava observações com a decisão
esperada; desabilitado não cria arquivo nem importa o módulo; falha injetada
em qualquer ponto (`checkpoint/import/features/write/annotate`) não pula
alerta de fechamento nem de sinal. Depois:
`python -m pytest tests/test_ict_alert_worker.py tests/test_dst_shadow_capture.py -q`.

Risco se não fizer: o experimento shadow (filtro em modo sombra) morre silenciosamente.

---

## 3. `intent_inputs` e os stubs de warmup — RESOLVIDO na árvore final (não aplicar nada)

### O que foi observado durante o merge

Num estado intermediário (após o merge do ict-ai, antes do forensic), o
`intent_inputs` do fluxo ledger fazia acesso direto por chave:

```python
index = next(i for i, value in enumerate(sigs) if value["time"] == open_sig["time"])
# KeyError: 'time'  (logado como "dema supertrend alert failed for EURUSD: 'time'")
```

E o `signal_series` real devolve stubs sem `time` no warmup
(`services/dema_supertrend_indicators.py`: `{"ready": False}` enquanto os
indicadores não existem; medido: 398 de 702 sinais são stubs). Os testes do
ledger nunca expuseram isso porque trocam `signal_series` por dicts sintéticos
sempre completos (`tests/test_dst_recovery_regressions.py:18-21`, helper `sig()`).

### Estado final verificado (HEAD contém a correção)

O merge do forensic (etapa R4) trouxe uma versão posterior e endurecida de
`intent_inputs`, auto-mergeada sem conflito. Na árvore final
(`services/ict/alert_worker.py:1365-1369`):

```python
                def intent_inputs(open_sig):
                    from services.dema_supertrend_indicators import dst_risk_context
                    open_time = str(open_sig.get("time") or "")
                    index = next(i for i, value in enumerate(sigs) if str(value.get("time") or "") == open_time)
                    prefix = [b for b in bars if str(b.get("time") or "") <= open_time]
```

Stubs são ignorados com segurança (`.get` → `""`, nunca casam com um sinal real
de abertura) e o restante do corpo já usava `.get` em `sigs[-1]`. **Nenhuma
correção é necessária aqui** — este item fica registrado para o revisor não
"consertar" o que já está certo, e porque a verificação importa:

### Verificação recomendada (guarda de regressão, não correção)

Adicionar um teste que exercite o caminho com o `signal_series` **real**
(702 barras sintéticas bastam), afirmando que a abertura é processada e a
intenção é registrada no tracker, sem o log `dema supertrend alert failed`.
Isso impede que uma futura troca do helper reintroduza o acesso direto.

---

## 4. Guard de moeda G2 (economia verificada) não ligado no engine modular

### Sintoma

O engine mantido (modular) ainda faz a conversão aproximada antiga — taxas
hardcoded com aviso explícito de que "profits may be wrong":

```python
# services/backtest/engine.py:354-388 (resumo)
if profit_currency and profit_currency.upper() != "USD":
    ...
    fallback_rates = {'JPY': 1/150.0, 'EUR': 1.08, 'GBP': 1.27, ...}   # inventado
    currency_conversion = fallback_rates[profit_currency.upper()]
    logger.warning(f"  Using fallback rate for {profit_currency}: {currency_conversion:.6f}")
    tick_value = tick_value * currency_conversion
```

A decisão forense G2 (09/12, `docs/forensics/2026-12-08-forensic-g2-economy-decision.md`)
foi oposta: **recusar** o P/L quando a metadata econômica não está verificada
(fail-closed), em vez de estimar câmbio.

### O que existe e o que foi descartado

Mantido e testado: `services/economics_policy.py` —

```python
class EconomicsPolicy:
    def resolve(self, symbol: str, server: str, account_currency: str) -> dict[str, Any]:
        # -> {"economics_version": "1", "economics_basis": "verified_metadata"|"blocked",
        #     "directional": bool, "evidence": ..., "economics_reason": ...}
def default_economics_policy() -> EconomicsPolicy:   # lê shared-contracts/mt5_economics.v1.json
```

e `services/backtest/profit.py` com seleção direcional
(`tick_value_profit` se lucro, `tick_value_loss` se prejuízo, com fallback).
Descartado com o engine legado: a fiação que chamava `resolve()` no início do
run e recusava/saneava (`create_empty_result(error=...)` na versão antiga;
**atenção:** o `create_empty_result` modular atual *não* aceita `error=` — usar
o envelope estruturado do próprio modular, como já faz o erro
`SYMBOL_INFO_UNAVAILABLE` em `engine.py:403-408`), mais os testes
`test_backtest_economics_policy.py`/`test_currency_guard.py` e o fixture
`tests/backtest/conftest.py` (recuperáveis dos commits forenses `84f12b3`/`0bc7903`).

### Proposta

No ponto de extração de `symbol_info` do engine modular (hoje em
`engine.py:338-390`, substituindo o bloco de conversão aproximada):

```python
            profit_currency = symbol_info.currency_profit
            account_info = mt5.account_info()
            account_currency = getattr(account_info, "currency", None)
            account_server = getattr(account_info, "server", None)
            economics = self.economics_policy.resolve(
                symbol=symbol, server=account_server, account_currency=account_currency)
            if economics.get("economics_basis") != "verified_metadata":
                return failed_run("ECONOMICS_BLOCKED",
                    f"Unverified economics for '{symbol}': {economics.get('economics_reason', 'blocked')}",
                    symbol=symbol, timeframe=timeframe,
                    strategy=type(strategy).__name__ if strategy else "")
            tick_value_profit = getattr(symbol_info, "trade_tick_value_profit", None)
            tick_value_loss = getattr(symbol_info, "trade_tick_value_loss", None)
            if economics.get("directional") and (
                    tick_value_profit is None or tick_value_profit <= 0
                    or tick_value_loss is None or tick_value_loss <= 0):
                return failed_run("ECONOMICS_BLOCKED",
                    f"Directional tick values are required for '{symbol}'.", ...)
            if tick_value_profit is None or tick_value_profit <= 0:
                tick_value_profit = tick_value
            if tick_value_loss is None or tick_value_loss <= 0:
                tick_value_loss = tick_value
```

E repassar os direcionais onde o P/L é calculado no engine modular — hoje
`_close_trade(...)`, `_record_bar_close(...)` e `_update_intrabar_adverse(...)`
chamam `calculate_trade_profit` **sem** `tick_value_profit/loss`, caindo no
fallback `tick_value` (símbolo direcional JPY com `profit=12.0/loss=20.0` deve
fechar prejuízo em `-10.0`, caso do teste descartado): adicionar os dois
parâmetros à assinatura de `_close_trade` (default `None`) e os kwargs nas
chamadas fecha o circuito mantendo compatibilidade com chamadores antigos.

Rejeitada: manter as taxas hardcoded (viola a decisão G2); ligar o guard só na
fachada (quem chama `engine.run` direto escapa — a recusa tem de ser fail-closed
no ponto de cálculo).

### Verificação

Restaurar `tests/backtest/conftest.py` + os dois arquivos de teste do guard e
rodar `python -m pytest tests/backtest/ -q` — incluindo o caso direcional
acima e o caso `blocked` (erro estruturado, zero trades, sem P/L inventado).

Risco se não fizer: backtest em símbolo fora da moeda da conta publica lucro
em moeda errada com aparência de precisão — exatamente o incidente que o G2
foi desenhado para impedir.

---

## 5. Teste ambiental: `test_reviewer_uses_actual_drex_version`

### Sintoma

```
tests/test_ict_ai_cohorts.py:138: KeyError: 'prompt_version'
result = {'idea_id': ..., 'status': 'not_configured',
          'error': 'the selected model provider is not configured'}
```

### Causa raiz

O teste (`tests/test_ict_ai_cohorts.py:128-138`) mocka só
`drex_adapter.review_idea` e espera que `AiReviewer` rotule a resposta com
`prompt_version == "drex-ict-battery-v1"`. Mas `services/ict/ai_reviewer.py:379-382`
checa configuração de provider **antes** do roteamento drex (`:396`):

```python
arm_key, arm_base = settings.provider_for(arm)
if not arm_key and not self._fallback_ready(arm):
    return {"idea_id": idea_id, "status": "not_configured",
            "error": "the selected model provider is not configured"}
```

Em worktree limpo não há `.env.ai` (chave real), então o retorno é o erro acima,
sem `prompt_version`. No worktree principal do autor havia `.env.ai` e o teste
passava. É a mesma classe das 5 falhas ambientais de baseline já conhecidas —
que o merge do ict-ai resolveu *nos testes dele* com o fixture abaixo.

### Propostas

**(A) Teste — espelhar o fixture irmão** (`tests/test_ict_ai_api.py:23-24` já faz
exatamente isto; é o padrão estabelecido no repo):

```python
monkeypatch.setattr(settings, "api_key", lambda: "sk-test")
monkeypatch.setattr(config, "ICT_AI_MODELS", ["deepseek-v4.1"])
```

**(B) Produção — drex não precisa de provider LLM:** pular a checagem das
linhas 379–382 para arms `drex-*` (o caminho em `:396-400` usa
`drex_adapter` + `runtime.using_store`, sem chave de provedor). É melhoria de
comportamento real (drex deveria funcionar sem LLM configurado), mas muda
semântica de dispatch — merece decisão própria dos donos, não correção oportunista.

Recomendação: **A agora** (teste hermético, zero risco); **B como mudança
separada revisada**, com teste novo afirmando drex sem provider configurado.

### Verificação

`python -m pytest tests/test_ict_ai_cohorts.py::test_reviewer_uses_actual_drex_version -q`
em worktree limpo, sem `.env.ai` → passa; e garantir que o mock continua
impedindo qualquer chamada de rede real.

---

## Encerramento

Nenhum destes itens bloqueia o merge em si: a branch integrada está verde em
tudo exceto os 45+3 de fingerprint (item 1) e este 1 ambiental (item 5) — e
os itens 2 e 4 são lacunas de fiação herdadas do código mantido, não
regressões do merge (o item 3, que era um bug real no estado intermediário,
já estava corrigido na árvore final pelo merge forense). Ordem sugerida:
**4** (dinheiro correto), **2** (religa experimento), **1** (destrava
research), **5** (higiene). Para cada um: teste vermelho primeiro reproduzindo o sintoma
com o código real (nunca com dublês que escondam o caminho defeituoso), correção
mínima, suíte do subsistema verde.
