# Prophet H4 em XAUUSD e NAS100 — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Produzir evidência auditável, por ativo, de que o Prophet prevê a amplitude da próxima barra H4 melhor que referências simples, ou concluir por que a evidência não permite avançar.

**Architecture:** Um pacote CLI offline consome arquivos imutáveis, valida calendário e disponibilidade, congela modelos no desenvolvimento e executa avaliação walk-forward em teste final separado. Um relatório reconstruível decide a elegibilidade por ativo para observação em sombra; projeções futuras de API/UI ficam na seção de integração, não nas tarefas autorizadas por este plano.

**Tech Stack:** Python 3.14 x64, biblioteca padrão, NumPy, pandas, Prophet 1.5.0/CmdStanPy em venv de pesquisa, pytest; CSV e JSON para insumos e trilha de auditoria.

**Spec:** [Protocolo Prophet H4](../specs/2026-12-05-prophet-h4-evaluation-protocol.md). **Estado:** plano para revisão, não executado. A aprovação deste documento não libera acesso ao terminal nem as integrações em sombra/UI.

## Global Constraints

- XAUUSD e NAS100, uma série física por ativo, H4, alvo `100 * (high(t+1) - low(t+1)) / close(t)`, horizonte de uma barra programada. Analisar cada ativo separadamente. Nenhum OHLC futuro, direção ou P/L como objetivo.
- Python 3.14 x64; `prophet==1.5.0` e dependências resolvidas e fixadas em venv de pesquisa. Nenhum SDK MT5, instalador, `.env`, requisito, schema, fila, endpoint, UI ou worker operacional alterado. Não importar `config`, API, runtime ou EdgeFinder. Insumos privados e saídas sob `data/research/prophet_h4/`; nada de credenciais ou dados brutos em arquivos versionados.
- Pré-registro antes do teste final; 54 semanas UTC completas e consecutivas (26/12/16), mínimos de 500/200/250 e ≥98% por partição; ≥50 por regime e toda semana final representada. Calendário, timezone histórico, fonte e política de disponibilidade auditáveis. Cache e sintético não qualificam.
- O conjunto final é aberto apenas depois de congelar seleção e calibração. Sem reotimização após ver resultados. Sem reduzir limites retrospectivamente. Sombra e painel exigem aprovações separadas; nunca promover ordens ou scoring a partir deste ensaio.

## Review Focus

1. Mesmo canônico, símbolos ou feeds diferentes: não concatenar `NAS100` com `NAS100.s`, Nasdaq futuro, ETF ou outra corretora. Teste na tarefa 1.
2. Pausa programada com DST versus barra ausente: usar o slot real sem deslocar rótulo para encobrir uma lacuna. Teste na tarefa 2.
3. Dado posterior/revisado, resultado ausente ou timeout da variante: não entrar no ajuste nem desaparecer do ledger. Teste na tarefa 3.
4. Uma referência forte empata, o denominador é zero ou o outro ativo falha: não promover pelo melhor agregado. Teste na tarefa 4.
5. Um arquivo final muda após congelamento, duas execuções tentam usar o mesmo registro, ou fixture simula ganho perfeito: recusar promoção. Teste na tarefa 5.

---

## Mapa de arquivos e integrações existentes

| Arquivo/grupo | Responsabilidade |
|---|---|
| `services/research/prophet_h4/{__init__,contracts,datasets}.py` | Contratos, leitura seletiva por partição, cobertura, relógio e proveniência. `__init__.py` sem efeitos colaterais. |
| `services/research/prophet_h4/series.py` | Slots, alvo, amostras conhecidas e construção causal das origens. |
| `services/research/prophet_h4/{models,evaluation}.py` | Referências, adaptador Prophet, execução walk-forward, seleção e calibração. |
| `services/research/prophet_h4/metrics.py` | Métricas, bootstrap e veredito por ativo. |
| `services/research/prophet_h4/{__main__,artifacts}.py` | CLI, recibos, relatório, integridade e reexecução de auditoria. |
| `services/research/prophet_h4/requirements-win-py314.lock`, `docs/research/prophet-h4.md`, `tests/research/prophet_h4/` | Dependências de pesquisa com hashes, runbook e testes herméticos. |

