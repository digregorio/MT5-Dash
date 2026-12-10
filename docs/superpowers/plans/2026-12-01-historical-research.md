# Historical Research Infrastructure Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Criar uma infraestrutura histórica multiativo, adquirida pelo MT5 e executada offline, para investigar ICT, DST e novas estratégias com resultados quantitativos reproduzíveis, sem alterar o live.

**Architecture:** Camada aditiva em `services/research/`, com arquivo histórico próprio, snapshots imutáveis e runner desacoplado da aquisição. Adaptadores reutilizam os motores puros existentes; registros normalizados alimentam custos, métricas e avaliação cronológica. O cache operacional e o backtest legado não são o armazenamento nem o simulador universal desta camada.

**Tech Stack:** Python, dataclasses/typing, sqlite3, hashlib, json, tomllib, argparse e pytest já disponível; SDK MetaTrader5 somente no provedor de aquisição Windows, importado de forma tardia.

**Spec:** `docs/superpowers/specs/2026-12-01-historical-research-design.md` — proposta acompanhante, ainda sujeita à revisão humana. As decisões técnicas abaixo são recomendações, não decisões já aprovadas pelo usuário.

**Estado após code review de 01/12/2026:** arquitetura aprovada com ressalvas; plano **não liberado para execução integral**. Esta revisão fecha contratos propostos e divide unidades de revisão, mas não concede aprovação às decisões novas. `services/research/` não existe nesta revisão. Nenhum teste de produto, aquisição, conexão MT5 ou campanha foi realizado.

## Global Constraints

- Não alterar comportamento, configurações, treinamento, execução, filas, alertas ou persistência do live.
- Não escrever, migrar ou aplicar retenção em `data/ops.sqlite` ou em qualquer armazenamento operacional.
- Não usar o cache recente como substituto do histórico solicitado e não fabricar dados quando faltar histórico.
- Manter o backtest legado e seus contratos públicos intactos; a nova capacidade será aditiva em `services/research/`.
- Usar Python e dependências já declaradas; armazenamento inicial em SQLite e arquivos de manifesto, sem exigir Parquet, DuckDB ou serviços novos.
- O pacote offline deve importar e executar sem MetaTrader5 instalado; somente o provedor de aquisição pode importar o SDK, de forma tardia.
- Adquirir somente em processo e instalação/data directory MT5 exclusivos de pesquisa, com autorização explícita; nunca descobrir ou reutilizar automaticamente o terminal operacional.
- A política vigente reserva o acesso MT5 a `services.operational_worker`; qualquer provedor separado depende de exceção arquitetural formal aprovada antes de `initialize()`, além do provisionamento e aceite humanos.
- Conservar timestamps de origem e representar instantes internos em UTC; nunca inferir a regra histórica pelo offset atual da máquina ou do terminal.
- Nenhum resultado histórico autoriza treinamento operacional, promoção de parâmetros ou ordens reais.
- Esta entrega é documental: não implementar produto, baixar histórico, instalar dependências ou criar commits agora.

A última restrição descreve a entrega deste plano. As tarefas só poderão ser executadas após G0 e autorização do lote correspondente. Implementação offline não autoriza conectar terminal real: G5 exige também exceção formal à política do worker, não criada por este documento.

## Review Focus

1. Revisão de uma barra A→B→A e interrupção durante ingestão: o último estado deve prevalecer sem alterar snapshots antigos — tarefa 2, `test_bar_revision_reversion_is_not_lost`.
2. Terminal diferente só na grafia, junction ou data directory compartilhado: recusar paths proibidos e falta de aceites antes de initialize; o data directory real só é conferido depois e mantém risco residual — tarefa 3, `test_missing_policy_exception_never_initializes` e `test_rejects_operational_terminal_alias_before_symbol_select`.
3. Mercado fechado, histórico indisponível e falha de transporte: não confundir vazio legítimo com cobertura comprovada — tarefa 4, `test_empty_unknown_calendar_is_not_complete`.
4. Transição de offset em mercado 24/7: conservar todos os instantes UTC no modo nativo, sem alegar fidelidade histórica — tarefa 7A, `test_native_mode_keeps_247_transition_bars` e `test_clock_oracle_distinguishes_three_claims`.
5. Posição/contexto anteriores e desfecho posterior ao split: não resetar estado nem deixar seleção consultar o holdout — tarefas 6 e 11A, `test_carry_in_blocks_entries_without_becoming_scored_trade` e `test_development_trade_crossing_holdout_is_purged`.

---

## 0. Como executar este plano futuramente

- Ler o spec inteiro antes de implementar. Não iniciar downloads para descobrir como o desenho funciona.
- Usar `using-git-worktrees` antes da execução de código. O working tree atual possui mudanças preexistentes extensas, inclusive no runtime; não limpar, incorporar ou commitar essas mudanças.
- Criar branch/worktree isolado a partir da base acordada. Se a equivalência exigir mudanças ainda não commitadas do projeto atual, registrar os hashes/patches necessários e obter decisão sobre a base; não assumir que um worktree de `HEAD` contém esses arquivos.
- `HEAD` observado: `15bb796614e10c74b12a97e7f1a5bbcef58a29df`, branch `feature/drex-integration-and-fixes`; não é a base escolhida. G0 exige `CodeBaseline(commit, source_manifest, approved_patch_hashes, approval_reference)`. O manifesto enumera fontes efetivas com paths relativos e SHA-256, nunca `.env`/credenciais. Não criar commit nem copiar alterações preexistentes para fechar G0 por conta própria.
- Executar TDD e os commits pequenos abaixo somente na fase de implementação autorizada. Os comandos `git add` são listas restritas; nunca `git add .`.
- Os exemplos de testes abaixo fixam nomes, entradas e asserções essenciais. Fixtures mencionadas são implementadas na própria tarefa; não são APIs de produção implícitas. Cada caso extra listado recebe um teste nomeado na mesma suíte antes do código.
- Ambiente observado: usar `py -3.14 -B -m pytest ...` em Windows. Não instalar pacotes automaticamente; registrar dependências ausentes. A seleção padrão `py` desta máquina não é a mesma instalação.
- Nenhum teste ordinário chama MT5, rede, worker ou API real. SDK e provider são doubles explícitos. Futuros smokes reais ficam fora da suíte padrão e requerem aceite separado.

### Gates e lotes de aprovação

| Gate | Lote entregue antes da aprovação | Próxima ação permitida somente por decisão humana |
| --- | --- | --- |
| G0 | Revisão dos dois documentos, `CodeBaseline`, método e domínio ICT inicial | Autorizar tarefas 1–5 offline, ou lote menor |
| G1 | Tarefas 1–5: arquivo, aquisição fake, auditoria e dataset | Autorizar adaptadores 6/7A–7C |
| G2 | DST e ICT revistos separadamente, com três alegações temporais distintas | Autorizar custos/runner/métricas/avaliação 8A–11C; ICT pode permanecer bloqueado |
| G3 | Custos, métricas (incluindo concentração), qualidade por coorte, partição, bootstrap e classificação | Autorizar integração 12–14 |
| G4 | Artefatos, CLI, regressões e benchmark offline | Encerrar ferramenta offline ou pedir G5; nenhum download implícito |
| G5 | Exceção formal MT5, provisionamento, universo/datas, fonte, perfis, custos/splits/orçamento | Somente a aquisição/campanha real explicitamente aprovada |

G5 pode exigir revisão formal de `README.md`/`docs/OFFICIAL_SOURCE_OF_TRUTH.md` em mudança separadamente autorizada. Este plano não os altera. Não atravessar um gate só porque os testes passaram. G0/G2 registram adaptadores e modos incluídos no lote; se ICT ficar bloqueado, o aceite G3/G4 é explicitamente limitado ao escopo aprovado, não à entrega integral ICT/DST. São 14 frentes, decompostas abaixo em **21 unidades TDD** com entregas revisáveis; cada unidade tem RED, GREEN e commit futuro próprios.

## 1. Mapa de arquivos e responsabilidades

Todos os caminhos abaixo são novos, salvo indicação. Arquivos existentes são lidos para paridade, não modificados.

| Arquivo | Responsabilidade |
| --- | --- |
| `services/research/__init__.py` | Superfície de pacote sem importações com efeitos colaterais |
| `services/research/contracts.py` | Modelos congelados, enums, erros estruturados e serialização canônica |
| `services/research/identity.py` | Identidade física, snapshot de aliases e proteção de caminhos |
| `services/research/clock.py` | UTC, programação histórica de offsets e política de relógio dos adaptadores |
| `services/research/validation.py` | Validação de barras, calendário e cobertura |
| `services/research/providers/base.py` | Protocol de provedor de histórico |
| `services/research/providers/mt5.py` | Único ponto de import/conexão SDK; leitura serializada |
| `services/research/archive.py` | SQLite de observações/revisões e checkpoints atômicos |
| `services/research/acquisition.py` | Planejamento, retries, retomada e auditoria de aquisição |
| `services/research/datasets.py` | Freeze, hashes, publicação imutável e leitura offline |
| `services/research/adapters/base.py` | Protocol de estratégia independente do live |
| `services/research/adapters/dst.py` | Tradução para/de `run_backtest()` DST |
| `services/research/adapters/ict.py` | Tradução para/de `replay_symbol()` ICT e diagnósticos de fidelidade |
| `services/research/registry.py` | Registro explícito de factories; nada de discovery/import de diretórios |
| `services/research/costs.py` | Custo em R por perfil/cenário sem mudar o resultado bruto |
| `services/research/fingerprints.py` | Manifesto conservador de código/dependências e verificação antes de replay/checkpoint |
| `services/research/runner.py` | Jobs por instrumento/variante, isolamento, orçamento e retomada |
| `services/research/metrics.py` | Métricas gerais e agrupamentos a partir dos trades normalizados |
| `services/research/evaluation.py` | Splits/purga, bootstrap por blocos e classificação de pesquisa |
| `services/research/artifacts.py` | Fingerprints, campanhas/checkpoints e publicação atômica de resultados |
| `services/research/reporting.py` | Relatório legível regenerável sem reexecutar estratégia |
| `services/research/cli.py`, `__main__.py` | TOML, subcomandos e códigos de saída |
| `tests/research/` | Testes offline por responsabilidade; fixtures pequenas e versionadas em Python |
| `scripts/benchmark_research.py` | Medição reproduzível, sem conexão MT5 |
| `docs/research/README.md`, `docs/research/examples/*.toml` | Manual operacional de pesquisa e configurações ilustrativas |

Criar `__init__.py` vazios em `providers/`, `adapters/` e `tests/research/` junto às primeiras tarefas que os usam. Nenhuma alteração em `api/main.py`, `config.py`, `.env*`, `services/backtest/`, `services/storage/sqlite_store.py`, workers ou regras dos motores faz parte deste plano. Uma incompatibilidade comprovada exige proposta específica, não edição silenciosa.

## 2. Vocabulário e contratos compartilhados

Definir os modelos abaixo na tarefa 1 para impedir divergências entre tarefas. Usar tuplas/valores imutáveis internamente e JSON estrito nas fronteiras. `Config` é `Mapping[str, JSONValue]`; aceitar somente chaves declaradas por cada schema. `UTCSecond=int`, `Timeframe=Literal['M5','M15','H1','H4']`.

