# ICT Clock Policy Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Entregar somente a tarefa 7A: política de relógio ICT offline com dois modos restritos e oráculo temporal independente.

**Architecture:** Acrescentar `ICTClockPolicy` ao módulo temporal de pesquisa, sem modificar os contratos ou helpers existentes. Converter somente UTC ↔ UTC-naive e resolver offsets por schedule congelado. Os testes comparam helpers nativos ao esperado calculado independentemente; igualdade não certifica replay, operação ou feed real.

**Tech Stack:** Python 3.14 instalado, stdlib (`datetime`, `dataclasses`, `zoneinfo`, `hashlib`, `importlib.metadata`) e pytest existente; nenhuma dependência nova.

**Spec:** `docs/superpowers/specs/2026-12-02-ict-clock-policy-design.md`, aprovado nesta conversa. Desenho original §8 e plano original tarefa 7A permanecem referências.

## Global Constraints

- Base observada `d783bd5afcf740a78c3ed4b2daef3033775d4277`; usar o worktree isolado e branch existentes, sem reset, limpeza, push ou merge.
- Alterações de produto: somente `services/research/clock.py` e novo `tests/research/test_clock.py`. Não modificar contratos, motor ou live; parar antes de ampliar esse escopo.
- Dois modos: `native_input_parity` e `historical_verified`. Ponte UTC-naive sem deslocamento e sem fallback entre modos.
- Modo histórico: feed/calendário UTC e offset zero documentado em todo contexto+avaliação+cauda; demais casos `unsupported_clock`.
- Paridade nativa `not_tested` nesta unidade; operacional `not_claimed`. Evidência sintética não certifica feed real.
- Sem instalações/downloads, MT5 real, rede de produto, campanhas, tarefas 7B–7C/8+, aprovação G2 ou correções legadas/minors incidentais.
- Usar `.superpowers/sdd/2026-12-01-historical-research/offline_pytest.py`; preservar recibos/evidências G1 e DST. Não repetir suas revisões ou a suíte geral encerrada apenas para recuperar contexto.

## Review Focus

1. Schedule com lacuna, sobreposição ou cobertura apenas da avaliação: recusar todo intervalo solicitado, inclusive contexto/cauda — `test_clock_rejects_incomplete_or_ambiguous_schedule`.
2. Uso das conversões sem `validate()` prévio: não contornar recusa de epoch/domínio ou inventar offset fora da cobertura — `test_clock_conversion_cannot_bypass_domain_validation`.
3. Tipos silenciosamente coercíveis, datetime aware/subsegundo ou epoch negativo: rejeitar entradas indevidas e preservar UTC válido sem timezone local — `test_clock_bridge_is_strict_and_host_independent`.
4. Mudança de offset em mercado 24/7: manter todos os instantes UTC distintos e ordered, incluindo fronteiras semiabertas — `test_native_mode_keeps_247_transition_bars`.
5. Host sem recurso New York ou com esperado derivado do próprio motor: bloquear ambiente se faltar timezone e manter o oráculo independente, com recurso identificado — `test_clock_oracle_distinguishes_three_claims`.

## Arquivos e responsabilidades

- Modificar `services/research/clock.py`: política e validação temporal; preservar funções existentes.
- Criar `tests/research/test_clock.py`: fixtures sintéticas, expected independente, testes de domínio/ponte/transições/helpers nativos.
- Criar registros novos de 7A em `.superpowers/sdd/2026-12-02-ict-clock-policy/` e handoff `docs/research/2026-12-02-historical-offline-ict-clock.md`; manter o workspace/ledger anterior somente leitura (decisão de preservação registrada no ledger próprio).
- Preservar fontes/evidências anteriores; commits com paths explícitos, nunca `git add .`.

### Task 7A: Política temporal e oráculo independente

**Interfaces:**
- Consumes: `ClockProfile`, `CalendarProfile`, `ICTClockMode`, `TimeRange`, `ClockAssessment`, `ResearchError` de `services/research/contracts.py`.
- Produces: `ICTClockPolicy(profile: ClockProfile, mode: ICTClockMode, *, calendar: CalendarProfile)`; `validate(interval: TimeRange) -> ClockAssessment`; `to_engine(utc: int) -> datetime`; `from_engine(value: datetime) -> int`; `offset_for_engine(value: datetime) -> float`.
- Decisão do agente: assessment recusado mantém `native_parity='not_tested'`, `operational_parity='not_claimed'`, `historical_fidelity='unsupported'`, com `evidence['code']='unsupported_clock'` e motivo explícito. Conversão recusada levanta `ResearchError('unsupported_clock', ...)`; não fabrica datetime/offset.
- Decisão do agente: declaração canônica `source_epoch_basis='UTC'`, evidências não vazias e recurso temporal identificado são necessários. `historical_verified` exige também `calendar.timezone='UTC'` e evidência de calendário. O modo nativo pode usar calendário declarado não UTC, mas nunca recebe fidelidade `pass`.
- Decisão do agente: entradas temporais são segundos inteiros reais (não bool/float) e datetime UTC-naive em segundos exatos; contrato indevido produz `ResearchError` explícito, sem coerção. Schedule usa intervalos semiabertos, offsets inteiros, ordenação determinística e rejeição de sobreposições. Não inferir limites ou preencher lacunas.

