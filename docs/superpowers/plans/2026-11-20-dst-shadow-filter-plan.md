# DST Shadow Chop/Spike Filters Implementation Plan

> **Reconciliação (2026-12-10):** `in_progress/branch-only`. Código/runbook estão em `feature/dst-shadow-v1`; holdout não avaliado até 2026-12-23. Checkboxes não provam conclusão nem autorizam produção; consulte `docs/STATUS.md`.

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Instrumentar filtros proxy de chop e spike sem alterar o DST e avaliar, fora da amostra, o R dos trades baseline mantidos versus rejeitados.

**Architecture:** Funções puras calculam features e classificações versionadas. Um arquivo SQLite separado preserva janelas de entrada, observações e eventos do baseline; o worker apenas coleta, sempre fail-open. Um runner offline particiona os trades baseline para a comparação primária e executa replays filtrados independentes como análise operacional secundária.

**Tech Stack:** Python, pytest e biblioteca padrão (`sqlite3`, `json`, `zlib`, `hashlib`, `random`, `statistics`, `argparse`); sem dependência nova, MT5, LLM ou frontend no runner.

**Spec:** `docs/superpowers/specs/2026-11-20-dst-shadow-filter-design.md`

## Global Constraints

- Preservar DEMA(200), Supertrend(12, 3.0), entradas, stops, saídas e entrega de alertas atuais; não implementar modo enforce.
- M15, janela de 1.000 barras e mínimo de 700 são os parâmetros deste experimento; configurações divergentes continuam funcionando ao vivo, mas são marcadas incompatíveis com esta coorte.
- Usar somente barras fechadas já disponíveis ao worker, sem pedidos adicionais de mercado.
- `flips_last_50` não reproduz variance ratio; `atr_ratio` não reproduz spike 4σ. Um gate de entrada não reproduz o spike-proof do KSTS, que modifica os flips de tendência.
- Resultados positivos ou negativos não validam nem refutam o KSTS completo; não importar `services/kalman_supertrend_indicators.py`.
- Comparação primária: `mean_R(kept) - mean_R(rejected)` nos mesmos trades fechados baseline; IC95% da diferença e de ambas as médias.
- Unidade decisória primária: agregado dos símbolos configurados; mínimo de 30 trades baseline fechados elegíveis, 10 mantidos e 10 rejeitados por candidato. Símbolos são descritivos, nunca decisórios.
- Direção é estrato secundário pré-declarado; nesta versão, reportar sem autorizar uma promoção apenas por direção.
- Separar abertos, cruzamentos de fronteira, features desconhecidas e falhas de cobertura; não tratar aberto como R=0 realizado.
- Replays são secundários e podem criar entradas ausentes do baseline; preservar uma posição por símbolo/timeframe, stop antes do flip e reentrada na barra de flip.
- Falha de cálculo, configuração ou persistência shadow não pode impedir o processamento existente, nem alterar o gate Drex.
- Não editar trabalho alheio: no início deste plano existiam alterações em `services/alert_service.py` e os arquivos não rastreados `nul` e `services/kalman_supertrend_indicators.py`.

## Review Focus

1. Catch-up com várias entradas no mesmo ciclo: cada entrada usa o prefixo da própria barra, nunca o contexto da última barra (Task 4).
2. Restart, retries e histórico revisado: deduplicar reenvio idêntico, preservar divergências e nunca reclassificar silenciosamente a entrada original (Tasks 2 e 4).
3. Cache de barras podado ou processo interrompido: manter inputs duráveis e declarar cobertura faltante, sem inventar um replay completo (Tasks 2 e 7).
4. NaN/inf, ATR zero, timestamps inválidos e janela incompleta: classificação unknown, JSON estrito e baseline inalterado (Tasks 1 e 5).
5. Grupos raros e vários candidatos: IC ausente/instável ou amostra insuficiente significa inconclusivo; não escolher vencedor com o maior resultado por símbolo (Task 6).

---

## Decisões congeladas antes do holdout

### Datas e universo

- Development: `[2026-11-09T00:00:00, 2026-11-20T00:00:00)`.
- Gap operacional: `[2026-11-20T00:00:00, 2026-11-23T00:00:00)`; pode fornecer warmup/estado de posição, nunca compõe a comparação primária.
- Holdout prospectivo: `[2026-11-23T00:00:00, 2026-12-21T00:00:00)`.
- Datas são do relógio broker usado nas barras M15; timestamps naive NÃO devem ser rotulados UTC. Preservar o texto original e gravar offset observado e sua origem. Comparar dentro de uma única base broker; mudança/desconhecimento do offset torna a fronteira ambígua e bloqueia conclusão até reconciliação documentada, sem adivinhar conversões.
- Universo fixo: `XAUUSD, EURUSD, AUDUSD, AUDNZD, NAS100, US500, USDJPY, GBPUSD, HK50, US30, JPN225, SPOTBRENT, UK100, USDCAD, US2000, BTCUSD`.
- Símbolo sem cobertura permanece no manifesto com contagem zero; não substituí-lo por outro ativo que apresentou resultados melhores.
- Não mover as datas para obter mais trades. Se o coletor não estiver ativo antes do holdout, reportar protocolo incompleto; um novo período exige nova versão pré-registrada ANTES de observar seus resultados.

### Evidência usada apenas para selecionar features/limiares

