# Pesquisa histórica multiativo — desenho proposto

**Data:** 1 de dezembro de 2026.

**Estado após o parecer:** arquitetura aprovada com ressalvas pelo usuário; esta revisão documental propõe como tratá-las. O plano continua **não liberado para execução integral**. Não há sistema implementado ou validado, nem autorização de implementação, aquisição de dados ou mudança operacional.

**Plano acompanhante:** `docs/superpowers/plans/2026-12-01-historical-research.md`.

## 1. Objetivo e interpretação

Construir uma infraestrutura reutilizável para adquirir histórico longo pelo MT5, executar estratégias offline e produzir evidência quantitativa auditável entre instrumentos e períodos. ICT e DEMA Supertrend (DST) são os primeiros adaptadores, não exceções embutidas no núcleo.

O histórico deve permitir descartar hipóteses fracas, localizar condições de falha e identificar potencial condicionado a custos, qualidade dos dados e incerteza. Validação prospectiva continua sendo outra etapa: um resultado histórico favorável não promove estratégia nem prova execução futura. Não se adia a pesquisa histórica à espera do live.

O intervalo de pesquisa e o universo serão explícitos. Não se fixa agora uma duração arbitrária de três ou cinco anos, nem se promete que todo símbolo terá a mesma profundidade.

## 2. Restrições globais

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

## 3. Evidência do projeto e escolha arquitetural

| Situação observada no código | Consequência para o desenho |
| --- | --- |
| `SQLiteStore.upsert_bars()` conserva uma janela; o runtime obtém barras recentes | Criar arquivo histórico próprio, sem política operacional de retenção |
| `services/ict/backfill.py:replay_symbol()` recebe listas e não faz I/O durante o replay; o módulo importa `config`, calibração e `SQLiteStore`; o CLI lê até 100.000 barras e pode treinar modelos | Reutilizar somente a função, com configuração explícita e teste de importação isolada; o módulo inteiro não é um contrato offline puro. Nunca executar `main()` ou `_job()` |
| `services/dema_supertrend_indicators.py:run_backtest()` é puro e tem regras próprias de entrada/saída | Adaptar sua saída; não reimplementar a estratégia no motor genérico |
| `services/backtest/engine.py` obtém dados e tem regras diferentes; o registry importa MT5 | Não usar essa camada como núcleo offline ou prova de equivalência |
| ICT tem caminhos alternativos `limit` e `m5` por ideia | Comparar caminhos separadamente e, quando possível, de forma pareada |
| DST pode retornar posições sem saída | Não converter posição aberta em operação de retorno zero |
| O código atual usa horários ingênuos de servidor em partes do ICT | Criar uma fronteira de relógio explícita, testes e restrições de fidelidade |
| `README.md` e `docs/OFFICIAL_SOURCE_OF_TRUTH.md` reservam MT5 ao worker operacional | Terminal exclusivo, por si só, não autoriza um segundo processo; a exceção continua pendente |

**Alternativas:** ampliar o cache operacional seria menor em linhas, mas mistura retenção e pesquisa; substituir todos os simuladores por um motor universal criaria risco de divergência antes de existir evidência. Recomenda-se uma camada aditiva com contratos pequenos, arquivo próprio e adaptadores dos motores puros existentes. Uma refatoração dos motores só deverá surgir de um defeito demonstrado, com aprovação separada e paridade dos defaults.

## 4. Fluxo e estrutura

```text
terminal MT5 exclusivo de pesquisa
    -> provedor serial de leitura -> aquisição retomável -> archive.sqlite
    -> auditoria de cobertura -> snapshot imutável do dataset
    -> runner offline -> adaptador da estratégia -> registros normalizados
    -> custos por cenário -> métricas/holdout/incerteza -> artefatos e relatório
```

A entrega será incremental, com parada para aprovação após arquivo/dataset, adaptadores, avaliação e aceite integrado (§14). Não é uma liberação vertical única. Não se cria agora outro produto de aquisição, um dashboard, um otimizador ou um simulador universal. Cada gate usa fixtures offline e não concede permissão ao gate seguinte ou a uma conexão real.

```text
services/research/
  contracts.py, identity.py, clock.py, validation.py
  archive.py, acquisition.py, datasets.py
  providers/base.py, providers/mt5.py
  adapters/base.py, adapters/dst.py, adapters/ict.py, registry.py
  costs.py, fingerprints.py, runner.py, metrics.py, evaluation.py
  artifacts.py, reporting.py, cli.py, __main__.py
tests/research/                       # testes e fixtures pequenas, sem rede
docs/research/README.md               # manual futuro
docs/research/examples/*.toml         # exemplos futuros, versionáveis
data/research/                       # runtime ignorado pelo Git existente
  archive.sqlite
  datasets/<dataset_id>/{bars.sqlite,manifest.json}
  runs/<run_id>/                     # manifesto, resultados, métricas, relatório
```

