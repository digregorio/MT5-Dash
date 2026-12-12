# Verificação da implementação da auditoria ICT

> **Reconciliação (2026-12-10):** o resumo e a integração final no topo representam o resultado final deste relatório; checkpoints, pareceres parciais, rodapés e demais **seções históricas** preservam a sequência da investigação. Aceite operacional continua separado. Para o HEAD atual e validação posterior, consulte `docs/STATUS.md`, `docs/DECISIONS.md` e `docs/forensics/2026-12-10-documentation-reconciliation.md`.

Data: 2026-11-27. Base: `a8bc919`; checkpoint auditado: `f6b1be0`.
Requisitos: `docs/forensics/2026-11-26-auditoria-profunda-alertas-ict.md`.

**Parecer original sobre o checkpoint `f6b1be0`:** implementação parcial.
A suíte de base verde não cobria os bugs reproduzidos abaixo. As correções
foram feitas no checkout, sem commit. **Estado atual: escopo complementar de
implementação aprovado concluído**, preservando as correções anteriores.
Integração final: **1328 testes Python aprovados, 3 skips de provedores reais;
20 testes Node aprovados; build, benchmark SQL, navegador isolado e diff check
aprovados**. **Aceite operacional real permanece pendente**; implementação
não equivale a validação de produção ou rentabilidade.

### Resultado integrado final — 2026-11-27 (inclui a fase 4)

Última alteração de teste: expectativa explícita do schema atualizada para
11. Nenhuma alteração de código/teste após o início desta execução final;
somente registro documental de resultados.

```powershell
py -3.14 -B -m pytest -q -ra tests
# 1328 passed, 3 skipped in 390.76s (0:06:30)
node --test (Get-ChildItem 'tests/ict_*.test.mjs' | Select-Object -ExpandProperty FullName)
# 20 passed, 0 failed, 0 skipped
npm run build
# 446 módulos; JS inicial 389,00 kB / gzip 123,42 kB; sete chunks de páginas
# Sem aviso de chunk >500 kB
node scripts/verify_ict_browser.mjs
# ok:true; oito verificações de interação/layout, fixtures_only:true
py -3.14 -B scripts/benchmark_ict_feed.py --rows 20000 100000
# SQLite temporário; oito consultas medidas, planos e limites abaixo
git -c core.safecrlf=false diff --check
# Exit 0, sem saída
```

Os três skips continuam condicionados a `PROVIDER_SMOKE=1`; não foram
introduzidos para encobrir falhas. Revisão independente e follow-up
aceitaram os fixes, sem Critical/Important de produção remanescente no
escopo revisado. Branch `feature/drex-integration-and-fixes` preservada no
checkout original, sem commit/push, merge ou limpeza de trabalho anterior.

### Resultado integrado anterior — 2026-11-27 (antes da fase 4)

Executado pelo coordenador após a entrega dos três últimos fixes e com os
arquivos de produção estáveis:

```powershell
py -3.14 -B -m pytest -q -ra tests
# 1295 passed, 3 skipped in 166.65s (0:02:46)
node --test tests/ict_ui_races.test.mjs tests/ict_health_status.test.mjs
# 13 passed, 0 failed, 0 skipped
npm run build
# Sucesso: 443 módulos; JS 685,90 kB / gzip 215,31 kB
# Permanece aviso de chunk >500 kB
git -c core.safecrlf=false diff --check
# Exit 0, sem saída
```

Os skips são `tests/test_drex_live_contract.py` (dois casos) e
`tests/test_ict_ai_smoke.py` (um caso), todos dependentes de `PROVIDER_SMOKE=1`.
Não foram habilitados: esta é uma verificação offline. Nenhum teste falho foi
transformado em skip para encerrar a integração. Execuções intermediárias
vermelhas estão preservadas abaixo como histórico. Os números desta seção
pertencem à rodada anterior, não validam automaticamente as mudanças da fase 4.

## Escopo e método

Confrontar os achados P0/P1/P2 e os critérios de aceite com o código atual;
reproduzir bugs antes de corrigir; adicionar testes de regressão; preservar
as APIs, estruturas e políticas existentes. Não alterar bancos de produção,
processos ativos, configuração de gates, índice Git ou histórico.
Usar revisões independentes para ampliar a cobertura. Após o diagnóstico
somente leitura, delegar correções em escopos de arquivos disjuntos,
com testes vermelhos antes das alterações de produção.

## Checklist

