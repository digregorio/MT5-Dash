# Verificação G4 — integração offline 12–14

## Ambiente e método

Execução inline no worktree `research/historical-offline-g1`, Windows/Python 3.14,
sem instalações, treino, SDK/terminal real ou aquisição/campanha real.
O intervalo do lote parte de `a732c6b04efe7b726e050a7f48a3b289f3ab0863`.
Tarefas 12/13/14 implementadas respectivamente em `19db19b`, `e76f10b` e `0c74810`;
as evidências JSON da tarefa 14 foram adicionadas separadamente em `8e04324`
porque as regras existentes de ignore as excluíam do primeiro add.
Não se alterou a política de ignore, não se reescreveu commit nem histórico.

Testes de fingerprint são executados em processo novo, com `--assert=plain`
e atestação instalada antes dos imports locais. Setup da suíte dedicada:

```powershell
$env:RESEARCH_TEST_ROOT=(Get-Location).Path
$env:PYTHONPATH="C:/Users/aland/AppData/Local/Temp/opencode/historical-integration-bootstrap;$((Get-Location).Path)"
py -3.14 -B -m pytest --assert=plain tests/research -q
```

O launcher público instala sua própria atestação em filho limpo; não depende
desse setup de testes para uso CLI. A suíte geral usa o launcher offline herdado
`.superpowers/sdd/2026-12-02-historical-offline-7-9/spawn_offline_pytest.py`,
com `PYTHONPATH` somente do repositório e sem `RESEARCH_TEST_ROOT`.
Essa adaptação preserva as sentinelas; não autoriza imports retroativamente.

## Evidência observada (sem repetir para recuperar resultados)

Diretório dos logs/recibos/XML:
`.superpowers/sdd/2026-12-03-historical-integration/`.

| Comando/objetivo | Evidência | Resultado |
| --- | --- | --- |
| Artefatos/relatórios | `task-12-red.log`, `task-12-tests.log` | RED ausentes → 17 passed in 737.63s |
| CLI | `task-13-red.log`, `task-13-tests.log` | RED ausente → 15 passed in 165.04s |
| Config JSON recursivo | `task-13-recursive-red.log`, `task-13-green-2.log` | ForwardRef reproduzido e corrigido no decoder novo |
| E2E | `task-14-red.log`, `task-14-tests.log` | RED integração ausente → 8 passed in 1270.20s no task-done |
| Pesquisa dedicada | `task-14-research-green.log`, `task-14-research-green.exitcode.txt` | 683 passed, 1 skipped in 3318.81s; exit 0 |
| Regressões A | `task-14-regressions-a.log`, `*.exitcode.txt` | 35 passed in 20.77s; exit 0 |
| Regressões B | `task-14-regressions-b.log`, `*.exitcode.txt` | 20 passed in 20.49s; exit 0 |
| Projeto inicial | `task-14-project.log`, `task-14-project.json` | 88 failed, 1888 passed, 4 skipped, 14 warnings, 6 errors in 4352.97s |
| Concorrência com filhos | `task-14-child-red.log`, `task-14-child-green.log` | 1 failed in 13.53s → 1 passed in 46.81s |
| Projeto final | `task-14-project-final.log`, `.json`, `.xml` | 87 failed, 1889 passed, 4 skipped, 13 warnings, 6 errors in 3475.88s; exit 1 |
| Pesquisa no XML final | `task-14-project-final.xml` | 683 passed, 1 skipped; zero failure/error |
| Parser histórico de evidência | `check_g4_reader.py` | RED seis erros não reconhecidos → GREEN em formatos antigo/novo |
| Coletor aditivo | `collect_g4.py` | Comparação de cinco baselines, preservação e seis cópias exatas aprovadas |

Seleções originais de regressão, executadas sem reduzir escopo:

```powershell
py -3.14 -B -m pytest --assert=plain tests/test_dema_supertrend.py tests/test_exit_experiments.py tests/test_ict_replay.py tests/test_execution_boundary.py -q
py -3.14 -B -m pytest --assert=plain tests/test_backfill_context.py tests/test_ict_audit_replay_regressions.py tests/test_persisted_backtests.py -q
```

Suíte geral final:

```powershell
py -3.14 -B .superpowers/sdd/2026-12-02-historical-offline-7-9/spawn_offline_pytest.py -q --continue-on-collection-errors --junitxml=.superpowers/sdd/2026-12-03-historical-integration/task-14-project-final.xml
```

**O projeto geral não está verde.** Os 87 nodeids falhos completos e os seis
arquivos com erro são listados em
`2026-12-03-offline-integration-comparison.json`, campos `current.failed/errors`.
Os seis arquivos são `tests/test_execution_boundary.py`,
`tests/test_no_direct_trade_execution.py`, `tests/test_notification_monitor_lifecycle.py`,
`tests/test_phantom_flat_alert.py`, `tests/test_server_side_tp.py` e
`tests/test_smc_concepts.py`. Não confundir a coleta geral sob sentinelas com
a seleção A isolada que passou no seu ambiente registrado.

