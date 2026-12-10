# Pesquisa histórica offline — handoff G1

## Estado do gate

**Consolidação concluída em 2 de dezembro de 2026; G1 aguarda avaliação humana.**
As tarefas 1–5 e a passagem única de correções da revisão estão commitadas.
A suíte integrada pós-correções está verde; a suíte geral permanece vermelha,
com os mesmos 87 node IDs de falha e seis erros de coleta da base sob o
wrapper offline. A comparação nominal está concluída, não é prova de
correção global.
Este documento não aprova G1 nem autoriza adaptadores, aquisição real,
campanha ou live.

## Escopo e isolamento

- Autorização de 1 de dezembro de 2026: somente tarefas 1–5 offline,
  implementação nativa com TDD e uma revisão independente do lote.
- Base aprovada: `15bb796614e10c74b12a97e7f1a5bbcef58a29df`.
- HEAD da implementação submetida à revisão:
  `5ca92e8ac796a0459e1b2cb1899a2cc1600abc23`.
- Alvo de código pós-correções:
  `cfa94b2f5ad88db7f64c6dafbeec11d5028177af`. Commits documentais posteriores
  não mudam o código testado; o SHA do handoff é obtido pelo histórico Git.
- Branch: `research/historical-offline-g1`, no worktree isolado
  `historical-research-offline-g1`.
- Entrega aditiva em `services/research/`: contratos e identidade; arquivo
  revisionado com auditoria/snapshots; provider MT5 com SDK fake nos testes;
  aquisição retomável e cobertura; datasets verificáveis e imutáveis.
- Os 522 arquivos Python do manifesto da base aprovada foram verificados
  por SHA-256 em 2 de dezembro: nenhum ausente ou alterado.
- O checkout operacional original e suas alterações preexistentes não
  foram incorporados ao lote. Não houve instalação, download, conexão
  MT5 real, campanha, push ou merge.

Autoridades: [plano](../superpowers/plans/2026-12-01-historical-research.md),
[spec](../superpowers/specs/2026-12-01-historical-research-design.md) e
[manifesto da base](baselines/2026-12-01.json).

## Evidência de implementação

| Entrega | Commit | Verificação da tarefa |
| --- | --- | --- |
| Autorização restrita | `b338168` | Base limpa e worktree isolado |
| Contratos, identidade e limites de importação | `3a6b8ac` | 15 passed, 1 skipped |
| Manifesto de 522 fontes da base | `e00cd76` | SHA-256 dos bytes aprovados |
| Arquivo revisionado e snapshots | `d581e01` | 10 passed |
| Provider MT5 isolado | `e3da3b7` | 15 passed, SDK fake |
| Aquisição retomável e cobertura | `165d809` | 22 passed |
| Datasets imutáveis/verificáveis | `5ca92e8` | 29 passed |
| Inventário nominal pré-correções | `30d15ab` | 87 falhas/seis erros comuns |
| Correções C1/I1/I2/I3 e regressões | `cfa94b2` | Integrada: 139 passed, 1 skipped |

A verificação integrada offline executou:

```powershell
py -3.14 -B .superpowers/sdd/2026-12-01-historical-research/offline_pytest.py tests/research -q
```

Resultado pós-correções: **139 passed, 1 skipped em 107,67 segundos**,
exit 0. O resultado anterior, em `5ca92e8`, foi 95 passed, 1 skipped em
153,28 segundos. O skip é o teste de symlink sem privilégio no Windows;
hardlinks e normalização de caminhos foram exercitados. A tarefa 5 também
foi confirmada pelo `task-done`:
**29 passed em 111,69 segundos**. Os testes incluem leitura de 100.005 barras,
revisão A→B→A, snapshots anteriores preservados, metadados vinculados ao
instrumento, publicação concorrente e verificação na transação de leitura.

Esses resultados não demonstram profundidade histórica real, desempenho
multi-anual nem fidelidade histórica geral ICT/EET/EEST.

### Limitações materiais preservadas

