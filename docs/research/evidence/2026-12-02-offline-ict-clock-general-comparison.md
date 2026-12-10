# Tarefa 7A — comparação nominal da suíte geral offline

Estado: execução e inventário concluídos em 2 de dezembro de 2026.
**Suíte geral vermelha, exit code 1; sem diferenças nominais de falhas/erros.**

## Execução e alcance

Código final verificado:
`bab2ece575fc5bf529fa39cd2af88160dae87cc7`.
Houve uma única execução geral pós-correção nesta unidade, encerrada pela
notificação automática do shell `sh_23466f882001DiTydw6GUSImZf`, com exit 1
também registrado em `task-7A-postfix-general.exit.txt`.
Ela não foi repetida para trocar um resultado vermelho.
O wrapper bloqueia SDK/rede e redireciona SQLite
operacional. Não é evidência de comportamento live ou execução irrestrita.

```text
py -3.14 -B .superpowers/sdd/2026-12-01-historical-research/offline_pytest.py --continue-on-collection-errors -q --junitxml=.superpowers/sdd/2026-12-02-ict-clock-policy/task-7A-postfix-general.xml
```

| Execução | Failed | Passed | Skipped | Warnings | Erros de coleta | Segundos |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Base original | 87 | 1206 | 3 | 15 | 6 | 497.34 |
| G1 pós-correções | 87 | 1345 | 4 | 12 | 6 | 543.60 |
| DST antes de I1 | 87 | 1392 | 4 | 14 | 6 | 454.33 |
| DST após I1 | 87 | 1399 | 4 | 13 | 6 | 460.44 |
| 7A após I01/I02 | 87 | 1502 | 4 | 11 | 6 | 580.42 |

Resumo literal da execução 7A:

```text
87 failed, 1502 passed, 4 skipped, 11 warnings, 6 errors in 580.42s (0:09:40)
```

## Método de comparação

O script novo `compare_general.py`, no workspace próprio 7A, lê os logs
encerrados sem importar/executar os consolidadores anteriores. Confere os
hashes contra o JSON anterior, extrai node IDs completos e arquivos com erro
de coleta e compara conjuntos, não apenas totais. A saída geral 7A também
é conferida contra o JUnit da mesma execução.

As quatro execuções anteriores e seus limites estão na
[comparação DST](2026-12-02-offline-dst-general-comparison.md).
Os 87 node IDs completos anteriores estão na
[comparação G1](2026-12-02-offline-general-comparison.md).
Os mesmos 87 node IDs completos e os mesmos seis arquivos com erro de coleta
aparecem nos cinco inventários. O novo JSON preserva as cinco listas completas,
hashes, contagens e deltas; log e JUnit da execução 7A concordam.

| Comparação da 7A contra | Falhas novas / removidas | Erros novos / removidos | Delta passed | Delta warnings |
| --- | ---: | ---: | ---: | ---: |
| Base original | 0 / 0 | 0 / 0 | +296 | -4 |
| G1 pós-correções | 0 / 0 | 0 / 0 | +157 | -1 |
| DST antes de I1 | 0 / 0 | 0 / 0 | +110 | -3 |
| DST após I1 | 0 / 0 | 0 / 0 | +103 | -2 |

Arquivos com erro de coleta, sem adições ou remoções:

```text
tests/test_execution_boundary.py
tests/test_no_direct_trade_execution.py
tests/test_notification_monitor_lifecycle.py
tests/test_phantom_flat_alert.py
tests/test_server_side_tp.py
tests/test_smc_concepts.py
```

O comparador novo precisou de duas correções de leitura: o log-base usa
cabeçalhos `ERROR collecting`, sem as linhas finais `ERROR path` dos demais,
e seus cabeçalhos têm CRLF. As duas tentativas falhas foram preservadas no log
de consolidação. A versão final une os dois formatos, normaliza somente a
string em memória e confere os caminhos/hashes com o JSON anterior.
O comparador terminou com exit 0; não executa pytest nem importa produto.

Igualdade nominal não prova ausência de interações nas falhas comuns,
atribuição causal, correção global ou suíte geral verde. Variações de warnings
e duração são observações, não conclusões de desempenho ou causalidade.
O legado não será modificado para forçar resultado positivo.

## Proveniência

Workspace novo retido: `.superpowers/sdd/2026-12-02-ict-clock-policy/`.

| Artefato | Finalidade |
| --- | --- |
| `task-7A-postfix-general.log` | Saída geral completa |
| `task-7A-postfix-general.exit.txt` | Código de retorno observado pelo shell |
| `task-7A-postfix-general.xml` | JUnit da mesma execução |
| `task-7A-general-comparison.json` | Cinco inventários completos, hashes e deltas |
| `task-7A-general-consolidation.log` | Duas tentativas de parsing falhas e resultado final positivo do comparador |
| `inherited-preservation.json` | Snapshot independente para verificar fontes/artefatos herdados |
| `task-7A-evidence-final-sha256.csv` | Recibo final separado 7A, excluindo a si próprio e registros mutáveis |
| `task-7A-evidence-sha256.csv` | Primeiro recibo retido, superado após a documentação da exceção Markdown da revisão integral |

SHA-256 dos artefatos novos encerrados:

- Saída geral: `43360143050b5cefc0d96acb0fb5bac197c2deb3d67dc779fb1c16ff2c9a584a`.
- JUnit geral: `65aa10ad38ca3912f5219e27dcafed904c4d0fb9b57dd60e82b48b1a163b0e32`.
- JSON comparativo: `de7e84d1e7b4f7ded57fdf3f63470e7e0c32f0ac6812714b376b90b33952e9d0`.
- Consolidação: `df5846ff22dc8100b0e7e165034e9062401a476f94279b08f082ebb0fd85fce8`.

Os recibos, logs, ledgers e revisões G1/DST permanecem somente leitura.
Esta comparação não aprova G2, merge, aquisição real, campanhas ou 7B–7C.
