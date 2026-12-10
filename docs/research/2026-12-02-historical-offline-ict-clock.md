# Tarefa 7A — política de relógio ICT offline

Data: 2 de dezembro de 2026. Estado: entrega restrita 7A verificada e
documentada; suíte geral permanece vermelha, sem diferenças nominais de falhas.

## Autorização e entrega

O usuário escolheu **dois modos restritos**, aprovou o
[desenho 7A](../superpowers/specs/2026-12-02-ict-clock-policy-design.md)
e o [plano de execução nativa](../superpowers/plans/2026-12-02-ict-clock-policy.md).
A unidade autorizada termina em 7A, não em 7B–7C ou G2.

Produto: somente `services/research/clock.py` e
`tests/research/test_clock.py`. Os helpers anteriores `utc_second()` e
`event_in_range()` foram preservados. Contratos, motor nativo, configuração,
treinamento, persistência, execução e backtest legados não foram alterados.

- Base: `d783bd5afcf740a78c3ed4b2daef3033775d4277`.
- Implementação inicial: `cd823dec9cb3ed8135524fd582861ee524de2a2d`.
- Correção dos dois Important: `bab2ece575fc5bf529fa39cd2af88160dae87cc7`.
- Branch/worktree preservados: `research/historical-offline-g1`, no diretório
  isolado existente. Sem push, merge ou limpeza.

## Contrato e alcance das alegações

`ICTClockPolicy(profile, mode, *, calendar)` é imutável e oferece:

- `validate(interval)`: valida todo `[start,end)` consumido, incluindo
  contexto, avaliação e cauda informados pelo consumidor.
- `to_engine(utc)` / `from_engine(value)`: ponte invertível de segundos UTC
  para `datetime` UTC-naive. Não projeta horários para o relógio local nem
  funde horários repetidos durante transições.
- `offset_for_engine(value)`: consulta o schedule histórico declarado no
  instante UTC-naive; retorna horas para a interface do motor, sem consultar
  offset atual ou configuração operacional.

| Modo | Domínio aceito | Fidelidade histórica declarada |
| --- | --- | --- |
| `native_input_parity` | Epochs UTC documentados, calendário explícito, recurso identificado e schedule histórico completo | `unverified`; emite `historical_clock_approximation`, escopo conservador `job` |
| `historical_verified` | Os requisitos anteriores, calendário UTC e offset zero em todo o intervalo consumido | `pass` somente da validação do domínio declarado; não certifica feed real |

Ambos mantêm **`native_parity='not_tested'`** e
**`operational_parity='not_claimed'`**. A paridade de replay pertence a 7B.
O nome do modo nativo não significa que a 7A já tenha provado essa paridade.

Falta de evidência, schedule ausente/incompleto/ambíguo, offset incompatível,
metadados inválidos ou segundos consumidos fora do alcance da ponte geram
assessment `unsupported`, código `unsupported_clock` e motivo explícito.
Conversões também verificam o domínio por instante, mesmo sem `validate()`
prévio; entradas temporais não canônicas têm erros controlados específicos.
Não há preenchimento de lacunas, troca automática de modo ou recorte de barras.

A aprovação de um instante não prova cobertura de todo o job: o consumidor
futuro precisa validar seu intervalo completo e aplicar o bloqueio emitido.
Essa integração não existe nesta entrega.

## Testes e revisão única

Todas as execuções usam o wrapper offline existente, que bloqueia SDK/rede e
redireciona SQLite operacional. Nenhum recurso temporal foi instalado ou baixado.

| Execução | Resultado observado | Exit |
| --- | --- | ---: |
| RED inicial, antes de produto | 1 erro de coleta por `ICTClockPolicy` ainda ausente | 2 |
| Focada inicial | 67 passed | 0 |
| Research inicial | 260 passed, 1 skipped | 0 |
| 7A-I01 RED | 12 failed, 4 passed, 67 deselected | 1 |
| 7A-I01 GREEN | 16 passed, 67 deselected | 0 |
| 7A-I02 RED | 20 failed, 83 deselected | 1 |
| 7A-I02 GREEN | 20 passed, 83 deselected | 0 |
| Focada pós-correção | 103 passed em 1.29s | 0 |
| Research pós-correção | 296 passed, 1 skipped em 144.78s | 0 |

