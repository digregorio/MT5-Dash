# Desenho — revisão integral da consolidação de branches

**Data:** 2026-12-13  
**Estado:** aprovado pelo operador na conversa, opção 1. Documento local, ainda não commitado.

## Intenção

Reescrever `docs/superpowers/plans/2026-12-12-consolidation-cleanup.md` para que a limpeza termine com uma única fonte de verdade: pasta oficial em `integration/consolidate-features`, `main` preservada, todas as linhagens previstas mergeadas, testes/build verdes e manifesto research aprovado sobre o HEAD final.

## Estado e motivação

A revisão anterior do plano cobria ADR-019, migrations 17+18, D1a/D1b–D5 e conflitos de merge, mas não cobria a feature `fix/research-baseline-signature` nem os manifestos research ignorados por `*.json`. A integração observada permanece em `c4f1161`; a feature research contém `40a189c` e ainda não está mergeada. O gate global atual tem 42 failed + 3 errors, todos associados a `tests/backtest/test_backtest_economics_policy.py` ausente da clausura, portanto nenhuma consolidação pode ser apresentada como pronta.

## Abordagens

1. **Reescrita integral — escolhida.** Preserva decisões válidas e histórico resumido, mas reorganiza o fluxo para incluir research, artefatos ignorados e reaprovação no HEAD final.
2. **Adendo — rejeitada.** Manteria instruções contraditórias e bases antigas dispersas pelo documento.
3. **Adiar — rejeitada.** Deixaria o plano vigente incorreto durante o trabalho que já precisa ser coordenado.

## Fluxo aprovado

1. Inventário e backup de branches, worktrees, árvores sujas e artefatos ignorados.
2. Conclusão da feature research em sua própria branch, com gates verdes e aprovação explícita; merge na integração somente depois disso.
3. Decisões do operador D1a/D1b–D5 e commit da governança.
4. Remedição de conflitos e merge de `fix/api-zombie-consolidated` na integração.
5. Regeneração do manifesto research sobre o HEAD final, testes research/global e nova aprovação/assinatura separada.
6. Checkout da pasta oficial somente após ancestralidade e gates; destino das branches e reconciliação do STATUS.

## Restrições

- ADR-019 e AGENTS.md são a norma; ADR-017=G2 e ADR-018=DST permanecem preservadas.
- Nenhum commit/push/merge/checkout/remoção ocorre pela reescrita documental; execução futura exige autorizações específicas.
- Nunca `git add -A`; preservar alterações de terceiros e histórico por addendos/resumos, sem reescrita de commits.
- Não iniciar MT5, providers, automações, ordens ou stack para validar o plano.
- Pytest usa `-m "not live_provider"`; nenhuma falha atual vira baseline aceita.
- Arquivos ignorados não estão no bundle Git: inventariar, preservar e impedir manifesto stale antes de checkout ou remoção de worktree.
- Aprovação research anterior não é herdada por outro HEAD. O manifesto final exige HEAD limpo, hashes/contagens recalculados, suíte verde e aprovação humana separada.
- A limpeza não analisa estratégia/indicador; AEI só se esse escopo mudar.

## Fora de escopo

Feature nova, promoção de `main`, ativação de DST, reinício da stack, execução live, apagar `main`, rebase/squash ou aceite operacional.

## Liberdade do executor

Resolver conflitos somente depois de inventário e decisões, com listas remediadas e evidência. Pequenas escolhas de redação/comandos podem ser ajustadas pelo executor; mudanças de decisão, publicação ou destino destrutivo voltam ao operador.
