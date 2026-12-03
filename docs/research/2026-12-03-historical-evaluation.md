# Pesquisa histórica offline — 11A–11C: avaliação causal

Data do lote: 3 de dezembro de 2026. **Estado: implementação e passagem material
commitadas; pesquisa integral verde e comparação nominal geral concluída.
Entrega técnica submetida a G3; aceite humano ainda pendente.**
Os resultados abaixo são execuções concluídas, não projeções de contagens.
A etapa 10 permanece concluída e não foi reaberta.

## Autorização, escopo e commits locais

Autoridades: [aceite G2](2026-12-03-historical-g2-approval.md),
[plano aceito](../superpowers/plans/2026-12-03-historical-evaluation.md) e
[spec, §§9/10/12/14](../superpowers/specs/2026-12-01-historical-research-design.md).
Branch: `research/historical-offline-g1`. BASE real da implementação:
`023168c2091d3502b27d4c8eb34f6ec17e8a8efc`.

| Entrega | Commit local |
| --- | --- |
| 11A: partição, purga e embargo | `b085d9c814c910de5fcb332abde0a71ef89d5874` |
| Manifesto aditivo inicial | `76de01f953e932b0f386f4f6086d1bd5b105d93a` |
| 11B: semanas UTC e bootstrap comum | `29c2079c5e91a51f1996886d92ba130d7d3e6aef` |
| 11C: qualidade e classificação por coorte | `3d14a1ac79417deaa651dc4b96fad54d6b7c8137` |
| Correções dos dois Important | `7b1af5372fbbfc6b23a79fc0feef753cb07e40f6` |

As seis fontes Python novas são `services/research/evaluation.py` e, em
`tests/research/`, `evaluation_fixture.py`, `test_partitions.py`,
`test_bootstrap.py`, `test_quality_scopes.py` e `test_evaluation.py`.
O manifesto aditivo tem 576 fontes e conserva os 570 hashes herdados.
Contratos, `metrics.py`, custos, runner, motores, live e backtests não foram alterados.

## Interfaces e interpretação

Cinco APIs puras: `partition_records`, `weekly_blocks`, `bootstrap_expectancy`,
`quality_for_cohort` e `evaluate`. A última recebe inventário e coortes explicitamente:

```python
evaluate(records, protocol, *, quality, cohorts)
```

- **11A:** seis partições disjuntas — `development`, `holdout`, `purged`,
  `carry_in`, `censored`, `outside` — sem reescrever estados nativos. `EventTime`
  prevalece sobre um timestamp conveniente. Identidade de observação é
  `(scenario, record_id)`; cópias exigem o mesmo `TradeRecord`.
- **11B:** grade UTC conserva semanas parciais e vazias. Toda a contribuição de
  um trade pertence à semana de entrada; intervalo que cruza segunda-feira não
  recebe semana adivinhada. Matriz única, RNG local, seed padrão `20261201`,
  2.000 reamostragens e quantis lineares. Expectancy agrega somas/contagens de
  trades, não médias de médias semanais ou de limites individuais.
- **11C:** inventário completo permanece independente dos trades sobreviventes.
  Jobs ausentes/falhos, dependências e qualidade contextual não desaparecem por
  filtro causal. Intervalos diagnósticos não certificam independência temporal.
  `missing_m5` explicitamente restrito a um path real `m5` não bloqueia `limit`;
  M5 fornecido incompleto pode bloquear ambos.
- Cenários não multiplicam denominadores nativos. Filtros apenas em `where` e
  `series_metadata`; não reduzem inventário/qualidade. Pooling exige metadados
  canônicos completos e primárias explícitas, sem escolher aliases retrospectivamente.
- Padrões: 100 fechadas elegíveis, 20 semanas não vazias e ao menos 1.900/2.000
  draws válidos. `unfavorable` exige qualidade/amostra suficientes e upper baseline
  estritamente negativo, sem requisito independente de stress.
  `favorable_conditional` exige lower estritamente positivo em baseline e stress,
  com a mesma amostra nativa. Demais casos: `inconclusive`.
- Líquidos ausentes, não finitos ou incoerentes não viram seleção de sobreviventes.
  Intermediários semanais cujo roundtrip decimal perde resíduos falham fechados
  com `numeric_precision_loss`; isso pode tornar inconclusivo um arredondamento
  que seria inofensivo, mas não permite fabricar o sinal da conclusão.