- `services/operational_runtime.py:_get_rates` e `services/storage/sqlite_store.py:upsert_bars` explicam por que o cache não é arquivo histórico. O diagnóstico lê **cópia consistente** de `ict_bars` em `mode=ro`, fornecida explicitamente sob `imports/`; não consultar o banco live na implementação nem copiar um SQLite WAL via cópia simples de arquivo. Preservar símbolos brutos de `services/instrument_identity.py`; aliases só ajudam localização, não constituem fonte.
- Fase 1 usa exportação normalizada de fonte autorizada. O [arquivo histórico proposto](2026-12-01-historical-research.md) pode fornecer a mesma entrada em versão futura, sem depender da sua implementação, assumir autorização de aquisição ou fazer imports entre projetos. Quando os dados não existirem, gerar `insufficient_data`, não adicionar caminho de aquisição, provedor substituto ou download.
- `api/main.py:/api/ict/chart` e `src/ict/IctChart.jsx` não são dependências do ensaio. O [plano Kronos](2026-11-09-kronos-dash.md) tem objetivo diferente e não fornece contrato reutilizável para a amplitude nem autoriza gravar uma feature ICT. O EdgeFinder não participa da experiência.

### Task 1 — Entrada, cobertura e carimbo de fonte

**Arquivos:** criar `services/research/prophet_h4/{__init__,contracts,datasets}.py`; teste `tests/research/prophet_h4/test_datasets.py`.

**Interfaces:** `SeriesKey(source_uid: str, broker_symbol: str, timeframe: str)`; `Bar(open_at: datetime, close_at: datetime, available_at: datetime, open: float, high: float, low: float, close: float)`; `Slot(open_at: datetime, close_at: datetime)`; `Split(name: str, start: datetime, end: datetime)`; `SeriesSpec` contém `key`, `availability_mode` (`observed` ou `reconstructed_as_of`), prova de identidade/relógio, `price_basis`, versão do calendário e SHA-256 de slots e de cada partição. `Registration` guarda modo (`diagnostic` ou `confirmatory`), ficha para cada ativo (`SeriesSpec` ou razão de indisponibilidade), três `Split`, hashes de código/lock e versão do protocolo. `load_registration(path: Path) -> Registration` lê metadados, não OHLC; `load_partition(reg: Registration, asset: str, phase: str) -> Partition` valida o hash e só abre a partição pedida; `Partition` contém `key`, `split`, `slots` ordenados, `bars` ordenadas e `coverage: Coverage`. `cache_inventory(copy: Path) -> list[CacheCount]` retorna contagens e extremos por símbolo/TF sem importar o app.

- [x] **RED — Escrever os testes e fixtures mínimas:** `test_refuses_mixed_series_key` (`NAS100.s` em pacote `NAS100` → `InvalidDataset`); `test_refuses_unknown_clock_or_conflicting_ohlc` (sem timezone ou duplicata divergente → `InvalidDataset`); `test_coverage_is_expected_slots_not_row_count` (`98/100` → `0.98`; `97/100` → `0.97`; duplicata idêntica não conta duas vezes); `test_load_warmup_never_opens_final_part` (espião de leitura: 0 aberturas do CSV final); `test_cache_inventory_has_no_database_write` (`mode=ro`, hash da cópia inalterado, símbolos separados).
- [x] **Ver RED:** `python -m pytest tests/research/prophet_h4/test_datasets.py -q` → falha por módulo/contrato ainda ausente.
- [x] **Implementar** as interfaces acima, exceções `InvalidDataset` e `InsufficientData`, UTC com timezone, OHLC finito coerente, `available_at >= close_at`, calendário sem sobreposição, hashes e leitura seletiva. Layout de importação: `imports/<dataset-id>/<asset>/{slots.csv,warmup/bars.csv,development/bars.csv,holdout/bars.csv}`. Slots declaram `open_at_utc,close_at_utc`; cada arquivo de barras repete `source_uid,broker_symbol,timeframe` por linha, além dos campos da spec. A partição registra aprovados, ausentes, inválidos e motivos sem imprimir OHLC bruto. `load_partition` não aplica fallback para outra série; manifesto e slot devem concordar com o lote. Diagnóstico só aceita cópia SQLite independente e consistente, sem arquivos WAL/SHM adjacentes.
- [x] **Ver GREEN:** repetir o comando RED → todos os testes desse arquivo passam.
- [x] **Checkpoint:** `git add services/research/prophet_h4/__init__.py services/research/prophet_h4/contracts.py services/research/prophet_h4/datasets.py tests/research/prophet_h4/test_datasets.py`; `git commit -m "feat(research): audit Prophet H4 inputs"`.

