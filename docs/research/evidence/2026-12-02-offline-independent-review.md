# Registro da revisão independente — lote offline G1

## Proveniência e alcance

- Revisão recebida em **2 de dezembro de 2026**, sobre o range
  `15bb796614e10c74b12a97e7f1a5bbcef58a29df..5ca92e8ac796a0459e1b2cb1899a2cc1600abc23`.
- Uma revisão independente read-only do lote, com plano, spec, diff e
  rulings. Segundo o registro preservado, o reviewer executou probes offline
  e um roundtrip mínimo, sem modificar arquivos nem executar pytest.
- **Este arquivo é uma síntese do executor**, baseada nos achados e limites
  preservados no checkpoint da conversa, não uma transcrição da resposta
  original. O texto integral original não estava salvo em arquivo e não foi
  recuperado nesta consolidação. Não atribuir esta redação ao reviewer.
- As correções pertencem ao commit
  `cfa94b2f5ad88db7f64c6dafbeec11d5028177af` e foram verificadas pelo executor
  com TDD, não por uma segunda revisão independente.
- Autoridades: [plano](../../superpowers/plans/2026-12-01-historical-research.md)
  e [spec](../../superpowers/specs/2026-12-01-historical-research-design.md).

## Achados e classificação mantida pelo executor

### C1 — Critical: hardlinks contornavam a exclusividade do arquivo

Nomes distintos para o mesmo banco físico podiam usar locks e WALs
distintos. O registro da revisão demonstrou bypass da exclusividade e
divergência persistente entre aliases; **não demonstrou corrupção física de
páginas**. O impacto no armazenamento justifica manter Critical.

Correção em `services/research/archive.py`: antes de criar lock ou abrir
SQLite, recusar arquivos existentes com `st_nlink > 1` no banco e nos
auxiliares `-wal`, `-shm`, `-journal` e `.lock`, com `archive_hardlink`.
Não é uma garantia contra substituição maliciosa de caminhos após o preflight.

Evidência: cinco casos RED; GREEN da suíte de arquivo: **15 passed em
14,89 s**. `test_hardlink_archive_alias_is_rejected_before_second_writer`
confere recusa antes do novo lock, continuidade do arquivo original e
conteúdo após reabertura. Quatro casos parametrizados preservam auxiliares
hardlinked sem modificar seu conteúdo.

### I1 — Important: duas instâncias compartilhavam o estado global do SDK

Guarda de thread por instância não impedia que outra instância inicializasse
o mesmo backend. A podia receber dados de B e encerrar a conexão
compartilhada. A mistura de fonte e o ciclo de vida incorreto justificam
Important.

Correção em `services/research/providers/mt5.py`: lease process-local por
identidade do objeto SDK, protegido por lock, adquirido antes de
`initialize()` e mantido até `shutdown()`. O registro retém owner/backend
para impedir reciclagem da identidade ativa. Segunda instância recebe
`mt5_backend_in_use`; `close()` sem posse não encerra o backend alheio.
Falhas testadas liberam o lease; a guarda da thread proprietária permanece.
O lease não coordena com live, outros processos ou chamadas SDK externas.

Evidência: seis casos `shared_sdk` RED; GREEN provider/import-boundary:
**32 passed em 3,50 s**. Cobertura inclui inicialização bloqueada em outra
thread, initialize falso/exceção, mismatch posterior e exceção em shutdown.

### I2 — Important: exclusão da raiz de volume não reconhecia descendentes