Não modificar arquivos operacionais para tornar esses módulos acessíveis. `__init__.py` não deve importar provedores ou estratégias avidamente.

## 5. Contratos de dados e identidade

Usar dataclasses congeladas, enums e Protocols. `UTCSecond` é inteiro Unix em segundos; validar datas timezone-aware em entradas externas e converter uma única vez. Na primeira versão, os timeframes aceitos são `M5`, `M15`, `H1`, `H4`; outros falham explicitamente, sem tratá-los como duração fixa por aproximação.

- `SourceIdentity(source_uid, broker_server, feed_label)`: `source_uid=sha256(canonical_json(["source-v1", broker_server, feed_label]))`, com strings NFC, sem espaços externos e sensíveis a maiúsculas. `feed_label` identifica explicitamente a variante de feed/conta comercial relevante, sem login. O arquivo recusa reusar UID com outro servidor/feed; mudança desses atributos cria nova fonte, nunca merge automático. A vinculação declarada precisa de evidência humana e conferência do servidor, pois a API não certifica o rótulo comercial do feed. Não inclui senha ou login em claro.
- `SeriesKey(source_uid, broker_symbol, timeframe)`: chave física. `canonical_symbol` e `asset_class` são atributos congelados para agrupamento; não concatenam feeds, aliases, vencimentos ou contratos.
- `InstrumentKey(source_uid, broker_symbol)`: unidade física do job; as séries do job acrescentam o timeframe. Inventário, cache e fingerprint nunca usam apenas o símbolo bruto ou canônico, pois o mesmo nome pode existir em feeds diferentes.
- `Bar(open_time_utc, open, high, low, close, tick_volume, spread_points, real_volume, source_time_raw)`: tempos de abertura; valores finitos e envelope OHLC válido. `spread_points` ausente não é zero. Preservar preços negativos válidos: a regra de positividade é do risco/distância, não do preço.
- `InstrumentSpec(point_size, tick_size, digits, price_basis, metadata_asof, historical_assumption, effective_range)`: `price_basis` é `bid`, `last` ou `unknown`. O instrumento congelado é autoridade de unidade; o perfil de custos apenas confirma essa unidade (§10). Metadados atuais não se tornam históricos por conveniência; uma vigência retrospectiva assumida é explícita.
- `ClockProfile(profile_id, source_epoch_basis, broker_offset_schedule, tzdata_fingerprint, evidence)`: a base inicial suportada é UTC documentado. Outras bases ou uma programação de offset sem evidência ficam não verificadas, sem correção automática de horas.
- `CalendarProfile(profile_id, weekly_open_intervals, timezone, dated_closures, evidence)`: calendário fornecido/versionado; `unknown` é válido para diagnóstico, mas não comprova completude. Não embutir feriados universais ou considerar todo fim de semana fechado.
- `CoverageReport`: solicitado, observado, watermark de fechamento, barras, duplicatas, revisões, erros, lacunas declaradas fechadas/inesperadas/desconhecidas e primeiro/último instante útil por série.
- `DatasetSpec`: séries, intervalo de contexto, intervalo avaliado `[start,end)`, cauda de desfechos, perfis de relógio/calendário, política de cobertura e metadados.
- `DatasetManifest`: schema version, `dataset_id`, hashes de linhas e perfis, watermark do arquivo, cobertura e políticas efetivamente resolvidas. `DatasetHandle` contém caminho e manifesto, não SDK ou store operacional.
- `SourceDescriptor`: identidade, versões dos perfis e metadados e mapas de alias/classe, com hash próprio; acompanha cada chunk. `SeriesAudit` agrega descritores, checkpoints, tentativas/erros e segmentos efetivos de uma série/intervalo no mesmo snapshot das barras (§7).

Congelar o mapa de aliases utilizado, respeitando instrumentos distintos de `services/instrument_identity.py`. Congelar também `AssetClassMap(version, entries)` por `(source_uid, broker_symbol)`, com valores `forex/crypto/metals/indices/stocks/commodities/other/unknown`. Ausente vira `unknown`, nunca heurística: `NATGAS` não pode virar forex por ter seis letras. Alterações futuras não reinterpretam um dataset antigo. Classes desconhecidas continuam visíveis; não invalidam por si só métricas por instrumento.

## 6. Aquisição MT5 segura e retomável

O provedor só recebe um SDK injetado ou o importa ao conectar. Usar uma thread proprietária — a thread que abre a conexão — e chamadas seriais nesse processo. Não instanciar `MT5Service`, runtime, API, worker ou filas existentes.

Uma configuração explícita inclui executável, data directory esperado, identidade do feed, caminhos/data directories operacionais proibidos e reconhecimento de uso exclusivo. Exigir também referência à exceção arquitetural aprovada e ao provisionamento humano conferido antes da primeira inicialização. Ausência de qualquer aceite recusa a conexão antes de `initialize()`. Esses registros documentam responsabilidade; um booleano ou arquivo local não prova isolamento físico nem altera a política vigente.