| Tipo | Campos/semântica que consumidores podem assumir |
| --- | --- |
| `SourceIdentity`, `SeriesKey`, `Bar`, `InstrumentSpec`, `ClockProfile`, `CalendarProfile` | Campos descritos no spec §5; identidade e perfis não dependem do estado atual do terminal |
| `InstrumentKey` | `source_uid`, `broker_symbol`; unidade física dos jobs, caches e fingerprints, nunca só alias/canônico |
| `AssetClassMap` | `version`, entradas imutáveis por `(source_uid,broker_symbol)`; classes do spec §5; ausência é `unknown`, sem chamar a heurística operacional |
| `TimeRange` | `start:int`, `end:int`, semiaberto e `start < end` |
| `EventTime` | `lower_utc:int`, `upper_utc:int`, inclusivos, `lower<=upper`; instante exato tem limites iguais; `None` representa evento desconhecido |
| `AcquisitionSpec` | `source`, `series`, `requested`, `closed_at_utc`, perfis, metadados, `refresh=False`, política de chunks/retries e configuração de terminal separada dos dados públicos |
| `ChunkRequest` | `chunk_id`, `series`, `requested:TimeRange`, `closed_at_utc`, `policy_hash` |
| `FetchResult` | `bars:tuple[Bar,...]`, `error_code:Optional[str]`, `error_message:Optional[str]`, metadados de origem; vazio sem erro é representável |
| `SourceDescriptor`, `AttemptRecord` | Descritor congelado do spec §5 com hash; tentativa com chunk, ordinal, status, erro e contagens, sem segredos |
| `SeriesAudit` | `key`, `requested`, `watermark`, `descriptors`, `checkpoints`, `attempts`, `unresolved_errors`, `effective_segments`; inclui erros sem barras e distingue histórico auditável de qualidade efetiva |
| `CoverageReport` | Contagens, segmentos/lacunas tipadas, status `complete/partial/unknown/error` e motivos; o schema é o mesmo para aquisição e manifesto |
| `AcquisitionResult` | Status, checkpoint IDs, relatórios por série e erros; `dry_run` nunca contém dados inventados |
| `DatasetSpec`, `DatasetManifest`, `DatasetHandle` | Conteúdo do spec §5/7; handle contém `path:Path` e `manifest`, não conexão aberta |
| `DataRequirements` | Séries exigidas/opcionais, mínimo de barras de contexto por TF, janela de contexto/cauda e caminhos disponíveis; warm-up é contagem, não duração aproximada |
| `SeriesData` | `key`, `bars:tuple[Bar,...]`, `instrument`, `clock`, `calendar`, `coverage` |
| `AdapterInput` | `instrument_key:InstrumentKey`, `symbol` igual ao broker_symbol dessa chave, `variant_id`, `series:Mapping[Timeframe,SeriesData]`, `evaluation:TimeRange`, `data_end_utc`, configurações/aliases congelados; todas as séries pertencem à mesma chave física |
| `TradeRecord`, `AdapterResult` | Trade do spec §8 com `decision_event/entry_event/exit_event:Optional[EventTime]`, escalares só se exatos, `native_status` e `sample_status` separados; resultado tem `records`, diagnósticos JSON, contadores, `quality:tuple[QualityIssue,...]` e `clock_assessment:Optional[ClockAssessment]` (obrigatório para ICT, não aplicável a DST); não inclui telemetria no fingerprint |
| `ICTClockMode`, `ClockAssessment` | Modos `native_input_parity/historical_verified`; assessment com `native_parity:pass/fail/not_tested`, `operational_parity:not_claimed`, `historical_fidelity:pass/unverified/unsupported` e evidência. `pass` só após testes no domínio restrito do spec §8 |
| `CostRule`, `CostProfile` | Regras por série/vigência e cenários do spec §10, campos explícitos sem defaults econômicos ocultos |
| `CostMode`, `ResolvedCostRule` | `CostMode=Literal['net_scenarios','gross_only']`; regra resolvida tem `rule_id`, `scenario`, `policy='entry_locked'`, `instrument_hash` e taxas congeladas |
| `CostedTrade` | `trade:TradeRecord`, `scenario`, `cost_r:Optional[float]`, `net_r:Optional[float]`, `cost_reason:Optional[str]`, `resolved_rule:Optional[ResolvedCostRule]` |
| `QualityIssue`, `QualityScope` | Código, severidade `blocking/warning`, evidência, intervalo opcional e escopo por job/série/estratégia/variante/caminho; `None` em dimensão significa curinga explícito |
| `JobCoverage`, `QualityIndex` | Inventário de jobs esperados, séries de dependência, caminhos, status e intervalos causais, inclusive zero sinais/falha; issues referenciam esse inventário, não apenas trades retornados |
| `CohortSpec` | `cohort_id`, estratégia, variante, caminho, séries selecionadas e filtros causais predeclarados; não selecionada depois pelo resultado/qualidade |
| `RecordPartitions` | Tuplas por `development`, `holdout`, `purged`, `carry_in`, `censored`, `outside`, com motivos por record ID; cada registro ocorre em no máximo uma partição |
| `WeeklyBlocks`, `BootstrapResult` | Grade UTC e somas R/contagens por semana/série/cenário, IDs ambíguos; resultado com IC por cenário, índices comuns, amostras válidas/invalidas e motivos |
| `EvaluationProtocol` | Ranges desenvolvimento/holdout, embargo, `seed=20261201`, `resamples=2000`, `min_valid_resample_fraction=0.95`, `min_closed=100`, `min_nonempty_weeks=20`, séries primárias por canônico e restrições de qualidade |
| `VariantSpec` | `variant_id`, `parameters:Config`; lista finita declarada, não espaço de hyperopt |
| `RunSpec` | `campaign_id`, `dataset_id`, `strategy_id`, `variants`, janela, `cost_mode`, `cost_profile:Optional[CostProfile]`, `cohorts:tuple[CohortSpec,...]`, protocolo, `workers=1`, `memory_budget_mb`, `seed`, `code_baseline:CodeBaseline`, referência a campanhas já consultadas |
| `CodeBaseline`, `CodeFingerprint` | Base acordada de G0 e manifesto atual estendido com fontes de pesquisa, versões transitivas instaladas, recursos auxiliares e timezone, paths relativos/hash; identidade e conteúdo sem segredos |
| `JobResult`, `RunResult` | Fingerprint, status completo/parcial/erro, resultados por variante/símbolo/cenário, tempos e motivos, `quality:QualityIndex`; um job pode falhar sem perder os outros |
| `MetricsReport`, `EvaluationResult`, `ArtifactPaths` | Objetos JSON tipados para métricas, decisões com motivos/IC e caminhos publicados; definidos sem NaN/Infinity |

`ResearchError(code: str, message: str, details: Config)` é a exceção esperada. Erro de domínio é serializado; erro inesperado conserva traceback no diagnóstico local sem segredos. `CheckpointStore` é um Protocol com `load(job_fingerprint: str) -> JobResult | None` e `save(job_fingerprint: str, result: JobResult) -> None`.

Os campos redundantes `RunSpec.seed` e `EvaluationProtocol.seed` devem ser iguais; divergência é erro de configuração. A produção de `record_id` inclui fonte/instrumento, oportunidade, variante e caminho; custos não geram novos `TradeRecord`, somente `CostedTrade` por cenário. Métricas e avaliação nunca fundem essas dimensões.

`EvaluationProtocol` congela `week_assignment='entry_utc'`, `cost_regime_policy='entry_locked'` e as coortes antes do run. `net_scenarios` requer baseline/stress; `gross_only` aceita perfil ausente e cria somente cenário `gross_only` com líquido desconhecido. Data/qualidade é propagada da aquisição até o dataset, job e coorte, preservando todos os motivos. Tipos descritos nesta seção são produzidos na tarefa 1; sua lógica é implementada nas tarefas proprietárias.

### Checklist desta revisão documental (não é execução do produto)

- [x] Conferir parecer com política e código temporal/classificação locais.
- [x] Propor contratos fechados e gates no desenho, preservando decisões humanas pendentes.
- [x] Atualizar interfaces, unidades TDD e casos de teste do plano.
- [x] Verificar documentação primária MT5 e consistência entre os documentos.
- [x] Reler alterações e conferir diff/paths sem executar o produto.

## 3. Tarefas de implementação

### Task 1: Contratos offline, identidade e validação básica

**Files:**
- Create: `services/research/__init__.py`, `contracts.py`, `identity.py`, `clock.py`, `validation.py` no pacote acima.
- Create: `services/research/providers/__init__.py`, `providers/base.py`, `adapters/__init__.py`, `adapters/base.py`.
- Test: `tests/research/__init__.py`, `test_contracts.py`, `test_import_boundary.py`.

**Interfaces:**
- Produces: modelos da seção 2; `canonical_json(value: JSONValue) -> str`; `fingerprint(value: JSONValue) -> str`.
- Produces: `utc_second(value: datetime) -> int`; `validate_bar(bar: Bar) -> None`; `freeze_aliases(symbols: Sequence[str]) -> Config`.
- Produces: `source_uid(broker_server: str, feed_label: str) -> str`; `freeze_asset_classes(version: str, entries: Mapping[tuple[str,str],str]) -> AssetClassMap`; `event_in_range(event: EventTime | None, interval: TimeRange) -> bool`.
- Produces: `assert_research_path(path: Path, *, root: Path, forbidden: Sequence[Path]) -> Path`, resolvendo caminho real, case-insensitive no Windows e destinos de arquivos existentes.
- Produces: `HistoricalProvider.fetch(request: ChunkRequest) -> FetchResult`; `ResearchAdapter.requirements(config: Config) -> DataRequirements`, `.run(data: AdapterInput, config: Config) -> AdapterResult`, `.implementation_files() -> tuple[Path,...]`, além de `strategy_id` e `version`.

- [ ] **Step 1: Escrever testes de contratos e da fronteira de importação.** Criar uma barra válida com preço negativo e envelope OHLC coerente; outra com NaN. Rodar um subprocesso cujo import hook recusa MetaTrader5 e módulos operacionais (`api.main`, `services.operational_runtime`, workers, treinamento).
  ```python
  def test_offline_import_does_not_load_mt5(import_probe):
      assert import_probe('services.research').returncode == 0
      assert import_probe('services.research.adapters.base').returncode == 0

  def test_contracts_reject_naive_time_and_nonfinite_prices(naive_dt, nan_bar, negative_price_bar):
      with pytest.raises(ResearchError, match='timezone_required'):
          utc_second(naive_dt)
      with pytest.raises(ResearchError, match='nonfinite_price'):
          validate_bar(nan_bar)
      assert validate_bar(negative_price_bar) is None
  ```
  Testar ainda schema desconhecido, range vazio, símbolo de origem preservado, instrumentos distintos, aliases congelados após mudança externa e hash independente da ordem de chaves. `test_source_uid_binds_server_and_feed` exige UID diferente ao mudar servidor ou feed; `test_natgas_never_uses_six_letter_forex_heuristic` exige `unknown` sem mapa e `commodities` com entrada explícita. `test_event_interval_must_fit_entire_half_open_range` exige `[a,a]` dentro, `[b,b]` fora e `[b-1,b]` fora de `[a,b)`. Não considerar preço zero automaticamente inválido; risco zero será rejeitado em outra fronteira.
- [ ] **Step 2: Confirmar RED.** Run: `py -3.14 -B -m pytest tests/research/test_contracts.py tests/research/test_import_boundary.py -q`. Expected: falha por pacote/funções ainda ausentes, não por MT5 ou fixtures malformadas.
- [ ] **Step 3: Implementar os contratos e validadores mínimos.** JSON canônico usa ordenação de chaves, separadores estáveis e `allow_nan=False`; representar campos indefinidos como `None` com motivo. Capturar aliases apenas na construção do manifesto. Não importar SDK, store, registry legado ou runtime.
- [ ] **Step 4: Confirmar GREEN.** Repetir o comando; expected: todos os testes passam em ambiente sem MT5. Incluir teste de caminho `..`/symlink que escape da raiz autorizada.
- [ ] **Step 5: Commit restrito.** `git add services/research tests/research/test_contracts.py tests/research/test_import_boundary.py tests/research/__init__.py`; `git commit -m "feat(research): define offline contracts and boundaries"`.