- [x] Confirmar checkout, checkpoint e relatório de referência.
- [x] Reproduzir suíte e build informados no checkpoint.
- [x] Revisar durabilidade, outbox e notificações.
- [x] Revisar pesquisa, calibração, cache IA e tester.
- [x] Revisar contexto, relógios, UI, DST e supervisor.
- [x] Revisar motor, cobertura M5 e critérios restantes.
- [x] Reproduzir cada bug confirmado com teste que falha antes da correção.
- [x] Aplicar correções mínimas e verificar regressões.
- [x] Revisar o diff final e registrar evidências e limitações.

## Evidências e resultado

### Matriz de rastreabilidade

| Requisito | Verificação / regressão principal | Estado da revisão |
|---|---|---|
| P0-01 | `test_ict_audit_delivery_regressions.py`: rollback integral, batch atômico, pós-commit e restart | Corrigido; suíte integrada aprovada |
| P1-01 | Matriz score 54/55/69/70/79/80 e E[R] apto/não apto no mesmo arquivo | Política do checkpoint confirmada |
| P1-02 | `test_ict_api_integration_regressions.py`, rota única/offset/flag | Correção principal preservada |
| P1-03 | `test_ict_worker_integration_regressions.py`, `test_ict_worker_snapshot_alignment.py`: contrato e prefixo causal | Corrigido, incluindo snapshot HTF desalinhado; suíte integrada aprovada |
| P1-04 | `test_ict_audit_lookahead_cache_regressions.py`, `test_ict_review_p1_regressions.py` | Cache e justiça por braço corrigidos; follow-up independente aprovado |
| P1-05 | `test_ict_audit_shadow_regressions.py`, `test_ict_review_p1_regressions.py` | Política, custo e agrupamento por ideia corrigidos |
| P1-06 | `test_ict_ideas_coverage_regressions.py` | Merge, confirmação e relógio corrigidos |
| P1-07 | `test_ict_audit_delivery_regressions.py`: monotonicidade e token de claim | Corrigido; suíte integrada aprovada |
| P1-08 | `test_ict_audit_replay_regressions.py` e regressões SQLite | Substituição atômica validada |
| P1-09 | `test_ict_audit_lookahead_cache_regressions.py`, `test_ict_analysis.py`, `test_ict_review_p1_regressions.py` | Evidência não vazia e presença unilateral corrigidas; não certifica consumidores automaticamente |
| P1-10 | `test_ict_audit_temporal_regressions.py`, `test_ict_review_p1_regressions.py`, `test_ict_training_source_regressions.py` | Purge, R observado, RR por braço, fontes e checkpoint legado corrigidos |
| P1-11 | `test_ict_engine_pool_chronology.py` e regressões originais | Disponibilidade/consumo/reclaim/lookback corrigidos |
| P1-12 | `test_ict_worker_integration_regressions.py`, `test_ict_health_expiry.py`, `test_ict_sessions.py` | UTC/fechamento/progresso, expiração e calendário opcional compartilhado; sem horários reais certificados |
| P1-13 | `tests/ict_ui_races.test.mjs` | Identidade, abort/sequência e limpeza validados com dublês |
| P1-14 | `test_dst_recovery_regressions.py` | Gate/entrega duráveis, mute e notícia congelada corrigidos; suíte integrada aprovada |
| P2-01 | `test_ict_supervisor_ownership.py` | Lock mantido durante supervisão |
| P2-02 | `test_ict_notifier_receipts.py`, `test_ntfy_receipts.py`, outbox | Recibos no limite observável; nunca entrega humana |
| P2-03 | Regressões SQL + `test_ict_api_integration_regressions.py` | Prioridade/resolução antes de `LIMIT` |
| P2-04 | Filtro SQL antes do limite, regressões existentes de revisão | Correção do checkpoint preservada |
| P2-05 | `test_ict_api_integration_regressions.py`, performance | Relógio/corte compartilhados; suíte integrada aprovada |

### Linha de base confirmada

- `py -3.14 -m pytest -q tests`: **976 passed, 3 skipped**, 274,76 s.
- `npm run build`: **443 módulos**, sucesso; aviso de chunk >500 kB.
- O checkpoint não atende integralmente ao relatório, apesar da suíte verde.

### Falhas reproduzidas além dos testes do checkpoint

1. Criação consumia setup após commit recusado; attachment com falha deixava
   a confluência apenas na memória e impedia nova tentativa.
2. Rollback de batch restaurava eventos/estado, mas não trade, outcome,
   tracking e demais campos. Mute revertia o lifecycle em vez de silenciar
   somente o alerta.
3. Retry de canal não existia; falha era encerrada como `recorded`.
   Atualizações podiam rebaixar `delivered`; conflitos de ID deixavam
   alertas sem outbox. O índice global também impedia alertas estruturais
   legítimos após cooldown e não era aplicado a instalações já migradas.