Normalizar caminhos Windows e resolver junctions/symlinks antes da inicialização; conferir terminal/data directory/servidor retornados depois, antes de selecionar símbolos. **A conferência posterior não impede uma conexão inicial indevida**: `initialize()` já estabelece conexão e pode iniciar o terminal. Provisionamento incorreto permanece risco residual e bloqueador humano; não existe lock compartilhado com o live. A aprovação futura deve alterar formalmente as fontes de política ou delimitar a regra por instalação/data directory. Esta revisão não altera essas fontes. Não alternar conta, mudar configurações do terminal ou enviar ordens.

O arquivo de pesquisa mantém lock de escritor entre processos e transações por chunk. Consultas são intervalos UTC semiabertos; traduzir para a API inclusiva por `date_to=end-1 segundo` e filtrar a resposta. Defaults propostos: chunks de 7 dias para M5 e 30 dias para os demais; até 3 tentativas por chunk, espera injetável de 1 e 2 segundos, e parada por ausência de progresso. Duas respostas vazias/idênticas sem avanço encerram como parcial, não como sucesso ou loop infinito. Erro/`None` difere de resposta vazia.

Retomar apenas chunks já auditados para a mesma identidade, intervalo e política. `--refresh` cria novas observações; nunca atualiza dados de um snapshot publicado. Uma resposta parcial pode ser persistida com estado parcial; não ganha selo de cobertura completa por ter algumas barras. Uma interrupção entre barras e checkpoint é atômica; a retomada não salta o trecho.

Não garantir profundidade a partir da data solicitada. Datas mais antigas disponíveis, limite do terminal, calendário e falhas são evidência registrada. Um comando de auditoria mostra onde reduzir universo/período ou corrigir o terminal, sem fazer isso silenciosamente.

## 7. Arquivo histórico e datasets imutáveis

`archive.sqlite` tem observações append-only por `SeriesKey + open_time_utc`, payload e sequência de ingestão; uma barra recebida com conteúdo diferente cria revisão. Se A muda para B e depois volta a A, o estado mais recente é A — deduplicação por hash não pode perder essa volta. Checkpoints e cobertura ficam no mesmo banco, sem retenção automática.

Um snapshot lê um watermark de ingestão consistente, seleciona a última observação de cada barra até esse watermark e materializa `bars.sqlite` fora do caminho final. A mesma transação/snapshot consulta `series_audit(key, interval)`: checkpoints por chunk/estado, erros/tentativas e descritores vigentes, inclusive chunks sem barras. `freeze_dataset()` recompõe cobertura a partir das barras e segmentos auditados; não depende do objeto `AcquisitionResult` em memória ou só de `checkpoint(chunk_id)`. Erros antigos resolvidos permanecem na auditoria, mas não contaminam a qualidade efetiva de um segmento corrigido. Descritores conflitantes sem vigência resolvida bloqueiam o freeze.

Publicar diretório por rename após validação e hashes, com staging irmão do destino, no **mesmo filesystem**, e sem sobrescrita. Em corrida, validar integridade e conteúdo semântico do destino vencedor antes de reutilizar; telemetria distinta não basta para declarar conflito. Nunca seguir links para caminhos protegidos. A mesma política vale para artefatos de runs.

`dataset_id = sha256(schema + conteúdo ordenado + identidade + metadados + cobertura + políticas congeladas)`. A cobertura usada no hash contém segmentos/qualidade das séries selecionadas, não telemetria de tentativas; excluir caminhos absolutos, horário de criação e watermark global de ingestão. Esses campos continuam no manifesto de auditoria. Uma revisão fora das séries/intervalos selecionados não muda o ID. A identidade muda com dados ou políticas relevantes, não com a máquina. O runner abre SQLite em modo read-only, verifica hash e não impõe limite de 100.000 barras.

Duplicar linhas uma vez para o snapshot é uma troca consciente por simplicidade e imutabilidade. Execuções e cenários reutilizam esse snapshot: não persistir barras completas em cada backtest. Parquet/particionamento será uma otimização posterior, condicionada a benchmark.

## 8. Estratégias e fidelidade

`ResearchAdapter` declara `strategy_id`, `version`, `implementation_files()`, `requirements(config)` e `run(data, config) -> AdapterResult`. A lista de arquivos fornece raízes, não substitui a coleta transitiva de código (§11). O núcleo só conhece esses contratos. Configurações são resolvidas, validadas e serializadas explicitamente; nenhuma execução depende de valores ambientais mutáveis não registrados. O contrato `Strategy.on_bar()` legado poderá receber um adaptador no futuro, mas não é imposto a ICT/DST.

### DST