Inspeção em 20/11/2026 de `data/ops.sqlite`, conexão `mode=ro` com snapshot de leitura, somente `ict_bars`, M15, timestamp anterior a 20/11. A seleção não consultou retornos do ledger nem comparou desempenho dos filtros. O hash SHA256 dos pares timestamp/payload lidos, agrupados na ordem do universo acima, foi `e601a09f2958aff6f4b51f95ac4a207a44abdb0f1d9d86199cc6b8d2fc44efe0` (proveniência da inspeção, não hash de um export futuro).

Com DEMA200/ST12/3, mínimo de 700 barras, e entradas do tracker em memória, houve 177 entradas development; a classificação foi feita na barra de entrada. Quantis descritivos usam o elemento ordenado no índice `round((n-1)*q)`; não houve otimização de R.

| Feature | p50 | p75 | p90 | p95 | Máximo |
|---|---:|---:|---:|---:|---:|
| flips_last_50 | 2 | 3 | 3 | 4 | 5 |
| atr_ratio | 1,0612 | 1,2377 | 1,4729 | 1,6658 | 2,7758 |
| dema_distance_atr | 2,1425 | 3,1450 | 4,5910 | 5,4028 | 6,3123 |

Cobertura por símbolo: XAUUSD 14, EURUSD 9, AUDUSD 13, AUDNZD 9, NAS100 14, US500 10, USDJPY 13, GBPUSD 11, HK50 7, US30 20, JPN225 16, SPOTBRENT 0, UK100 11, USDCAD 8, US2000 11, BTCUSD 11. Havia entre 1.321 e 1.948 barras por símbolo coberto, com início entre 26/10 e 30/10 e fim em 19/11 23:45. Nem todos tinham 700 barras antes do início development; suas primeiras entradas só foram consideradas após atingir esse mínimo. Não prometer cobertura integral desde 09/11.

Esta inspeção de distribuição usou a série M15 arquivada até o corte; não foi uma reprodução exata da janela deslizante de 1.000 barras do worker. Portanto, os quantis e rejeições servem como rationale descritivo para congelar limiares, não como golden de replay. O replay histórico futuro precisa usar até 1.000 barras por instante; qualquer divergência será reportada, não usada para retunar os limites v1.

| Candidato v1 | Regra de rejeição | Marcados no development | Racional |
|---|---|---:|---|
| chop | `flips_last_50 >= 3` | 51/177 (28,8%) | Capturar a cauda superior de alternância, sem selecionar por resultado. |
| spike | `atr_ratio > 1.5` | 18/177 (10,2%) | Expansão de ATR acima de 50% da mediana recente, próxima à cauda p90. |
| combined | chop rejeita OU spike rejeita | 58/177 (32,8%) | União pré-declarada, não novo limiar ajustado. |

`dema_distance_atr` fica registrada, mas não é condição v1. Os 177 casos e percentuais NÃO são evidência de vantagem nem mínimos garantidos para holdout.

### Persistência e origem das amostras

- Registro canônico em SQLite separado: `data/dst-shadow-v1.sqlite`, nunca sujeito à retenção de `ict_bars` ou às últimas 500 posições do checkpoint. Não modificar o schema operacional nesta entrega.
- Preservar janelas exatas recebidas pelo worker, comprimidas com zlib e endereçadas por SHA256; preservar também sinais, checkpoint anterior do tracker e eventos emitidos. Uma janela por novo fechamento/correção é suficiente; polls idênticos não duplicam dados.
- Observações append-only por identidade `(experiment_id, symbol, timeframe, entry_time, direction, trade_id)` e revisões por hash; idênticos são idempotentes. A primeira observação válida no processamento da entrada é canônica; divergência posterior fica auditada, não sobrescreve o passado.
- Anotação compacta no trade: `shadow_filter={experiment_id, observation_id, schema_version}`. Features e flags completas ficam no arquivo separado. Falha da anotação não invalida registro canônico nem impede alerta.
- Eventos de abertura/fechamento no arquivo separado carregam cópia imutável do trade, `recorded_at` UTC e identidade da execução. Não tratar IDs `dst-N` isolados como globais: incluir `source_instance_id` na identidade das observações/eventos e persisti-lo uma única vez nos metadados do arquivo, sem mutar o manifesto congelado.
- Primário prospectivo usa os eventos baseline reais do worker, reconciliados com o ledger durável de leitura. Replay histórico development e replay operacional holdout são origens separadas; nunca misturar seus trades aos live para atingir 30 casos.
- Não há limpeza automática do arquivo experimental. Informar tamanho/cobertura no relatório; coleta é opt-in e deve ser desligada explicitamente após encerramento. Evitar snapshots por minuto sem fechamento novo.

### Estatística pré-declarada