- O provider valida os caminhos declarados e os aceites antes de conectar,
  mas o data directory efetivamente informado pelo terminal só pode ser
  confrontado **depois de `initialize()`**, antes da seleção de símbolos.
  Um terminal mal provisionado pode, portanto, já ter sido tocado quando a
  divergência for detectada; o teste fake não elimina esse risco real.
- O lease do SDK é process-local e cobre as instâncias que usam o mesmo
  objeto backend por este provider; não é um lock com o live, coordenação
  entre processos ou proteção contra chamadas SDK externas.
- A recusa de hardlinks ocorre no preflight de arquivos existentes; não
  promete impedir toda substituição concorrente/maliciosa posterior de
  caminhos. O armazenamento deve permanecer sob controle confiável.
- Metadados atuais não certificam regimes históricos. Ausência de barras,
  calendário desconhecido e erro de transporte não provam mercado fechado.
- Grade UTC fixa não certifica toda fase de barra broker-local. Regimes
  múltiplos podem exigir leituras separadas; não há conversão temporal
  sintética para obter aprovação.
- Hashes e verificações na leitura detectam inconsistências dentro da
  garantia implementada; não são autenticação do publicador nem promessa
  de que permissões do sistema operacional impeçam toda alteração externa.
- Adaptadores, simulação de carry-in/holdout, oráculos ICT/DST e avaliação
  de estratégias pertencem aos lotes posteriores, não ao resultado G1.

## Suíte geral e baseline

Comando comum às execuções da base, pré-correções e pós-correções:

```powershell
py -3.14 -B .superpowers/sdd/2026-12-01-historical-research/offline_pytest.py --continue-on-collection-errors -q
```

Baseline: **87 failed, 1206 passed, 3 skipped, 15 warnings, 6 errors em
497,34 segundos**. O wrapper bloqueia o SDK real e conexões de socket,
inclusive os self-pipes locais do asyncio no Windows; portanto a suíte
geral não pode ser apresentada como verde. O legado não foi alterado para
mascarar esse resultado.

Os seis erros de coleta da base estão em:

- `tests/test_execution_boundary.py`
- `tests/test_no_direct_trade_execution.py`
- `tests/test_notification_monitor_lifecycle.py`
- `tests/test_phantom_flat_alert.py`
- `tests/test_server_side_tp.py`
- `tests/test_smc_concepts.py`

| Execução | Failed | Passed | Skipped | Warnings | Erros de coleta | Duração |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Base aprovada | 87 | 1206 | 3 | 15 | 6 | 497,34 s |
| Lote `5ca92e8` | 87 | 1301 | 4 | 13 | 6 | 440,19 s |
| Pós-correções `cfa94b2` | 87 | 1345 | 4 | 12 | 6 | 543,60 s |

A comparação dos **node IDs completos**, não apenas das contagens, nas
três execuções encontrou zero falhas novas, zero falhas resolvidas e
exatamente os mesmos seis arquivos com erro de coleta. O delta
pós-correções é **+139 passed e +1 skipped contra a base**, e **+44 passed
e zero skipped contra o lote pré-correções**. Os três comandos gerais
terminaram com exit code 1. Warnings variaram em −3 contra a base e −1
contra o lote, sem alegação de correção do legado ou melhoria de desempenho.

Os inventários integrais e os hashes dos três logs estão em
`general-comparison.json` (original) e `postfix-general-comparison.json`,
no diretório de evidências, e no
[inventário nominal versionado](evidence/2026-12-02-offline-general-comparison.md).
A conclusão se limita
ao ambiente offline utilizado: não foram observadas novas falhas nominais;
isso não demonstra que toda interação com o ambiente real esteja correta.

## Revisão independente

Uma revisão read-only do range `15bb796..5ca92e8` foi recebida em 2 de
dezembro de 2026: **1 Critical, 3 Important e 1 Minor**. O executor manteve
essas classificações pelo efeito dos defeitos, corrigiu C1/I1/I2/I3 numa
única passagem RED→GREEN e deixou M1 adiado. Não houve segunda revisão
independente das correções.