**Deliverable:** contratos importáveis sem plataforma de negociação e identidade física independente de aliases.

### Task 2: Arquivo histórico com revisões e checkpoints atômicos

**Files:** Create: `services/research/archive.py`. Test: `tests/research/test_archive.py`.

**Interfaces:**
- Consumes: `SeriesKey`, `Bar`, `ChunkRequest`, `CoverageReport` e proteção de caminhos da tarefa 1.
- Produces: `HistoryArchive(path: Path, *, root: Path, forbidden: Sequence[Path])` com `commit_chunk(request: ChunkRequest, bars: Sequence[Bar], coverage: CoverageReport, *, descriptor: SourceDescriptor, attempts: tuple[AttemptRecord,...]) -> int`, `watermark() -> int`, `checkpoint(chunk_id: str) -> CoverageReport | None`, `snapshot() -> ContextManager[ArchiveSnapshot]` e `close() -> None`.
- Produces: `ArchiveSnapshot.watermark:int`, `.read_series(key: SeriesKey, interval: TimeRange) -> Iterator[Bar]` e `.series_audit(key: SeriesKey, interval: TimeRange) -> SeriesAudit`; todos os dados/descritores/checkpoints respeitam a mesma transação e watermark capturados ao entrar no context manager.

- [ ] **Step 1: Escrever testes de idempotência, reversão e atomicidade.** Fixtures usam a mesma barra em três ingestos, closes 100→101→100, e snapshots nos respectivos watermarks. Injetar falha antes do commit do checkpoint.
  ```python
  def test_bar_revision_reversion_is_not_lost(revision_case):
      assert revision_case.latest.close == 100
      assert revision_case.at_second_watermark.close == 101
      assert revision_case.observation_count == 3

  def test_bars_and_checkpoint_commit_together(interrupted_chunk):
      assert interrupted_chunk.persisted_bars == ()
      assert interrupted_chunk.checkpoint is None
  ```
  Cobrir duas fontes com mesmo alias, reingestão idêntica sem revisão espúria, 100.005 barras sem truncamento, lock entre processos e tentativa de abrir `ops.sqlite`/hardlink para arquivo protegido. `test_series_audit_includes_failed_empty_chunks_at_snapshot` exige tentativas/erros/descritores de chunk sem barras e exclui commits posteriores; `test_source_uid_cannot_be_rebound` recusa descritor de outro servidor/feed com UID já vinculado. Se o host não permitir links, usar teste específico Windows separado e teste de normalização portável.
- [ ] **Step 2: Confirmar RED.** Run: `py -3.14 -B -m pytest tests/research/test_archive.py -q`; expected: arquivo/API ausente.
- [ ] **Step 3: Implementar `HistoryArchive`.** Tabelas `observations`, `chunks`, `attempts`, `source_descriptors`, `schema_meta`; sequência monotônica para todo commit de chunk, mesmo sem barras. Comparar payload com a última observação, não com qualquer hash anterior. Lock de escritor com lib padrão (`msvcrt` Windows, `fcntl` nos testes POSIX), liberado pelo SO em crash; transação SQLite por chunk, sem retenção. `ArchiveSnapshot.read_series` seleciona a última versão até o watermark e retorna ordem UTC; `series_audit` consulta por série/interseção de intervalo, agrega evidências e diferencia problemas atuais de erros históricos resolvidos.
- [ ] **Step 4: Confirmar GREEN.** Repetir a suíte, verificando que o teste volumoso compara primeira/última barra e contagem exata. Reabrir o banco após a falha injetada para não testar somente cache em memória.
- [ ] **Step 5: Commit.** `git add services/research/archive.py tests/research/test_archive.py`; `git commit -m "feat(research): add revisioned historical archive"`.

**Deliverable:** histórico independente, sem janela de retenção, retomável e consistente.

### Task 3: Provedor MT5 isolado e somente de leitura

**Files:** Create: `services/research/providers/mt5.py`. Test: `tests/research/test_mt5_provider.py`.

**Interfaces:**
- Consumes: `HistoricalProvider`, `ChunkRequest`, perfis da fonte e proteção de caminhos.
- Produces: `MT5HistoricalProvider(terminal: Config, source: SourceIdentity, *, sdk: object | None = None)` com `.connect(*, allow_mt5: bool) -> None`, `.fetch(request: ChunkRequest) -> FetchResult`, `.metadata(symbol: str) -> InstrumentSpec`, `.close() -> None`.
- `terminal` aceita exatamente `executable`, `expected_data_directory`, `forbidden_executables`, `forbidden_data_directories`, `exclusive_research_ack`, `policy_exception_reference`, `provisioning_approval_reference`; não aceita credenciais, auto-discovery ou login. Referências documentam aceites externos reais, não os fabricam. Sem elas, `connect` recusa antes de importar/conectar o SDK real.

- [ ] **Step 1: Escrever testes com SDK fake que registra ordem e thread de cada chamada.** Consultar `[2020-01-01T00:00Z,2020-01-02T00:00Z)` e devolver uma barra no fim inclusivo para testar filtragem.
  ```python
  def test_rejects_operational_terminal_alias_before_symbol_select(terminal_alias_case):
      assert terminal_alias_case.error.code == 'unsafe_terminal'
      assert 'symbol_select' not in terminal_alias_case.sdk_calls

  def test_utc_half_open_request_uses_inclusive_api_end(provider_case):
      assert provider_case.api_to.isoformat() == '2020-01-01T23:59:59+00:00'
      assert all(b.open_time_utc < provider_case.request.requested.end for b in provider_case.result.bars)
  ```
  `test_missing_policy_exception_never_initializes` e `test_missing_provisioning_never_initializes` exigem `initialize_calls==0`. `test_wrong_runtime_directory_is_detected_only_after_initialize` exige uma inicialização, nenhuma seleção de símbolos e erro `unsafe_terminal`: evidencia a limitação, não uma proteção pré-conexão inexistente. Cobrir recusa sem `allow_mt5`, servidor diferente, thread errada, erro `None` com `last_error`, array vazio, shutdown somente de conexão possuída, ausência do SDK no import e metadados desconhecidos. SDK fake falha se qualquer ordem, mudança de conta ou escrita de configuração for solicitada.
- [ ] **Step 2: Confirmar RED.** Run: `py -3.14 -B -m pytest tests/research/test_mt5_provider.py -q`; expected: provedor ausente, sem importar o SDK real.
- [ ] **Step 3: Implementar o provedor.** Conferir aceites e caminhos antes de `initialize(executable)` e conferir terminal/data directory/servidor após conectar, antes de `symbol_select`; o rótulo comercial do feed continua declarado/evidenciado, não certificado pela API. Import local do SDK só em `connect`. Guardar thread proprietária; mapear quatro timeframes explicitamente; converter epochs para `Bar` sem deslocamento implícito, preservando `source_time_raw`. Capturar `last_error` imediatamente. Não usar os serviços MT5 operacionais. Não apresentar o teste pós-conexão como garantia de nunca tocar um terminal mal provisionado.
- [ ] **Step 4: Confirmar GREEN.** Repetir testes; confirmar pela trilha fake que só há chamadas permitidas e a inclusão da última barra ainda em formação é filtrada pelo watermark de fechamento, não pelo relógio da execução do teste.
- [ ] **Step 5: Commit.** `git add services/research/providers/mt5.py tests/research/test_mt5_provider.py`; `git commit -m "feat(research): add explicit isolated MT5 history provider"`.

**Deliverable:** fronteira proposta de aquisição testada com SDK fake, sem conexão real e ainda dependente de G5/exceção arquitetural.

### Task 4: Aquisição por datas, cobertura e retomada

**Files:** Create: `services/research/acquisition.py`. Modify: `services/research/validation.py` — adicionar auditoria de cobertura. Test: `tests/research/test_acquisition.py`, `test_coverage.py`.

**Interfaces:**
- Consumes: arquivo e provider anteriores.
- Produces: `plan_chunks(spec: AcquisitionSpec) -> tuple[ChunkRequest,...]`; `acquire(spec: AcquisitionSpec, provider: HistoricalProvider, archive: HistoryArchive, *, sleep: Callable[[float],None], dry_run: bool = False) -> AcquisitionResult`.
- Produces: `audit_coverage(key: SeriesKey, bars: Sequence[Bar], requested: TimeRange, *, calendar: CalendarProfile, closed_at_utc: int) -> CoverageReport`.

- [ ] **Step 1: Escrever testes com respostas fake por chunk.** Casos: interrupção após primeiro commit e retomada; duas respostas vazias; erro de transporte depois de dados parciais; overlap de bordas; repetição sem progresso; `refresh` revisando uma barra; chunks de 7 dias M5/30 dias demais; consulta antes da data mínima disponível.
  ```python
  def test_resume_skips_only_audited_matching_chunks(resume_case):
      assert resume_case.completed_chunk_calls == 1
      assert resume_case.resumed_series == resume_case.uninterrupted_series

  def test_empty_unknown_calendar_is_not_complete(empty_unknown_case):
      assert empty_unknown_case.coverage.status == 'unknown'
      assert empty_unknown_case.provider_calls == 2
      assert empty_unknown_case.result.status == 'partial'
  ```
  Calendário fixture: 24x7 declarado com um buraco é `unexpected`; fechamento explícito de sábado não é erro; o mesmo sábado com calendário desconhecido é `unknown`, não `complete`. Barra inválida fica em diagnóstico/quarentena e bloqueia cobertura; não desaparece silenciosamente.
- [ ] **Step 2: Confirmar RED.** Run: `py -3.14 -B -m pytest tests/research/test_acquisition.py tests/research/test_coverage.py -q`; expected: funções novas ausentes.
- [ ] **Step 3: Implementar planejamento, aquisição e auditoria.** No máximo 3 tentativas, esperas 1/2 segundos injetadas, parada após duas respostas sem progresso; não confundir retry idêntico com nova cobertura. Passar `descriptor` e todas as `attempts` a `commit_chunk`, inclusive em erro/vazio; persistir barras, evidência e checkpoint juntos. Desconhecido/parcial exige `refresh` para tentar novamente. `dry_run` não conecta, cria arquivo nem chama `fetch`. Calendários só classificam fechamento quando explicitamente documentado no perfil congelado.
- [ ] **Step 4: Confirmar GREEN.** Repetir testes; expected: série retomada idêntica à aquisição sem interrupção, contagens e datas observadas corretas, falha de um símbolo preservando os outros como resultado parcial.
- [ ] **Step 5: Commit.** `git add services/research/acquisition.py services/research/validation.py tests/research/test_acquisition.py tests/research/test_coverage.py`; `git commit -m "feat(research): acquire and audit resumable historical ranges"`.

**Deliverable:** download planejado e retomável com profundidade efetivamente recebida explícita.

### Task 5: Datasets imutáveis, completos ou diagnosticamente parciais

**Files:** Create: `services/research/datasets.py`. Test: `tests/research/test_datasets.py`.

**Interfaces:**
- Consumes: `HistoryArchive`, `DatasetSpec`, perfis, contratos e hashes.
- Produces: `freeze_dataset(archive: HistoryArchive, spec: DatasetSpec, destination: Path, *, allow_partial: bool = False) -> DatasetHandle`.
- Produces: `open_dataset(path: Path, *, verify: bool = True) -> DatasetHandle`; `load_series(dataset: DatasetHandle, key: SeriesKey, interval: TimeRange) -> SeriesData`.
- `freeze_dataset` usa `with archive.snapshot() as snapshot` e consulta `snapshot.read_series` + `snapshot.series_audit` por série/intervalo; não aceita cobertura externa substituindo a evidência do arquivo.