- Incluir no primário apenas baseline com entrada e saída dentro do holdout, `exit_price` presente, R finito e sem `excluded`. Denominador de elegibilidade é informado antes da partição por filtro.
- Cada filtro divide esse conjunto em kept/rejected/unknown; unknown nunca vira kept na análise primária. Reportar proporções tanto sobre todos os elegíveis como sobre os classificáveis.
- Bootstrap móvel de blocos de **5 datas broker consecutivas**, com reposição, **10.000 réplicas**, seed **20261120**. Usar calendário completo do holdout, incluindo dias sem trades; sortear inícios entre 0 e `n_dates-5`, concatenar blocos e truncar ao comprimento original. Mesma sequência sorteada para todos os símbolos, candidatos e estratos; agrupar trades pela data de entrada.
- IC percentil linear em 2,5% e 97,5%, para médias e diferença sem arredondar R antes da inferência. Réplica sem kept ou rejected não estima a diferença; publicar quantidade válida. Menos de 9.500 réplicas válidas ou menos de 10 datas distintas com entradas classificáveis => inconclusivo, como salvaguarda adicional à amostra mínima do spec.
- Publicar IC95% marginal para os três candidatos. Para evitar escolher o melhor de três por acaso, qualquer recomendação de investigação de enforcement exige também limite inferior positivo no IC **98,333333%** Bonferroni (família das três comparações agregadas). Isso é um guardrail adicional; não substitui o IC95% exigido pelo spec. Sem decisão inferencial por direção nesta rodada.
- Só descrever remoção de expectativa negativa quando a média observada dos rejeitados for `< 0`; informar seu IC e não chamar isso de prova se ele cruzar zero. Média rejeitada positiva e inferior à mantida significa seleção relativa, não eliminação de trades perdedores.
- Replay: expectancy/total R, win rate, profit factor, drawdown realizado em R e intervalos exploratórios por esses mesmos blocos. Para drawdown bootstrap, concatenar blocos na ordem sorteada e ordenar saídas dentro de cada bloco; manter cópia por ocorrência, sem deduplicar o trade reamostrado. É incerteza de resultados realizados, não simulação de execução/preços. PF sem perdas é `null` com motivo, nunca infinito em JSON.
- Não há promoção automática. Mesmo com critérios atendidos, o relatório apenas pode recomendar revisão humana de um experimento de enforcement separado. Replays ruins, cobertura incompleta ou divergência do baseline devem ser destacados, nunca ocultados pela diferença de médias positiva.

## File Structure e contratos compartilhados

| Arquivo | Responsabilidade |
|---|---|
| Create `services/dst_shadow_filters.py` | Manifesto validado, features causais e decisões trivalentes. |
| Create `services/storage/dst_shadow_store.py` | Arquivo SQLite experimental append-only e leitura paginada. |
| Create `services/dst_shadow_capture.py` | Captura best-effort de batches e anotação de referência. |
| Modify `config.py` | Somente opt-in, caminho do manifesto e caminho SQLite. |
| Modify `services/ict/alert_worker.py::_dema_supertrend_alerts` | Hook isolado após process_bars, sem tocar fluxo Drex/alertas. |
| Create `services/dst_shadow_replay.py` | Replay puro baseline/filtros e partição temporal. |
| Create `services/dst_shadow_analysis.py` | Estatística primária, bootstrap e métricas secundárias. |
| Create `scripts/evaluate_dst_shadow.py` | CLI inspect/prepare/report, leitura operacional read-only. |
| Create `docs/experiments/dst-shadow-v1.manifest.json` | Protocolo congelado, versionado apesar do ignore global. |
| Create `docs/experiments/dst-shadow-v1.md` | Runbook, evidência development e limites do resultado. |
| Create `tests/test_dst_shadow_{filters,store,capture,replay,analysis,cli}.py` | Testes locais sem MT5/rede. |
| Modify `tests/test_ict_alert_worker.py` | Integração habilitado/desabilitado/fail-open. |

`Bar`, `Signal`, `Trade`, `Manifest`, `Observation` e `Batch` são aliases `dict[str, Any]`, declarados no módulo que os produz; sem ORM ou hierarquia nova. Decisão é `Literal['kept', 'rejected', 'unknown']`. JSON persistido usa `allow_nan=False`; não reutilizar serialização tolerante que escreve NaN.

## Task 1: Protocolo e classificador causal

**Files:** Create `services/dst_shadow_filters.py`, `docs/experiments/dst-shadow-v1.manifest.json`, `docs/experiments/dst-shadow-v1.md`, `tests/test_dst_shadow_filters.py`.

**Interfaces:** Produz `load_manifest(path: Path) -> Manifest`, `feature_series(bars: list[Bar], signals: list[Signal], *, dema_length: int = 200) -> list[dict]`, `classify(features: dict, manifest: Manifest) -> dict[str, str]` e `build_observation(trade: Trade, features: dict, manifest: Manifest, *, source_instance_id: str, snapshot_id: str) -> Observation`.

- [ ] **Step 1: Escrever testes parametrizados de limites e unknown.** `test_frozen_thresholds` afirma que `(flips=2, ratio=1.5)` mantém todos; `(3,1.5)` rejeita chop/combined; `(2,1.500001)` rejeita spike/combined. `test_three_valued_union` afirma `rejected OR unknown = rejected`, `kept OR unknown = unknown`. `test_invalid_features_are_unknown` cobre None, bool, string, NaN, inf, contagem negativa e ATR zero, sem coerção numérica silenciosa.

```python
def test_frozen_thresholds(manifest):  # fixture carrega o manifesto v1
    assert classify({'flips_last_50': 2, 'atr_ratio': 1.5}, manifest) == {
        'chop': 'kept', 'spike': 'kept', 'combined': 'kept'}
    assert classify({'flips_last_50': 3, 'atr_ratio': 1.5}, manifest)['combined'] == 'rejected'
    assert classify({'flips_last_50': 2, 'atr_ratio': 1.500001}, manifest)['spike'] == 'rejected'
```