4. Replay não vazio malformado podia apagar o anterior; substituição não
   era atômica e reutilizava a proteção live contra correção do resultado.
5. Hash de candidatos v3 divergia da revisão, provocando starvation.
6. Promoção ignorava mínimos do shadow; delta pareado não representava
   política operar/não operar; ainda havia fallback M5 → limit.
7. Purge parcial quebrava dimensões; walk-forward aceitava labels futuros;
   critério econômico da calibração ainda usava retorno bruto.
8. Lookahead podia aprovar sem comparar o mesmo setup nas duas janelas.
9. Cobertura M5 corrigida no merge não protegia confirmação nem relógio.
   Disponibilidade/consumo de pool divergiam entre sweep e alvo; o lookback
   ressuscitava pools consumidos; pré-filtros eliminavam reclaims válidos.
10. Contexto materializado continuava sem estrutura e o produtor emitia
    enum incompatível com o leitor; contexto histórico incorporava futuro.
11. Watermark comparava abertura broker-naive com UTC e aceitava futuro.
12. Canvas não era limpo com `data=null`; polling antigo podia vencer o novo.
13. DST avaliava só a última abertura; gate/entrega não tinham recuperação
    durável; mute consultava atributo errado.
14. Lock do supervisor era liberado antes da supervisão; board ainda cortava
    antes da prioridade; performance e track-record usavam relógios distintos.

As reproduções usam bancos temporários, fixtures e dublês. Não provam que
esses cenários ocorreram no banco operacional. Resultados finais e
limitações estão registrados neste documento.

### Durabilidade e entrega — verificação adicional

As revisões das próprias correções encontraram cenários adicionais, também
reproduzidos antes da correção: stale write durante `confirmada`, confirmação
pendente em lote anterior, ACK por outro tracker, erro de leitura antes do
commit, claimant expirado alterando lease alheio, upsert redundante após
criação commitada e reabertura indevida do braço limit já resolvido.

`tests/test_ict_audit_delivery_regressions.py` passou em **79 casos** após
essas correções, incluindo a matriz de score 54/55/69/70/79/80 com e sem
modelo apto. `test_ict_notifier_receipts.py` e `test_ntfy_receipts.py`
verificam subprocessos/HTTP simulados, sem envio real.

O estado da outbox inclui lease/token, tentativas e recibo por canal.
`delivered` significa submissão aceita por Windows ou HTTP 2xx do ntfy,
nunca leitura humana. `dry_run` é registrado sem recibo real;
`delivery_unknown` não sofre retry automático cego. Falhas seguramente
rejeitadas continuam pendentes. Contagens por status aparecem em
`IdeaTracker.summary().outbox` e `SQLiteStore.health().outbox`.
Timeout de PowerShell também é indeterminado, mesmo após matar/recolher o
processo: ele pode ter submetido o toast antes de travar. A regressão foi
observada no vermelho e corrigida; aceitação HTTP em outro canal ainda
permite reconhecer submissão. Bateria notifier/ntfy/tracker: **124 passed**.

Uma falha/crash entre envio externo e ACK local ainda pode causar repetição
após expirar o lease: não é prometido exactly-once através desses canais.
Migração v10 restringe a unicidade permanente aos eventos `IDEA_*` e
preserva repetições estruturais ainda existentes; não recupera registros
que uma migração/versão anterior já tenha excluído.

### Integração intermediária (não é aceite final)

Primeira execução após os patches, ainda com implementação concorrente em
DST/UI: **22 failed, 1138 passed, 3 skipped**, 315,00 s.
As falhas foram encaminhadas aos respectivos escopos; nenhuma foi ignorada
nem usada para enfraquecer gates. Parte das fixtures de pesquisa não tinha
instantes válidos de detecção/resolução e foi corrigida mantendo a
exigência de informação disponível antes do corte.

A revisão independente de pesquisa identificou necessidade de:
evidência mínima de R realizado, RR por braço/estágio, justiça da fila com
braço sem credencial, mínimos/IC agrupados por ideia e divergência de
presença no harness de lookahead. Esses itens foram corrigidos; o follow-up
independente e a execução integrada final estão registrados neste documento.

O follow-up de lookahead aceitou a causalidade do adapter com saídas reais
não vazias, mas reproduziu desalinhamento na análise principal do worker:
cache LTF fechado às 11:45 combinado com H4 já fechado às 12:00 alterava o
bias de uma detecção retrodatada às 11:45. O corte foi aplicado também na
fronteira desse consumidor, com regressões reais não vazias. O teste do
adapter não é apresentado como certificação ponta a ponta do worker.

