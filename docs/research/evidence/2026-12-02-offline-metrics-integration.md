# Integração — métricas históricas, etapa 10

Data: 2 de dezembro de 2026. **Estado: push da pesquisa e fast-forward remoto
do destino concluídos e verificados.** O checkout local sujo foi preservado.

## Preflight e limites

- Origem autorizada: `https://github.com/digregorio/MT5-Dash.git`.
- Branch de pesquisa: `research/historical-offline-g1`.
- Destino autorizado: `feature/drex-integration-and-fixes`.
- Destino remoto observado antes do transporte:
  `15bb796614e10c74b12a97e7f1a5bbcef58a29df`, ancestral da pesquisa.
- Código pós-correção verificado:
  `0c960fb99175eb51c04172e4866f1de2b43153f8`.
- Pesquisa: 486 passed, 1 skipped, exit 0. Geral: 87 failed, 1692 passed,
  4 skipped, 11 warnings, 6 errors, exit 1. Inventário nominal de falhas/erros
  idêntico ao original, 7A e 7–9; o projeto não é declarado verde.
- O checkout local do destino conserva HEAD `15bb796` e seus 46 caminhos sujos
  ou não rastreados, sem stash, reset, checkout, sobrescrita ou alteração do index.
- A integração foi fast-forward remoto não forçado, com revisão de ancestralidade
  e comparação de refs. Não moveu a branch local do destino; reconciliação local
  fica com o usuário depois de preservar seu trabalho.
- Nenhuma instalação, campanha, MT5 real, credencial injetada, mudança live,
  aprovação G2/G3 ou implementação das etapas 11–14.

## Transporte efetivamente verificado

Em `2026-12-02T09:42:22.2464671Z`, ambas as refs remotas foram observadas em
`9a917e036f65404d9b344bc6616058de89ecc480`, commit que publica o handoff,
a revisão integral e as evidências técnicas. Antes do transporte, a origem e
a ancestralidade foram revalidadas; o working tree de pesquisa estava limpo.

Comandos executados, ambos com exit 0:

```text
git push --porcelain origin HEAD:refs/heads/research/historical-offline-g1
git push --porcelain origin HEAD:refs/heads/feature/drex-integration-and-fixes
git ls-remote --heads origin research/historical-offline-g1 feature/drex-integration-and-fixes
```

A pesquisa foi criada na origem; o destino avançou de `15bb796` para `9a917e0`
por fast-forward. Não houve merge commit, force-push, PR nem atualização do
checkout local do destino. O PowerShell embrulhou o progresso de Git em stderr
como NativeCommandError no primeiro log, mas exit codes e refs confirmam sucesso.

Este encerramento é documental e posterior à integração inicial. Seu commit
seguinte também deve ser publicado nas duas refs, com os hashes observados em
`.superpowers/sdd/2026-12-02-historical-metrics/integration-final-result.json`.
O hash de um commit não pode ser inserido no próprio conteúdo que ele identifica;
o recibo externo e a entrega final registram o HEAD documental efetivo.
As fontes continuam iguais a `0c960fb`; não se repetem as suítes por documentação.

## Evidências e limpeza segura

O recibo técnico `2026-12-02-offline-metrics-sha256.csv` sela as evidências
anteriores ao transporte: 45 entradas, SHA-256
`eae14dbda553ec8b53d42214bb56b11695f6de33d4eaa95c8da21e8cd14a0cb3`.
Este registro e o checklist vivo foram deliberadamente excluídos daquele recibo
enquanto mutáveis. Seu fechamento fica em
`2026-12-02-offline-metrics-integration-sha256.csv`, sem invalidar o primeiro.
O ledger permanece mutável e retido; um snapshot de fechamento é selado.

O workspace é gerenciado pelo host e contém evidências irrecuperáveis por Git
sozinho; foi preservado. Branches e worktrees existentes foram mantidos.
Não há exclusão genérica de scratch, cache ou dados. Nenhum temporário
descartável foi encontrado para exclusão: a cópia temporária dos testes I1 é
fonte da evidência RED e está selada; logs, scripts e snapshots são evidências.
**Nenhum arquivo foi apagado.** Isso atende à limpeza restrita sem destruir dados.

A preservação pós-push verificou novamente 1.330 arquivos herdados e todos os
46 caminhos locais sujos/não rastreados, com HEAD/status inalterados. O inventário
dos seis worktrees conserva os cinco alheios; só o HEAD da pesquisa pode avançar
com os commits desta entrega. Não houve stash, reset, remoção de branch/worktree
ou limpeza de caches compartilhados. O próximo trabalho exige autorização nova;
G2/G3 e etapas 11–14 continuam fora desta entrega.