Chamar `run_backtest()` existente, com parâmetros explícitos. DEMA(200) requer 399 barras para o primeiro valor; exigir contexto anterior e distinguir primeiro valor de convergência econômica. Preservar a inicialização da série, a posição natural anterior à janela, stops e reversão/reentrada na mesma barra. Não reiniciar indicadores ou zerar posição na fronteira; operações de carry-in ficam fora da amostra pontuada e são contadas separadamente. A comparação é com a mesma série e os mesmos parâmetros.

### ICT

Chamar `replay_symbol()` com listas completas, configuração explícita, `canonical`, função de offset congelada e `include_context=True`. Não chamar CLI, treinamento, persistência de ideias ou hyperopt. `window=400` é contexto móvel, não limite de histórico. Importar esse módulo também importa `config`/`SQLiteStore`; testar em processo isolado, sem `.env` operacional, sem instanciar stores ou tocar treinamento. Se a base acordada não permitir importação segura, parar no gate dos adaptadores e propor extração separada da função; não simular isolamento com mocks em produção.

**Três alegações distintas:** `native_parity` compara a função pura com a mesma entrada/configuração; `operational_parity` exigiria evidência do cache e do fluxo operacional e fica `not_claimed` nesta fase; `historical_fidelity` compara sessões, referências e instantes ao relógio histórico documentado. Passar na primeira não demonstra nenhuma das demais.

O código observado entrega `datetime.fromtimestamp(epoch, UTC)` sem timezone no cache, usa subtração de offset para killzones e soma de offset para referências de calendário. Portanto, retirar/adicionar offset em todos os timestamps não resolve por si só as duas semânticas. Substitui-se a ponte genérica por `ICTClockPolicy` com dois modos propostos, ainda sujeitos à aprovação:

| Modo | Domínio inicial e alegação permitida |
| --- | --- |
| `native_input_parity` | Epochs UTC documentados são entregues ao motor como UTC-naive, sem deslocamento; offset histórico explícito é consultado pelo instante UTC de avaliação. Suporta transições 24/7 sem projetar horas locais repetidas. Pode demonstrar paridade nativa, mas a fidelidade histórica fica `unverified`; resultados são diagnósticos, não conclusões históricas automáticas |
| `historical_verified` | Proposta inicial restrita a feed/calendário de corretora UTC, com offset zero documentado em **todo** contexto, avaliação e cauda, e testes independentes de sessões/referências/fechamento. Ainda exige qualidade de dados/custos. Qualquer offset não zero, variável ou sem evidência retorna `unsupported_clock` nesse modo, não uma série artificialmente corrigida |

O oráculo usa instantes UTC individuais, conversão para New York para killzones e calendário declarado da corretora para dias/semanas; não chama os helpers temporais do motor para produzir o esperado. Testar também offsets fixos não zero e transições de março/outubro: divergências recebem `historical_clock_approximation` com série/caminho/intervalo e evidência. Quando não for demonstrável o alcance causal, a restrição cobre o job inteiro. Não recortar automaticamente transições, reiniciar estado ou remover trades para tornar a conclusão favorável. Isso delimita a utilidade inicial: **não se promete ICT histórico geral em feeds EET/EEST**. Ampliar esse domínio exige nova decisão/desenho, possivelmente correção do motor, separada deste plano; o gate dos adaptadores pode liberar DST e manter ICT bloqueado.

A cauda deve considerar `timedelta(minutes=sum(ideas.WINDOWS[tf]) * ideas.HORIZON_SLACK) + ideas.HORIZON_EXTRA`, além da disponibilidade de minutos negociados. O horizonte de segurança encerra tracking, não fabrica trade fechado; resolução e censura seguem os dados realmente observados.

O adaptador preserva o resultado bruto relevante das ideias para diagnóstico. `limit` e `m5` têm o mesmo `idea_id`, mas `path` diferente. Não somá-los em carteira ou estatística de trades independentes. Falta de M5 é `no_data`, não trade perdido. Paridade desconsidera somente tempo de execução e os novos campos opcionais de contexto; contexto ausente é contado, nunca preenchido com contexto atual.

### Registro normalizado

`TradeRecord` contém: `record_id`, `opportunity_id`, `strategy_id`, `variant_id`, `path`, `SeriesKey`, direção, `decision_time_utc`, `entry_time_utc`, `exit_time_utc`, precisão/intervalo dos eventos, entrada, stop inicial, saída, `status`, motivo, `gross_r`, tags causais e referência ao diagnóstico nativo. O input do adaptador recebe `variant_id`; IDs de registros incluem variante/caminho, sem alterar o identificador nativo da oportunidade. Tempos e preços indisponíveis permanecem `None`; valores de saída derivados de R são identificados como derivados. Entradas/saídas de fechamento DST usam fechamento UTC; stops intrabar preservam o intervalo da barra e não ganham um instante de execução exato inventado.