- [ ] **Step 1: Escrever testes em diretórios temporários.** Usar snapshots iguais em duas raízes e uma atualização concorrente posterior ao watermark; dataset parcial exige opção explícita e mantém seus motivos.
  ```python
  def test_dataset_id_ignores_location_but_not_selected_content(snapshot_case):
      assert snapshot_case.first_id == snapshot_case.same_content_other_root_id
      assert snapshot_case.first_id != snapshot_case.changed_selected_bar_id
      assert snapshot_case.old_snapshot_close == 100

  def test_tampered_dataset_fails_before_strategy_load(tampered_case):
      assert tampered_case.error.code == 'dataset_hash_mismatch'
      assert tampered_case.adapter_calls == 0
  ```
  Cobrir revisão fora do intervalo sem mudar ID; mudança de calendário/alias/classe selecionados mudando ID; mudança de custo sem mudar dataset (custo muda run); arquivo incompleto, publicação concorrente, read-only, caminho protegido e leitura acima de 100.000 barras. `test_freeze_joins_bars_checkpoints_errors_and_descriptors` inclui um chunk bem-sucedido, outro sem barras com erro e um descritor; o manifesto mantém os três. `test_resolved_transport_error_is_audit_not_current_gap` conserva a tentativa antiga sem penalizar segmento depois completo. `test_conflicting_descriptors_block_freeze` exige erro estruturado. `test_dataset_staging_and_destination_share_filesystem` e `test_existing_destination_is_verified_not_overwritten` fixam publicação segura. Watermark global, paths e telemetria são auditados, mas não entram no hash semântico; um metadado histórico assumido fica visível.
- [ ] **Step 2: Confirmar RED.** Run: `py -3.14 -B -m pytest tests/research/test_datasets.py -q`; expected: funções ausentes.
- [ ] **Step 3: Implementar freeze e leitura.** Seleção consistente no snapshot; recomputar cobertura das barras com segmentos de `SeriesAudit` e anexar descritores/checkpoints/erros ao manifesto. Validar ordenação, unicidade, fechamento e intervalos; materializar staging irmão do destino final no mesmo filesystem, computar hashes e publicar por rename sem sobrescrita. Descartar staging somente criado por esta tentativa. Em corrida, verificar integridade e igualdade semântica do destino antes de reutilizar, sem exigir telemetria idêntica. `load_series` abre `mode=ro`.
- [ ] **Step 4: Confirmar GREEN.** Repetir testes e verificar que nenhum arquivo do dataset anterior mudou após revisão do arquivo histórico.
- [ ] **Step 5: Commit.** `git add services/research/datasets.py tests/research/test_datasets.py`; `git commit -m "feat(research): freeze verifiable immutable datasets"`.

**Deliverable:** um input auditável pode ser usado por várias estratégias sem redownload nem cópia por run.

**Parada G1:** revisar evidência de aquisição fake, audit agregado e freeze antes dos adaptadores. Nenhuma profundidade histórica real foi demonstrada por esses testes.

### Task 6: Adaptador DST com paridade e fronteiras corretas

**Files:** Create: `services/research/adapters/dst.py`. Test: `tests/research/test_dst_adapter.py`. Read only: `services/dema_supertrend_indicators.py`, `tests/test_dema_supertrend.py`, `tests/test_exit_experiments.py`.

**Interfaces:**
- Consumes: `ResearchAdapter`, `AdapterInput`, `DataRequirements`, `TradeRecord`.
- Produces: `DSTAdapter`, `strategy_id='dst'`; parâmetros aceitos exatamente `timeframe`, `dema_length`, `atr_period`, `atr_multiplier`, `exit_mode`, `min_hold_bars`. Defaults resolvidos: M15, 200, 12, 3.0, `flip`, 0.
- `.requirements()` exige ao menos `max(2*dema_length-1, atr_period)` barras de contexto antes do primeiro período pontuado e declara inicialização/convergência no diagnóstico. `.run()` chama o `run_backtest()` nativo uma vez por série/variante.

- [ ] **Step 1: Escrever testes com série determinística que produz trades fechados e um aberto; testar também `dema_length=200`.** Comparar entradas/saídas/R ao resultado nativo da mesma série, não apenas número de operações. Testes de política podem fixar indicadores como a suíte existente, sem alterar produção.
  ```python
  def test_dst_adapter_matches_native_trade_fields(parity_case):
      assert parity_case.normalized_closed_trades == parity_case.native_closed_trades
      assert parity_case.open_trade.gross_r is None

  def test_carry_in_blocks_entries_without_becoming_scored_trade(carry_in_case):
      assert carry_in_case.scored_entry_times == carry_in_case.native_eligible_entry_times
      assert carry_in_case.carry_in_count == 1
      assert carry_in_case.restarted_at_boundary is False
  ```
  Incluir: stop e flip na mesma barra; reversão na barra da saída; cauda sem novas entradas pontuadas; entrada no fechamento usando `open_time+duration` em UTC (não timestamp de abertura do indicador); stop intrabar com `EventTime(bar_open,bar_close)` de limites inclusivos; 398 barras ainda não satisfazem DEMA(200); prefixos de sinais sem futuro; stop/risco nulo é `invalid`. Preservar `native_status` e `sample_status` separados. O caminho DST é `path='native'`.
- [ ] **Step 2: Confirmar RED.** Run: `py -3.14 -B -m pytest tests/research/test_dst_adapter.py -q`; expected: adaptador ausente.
- [ ] **Step 3: Implementar `DSTAdapter`.** Converter barras ao formato nativo com horários UTC-naive somente na fronteira que não aplica semântica de servidor; mapear eventos de fechamento ao instante UTC correto. Rodar contexto+avaliação+cauda continuamente e filtrar a coorte depois. Preservar carry-in e não usar buckets estatísticos nativos como métricas finais. Listar os arquivos do motor em `.implementation_files()`.
- [ ] **Step 4: Confirmar GREEN e paridade existente.** Run: `py -3.14 -B -m pytest tests/research/test_dst_adapter.py tests/test_dema_supertrend.py tests/test_exit_experiments.py -q`; expected: novos testes e regressões passam sem editar o motor.
- [ ] **Step 5: Commit.** `git add services/research/adapters/dst.py tests/research/test_dst_adapter.py`; `git commit -m "feat(research): adapt native DST replay with causal boundaries"`.

**Deliverable:** primeiro backtest histórico offline usando as regras DST reais e mantendo posições abertas separadas.

### Task 7A: Política de relógio ICT e oráculo independente

**Files:** Modify: `services/research/clock.py`. Test: `tests/research/test_clock.py`. Read only: `services/trade_enrichment.py`, `services/operational_runtime.py`, `services/ict/engine.py`.

**Interfaces:**
- Consumes: `ClockProfile`, `ICTClockMode`, `EventTime`, contratos da tarefa 1 e domínio do spec §8.
- Produces: `ICTClockPolicy(profile: ClockProfile, mode: ICTClockMode, *, calendar: CalendarProfile)` com `.validate(interval: TimeRange) -> ClockAssessment`, `.to_engine(utc: int) -> datetime`, `.from_engine(value: datetime) -> int`, `.offset_for_engine(value: datetime) -> float`; o calendário é input explícito para validar o domínio UTC, não configuração global implícita.
- Em ambos os modos, entrada/saída temporal é UTC-naive, **sem** projeção para hora local. A função de offset interpreta o argumento como UTC-naive. `historical_verified` exige feed/calendário UTC e offset zero documentado em todo contexto+avaliação+cauda; demais perfis dão `unsupported_clock`. Modo nativo permite offsets históricos explícitos, mas a fidelidade fica `unverified`; `operational_parity='not_claimed'` em todos os casos.

- [ ] **Step 1: Escrever `test_clock_oracle_distinguishes_three_claims`, `test_native_mode_keeps_247_transition_bars` e `test_historical_mode_rejects_nonzero_offset`.** Oracle próprio usa `zoneinfo` e instantes individuais, sem chamar helpers temporais do motor. Perfil UTC/zero deve concordar para killzones NY e referências de calendário; perfil fixo +2 deve evidenciar a divergência sem aceitar paridade como fidelidade. Em 27–30/03/2026 e 23–26/10/2026 com schedule explícito, exigir mesma contagem/ordem UTC das barras 24/7 e nenhuma hora fundida; `native_parity` só é marcado pass pela comparação da tarefa 7B. Sem evidência de epoch UTC, recusar ambos os modos.
- [ ] **Step 2: Confirmar RED.** `py -3.14 -B -m pytest tests/research/test_clock.py -q`; expected: política nova ausente, não falta de timezone do host mascarada como resultado do motor.
- [ ] **Step 3: Implementar `ICTClockPolicy`.** Conversões invertíveis por UTC, schedule congelado e sem offset atual. Oracle permanece no teste. Registrar `historical_clock_approximation` por série/intervalo no diagnóstico; na ausência de prova de alcance causal, preparar bloqueio do job inteiro. Não consertar o motor, deslocar timestamps ou recortar transições.
- [ ] **Step 4: Confirmar GREEN.** Repetir suíte; expected: round-trip UTC, classificação de domínio e divergências esperadas corretos. Versão/recurso de timezone do oracle fica registrada; ausência de tzdata é bloqueio de ambiente, não PASS.
- [ ] **Step 5: Commit.** `git add services/research/clock.py tests/research/test_clock.py`; `git commit -m "feat(research): delimit ICT clock claims and supported domain"`.

**Deliverable:** domínio temporal explícito, sem promessa de ICT histórico geral em EET/EEST.

### Task 7B: Paridade nativa ICT e fronteira de importação

**Files:** Create: `services/research/adapters/ict.py`, `tests/research/test_ict_adapter.py`. Modify: `tests/research/test_import_boundary.py`.

**Interfaces:**
- Consumes: tarefa 7A; `replay_symbol()` existente, sem CLI, store instanciado ou treinamento.
- Produces: `ICTAdapter`, `strategy_id='ict'`; parâmetros `timeframes`, `htf`, `window`, `engine_config`, `min_score`, `min_rr_confirmed`, `include_context`, `clock_mode`. Defaults: H4/H1/M15, H4, 400, configuração nativa completa congelada, 55, 1.0, True, `native_input_parity` (diagnóstico explicitamente rotulado). O modo é congelado no run; não há fallback silencioso entre modos.

- [ ] **Step 1: Escrever `test_ict_native_fields_match_same_input` com fixture própria não vazia e `test_ict_import_has_no_operational_effects`.** Comparar ideias/campos do replay direto e adaptado na mesma entrada/configuração, exceto `seconds` e contexto adicional opcional. Importar em subprocesso/worktree sem `.env` operacional: MT5/runtime proibidos; importação transitiva de `config`/`SQLiteStore` é observada, mas instanciação de store, chamadas de treino e acesso a arquivos operacionais são sentinelas. Não importar `alert_worker` para montar fixtures.
- [ ] **Step 2: Confirmar RED.** `py -3.14 -B -m pytest tests/research/test_ict_adapter.py tests/research/test_import_boundary.py -q`; expected: adaptador ausente. Falha de isolamento da base é um bloqueador real, não motivo para afrouxar o teste.
- [ ] **Step 3: Implementar invocação explícita de `replay_symbol`.** Usar política da tarefa 7A, canonical congelado e config resolvida; não usar `offset_rule(live_offset)`. Guardar diagnóstico nativo sem barras completas. `implementation_files()` fornece raízes de código à tarefa 9A, não lista transitiva supostamente completa. Se o módulo não importar com segurança, parar e pedir proposta separada de extração; não monkeypatchar config/motor em produção.
- [ ] **Step 4: Confirmar GREEN e paridade.** `py -3.14 -B -m pytest tests/research/test_ict_adapter.py tests/research/test_import_boundary.py tests/test_ict_replay.py -q`; expected: ideias não vazias, `native_parity='pass'`, `operational_parity='not_claimed'`, fidelidade histórica nunca inferida só da igualdade.
- [ ] **Step 5: Commit.** `git add services/research/adapters/ict.py tests/research/test_ict_adapter.py tests/research/test_import_boundary.py`; `git commit -m "feat(research): prove same-input ICT parity without operational effects"`.

