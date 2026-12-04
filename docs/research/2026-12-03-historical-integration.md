# G4 — integração histórica offline, tarefas 12–14

## Escopo e estado

Submissão técnica de G4, **não aceite humano de G4** e **não autorização G5**.
O aceite G3 e a autorização de push/implementação foram registrados aditivamente
no plano `docs/superpowers/plans/2026-12-03-historical-integration.md`.
Recibos anteriores mantêm seu estado original no instante da captura.

- Tarefa 12: campanhas/protocolo imutáveis, tentativas anteriores ao replay,
  checkpoints verificados, publicação atômica e relatório regenerável.
- Tarefa 13: CLI `acquire/audit/freeze/run/report`, configuração TOML estrita,
  launcher atestado e exemplos ilustrativos não aprovados para campanha.
- Tarefa 14: E2E fake-provider não vazio, DST e ambos os modos ICT, duas
  identidades/M15/M5/revisão, retomada, terceiro adaptador e benchmark real fixture-only.
- Sem merge, force-push, dependências instaladas, conexão MT5, download histórico,
  campanha real, treino ou alteração de motores/runner/métricas/avaliação.

Os artefatos de comparação, preservação e medições desta submissão estão em
`docs/research/evidence/2026-12-03-offline-integration-*.json`,
`docs/research/baselines/2026-12-03-integration-sources.json` e
`docs/research/benchmarks/2026-12-03-*.json`. A revisão independente e o recibo
de fechamento são registrados separadamente ao término da revisão.

## Verificação registrada

| Verificação | Resultado observado |
| --- | --- |
| Tarefa 12, artefatos/relatórios | 17 passed in 737.63s |
| Tarefa 13, CLI | 15 passed in 165.04s |
| Pesquisa, execução dedicada | 683 passed, 1 skipped in 3318.81s |
| Regressões originais, seleção A | 35 passed in 20.77s |
| Regressões originais, seleção B | 20 passed in 20.49s |
| Concorrência, launcher offline herdado | RED 1 failed in 13.53s → GREEN 1 passed in 46.81s |
| Projeto completo, execução final | **87 failed, 1889 passed, 4 skipped, 13 warnings, 6 errors in 3475.88s** |
| Pesquisa dentro do XML dessa execução | 683 passed, 1 skipped, zero failures/errors |

O processo geral retornou **1**, não verde. Os 87 nodeids e seis arquivos com
erro de coleta coincidem nominalmente com cinco baselines preservados: inicial,
clock ICT, tarefas 7–9, métricas e avaliação. A comparação JSON contém os nomes
completos e os hashes dos logs. Igualdade nominal **não demonstra equivalência
causal** das falhas, ausência absoluta de regressões ou sucesso geral do projeto.
Não foram corrigidos testes legados incidentalmente.

A primeira execução geral (88 failed/1888 passed/6 errors) permanece preservada.
A falha adicional foi reproduzida: os filhos do teste novo de publicação não
herdavam o bootstrap in-process do launcher. O teste agora instala proveniência
antes dos imports locais; nenhuma barreira de produção foi relaxada. O teste
negativo de preload, por sua vez, remove o atestador herdado do PYTHONPATH para
testar realmente código carregado antes da atestação. O manifesto sintético
compartilhado declara o novo benchmark. As fontes ficaram inalteradas durante
a execução geral final e durante cada benchmark medido.

## Medições sintéticas sequenciais

Windows/Python 3.14, seed 20261201, workers=1, orçamento estimado 512 MiB.
Um replay contínuo por execução, com contexto de 420 barras e cauda de 12;
sem reiniciar a cronologia ou fabricar trades. Contagens `records` incluem
cenários alternativos e **não representam amostras independentes adicionais**.