Cada evento tem `EventTime(lower_utc, upper_utc)` de limites inclusivos; um instante exato tem limites iguais. O campo escalar só existe quando exato. Pertence a `[a,b)` apenas se `lower>=a` e `upper<b`; falta de limites ou cruzamento permanece incerto. Ano/semana de entrada só são atribuídos se o intervalo inteiro couber no mesmo ano/bloco. Para ordenar saídas incertas em diagnósticos, usar `upper_utc` e `record_id`, rotulando a curva como aproximação temporal, não ordem de execução observada.

Estados normalizados: `closed`, `open`, `not_entered`, `no_data`, `censored`, `invalid`; manter `native_status` e `sample_status` separados para não sobrescrever o resultado nativo com a elegibilidade da amostra. Só `closed` elegível, com risco inicial finito e positivo e resultado finito, entra em expectancy. Não converter expiradas/descartadas/sem confirmação em trades. Métricas de oportunidades mantêm esses estados separadamente. `record_id` é determinístico por fonte/instrumento, oportunidade, variante e caminho.

## 9. Fronteiras de avaliação e causalidade

Separar contexto anterior, decisões avaliadas e cauda de desfechos. A amostra principal exige decisão **e** entrada inteiramente em `[start,end)`. Decisão anterior com entrada dentro é carry-in; decisão dentro com entrada após o fim é `boundary_crossing`, fora da expectancy dessa janela. Entre desenvolvimento e holdout, decisão de desenvolvimento com entrada no holdout é purgada, nunca transferida. Intervalos que tocam/cruzam uma fronteira sem atribuição inequívoca são censurados para pontuação, preservando status nativo e motivo separados. Oportunidades sem entrada são contadas pela decisão, não inventam trades. Decisões novas na cauda nunca entram na amostra. Posições elegíveis que não encerram até o final da cauda ficam abertas/censuradas, sem liquidação fictícia.

Executar continuamente por instrumento; não dividir anos em replays independentes, não resetar posições, deduplicação ou indicadores em cada chunk de download. Cauda insuficiente, M5 parcial e gaps são reportados por período/caminho; resultados descritivos podem existir mesmo quando a qualidade bloqueia uma conclusão.

Testes de prefixo verificam sinais, contexto e entradas antes de um corte. Testar prefixos de desfechos sem exigir que trades ainda abertos tenham o mesmo resultado de uma série futura. HTF só está disponível quando seu fechamento é menor ou igual ao instante de decisão. Não usar notícias, modelos AI ou classificações de regime atuais para rotular o passado. Agrupamentos iniciais: instrumento bruto/canônico, classe, timeframe, direção, ano, sessão/killzone causal disponível; falta de tag é `unknown`.

## 10. Custos e limites de execução

Primeira versão produz R, não lucro monetário, margem ou carteira executável. `CostProfile` versionado declara regras por série e vigência semiaberta, `price_basis`, `point_size`, proveniência e cenários `baseline`/`stress`. Cada regra fornece pontos de spread round-trip, slippage por lado, comissão round-trip equivalente em pontos e financiamento em pontos por dia decorrido. Os valores devem ser fornecidos; não há um 0,05R universal ou preenchimento automático com zero.

Política v1 `entry_locked`: selecionar uma única regra cujo intervalo contenha **todo** o intervalo possível da entrada; fronteira ambígua dá `ambiguous_cost_regime`. Fixar todas as taxas dessa regra, inclusive financiamento, até a saída, mesmo se uma nova regra começar durante a posição. Não ratear vigências nesta versão; isto é um cenário de custo contratado na entrada, não reconstrução de taxas históricas efetivas. Sobreposição de regras é erro de configuração. `InstrumentSpec` congelado prevalece para unidades; `point_size`/`price_basis` do custo são asserções de compatibilidade, não overrides. Divergência dá `instrument_cost_mismatch`, nunca conversão silenciosa. A vigência do instrumento precisa cobrir a vida possível do trade; mudança de unidade/contrato no meio dá `instrument_regime_crossing` e líquido desconhecido.

Para risco inicial `d=abs(entry-stop)>0` e dias UTC fracionários `h`, usar `cost_r = point_size * (spread_roundtrip_points + 2*slippage_side_points + commission_roundtrip_points + financing_points_per_day*h) / d`; `net_r=gross_r-cost_r`. A política inicial aceita custos não negativos. Comissão e financiamento em pontos são cenários equivalentes assumidos, não valores históricos medidos; o relatório diz isso. O financiamento não reproduz rollover, triple swap ou crédito.

Quando um evento só tem intervalo temporal, o financiamento usa a maior duração compatível (`exit_upper-entry_lower`) e registra `duration_interval_upper_bound`; intervalos sem limites suficientes deixam custo líquido desconhecido. A duração reportada mantém essa incerteza.