### Task 2 — Alvo e janelas comprovadamente causais

**Arquivos:** criar `services/research/prophet_h4/series.py`; teste `tests/research/prophet_h4/test_series.py`.

**Interfaces:** `Label(target: Slot, available_at: datetime, value: float)`; `Origin(source: Slot, target: Slot, as_of: datetime, phase: str, training: tuple[Label, ...], recent_segment: tuple[Label, ...])`; `build_origins(parts: tuple[Partition, ...], phase: str) -> OriginLedger` contém `origins`, `outcomes` separados (por `target.open_at`) e `exclusions`. `Origin` nunca carrega verdade sobre seu alvo.

- [x] **RED — Escrever os testes:** `test_target_uses_previous_close_without_gap` (`prev.close=100`, `next.high=113`, `next.low=109` → `4.0`); `test_scheduled_closure_does_not_turn_into_missing` (salto por pausa/DST usa o próximo slot declarado); `test_missing_expected_target_is_not_replaced` (alvo esperado preservado, verdade `None`, não usar a terceira barra); `test_label_after_as_of_is_not_in_training` (rótulo conhecido em `as_of+1s` fica fora); `test_late_origin_and_phase_crossing_are_logged` (`+121s` e cruzamento de partição não pontuam); `test_gap_resets_contiguous_history` (sem 20 labels novos, não emitir após lacuna não programada).
- [x] **Ver RED:** `python -m pytest tests/research/prophet_h4/test_series.py -q` → falha por `build_origins` ausente.
- [x] **Implementar** `build_origins` iterando slots, produzindo candidatos só com fatos disponíveis no corte. Incluir apenas pares cujas duas barras estejam inteiramente na partição de avaliação (abertura `>= start` e `< end`, fechamento `<= end`). Construir rótulos causais de pares adjacentes; permitir contexto de partições anteriores, sem calcular a disponibilidade pelo horário da máquina. Distinguir origem não elegível, destino sem verdade e atraso observado. Descobrir `outcomes` separadamente, sem usar presença/valor futuro para decidir emissão. Exigir 20 observações conhecidas no segmento recente; reiniciar o segmento no ponto esperado em que falta histórico conhecido, preservando rótulos históricos válidos para o Prophet e para o comparador sazonal.
- [x] **Ver GREEN:** repetir o comando RED → todos os testes desse arquivo passam.
- [x] **Checkpoint:** `git add services/research/prophet_h4/series.py tests/research/prophet_h4/test_series.py`; `git commit -m "feat(research): build causal H4 range origins"`.

### Task 3 — Referências, Prophet e walk-forward congelado

**Arquivos:** criar `services/research/prophet_h4/{models,evaluation}.py`, `services/research/prophet_h4/requirements-win-py314.lock`; teste `tests/research/prophet_h4/test_evaluation.py`.