Verificação adicional pelo coordenador após integração de persistência,
recibos e motor: **179 passed**, 14,48 s, nos dez arquivos de regressão
tracker/storage/fase1/notifier/ntfy/pools/cobertura M5.
`node --test tests/ict_ui_races.test.mjs`: **11 passed**.
`npm run build`: sucesso, 443 módulos, JS principal de 685,52 kB
(gzip 215,17 kB); aviso de chunk acima de 500 kB permanece.

## Fase 4 — implementação complementar e evidências

Escopo aprovado em `docs/superpowers/specs/2026-11-27-ict-phase4-completion-design.md`;
execução e decisões em `docs/superpowers/plans/2026-11-27-ict-phase4-ledger.md`.

| Pendência | Implementação | Evidência reproduzível |
|---|---|---|
| Feed completo | `alerts_page()` e HTTP com `offset`, `total`, `has_more`, `snapshot_id`, filtros completos antes da paginação | `tests/test_ict_feed_pagination.py`: 9 casos, incluindo escrita concorrente em outra conexão WAL |
| UI “N de M” | Controller com abort/sequência, categoria no servidor, recorte ancorado, refresh explícito, clamp/refetch após retenção | `tests/ict_feed.test.mjs`: 6 casos; Chrome real percorre 125 itens em 3 páginas |
| Code splitting | Sete abas com `React.lazy`/`Suspense`; falha de importação oferece recarga real do documento | Teste Node de fronteiras; build de produção e falha HTTP503 no primeiro chunk em navegador real, seguida de recuperação |
| Índices medidos | Migração 11: IDs parciais para ideias/estrutura, compostos para tipo/símbolos | `scripts/benchmark_ict_feed.py`, testes `EXPLAIN QUERY PLAN`; schema público/aplicado 11 |
| Outbox por canal | `by_channel` e `without_channel_receipts`, alias único, JSON legado/corrompido conservador | `tests/test_ict_outbox_channels.py` e publicação real worker→HTTP em `tests/test_ict_api.py` |
| Sessões configuráveis | `ICT_MARKET_SESSIONS`, helper puro compartilhado worker/API, timezone/DST, intervalos, exceções e override TF | `tests/test_ict_sessions.py`: 22 casos; guia `docs/ict-market-sessions.md` |

### Contratos e limites preservados

- Feed ordenado por `id DESC`; count/items na mesma transação. Manter
  `snapshot_id` impede deslocamento por inserções novas; retenção/exclusão
  ainda pode encolher o conjunto. Não se promete snapshot histórico imutável.
  `list_alerts()` continua retornando lista. `structure` inclui todos os
  eventos não `IDEA_*`, não somente MSS/sweep.
- Contagens da outbox estão em **`GET /api/ict/health` →
  `body.worker.ideas.outbox`** (último snapshot do worker), não em uma nova
  rota `/api/ict/status`. Cadeia integrada usa SQLite temporário, tracker e
  publicação reais, bridge dublê. Segunda leitura não altera a outbox.
  `channel_status` prevalece sobre alias `channel_receipts`; nenhum registro
  é somado pelos dois. Estados são observações do canal, não leitura humana.
- Calendário é opcional e somente diagnóstico, não gate. Sem regra, mantém
  proxy anterior; regra inválida produz `unknown` com erro, nunca fechamento
  silencioso. Aquisição continua exposta separadamente. Primeira barra
  completa após abertura/intervalo usa grade broker e tolerância de polling.
  Datas de exceção exigem `YYYY-MM-DD`, impedindo fechamento ignorado.

### SQL — amostra sintética temporária

Comando: `py -3.14 -B scripts/benchmark_ict_feed.py --rows 20000 100000`.
Medianas de 7 chamadas completas a `alerts_page`, limit 50, offset 500;
incluem conexão, count e página. Não é benchmark de recomputação histórica.

| Linhas | Consulta | Antes dos índices (ms) | Depois (ms) |
|---:|---|---:|---:|
| 20.000 | ideias | 5,506 | 1,132 |
| 20.000 | estrutura | 4,924 | 2,543 |
| 20.000 | tipo exato | 5,072 | 2,585 |
| 20.000 | símbolo/canônico | 7,128 | 5,516 |
| 100.000 | ideias | 31,505 | 2,873 |
| 100.000 | estrutura | 35,071 | 5,476 |
| 100.000 | tipo exato | 39,925 | 6,713 |
| 100.000 | símbolo/canônico | não registrado integralmente | 15,853 |