O prefixo textual acrescentava separador a uma raiz já terminada em
separador, como `C:\`, produzindo uma comparação incorreta. Uma exclusão
de todo o volume podia deixar de proteger armazenamento/preflight do SDK.
O bypass de uma exclusão explícita justifica Important.

Correção em `services/research/identity.py`: ancestralidade de componentes
com `Path(...).is_relative_to(...)`, após normalização/resolução existentes;
o fallback `samefile` continua preservado para identidade física.

Evidência: regressões de raiz no armazenamento e no provider RED; cinco
controles de fronteira já passavam. GREEN contratos/provider/arquivo:
**51 passed, 1 skipped em 15,23 s**, incluindo igualdade, descendente,
irmão de prefixo semelhante, volumes Windows distintos e zero chamadas
SDK antes da recusa do preflight.

### I3 — Important: spread inválido escapava como TypeError ou era aceito

Texto/dict em `spread_points` podiam escapar como `TypeError`, interrompendo
o fluxo de aquisição; booleanos podiam ser aceitos como números. Falha de
um instrumento não deveria impedir diagnóstico/checkpoint e continuidade
do instrumento seguinte. Esse efeito justifica Important.

Correção em `services/research/validation.py`: validar tipo numérico,
excluir booleanos, exigir finitude e sinal não negativo, produzindo
`ResearchError('invalid_spread')`. `None` continua distinto de zero.
Não se ampliou a validação geral de todos os primitivos do decoder.

Evidência RED: **11 failed, 15 passed, 37 deselected**; GREEN
contratos/cobertura/aquisição: **62 passed, 1 skipped em 1,49 s**.
Os testes verificam diagnóstico/quarentena, checkpoint persistido,
reabertura/retomada e processamento de BAD antes de GOLD sem perder GOLD.

### M1 — Minor adiado: canonização de SourceIdentity

Grafias NFC/trim equivalentes, como `Brokér` e `  Broke\u0301r  `,
compartilham UID normalizado, mas o JSON bruto pode causar
`source_uid_rebound`. É falha segura, sem merge silencioso de fontes, mas
pode bloquear retomada e oferecer diagnóstico enganoso. Mantido como
Minor adiado; canonizar ou rejeitar entradas não canônicas requer mudança
separada. Não entrou nesta passagem de correções.

## Itens que o reviewer não julgou — decisões do executor

Os dez tópicos abaixo foram preservados como rulings individuais no
[handoff](../2026-12-02-historical-offline-g1.md), itens 11–20, cada um com
justificativa e custo se errado. Não constituem aprovação tácita:

1. SDK e terminal MT5 reais.
2. Isolamento físico e validade dos aceites/aprovações externos.
3. Profundidade, qualidade e fidelidade de histórico real.
4. ICT/DST, transições 24×7, carry-in, purga e holdout futuros.
5. Campanha, custos, runner, métricas e classificação futuros.
6. Perda de energia e durabilidade física.
7. Execução em outros sistemas operacionais.
8. Autenticação do publicador.
9. Causas/correções das falhas legadas da suíte geral.
10. Estresse prolongado e todos os interleavings concorrentes.

## Review Focus e encerramento técnico limitado

O registro preservado da revisão não apontou impossibilidade contratual
evidente para os itens futuros 4–5 de Review Focus. Isso é uma observação
estática, **não** teste de paridade, prova de comportamento nem autorização
de implementação de adaptadores ou avaliação.

A passagem única C1/I1/I2/I3 terminou com a suíte integrada offline
**139 passed, 1 skipped em 107,67 s**, exit 0, preservada em
`.superpowers/sdd/2026-12-01-historical-research/postfix-research.log`.
O skip é o caso de symlink sem privilégio no Windows. Logs RED/GREEN
individuais ficam no mesmo diretório como `fix-c1-*` e `fix-i1-*` a
`fix-i3-*`. A [comparação geral pós-correções](2026-12-02-offline-general-comparison.md)
confirmou **87 failed, 1345 passed, 4 skipped, 12 warnings, 6 errors em
543,60 s**, exit 1, com os mesmos 87 node IDs e seis arquivos com erro de
coleta da base e do lote pré-correções. Uma suíte research verde não torna
a suíte geral verde; igualdade nominal não prova correção global.

Não houve segunda revisão independente. G1 continua sujeito à avaliação
humana; tarefas 6+, MT5 real, campanhas, push e merge não estão autorizados.