- A descrição anual usa todas as partições selecionadas e conserva `unknown`;
  a classificação pontua somente holdout. R por trade e pooling exploratório
  não são carteira financiada, rentabilidade comprovada ou autorização live.

## Revisão única e evidências já concluídas

A [revisão original integral](evidence/2026-12-03-offline-evaluation-review.md)
cobriu BASE→`3d14a1a`, somente leitura: dois Important, nenhum Critical/Minor.
Seu parecer original negativo pré-correção não foi reescrito. Não houve re-review.

1. Totais semanais arredondados podiam inverter ambas as conclusões automáticas.
   Regressões espelhadas reais cobrem perda por série e por agregação; o guard
   falha fechado sem ampliar o contrato congelado.
2. Issue em path impossível podia explicar um job parcial e depois desaparecer
   do escopo. Referências explícitas contraditórias são rejeitadas;
   issues globais em paths não anunciados não explicam o job parcial.

RED material: **9 failed, 70 deselected**. GREEN das quatro suítes novas:
**157 passed**, exit 0, 69,20s; fontes inalteradas. Pesquisa integral pós-correção:
**643 passed, 1 skipped**, exit 0, 913,71s, no mesmo HEAD `7b1af53`,
com fontes inalteradas. Projeto integral pós-correção:
**87 failed, 1849 passed, 4 skipped, 11 warnings, 6 errors**, exit 1,
1.385,12s. Antes da revisão, 11C/task-done registrou
**275 passed, 1 skipped**, exit 0, incluindo integração sintética
runner→QualityIndex→evaluate, sem MT5.

As tentativas incompletas `11c-evaluation-green` (120s) e `final-research`
(900s) estão preservadas sem recibo de conclusão; não contam como sucesso.
As execuções completas usam o launcher offline herdado, sem enfraquecer sentinelas,
sequencialmente, com logs/recibos exclusivos deste lote.

## Verificação final, comparação e preservação

As duas suítes completas terminaram sequencialmente no HEAD de fontes `7b1af53`;
não foram repetidas para a publicação. Os 87 nodeids falhos e seis arquivos com
erro de coleta são **nominalmente idênticos** aos quatro baselines preservados:

| Baseline | Diferença de passed | Novos/resolvidos: falhas e erros |
| --- | ---: | --- |
| Original | +643 | 0/0 em ambos os conjuntos |
| 7A | +347 | 0/0 em ambos os conjuntos |
| 7–9 | +228 | 0/0 em ambos os conjuntos |
| Métricas/etapa 10 | +157 | 0/0 em ambos os conjuntos |

Contra o original, skipped varia +1 e warnings −4; contra os outros três,
skipped/warnings não variam. Failed/errors não variam contra nenhum dos quatro.
**Igualdade nominal não demonstra causas iguais, ausência de toda regressão ou
suíte geral verde.** Não houve correção incidental das falhas herdadas.

A [verificação integral](evidence/2026-12-03-offline-evaluation-verification.md)
registra comandos, durações, hashes, inventário nominal completo e limites.
O [comparativo JSON](evidence/2026-12-03-offline-evaluation-comparison.json),
o [inventário SHA-256](evidence/2026-12-03-offline-evaluation-sha256.csv) e
o [recibo novo](evidence/2026-12-03-offline-evaluation-receipt.json) constituem
o pacote de fechamento deste lote, sem resselar evidências antigas.

O log geral contém byte `0x97` no offset 126604 de um trecho de traceback;
o leitor UTF-8 herdado recusou-o antes de criar o comparativo. Somente o adaptador
novo usa mapeamento byte-a-byte Latin-1 nesse arquivo exato, exigindo resumo,
nodeids e paths inventariados inteiramente ASCII. Não afirma a codificação textual
real do log; nenhum byte/hash foi alterado. Checagem própria RED **1 failed/1 passed**
→ GREEN **2 passed**; nenhuma suíte do projeto foi relançada.

Preservação verificada contra o snapshot inicial: **576 fontes**, incluindo
**570 hashes herdados**, **230 artefatos herdados**, **47 caminhos do destino**
e HEADs/branches dos demais worktrees. Destino permanece em
`15bb796614e10c74b12a97e7f1a5bbcef58a29df`. A prova cobre o inventário capturado,
não todos os bytes não rastreados de todo checkout. Os logs/recibos brutos e os
snapshots do ledger/plano permanecem no workspace local ignorado do lote;
o CSV os referencia, não os transforma em arquivos versionados ou publicados remotamente.