O [registro da revisão](evidence/2026-12-02-offline-independent-review.md)
preserva todos os achados conhecidos, as evidências e os dez tópicos
“Declined to judge”. **É uma síntese do executor a partir do checkpoint da
conversa**, não a transcrição original do reviewer, que não foi recuperada.
O reviewer realizou probes offline/roundtrip mínimo segundo o registro
preservado; os resultados pytest abaixo são do executor.

| Achado | Efeito e correção | Evidência focada RED→GREEN |
| --- | --- | --- |
| C1 — Critical | Hardlinks usavam locks/WALs distintos para o mesmo banco; recusar `st_nlink > 1` no banco e quatro auxiliares antes do lock/SQLite | 5 regressões RED; suíte de arquivo: 15 passed, 14,89 s |
| I1 — Important | Instâncias podiam trocar dados/encerrar backend compartilhado; lease por identidade do SDK antes de initialize até shutdown | 6 regressões RED; provider/import-boundary: 32 passed, 3,50 s |
| I2 — Important | Raiz de volume não protegia descendentes; ancestralidade por componentes, preservando normalização/samefile | 2 regressões RED + 5 controles; contratos/provider/arquivo: 51 passed, 1 skipped, 15,23 s |
| I3 — Important | Spread textual/dict escapava como TypeError; booleanos eram aceitos; validar e gerar `invalid_spread` | 11 failed/15 passed no RED; contratos/cobertura/aquisição: 62 passed, 1 skipped, 1,49 s |

Essas suítes focadas se sobrepõem e **não devem ser somadas**. A integrada
única pós-correções foi 139 passed, 1 skipped. Em I3, os testes comprovam
quarentena/checkpoint persistidos, reabertura/retomada e continuação para o
instrumento seguinte. Em C1, o efeito observado foi divergência persistente,
não uma demonstração de corrupção física de páginas SQLite.

### Minor adiado

**M1 — canonização de `SourceIdentity`.** Grafias NFC/trim equivalentes
compartilham UID, mas o JSON bruto pode disparar `source_uid_rebound`.
É falha segura, sem mistura silenciosa de fontes, porém pode bloquear
retomada e oferecer diagnóstico enganoso. Canonizar ou rejeitar entradas
não canônicas fica para mudança separadamente autorizada; não foi
incluído na passagem C1/I1/I2/I3.

## Decisões tomadas e custo se estiverem erradas

A lista conserva a ordem dos dez rulings anteriores e, em seguida, os dez
rulings individuais sobre os limites deixados pelo reviewer. Nenhum limite
foi convertido em aprovação implícita.

1. **Autorização restrita supera a proibição documental anterior somente
   para tarefas 1–5.** A autorização expressa não libera outros lotes ou
   aquisição real. Custo se errado: execução fora do escopo acordado;
   o lote deve permanecer parado em G1.
2. **Executar os scripts das skills pelo caminho absoluto do Git Bash.**
   O executável já existe, mas não está no PATH; nenhuma configuração da
   máquina foi alterada. Custo se errado: menor portabilidade dos comandos
   de reprodução, sem dependência nova do produto.
3. **Compartilhar fixtures em `tests/research/helpers.py` e verificar o
   sidecar do lock.** Evita duplicação e impede alias de arquivo protegido.
   Custo se errado: acoplamento entre testes ou rejeição conservadora de um
   caminho legítimo; não exige mudança no live.
4. **Exigir exclusões operacionais explícitas/não vazias e limitar metadados
   atuais ao segundo observado.** Não presumir instalação segura nem
   validade histórica retrospectiva. Custo se errado: provisionamento
   adicional ou rejeição de uma configuração legítima; regimes históricos
   precisam de evidência própria.
