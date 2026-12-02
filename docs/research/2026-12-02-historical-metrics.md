# Pesquisa histórica offline — etapa 10: métricas normalizadas

Data: 2 de dezembro de 2026. **Estado técnico: implementação, correção I1 e
verificação integral pós-correção concluídas.** O estado de transporte e integração
é registrado separadamente em
[registro de integração](evidence/2026-12-02-offline-metrics-integration.md).
Não é aprovação humana G2/G3 nem autorização das etapas 11–14.

## Escopo e commits

Autoridades: [spec, §12](../superpowers/specs/2026-12-01-historical-research-design.md),
[Task 10 original](../superpowers/plans/2026-12-01-historical-research.md) e
[adendo de execução](../superpowers/plans/2026-12-02-historical-metrics.md).
O usuário confirmou escopo e integração em `feature/drex-integration-and-fixes`.
Base deste lote: `f7034bcb5c0da20e4829cda56fe7cd1835962b56`.

| Entrega | Commit |
| --- | --- |
| Agregador puro e 50 testes iniciais | `d0b4ad25a9736002975bfc248e2c57a86cb0c722` |
| Manifesto aditivo de 570 fontes | `10120c821b7e1575556ad9efd9db6367620c08e9` |
| Correção material I1 e 21 regressões adicionais | `0c960fb99175eb51c04172e4866f1de2b43153f8` |

Apenas `services/research/metrics.py` e `tests/research/test_metrics.py` são
fontes Python novas neste lote. Motores, contratos, custos, runner, configuração,
treinamento, persistência, execução e backtests legados permanecem inalterados.
O [manifesto aditivo](baselines/2026-12-02-offline-metrics.json) preserva os
manifestos anteriores; não substitui G0 nem concede aprovação humana.

## Contrato e interpretação

```python
summarize(records: Sequence[CostedTrade], *, group_by: tuple[str, ...]) -> MetricsReport
```

- `strategy`, `variant_id`, `scenario` e `path` são dimensões obrigatórias.
  `by_symbol` sempre conserva fonte, símbolo do broker e timeframe.
- Oportunidades, entradas, estados nativos e normalizados, amostra elegível,
  abertas, não entradas e censura continuam visíveis. Apenas fechadas elegíveis
  formam o denominador de desempenho.
- Expectancy, total R, win rate, payoff, profit factor e drawdown são recalculados
  dos registros normalizados, não de buckets nativos. A fixture `[2,-1,0]`
  produz expectancy `1/3`, win rate `1/3`, PF/payoff `2`, total R e DD `1`.
- Uma observação ausente bloqueia as métricas da coorte inteira na respectiva
  base bruta/líquida; não há média seletiva dos sobreviventes. JSON usa `null`
  e motivos explícitos para divisões indefinidas, ausência e overflow.
- Cobertura líquida exige custo e líquido finitos, custo não negativo, regra
  `entry_locked` do cenário correto, identidades/proveniência não vazias e
  `gross_r - cost_r` consistente com `net_r`. A tolerância é quatro vezes a soma
  dos ULPs dos três operandos; frações exatas evitam overflow intermediário.
  Isso valida coerência básica, não autentica criptograficamente a proveniência
  nem reexecuta o motor de custos.
- Curvas são de R por trade, ordenadas por saída UTC e record ID, não carteiras
  financiadas. Saídas intervalares usam limite superior com rótulo aproximado;
  saída desconhecida impede DD completo. Durações conservam limites e incerteza.
- Um intervalo de entrada que cruza o Ano Novo não recebe ano adivinhado.
  Metadados ausentes ficam `unknown`, sem heurísticas de aliases.
- Multissérie só aparece como `pooled_trade_diagnostic`: sem curva de carteira
  nem contagem de instrumentos independentes. Caminhos/cenários alternativos
  não dobram a amostra de um mesmo experimento.
- API descritiva de registros: não reconstrói jobs ausentes, não propaga um
  `QualityIndex` que não recebeu e não aprova qualidade, holdout ou classificação.

## Revisão única e passagem material

Uma revisão independente cobriu `f7034bc..10120c8`: nenhum Critical, um Important
I1 e um Minor. O parecer original **With fixes** é preservado sem reescrita
pós-correção na [revisão integral](evidence/2026-12-02-offline-metrics-independent-review.md).
Uma recomendação adicional de auditabilidade foi registrada como Minor adiado.
Não houve re-review; os testes e a verificação do executor cobrem a correção.

I1: líquido fabricado `200.0` ou evidência vazia recebiam `complete=True`, assim
como o líquido genuíno `1.95`. O consumidor agora bloqueia a coorte líquida
inteira com motivos explícitos. Contratos e produtor de custos não mudaram.

| Evidência preservada | Resultado observado |
| --- | --- |
| Baseline focado inicial | 60 passed, 1 skipped, exit 0 |
| RED inicial final, API ausente | 50 failed, exit 1 |
| GREEN inicial, métricas/contratos/custos | 110 passed, 1 skipped, exit 0 |
| Pesquisa integral pré-correção, `10120c8` | 465 passed, 1 skipped, exit 0; 1987.42s |
| RED I1 temporário e permanente | cada um: 20 failed, 1 passed, exit 1 |
| GREEN focado I1, `0c960fb` | 131 passed, 1 skipped, exit 0; 3.14s |
| Pesquisa integral pós-correção, `0c960fb` | 486 passed, 1 skipped, exit 0; 1697.83s |
| Projeto integral pós-correção, `0c960fb` | 87 failed, 1692 passed, 4 skipped, 11 warnings, 6 errors, exit 1; 2496.60s |

Os 71 casos permanentes de métricas incluem coortes mistas, pooling, roundtrip
JSON, escalas extremas e tolerância de um ULP. A pesquisa pré-correção não
substitui o gate final das fontes corrigidas.