| Estratégia | Barras | Wall do processo (s) | Replay (s) | Records | Fechadas baseline | Reserva estimada (bytes) | Pico RSS processo (bytes) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| DST | 10000 | 2229.760 | 8.006 | 204 | 101 | 30625792 | 79847424 |
| DST | 20000 | 629.123 | 14.838 | 408 | 203 | 43425792 | 88281088 |
| DST | 40000 | 841.726 | 23.523 | 828 | 413 | 69025792 | 104460288 |
| ICT | 2000 | 328.082 | 54.625 | 12 | 3 | 20385792 | 78364672 |
| ICT | 4000 | 423.053 | 116.115 | 24 | 6 | 22945792 | 80015360 |
| ICT | 8000 | 623.922 | 248.314 | 52 | 13 | 28065792 | 84439040 |

Todos os seis resultados são completos, não vazios e com zero chamadas reais.
As sentinelas MT5/rede foram herdadas pelo launcher público e seu filho.
JSONs originais foram copiados byte a byte; os recibos identificam comando,
wall, hashes das fontes e do resultado. Os arquivos locais `data/research/g4-bench`
e suas árvores irmãs `*-fixture` permanecem para inspeção, não são feed real.

**Outlier preservado:** DST 10k demorou mais que 20k e 40k. Não se repetiu a
medição para ocultá-lo nem se atribuiu uma causa sem evidência. O wall inclui
attestation, filesystem, verificações/publicação e instrumentação, não somente
replay. Não há suporte para afirmar escala linear do fluxo completo ou SLA.
ICT 2k→4k→8k teve replay 54.625→116.115→248.314s; isso não autoriza extrapolação
para anos/múltiplos instrumentos. Próxima otimização exige proposta separada e
paridade demonstrada, sem alterar regras nem dividir ingenuamente a série.

`seconds.execution` engloba publicação e se sobrepõe às fases de leitura,
replay, custos e relatório; essas fases não são parcelas aditivas exclusivas.
Custos/relatório usam `sys.setprofile` sobre código-objetos originais e incluem
overhead de observação. Pico RSS é high-water do processo inteiro, incluindo
imports/construção de fixture, não delta do job nem limite imposto. Todas as
reservas estimadas ficaram abaixo de 512 MiB; não existe garantia contra OOM.
O benchmark recusa workers diferentes de 1 e não mede speedup paralelo.

A tentativa anterior com destino `.superpowers/...` foi recusada com
`benchmark: unsafe_path`, código 2, sem medição bem-sucedida. Log/recibo foram
preservados; os seis resultados válidos usam recibos `*-measured` e destino
permitido `data/research`. Não foi relaxada a proteção de paths.

## Preservação e decisões

O coletor aditivo verificou 230 evidências herdadas, o inventário anterior de
62 arquivos, 574 das 576 fontes Python anteriores byte a byte, os 47 paths
preexistentes do destino e os registros dos demais worktrees. As duas fontes
anteriores alteradas são somente `tests/research/runner_fixture.py` (manifesto
sintético) e `tests/research/test_fingerprints.py` (isolamento do filho negativo).
Fontes de produção herdadas, etapa 10 e lotes anteriores permanecem intactos.
O destino continua no HEAD `15bb796614e10c74b12a97e7f1a5bbcef58a29df`.
Não se alega inventário de todos os bytes não rastreados dos outros worktrees.

Decisões deste lote e custos se estiverem erradas:

1. Testes de fingerprint usam processo novo com proveniência e `--assert=plain`;
   não atestam imports retrospectivamente. Custo: setup específico do harness.
2. CLI pública lança filho limpo porque `services/__init__.py` pode preceder o
   entrypoint. Custo: startup/memória adicionais.
3. Parciais são imutáveis em `partials/<id>/<ordinal>`, separados do resultado
   final `runs/<id>`. Custo: consumidores precisam seguir ArtifactPaths retornado.
4. Benchmark atribui fases via profile em workers=1 sem alterar motores.
   Custo: overhead e ausência de conclusão sobre paralelismo.
5. A suíte geral vermelha é reportada integralmente e comparada por nomes, sem
   conserto incidental do legado. Custo: permanece risco fora da cobertura offline;
   comparação nominal não exclui regressões causais.
6. Evidências/workspace desta execução serão retidos, como exige a preservação
   autorizada, em vez de apagados pelo procedimento genérico do skill.
   Custo: ocupação local; inventário final limita os bytes efetivamente selados.