As diferenças nominais `new_failed/missing_failed/new_errors/missing_errors`
ficaram vazias contra cada baseline. Os baselines continuam com os mesmos
bytes; o leitor aceita cabeçalhos `ERROR collecting` antigos e resumos modernos,
sem mudar logs para caber no parser. Isso não compara causas dos tracebacks,
não comprova ausência causal de regressões e não transforma exit 1 em sucesso.

## Benchmark e limites

Seis comandos públicos em série, tamanhos DST 10000/20000/40000 e ICT
2000/4000/8000, sempre `--workers 1 --memory-budget-mb 512`, outputs novos em
`data/research/g4-bench`. `PYTHONPATH` apontou para o guard
`C:/Users/aland/AppData/Local/Temp/opencode/historical-integration-benchmark-guard`,
cujo `sitecustomize.py` bloqueia import real MT5 e conexões de rede, herdado
por launcher e filho. Os recibos contêm comandos, wall, hashes de log/output,
fontes antes/depois e confirmação `sources_unchanged=true`.

Todos retornaram 0, completos, não vazios e `real_provider_calls=0`; um replay
por execução. Os JSONs em `docs/research/benchmarks` preservam os bytes locais.
Wall/replay/contagens/reserva e RSS estão no handoff
`docs/research/2026-12-03-historical-integration.md`. A medição DST10k de
2229.760s permanece, embora superior a 20k/40k; não houve rerun para removê-la.
Não há alegação de escala linear, SLA, RSS rigidamente imposto ou speedup.
Fases observadas se sobrepõem a execution e têm overhead de profile.

A primeira tentativa `.superpowers/...` foi corretamente recusada com
`unsafe_path`, exit 2. Log/recibo `benchmarks/dst-10000.*` foram retidos,
distintos das medições válidas `*-measured.*`. Não foi alargada a permissão.

## Preservação, recibo e revisão

O JSON `docs/research/baselines/2026-12-03-integration-sources.json` identifica
os hashes contemporâneos, a comparação com fontes herdadas e os limites.
Foram verificados 230 arquivos de evidência anteriores, o CSV anterior de
62 arquivos, 574 fontes Python herdadas intactas e duas alterações de testes,
47 paths sujos preexistentes no destino e os registros dos demais worktrees.
Não há alegação sobre todos os bytes não rastreados dos outros worktrees.

`seal_g4.py` é create-only e só deve rodar uma vez após a revisão. Ele verifica
fontes da execução final escolhida explicitamente, evidências herdadas,
destino/worktrees, JSONs/recibos/logs de benchmark; depois congela snapshots
do plano/ledger e cria CSV/recibo finais. Não executar novamente o coletor ou
seladores históricos para obter novamente resultados já disponíveis.

O relatório independente é registrado em
`2026-12-03-offline-integration-review.md`; a decisão final de cada achado e
eventual RED→GREEN são aditivos. O CSV/recibo de integração delimitam os bytes
selados, excluindo a si mesmos, a identidade de commit documental futuro e
grandes árvores locais de fixture. A decisão humana G4 continua pendente;
G5, merge e qualquer campanha/conexão real continuam bloqueados.

## Verificacao pos-revisao (aditivo; nao substitui os resultados acima)

Findings Important corrigidos e testes RED->GREEN estao registrados no ledger
`.superpowers/sdd/2026-12-03-historical-integration/progress.md` e no commit
`561f8b9`. Relatorio independente integral:
`2026-12-03-offline-integration-review.md`.

| Execucao pos-correcao | Log/recibo/XML | Resultado |
| --- | --- | --- |
| `tests/research` | `review-corrections-post-research.*` | 725 passed, 1 skipped; exit 0; fontes inalteradas |
| Regressao A | `review-corrections-post-regressions-a.*` | 35 passed; exit 0; fontes inalteradas |
| Regressao B | `review-corrections-post-regressions-b.*` | 20 passed; exit 0; fontes inalteradas |
| Projeto completo | `review-corrections-post-project.*` | **87 failed, 1931 passed, 4 skipped, 16 warnings, 6 errors; exit 1; fontes inalteradas** |

A selecao de 87 nodeids falhos foi comparada com os 87 nomes do recibo anterior;
houve igualdade nominal. Isso nao comprova igualdade de causas, ausencia de
regressoes nem projeto verde. Os 6 erros de coleta persistem nos mesmos arquivos
herdados. A selecao focada de artefatos/relatorios tambem passou: 53 testes em
298.67s. O log interrompido `review-corrections-research.log` e a tentativa de
diagnostico com timeout nao sao recibos nem resultados finais; nenhum foi usado
para fundamentar as alegacoes acima.

Os seis benchmarks anteriores mantem seu status temporal pre-correcao; nao foram
repetidos nem apresentados como evidencia de desempenho dos fontes corrigidos.
Sem alteracao do destino, worktrees adicionais, MT5, rede, treinamento ou
campanha real. Submissao G4 sem aceite humano; G5 e merge continuam bloqueados.
