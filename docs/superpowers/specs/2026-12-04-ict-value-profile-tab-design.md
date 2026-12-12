# Value Profile — nova aba e simplificação da UX

> **Reconciliação (2026-12-10):** `integrated` em `7c518b8`. O desenho está no HEAD; validação visual/operacional real permanece separada. Consulte `docs/STATUS.md` e o runbook VP.

Data: 2026-12-04.

## Intenção

Devolver protagonismo aos alertas ICT/SMC, que hoje ficam abaixo de um painel extenso de diagnóstico, e mover a análise Value Profile para uma aba própria, com hierarquia visual orientada por tarefa. A captura da UI atual confirmou que o diagnóstico ocupa toda a primeira dobra da página ICT.

## Objetivos

- Remover o painel Value Profile da aba **Alertas ICT/SMC**.
- Criar a aba lazy `#vp`, rotulada **Value Profile**, na navegação existente.
- Na nova aba, mostrar inicialmente apenas: início/execução, progresso, cobertura, comparação primária e conclusão.
- Recolher por padrão: observações/exclusões, métricas secundárias e histórico/Fases B/C.
- Ao abrir uma observação, navegar para `#ict/<idea_id>` e preservar a execução selecionada para a camada VP no gráfico.
- Manter controller, endpoints, estatística, estados parciais e acessibilidade existentes.

## Não objetivos

- Não alterar cálculos, runner, banco, configuração de ativos ou contratos HTTP.
- Não mudar alertas, notificações, pools, score ou as Fases B/C.
- Não adicionar dependências ou criar outra instância do gráfico ICT.

## Abordagens

1. **Aba dedicada com seções recolhidas (escolhida).** Separa operação diária de pesquisa estatística e reduz a carga visual nas duas abas.
2. **Somente recolher o painel atual na aba ICT.** Menor alteração, mas continuaria misturando operação e investigação.
3. **Mover o painel para o fim da aba ICT.** Recupera a primeira dobra, mas conserva uma página longa e com excesso de informações.

## Desenho aprovado

### Alertas ICT/SMC

Permanece com ideias, gráfico, resultado medido, feed e universo. O componente `ValueProfileDiagnostic` deixa de ser renderizado nessa página. A camada VP no gráfico continua disponível e lê a execução persistida da sessão.

### Value Profile

Ordem visual:

1. cabeçalho, início, estado, progresso e cobertura;
2. seleção de execução/fonte/braço e comparação primária com conclusão;
3. `<details>` **Observações e exclusões**;
4. `<details>` **Diagnósticos secundários**;
5. `<details>` **Execuções anteriores e continuações**.

A seleção de execução continua persistida em `sessionStorage` sob `ict_vp_run_id`. Abrir uma observação navega para a ideia na aba ICT; o gráfico usa essa mesma execução em `vp_run_id`.

## Restrições e aceite

- React 19 + Vite 8, lazy import e `TabErrorBoundary`/`Suspense` atuais.
- TDD para navegação e persistência; testes Node, build e Chromium sintético.
- Em Alertas ICT, nenhum painel Value Profile antes das ideias.
- Na aba VP, somente a visão principal fica expandida por padrão; secundários/histórico ficam recolhidos até ação do usuário.
- Layout sem overflow em 390 px e 1440 px, foco/ARIA preservados e zero exceções no browser.
- Operação e resultados reais não são alterados; esta é uma mudança exclusivamente de apresentação/navegação.