- [x] **Step 1: Escrever os testes RED em `tests/research/test_clock.py`.** Cobrir os cinco Review Focus, `test_historical_mode_rejects_nonzero_offset`, evidência UTC ausente nos dois modos, calendário não UTC no histórico, evidência vazia, igualdade UTC/zero e divergência fixa +2 para killzones/referências. O oráculo converte instantes individuais por `ZoneInfo('America/New_York')`; expected de dias/semanas é agrupado por calendário declarado, sem chamar helper do motor. Comparar somente o resultado observado aos helpers nativos; não importar replay/store/runtime. Testar março `2026-03-27` a `2026-03-31` e outubro `2026-10-23` a `2026-10-27`, com transições explícitas e todas as barras M15. Verificar `native_parity='not_tested'` e `operational_parity='not_claimed'` em todos os assessments.

  Fixture `utc_zero_policy`: modo histórico, feed/calendário UTC documentados, recurso identificado e um período de offset zero cobrindo `[0,86400)`. Fixar também este contrato básico:
  ```python
  def test_clock_utc_zero_contract(utc_zero_policy):
      assessment = utc_zero_policy.validate(TimeRange(0, 86400))
      assert assessment.native_parity == 'not_tested'
      assert assessment.operational_parity == 'not_claimed'
      assert assessment.historical_fidelity == 'pass'
      assert utc_zero_policy.to_engine(0) == datetime(1970, 1, 1)
      assert utc_zero_policy.from_engine(datetime(1970, 1, 1)) == 0
      assert utc_zero_policy.offset_for_engine(datetime(1970, 1, 1)) == 0.0
  ```

- [x] **Step 2: Executar RED e preservar log novo.** Run: `py -3.14 -B .superpowers/sdd/2026-12-01-historical-research/offline_pytest.py tests/research/test_clock.py -q`. Expected: erro de importação por `ICTClockPolicy` ausente. Falta de timezone, se detectada posteriormente, é bloqueio de ambiente, não resultado positivo.

- [x] **Step 3: Implementar política em `services/research/clock.py`.** Usar estado imutável e schedule congelado; ponte por aritmética UTC sem timezone local. Validar cobertura contínua de todo intervalo, evidências e domínio por modo. Métodos de conversão verificam o domínio no instante sem depender de uma chamada anterior a `validate()`. Assessments preservam intervalo, IDs de perfil/calendário, schedule e evidências; modo nativo registra `historical_clock_approximation` e propagação conservadora ao job. Não importar módulos operacionais nem mudar comportamento nativo.

- [x] **Step 4: Executar GREEN e regressões pertinentes.** Repetir comando de Step 2 e depois `py -3.14 -B .superpowers/sdd/2026-12-01-historical-research/offline_pytest.py tests/research -q`; expected: testes novos e research passam, admitindo somente o skip preexistente de privilégio de symlink no Windows. Registrar saída/código completos e recurso/versionamento/hash de timezone. Usar a mesma seleção futura nos ajustes necessários, sem alterar evidências encerradas. Não alegar suíte geral verde nem executar replay ICT (7B).

- [x] **Step 5: Verificar diff, commit restrito e handoff.** Conferir ausência de alterações nas 522 fontes originais e evidências herdadas; `git diff --check` sem erros. Commit de produto: `git add services/research/clock.py tests/research/test_clock.py`, `git commit -m "feat(research): delimit ICT clock claims and supported domain"`. Registrar resultados, decisões/custos, limitações e commits no handoff novo; preservar ledger/recibos antigos. Uma revisão nova, se escolhida no método de execução, será exclusiva de 7A, sem reabrir DST/G1. Concluir com status Git e read-back documental, sem iniciar 7B–7C ou aprovar G2.

**Resultado registrado:** produto inicial `cd823de`, correções locais `bab2ece`;
RED observado antes de produto; pós-correção 103 testes focados passam e
research tem 296 passed, 1 skipped. A única revisão 7A recebeu With fixes,
dois Important resolvidos em uma passagem TDD, sem re-review ou Minor novo.
Uma execução geral pós-correção: 87 failed, 1502 passed, 4 skipped,
11 warnings, 6 erros de coleta; mesmas identidades de falhas/erros dos quatro
inventários anteriores, sem alegar suíte verde ou correção global.
Handoff e comparação final têm paths novos; workspace e recibos anteriores
preservados. **7B–7C e G2 continuam fora da autorização.**

Exceção de verificação registrada no fechamento: o check padrão do diff
staged encontrou somente dois espaços de quebra Markdown na linha 38 da
revisão integral. Preservar a resposta exata e seu hash tem prioridade sobre
remover essa quebra. Os outros quatro documentos passam no check padrão;
nessa revisão o verificador confere hash integral, exceção literal e os demais
tipos de whitespace. O recibo inicial é retido, superado pelo recibo final.

## Autorrevisão do plano

Contrato, domínio, oráculo, timezone indisponível, transições, preservação, testes offline e parada estão mapeados à tarefa única. Os cinco Review Focus possuem testes nomeados em Step 1. As decisões adicionais acima são propostas técnicas do agente dentro do desenho aprovado; não são atribuídas ao usuário. A aprovação deste plano confirma essas decisões antes do produto.