Ausência de regra, base de preço desconhecida ou metadados incompatíveis produz `net_r=None` com motivo, não resultado líquido sem custo. `RunSpec.cost_mode` é `net_scenarios` (baseline/stress explícitos) ou `gross_only`. A API `apply_costs(..., mode, scenario)` propaga esse modo; em `gross_only`, perfil pode ser ausente, cenário é `gross_only`, `cost_r=None`, `net_r=None`, motivo `gross_only`. Nenhuma classificação histórica automática, positiva ou negativa, é permitida sem custos/qualidade suficientes. Sem ticks bid/ask, manter o fill nativo e aplicar sensibilidade; não alegar reprodução de triggers ask/bid, gaps, slippage ou ordem intrabar. Um perfil `last` precisa declarar a convenção de spread aplicada ao preço de referência. Não deduzir spread duas vezes.

## 11. Runner, desempenho e reprodução

`RunSpec` referencia um dataset, adaptador, parâmetros, janela, custos, protocolo de avaliação e seed. Registry explícito com factories; não descobrir estratégias importando diretórios ou o registry legado. Uma terceira estratégia de teste deve executar sem alteração de runner, aquisição, métricas ou relatórios.

Antes de implementar, acordar uma `CodeBaseline`: commit selecionado, manifesto de paths relativos/hashes de fontes e eventuais patches aprovados que expliquem a base. O `HEAD` observado em 01/12/2026, `15bb796614e10c74b12a97e7f1a5bbcef58a29df`, é só evidência, **não a base escolhida**; a árvore analisada tem alterações preexistentes. Não copiar/commitar essas alterações sem decisão humana. Testar paridade na base efetivamente fixada e registrar qualquer divergência da árvore inspecionada.

Resolver `run_id` pelo hash do dataset e de todas as decisões relevantes, incluindo schema, `CodeFingerprint`, parâmetros, custos, protocolo e seed. O fingerprint usa um superset conservador: todas as fontes Python do projeto na base de pesquisa aprovada (não apenas `implementation_files()`), paths relativos e conteúdo, mais versões de Python/dependências transitivas instaladas, recursos de timezone e identidade da base. Incluir novas fontes de pesquisa após cada tarefa. Imports locais ou recursos de estratégia fora do manifesto bloqueiam execução/checkpoint com `unfingerprinted_dependency` até declaração e hash; não aceitar fallback silencioso. Revalidar fontes antes/depois de job e antes de reutilizar checkpoint; mudança dá `code_changed_during_run`. Pode invalidar runs por mudança irrelevante: é a troca inicial por segurança, sem prometer hash mínimo de dependências. Não registrar `.env`, credenciais ou todo o ambiente.

Default: um worker. Paralelismo é por instrumento independente, nunca por chamadas MT5 simultâneas ou blocos cronológicos reiniciados. Um job carrega cada série uma vez e a reutiliza para variantes; custos são pós-processamento, não novos replays. Orçamento de workers/memória é **cooperativo e estimado**, não limite rígido nem garantia contra OOM. Estimativa acima do orçamento recusa agendamento sem truncar barras; `MemoryError` capturável e morte detectável de worker viram erro/partial, mas o SO pode matar o processo antes de gravar diagnóstico. Checkpoints atômicos anteriores continuam retomáveis se o fingerprint completo for idêntico. Falha em um símbolo deixa o run `partial`, não apaga resultados bons nem vira sucesso global.

Medir aquisição, leitura, simulação, relatório, barras/s, trades/s e tamanho dos artefatos. Benchmark inicial usa tamanho crescente e um fixture ICT com sinais não vazios; não extrapolar o pequeno benchmark DST para ICT multi-anual. Não impor um SLA fictício antes de medir nem aceitar duplicação de dados por cenário. Se o ICT não couber no orçamento, entregar o limite medido e uma proposta de otimização com paridade, sem particionar ingenuamente a série.

## 12. Métricas, pesquisa e interpretação

**Diagnóstico de concentração (Task 10):** para cada coorte/variante/caminho/cenário, usar a mesma amostra de trades fechados elegíveis da expectativa líquida, sem novo replay. Remover até os cinco maiores `net_r` estritamente positivos (desempate por `record_id` crescente). Reportar quantidade e soma dos removidos, quantidade restante, total R e expectativa líquida restantes. Se só havia ganhos removidos, o total restante é zero e a expectativa é `null`; se não havia ganhos positivos, nada é removido. A fração dos ganhos removidos sobre o R líquido original só é reportada quando o total original é positivo; pode superar 100% e, perto de zero, deve ser lida junto com os valores absolutos. Sem amostra elegível ou com custo líquido incompleto, registrar indisponibilidade e motivo, sem calcular sobre um subconjunto. O diagnóstico não altera a amostra principal, o bootstrap nem a classificação; não cria veto de promoção.