Os quatro minors anteriores continuam adiados: paths `" all "`/`" * "` em métricas,
proveniência compacta, killzone DST none e identidade Unicode G1 por JSON bruto.
Esta submissão não transforma esses adiamentos em correções.

## Fronteira de uso

Resultados são R descritivo, nunca equity de carteira. `gross_only` bloqueia
classificação histórica. Amostra pequena/qualidade insuficiente continuam
`inconclusive`; não reduzir mínimos estatísticos para obter sinal.
`historical_verified` só cobre UTC/calendário UTC/offset zero evidenciado;
`native_input_parity` permanece fidelidade `unverified`, e paridade operacional
é `not_claimed`. Fixture não valida feed, slippage, fills ou independência.

**Parar em G4.** Antes de qualquer initialize/download/campanha, G5 exige exceção
arquitetural formal, terminal/data directory exclusivos e provisionados antes da
conexão, além de aprovação explícita de fonte/universo/datas/relógios/calendário,
custos/splits/baseline e orçamento. Nem push nem aceite offline substituem G5.

## Correcao apos revisao independente (aditivo)

A revisao independente do intervalo original `a732c6b..8e04324` foi registrada
sem alteracao dos resultados historicos. Tres findings Important foram corrigidos
em `561f8b9`, cada um com regressao RED->GREEN:

1. `research_path` agora rejeita componentes Win32 com ponto/espaco final,
Alternate Data Streams e nomes protegidos, verificando antes e depois de resolver.
Os 21 testes de aliases/path passaram; nenhum arquivo operacional real foi usado.
2. A verificacao de chaves sensiveis separa camelCase/pontuacao, e a validacao
de `requirements`/implementacao do adaptador acontece antes de criar tentativa,
sem deslocar o registro `started` para depois do replay. Chaves invalidas nao
criam raiz/campanha; o fluxo de tentativa antes do replay permanece.
3. `read_bundle` expoe `job_diagnostics` separado; publicacao e regeneracao
incluem contadores e clock assessment nos parciais, mantendo `run.jobs` vazio e
suprimindo artefatos/valores de trades e metricas.

Verificacao pos-correcao, sob novas fontes, logs e recibos em
`.superpowers/sdd/2026-12-03-historical-integration/review-corrections-post-*`:

| Verificacao | Resultado observado |
| --- | --- |
| Artefatos/relatorios focados | 53 passed in 298.67s |
| Pesquisa completa | 725 passed, 1 skipped in 1586.81s |
| Regressoes A | 35 passed in 15.73s |
| Regressoes B | 20 passed in 14.90s |
| Projeto completo | **87 failed, 1931 passed, 4 skipped, 16 warnings, 6 collection errors in 3406.70s; exit 1** |

O projeto continua vermelho. Os 87 failed nodeids sao nominalmente os mesmos
do recibo anterior; isso nao demonstra equivalencia causal. A suite de pesquisa
passou. Os seis erros de coleta e falhas de legado permanecem fora deste lote.
As fontes Python comparadas ficaram inalteradas durante cada execucao pos-fix.

Os seis benchmarks historicos nao foram repetidos: seus tempos/artefatos foram
medidos antes das correcoes e continuam rotulados como tal, nao como medicao
pos-fix. A correcao nao amplia afirmacoes de escala, operacao real, feed,
lucratividade, fidelidade live ou memoria. Findings menores foram adiados:
path ICT ilustrativo impossivel e quatro minors herdados listados na revisao.
As limitacoes e rulings completos estao no relatorio independente e no ledger.

G4 e somente submetido; aceite humano permanece pendente. Sem merge, sem
force-push, sem campanha/aquisicao real e sem autorizacao G5.

## Nota aditiva — 2026-12-04

O aceite humano de G4 foi registrado para esta integração histórica. Esse aceite
é somente um pré-requisito documental: não concede aprovação operacional G5,
autenticidade de referências, autorização para conexão/download, nem valida
provisionamento ou identidade runtime. A preparação offline G5 também não concede
essa autorização; qualquer aquisição ou campanha real permanece sujeita a uma
decisão G5 separada.