- [ ] **Step 2: Rodar RED:** `python -m pytest tests/test_dst_shadow_filters.py -q`; esperado falhar por módulo inexistente.
- [ ] **Step 3: Implementar os contratos.** Feature por índice usa ATR Wilder12, mediana das últimas 100 observações ATR incluindo a atual, DEMA200 não arredondada e contagem de flips no intervalo inclusivo `[i-49,i]`. Exigir janela completa para cada feature; alinhamento bars/signals inválido gera ValueError para o capturador converter em unknown. Calcular arrays uma vez, sem recalcular indicadores para cada prefixo. A saída de `feature_series` tem comprimento igual ao input e nunca lê índices posteriores a `i`. Feature inválida vira null mais motivo explícito no registro, não NaN/inf bruto; OHLC inválido invalida as features dependentes, não é silenciosamente convertido em zero.
- [ ] **Step 4: Gravar manifesto** com todos os valores das decisões congeladas, schema `dst-shadow/v1`, `experiment_id=dst-shadow-v1`, operadores de comparação, universo, datas, accounting `gross_R_no_costs`, origem `live_baseline`, seed, blocos, ICs, mínimos, parâmetros DST e hash da inspeção. Canonicalizar seu hash excluindo apenas `manifest_sha256`; validar hash/valores. Configuração v1 não é alterável durante coleta: outro limiar exige outro experiment_id. O runbook copia a evidência e avisa que spread, custos, slippage e fills reais não estão modelados.
- [ ] **Step 5: Acrescentar testes causais** `test_prefix_features_do_not_change_with_future_bars` compara cada prefixo com o mesmo índice do array completo; `test_features_match_existing_context` compara último índice com `dst_risk_context` em barras válidas; `test_manifest_mutation_fails_validation` e `test_warmup_unknown` fixam hash e mínimo. Rodar `python -m pytest tests/test_dst_shadow_filters.py tests/test_dema_supertrend.py -q`; esperado todos PASS.
- [ ] **Step 6: Commit** somente os arquivos desta task; usar `git add -f docs/experiments/dst-shadow-v1.manifest.json` porque `*.json` é ignorado. Mensagem: `feat: define frozen DST shadow filter protocol`.

## Task 2: Arquivo durável append-only

**Files:** Create `services/storage/dst_shadow_store.py`, `tests/test_dst_shadow_store.py`.

**Interfaces:** Consome Manifest/Observation da Task 1. Produz `DstShadowStore(path: Path)`, `append_batch(batch: Batch) -> str`, `append_observation(observation: Observation) -> str`, `read_records(kind: str, *, after_id: int = 0, limit: int = 1000) -> list[dict]`, `read_snapshot(snapshot_id: str) -> dict`, `coverage() -> dict`. Tipos válidos: `batch`, `observation`, `trade_event`, `conflict`.

- [ ] **Step 1: Escrever** `test_roundtrip_snapshot_and_observation_after_restart`, `test_duplicate_is_idempotent_but_revision_is_preserved` e `test_append_is_atomic`. Afirmar igualdade do snapshot descomprimido, dois payloads distintos preservados para mesma identidade, primeira observação canônica inalterada, rollback sem batch parcial após erro injetado.

Asserts centrais de `test_duplicate_is_idempotent_but_revision_is_preserved` (fixtures `observation` e `revised_observation` têm mesma identidade e payload distinto):
```python
first_id = store.append_observation(observation)
assert store.append_observation(observation) == first_id
assert store.append_observation(revised_observation) != first_id
assert len(store.read_records('observation')) == 2
```

- [ ] **Step 2: Rodar RED:** `python -m pytest tests/test_dst_shadow_store.py -q`; esperado ImportError.
- [ ] **Step 3: Implementar** schema local v1: `metadata(key PRIMARY KEY,value)`, `snapshots(hash PRIMARY KEY,payload BLOB)`, `records(id INTEGER PRIMARY KEY,kind,identity,payload_hash,payload,recorded_at, UNIQUE(kind,identity,payload_hash))`; índices em kind/id e identity. Payloads canonical JSON, snapshot comprimido, transação única para batch/snapshot/eventos, WAL e busy_timeout de 100 ms sem retry longo no worker. `source_instance_id` UUID persistido em metadata; registrar versão de código e manifesto. Escritas alteradas inserem revisão/conflito, nunca UPDATE/DELETE dos records. Criar arquivo apenas quando habilitado.
- [ ] **Step 4: Testar cobertura além da retenção:** `test_more_than_500_events_survive_and_pagination_has_no_gaps` grava 601 trades; `test_pruned_operational_cache_does_not_remove_snapshots` usa SQLite operacional temporário; `test_nonfinite_payload_is_rejected` proíbe NaN. Rodar `python -m pytest tests/test_dst_shadow_store.py -q`; esperado todos PASS.
- [ ] **Step 5: Commit** dos dois arquivos: `feat: persist append-only DST shadow evidence`.

## Task 3: Captura shadow independente do gate

**Files:** Create `services/dst_shadow_capture.py`, `tests/test_dst_shadow_capture.py`; Modify `config.py` perto de `DST_DEMA_LENGTH`.

**Interfaces:** Consome Tasks 1–2. Produz `capture_batch(*, store: DstShadowStore, tracker: Any, manifest: Manifest, symbol: str, timeframe: str, bars: list[Bar], signals: list[Signal], before: dict, events: list[tuple[str, Trade]], broker_clock: dict) -> dict`. Retorno contém counts, snapshot_id e errors; nunca lança erro ao chamador. Produz `capture_from_worker(worker: Any, *, symbol: str, timeframe: str, bars: list[Bar], signals: list[Signal], before: dict, events: list[tuple[str, Trade]]) -> None`, wrapper lazy que também captura falhas de init/import/config.