Antes: buscas filtradas por `INTEGER PRIMARY KEY (rowid<?)`. Depois:
`idx_alerts_feed_ideas/structure (id<?)`, `idx_alerts_feed_type (type=? AND id<?)`,
e `MULTI-INDEX OR` nos índices de símbolo/canônico. O OR por símbolos ainda
usa `TEMP B-TREE FOR ORDER BY`; não se afirma eliminação de todas as
ordenações nem ganho constante em qualquer cardinalidade. Índices têm custo
de disco/escrita. Tempos são locais, não SLA de produção.

Repetição integrada com outras verificações em execução preservou os mesmos
planos, mas teve medianas maiores: 20k, ideias **3,266 ms**, estrutura
**3,918 ms**, tipo **6,150 ms**, símbolos **9,873 ms**; 100k, respectivamente
**7,215 / 19,288 / 33,874 / 80,434 ms**. Essa variação reforça que os números
anteriores não são promessa de latência nem comparação sob carga controlada.

### Build e navegador isolado

Build atual: 446 módulos, sete chunks secundários (4,16–44,94 kB), chunk
compartilhado `format` de 183,15 kB. JS inicial **389,00 kB / gzip 123,42 kB**,
ante **685,90 / gzip 215,31 kB**; sem aviso de chunk >500 kB.

`node scripts/verify_ict_browser.mjs` usa Chrome headless instalado, perfil
temporário e servidor HTTP sintético em loopback. Confirma ausência do chunk
ICT antes da navegação, recuperação após a primeira importação falhar,
três páginas ancoradas, categoria, retry após HTTP503, ausência de overflow
em 390px e zero exceções runtime não capturadas. Detectou overflow das
tabelas em filhos de grid, corrigido com `min-width:0`, sem ocultar conteúdo.
Não acessa API operacional/MT5/provedores nem reutiliza perfil de usuário.
É ensaio de interação/layout real com fixtures, **não** E2E com mercado real
nem certificação visual do canvas do chart. O Tabbit estava indisponível
(`CLI_REGISTRATION_UNAVAILABLE`); nenhum navegador existente foi reiniciado.

### Revisão e integração complementar

A primeira execução global desta fase apresentou **1 failed, 1325 passed,
3 skipped em 439,01 s**: `test_schema_version_matches_migrations` encontrou
schema público 10, migração aplicada 11. Constante corrigida; regressão focada
passou. Nenhum teste foi removido ou convertido em skip.

A revisão independente identificou dois achados reproduzidos antes da
correção: rejeição de `React.lazy` fica cacheada após reset só da boundary;
datas compactas/semanais de exceção eram aceitas mas não encontradas no lookup.
Recarga explícita e validação canônica corrigem os casos; navegador e testes
de sessão passaram. Follow-up independente aceitou os dois fixes, sem novo
Critical/Important de produção, e encontrou uma expectativa antiga em
`test_migrations_are_idempotent` (10 em vez de 11). O coordenador reproduziu
**1 failed, 1 passed**, preservando a distinção do teste separado de
correspondência de migrações. Expectativa atualizada; **27 testes completos
de storage/Drex passaram**. A nova suíte global após esse ajuste concluiu com
**1328 passed, 3 skipped em 390,76 s**, sem falhas.

Os **20 testes Node ICT**, o build de produção e o script Chrome foram
executados novamente pelo coordenador após o follow-up: todos aprovados.
Nenhum minor conhecido foi deixado pendente; aceite operacional não é minor
de código e continua explicitamente fora da verificação offline.

Execução intermediária iniciada antes de atualizar a expectativa do teste:
**1 failed, 1327 passed, 3 skipped em 428,44 s**. Única falha foi
`test_migrations_are_idempotent`, ainda coletado com `== 10`. O traceback
exibe a linha posteriormente editada para `== 11`, mas a comparação executada
foi `11 == 10`. Arquivo atual e teste focado foram conferidos; a execução
global iniciada após a alteração passou integralmente, conforme o resultado
final no início deste documento. Esta execução vermelha é histórico, não
o estado atual.

**Aceite operacional pendente:** backups reais e restauração, reinícios
controlados/soak, entrega pelos provedores reais, replay e custos reais de
execução/spread/comissão/slippage, crescimento de estado/recomputação
histórica e horários/feriados confirmados com a corretora. Custos em R são
premissas de pesquisa, não aferição de lucratividade. Nenhum gate foi
ativado, processo existente reiniciado, banco operacional alterado ou
commit/push realizado. Esses limites não são encerrados por testes offline.

### Histórico focado anterior — integração worker/API/UI/DST (2026-11-27)

