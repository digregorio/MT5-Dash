# ICT — fechamento das pendências operacionais da Fase 4

## Intenção

Fechar as pendências explicitamente registradas em
`docs/forensics/2026-11-27-verificacao-auditoria-ict.md`, sem reabrir as
correções já validadas: feed paginado, carregamento sob demanda, avaliação
de índices, observabilidade por canal e classificação de watermark com
regras de sessão.

## Objetivos

- Expor no feed ICT uma página estável com `items`, `offset`, `limit`,
  `total` e `has_more`, mantendo os filtros existentes no servidor.
- Mostrar navegação de página e contagem total na UI, evitando que respostas
  antigas substituam uma seleção mais recente.
- Fazer as páginas React pesadas carregarem sob demanda, preservando o
  estado e o error boundary da navegação.
- Medir consultas críticas com `EXPLAIN QUERY PLAN` em SQLite temporário e
  adicionar somente índices que eliminem scans/sorts comprovados.
- Expor contagens de outbox agrupadas por canal e estado, sem afirmar
  confirmação humana.
- Permitir regras de sessão por ativo/timeframe no classificador de
  watermark; quando não houver regra, preservar o comportamento atual.

## Não objetivos e restrições

- Não ativar gates, não enviar notificações reais e não alterar bancos
  operacionais.
- Não prometer exatamente-uma-entrega, lucratividade, calendário completo de
  feriados ou E2E visual de navegador sem execução correspondente.
- Não mudar contratos de lifecycle, replay, DST ou pesquisa já corrigidos.

## Abordagens consideradas

1. **Correção mínima incremental (escolhida):** estender a consulta existente
   com paginação/contagem, adicionar um componente de paginação, usar
   `React.lazy`, medir planos antes de criar índices e tornar regras de sessão
   opcionais. Tem menor risco de regressão e preserva compatibilidade.
2. **Novo endpoint/feed separado:** criaria um contrato paralelo e duplicaria
   filtros e ordenação. Facilita uma migração futura, mas aumenta o risco de
   divergência e não é necessário para o requisito.
3. **Reescrita do dashboard e armazenamento:** permitiria reorganizar tudo,
   mas ampliaria muito o escopo, dificultaria a revisão e não é justificável
   pelas pendências identificadas.

## Decisões de implementação

- A ordenação será determinística por `id DESC`; `total` será calculado com os
  mesmos filtros da página, na mesma transação de leitura. Uma âncora
  `snapshot_id` limita os IDs nas páginas seguintes; atualizar explicitamente
  o feed inicia um novo snapshot. Exclusão/retenção pode encolher o conjunto
  e será tratada por clamp/refetch, sem prometer snapshot histórico imutável.
- O filtro aditivo `category=ideas|structure|all` preserva o significado atual:
  `ideas` é `IDEA_*`; `structure` é todo o restante. O filtro exato `type`
  continua compatível. `list_alerts` mantém seu retorno em lista.
- O frontend usará uma chave de requisição derivada de filtros e offset,
  abortará requisições substituídas e manterá a página válida ao atualizar.
- O code splitting será aplicado às páginas de navegação, com fallback
  acessível e boundary existente. Preserva o estado do App e o comportamento
  atual de desmontar/reiniciar estado local quando a aba muda.
- A análise de índices será um teste/documento reproduzível; índices só serão
  adicionados se o plano e o perfil de consulta demonstrarem benefício.
- O resumo de outbox agrega `payload.delivery.channel_status` (ou seu alias
  `channel_receipts`, nunca ambos), por canal/estado. Registros sem recibos
  ficam em `unknown`, sem reinterpretar `delivered`. Contagens de canais não
  representam número de registros únicos.
- Regras de sessão serão configuração JSON opcional por símbolo broker ou
  canônico, com timezone e janelas semanais explícitas, exceções por data e
  possível override por timeframe. Worker e API usam o mesmo helper puro.
  Sem regra, preservam o comportamento atual. A sessão não transforma uma
  conexão degradada em sucesso: saúde de aquisição e progresso continuam
  separadas. O progresso esperado respeita reabertura/intervalos antes da
  primeira barra completa; não haverá calendário presumido do corretor.

## Revisão e aprovação

Escopo aprovado pelo usuário com “prossiga”. Revisão de construção independente
identificou os contratos acima; as decisões mínimas foram explicitadas como
escolhas de implementação, preservando o comportamento existente. Não há
autorização para restart, backup do banco real, commit ou provedores reais.

## Aceite

Os testes de regressão devem cobrir paginação/total e filtros, corrida de
respostas na UI, carregamento lazy, planos SQL, agrupamento da outbox e
sessões aberta/fechada/intervalo. A suíte Python, os testes Node, o build e o
`git diff --check` devem passar. O relatório de verificação será atualizado
com os resultados e limites que permanecerem.