5. **Adicionar `SourceDescriptor.instrument_key`, obrigatório para múltiplos
   instrumentos.** Vinculação por posição não é segura. Custo se errado:
   consumidores multi-instrumento precisam fornecer a vinculação explícita;
   consumidores de instrumento único continuam compatíveis.
6. **Cobertura v1 certifica uma grade fixa UTC, sem deslocar aberturas
   desalinhadas.** O contrato ainda não define fase de barra broker-local
   H4. Custo se errado: feeds fora da grade ficam diagnósticos/bloqueados até
   uma extensão de fase, sem promessa de fidelidade geral.
7. **Usar checksum `_integrity` não semântico no manifesto.** Detecta
   corrupção acidental da auditoria sem contaminar `dataset_id`. Custo se
   errado: checksum recalculável não autentica publicador e não protege
   contra um agente que altere conteúdo e refaça assinaturas/checksums.
8. **Congelar regimes de descritores resolvidos sem sobreposição e recusar
   uma leitura `SeriesData` que atravesse regimes.** O resultado comporta um
   único conjunto de perfis. Custo se errado: consumidores devem dividir a
   leitura, sem seleção silenciosa do primeiro descritor.
9. **Publicar com rename sem sobrescrita no Windows e `renameat2` no Linux;
   falhar fechado nos demais POSIX.** Rename POSIX comum pode substituir um
   destino vazio. Custo se errado: outros sistemas precisam de uma
   primitiva nativa testada antes de publicar datasets.
10. **Preservar o workspace ignorado até a consolidação/revisão humana G1.**
    Logs, ledger e pacote de revisão são evidências necessárias. Custo se
    errado: manutenção temporária de artefatos locais, preferível à perda
    da trilha de auditoria; não executar limpeza automática.
11. **SDK e terminal reais continuam não verificados.** O usuário recebe
    uma fronteira testada offline com doubles; compatibilidade real exige
    G5 e smoke autorizado separadamente. Custo se errado: incompatibilidade
    de SDK/API ou falha de aquisição descoberta somente nesse gate.
12. **Isolamento físico e aceites externos não são certificados por flags,
    strings ou lease.** Exceção formal e provisionamento humano continuam
    obrigatórios antes de uso real; mismatch do terminal é pós-initialize.
    Custo se errado: tocar terminal operacional/compartilhado antes de
    detectar divergência.
13. **Fixtures não provam profundidade, qualidade nem fidelidade do histórico
    real.** Sem substituir histórico ausente pelo cache recente; a garantia
    limita-se à grade UTC/perfis evidenciados. Custo se errado: janela de
    pesquisa indisponível, datasets bloqueados ou conclusão inválida se os
    limites forem ignorados.
14. **ICT/DST, transições 24×7, carry-in, purga e holdout são futuros.** Não
    encontrar impossibilidade contratual evidente em Review Focus 4–5 não
    prova comportamento nem autoriza adaptadores/avaliação. Custo se errado:
    redesenho contratual posterior ou paridade/fidelidade não suportada.
15. **Campanha, custos, runner, métricas e classificação permanecem fora das
    tarefas 1–5.** Não se alega edge, desempenho líquido ou prontidão de uso.
    Custo se errado: utilidade fim a fim adiada e mudanças na integração
    futura.
16. **Atomicidade/interrupção testadas não certificam perda súbita de energia
    ou durabilidade física.** Não ampliar a promessa sem testes de crash e
    plataforma. Custo se errado: perder commits recentes ou deixar uma
    publicação incompleta após falha de sistema/armazenamento.
17. **Windows é a plataforma exercitada.** `renameat2` Linux e demais SOs
    não foram certificados em execução; publicação não suportada continua
    falhando fechada. Custo se errado: falha de implantação ou defeito de
    lock/publicação específico de plataforma.
18. **Checksums não autenticam o publicador.** Exigir fronteira confiável de
    publicação/armazenamento; um agente que refaz checksums fica fora da
    garantia. Custo se errado: aceitar conteúdo maliciosamente substituído
    com checksums recalculados.