**Deliverable:** paridade da função, não equivalência automática com cache/live ou história verdadeira.

### Task 7C: Normalização ICT, requisitos, caminhos e qualidade

**Files:** Modify: `services/research/adapters/ict.py`. Create: `tests/research/test_ict_normalization.py`.

**Interfaces:**
- Consumes: saída nativa da tarefa 7B, `ideas.WINDOWS`, `ideas.HORIZON_SLACK`, `ideas.HORIZON_EXTRA`, `TradeRecord` e `QualityIssue`.
- Produces: `ICTAdapter.requirements(config: Config) -> DataRequirements` e `.run(data: AdapterInput, config: Config) -> AdapterResult` completos; resultado conserva mesmo `opportunity_id` entre `limit/m5`, com `record_id` diferente por variante/caminho.

- [ ] **Step 1: Escrever `test_ict_adapter_keeps_alternative_paths_separate`, `test_ict_tail_includes_safety_horizon` e `test_missing_m5_quality_only_blocks_dependent_path`.** Exigir duas vias independentes, cauda declarada pelo horizonte nativo completo, M5 ausente como `no_data`, não perda. Cobrir stop-first, ideia aberta, preço derivado de R identificado, eventos intrabar como intervalos, fechamento HTF exatamente no corte e prefixos causais. `test_ict_clock_issue_scope_is_preserved` exige modo nativo não verificado no job e divergências com evidência, sem eliminar trades/transições para obter aprovação histórica.
- [ ] **Step 2: Confirmar RED.** `py -3.14 -B -m pytest tests/research/test_ict_normalization.py -q`; expected: normalização/requisitos incompletos.
- [ ] **Step 3: Completar requisitos e tradução.** Exigir no mínimo `window` barras de contexto por TF e referências completas. M5 só bloqueia o caminho que depende dele. Cauda considera soma das janelas × slack + extra e dados negociados efetivos; horizonte de tracking não inventa trade fechado. Preservar `native_status` e motivos de censura/amostra separados, com qualidade escopada por série/caminho/job.
- [ ] **Step 4: Confirmar GREEN e regressões.** `py -3.14 -B -m pytest tests/research/test_ict_normalization.py tests/research/test_ict_adapter.py tests/research/test_clock.py tests/test_ict_replay.py -q`. Adicionalmente, em ambiente isolado, `py -3.14 -B -m pytest tests/test_backfill_context.py tests/test_ict_audit_replay_regressions.py -q`; expected: comportamento nativo preservado no domínio declarado, sem mudanças operacionais.
- [ ] **Step 5: Commit.** `git add services/research/adapters/ict.py tests/research/test_ict_normalization.py`; `git commit -m "feat(research): normalize ICT paths and scoped fidelity evidence"`.

**Deliverable e parada G2:** revisar DST e ICT separadamente. Aceitar paridade nativa não libera fidelidade histórica não suportada. Se ICT geral for requisito obrigatório, suspender esse ramo e redesenhar antes de prosseguir; DST pode ser aprovado independentemente.

### Task 8A: Seleção de vigência e autoridade de unidades de custos

**Files:** Create: `services/research/costs.py`, `tests/research/test_cost_regimes.py`.

**Interfaces:**
- Consumes: `TradeRecord`, `InstrumentSpec`, `CostProfile`, `CostRule` e `EventTime`.
- Produces: `resolve_cost_rule(trade: TradeRecord, profile: CostProfile, instrument: InstrumentSpec, *, scenario: str) -> ResolvedCostRule`; ausência/ambiguidade levanta `ResearchError` com código de domínio que a tarefa 8B converte em líquido desconhecido.

- [ ] **Step 1: Escrever `test_cost_regime_locks_at_entry`, `test_entry_interval_crossing_cost_boundary_is_unknown` e `test_instrument_units_are_not_overridden_by_cost_profile`.** Regra A até terça 00:00 UTC, B depois: trade com entrada exata segunda e saída quarta seleciona A integralmente; entrada exata terça seleciona B; intervalo segunda 23:59–terça 00:01 dá `ambiguous_cost_regime`. `point_size` 0.01 no instrumento e 0.1 no custo dá `instrument_cost_mismatch`, não 0.5R. Testar sobreposição, lacuna, base unknown e vigência de instrumento que não cobre a vida possível do trade (`instrument_regime_crossing`).
- [ ] **Step 2: Confirmar RED.** `py -3.14 -B -m pytest tests/research/test_cost_regimes.py -q`; expected: seletor ausente.
- [ ] **Step 3: Implementar `resolve_cost_rule`.** Política única `entry_locked`, com a entrada inteira em uma vigência semiaberta. Comparar unidades por representação decimal canônica (`Decimal(str(value))`), sem tolerância que esconda divergência. Instrumento congelado é autoridade; taxas e rule ID ficam resolvidos, inclusive financiamento fixado na entrada.
- [ ] **Step 4: Confirmar GREEN.** Repetir suíte; expected: regra/motivo exatos e nenhuma seleção pelo instante de saída ou pelo relógio atual.
- [ ] **Step 5: Commit.** `git add services/research/costs.py tests/research/test_cost_regimes.py`; `git commit -m "feat(research): resolve entry-locked cost regimes and units"`.

**Deliverable:** seleção auditável sem override de metadados ou rateio implícito de taxas.

### Task 8B: Aplicação em R e propagação explícita de gross_only

**Files:** Modify: `services/research/costs.py`. Create: `tests/research/test_costs.py`.

**Interfaces:**
- Consumes: tarefa 8A e `CostMode`.
- Produces: `apply_costs(trade: TradeRecord, profile: CostProfile | None, instrument: InstrumentSpec, *, mode: CostMode, scenario: str) -> CostedTrade`. Em `gross_only`, exigir `scenario='gross_only'`, permitir perfil ausente e retornar `cost_r/net_r=None`, motivo `gross_only`.

- [ ] **Step 1: Escrever `test_costs_scale_by_point_size_and_initial_risk` e `test_gross_only_never_becomes_zero_cost_net_result`.** Entrada 100, stop 99, bruto 2R, point_size 0.01, spread 2, slippage 1/lado, comissão 1 e financiamento 0 dão 0.05R e líquido 1.95R; com instrumento/perfil coerentes em 0.1 dão 0.5R. Entrada segunda 12:00 e saída quarta 00:00 = 1.5 dias, usando taxa A da tarefa 8A mesmo após mudança para B. Cobrir duração máxima de intervalos, sem limites suficientes, short, risco zero, custo negativo, zero explícito, aberto e ausência de regra; nenhum caso desconhecido vira líquido gratuito.
- [ ] **Step 2: Confirmar RED.** `py -3.14 -B -m pytest tests/research/test_costs.py -q`; expected: função ausente.
- [ ] **Step 3: Implementar fórmula do spec §10.** Não mudar fill, stop ou bruto; converter ausência/ambiguidade econômica ou incompatibilidade de instrumento do seletor em `net_r=None` com motivo. Erro estrutural de configuração, como regras sobrepostas, continua bloqueante, não é engolido como custo ausente. Registrar `duration_interval_upper_bound` e regra efetiva. Não ler `ICT_COST_R`, conta ou tick atual; não descontar spread duas vezes. Financiamento é proxy, sem rollover/triple swap/crédito.
- [ ] **Step 4: Confirmar GREEN.** `py -3.14 -B -m pytest tests/research/test_cost_regimes.py tests/research/test_costs.py -q`; expected: números e motivos exatos, sem NaN/Infinity ou divisão por zero.
- [ ] **Step 5: Commit.** `git add services/research/costs.py tests/research/test_costs.py`; `git commit -m "feat(research): apply explicit net scenarios and gross-only mode"`.

**Deliverable:** bruto/líquido separados, com vigência, unidade e modo conhecidos.

### Task 9A: Registry e fingerprint conservador de código transitivo

**Files:** Create: `services/research/registry.py`, `fingerprints.py`, `tests/research/test_fingerprints.py`, `test_extension_contract.py`.

**Interfaces:**
- Consumes: `CodeBaseline`, `ResearchAdapter.implementation_files()` como raízes e modelos da tarefa 1.
- Produces: `AdapterRegistry.register(strategy_id: str, factory: Callable[[],ResearchAdapter]) -> None`, `.create(strategy_id: str) -> ResearchAdapter`; `default_registry() -> AdapterRegistry` com factories lazy.
- Produces: `capture_code(baseline: CodeBaseline, *, repository: Path, resources: tuple[Path,...]) -> CodeFingerprint`; `verify_code(expected: CodeFingerprint) -> None`; `run_fingerprint(spec: RunSpec, code: CodeFingerprint) -> str`; `job_fingerprint(spec: RunSpec, code: CodeFingerprint, *, instrument: InstrumentKey) -> str`.
- O manifesto inicial de G0 cobre **todas** as fontes Python do projeto aprovadas, não só o motor; cada tarefa acrescenta suas novas fontes. Captura re-hash integral, versões das distribuições instaladas e dependências transitivas (superset permitido), Python e recursos declarados/tzdata. Hashes usam paths relativos, sem paths do ambiente ou conteúdo de segredos.

- [ ] **Step 1: Escrever `test_transitive_helper_change_invalidates_job_with_same_head`, `test_unmanifested_local_dependency_blocks_run` e `test_code_change_invalidates_checkpoint`.** Projeto temporário adapter→engine→helper: mudar apenas helper deve mudar identidade com mesmo HEAD; adicionar import local/recurso fora do manifesto deve dar `unfingerprinted_dependency`; fontes alteradas durante job dão `code_changed_during_run`. `test_new_strategy_needs_no_core_changes` registra factory FixtureAdapter e exige `strategy_id='fixture'` sem editar o registry default. Nenhum teste modifica motor real.
- [ ] **Step 2: Confirmar RED.** `py -3.14 -B -m pytest tests/research/test_fingerprints.py tests/research/test_extension_contract.py -q`; expected: módulos ausentes.
- [ ] **Step 3: Implementar registry e captura/verificação.** Não importar diretórios ou registry legado para discovery. Conferir imports locais transitivos, inclusive imports condicionais e `__init__.py`, contra o superset aprovado; dependências dinâmicas/recursos não resolvidos exigem declaração e hash, nunca inferência por lista curta. Inventariar módulos efetivamente carregados no processo de pesquisa como segunda barreira, sem executar estratégia no processo operacional. Revalidar antes/depois do replay e antes de reutilizar checkpoint. Mudanças irrelevantes podem invalidar ID nesta versão; não prometer fingerprint mínimo.
- [ ] **Step 4: Confirmar GREEN.** Repetir suítes; expected: helper transitivo, política/mode e versões relevantes invalidam; ordem das chaves, path absoluto e telemetria não invalidam.
- [ ] **Step 5: Commit.** `git add services/research/registry.py services/research/fingerprints.py tests/research/test_fingerprints.py tests/research/test_extension_contract.py`; `git commit -m "feat(research): fingerprint approved source superset and adapter registry"`.

**Deliverable:** base verificável e retomada sem confiança em HEAD ou lista manual curta.

### Task 9B: Runner sequencial reutilizável e inventário de qualidade

**Files:** Create: `services/research/runner.py`, `tests/research/test_runner.py`, `test_execution_isolation.py`.