**Interfaces:** `Predictor` é `Protocol` com `predict(origin: Origin) -> float`. `make_models() -> dict[str, Predictor]` publica `last`, `mean20`, `median20`, `ewma010`, `seasonal_median`, `prophet_001_off`, `prophet_005_off`, `prophet_001_dw2`, `prophet_005_dw2`. `develop(ledger: OriginLedger, models: Mapping[str, Predictor]) -> Development` guarda vencedor Prophet, campeão baseline, quantis por modelo, limiar de regime, ledger e erros de desenvolvimento. `evaluate(ledger: OriginLedger, frozen: Development, models: Mapping[str, Predictor]) -> Evaluation` produz `PredictionRow` por origem/modelo com UTC, valores e `status` (`ok`, `fit_error`, `timeout`, `non_finite`), mais verificação de causalidade. Verdade é anexada só depois de obter as previsões de uma origem.

- [x] **RED — Escrever os testes:** `test_all_baselines_and_seasonal_fallback` (segmento `1..20` → último `20`, média/mediana `10.5`, fallback `10.5`, EWMA inicial `1` e recorrência `0.10*y + 0.90*anterior`); `test_selects_only_in_development_and_freezes` (testar regras de desempate e mudança arbitrária do alvo final sem efeito na previsão, na seleção ou nos limites daquela origem); `test_failure_and_missing_truth_are_retained` (timeout figura no ledger; verdade ausente ainda tem tentativa de previsão); `test_calibration_residuals_and_floor` (`[-2,0,2]` → `(-1.6,1.6)`; ponto 1 → `[0,2.6]`); `test_future_frame_contains_only_one_utc_target` (stub recebe apenas `ds` do alvo e treino com `ds,y`, nunca o OHLC futuro); cobertura causal e auditoria do treino também adicionadas.
- [x] **Ver RED:** os testes falharam inicialmente pela interface ausente e, na regressão de causalidade, `test_truth_is_read_only_after_prediction_attempts` revelou identificador de loop indefinido.
- [x] **Implementar** `make_models`, `develop` e `evaluate` com a régua da spec. Sazonalidade de referência usa dia UTC e `(HH,MM)` de abertura do slot; só valores conhecidos nos 84 dias anteriores à origem, sem arredondar/fundir slots. Prophet vê `ds` de fechamento; sazonalidades explícitas com períodos `1` e `7` dias, `fourier_order=2`. Fitar na origem com histórico crescente e execução serial; somente o adaptador importa Prophet, de forma tardia. Usar seed fixo `20261205` nas chamadas de `fit`, limite de **60 s** por ajuste via subprocesso (falha auditada, sem trocar modelo); no smoke real, limitar a um ajuste. Trava de dependências em Windows x64/Python 3.14 com versões e hashes, incluindo Prophet/Plotly e pytest, sem alterar requisitos do dashboard. Registra quantidade, maior instante de disponibilidade e SHA-256 dos pares `ds,y` em cada refit.
- [x] **Ver GREEN:** `python -m pytest tests/research/prophet_h4/test_evaluation.py -q` → 6 passed, 1 skipped; suíte de pesquisa → 18 passed, 1 skipped. Smoke isolado na venv → 1 passed, 6 deselected. Smoke confirma compatibilidade, não habilidade.
- [x] **Checkpoint:** implementar commit `feat(research): evaluate Prophet and H4 baselines offline` apenas com os arquivos desta tarefa.

### Task 4 — Métricas pareadas, incerteza e classificação

**Arquivos:** criar `services/research/prophet_h4/metrics.py`; teste `tests/research/prophet_h4/test_metrics.py`.

**Interfaces:** `interval_score(actual: float, lo: float, hi: float) -> float`; `paired_metrics(evaluation: Evaluation, frozen: Development) -> Metrics` contém métricas para pontos/bandas, estratos, contagens, resultado de bootstrap por baseline e motivos; `classify(mode: str, coverage: CoverageBundle, metrics: Metrics) -> Verdict` contém estado e motivos cumulativos; `CoverageBundle` agrega `Coverage` por partição e disponibilidade, separado por ativo.