## Decisões do executor e custo se estiverem erradas

Lista exaustiva das 14 linhas `Ruling:` do ledger, na ordem registrada:

1. Preservar os **47 caminhos atuais** do destino, não forçar os 46 do resumo
   histórico. **Custo:** a prova começa no snapshot deste lote, não em data anterior.
2. Snapshot cobre o conteúdo inventariado do destino e HEADs/branches dos outros
   worktrees; exclui somente nosso próprio HEAD que avança. **Custo:** não certifica
   todos os bytes não rastreados dos demais checkouts.
3. Falhar fechado em intermediários semanais com perda decimal, sem ampliar schema.
   **Custo:** alguns casos numericamente inofensivos também ficam inconclusivos.
4. Autoridades herdadas de contratos/custos/métricas/runner/motores não são reabertas.
   **Custo:** defeitos herdados continuam fora deste aceite.
5. Proveniência e cronologia nativa continuam entradas de confiança herdadas.
   **Custo:** dados falsos mas formalmente válidos não são autenticados aqui.
6. Quatro minors da etapa 10 e falhas legadas permanecem adiados.
   **Custo:** limitações existentes persistem após eventual G3.
7. Descrição anual cobre todas as partições selecionadas, classificação só holdout.
   **Custo:** confundir descrição e amostra pontuada pode induzir interpretação errada.
8. Labels canônicos, aliases e prerregistro são declarações do chamador.
   **Custo:** metadados incorretos ou retrospectivos invalidam a interpretação.
9. Escala e benchmarks de campanha ficam fora deste lote.
   **Custo:** entradas grandes podem ser caras; não há promessa de desempenho.
10. Testes sintéticos não demonstram lucro, poder, execução real ou carteira financiada.
    **Custo:** tratá-los como evidência de trading seria enganoso.
11. MT5/aquisição, offsets ampliados e paridade operacional ficam fora do domínio G2.
    **Custo:** domínios históricos/operacionais não testados continuam sem suporte.
12. Registry de campanha, artefatos/CLI, 12–14, deploy e live aguardam autorização.
    **Custo:** este lote não entrega uma campanha executável completa.
13. Preservar o workspace de evidências, em vez de apagá-lo como scratch genérico.
    **Custo:** espaço ocupado até arquivamento autorizado; nenhum temporário descartável
    foi identificado para remoção.
14. Mapear somente o log geral incompatível byte-a-byte, validando ASCII nos campos
    inventariados, sem modificar o leitor herdado em disco.
    **Custo:** este comparativo não interpreta com fidelidade o texto não ASCII
    dos tracebacks; uma futura identidade não ASCII exige nova decisão explícita.

## Limites G2 e itens adiados

ICT `native_input_parity` continua diagnóstico, fidelidade histórica `unverified`.
`historical_verified` exige epochs/calendário UTC e offset zero documentado em
contexto, avaliação e cauda; demais requisitos de qualidade/custos continuam válidos.
Paridade operacional: `not_claimed`. Nenhuma ampliação para EET/EEST.

Nenhum Minor novo foi identificado na revisão. Permanecem os quatro anteriores:
paths com espaços `" all "`/`" * "` em métricas; proveniência compacta ausente no
resumo; killzone DST `none`; identidade Unicode G1 por JSON bruto.
Não foram corrigidos incidentalmente.

**Sem push/merge para 11A–11C, aquisição/campanha real, instalação/download,
credenciais, treinamento, MT5 real ou mudança live.** Outros worktrees, destino,
dados e evidências anteriores permanecem sob a obrigação de preservação.

## Pedido de aceite humano G3 e parada

**Solicita-se aceite de G3 para 11A–11C nos limites documentados**, com pesquisa
verde, falhas gerais herdadas nominalmente preservadas e as duas correções materiais
verificadas pelo executor após uma revisão independente. Não houve segunda revisão.
Aceite não é inferido de testes, de G2 nem da autorização da sequência.
Nenhum push/merge foi realizado para este lote. As etapas 12–14, G5,
campanhas/aquisição e qualquer integração aguardam autorização posterior explícita.