Recalcular métricas dos registros normalizados, sem confiar em buckets nativos incompletos: oportunidades, entradas, fechadas/abertas/censuradas, win rate, payoff, expectancy bruta/líquida em R, profit factor, total R, drawdown R, duração e distribuição por período/grupo. Variante, cenário de custo e caminho são dimensões obrigatoriamente separadas: duas hipóteses aplicadas ao mesmo trade não dobram a amostra. Sem trades, divisões indefinidas e profit factor sem perdas são `null` com motivo; JSON nunca contém NaN/Infinity. Drawdown segue saídas UTC com desempate determinístico e é curva de trades normalizados, não carteira financiada. Séries/caminhos alternativos não geram uma carteira agregada fictícia. Uma conclusão agrupada entre ativos exige escolha prévia de uma série primária por instrumento canônico; aliases/feeds adicionais continuam em diagnósticos separados, sem aumentar artificialmente a amostra de instrumentos.

Protocolo inicial: desenvolvimento e holdout cronológicos definidos em instantes UTC antes do run, com embargo configurado. O embargo exclui decisões/entradas de desenvolvimento em `[holdout.start-embargo,holdout.start)`; não desloca o holdout. Qualquer trade de desenvolvimento cujo intervalo de vida alcance a fronteira do holdout é purgado da amostra de seleção; não consultar seus desfechos no holdout. Carry-in continua podendo bloquear entradas do motor e é mostrado. Não há busca automática de parâmetros nesta fase; toda variante comparada é contada num registro de tentativas, inclusive resultados desfavoráveis. Relatórios exigem um `campaign_id` e congelam splits, variantes e custos no primeiro registro da campanha. Nova alteração exige outra campanha e explicita que o mesmo período já foi consultado. Não existe prevenção técnica absoluta à seleção humana fora desse registro.

Para incerteza, atribuir **todo o R de cada trade à semana de entrada**, segunda-feira 00:00 UTC; não à decisão ou saída e sem dividir retornos entre semanas. Entrada com intervalo só tem bloco se todos os instantes possíveis pertencerem à mesma semana; caso contrário, `ambiguous_entry_week` conserva o trade descritivo e bloqueia classificação da coorte, sem descartá-lo seletivamente. Saída em outra semana ou na cauda não muda a atribuição. Aplicar primeiro partição/purga; um carry-in nunca vira trade de holdout por sair nele.

Bootstrap usa grade de todas as semanas que intersectam o holdout, inclusive semanas vazias e extremas parciais, e a mesma matriz de índices em todos os instrumentos e cenários. Cada sorteio usa soma R / total de trades sorteados, não média simples de médias semanais. Seed `20261201`, 2.000 reamostragens e percentis 2,5/97,5 com quantil linear são defaults versionados, não garantia estatística. Exigir ao menos 100 fechadas e 20 blocos semanais não vazios por coorte/caminho/variante, configuráveis antes do holdout. Reamostragem sem trades é inválida, não zero; exigir ao menos 95% válidas (1.900 de 2.000). Produzir resultados por ano/era disponível e distinguir sobrevivência/listagem/vencimento de estratégia; o universo disponível pode ter viés de sobrevivência.

`QualityIssue` tem código, severidade, evidência, escopo `(job_id, series, strategy_id, variant_id, path)` com curingas explícitos e intervalo afetado opcional. `QualityIndex` inclui todos os jobs esperados, até os sem sinais ou que falharam. `evaluate(..., quality: QualityIndex, cohorts: tuple[CohortSpec,...])` cruza a qualidade com as séries/caminhos e dependências causais de cada coorte predeclarada, não apenas com os trades sobreviventes. Falha de um símbolo/caminho bloqueia as coortes que o incluem, não as independentes; motivo global bloqueia todas. Um intervalo só limita propagação se o alcance causal estiver provado; senão o bloqueio é do job inteiro. Relatar denominadores e motivos por coorte, sem excluir jobs problemáticos para melhorar conclusão.

Classificação por estratégia/caminho/coorte declarada, nunca por soma de `limit` e `m5`:

- `unfavorable`: qualidade suficiente, amostra mínima e limite superior do IC líquido baseline no holdout menor que zero.
- `favorable_conditional`: qualidade suficiente, amostra mínima e limite inferior do IC líquido maior que zero no baseline e no stress do holdout; explicitar todas as hipóteses de execução/custo e concentração.
- `inconclusive`: demais casos, inclusive custos ausentes, cobertura/fidelidade insuficiente, ausência de holdout ou amostra pequena. Zero sinais não comprova ausência universal de edge.

Essas regras são triagem de pesquisa, não recomendação financeira, teste de carteira ou autorização de live. Desempenho retrospectivo escolhido após muitas tentativas é exploratório, mesmo com IC positivo. Semanas comuns reduzem uma fonte de dependência; não eliminam todos os vieses.

## 13. Artefatos, CLI e operação futura

Cada execução publica atomicamente `run.json`, `trades.jsonl`, `metrics.json`, diagnósticos por job e `report.md`; inclui hashes, contagens de tentativas, matriz de cobertura, parâmetros, custos, resultados por período, censura e limitações. Falha mantém checkpoint/diagnóstico, mas não publica um relatório completo enganoso. Resultados não contêm cópias integrais das barras.

