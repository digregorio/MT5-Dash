# Pesquisa histórica offline — tarefa 6 / DST

## Escopo e estado

Continuação de 2 de dezembro de 2026 após o [handoff G1](2026-12-02-historical-offline-g1.md).
O pedido “Prossiga para a proxima etapa” foi interpretado como autorização
restrita à **tarefa 6, adaptador DST offline**, não ao restante do plano.

**Tarefa 6 tecnicamente concluída: revisão independente incorporada, I1
corrigido com RED→GREEN, verificações focada/integrada e comparação nominal
geral pós-correção concluídas.** A suíte geral continua vermelha e M1 fica
explicitamente adiado. Este documento não
aprova G2, ICT, custos/runner, campanha, aquisição real ou live.

- Base da continuação: `238e5930a18a5b244a8a250c152304c44369aaf1`.
- Implementação: `3b53f730cfd1eecf16b5b33505227dbf1bf674c9`.
- Correção I1: `e41c32d685783ad1eca9446ee8afec8446f2ee5e`.
- Branch/worktree mantidos: `research/historical-offline-g1` /
  `historical-research-offline-g1`.
- Código novo: `services/research/adapters/dst.py`.
- Testes novos: `tests/research/test_dst_adapter.py`.
- Motor e testes nativos não foram alterados. Nenhum módulo operacional,
  configuração, treinamento, persistência ou backtest legado foi modificado.

## Contrato entregue

`DSTAdapter` implementa `requirements(config)`, `run(data, config)` e
`implementation_files()`, com `strategy_id='dst'` e `path='native'`.
O uso ainda é programático, por `AdapterInput`; registry, runner e CLI são
etapas futuras, não parte desta entrega.

| Parâmetro aceito | Default |
| --- | --- |
| `timeframe` | `M15` |
| `dema_length` | `200` |
| `atr_period` | `12` |
| `atr_multiplier` | `3.0` |
| `exit_mode` | `flip` |
| `min_hold_bars` | `0` |

Parâmetros desconhecidos e valores inválidos falham explicitamente. O
timeframe exigido não é substituído por outra série. São aceitos M5, M15,
H1 e H4, com duração explícita por timeframe.

- O contexto mínimo é `max(2*dema_length-1, atr_period)` barras **já
  fechadas** até o início avaliado. DEMA(200) exige 399: 398 não bastam.
  A inicialização depende do começo da série fornecida; convergência econômica
  não é alegada.
- Um único `run_backtest()` nativo percorre contexto, avaliação e cauda.
  Indicadores e posição não reiniciam na fronteira. Entradas novas na cauda
  são preservadas como `outside`, sem pontuação; posições elegíveis podem
  encerrar na cauda, sem liquidação artificial ao fim dos dados.
- Uma posição anterior que possa existir na fronteira é `carry_in` e não
  pontuada. Trades encerrados inteiramente antes da janela ficam como contexto
  `outside`, sem inflar o contador de carry-in.
- Entrada/decisão e saída por flip usam fechamento UTC, não o timestamp de
  abertura do indicador. Um stop usa `EventTime(bar_open, bar_close)`, com
  limites inclusivos; `exit_time_utc=None` evita inventar execução exata.
- `status`, `native_status` e `sample_status` são dimensões distintas.
  Posição aberta tem `gross_r=None`, não zero; risco nulo é `invalid`.
  Buckets estatísticos nativos não são reaproveitados como métricas finais.
- IDs incluem a identidade física, oportunidade, variante e caminho; entradas
  e IDs permanecem estáveis na extensão de um prefixo, embora seu desfecho
  possa mudar de aberto para fechado.
- Cobertura upstream não completa **ou incompatível com as dependências**
  produz qualidade bloqueante com escopo de série/estratégia/variante/caminho
  para o job inteiro. O intervalo auditado deve incluir avaliação e todas as
  barras consumidas de contexto/cauda, até o último fechamento; a evidência
  de fechamento do próprio relatório deve alcançar os dois fins. Um
  `data_end_utc` posterior não estende a evidência do relatório. Preservam-se
  os registros e o status upstream para auditoria; nenhum consumidor pode
  tratá-los como uma amostra válida ignorando a qualidade bloqueante.
  Não se presume um limite causal menor. Barras inválidas, duplicadas,
  fora de ordem ou não fechadas não são reproduzidas silenciosamente.

## Evidência observada

Todos os comandos pytest usam o wrapper local já existente, com SDK/rede
bloqueados e SQLite operacional redirecionado. Não houve conexão real.