O skip de research é o privilégio preexistente de symlink no Windows. Os 103
casos novos incluem 36 regressões dos Important, recusa de domínio, cobertura
semiaberta, round-trip, referências de dia/semana, killzones e fechamento.
As janelas 24/7 de 27–30 de março e 23–26 de outubro de 2026 preservam todas
as 384 barras M15 por janela, ordem e identidade UTC. Isso não é prova de
continuidade de estado de um replay.

O esperado temporal foi calculado independentemente dos helpers nativos,
usando instantes UTC individuais e `ZoneInfo('America/New_York')`.
Recurso instalado: **tzdata 2026.6**, Python **3.14.10**, SHA-256 do TZif:
`d7f2206b3a45989fc9ad63d558922532fa7352280d5f87176bf1db79cb1d1fa9`.
Ausência desse recurso bloqueia o fixture, sem skip ou fallback afirmativo.
A indisponibilidade não foi provocada removendo recursos do ambiente.

A [única revisão independente 7A](evidence/2026-12-02-offline-ict-clock-independent-review.md)
avaliou `d783bd5..cd823de`, com **With fixes**, nenhum Critical ou Minor e
dois Important:

1. **7A-I01:** assessment podia aceitar segundos não representáveis pela ponte.
   A correção confere `start` e `end-1`, incluindo fronteiras mínima/máxima e
   preservando um limite exclusivo válido.
2. **7A-I02:** metadados nulos/não string desserializados podiam causar
   `AttributeError`. A correção é local à política e recusa esses valores em
   todas as operações públicas sem alterar contratos herdados.

Os dois foram reproduzidos antes da correção e passaram depois. Não houve
segunda revisão: a resolução foi verificada pelo executor com TDD e research,
não recebeu novo parecer independente. A revisão original não avaliou as
correções posteriores nem este handoff. As revisões G1/DST não foram reabertas.

## Suíte geral

A única execução geral desta unidade, sobre `bab2ece`, terminou com **exit 1**:

```text
87 failed, 1502 passed, 4 skipped, 11 warnings, 6 errors in 580.42s (0:09:40)
```

A [comparação nominal completa](evidence/2026-12-02-offline-ict-clock-general-comparison.md)
confere os mesmos **87 node IDs e seis arquivos com erro de coleta** contra
base, G1 pós-correções, DST pré-I1 e DST pós-I1: nenhuma adição ou remoção de
falha/erro. Contra o último inventário DST, há +103 passed, sem mudança de
skips e -2 warnings. Isso não prova causalidade nem ausência de interações
nas falhas comuns. **A suíte geral não está verde; o legado não foi corrigido.**

O comparador novo terminou com exit 0 após corrigir duas incompatibilidades
de leitura do log-base; as tentativas falhas foram retidas. Nenhum pytest foi
repetido nessa consolidação. O JSON novo guarda as cinco listas completas,
hashes e deltas, com contagens 7A conferidas contra o JUnit da mesma execução.
SHA-256 da saída geral:
`43360143050b5cefc0d96acb0fb5bac197c2deb3d67dc779fb1c16ff2c9a584a`.

## Decisões do executor e custos se estiverem erradas

As decisões abaixo reproduzem, na ordem, todas as linhas `Ruling:` do ledger
próprio da 7A, incluindo os cinco tópicos que o revisor não julgou.

1. **Workspace próprio:** usar `.superpowers/sdd/2026-12-02-ict-clock-policy/`,
   mantendo ledger/recibos anteriores somente leitura. **Custo:** mais um
   caminho de evidências para consultar.
2. **Sem setup ou baseline redundante:** não instalar dependências nem repetir
   pytest histórico; verificar o estado novo com execuções novas.
   **Custo:** detectar eventual mudança ambiental apenas nessas verificações.
3. **Reter workspace:** preservar ledger/evidências em vez da limpeza genérica
   da skill. **Custo:** espaço local retido.
