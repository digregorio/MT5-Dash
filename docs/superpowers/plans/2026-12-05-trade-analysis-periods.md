# Trade Analysis Periods Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Abrir a análise nos últimos 30 dias e sincronizar períodos recentes, indicadores e uma curva de resultado com origem em zero.

**Architecture:** Reutilizar os filtros `date_from`/`date_to` e o relatório de `/api/trade-analytics`. Isolar cálculos de calendário em um módulo puro; manter a seleção em `Analysis` e adicionar limites opcionais ao SVG compartilhado, sem afetar consumidores existentes.

**Tech Stack:** React 19, Vite 8, SVG, CSS existente, Node test runner e pytest.

**Spec:** `docs/superpowers/specs/2026-12-05-trade-analysis-periods-design.md`

## Global Constraints

- Preservar React/Vite, SVG, estilos existentes, filtros por conta/corretora/ativo/sessão/direção e separação por moeda. Sem novas dependências.
- Não alterar sincronização MT5, persistência, análise de IA, cálculo financeiro da API ou outras páginas.
- Não sobrescrever alterações preexistentes no workspace; em especial `api/main.py` e `tests/test_trade_analytics_periods.py` já estão modificados.
- Janelas móveis incluem hoje: início = hoje menos N−1 dias, fim = hoje. Mês atual = dia 1 até hoje.

## Review Focus

- Virada de mês/ano, ano bissexto e DST não podem deslocar as datas locais (Task 1).
- Edição manual e datas invertidas não podem deixar o atalho ativo incorreto nem enviar consultas inválidas (Task 2).
- Respostas atrasadas e atualização manual não podem mostrar dados de outro período como atuais (Task 2).
- Zero ou um trade, perdas e curvas limitadas não podem apagar o primeiro resultado ou produzir coordenadas inválidas (Task 3).
- Estado vazio e múltiplas moedas mantêm controles utilizáveis sem inventar resultado consolidado (Tasks 2–3).

---

### Task 1: Períodos de calendário testáveis

**Files:** Create `src/pages/analysisPeriods.js`; test `tests/analysis_periods.test.mjs`.

**Interfaces:** Export `ANALYSIS_PERIODS` (opções com chaves `7d`, `10d`, `30d`, `month`, `custom`), `periodDates(period, now = new Date()) -> {date_from, date_to}` para períodos predefinidos, e `validDateRange(date_from, date_to) -> boolean`. Personalizado é estado da interface, não uma janela calculada.

- [x] Escrever testes com `node:test` e `assert/strict`: em 05/12/2026, 30 dias = `2026-11-06` → `2026-12-05`, 10 dias = `2026-11-26`, 7 dias = `2026-11-29`, mês = `2026-12-01`; incluir 01/01, 01/03/2024, horário local próximo de meia-noite, DST e intervalo invertido/aberto.
- [x] Executar `node --test tests/analysis_periods.test.mjs`; confirmar falha por módulo ausente.
- [x] Implementar as funções com construção/formatação de datas locais; não usar `toISOString().slice(0, 10)`.
- [x] Reexecutar o teste; exigir aprovação de todos os casos, incluindo `TZ=America/New_York` em subprocesso para DST.

### Task 2: Uma seleção de período para toda a análise

**Files:** Modify `src/pages/Analysis.jsx`, `src/styles.css`; create `tests/analysis_ui.test.mjs`.

**Interfaces:** Consumir Task 1. Inicializar `filters` com `periodDates('30d')`; manter `period` selecionado e callback `selectPeriod(key)` compartilhado por atalhos e seletor do gráfico. Consultas de analytics e trades consomem os mesmos filtros.

- [x] Criar testes de hooks/render seguindo `tests/ict_ui_races.test.mjs` e `tests/ai_command.test.mjs`: primeira consulta tem datas de 30 dias; cada seleção atualiza ambas as consultas sem perder conta/ativo; edição manual seleciona `custom`; intervalo invertido impede consulta; controles continuam acessíveis no estado vazio e `mixed_currency`.
- [x] Acrescentar testes de resposta atrasada após mudar período e de Atualizar concorrendo com a busca automática: apenas a seleção/requisição atual pode publicar relatório, trades, erro e fim do loading.
- [x] Executar `node --test tests/analysis_ui.test.mjs`; verificar falhas pelos comportamentos ausentes.
- [x] Implementar seleção compartilhada, validação, identidade da requisição/seleção e estados de carregamento/erro. Não rotular relatório antigo com datas novas. Identificar o strip calendário existente como histórico geral e não alterar os períodos da IA.
- [x] Adicionar CSS restrito à análise: controles com quebra de linha, estado ativo/`aria-pressed`, foco visível e área de toque de pelo menos 44px. Seletor com label acessível; datas continuam editáveis em Personalizado.
- [x] Reexecutar testes das Tasks 1–2; confirmar aprovação.