```powershell
py -3.14 -B -m pytest -q tests/test_dema_supertrend.py tests/test_dema_supertrend_tracker.py tests/test_dema_supertrend_board.py tests/test_dst_recovery_regressions.py tests/test_ict_worker_integration_regressions.py tests/test_ict_api_integration_regressions.py tests/test_ict_supervisor_ownership.py tests/test_ict_api.py tests/test_alert_worker_context.py tests/test_dst_gate_context.py tests/test_fase1_watermark_outbox.py tests/test_ict_performance.py tests/test_strategy_performance.py
# 135 passed in 28.17s
node --test tests/ict_ui_races.test.mjs
# 11 passed, 0 failed
npm run build
# sucesso; 443 módulos; JS 685,52 kB / gzip 215,17 kB; aviso >500 kB
```

- Regressões exercitam replay DEMA após restart, inputs causais de gate DST,
  persistência recusada antes do gate/notify e após notify, resultado ambíguo
  sem reenvio cego, veto durável, mute independente do lifecycle e recuperação
  com MT5 indisponível. Receipts de submissão/aceitação mapeiam para `delivered`,
  sem alegar confirmação de visualização (`delivery_confirmed=False`).
- Contexto histórico recompõe engine no prefixo, corta HTF pelo fechamento
  e mantém causalidade com contexto habilitado ou desligado. Watermark numérico
  usa epoch UTC; relatórios comparativos compartilham relógio broker para
  cutoff, idade de posições e `generated_at`.
- Node cobre troca A→B, timeframe, sucesso/404 tardios, recursos independentes
  e desenho A → null → B/H1 na mesma instância. Executa callbacks/efeito reais
  extraídos do JSX, com hooks e primitivas de desenho dublês; **não é E2E de
  navegador** e não valida pixels nem interação real da biblioteca de chart.
- Não houve suíte global nesta rodada, entrega real, benchmark de recomputação
  histórica/crescimento do estado, commit ou instalação de dependências.
  A revisão foi própria, sem subagentes. Estes resultados não encerram as
  pendências da fase 4 nem certificam mudanças concorrentes de outros escopos.

### Complemento P1-10 e contrato HTTP — validação final focada deste escopo

- `train_models` consultava o conjunto padrão live+replay. RED observado:
  mesma realização em ambas as fontes elevava `n` operacional de 1 para 2;
  replay sozinho gerava modelo limit operacional com `n=900`.
- Corrigido somente em `services/ict/alert_worker.py::train_models`: chaves
  operacionais `m5`/`limit` treinam exclusivamente com `sources=("live",)`.
  `replay` guarda modelos `m5`/`limit` separados, com grupos e validação OOS,
  marcados `descriptive=True`, `ship=False`, `gate_ready=False`. O wrapper
  descritivo inclui `n`, permitindo ao tester publicar volume e `ship=False`.
- `calibration.best_model` já seleciona apenas `m5`/`limit`; testes confirmam
  que ignora chaves extras, inclusive replay com aparente `ship=True`.
  Teste com replay de skill positiva confirmou preservação das métricas sem
  elegibilidade operacional; o retrain padrão real do tester também passou.
  Nenhuma alteração em calibration, tester, storage, tracker ou configuração
  de gates foi feita por esta implementação. A separação das fontes de P1-10
  está corrigida; não certifica os demais itens de pesquisa em integração.
- O teste HTTP integrado foi acrescentado em `tests/test_ict_api.py`; os três
  testes de separação/retrain ficam em `tests/test_ict_training_source_regressions.py`.

```powershell
py -3.14 -B -m pytest -q tests/test_ict_api.py -k health_exposes
# 1 passed, 4 deselected
py -3.14 -B -m pytest -q tests/test_ict_training_source_regressions.py tests/test_ict_api.py
# 8 passed
py -3.14 -B -m pytest -q tests/test_dema_supertrend.py tests/test_dema_supertrend_tracker.py tests/test_dema_supertrend_board.py tests/test_dst_recovery_regressions.py tests/test_ict_worker_integration_regressions.py tests/test_ict_api_integration_regressions.py tests/test_ict_supervisor_ownership.py tests/test_ict_api.py tests/test_alert_worker_context.py tests/test_dst_gate_context.py tests/test_fase1_watermark_outbox.py tests/test_ict_performance.py tests/test_strategy_performance.py tests/test_ict_training_source_regressions.py
# 139 passed in 26.98s (checkpoint anterior: 135; +1 HTTP, +3 fontes/retrain)
node --test tests/ict_ui_races.test.mjs
# 11 passed, 0 failed, reexecutado após o complemento
npm run build
# sucesso; 443 módulos; JS 685,52 kB / gzip 215,17 kB; aviso >500 kB permanece
```

### Semântica e limites — watermark e transação DST