- [x] **RED — Escrever os testes:** `test_interval_score_penalizes_miss`; `test_bootstrap_is_paired_and_deterministic` (10.000 reamostragens pareadas por blocos móveis); `test_strongest_reference_or_zero_blocks_eligibility`; `test_per_asset_gate_and_exact_guard_bounds`; `test_missing_required_fit_never_drops_row`.
- [x] **Ver RED:** `python -m pytest tests/research/prophet_h4/test_metrics.py -q` → falha inicialmente pelo módulo ausente e depois pelos erros detectados durante a implementação.
- [x] **Implementar** `interval_score`, `paired_metrics` e `classify` com métricas pareadas por origem/ativo, bootstrap PCG64 determinístico de 10.000 reamostragens em blocos de duas semanas e sensibilidade de uma/três semanas, mínimos por partição/regime, comparação intervalar e gates independentes. Nenhuma média entre ativos ou retorno financeiro.
- [x] **Ver GREEN:** `python -m pytest tests/research/prophet_h4 -q` → 23 passed, 1 skipped.
- [x] **Checkpoint:** commit `feat(research): gate Prophet by paired predictive skill`.

### Task 5 — CLI, trilha de auditoria e ensaio oficial offline

**Arquivos:** criar `services/research/prophet_h4/{__main__,artifacts}.py`, `docs/research/prophet-h4.md`; teste `tests/research/prophet_h4/test_cli.py`.

**Interfaces:** `main(argv: Sequence[str] | None = None) -> int`; `read_freeze(run: Path) -> FreezeReceipt`; `publish_run(run: Path, bundle: RunBundle) -> None`; `audit_run(run: Path) -> AuditResult` (recalcula as métricas do ledger, cruza hashes/recibos e verifica equivalência do veredito, sem fit). `RunBundle` agrupa registro, cobertura, `Development`, `Evaluation`, classificação e hashes. Subcomandos: `diagnose --cache-copy PATH`, `develop --registration PATH --run-dir PATH`, `evaluate --registration PATH --run-dir PATH`, `audit --run-dir PATH`. `0` significa comando processado, **não** ativo aprovado; `2` significa falha global de entrada, invariantes da execução ou auditoria. Cada ativo preserva seu motivo, inclusive se o outro não rodar.

- [x] **RED — Escrever os testes:** cobertura de freeze/mismatch, freeze insuficiente sem iniciar modelos, reserva duplicada, fixture diagnóstica, adulteração de ledger/relatório/métricas, contenção de paths, ausência parcial por ativo e fechamento do holdout antes dos mínimos de desenvolvimento.
- [x] **Ver RED:** testes de auditoria recalculável e nome de ativo com traversal falharam antes da implementação correspondente.
- [x] **Implementar** CLI e artefatos: `develop` abre somente aquecimento/desenvolvimento e registra hashes declarados; não abre holdout inelegível. `evaluate` exige recibo compatível, reserva exclusivamente os alvos antes de ler OHLC final, verifica hashes e registra falha parcial. Artefatos são publicados sem sobrescrita via staging no mesmo filesystem; auditoria recompõe as métricas do ledger sem refit e compara campos/veredito. Incluído runbook offline em `docs/research/prophet-h4.md`.
- [x] **Ver GREEN:** `python -m pytest tests/research/prophet_h4 -q` e smoke Prophet isolado passaram; ambos permanecem independentes da execução padrão.
- [x] **Checkpoint:** Tarefa 5 revisada e commitada em `ff146b8` (`feat(research): publish auditable Prophet H4 experiments`).
- [ ] **Gate de execução, em ordem:** somente depois do aceite do protocolo e da fonte, reservar um `run-id` e manter o conjunto final com o responsável pelos dados até `freeze.json`. Rodar os comandos abaixo em venv de pesquisa ativada, com dataset já autorizado e entregue; não instala nada no dashboard nem inicia serviços. Entregar o relatório dos dois ativos e a lista de falhas/dados ausentes. Se não houver histórico adequado, não executar o teste confirmatório; registrar `insufficient_data` e parar no diagnóstico.