### Task 3: Evolução do resultado e verificação integrada

**Files:** Modify `src/lib.jsx`, `src/pages/Analysis.jsx`; create `tests/analysis_curve.test.mjs`.

**Interfaces:** Estender `EquityLine({ points, currency = 'USD', dateFrom, dateTo })` com limites opcionais; manter o contrato antigo quando ausentes. `points` preserva os valores de `cumulative_profit` e `drawdown` do relatório. `Analysis` fornece limites e apresenta `summary.net_profit` no cabeçalho, sem obter saldo da conta.

- [x] Escrever testes SVG via transformação JSX do Vite e `renderToStaticMarkup`: origem zero; primeiro trade +120 permanece +120; perdas −40 são negativas; único trade e curva plana não geram NaN/Infinity; nenhum ponto tem estado vazio; último valor de uma curva limitada com cumulativo 5.000 continua 5.000, sem rebasear/re-somar o tail.
- [x] Acrescentar teste do fluxo API existente em `tests/test_trade_history_analytics.py`: filtrar um ganho antigo de 9.000 fora do recorte e trades +120/−40 nos limites inclusivos; `analyze` retorna resultado/último cumulativo 80. Sem alterar o cálculo financeiro.
- [x] Executar `node --test tests/analysis_curve.test.mjs` e o teste pytest novo; confirmar que a nova expectativa de apresentação falha antes da mudança de SVG.
- [x] Implementar origem explícita e datas do intervalo selecionado, com geometria finita em casos degenerados; preservar o pico de drawdown existente. Usar título e texto exatos da spec, destacar resultado líquido, e posicionar o gráfico antes dos diagnósticos detalhados. Não renderizar curva consolidada com moedas diferentes.
- [x] Executar `node --test tests/analysis_periods.test.mjs tests/analysis_ui.test.mjs tests/analysis_curve.test.mjs`, `python -m pytest tests/test_trade_history_analytics.py tests/test_trade_analytics_periods.py -q` e `npm run build`; registrar resultados.
- [x] Revisar diff e testar no navegador, se disponível: 7/10/30 dias, mês atual, personalizado, troca rápida, estado vazio, múltiplas moedas e largura de 375px. Separar o que foi observado no navegador do que foi coberto somente por teste automatizado.
- [x] Solicitar revisão final; commits apenas dos arquivos desta tarefa se autorizados, nunca das alterações preexistentes.

## Execução e acompanhamento

- [x] Design aprovado e registrado.
- [x] Plano revisado contra a spec: todos os comportamentos e cinco focos de revisão possuem tarefas/testes correspondentes.
- [x] Usuário revisou plano e escolheu execução nativa ou por subagentes.
- [x] Tasks 1–3 implementadas e verificadas.
- [x] Revisão independente recebida e classificada; dois achados Important corrigidos com regressões RED→GREEN, sem achados Critical ou Minor.
- [x] Preservar branch e pasta atuais, sem commit, push ou merge, conforme a decisão do usuário.
- [x] Registrar resultado do último pytest completo após as correções de revisão.

## Evidências de verificação

- Node completo após revisão: 96/96, incluindo 20 testes de períodos, consultas e curva.
- Analytics Python: 17/17; pytest completo após as correções de revisão: 1.502 aprovados e 3 ignorados (367,39s).
- `npm run build` aprovado; `git diff --check` sem erros.
- Navegador: quatro atalhos, seletor compartilhado, personalizado, intervalo invertido e período futuro vazio; gráfico e resultado reais em USD. Moedas mistas verificadas apenas por teste automatizado.
- Responsividade: viewport 375px, página 375px, gráfico 339px, controles dentro do viewport; tabelas com rolagem interna. Tabs de verificação fechados.
- Revisão independente concluída: intervalos totalmente abertos preservam origem zero e um trade visível; sincronização atualiza a seleção mais recente após mudar filtros. Regressões automatizadas passaram. Navegador também confirmou Personalizado com ambas as datas vazias e primeiro ponto na linha zero; casos de trade único e troca de filtro durante sync foram verificados automaticamente, sem acionar sincronização MT5 real.
- Alterações continuam sem commit, preservando o trabalho preexistente. Verificações finais concluídas, sem pendências de revisão.