**Interfaces:**
- Consumes: tarefas 5–9A, `CheckpointStore` opcional e `RunSpec.cost_mode/cohorts`.
- Produces: `run_research(spec: RunSpec, dataset: DatasetHandle, registry: AdapterRegistry, *, checkpoint: CheckpointStore | None = None) -> RunResult`; nesta unidade aceitar somente `workers=1`.
- Runner cria inventário `JobCoverage` antes dos replays, com um job por `InstrumentKey`; símbolos iguais de fontes distintas nunca compartilham job/cache/checkpoint. Converte cobertura/relógio do dataset, problemas de adaptador e falhas de custos em `QualityIndex` escopado, inclusive jobs sem trades; mantém issues globais separadas.

- [ ] **Step 1: Escrever `test_cost_scenarios_do_not_repeat_simulation`, `test_gross_only_reaches_cost_api_and_quality`, `test_same_symbol_in_two_sources_has_distinct_jobs` e `test_failed_zero_trade_job_is_not_lost_from_quality`.** Contar uma leitura por chave física/TF e um replay por chave física/variante para dois cenários; fontes distintas com o mesmo broker_symbol têm fingerprints/checkpoints e record IDs distintos; gross_only chama a API com esse modo e nunca produz net; erro no símbolo B permanece no inventário sem apagar A. Import hooks proíbem MT5/runtime; sentinelas proíbem instanciar stores, treinar, alertar ou enviar ordens. Hash de store operacional fixture antes/depois permanece idêntico.
- [ ] **Step 2: Confirmar RED.** `py -3.14 -B -m pytest tests/research/test_runner.py tests/research/test_execution_isolation.py -q`; expected: runner ausente.
- [ ] **Step 3: Implementar execução contínua sequencial.** Reutilizar séries entre variantes e bruto entre custos; nunca resetar por chunk/ano. Fingerprint completo em todos os checkpoints; falha de um símbolo gera `partial` e issue no inventário. Propagar qualidade somente a caminhos dependentes, sem restringi-la aos registros retornados. Paths somente de pesquisa; sem store operacional.
- [ ] **Step 4: Confirmar GREEN.** Repetir suítes; expected: terceiro adaptador executa com trade conhecido 1R, output estável excluindo telemetria, checkpoint incompatível recusado e erros por job preservados.
- [ ] **Step 5: Commit.** `git add services/research/runner.py tests/research/test_runner.py tests/research/test_execution_isolation.py`; `git commit -m "feat(research): run sequential offline jobs with scoped quality"`.

**Deliverable:** caminho offline completo por instrumento e inventário honesto inclusive de falhas sem sinais.

### Task 9C: Agendamento por instrumento e orçamento cooperativo

**Files:** Modify: `services/research/runner.py`. Create: `tests/research/test_scheduling.py`.

**Interfaces:**
- Consumes: runner sequencial da tarefa 9B e `RunSpec.workers/memory_budget_mb`.
- Produces: `estimate_job_bytes(dataset: DatasetHandle, requirements: DataRequirements) -> int`; amplia `run_research` para workers positivos, mantendo default 1 e retornando estimativa/picos medidos como campos distintos de diagnóstico.

- [ ] **Step 1: Escrever `test_one_and_two_workers_have_same_records`, `test_estimated_budget_rejects_before_loading_without_truncation` e `test_worker_failure_keeps_prior_checkpoints`.** Fixtures verificam igualdade determinística; orçamento estimado insuficiente dá `memory_budget_exceeded` e zero barras truncadas; morte simulada de worker/futuro falho mantém jobs concluídos e status parcial. Não provocar OOM real. Captura simulada de `MemoryError` gera erro estruturado quando o processo ainda pode responder.
- [ ] **Step 2: Confirmar RED.** `py -3.14 -B -m pytest tests/research/test_scheduling.py -q`; expected: workers>1 ainda recusados/estimador ausente.
- [ ] **Step 3: Implementar scheduler cooperativo.** Entrada multiprocessing importável e guarda `__main__` em Windows; paralelismo apenas entre instrumentos inteiros. Estimar antes de agendar e reavaliar após carregar, contando séries/variantes e overhead conservador. Não prometer contenção de RSS/OOM: o SO pode matar também o coordenador e impedir diagnóstico; preservar publicação atômica/checkpoints anteriores.
- [ ] **Step 4: Confirmar GREEN.** `py -3.14 -B -m pytest tests/research/test_scheduling.py tests/research/test_runner.py -q`; expected: mesma semântica com 1/2 workers e recusa de orçamento sem truncar histórico.
- [ ] **Step 5: Commit.** `git add services/research/runner.py tests/research/test_scheduling.py`; `git commit -m "feat(research): schedule whole-instrument jobs with estimated budgets"`.

**Deliverable:** concorrência offline e limite cooperativo, não garantia rígida de memória.

### Task 10: Métricas consistentes e análise de falhas por coorte

**Files:** Create: `services/research/metrics.py`. Test: `tests/research/test_metrics.py`.

**Interfaces:**
- Consumes: registros normalizados e custeados, cobertura e coortes de `RunResult`.
- Produces: `summarize(records: Sequence[CostedTrade], *, group_by: tuple[str,...]) -> MetricsReport`; grupos aceitos `strategy`, `variant_id`, `scenario`, `path`, `source`, `broker_symbol`, `canonical_symbol`, `asset_class`, `timeframe`, `direction`, `entry_year_utc`, `session`, `killzone`. `strategy`, `variant_id`, `scenario` e `path` são obrigatórios em `group_by`; omissão causa `unsafe_grouping`, não pooling silencioso.
- Cada grupo de `MetricsReport` expõe `concentration` com `removed_count`, `removed_net_r`, `remaining_closed_count`, `remaining_net_r`, `remaining_expectancy_net_r` e `share_of_total_net_r`. Emitir `null` com motivo para fração com total não positivo (`nonpositive_total`) ou média sem trades restantes (`no_remaining_trades`). O diagnóstico fica indisponível com `empty_sample` (sem fechadas elegíveis) ou `incomplete_net_returns` (líquido indisponível em pelo menos uma fechada elegível).

- [ ] **Step 1: Escrever testes aritméticos sem depender dos motores.** Fixture fechada em ordem de saída com R `[2,-1,0]`, uma posição aberta, uma oportunidade sem entrada e uma censurada; custos zero explicitamente conhecidos.
  ```python
  def test_open_and_nonentries_do_not_dilute_expectancy(metric_case):
      assert metric_case.closed == 3
      assert metric_case.open == 1
      assert metric_case.expectancy_r == pytest.approx(1 / 3)
      assert metric_case.profit_factor == pytest.approx(2)
      assert metric_case.max_drawdown_r == pytest.approx(1)

  def test_all_wins_and_empty_groups_are_strict_json(edge_metrics):
      assert edge_metrics.all_wins_profit_factor is None
      assert edge_metrics.empty_expectancy is None
      assert edge_metrics.serializes_with_allow_nan_false is True
  ```
  Testar breakeven no denominador de fechadas, retorno líquido ausente sem média parcial enganosa (contar cobertura de custo e bloquear métrica confirmatória da coorte incompleta), direção/ano/sessão desconhecida, saídas empatadas, trades concorrentes, duas fontes com alias igual e proibição de `path=all` como carteira ICT. Adicionar `test_variants_and_cost_scenarios_do_not_multiply_sample`: dois cenários do mesmo conjunto `[2,-1,0]` deixam 3 trades por cenário, não 6. Conservar vista exploratória agregada entre símbolos somente com nome `pooled_trade_diagnostic`, nunca equity monetária.
  `test_concentration_uses_top_five_net_gains`: com R líquido `[5,4,3,2,1,0.5,-10,0]`, verificar cinco removidos, soma `15`, fração `15/5.5`, três restantes, total restante `-9.5` e expectativa `-9.5/3`; a expectativa original permanece `5.5/8`. Em outro cenário da mesma amostra, se o primeiro ganho cair de `5` para `0.25`, verificar soma dos cinco maiores de `10.5` e total restante de `-9.75`, sem misturar cenários. `test_concentration_reports_unavailable_values`: `[2,-2]` e `[1,-2]` têm fração `null` com `nonpositive_total`; `[2,1]` tem total restante `0` e média `null` com `no_remaining_trades`; `[0,-1]` não remove nenhum trade. Sem fechadas elegíveis ou com um líquido ausente entre as fechadas elegíveis, verificar o motivo correspondente e a ausência de cálculo parcial.
- [ ] **Step 2: Confirmar RED.** Run: `py -3.14 -B -m pytest tests/research/test_metrics.py -q`; expected: função ausente.
- [ ] **Step 3: Implementar métricas do spec §12.** Ordenar curva de R por `exit_event.upper_utc` + `record_id`, rotulando aproximação quando a saída não é exata; saída desconhecida não ganha instante inventado. Grupos anuais somente se o intervalo inteiro da entrada pertencer ao mesmo ano; caso contrário `unknown`. Relatar contagens de oportunidades/estados nativos e amostrais separadas de trades. Calcular por símbolo primeiro; não tratar aliases/caminhos como novas amostras independentes. Usar `None` e motivo para denominadores indefinidos.
  Calcular `concentration` sobre a mesma amostra da expectativa líquida: ordenar ganhos positivos por `net_r` decrescente e `record_id` crescente, retirar no máximo cinco para o cálculo descritivo e preservar os registros e as métricas principais. Não alterar `evaluation.py`, a classificação ou os gates.
- [ ] **Step 4: Confirmar GREEN.** Repetir suíte; expected: contas manuais e grupos completos, sem inflação de amostra ou JSON inválido.
- [ ] **Step 5: Commit.** `git add services/research/metrics.py tests/research/test_metrics.py`; `git commit -m "feat(research): report normalized performance and failure cohorts"`.

**Deliverable:** comparação quantitativa coerente entre estratégias e instrumentos, sem herdar limitações de buckets nativos.

### Task 11A: Partição causal, fronteiras e purga

**Files:** Create: `services/research/evaluation.py`, `tests/research/test_partitions.py`.

**Interfaces:**
- Consumes: `EvaluationProtocol`, `CostedTrade`, `EventTime` e `event_in_range` da tarefa 1.
- Produces: `partition_records(records: Sequence[CostedTrade], protocol: EvaluationProtocol) -> RecordPartitions`. Não roda simulador nem altera estado nativo. Oportunidades não entradas têm contagens por decisão, mas não entram na amostra de R.

- [ ] **Step 1: Escrever `test_development_trade_crossing_holdout_is_purged`, `test_decision_and_entry_on_opposite_sides_are_never_holdout_trade` e `test_interval_touching_boundary_is_not_forced_into_split`.** Fronteira 01/07/2025 00:00 UTC e embargo de 1 dia: decisão/entrada 29/06, saída 02/07 → purged; decisão 30/06, entrada 01/07 → purged, nunca holdout; decisão anterior ao desenvolvimento com entrada dentro → carry_in; decisão avaliada com entrada só na cauda → outside/motivo `boundary_crossing`. Intervalo que toque a fronteira sem caber inteiro fica censored. Desenvolvimento com vida de limite superior desconhecido até o holdout é purgado conservadoramente. As partições devem ser disjuntas.
- [ ] **Step 2: Confirmar RED.** `py -3.14 -B -m pytest tests/research/test_partitions.py -q`; expected: partição ausente.
- [ ] **Step 3: Implementar partição.** Exigir decisão/entrada inteiramente no mesmo split; aplicar embargo a qualquer interseção dos eventos de desenvolvimento e purgar vida que alcance a fronteira (`exit_upper>=holdout.start`, incluindo abertas/saída desconhecida). Prioridade: fora/carry-in da janela global, purga de desenvolvimento que alcance holdout/embargo, censura de fronteira, membership inequívoco, demais outside. Registrar um motivo e uma partição por registro, mantendo nativo intacto.
- [ ] **Step 4: Confirmar GREEN.** Repetir suíte e exigir ausência de record IDs comuns entre partições; nenhum carry-in vira holdout pela saída e nenhum resultado de holdout volta à seleção de desenvolvimento.
- [ ] **Step 5: Commit.** `git add services/research/evaluation.py tests/research/test_partitions.py`; `git commit -m "feat(research): partition uncertain events and purge holdout crossings"`.