4. **Modelo herdado no revisor:** não escolher modelo não solicitado, respeitando
   o contrato da ferramenta. **Custo:** nenhum modelo mais forte foi selecionado
   independentemente.
5. **Registro direto de conclusão:** reutilizar a saída research recém-verificada,
   sem repetir a suíte só pelo efeito de ledger do helper `task-done`.
   **Custo:** ausência do marcador gerado por esse helper.
6. **Revisão restrita a 7A:** `d783bd5..cd823de`, não toda a branch histórica.
   **Custo:** código herdado sem nova avaliação independente.
7. **7B/7C e enforcement:** manter replay/integração e aplicação do bloqueio no
   job fora de 7A. **Custo:** um consumidor futuro ainda pode ignorar a evidência.
8. **Operação e feed real:** manter live/MT5/aquisição/certificação histórica
   real não estabelecidos. **Custo:** nenhuma garantia para esses usos.
9. **Herdados G1/DST e motor:** preservar achados/limites anteriores, sem nova
   revisão geral do motor. **Custo:** defeitos residuais além dos helpers testados.
10. **Falhas gerais:** inventariar uma execução nova e comparar identidades,
    sem reparar legado ou inferir causalidade por contagens iguais.
    **Custo:** falhas globais residuais apesar de eventual igualdade nominal.
11. **Preservação pelo executor:** usar o verificador de hashes sem segunda
    auditoria independente. **Custo:** confiança em uma implementação verificadora.
12. **Quebra Markdown da revisão:** preservar os dois espaços originais na
    linha 38 da revisão integral; conferir os demais documentos com o check
    padrão e essa revisão com hash exato, linha/espaços permitidos explícitos
    e verificação dos demais tipos de whitespace. **Custo:** essa quebra
    intencional é uma exceção ao `git diff --check` padrão. O recibo inicial
    foi retido como superado por um recibo final, sem apagar evidências.

Decisões técnicas expressas no plano aprovado: exigir declaração canônica UTC,
metadados/evidências não vazios, segundos inteiros e `datetime` UTC-naive em
segundos exatos; assessment recusado usa `unsupported_clock`, conversão
recusada usa `ResearchError`. Não foram atribuídas ao usuário como escolhas
técnicas espontâneas: o usuário aprovou o plano que as apresentava.

## Minors adiados e limites de parada

Nenhum Minor novo na revisão 7A. Permanecem **dois M1 distintos herdados**:
o rótulo DST `none` quando killzone não foi calculada, e o rebound de JSON bruto
para identidade Unicode normalizada do G1. Não foram corrigidos nesta unidade.

Sem 7B–7C, custos/runner, avaliação, campanhas, aquisição real, MT5 real,
mudanças live, instalações/downloads, push ou merge. **G2 não aprovado.**
Histórico longo ausente não foi substituído por cache recente. Qualquer avanço
seguinte exige uma nova liberação de escopo; o próximo item do plano original
é 7B, não uma autorização implícita para executá-lo.

## Evidências preservadas

Workspace próprio: `.superpowers/sdd/2026-12-02-ict-clock-policy/`.
Ali ficam ledger, brief, diff da revisão, logs completos, JUnit com recurso
temporal, snapshot de preservação e scripts de verificação sem importação de
produto. As 522 fontes originais, os 80 arquivos do workspace anterior e os
1504 arquivos previamente versionados (exceto o alvo permitido `clock.py`)
passaram pela verificação de hashes antes de ambos os commits de produto.

O recibo próprio `task-7A-evidence-final-sha256.csv` é produzido por
`verify_handoff.py --seal` e conferido novamente por `--committed` após o
commit restrito dos cinco documentos novos. Ele não sobrescreve recibos
G1/DST nem inclui a si próprio, o ledger mutável ou logs de verificação.
O verificador confere escopo de produto, helpers preservados, revisão integral,
links, resultados, recurso temporal, cinco inventários e as doze decisões.
O primeiro `task-7A-evidence-sha256.csv` e seu log de seal ficam preservados
como registro do estado anterior à inclusão da exceção Markdown; não são
apresentados como recibo válido dos documentos finais. O recibo final inclui
o hash desse primeiro recibo e o substitui para verificar o estado entregue.