19. **Causas e correções das falhas legadas não entram no lote.** Comparar
    identidades exatas sob o mesmo wrapper e manter a suíte geral vermelha
    explícita. Custo se errado: interação não detectada dentro das falhas
    comuns; igualdade nominal não prova correção global.
20. **Casos finitos não cobrem estresse prolongado/todos os interleavings.**
    Não prometer ausência universal de races ou carga ilimitada; manter uso
    isolado. Custo se errado: race, vazamento, contenção ou falha de
    desempenho sob carga/escalonamento não testados.

## Evidências locais preservadas

Diretório: `.superpowers/sdd/2026-12-01-historical-research/`.

- `progress.md`: checklist, rulings e registros `task-done`.
- `task-1-red.log` a `task-5-red.log`: evidência RED por tarefa.
- `task-1-tests.log` a `task-5-tests.log`: verificação de conclusão.
- `task-5-extra-red.log`, `task-5-extra-green.log` e
  `task-5-integrated.log`: regressões adicionais e suíte integrada.
- `baseline-complete.log` e `baseline-inventory.json`: execução geral da
  base e inventário de 87 falhas/seis arquivos com erro de coleta.
- `final-general.log`: execução geral pré-correções em `5ca92e8`, exit code 1.
- `general-comparison.json`: inventários completos de base/final, hashes dos
  logs e diferenças nominais vazias; delta +95 passed e +1 skipped.
- `review-15bb796..5ca92e8.diff`: pacote de sete commits submetido à revisão.
- `fix-c1-red.log`/`fix-c1-green.log` a
  `fix-i3-red.log`/`fix-i3-green.log`: reprodução e verificação focada dos
  quatro achados, com nomes intermediários `fix-i1-*` e `fix-i2-*`.
- `postfix-research.log`: integrada pós-correções, 139 passed, 1 skipped.
- `postfix-verification-target.txt`: SHA do código verificado após correções.
- `postfix-general.log`/`postfix-general.exitcode.txt`: execução geral
  pós-correções, 87 failed, 1345 passed, 4 skipped, 12 warnings, 6 errors em
  543,60 s, exit 1; separada do resultado anterior em `final-general.log`.
- `postfix-general-comparison.json`: três inventários completos; nenhuma
  falha/erro de coleta novo ou resolvido contra base ou pré-correções.
- `postfix-source-verification.json`: 522 fontes aprovados, zero alterados
  ou ausentes; código/testes research sem diff após o alvo `cfa94b2`.
- `postfix-parser-red.log`/`postfix-parser-green.log`: controle RED→GREEN do
  parser local com os dois logs anteriores, sem alterar o wrapper/produto.
- `consolidate_postfix.py`: utilitário local de consolidação de evidências,
  sem importar o aplicativo, chamar SDK/rede ou editar arquivos de produto.
- `postfix-handoff-verification.log`: verificação final dos documentos,
  inventários, recibo local, links, rulings e preservação dos fontes.
- `offline_pytest.py`: bloqueio de SDK/rede e SQLite operacional redirecionado
  para armazenamento temporário.
- `evidence-sha256.csv`: hashes dos artefatos concluídos; o próprio recibo e
  o ledger mutável ficam excluídos.
- `postfix-evidence-sha256.csv`: novo recibo pós-correções; preserva o recibo
  anterior e exclui o próprio recibo, ledger mutável e logs de consolidação/
  verificação final. A comparação versionada acima contém os três hashes
  dos logs gerais.

Esses artefatos são locais e ignorados pelo Git; o relatório versionado não
deve ser confundido com um arquivamento integral dos logs.

## Condições para qualquer etapa posterior

O término técnico deste lote não autoriza tarefas 6+, merge, push ou live.
G1 exige avaliação humana do arquivo, da aquisição fake, da auditoria e do
freeze. Aquisição MT5 real continua dependente de G5, exceção arquitetural
formal à exclusividade do worker e provisionamento humano de instalação/
data directory exclusivo, com os aceites explícitos.