**Deliverable:** amostras temporais inequívocas sem resetar motores.

### Task 11B: Semana de entrada e bootstrap comum

**Files:** Modify: `services/research/evaluation.py`. Create: `tests/research/test_bootstrap.py`.

**Interfaces:**
- Consumes: partição holdout da tarefa 11A e protocolo congelado.
- Produces: `weekly_blocks(records: Sequence[CostedTrade], protocol: EvaluationProtocol) -> WeeklyBlocks`; `bootstrap_expectancy(blocks: WeeklyBlocks, protocol: EvaluationProtocol) -> BootstrapResult`.
- `WeeklyBlocks` conserva todo R/contagem de trade fechado na semana de entrada, por cenário/série; entrada ambígua fica em `ambiguous_record_ids`, nunca atribuída pelo limite inferior. Não misturar variantes/caminhos. Grade inclui todas as semanas que intersectam o holdout, inclusive extremas parciais e vazias.

- [ ] **Step 1: Escrever `test_bootstrap_uses_common_weeks_across_symbols`, `test_cross_week_trade_belongs_only_to_entry_week` e `test_interval_spanning_monday_has_no_forced_week`.** Decisão domingo 28/06/2026, entrada segunda 29/06 e saída segunda 06/07 pertencem só ao bloco 29/06 (se ambos eventos de decisão/entrada estiverem no holdout); entrada intervalo domingo 23:59–segunda 00:01 não tem bloco e produz motivo bloqueante, sem sumir da contagem descritiva. Dois símbolos e baseline/stress usam índices idênticos; semanas vazias permanecem. Fixar soma R / número de trades com exemplo onde médias semanais simples dariam outro resultado; mesma seed reproduz índices/ICs.
- [ ] **Step 2: Confirmar RED.** `py -3.14 -B -m pytest tests/research/test_bootstrap.py -q`; expected: funções ausentes.
- [ ] **Step 3: Implementar blocos e bootstrap.** Segunda 00:00 UTC, atribuição `entry_utc` imutável, amostragem dos mesmos índices semanais para todas as séries/cenários. Defaults: seed 20261201, 2000 sorteios, quantis 0.025/0.975 com `numpy.quantile(method='linear')`. Sorteio sem trades é inválido, não zero. Não dividir um trade entre semanas nem dar peso igual a médias com números distintos de trades.
- [ ] **Step 4: Confirmar GREEN.** Repetir suíte; expected: contagens, matrizes comuns e quantis conferidos, semanas vazias e amostras inválidas registradas. Não declarar 100 trades/20 semanas como prova de poder estatístico.
- [ ] **Step 5: Commit.** `git add services/research/evaluation.py tests/research/test_bootstrap.py`; `git commit -m "feat(research): bootstrap common entry-week blocks without sample inflation"`.

**Deliverable:** incerteza reproduzível com regra temporal explícita e limites honestos.

### Task 11C: Qualidade por job/coorte e classificação

**Files:** Modify: `services/research/evaluation.py`. Create: `tests/research/test_evaluation.py`, `test_quality_scopes.py`.

**Interfaces:**
- Consumes: `QualityIndex` do runner, `CohortSpec`, partições e bootstrap anteriores.
- Produces: `quality_for_cohort(quality: QualityIndex, cohort: CohortSpec, protocol: EvaluationProtocol) -> tuple[QualityIssue,...]`.
- Produces: `evaluate(records: Sequence[CostedTrade], protocol: EvaluationProtocol, *, quality: QualityIndex, cohorts: tuple[CohortSpec,...]) -> EvaluationResult`, por estratégia/variante/caminho/coorte com `unfavorable`, `favorable_conditional` ou `inconclusive`; baseline/stress comparados sem dobrar amostra.

- [ ] **Step 1: Escrever `test_failed_zero_trade_member_blocks_declared_cohort_only` e `test_missing_m5_does_not_block_independent_limit_cohort`.** Job B com erro e zero trades bloqueia coorte A+B, mas não A; issue M5 bloqueia m5, não limit se independência causal demonstrada. Issue global bloqueia todas. Flag de relógio sem alcance causal provado cobre job inteiro; contexto anterior afetado não some porque não intersecta a entrada. Testar 99/100 fechadas, 19/20 semanas não vazias, 1899/1900 sorteios válidos de 2000, IC contendo zero, baseline positivo/stress negativo, gross_only e líquido parcialmente ausente. `test_classifications_require_scoped_quality_and_matching_cost_samples` exige `unfavorable` só com IC superior baseline <0 e qualidade; `favorable_conditional` só com limites inferiores baseline e stress >0 e qualidade; demais `inconclusive`. Fonte/alias duplicados sem primária escolhida bloqueiam pooling confirmatório.
- [ ] **Step 2: Confirmar RED.** `py -3.14 -B -m pytest tests/research/test_evaluation.py tests/research/test_quality_scopes.py -q`; expected: avaliador/escopos ausentes.
- [ ] **Step 3: Implementar classificação por coorte predeclarada.** Usar inventário completo de jobs esperados e dependências, não só trades presentes. `QualityIssue.severity='blocking'` relevante impede ambas as conclusões automáticas; warning permanece explícito. Intervalos só restringem propagação com evidência causal; de outro modo, job inteiro. `ambiguous_entry_week` ou conjunto de trades líquidos incompleto impede classificar, embora relatório descritivo possa existir. Exigir mínimos por coorte/variante/caminho e 95% de sorteios válidos. Não remover membro ruim nem escolher feeds/coortes após ver resultados; nenhuma flag global única substitui o índice.
- [ ] **Step 4: Confirmar GREEN.** `py -3.14 -B -m pytest tests/research/test_partitions.py tests/research/test_bootstrap.py tests/research/test_evaluation.py tests/research/test_quality_scopes.py -q`; expected: cortes, blocos e três classificações repetíveis, com motivos/denominadores por coorte. Caminhos ICT alternativos permitem diagnóstico pareado, nunca carteira/trials independentes.
- [ ] **Step 5: Commit.** `git add services/research/evaluation.py tests/research/test_evaluation.py tests/research/test_quality_scopes.py`; `git commit -m "feat(research): classify declared cohorts using scoped quality"`.

**Deliverable e parada G3:** revisar custos, execução, métricas e avaliação antes de artefatos/CLI. Testes são evidência técnica dos contratos, não descoberta de edge ou autorização de live.

### Task 12: Artefatos reproduzíveis, campanhas e relatório

**Files:** Create: `services/research/artifacts.py`, `reporting.py`. Test: `tests/research/test_artifacts.py`, `test_reporting.py`.

**Interfaces:**
- Consumes: runner, `capture_code/run_fingerprint/verify_code` da tarefa 9A, métricas, avaliação com `QualityIndex`/`CohortSpec` e manifests; `CheckpointStore` da tarefa 1.
- Produces: `FileCheckpointStore(root: Path)` implementando o Protocol; `execute_run(spec: RunSpec, dataset: DatasetHandle, registry: AdapterRegistry, root: Path) -> ArtifactPaths`.
- Produces: `render_report(run: RunResult, metrics: MetricsReport, evaluation: EvaluationResult) -> str`; `regenerate_report(run_directory: Path) -> Path`.

- [ ] **Step 1: Escrever testes de identidade e publicação.** Mesmo dataset/config/seed/fontes cria mesmo run ID; mudança em arquivo relevante do working tree muda ID mesmo com HEAD igual. Custos e splits mudam o run ID; timestamps de telemetria e caminho absoluto não mudam. Arquivo de fonte de teste é temporário, não editar o motor real para este teste.
  ```python
  def test_dirty_engine_changes_run_identity(fingerprint_case):
      assert fingerprint_case.commit_before == fingerprint_case.commit_after
      assert fingerprint_case.run_id_before != fingerprint_case.run_id_after

  def test_report_is_regenerated_without_replay_or_mt5(report_case):
      assert report_case.regenerated_text == report_case.original_text
      assert report_case.replay_calls == 0
      assert report_case.mt5_calls == 0
  ```
  Cobrir crash antes do rename, retomada de job concluído, arquivo adulterado, dois processos publicando mesmo ID, staging irmão no mesmo filesystem, ausência de credenciais/barras completas, campanha imutável, registro de tentativa antes de falha e comparação desvantajosa mantida. Nova configuração de campanha existente é recusada com `campaign_protocol_changed`; reutilização de período em outra campanha lista referências anteriores declaradas. `test_report_preserves_quality_for_failed_empty_jobs` exige inventário completo e motivos por coorte; `test_run_identity_covers_clock_cost_mode_and_source_manifest` exige mudança de ID para cada decisão, mantendo HEAD igual.
  `test_report_preserves_concentration_diagnostic`: usar os valores da fixture da tarefa 10 e verificar os mesmos números em `metrics.json` e no relatório, com a expectativa original visível; em coorte sem líquido completo, verificar `incomplete_net_returns` sem exibir concentração zero.
- [ ] **Step 2: Confirmar RED.** Run: `py -3.14 -B -m pytest tests/research/test_artifacts.py tests/research/test_reporting.py -q`; expected: persistência/relatório ausentes.
- [ ] **Step 3: Implementar publicação e relatório.** `execute_run` registra tentativa antes da simulação, usa captura/fingerprint da tarefa 9A, invoca runner com checkpoint, métricas e `evaluate(..., quality=run.quality, cohorts=spec.cohorts)`. Publica `run.json`, `trades.jsonl`, `metrics.json`, diagnósticos e `report.md`, referenciando dataset sem embed de barras. Campanhas/checkpoints usam lock e escrita atômica; staging é irmão do destino, no mesmo filesystem, e rename não sobrescreve. Em corrida, verificar integridade/igualdade semântica do destino antes de reutilizar. `partial` publica somente status/diagnóstico/relatório explicitamente parcial. Mostrar qualidade inclusive de jobs vazios, coortes bloqueadas, três alegações ICT, cost_mode/entry_locked, cobertura, aquecimento/cauda, estados, ICs/tentativas e limites de fill/custos/sobrevivência. Não apresentar curva R como carteira financiada.
  Publicar o diagnóstico da tarefa 10 em `metrics.json` e em `report.md` junto à expectativa original e às contagens do mesmo grupo, ou ao motivo de indisponibilidade. Não recalcular no renderer nem converter concentração em classificação.
- [ ] **Step 4: Confirmar GREEN.** Repetir suítes e inspecionar o relatório fixture: conclusão aponta os motivos bloqueantes, não esconde perdas nem destaca apenas a melhor variante. Hashes de artefatos são verificados na regeneração.
- [ ] **Step 5: Commit.** `git add services/research/artifacts.py services/research/reporting.py tests/research/test_artifacts.py tests/research/test_reporting.py`; `git commit -m "feat(research): publish auditable runs campaigns and reports"`.

**Deliverable:** resultado auditável que pode ser relido/regenerado sem dados live nem nova simulação.

### Task 13: CLI offline-first e exemplos de pesquisa

**Files:** Create: `services/research/cli.py`, `__main__.py`, `tests/research/test_cli.py`, `docs/research/README.md`, `docs/research/examples/acquire.toml`, `dataset.toml`, `run-dst.toml`, `run-ict.toml`.