- Timestamps de tentativa/sucesso persistidos sem timezone (legado) são
  interpretados como UTC; novos valores são UTC explícito. Isso mantém
  compatibilidade, mas não recupera a timezone original de uma linha antiga.
  Abertura broker-naive de barra é convertida em fechamento UTC por
  `abertura + duração TF - offset`; ISO aware e epoch numérico já representam
  instantes UTC e recebem somente a duração do TF.
- Mercado aberto sem sucesso é `waiting`; sucesso muito antigo ou futuro
  além da tolerância é `stale`. Com fechamento disponível, barra antiga ou
  futura também é `stale`. Sem fechamento (missing/legado), há fallback para
  idade de `last_success`, portanto `fresh` não prova avanço da barra nesse
  caminho. Após o complemento dos três fixes, a rota usa fechamento/offset
  também para linhas legadas quando esses dados estão disponíveis.
- Mercado não aberto retorna `market_closed` antes de avaliar idade. O worker
  usa o modo operacional para essa decisão; **não foi adicionado calendário
  de sessões**. `expected_open_at` é suportado pelo classificador, mas o worker
  passa `None`: não se promete detectar cada barra ausente por sessão ou
  distinguir feriado/intervalo de sessão de falha somente por esse estado.
- DST usa a API durável existente `save_dst_state(trades, state)`: versões
  alteradas do ledger e checkpoint KV (`open`, cursor, sequência, intenções e
  inputs causais) ficam na mesma transação SQLite. Falha reverte a transação
  e o snapshot em memória do tracker, sem avançar cursor isoladamente.
- Gate e ACK são transições duráveis posteriores, não chamadas externas
  dentro da transação. A decisão precisa persistir antes do notify; um marcador
  `delivery_unknown` é gravado antes do envio. Crash/resultado ambíguo ou falha
  de ACK não provoca reenvio cego; falha comprovada permite voltar a `pending`.
  Isso não constitui exactly-once entre SQLite e o serviço externo.

O reviewer independente `ses_de4d843c0ffelod1gF3ie6D4mr` está sob coordenação
da sessão principal; a rodada do implementador não duplicou essa revisão.
A suíte global foi posteriormente executada pelo coordenador; resultado no
início deste documento.

### Fechamento focado de pesquisa/IA

O implementador concluiu os cinco achados da revisão independente, com
**318 passed em 101,78 s** na bateria ampliada (sem suíte global):

- Apenas R efetivamente observado no braço correto compõe a evidência
  econômica OOS; ausência de R não vira RR planejado sintético. Probabilidade
  calibrada não é sinônimo de gate econômico apto.
- RR é selecionado por braço/estágio; M5 confirmado não herda o RR planejado
  quando `trade`/`confirmation` informa o payoff confirmado. `exp_r` continua
  bruto; `cost_r` e `exp_r_net` são explícitos, e a elegibilidade usa o líquido
  quando disponível (mantida compatibilidade com predições legadas).
- Checkpoints sem `economic_evidence_version` e contagens/métricas válidas
  não habilitam gate em `predict`, mesmo que carreguem `gate_ready=True`.
  Podem continuar fornecendo probabilidade descritiva `model_unranked`.
- Reviewer seleciona trabalho executável antes de limitar ideias; braço sem
  credencial não prende a fila do braço saudável.
- Sombra e pareamento usam ideia única como unidade amostral, IC por ideia
  e mínimos por grupo modelo/prompt, preservando aprovação humana.
- Presença unilateral no lookahead é mismatch; isenção por ranking exige
  demonstração de identidade/snapshot nas duas populações sem truncamento.

O complemento de checkpoint teve **18 falhas observadas antes da correção**.
As fixtures legadas foram corrigidas para datas válidas e resolução temporal
do braço, sem relaxar purge ou substituir evidência real por resultados vazios.
Follow-up independente limitado aos cinco cenários concluído: **74 testes
aprovados, sem falha remanescente demonstrada nesses contratos**. Inclui
checkpoint legado, fila `[5, 1, 0]`, 15 ideias não multiplicadas por modelos,
controle positivo com 480 R OOS observados e prova uncapped legítima.
Essa revisão não certifica toda a suíte nem reavalia o worker.

Reexecução própria do coordenador nos dez arquivos de regressão de pesquisa,
durabilidade, pools, cobertura M5 e recibos, após o follow-up: **257 passed
em 15,04 s**. Comando:

```powershell
py -3.14 -B -m pytest -q tests/test_ict_review_p1_regressions.py tests/test_ict_audit_delivery_regressions.py tests/test_ict_audit_temporal_regressions.py tests/test_ict_audit_shadow_regressions.py tests/test_ict_audit_replay_regressions.py tests/test_ict_audit_lookahead_cache_regressions.py tests/test_ict_engine_pool_chronology.py tests/test_ict_ideas_coverage_regressions.py tests/test_ict_notifier_receipts.py tests/test_ntfy_receipts.py
```