| Execução | Resultado | Log no workspace preservado |
| --- | --- | --- |
| Baseline dos dois arquivos nativos | 25 passed in 2.71s | `task-6-native-baseline.log` |
| RED, adaptador ausente | 46 failed in 9.43s | `task-6-red-final.log` |
| RED adicional: contexto fechado não é carry-in | 1 failed, 46 passed in 1.21s | `task-6-context-red.log` |
| GREEN, adaptador e dois arquivos nativos | 72 passed in 2.09s | `task-6-focused-green.log` |
| Integrada research, antes de I1 | 186 passed, 1 skipped in 143.51s | `task-6-research.log` |
| `task-done`, seleção focada | 72 passed in 4.50s | `task-6-tests.log` |
| Geral, antes de I1 | 87 failed, 1392 passed, 4 skipped, 14 warnings, 6 errors in 454.33s; exit 1 | `task-6-general.log` |
| I1 RED: seis dependências não auditadas | 6 failed, 1 passed, 47 deselected in 1.26s | `task-6-i1-red.log` |
| I1 GREEN, adaptador e dois arquivos nativos | 79 passed in 9.20s | `task-6-i1-focused-green.log` |
| Integrada research, após I1 | 193 passed, 1 skipped in 84.08s | `task-6-i1-research.log` |
| Geral, após I1 | 87 failed, 1399 passed, 4 skipped, 13 warnings, 6 errors in 460.44s; exit 1 | `task-6-i1-general.log` |

O skip integrado é o caso preexistente de symlink sem privilégio no Windows.
Os testes de paridade usam uma série determinística não vazia com entradas,
saídas e R comparados ao replay nativo, inclusive DEMA(200). Casos de política
fixam indicadores como os testes nativos existentes, mantendo o replay real.
Controles cobrem stop antes de flip, reversão na barra da saída, fronteira
semiaberta, prefixo causal, quatro timeframes e série plana sem trades.

O primeiro GREEN expôs três erros de preparação dos testes, documentados no
ledger: o terceiro trade já entra no fechamento 460, portanto o corte que
mantém o segundo aberto é 459; o teste de barra não fechada precisava manter
o fim avaliado aquém do watermark para isolar essa validação. Os testes foram
corrigidos antes do GREEN, sem relaxar requisitos nem editar o motor.

A conferência de preservação verificou **522 hashes de fontes da base e 49
artefatos do recibo G1**, sem mudança ou ausência, em
`task-6-source-and-evidence-verification.log`. Isso não certifica todo o sistema.
Após I1, `task-6-i1-preservation.log` e seu JSON reconfirmaram os mesmos
522 fontes e 49 artefatos intactos, somente os dois caminhos previstos no
delta de código e o SHA-256 do relatório independente integral.
O recibo local separado `task-6-evidence-sha256.csv` registra os artefatos
DST encerrados e os quatro documentos deste handoff. Não substitui recibos
G1 e exclui a si próprio, o ledger mutável e os logs de verificação em escrita.

A [comparação nominal geral](evidence/2026-12-02-offline-dst-general-comparison.md)
confirmou exatamente os mesmos 87 node IDs com falha e seis arquivos com erro
de coleta na base original, no G1 pós-correções e no DST antes/depois de I1;
nenhum novo ou resolvido. Após I1, contra G1, houve **+54 passed e +1 warning**;
contra o DST anterior, **+7 passed e -1 warning**. A suíte geral continua vermelha;
igualdade nominal não demonstra correção global nem ausência de interação
dentro das falhas herdadas. Duração e warnings não receberam atribuição causal.
A execução pós-correção foi única em `e41c32d`, com exit code preservado e
log separado, sem sobrescrever a execução anterior. Os inventários completos
e três comparações finais estão em `task-6-i1-general-comparison.json`.

## Revisão independente e tratamento

O [relatório integral](evidence/2026-12-02-offline-dst-independent-review.md)
é a resposta original da única revisão de `238e593..3b53f73`, preservada sem
substituí-la por uma síntese. Ela avaliou o código **antes** da correção I1,
recomendou **With fixes**, não encontrou Critical e não revisou este handoff.
Não houve segunda revisão nem recertificação do G1.
Proveniência do relatório: sessão `ses_dcbdbf187ffe27TIRpPEd25uL1`, SHA-256
`e10dde43f8ff1a1ffc5d4a0cab8e65859997477c152f2aefeb13d74642038d16`.

- **I1 Important, corrigido:** um relatório legitimamente completo para um
  intervalo antigo era aceito para avaliação/contexto/cauda não auditados.
  A regressão `test_complete_coverage_cannot_certify_unaudited_dependencies`
  falhou nos seis casos antes da correção e passou depois. Os casos isolam
  janela posterior, fim avaliado fora da cobertura, contexto, cauda e os
  watermarks do replay/avaliação. O controle
  `test_later_input_watermark_does_not_invalidate_fully_audited_dependencies`
  preserva entradas válidas quando só o watermark global avança.