**Interfaces:**
- Consumes: `acquire`, `audit_coverage`, `freeze_dataset`, `execute_run`, `regenerate_report`.
- Produces: `load_config(path: Path, *, kind: str) -> Config`; `main(argv: Sequence[str] | None = None) -> int`.
- CLI: `acquire --config PATH [--allow-mt5] [--dry-run] [--refresh]`; `audit --archive PATH --config DATASET_TOML`; `freeze --archive PATH --config DATASET_TOML [--allow-partial]`; `run --dataset PATH --config RUN_TOML`; `report --run PATH`.

- [ ] **Step 1: Escrever testes de subprocesso com import de MT5 bloqueado.** Fluxo local com provider fake alimenta arquivo/dataset; o CLI offline executa `run`/`report`. Para `acquire`, testar validação e dry-run sem conexão real.
  ```python
  def test_acquire_requires_explicit_connection_permission(cli_case):
      assert cli_case.acquire_without_permission.returncode == 2
      assert cli_case.acquire_dry_run.returncode == 0
      assert cli_case.provider_connect_calls == 0

  def test_offline_cli_works_without_mt5(cli_offline_case):
      assert cli_offline_case.run.returncode == 0
      assert cli_offline_case.report.returncode == 0
  ```
  Cobrir chave TOML desconhecida, schema novo, data sem timezone, path protegido, falta de config, run parcial retornando 3, falha inesperada retornando 4 e quality/config bloqueante retornando 2. `test_cli_propagates_gross_only_and_ict_clock_mode` exige que ambos cheguem às APIs sem defaults escondidos; `test_allow_mt5_does_not_replace_policy_and_provisioning_approvals` exige zero initialize quando faltarem referências/aceites. `--allow-partial` não remove motivos de inconclusão. `--refresh` só se aplica à aquisição; exemplos são parseados pelos mesmos schemas. Conclusão estatística `inconclusive` com execução tecnicamente completa não é, por si só, erro de processo; falha de qualidade configurada como bloqueante usa 2.
- [ ] **Step 2: Confirmar RED.** Run: `py -3.14 -B -m pytest tests/research/test_cli.py -q`; expected: entrypoint ausente.
- [ ] **Step 3: Implementar CLI e escrever manual.** Imports de provedor real só no ramo autorizado de `acquire`; dry-run só mostra séries, intervalos, chunks, destinos e aceites pendentes, sem SDK. Documentar exceção formal, provisionamento e risco da conferência após initialize, UTC/calendários, mapas explícitos de classe/feed, custos entry_locked/autoridade do instrumento/gross_only, qualidade por coorte, semana de entrada e domínio ICT restrito. Exemplos fixam `cost_mode`, `clock_mode` quando ICT, coortes e CodeBaseline ilustrativos; aquisição começa com `exclusive_research_ack=false` e referências de aprovação vazias, que impedem conexão até revisão humana. Parsear não aprova os exemplos. Mostrar sequência adquirir→auditar→congelar→rodar→comparar e comandos `py -3.14 -B -m services.research ...`; nenhuma data/custo é promessa real.
- [ ] **Step 4: Confirmar GREEN.** Repetir suíte; executar `py -3.14 -B -m services.research --help`; expected: cinco subcomandos documentados sem iniciar MT5 nem criar arquivos runtime.
- [ ] **Step 5: Commit.** `git add services/research/cli.py services/research/__main__.py tests/research/test_cli.py docs/research`; `git commit -m "feat(research): expose safe history and offline research CLI"`.

**Deliverable:** interface utilizável para executar pesquisa, sem UI nova ou dependência de live.

### Task 14: Aceite integrado, escala e autorização de campanha real

**Files:** Create: `tests/research/test_end_to_end.py`, `scripts/benchmark_research.py`. Modify: `docs/research/README.md` — registrar procedimento de benchmark e checklist de primeira campanha.

**Interfaces:**
- Consumes: fluxo completo e CLI anteriores.
- Produces: `scripts/benchmark_research.py --strategy {dst,ict} --bars N --workers N --memory-budget-mb N --output PATH` com JSON de tempos, contagens, hashes e footprint estimado; nunca MT5.

- [ ] **Step 1: Escrever teste E2E não vazio e regressões de isolamento.** Provider fake oferece pelo menos duas identidades de instrumento, múltiplos TFs e uma revisão; aquisição→freeze→ICT/DST→custos→métricas→relatório. Reutilizar fixtures das tarefas 6/7B/7C sem importar workers, com perfil UTC/zero evidenciado para o caso ICT histórico suportado e outro caso nativo diagnóstico. Cortar histórico e cauda para obter `inconclusive`/parcial, não falso resultado negativo. Exigir agregação de audit, `entry_locked`, cost_mode, manifesto transitivo e qualidade por coorte presentes no relatório; execução fixture não valida feed real.
  Se G2 tiver liberado somente DST, executar o E2E desse escopo e manter os casos ICT explicitamente bloqueados/não entregues no aceite. Não chamar a versão reduzida de entrega integral nem contar testes ICT omitidos como aprovados.
  ```python
  def test_end_to_end_reuses_dataset_and_leaves_operations_untouched(e2e_case):
      assert e2e_case.dst_dataset_id == e2e_case.ict_dataset_id
      assert e2e_case.dst_closed_count > 0
      assert e2e_case.ict_opportunity_count > 0
      assert e2e_case.operational_hash_before == e2e_case.operational_hash_after
      assert e2e_case.real_provider_calls == 0
  ```
  Testar também geração de benchmark sem fixtures de zero sinais, retomada determinística e terceira estratégia pelo registro. Saídas de testes ficam sob `tmp_path`, nunca sob dados operacionais reais.
- [ ] **Step 2: Confirmar RED.** Run: `py -3.14 -B -m pytest tests/research/test_end_to_end.py -q`; expected: nova suíte/benchmark ainda sem integração completa, sem erros causados por ambiente live.
- [ ] **Step 3: Completar somente a integração e o benchmark.** Instrumentar fases aquisição/leitura/replay/custos/relatório com `perf_counter`, contagens e bytes dos artefatos. Para dados sintéticos de performance, declarar `source=fixture`, nunca misturá-los a campanha real. Medir tamanhos crescentes com o mesmo seed e registrar footprint estimado; qualquer consumo real medido por API do SO deve ser identificado separadamente da estimativa. Não otimizar alterando regras, truncando séries ou dividindo cronologia sem paridade demonstrada.
- [ ] **Step 4: Confirmar GREEN e executar verificação final em ambiente isolado.**
  ```powershell
  py -3.14 -B -m pytest tests/research -q
  py -3.14 -B -m pytest tests/test_dema_supertrend.py tests/test_exit_experiments.py tests/test_ict_replay.py tests/test_execution_boundary.py -q
  py -3.14 -B -m pytest tests/test_backfill_context.py tests/test_ict_audit_replay_regressions.py tests/test_persisted_backtests.py -q
  py -3.14 -B scripts/benchmark_research.py --strategy dst --bars 10000 --workers 1 --memory-budget-mb 512 --output data/research/benchmarks/dst-10000.json
  py -3.14 -B scripts/benchmark_research.py --strategy ict --bars 2000 --workers 1 --memory-budget-mb 512 --output data/research/benchmarks/ict-2000.json
  git diff --check
  git status --short
  ```
  Expected para o escopo integral autorizado: suítes novas e regressões verdes, benchmarks com sinais/contagens verificáveis e sem provedor real, somente paths aprovados na alteração. Em lote DST-only, a seleção de testes/benchmarks segue o escopo acordado em G2 e registra ICT como não entregue, não como aprovado. Se testes existentes já falhavam na base acordada, reproduzir baseline no ambiente isolado e separar esse resultado; não apresentar a suíte como verde. Repetir benchmarks em 2×/4× barras dentro do orçamento após a primeira medição; registrar crescimento e limite antes de recomendar anos de ICT. Não existe meta temporal prometida neste plano.
- [ ] **Step 5: Commit e parada G4.** `git add tests/research/test_end_to_end.py scripts/benchmark_research.py docs/research/README.md`; `git commit -m "test(research): verify historical workflow isolation and scaling"`. Antes de qualquer download real, G5 exige exceção arquitetural formal à política do worker, provisionamento conferido antes de initialize e aprovação de universo, intervalo, terminal/data directory, fonte, perfis históricos, custos, splits e orçamento. Sem isso, encerrar offline; não preencher lacuna usando cache recente.

**Deliverable:** capacidade demonstrada de ponta a ponta, desempenho medido e fronteira explícita entre implementar a ferramenta e executar uma campanha real.

## 4. Critérios de liberação

| Critério | Evidência exigida |
| --- | --- |
| Sem impacto live | Imports sentinela, store fixture inalterado, diff restrito e regressões existentes |
| Histórico real, não cache recente | Aquisição por datas e cobertura recebida; nenhum fallback silencioso |
| Reprodução | Dataset/read-only+hash, fonte/config/código congelados, retomada e comparação de registros |
| Fidelidade DST/ICT | Paridade não vazia, prefixos/MTF e três alegações ICT separadas; histórico verificado só no domínio proposto/aprovado |
| Pesquisa útil | Métricas por ativo/período, custo/stress, censura, holdout e três classificações |
| Extensibilidade | Terceiro adaptador fixture sem modificar runner, aquisição, métricas ou relatório |
| Eficiência | Séries reutilizadas, custos sem replay extra, checkpoints e benchmark; memória estimada/cooperativa, sem garantia de OOM |
| Aprovações | G0–G4 por lote; G5 separado com exceção formal/provisionamento antes de qualquer conexão real |

## 5. Auto-revisão deste plano

- [x] Cobertura do spec: §§1–4 → restrições/mapa/G0–G5; §§5–7 → tarefas 1–5; §§8–9 → 6/7A–7C/9B/11A; §10 → 8A/8B; §11 → 9A–9C/12/14; §12 → 10/11A–11C/12; §§13–14 → 12–14 e gates. Sem requisito de live/UI/hyperopt introduzido.
- [x] Passos: cada tarefa tem teste RED, implementação delimitada, GREEN e commit restrito; setup/documentação acompanham o componente que entregam, sem tarefas de scaffolding isoladas.
- [x] Tipos: modelos na seção 2; snapshot/SeriesAudit fecha integração archive→freeze; cost_mode e entry_locked propagados; QualityIndex/CohortSpec substituem flags globais; fingerprint conservador fecha runner→checkpoint→artefatos. Contratos são propostos, não executados.
- [x] Review Focus: os cinco riscos estão associados a testes nomeados nas tarefas responsáveis; há ainda casos de custo desconhecido, preços negativos, JSON estrito, falha parcial e universo com aliases.
- [x] Proporção: o spec contém a justificativa e políticas; este plano decide arquivos, interfaces, testes e verificação, sem transcrever os motores existentes ou implementar algoritmos completos.
- [x] Limites honestos: histórico/desempenho reais não medidos; nenhuma aceitação futura foi demonstrada. Domínio ICT geral não resolvido; proposta UTC/zero precisa aprovação. Base de código, exceção MT5 e provisionamento continuam pendentes; nenhum aceite presumido.

## 6. Handoff

Revisar esta revisão e o spec acompanhante antes de G0. Há 14 frentes/21 unidades TDD com interfaces encadeadas, e erros de identidade/tempo podem contaminar todos os relatórios. Primeiro decidir domínio ICT e base de código; depois autorizar somente o lote pretendido. A aprovação conceitual anterior não libera o plano integralmente.

**Recomendação para uma execução futura autorizada:** subagentes, com revisão independente por unidade e parada humana em G1–G4. Custa mais contexto, mas reduz o risco de uma mesma interpretação incorreta atravessar dados, simulação e conclusão. Esta recomendação não autoriza despacho agora.

**Alternativa:** execução nativa nesta sessão, com os mesmos ciclos TDD e gates, seguida de revisão independente final; menor custo de contexto, porém sem revisão independente durante as etapas. Nenhuma opção está escolhida ainda. A implementação deve aguardar a revisão e a escolha do usuário.