Segunda execução global intermediária, ainda durante os três últimos fixes
do worker: **15 failed, 1280 passed, 3 skipped**, 163,44 s. Todas as falhas
ficaram no escopo em edição: DST/contexto de notícias e contexto HTF aware
nas regressões de alinhamento. Permanecem como falhas, não como testes
ignorados. Após estabilizar esse escopo, a nova execução integral passou
com 1295 aprovados; resultado e comando no início deste documento.
Os três skips são smoke tests de provedores reais, condicionados a
`PROVIDER_SMOKE=1`; não foram habilitados nesta verificação offline.

### Fechamento dos três fixes — worker, health e news DST

1. **Snapshot HTF causal por TF.** O worker corta o buffer HTF pelo fechamento
   da última barra de cada TF **antes** de chamar a engine real. Bias,
   referências e trend recebem a mesma janela causal; persistência usa o bias
   individual e cache mantém todas as barras. As 11 regressões incluem saída
   não vazia invariável com H4 futuro envenenado, fronteira inclusiva 11:45/12:00,
   offsets 0/-5/+2/+5.5 e HTF aware. A recomputação do contexto congelado do
   setup também compara instantes via `broker_close_epoch`, sem remover a
   informação de timezone dos dados enviados à engine. Asserção de
   `features.context.trend.htf_bias` permanece obrigatória nos casos aware.
2. **Health expira na leitura.** `/api/ict/health` recalcula linhas e summary
   usando o horário atual, fechamento broker e offset, mesmo com classificação
   persistida. Não muta o storage. O worker publica `heartbeat_at` UTC explícito;
   a rota expõe `worker_heartbeat` independente do estado gravado, com idade e
   limiar `max(120 s, 3 × ICT_TICK_POLL_SECONDS)`. `updated_at` legado usa o
   relógio local do host como fallback, sem aplicar offset broker. A UI mostra
   heartbeat recente/expirado/desconhecido separadamente; RUNNING antigo não
   fica verde por si só. Isso mede idade de publicação, não prova vida por PID.
3. **News DST congelada e opcional.** Abertura atual actionable captura minutos
   das moedas relevantes pelo helper real; a fixture GOLD ignora EUR+1 e
   congela USD+5 em `5`. Aberturas históricas sem snapshot confiável ficam
   `None`. Intenção persistida/retry/restart não consulta notícias novas.
   Exceção de `contracts.context` fica isolada como news desconhecida (`None`),
   sem rollback do ledger/cursor e sem impedir gate/notify duráveis.

Reproduzidas localmente as mesmas **15 falhas** intermediárias do coordenador
(43 passed): 12 do board, 2 de contexto aware e 1 de news indisponível.
As causas eram leitura opcional lançando antes da persistência (incluindo
workers mínimos sem contratos/symbols) e comparação aware/naive no contexto
histórico. Após corrigir produção, os mesmos três arquivos passaram:
**58 passed in 13.61s**, sem relaxar asserções nem alterar os testes do board.

Verificação focada final, posterior às correções:

```powershell
py -3.14 -B -m pytest -q tests/test_dema_supertrend.py tests/test_dema_supertrend_tracker.py tests/test_dema_supertrend_board.py tests/test_dst_recovery_regressions.py tests/test_ict_worker_snapshot_alignment.py tests/test_ict_health_expiry.py tests/test_ict_worker_integration_regressions.py tests/test_ict_api_integration_regressions.py tests/test_ict_supervisor_ownership.py tests/test_ict_api.py tests/test_alert_worker_context.py tests/test_dst_gate_context.py tests/test_fase1_watermark_outbox.py tests/test_ict_alert_worker.py --tb=short
# 160 passed in 34.96s
node --test tests/ict_ui_races.test.mjs tests/ict_health_status.test.mjs
# 13 passed, 0 failed
npm run build
# sucesso; 443 módulos; JS 685,90 kB / gzip 215,31 kB; aviso >500 kB permanece
```

Sem suíte global nesta rodada: execução final permanece com o coordenador.
Sem commits, dependências novas, processos operacionais, provedores reais ou
subagentes. Arquivos de produção deste complemento: `services/ict/alert_worker.py`,
`api/main.py` e `src/pages/IctAlerts.jsx`; arquivos reservados preservados.
Não se declara fase 4 integral: `/api/ict/alerts` ainda carece de offset/total
N de M, e o bundle ainda carece de code splitting. Ausência de calendário de
sessões e custos de recomputação histórica continuam limites conhecidos.