- **M1 Minor, adiado:** o sentinela nativo de killzone não calculada continua
  `"none"`, em vez de `"unknown"`. Isso não altera entradas, saídas ou R,
  mas não pode ser interpretado como classificação afirmativa fora de todas
  as killzones. É distinto do M1 herdado do G1, também não alterado.
- A recomendação não bloqueante de reforçar o teste da primeira barra pronta
  não entrou na passagem de correções: o probe independente de DEMA(200) no
  fechamento exato da barra 399 passou. Os testes existentes foram mantidos.

Os oito tópicos não julgados pelo revisor permanecem decisões explícitas,
com seus custos, nos itens 5–12 abaixo. A correção foi limitada ao bloco de
qualidade do adaptador e sete casos novos de regressão/controle, sem motor,
reclassificação de tags ou mudança de legado.

## Decisões desta continuação e custos

1. **Somente tarefa 6:** menor avanço útil autorizado pelo pedido. Se essa
   interpretação for mais restrita que a intenção, o custo é outro handoff
   antes de ICT, não execução ampla sem aprovação.
2. **Wrapper offline em lugar de pytest desprotegido:** mesmas seleções, com
   proibição técnica de SDK/rede. O custo é limitar a evidência a esse ambiente,
   sem qualquer alegação sobre live.
3. **Uma revisão do delta desde `238e593`:** não repetir a revisão G1. O custo
   é não obter uma segunda revisão de defeitos herdados; G1 não é recertificado.
4. **Reter workspace e ledger:** a exigência explícita de preservar evidências
   prevalece sobre a limpeza automática do workflow. O custo é scratch local
   retido, não perda de trilha de auditoria.
5. **Review Focus 1 / persistência:** reversão, interrupção de ingestão e
   snapshots são tarefa 2 herdada e não foram recertificados. O custo é um
   defeito herdado de persistência não ser reencontrado nesta revisão.
6. **Review Focus 2 / terminal:** aliases, junctions, diretórios e aprovações
   são tarefa 3 herdada, sem interação real. O custo é manter risco residual
   de alias/inicialização fora desta evidência offline.
7. **Review Focus 3 / provider:** vazio, mercado fechado e transporte são
   tarefa 4 herdada; consumo de cobertura foi corrigido como I1. O custo é
   um relatório upstream mal classificado não ser corrigido por esta checagem.
8. **Review Focus 4 / ICT:** transições e alegações de relógio pertencem à
   tarefa 7A futura. O custo é esta entrega não fornecer uma alegação de
   relógio ICT utilizável.
9. **Review Focus 5 / seleção:** purga e isolamento de holdout são tarefa
   11A futura, não uma propriedade do adaptador. O custo é possível uso
   indevido de desfechos da cauda até implementar e verificar o particionador.
10. **Modelo nativo:** quirks de execução e fidelidade operacional/histórica
    não foram redesenhados. O custo é manter premissas nativas potencialmente
    irrealistas; paridade de entrada não certifica fills executáveis.
11. **Demais etapas:** custos, runner, avaliação, campanhas e aquisição real
    continuam fora da autorização. O custo é ainda não haver um experimento
    completo e líquido de custos disponível.
12. **Legado e M1 G1:** falhas gerais e normalização de identidade não foram
    reabertas. O custo é uma interação ficar escondida entre falhas comuns;
    o caso conhecido de identidade continua podendo bloquear a retomada.
13. **I1 bloqueia o job inteiro:** incompatibilidade de intervalo ou fechamento
    gera qualidade bloqueante sem apagar registros, alterar o relatório ou
    inventar limite causal menor. O custo é excluir conservadoramente uma
    fronteira de intervalo ou permitir leitura insegura por consumidor que
    ignore a qualidade. Watermark global posterior, sem dependência nova,
    não é por si só uma falha.

## Limites e próxima liberação

Paridade nativa é comparação com a mesma série/configuração; não demonstra
paridade operacional, qualidade de histórico real, fills executáveis ou
convergência econômica. Este adaptador não calcula custos, métricas finais,
holdout, purga ou classificação de estratégias. A etapa futura de avaliação
não pode usar os desfechos da cauda como seleção retrospectiva.

M1 do G1 continua adiado, sem alteração incidental. As restrições, fontes de
evidência e limites anteriores continuam no handoff G1 e seus documentos
associados. Não houve instalações, downloads, campanhas, push ou merge.
ICT 7A–7C e seu domínio/modos de relógio continuam sem liberação nesta
continuação; tampouco se inicia automaticamente a tarefa 8 ou posterior.