## Verificação integral e integração

As execuções finais usam o launcher offline herdado, sem alterar as sentinelas:

```text
py -3.14 -B .superpowers/sdd/2026-12-02-historical-offline-7-9/spawn_offline_pytest.py tests/research -q
py -3.14 -B .superpowers/sdd/2026-12-02-historical-offline-7-9/spawn_offline_pytest.py -q --continue-on-collection-errors
```

Pesquisa e projeto geral pós-correção concluíram sobre `0c960fb`, com HEAD
inalterado antes/depois das execuções. O comparador terminou com exit 0:
**87 testes falhos e seis arquivos com erro de coleta nominalmente idênticos**
aos baselines original, 7A e 7–9, sem adições ou resoluções. Os deltas de passed
são +486, +190 e +71, respectivamente. Igualdade nominal não prova identidade
causal nem ausência de toda regressão. **A suíte geral permanece vermelha.**
O [inventário completo](evidence/2026-12-02-offline-metrics-verification.md)
publica os nomes, contagens, hashes e limites; não foi necessário repetir runs.

O checkout local do destino contém 46 caminhos alterados ou não rastreados.
Foi inventariado e permanecerá no HEAD `15bb796614e10c74b12a97e7f1a5bbcef58a29df`,
sem stash, reset, checkout ou sobrescrita. O destino remoto observado é ancestral
da pesquisa; a estratégia autorizada é push da pesquisa e fast-forward remoto
do destino, após os gates. O registro de integração separa preflight, comandos
de transporte e hashes efetivamente observados. Dry-run não é push realizado.
Não há force-push.

## Decisões do executor e custo se estiverem erradas

Lista exaustiva das 16 linhas `Ruling:` do ledger, na ordem registrada:

1. **Relatório só descritivo de registros:** assinatura não recebe RunResult ou
   QualityIndex. **Custo:** integração quality-aware precisa de tarefa própria.
2. **Metadados ausentes ficam unknown e séries conservam identidade:** não há
   mapa congelado de aliases/classes. **Custo:** coortes ficam desconhecidas até
   receber metadados explícitos.
3. **Fast-forward remoto preserva checkout local sujo:** evita sobrescrever 46
   caminhos. **Custo:** usuário terá de reconciliar o checkout local depois.
4. **Preservar workspace de evidências em vez de apagar scratch:** prevalece a
   preservação explícita. **Custo:** espaço em disco retido até arquivamento.
5. **Não corrigir legados nem bloquear só por inventário nominal inalterado:**
   escopo exclui remediação incidental. **Custo:** falhas legadas permanecem;
   qualquer falha nominal nova exige investigação antes de integrar.
6. **Não reconstruir jobs nem propagar QualityIndex em summarize:** índice
   completo não recebido. **Custo:** consumidor futuro precisa integrar isso.
7. **Não inferir símbolos/classes/sessões por aliases:** evita fundir feeds
   incompatíveis. **Custo:** alguns grupos permanecem unknown.
8. **Não escolher instrumentos primários nem modelar carteira financiada:**
   pooling é exploratório. **Custo:** seleção primária deve ser declarada à parte.
9. **Deixar partição/purge/bootstrap/amostra/campanhas/classificação para 11+:**
   só etapa 10 autorizada. **Custo:** métricas não produzem veredito avaliativo.
10. **Não implementar publicador de run, CLI ou disclosure completo futuro:**
    entrega retorna MetricsReport. **Custo:** premissas detalhadas exigem consultar
    os CostedTrade originais; evidências de engenharia continuam publicadas aqui.
11. **Não reaceitar 7–9, paridade de motores ou fidelidade histórica de custos:**
    revisão começa no handoff fechado. **Custo:** limites das evidências anteriores
    continuam válidos e não são ampliados por esta revisão.
12. **Não validar genericamente entradas mal tipadas/ilimitadas:** API consome
    registros normalizados tipados; contradições semânticas I1 foram tratadas.
    **Custo:** ingestão externa malformada pode exigir outro validador.
13. **Não prometer desempenho de histórico longo nem remediar geral legado:**
    sem benchmark autorizado. **Custo:** limitações de desempenho e legados persistem.
14. **Push/merge/limpeza/publicação ficam com o executor, não revisor read-only:**
    separação de responsabilidades. **Custo:** revisor não atesta estado remoto;
    executor precisa verificá-lo explicitamente.
15. **Excluir aquisição/execução real, credenciais, treino, live e aprovação G2/G3:**
    autorização offline. **Custo:** nenhuma prontidão operacional é demonstrada.
16. **Preservar bytes da revisão, incluindo hard break Markdown na linha 28:**
    exceção de whitespace só nesse arquivo; demais paths têm checks normais.
    **Custo:** uma exceção estreita e documentada precisa ser mantida.

## Minors adiados e preservação

- **Novo:** espaços em `" all "`/`" * "` contornam o guard literal de paths
  reservados; adapters embutidos usam labels canônicos.
- **Novo:** resumo não retém referências compactas às regras/proveniência;
  os registros CostedTrade originais conservam a evidência.
- **Herdado:** killzone DST usa `none` quando não calculada.
- **Herdado:** identidade Unicode G1 compara JSON bruto.

Nenhum minor foi corrigido incidentalmente. O workspace
`.superpowers/sdd/2026-12-02-historical-metrics/` preserva logs, revisão,
reprodução, snapshots e comparadores. O snapshot inicial contém 1.330 arquivos
herdados; todos e os 46 caminhos do destino foram verificados após o commit I1.
Limpeza se restringe a temporários descartáveis enumerados deste trabalho;
evidências, dados, branches e worktrees alheios não serão removidos.
