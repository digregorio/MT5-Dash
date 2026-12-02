# Tarefa 6 / DST — comparação nominal da suíte geral offline

## Execução e alcance

Código final verificado: `e41c32d685783ad1eca9446ee8afec8446f2ee5e`.
A execução pós-correção I1 terminou em 2 de dezembro de 2026 com **exit code 1**,
conforme a notificação automática do shell `sh_2342fd20d001e146a7ZMOdMedy` e
`task-6-i1-general.exitcode.txt`. A execução anterior, em `3b53f73`, foi
preservada separadamente. Houve uma execução por estado de código, não uma
repetição para substituir resultado vermelho.

```text
py -3.14 -B .superpowers/sdd/2026-12-01-historical-research/offline_pytest.py --continue-on-collection-errors -q
```

O wrapper é o mesmo das execuções anteriores: SDK/rede bloqueados e SQLite
operacional redirecionado. Portanto, os resultados não são evidência de
comportamento live ou de uma execução sem essas restrições.

| Execução | Failed | Passed | Skipped | Warnings | Erros de coleta | Segundos |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Base original | 87 | 1206 | 3 | 15 | 6 | 497.34 |
| G1 pós-correções | 87 | 1345 | 4 | 12 | 6 | 543.60 |
| Tarefa 6 / DST, antes de I1 | 87 | 1392 | 4 | 14 | 6 | 454.33 |
| Tarefa 6 / DST, após I1 | 87 | 1399 | 4 | 13 | 6 | 460.44 |

## Comparação por identidade, não apenas contagem

Os inventários completos foram extraídos dos quatro logs encerrados por
`inventory()` e comparados por `differences()`, funções do utilitário local
preexistente `consolidate_postfix.py`, sem executar seu `main()` nem substituir
evidências G1.

- Os **87 node IDs completos com falha são exatamente os mesmos** nos quatro
  inventários: nenhum novo ou resolvido.
- Os **seis arquivos com erro de coleta são exatamente os mesmos**: nenhum
  novo ou resolvido.
- Após I1, contra o G1 pós-correções: **+54 passed, +0 skipped, +1 warning**.
- Após I1, contra a base original: **+193 passed, +1 skipped, -2 warnings**.
- Após I1, contra o DST anterior: **+7 passed, +0 skipped, -1 warning**.
- A comparação anterior DST/G1 (+47 passed, +2 warnings) permanece preservada
  no JSON e log anteriores; não foi sobrescrita.
- As listas comuns completas já estão preservadas na
  [comparação geral G1](2026-12-02-offline-general-comparison.md).

Os seis arquivos comuns com erro de coleta são:

```text
tests/test_execution_boundary.py
tests/test_no_direct_trade_execution.py
tests/test_notification_monitor_lifecycle.py
tests/test_phantom_flat_alert.py
tests/test_server_side_tp.py
tests/test_smc_concepts.py
```

As variações de warnings e duração são observações, sem
atribuição causal nem conclusão sobre desempenho. A igualdade nominal não
prova ausência de interações dentro das falhas comuns, correção global ou
suíte geral verde. O legado não foi alterado para forçar esse resultado.

## Proveniência preservada

Workspace local retido: `.superpowers/sdd/2026-12-01-historical-research/`.

| Artefato | Finalidade |
| --- | --- |
| `task-6-general.log` | Saída completa da execução DST |
| `task-6-general-comparison.json` | Três inventários completos, hashes, deltas e referência à notificação de exit code |
| `task-6-general-consolidation.log` | Resumo da comparação e assertions bem-sucedidas |
| `task-6-source-and-evidence-verification.log` | Conferência dos 522 fontes e 49 artefatos anteriores |
| `task-6-i1-general.log` | Saída completa após I1 |
| `task-6-i1-general.exitcode.txt` | Exit code pós-correção, observado como 1 |
| `task-6-i1-general-comparison.json` | Quatro inventários completos, hashes e três comparações pós-correção |
| `task-6-i1-general-consolidation.log` | Resumo e assertions pós-correção bem-sucedidas |
| `task-6-i1-preservation.json` | Fontes/evidências G1 intactas e hash da revisão integral |
| `task-6-evidence-sha256.csv` | Recibo separado de artefatos DST encerrados e documentos; exclui a si próprio, o ledger e logs de verificação em escrita |

SHA-256 do log DST após I1:

```text
b99d3016acd11b53500cd66b7db1982dcc78014c481e4e3dd9faf4741c61cf9b
```

SHA-256 do log DST antes de I1:

```text
74d742c4de58385ac01bc10f60f4f3fd9ede7fe2c1ddf4002018d551b2dd12cf
```

SHA-256 do log G1 pós-correções, reconferido antes da comparação:

```text
583d3e221d63ff2057338c3c66fedf0c7737cb707077f8847de00af44d3efa2e
```

Também foi confirmado que não havia alteração em `services/research/` ou
`tests/research/` após o commit de código verificado. Esta evidência não
aprova G2, merge, aquisição real, campanhas nem avanço automático para ICT.