- [ ] **Step 1: Escrever** `test_every_open_event_gets_its_own_prefix_context`: batch com duas entradas em barras diferentes e último sinal não armado; afirmar timestamps/features diferentes e duas observações. `test_closed_and_open_in_same_batch_keep_entry_decision` afirma flags originais preservadas no fechamento. `test_failed_store_or_annotation_returns_errors` injeta falhas por evento e exige continuação para os demais eventos.

Asserts do primeiro teste após `capture_batch` com duas entradas conhecidas em `entry_times`:
```python
rows = store.read_records('observation')
assert [r['payload']['entry_time'] for r in rows] == entry_times
assert rows[0]['payload']['features'] != rows[1]['payload']['features']
assert len(rows) == 2
```

- [ ] **Step 2: Rodar RED:** `python -m pytest tests/test_dst_shadow_capture.py -q`.
- [ ] **Step 3: Implementar** cópias dos dados/eventos (sem mutar baseline), associação por entry_time exato e direção, prefixos causais da Task 1 e anotação compacta via `tracker.annotate`. Entrada sem barra correspondente ganha unknown e motivo `missing_entry_bar`; evento de fechamento sem observação ganha referência faltante, nunca contexto atual retroativo. Arquivar snapshot/checkpoint em cada fechamento novo mesmo sem entrada, para replay operacional; snapshot idêntico é idempotente. `before` contém last_bar, posições abertas e últimos sinais necessários, não referência mutável ao tracker.
- [ ] **Step 4: Acrescentar config** `DST_SHADOW_FILTERS_ENABLED=false`, `DST_SHADOW_MANIFEST_PATH=docs/experiments/dst-shadow-v1.manifest.json`, `DST_SHADOW_DB_PATH=data/dst-shadow-v1.sqlite`, com defaults ancorados no diretório do projeto. Disabled não carrega manifesto/cria DB. Incompatibilidade de parâmetros/universo é registrada e não altera baseline. Uma execução nova reutiliza source_instance_id; não reinventa o protocolo.
- [ ] **Step 5: Testar** `test_disabled_does_no_io`, `test_bad_manifest_fails_open`, `test_revised_bar_does_not_rewrite_entry`, `test_missing_entry_bar_unknown`, `test_input_not_mutated`. Rodar `python -m pytest tests/test_dst_shadow_capture.py tests/test_dst_shadow_store.py tests/test_dst_shadow_filters.py -q`; esperado todos PASS.
- [ ] **Step 6: Commit:** `feat: collect causal DST shadow observations`.

## Task 4: Hook do worker sem alteração comportamental

**Files:** Modify `services/ict/alert_worker.py::_dema_supertrend_alerts` e `tests/test_ict_alert_worker.py`.

**Interfaces:** Consome `capture_from_worker` da Task 3; mantém inalteradas assinaturas de `process_bars`, `run_backtest`, `dst_risk_context` e do Drex.

- [ ] **Step 1: Escrever** `test_dst_shadow_kept_rejected_unknown_preserve_alerts`, parametrizado. Usar FakeBridge/store/notifier existentes e sinais controlados; comparar execuções isoladas enabled/disabled, removendo apenas a anotação `shadow_filter` da comparação. Afirmar igualdade de trades/R/saídas, alert payloads, notificações, seen, chamadas/argumentos Drex e quantidade de GET_RATES.

Asserts após coletar os artefatos em dicionários `enabled` e `disabled`, normalizados apenas quanto à anotação e timestamps de execução:
```python
for key in ('trades', 'alerts', 'notifications', 'seen', 'drex_calls', 'get_rates_count'):
    assert enabled[key] == disabled[key]
assert enabled['observation_count'] > 0
assert disabled['observation_count'] == 0
```

- [ ] **Step 2: Rodar RED:** `python -m pytest tests/test_ict_alert_worker.py -k dst_shadow -q`; esperado falhar por ausência da instrumentação, não por fixture quebrada.
- [ ] **Step 3: Inserir hook**: capturar `before` somente quando enabled e chamar wrapper imediatamente após `process_bars`, antes de qualquer `continue` do gate/armed guard. Preparação de `before`, hook e importação ficam em try/except próprios: falha ao copiar checkpoint não pode impedir `process_bars`. Não usar `continue`, `return` nem resultado shadow como condição do caminho existente. Não corrigir nesta tarefa o contexto de catch-up do gate Drex: o shadow tem seu contexto por entrada, o gate continua igual.
- [ ] **Step 4: Acrescentar** `test_dst_shadow_failure_does_not_skip_close_or_signal_alert`, `test_dst_shadow_multiple_catchup_entries`, `test_dst_shadow_restart_does_not_duplicate_observations` e `test_existing_drex_enforce_unchanged`. Forçar init/import/cálculo/write/annotate a falhar e verificar alertas/ledger; testar Drex GO/NO_GO em shadow e enforce. Disabled deve passar mesmo com módulo shadow indisponível.
- [ ] **Step 5: Rodar GREEN:** `python -m pytest tests/test_ict_alert_worker.py tests/test_dst_gate_context.py tests/test_dst_alert_audit.py tests/test_dst_durable_history.py tests/test_dema_supertrend_tracker.py -q`; esperado zero falhas e nenhuma rede real.
- [ ] **Step 6: Commit:** `feat: wire fail-open DST shadow capture into worker`.