```powershell
$root = 'data/research/prophet_h4'
$registration = "$root/imports/approved-h4-v1/preregistration.json"
$run = "$root/runs/confirmatory-h4-v1"
python -m services.research.prophet_h4 develop --registration $registration --run-dir $run
python -m services.research.prophet_h4 evaluate --registration $registration --run-dir $run
python -m services.research.prophet_h4 audit --run-dir $run
```

Resultado esperado **do procedimento**, não do modelo: recibo congelado antes de acessar o período final, relatório verificável e decisão explícita por ativo. Se `audit` falhar, nenhum veredito promove fase.

## Fases e integrações que ficam bloqueadas

| Fase | Integração prevista | Gate para avançar |
|---|---|---|
| **0 — Diagnóstico** | Fixtures, inventário de cópia do cache local, smoke Windows isolado. Nenhum worker, endpoint, interface ou migração. | Diagnóstico reproduzível; cache não conta como prova. Obter histórico auditado/autorizado para fase 1. |
| **1 — Evidência histórica fora da amostra** | CLI puro, pré-registro, teste intocado, comparação com cinco referências, decisão separada `XAUUSD`/`NAS100`. | Para cada ativo: ≥5% de ganho no MAE e limite inferior positivo contra **todas** as referências, consistência temporal/de regime e faixa validada. Revisor humano precisa confirmar fonte e artefatos. |
| **2 — Sombra prospectiva, novo plano** | Processo de pesquisa separado, alimentado somente por fluxo/export autorizados de barras fechadas. Registrar forecast e referências antes do desfecho; operação e UI não consomem as saídas. Medir frescor, faltas, falhas, latência e as mesmas métricas em novas 16 semanas. Não acessar MT5 de outro processo; fonte e orçamento de carga precisam de revisão. | `eligible_for_shadow` só libera o ativo para essa etapa. Sem replicação prospectiva e SLA de emissão, nenhum painel. |
| **3 — Painel somente leitura, novo plano** | Job isolado publica `volatility_forecast.v1` em área separada; GET FastAPI dedicado lê o último resultado íntegro (sem fit, fila ou consulta MT5 por request); painel React usa gráfico de amplitude em %, separado do eixo de preço; expõe origem/feed, barra, horizonte, faixa, estado `fresh/stale/unavailable/disabled` e desempenho da sombra. Começar desativado e desligar sem afetar ICT. Expor somente ativos aprovados. | Revisão de contrato/SLA e aceite explícito. Regime/qualidade incoerente suspende exibição atual. Não usar `yhat` como preço, candle, probabilidade direcional ou comando. |
| **4 — Ampliação, não autorizada** | Mais ativos, D1/outros horizontes, histórico visual ou novos modelos. Integração em gestão de risco/ordens não faz parte do plano. | Novo pré-registro e validação por fonte/alvo/horizonte. Um caso em cada classe não valida a classe. |

Não executar implantação, escrita em store operacional, notificações, alterações em scores ICT/DST, IA revisora, proteções ou ordens. Se só um ativo passar, não publicar ou repetir em produção para o outro; se nenhum passar, fechar o experimento como negativo ou insuficiente em vez de reotimizar o mesmo teste. Resultados negativos continuam fazendo parte da entrega.

## Checklist de revisão e entrega

- [ ] Confirmar que a spec e o pré-registro têm as mesmas regras (alvo, fontes, cortes, limiares, seed e hashes).
- [ ] Conferir snapshot de dados, calendário/DST, disponibilidade e proteção do período final; não confundir reconstrução histórica com observação prospectiva.
- [x] Reproduzir métricas a partir de `predictions.csv`, recontando pares e recalculando veredito por ativo (teste hermético; execução confirmatória aguarda pacote autorizado).
- [ ] Auditar que não houve alteração operacional e que resultados/problemas estão registrados para ambos os ativos.
- [ ] Submeter as decisões e os limites do relatório à revisão humana antes de propor a sombra. A construção deste plano não comprova poder preditivo.
