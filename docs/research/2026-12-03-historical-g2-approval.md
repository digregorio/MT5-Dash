# Pesquisa histórica offline — aceite humano de G2

**Data do aceite:** 3 de dezembro de 2026.

## Decisão recebida

O usuário aprovou expressamente na conversa:

> aprovo G2 com DST + os dois modos ICT restritos e essa sequência até a apresentação de G3

Este registro é aditivo. Não altera o estado que constava nos documentos,
revisões, manifestos ou recibos publicados antes desta aprovação.

## Domínio aprovado

- **DST:** domínio offline e limites de paridade já entregues.
- **ICT `native_input_parity`:** paridade com a função nativa sob a mesma
  entrada/configuração; fidelidade histórica continua `unverified`. É modo
  diagnóstico, não fundamento suficiente para classificação histórica automática.
- **ICT `historical_verified`:** domínio restrito a epochs UTC e calendário UTC,
  com offset zero documentado em todo contexto, avaliação e cauda. Continuam
  necessários os demais requisitos de cobertura, custos e causalidade.
- A paridade operacional continua `not_claimed`. O aceite não certifica um feed
  real nem amplia ICT para feeds EET/EEST ou offsets históricos não suportados.

As autoridades técnicas preservadas são o
[desenho original](../superpowers/specs/2026-12-01-historical-research-design.md),
o [handoff de relógio ICT](2026-12-02-historical-offline-ict-clock.md),
o [handoff 7–9](2026-12-02-historical-offline-7-9.md) e o
[handoff da etapa 10](2026-12-02-historical-metrics.md).

## Sequência e limites

A sequência autorizada é preparar/revisar o plano, executar **11A–11C** inline
com TDD e revisão independente, verificar a entrega e **apresentar G3 ao usuário**.
O plano correspondente está em
[`2026-12-03-historical-evaluation.md`](../superpowers/plans/2026-12-03-historical-evaluation.md).
A implementação aguarda a revisão desse plano, conforme o método de planejamento
adotado. G3 continua pendente de aceite humano posterior; não é aprovado por este
registro, pela implementação ou por testes verdes.

As etapas **12–14** não pertencem a este lote. Não há autorização nova de
push/merge, aquisição/campanha real, conexão MT5, instalação/download, treinamento,
mudança live, uso de credenciais ou relaxamento das sentinelas offline. G5
permanece separado e bloqueado pelos requisitos próprios.

## Ponto de retomada

- Branch de trabalho: `research/historical-offline-g1`.
- HEAD observado na preparação deste registro:
  `2eebab8c68dec63af739c8743fda94bb0a6c2f1b`.
- A etapa 10 está concluída e não é reaberta. Sua integração remota anterior
  não concede autorização de integração para 11A–11C.
- O checkout local sujo do destino, outros worktrees, motores, contratos,
  backtests, dados e evidências anteriores devem permanecer preservados.

Este é um registro de autorização e limites, não evidência de implementação,
execução de testes, descoberta de edge ou prontidão operacional.

## Revisão posterior do plano

Em 3 de dezembro de 2026, o usuário respondeu **“sim”** à pergunta se o plano
salvo captura o que deseja. A espera documental acima fica satisfeita por esse
aceite: iniciar 11A–11C conforme o plano, inline/TDD e com uma revisão independente.
Não se ampliam o domínio, os limites de integração ou a exigência de aceite de G3.