## Task 5: Replay operacional e partição do baseline

**Files:** Create `services/dst_shadow_replay.py`, `tests/test_dst_shadow_replay.py`; reutilizar fixtures de `tests/test_dema_supertrend.py` e `tests/test_dema_supertrend_tracker.py` sem alterá-las.

**Interfaces:** Consome Tasks 1–2. Produz `replay_signals(signals: list[Signal], observations: list[dict], *, symbol: str, timeframe: str, variant: str = 'baseline', initial_open: Trade | None = None) -> list[Trade]`, `partition_baseline(trades: list[Trade], observations: list[Observation], manifest: Manifest) -> dict`, `replay_batches(batches: list[Batch], snapshots: dict[str, dict], manifest: Manifest) -> dict`. `observations` de replay são features/decisões por sinal, inclusive sinais que o baseline não negociou; não apenas observações live com trade_id.

- [ ] **Step 1: Escrever** `test_disabled_replay_matches_existing_backtest_and_tracker` usando `_whipsaw_bars(600)` e parâmetros de fixture DEMA30/ST10/2; comparar todos os campos financeiros normalizados (stop_loss/stop, open/end_of_data e precisão). Teste adicional usa DEMA200/ST12/3 e mínimo700. `test_filter_can_create_replay_only_entry` usa sequência stop/flip controlada e afirma que identidade de ao menos uma entrada filtrada não pertence ao baseline.

Asserts da fixture após normalizar cada trade para tupla `(entry_time, direction, entry_price, stop, exit_time, exit_price, exit_reason, round(profit_r, 3))`:
```python
assert replay_normalized == backtest_normalized == tracker_normalized
assert len(replay_normalized) >= 3
assert filtered_entry_keys - baseline_entry_keys  # fixture separada de replay-only
```

- [ ] **Step 2: Rodar RED:** `python -m pytest tests/test_dst_shadow_replay.py -q`.
- [ ] **Step 3: Implementar replay** com tracker em memória isolado, entradas desarmadas quando candidato rejeita, preservando trend/OHLC/plan para saídas. Unknown deixa entrar na simulação operacional e é rotulado `fail_open_unknown`; o primário continua excluindo unknown da partição. Não chamar APIs nem escrever no ledger operacional. Baseline parity compara o mesmo conjunto de sinais e warmup; não prometer igualdade bit a bit entre indicadores com seeds/janelas diferentes.
- [ ] **Step 4: Implementar partição** com razões de exclusão explícitas: before_holdout, boundary_crossing, open_at_end, excluded, invalid_r, unknown_features, protocol_mismatch. Trade que fecha após o fim permanece censurado no período mesmo que a execução do relatório conheça o fechamento. Não liquidar artificialmente no endpoint. Zero risco/stop inválido é qualidade inválida para análise, não R=0 útil. Timestamps inválidos/quadro temporal ambíguo impedem classificação elegível.
- [ ] **Step 5: Implementar replay de batches** com estado inicial do primeiro checkpoint, processando somente barras posteriores ao last_bar de cada fluxo. Posições herdadas ocupam o slot até saída e são boundary-crossing; não zerar posições no início do holdout. Cada variante segue seu próprio estado; filtros só afetam entradas após início do período. Repetições de polls não contam; conflitos/revisões são sinalizados. Replay histórico development usa até1000 barras em cada fechamento com mínimo700, computando sinais com a janela daquela data.
- [ ] **Step 6: Testar** `test_boundary_open_unknown_not_zero_r`, `test_stop_precedence_and_same_bar_reentry`, `test_future_append_leaves_prior_entries_unchanged`, `test_initial_position_blocks_entry`, `test_invalid_timestamp_is_not_eligible`, `test_live_batches_reproduce_baseline_or_report_mismatch`. Rodar `python -m pytest tests/test_dst_shadow_replay.py tests/test_dema_supertrend.py tests/test_dema_supertrend_tracker.py -q`; esperado todos PASS.
- [ ] **Step 7: Commit:** `feat: replay DST shadow variants and partition baseline trades`.

## Task 6: Inferência agregada e métricas secundárias

**Files:** Create `services/dst_shadow_analysis.py`, `tests/test_dst_shadow_analysis.py`.

**Interfaces:** Consome partição/replays da Task 5 e manifesto. Produz `analyze_primary(partition: dict, manifest: Manifest) -> dict`, `analyze_replays(replays: dict, manifest: Manifest) -> dict`, `date_block_samples(dates: list[str], *, block_days: int, replicates: int, seed: int) -> list[list[str]]` e `render_report(result: dict) -> str`. Campos primários por candidato: counts, means, `delta_mean_r`, `ci95`, `family_ci`, valid_bootstraps, status, reasons, `negative_rejected_mean`.

- [ ] **Step 1: Escrever** `test_primary_uses_same_baseline_outcomes` com 10 kept em +2R e 10 rejected em +1R mais 10 unknown: delta=1, médias2/1, n_total30, n_known20, `negative_rejected_mean=False`. Fixture distribui entradas por 20 datas. `test_negative_rejected_mean_does_not_mean_all_trades_lose` usa rejeitados mistos com média negativa e verifica linguagem.

Asserts centrais sobre a saída de `analyze_primary(partition, manifest)['combined']`:
```python
assert result['counts'] == {'total': 30, 'kept': 10, 'rejected': 10, 'unknown': 10}
assert result['means'] == {'kept': 2.0, 'rejected': 1.0}
assert result['delta_mean_r'] == 1.0
assert result['negative_rejected_mean'] is False
```