CLI futura: `python -m services.research {acquire,audit,freeze,run,report}`. `acquire` é o único comando com conexão MT5 e exige `--allow-mt5`; `--dry-run` apenas resolve o plano. Os outros comandos são offline. Configurações TOML têm schema versionado, rejeitam chaves desconhecidas e datas ingênuas; exemplos não têm credenciais. Códigos: 0 completo, 2 configuração/qualidade bloqueante, 3 parcial, 4 erro de execução. `report` regenera a partir dos artefatos, sem simulação nem terminal.

## 14. Critérios de aceite e sequência

**Estado da evidência:** os critérios abaixo são futuros. Nesta revisão `services/research/` não existe; houve inspeção estática/documental, não teste de produto, download, conexão MT5, campanha ou validação do sistema.

| Gate humano | Entrega verificável antes de pedir aprovação | Estado nesta revisão |
| --- | --- | --- |
| G0 — base e escopo offline | Commit/manifesto de fontes acordados; domínio ICT proposto aceito ou reformulado; método de execução e primeiro lote autorizados | Pendente; nenhum código autorizado |
| G1 — arquivo/dataset | Tarefas 1–5 com provider fake; retomada, evidência agregada e freeze reproduzível | Futuro; não autoriza aquisição real |
| G2 — adaptadores | Tarefas 6 e 7A–7C; DST e modos ICT aprovados separadamente; paridade nativa não é certificado histórico | Futuro; ICT pode permanecer bloqueado sem impedir DST |
| G3 — avaliação | Custos, runner, métricas (incluindo concentração na tarefa 10) e tarefas 11A–11C; contratos e classificação por coorte revistos | Futuro |
| G4 — integração | Artefatos, CLI, regressões e benchmark não vazio offline | Futuro; não é aceite de campanha |
| G5 — aquisição/campanha real | Exceção formal à política do worker, provisionamento verificado antes de initialize, fonte/universo/datas, relógio/calendário, custos/splits/orçamento e autorização explícita | Bloqueado e independente dos gates offline |

Não atravessar gates por aprovação presumida. Dividir em lotes menores evita que aprovação conceitual libere todos os componentes. G0/G2 registram quais adaptadores e modos pertencem ao lote; se ICT permanecer bloqueado, G3/G4 só podem atestar o escopo aprovado, nunca a entrega integral de ICT/DST. A exceção arquitetural MT5 é bloqueador de conexão real, não de escrever/testar módulos com doubles após G0.

1. Arquivo multiativo retomável, sem retenção operacional, com auditoria honesta de histórico parcial.
2. Dataset imutável, verificável e reutilizado por execuções/estratégias; revisão posterior da corretora não altera pesquisa antiga.
3. DST/ICT equivalentes aos motores nativos no domínio suportado, com fronteiras testadas e resultados separados de paridade nativa, paridade operacional não alegada e fidelidade histórica; nenhuma aprovação implícita para ICT geral.
4. Runner e CLI offline sem MT5, sem escrita operacional, sem treino/alerta/ordem.
5. Custos explícitos, trades abertos fora da expectancy e caminhos ICT separados.
6. Holdout, purga, incerteza e classificação distinguindo negativo, favorável condicionado e inconclusivo.
7. Terceiro adaptador demonstrado por fixture e benchmark reproduzível, sem mudar o núcleo.
8. Antes de qualquer campanha real: G5, incluindo exceção arquitetural formal e provisionamento anterior à conexão. Execução do plano não autoriza automaticamente downloads.

**Fora de escopo:** UI/API nova, ordens, mudança live, treinamento AI, hyperopt amplo, ticks massivos, rollover/continuous futures automático, retorno monetário de carteira e distribuição em cluster.

## 15. Referências de conferência

Código local é a autoridade de paridade: `services/ict/backfill.py`, `services/ict/ideas.py`, `services/ict/engine.py`, `services/dema_supertrend_indicators.py`, `services/backtest/`, `services/instrument_identity.py`, `services/mt5_service.py`, `services/storage/sqlite_store.py`, `services/trade_enrichment.py`, `services/operational_runtime.py`, `utils/asset_classification.py` e testes correspondentes. Política: `README.md` e `docs/OFFICIAL_SOURCE_OF_TRUTH.md`. A disciplina de comparação com amostra intocada também consta em `docs/superpowers/specs/2026-11-20-dst-shadow-filter-design.md`.

Documentação primária MT5 consultada em 1 de dezembro de 2026: `copy_rates_range` descreve datas UTC, fim inclusivo, campos retornados e histórico condicionado ao terminal; `initialize` permite caminho explícito e pode iniciar o terminal. Endereços: `https://www.mql5.com/en/docs/python_metatrader5/mt5copyratesrange_py` e `https://www.mql5.com/en/docs/python_metatrader5/mt5initialize_py`. Essas garantias de API não substituem a auditoria do feed nem a validação do relógio usado pelos motores locais.
