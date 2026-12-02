# Integração — métricas históricas, etapa 10

Data: 2 de dezembro de 2026. **Estado: gates técnicos concluídos; transporte
pendente.** Este registro será encerrado apenas após verificar os hashes remotos.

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
- A integração será fast-forward remoto não forçado, com revisão de ancestralidade
  e comparação de refs. Não moverá a branch local do destino; reconciliação local
  fica com o usuário depois de preservar seu trabalho.
- Nenhuma instalação, campanha, MT5 real, credencial injetada, mudança live,
  aprovação G2/G3 ou implementação das etapas 11–14.

## Evidências e limpeza

O recibo técnico `2026-12-02-offline-metrics-sha256.csv` sela as evidências
anteriores ao transporte. Este registro e o checklist de integração são
deliberadamente excluídos daquele recibo enquanto mutáveis; seu fechamento terá
recibo separado, sem invalidar o primeiro. O ledger também é mutável e retido.

O workspace é gerenciado pelo host e contém evidências irrecuperáveis por Git
sozinho; será preservado. Branches e worktrees existentes serão mantidos.
Não há exclusão genérica de scratch, cache ou dados. Nenhum temporário
descartável foi enumerado para exclusão até este preflight.