- [ ] **Step 2: Rodar RED:** `python -m pytest tests/test_dst_shadow_analysis.py -q`.
- [ ] **Step 3: Implementar bootstrap** exatamente como pré-declarado, sem arredondar antes dos cálculos. Reutilizar os mesmos índices de datas para as três variantes e direções; manter multiplicidade dos trades em blocos repetidos. Amostra insuficiente produz status inconclusivo com motivos; IC pode ser publicado como exploratório quando estimável, nunca usado para ultrapassar o mínimo. Intervalos/estatísticas não estimáveis são null com razão.
- [ ] **Step 4: Testar limites inferenciais** `test_29_total_is_inconclusive`, `test_9_kept_or_rejected_is_inconclusive`, `test_ci_touching_zero_is_inconclusive`, `test_too_few_dates_or_valid_replicates_is_inconclusive`, `test_family_interval_blocks_lucky_winner`, `test_symbols_never_drive_decision`, `test_direction_is_secondary_only`. Usar fixtures/samples controlados para limites exatos; não depender de sorte da seed para testar zero.
- [ ] **Step 5: Testar reamostragem** `test_blocks_keep_symbols_on_same_dates`, `test_seed_is_reproducible_and_preserves_empty_dates` e `test_duplicate_blocks_preserve_multiplicity`. Métricas secundárias são só trades realizados; expectancy=totalR/n_closed, PF=gross_wins/abs(gross_losses), drawdown por saídas ordenadas e empates agregados por timestamp. `test_no_losses_pf_is_null_json_strict` cobre all-wins, empty e all-breakeven.
- [ ] **Step 6: Implementar relatório** com seções Protocolo/Cobertura/Partição baseline/Inferência agregada/Direção/Símbolos descritivos/Replay operacional/Limitações. Afirmar no teste que contém literalmente `proxies, não KSTS`, `não valida nem refuta o KSTS completo`, `replay secundário` e `nenhum filtro aplicado em produção`. Não usar símbolos/rankings para recomendar enforcement, nem transformar IC positivo em lucro absoluto garantido.
- [ ] **Step 7: Rodar GREEN:** `python -m pytest tests/test_dst_shadow_analysis.py tests/test_dst_shadow_replay.py -q`; esperado todos PASS. Commit: `feat: report blocked-bootstrap DST filter evidence`.

## Task 7: CLI read-only, reconciliação e runbook de coleta

**Files:** Create `scripts/evaluate_dst_shadow.py`, `tests/test_dst_shadow_cli.py`; Modify `docs/experiments/dst-shadow-v1.md`.

**Interfaces:** Consome Tasks 1–6. Produz `main(argv: list[str] | None = None) -> int` com subcomandos `inspect-development`, `prepare`, `report`. Flags comuns `--ops-db`, `--experiment-db`, `--manifest`, `--output-dir`; `report --as-of <broker timestamp>` obrigatório e sem parâmetro de tuning. `prepare` exige `--as-of` anterior ao holdout.

- [ ] **Step 1: Escrever** `test_cli_never_writes_operational_db`: SQLite temporário read-only com barras/ledger, hash/tabelas/kv iguais antes/depois. `test_report_before_endpoint_is_pending_no_holdout_r` afirma relatório de status sem médias/R/decisão quando as-of anterior a 21/12. `test_manifest_or_window_changes_cannot_reuse_experiment_id` exige erro legível e código2.

Asserts centrais do primeiro teste, com `argv` preparado para inspect-development e `ops_path` fechado/sem escritores concorrentes:
```python
before = hashlib.sha256(ops_path.read_bytes()).hexdigest()
assert main(argv) == 0
assert hashlib.sha256(ops_path.read_bytes()).hexdigest() == before
```

- [ ] **Step 2: Rodar RED:** `python -m pytest tests/test_dst_shadow_cli.py -q`.
- [ ] **Step 3: Implementar inspect-development** abrindo ops via URI `mode=ro`, transação consistente e seleção anterior a dev_end, sem chamar dst_history ou ler profit_r para escolher thresholds. Exportar coverage/features e hash SHA256 do input canônico; reportar indisponibilidade do hash de inspeção original se a retenção já o alterou. Nunca ajustar automaticamente os limiares congelados ao novo cache. Não existe subcomando que otimize holdout.
- [ ] **Step 4: Implementar prepare** importando no arquivo experimental o warmup disponível e checkpoint de posições/last_bar, com origem e timestamps, sem fabricar trades históricos live. Antes do início do holdout, salvar manifesto/hash/commit, coverage e versão do coletor. Backfill posterior é rotulado retrospective e não resolve ausência de coleta prospectiva canônica. Resolver nomes de símbolo por match case-insensitive único; alias ambíguo/ausente é lacuna, não substituição automática.
- [ ] **Step 5: Implementar report** somente após o endpoint e 48 horas de grace de ingestão: reconciliar eventos coletados com últimas revisões duráveis equivalentes a `dst_history`, identidade composta, e observações, sem alterar nenhum deles. Usar conexão sqlite3 read-only e a mesma consulta de última revisão por trade do store; NÃO instanciar `SQLiteStore`, cujo construtor migra/escreve no banco. Ledger serve também para enumerar entradas sem captura, que ficam unknown; alterações posteriores de estado financeiro são auditadas. Se cache foi podado, snapshots ainda alimentam replay. Se não houver sequência verificável de inputs/checkpoints ou houver divergência baseline, marcar replay parcial/inválido e impedir recomendação; não substituir o primário live por um backtest conveniente. Sem reconciliação completa do universo/ledger, relatório inteiro é descritivo por cobertura incompleta.
- [ ] **Step 6: Testar** `test_pruned_cache_uses_archive`, `test_missing_capture_is_counted_unknown_not_dropped`, `test_open_and_cross_boundary_are_separate`, `test_invalid_clock_or_replay_mismatch_prevents_recommendation`, `test_missing_symbol_reported_without_replacement` e `test_json_and_markdown_are_deterministic`. JSON de resultado usa `allow_nan=False`; Markdown e JSON incluem hashes, relógio, custos não modelados e contagens por origem.
- [ ] **Step 7: Documentar comandos PowerShell** no runbook; exemplos abaixo são para a implementação futura, NÃO executá-los neste trabalho de planejamento:

