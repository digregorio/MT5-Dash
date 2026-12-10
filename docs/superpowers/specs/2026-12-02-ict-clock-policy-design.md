# Tarefa 7A — política de relógio ICT offline

Data: 02/12/2026. Estado: desenho aprovado pelo usuário nesta conversa, pela opção “Aprovar desenho 7A”; plano aprovado pela opção “Aprovar: nativa (Recommended)”.

## Objetivo e decisão de domínio

Continuar a pesquisa histórica offline após o handoff DST, distinguindo o que o relógio permite comprovar do que apenas reproduz o motor nativo. O usuário escolheu **dois modos restritos**, conforme a proposta do §8 do desenho original.

Esta unidade entrega somente a tarefa 7A: política temporal e testes independentes. A limitação a 7A é a proposta de execução incremental do agente, apresentada junto à escolha de domínio; não representa autorização das etapas seguintes.

## Abordagens consideradas

1. **Dois modos restritos — escolhida pelo usuário.** `native_input_parity` preserva a entrada nativa sem prometer fidelidade histórica; `historical_verified` admite somente feed/calendário UTC e offset zero documentado em todo o intervalo consumido. Custo: feeds não UTC permanecem sem certificação histórica.
2. **Somente paridade nativa — não escolhida.** Menor superfície, mas adia também a verificação independente do domínio UTC/zero.
3. **Fidelidade histórica geral em EET/EEST — fora deste desenho.** Exigiria nova decisão arquitetural e possivelmente alterações no motor; deslocar todos os timestamps não resolve simultaneamente as semânticas observadas de killzones e referências de calendário.

## Contrato proposto

Implementar `ICTClockPolicy(profile, mode, *, calendar)` em `services/research/clock.py`, preservando `utc_second()` e `event_in_range()` existentes e os contratos de `services/research/contracts.py`.

- `validate(interval: TimeRange) -> ClockAssessment` avalia o intervalo completo de contexto, avaliação e cauda informado pelo consumidor.
- `to_engine(utc: int) -> datetime` e `from_engine(value: datetime) -> int` mantêm uma ponte invertível de segundos UTC para UTC-naive, sem projeção para hora local, perda de barras ou fusão de horários repetidos.
- `offset_for_engine(value: datetime) -> float` interpreta o argumento como UTC-naive e consulta o schedule histórico explícito, retornando horas para a interface nativa; não consulta offset atual ou configuração operacional.
- Sem evidência explícita de epochs UTC, ambos os modos recusam o domínio. Schedule ausente, ambíguo ou sem cobertura necessária não recebe preenchimento implícito.
- Em `native_input_parity`, offsets históricos explícitos são permitidos, mas a fidelidade histórica permanece `unverified`. A aproximação recebe evidência diagnóstica; sem prova de alcance causal menor, o consumidor deve tratá-la no job inteiro.
- Em `historical_verified`, feed/calendário devem ser UTC, com offset zero documentado em todo o intervalo. Offset não zero, variável, desconhecido ou calendário incompatível produz `unsupported_clock`, sem fallback para o outro modo.
- Nesta tarefa, `native_parity` permanece `not_tested`: a comparação do replay pertence a 7B. `operational_parity` permanece `not_claimed`. Validação do domínio e testes sintéticos não certificam um feed real nem equivalência com live.

## Testes e aceite

Criar `tests/research/test_clock.py` em TDD. O esperado é calculado por um oráculo próprio com instantes UTC individuais e `zoneinfo`, sem usar helpers temporais do motor para produzir respostas esperadas.

- Separar as três alegações: paridade nativa, paridade operacional e fidelidade histórica.
- Conferir killzones New York, referências de dia/semana e fechamento no domínio UTC/zero; usar offset fixo +2 para demonstrar divergência, não para aprová-la como fidelidade.
- Conferir round-trip e consulta de offsets nas fronteiras do schedule, inclusive cobertura incompleta e configuração ambígua.
- Preservar contagem e ordem UTC de barras 24/7 nos intervalos de 27–30/03/2026 e 23–26/10/2026 com schedule explícito, sem recorte de transições nem reinício de estado.
- Registrar a versão/recurso de timezone usado pelo oráculo. Ausência de dados de timezone é bloqueio de ambiente, nunca PASS ou motivo para instalar dependências sem autorização.
- Usar o wrapper offline existente para RED/GREEN e regressões pertinentes. Registrar comandos e resultados novos sem repetir a revisão G1 ou a revisão DST, nem reexecutar evidências encerradas somente para recuperar contexto.

Aceite: política e testes demonstram conversão invertível, recusa dos domínios indevidos e limites corretos das alegações, sem alterar comportamento operacional. Eventual impossibilidade de cumprir o contrato com a base preservada deve ser reportada, não contornada alterando o motor.

## Escopo, preservação e parada

Base de continuação observada: `d783bd5afcf740a78c3ed4b2daef3033775d4277`, branch `research/historical-offline-g1`, no worktree isolado existente. O status Git estava limpo antes desta proposta.

Alterações de produto previstas: somente `services/research/clock.py` e o novo `tests/research/test_clock.py`. Documentação e novos registros de execução terão escopo explícito; evidências e recibos anteriores não serão sobrescritos. Se contratos ou outros arquivos de produto precisarem mudar, explicar a necessidade e obter decisão antes de ampliar o escopo.

Não executar 7B–7C, custos, runner, avaliação, campanhas ou aquisição real. Não aprovar G2, instalar/baixar dependências, conectar MT5, modificar live, corrigir falhas legadas ou minors adiados, limpar evidências, fazer push ou merge. O teste de transições não é aquisição real nem certificação de um calendário de corretora.

Após aprovação deste desenho: detalhar o plano de 7A, implementar com TDD e commits restritos, verificar e entregar novo handoff antes de qualquer etapa seguinte.

## Referências preservadas

- [Desenho original, especialmente §8](2026-12-01-historical-research-design.md)
- [Plano original, tarefa 7A](../plans/2026-12-01-historical-research.md)
- [Handoff DST e limites da entrega anterior](../../research/2026-12-02-historical-offline-dst.md)