```powershell
python scripts/evaluate_dst_shadow.py inspect-development --ops-db data/ops.sqlite --manifest docs/experiments/dst-shadow-v1.manifest.json --output-dir data/dst-shadow-v1/development
python scripts/evaluate_dst_shadow.py prepare --ops-db data/ops.sqlite --experiment-db data/dst-shadow-v1.sqlite --manifest docs/experiments/dst-shadow-v1.manifest.json --as-of 2026-11-22T00:00:00 --output-dir data/dst-shadow-v1/preparation
$env:DST_SHADOW_FILTERS_ENABLED = "true"
# Reiniciar o worker pelo procedimento existente, sem alterar o gate Drex.
# Somente depois do endpoint:
python scripts/evaluate_dst_shadow.py report --ops-db data/ops.sqlite --experiment-db data/dst-shadow-v1.sqlite --manifest docs/experiments/dst-shadow-v1.manifest.json --as-of 2026-12-23T00:00:00 --output-dir data/dst-shadow-v1/holdout
```

- [ ] **Step 8: Rodar GREEN:** `python -m pytest tests/test_dst_shadow_cli.py -q`; esperado todos PASS. Commit: `feat: add read-only DST shadow experiment runner`.

## Task 8: Gate final de regressão e entrega segura

**Files:** Testes das Tasks 1–7 e `docs/experiments/dst-shadow-v1.md`; nenhum novo código financeiro nesta task.

**Interfaces:** Todos os contratos anteriores; opt-in permanece false no código distribuído.

- [ ] **Step 1: Executar suíte focada inteira:**

```powershell
python -m pytest tests/test_dst_shadow_filters.py tests/test_dst_shadow_store.py tests/test_dst_shadow_capture.py tests/test_dst_shadow_replay.py tests/test_dst_shadow_analysis.py tests/test_dst_shadow_cli.py tests/test_dema_supertrend.py tests/test_dema_supertrend_tracker.py tests/test_dst_gate_context.py tests/test_dst_durable_history.py tests/test_dst_alert_audit.py tests/test_dst_history_endpoint.py tests/test_ict_alert_worker.py -q
```

Esperado zero falhas; nenhuma chamada de bridge/LLM/rede real. Executar também `python -m pytest tests -q`; falhas preexistentes devem ser reproduzidas e documentadas, não corrigidas fora de escopo nem declaradas PASS.

- [ ] **Step 2: Exercitar fixture end-to-end** em diretório tmp_path: prepare antes do início, worker com 31 trades baseline sintéticos e eventos de ambos os lados das fronteiras, restart, poda do cache, report após endpoint. Asserts: baseline unchanged, 31 contabilizados conforme elegibilidade, contagens unknown/censura corretas, replay-only separado, hashes presentes, JSON estrito e opt-in false por padrão. Incluir teste em `tests/test_dst_shadow_cli.py`, rodar RED/GREEN se ainda não coberto.
- [ ] **Step 3: Revisão humana/técnica** de causalidade, identificação dos trades, seeds das janelas e blocos compartilhados. Nenhum resultado sintético autoriza dizer que os filtros melhoraram a estratégia; nenhum resultado development substitui holdout.
- [ ] **Step 4: Atualizar runbook** com comandos realmente executados e seus resultados, sem inventar avaliação holdout. Verificar `git diff --check` e `git status --short`; stage somente arquivos do experimento. Commit: `test: verify DST shadow safety and experiment reproducibility`.
- [ ] **Step 5: Entregar** caminhos dos arquivos, testes executados, lacunas de cobertura e instruções de habilitação/desabilitação. Não habilitar no ambiente de produção, iniciar coleta, fazer deploy ou aplicar filtro sem autorização separada do operador.

## Checklist de revisão deste plano

- [x] Spec coberto: proxies/limiares (Task1), persistência (Task2), entradas/catch-up/fail-open (Tasks3–4), baseline/partição/replay (Task5), incerteza/unidade decisória (Task6), datas/cobertura/relatório (Task7), regressão/handoff (Task8).
- [x] Contratos explícitos entre tarefas, sem alteração das APIs financeiras existentes.
- [x] Thresholds e datas declarados antes de observar qualquer R holdout; nenhuma evidência de vantagem alegada.
- [x] Review Focus convertido em testes nos donos respectivos.
- [x] Plano apenas: tasks de implementação permanecem desmarcadas; nenhum opt-in, migração operacional ou execução de holdout faz parte da criação deste documento.
