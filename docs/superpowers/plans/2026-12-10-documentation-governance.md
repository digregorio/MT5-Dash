# Documentation Governance Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Reorganizar, corrigir e reconciliar a documentação operacional e histórica sem apagar evidências nem alterar o comportamento de produção.

**Architecture:** `docs/STATUS.md` e `docs/DECISIONS.md` serão os dois pontos de verdade, indexados por `docs/README.md`. Documentos datados serão preservados em `history/` ou `forensics/`; guias e template serão corrigidos contra o HEAD e todas as mudanças terminarão em uma evidência versionada.

**Tech Stack:** Markdown, PowerShell, Python 3.14 stdlib, pytest, Node.js test runner, npm/Vite.

**Spec:** `docs/superpowers/specs/2026-12-10-documentation-governance-design.md`

## Global Constraints

- Base: `feature/drex-integration-and-fixes` @ `7c518b8`; documentar qualquer HEAD diferente em vez de assumir.
- Não alterar lógica de produção, não apagar documentos, não ler segredos e não declarar aceite operacional sem evidência.
- Não iniciar MT5, serviços, providers ou browser real; não atualizar o graphify nesta tarefa.
- Não fazer commit, push, `git mv` ou outra mutação Git; usar somente operações de filesystem e leitura Git.
- Manter narrativas históricas; usar banners e addendums datados.
- Checkbox de plano é transcrição de execução, nunca fonte de estado atual.

## Review Focus

- **Template copiado sem edição:** comandos e ntfy devem permanecer fail-closed; verificado pela Task 5.
- **Movimentação de documentos:** nenhum destino pode ficar ausente e nenhum link atual pode apontar para caminho antigo; Tasks 1, 6 e 8.
- **Fotografia histórica confundida com estado atual:** todo movido terá banner e os pontos canônicos terão HEAD/data; Tasks 2 e 6.
- **Documentação que promete comportamento inexistente:** alertas, budget Drex, flat, IA e catch-up serão checados estaticamente nas Tasks 3–5.
- **Runs VP confundidos com aceite:** a contagem local será evidência de ambiente, nunca aprovação; Tasks 2, 4 e 8.

---

### Task 1: Separar fisicamente documentos vigentes e históricos

**Files:**
- Create: `docs/history/`
- Move: os 11 arquivos para `docs/history/` e os 2 relatórios para `docs/forensics/`, exatamente como na seção 6 do spec.

**Interfaces:**
- Consome: inventário aprovado no spec.
- Produz: destinos estáveis usados pelos índices e substituições de links das Tasks 2 e 6.

- [ ] **Step 1: Registrar o preflight**

Run: `git status --short; git rev-parse --short HEAD; git branch --show-current`

Expected: somente o spec/plano desta tarefa e nenhuma alteração desconhecida do usuário. Se houver alteração desconhecida, parar antes de mover arquivos.

- [ ] **Step 2: Mover sem apagar e sem `git mv`**

Criar `docs/history/` e aplicar `Move-Item` aos caminhos do spec. Mover `RELATORIO_ALERTAS_SONOROS.md` para `docs/forensics/2026-10-22-alertas-sonoros.md` e `relatorio-auditoria-codigo-antigo-2026-11-22.md` para `docs/forensics/2026-11-22-auditoria-codigo-antigo.md`.

Expected: 13 destinos criados; nenhum conteúdo excluído.

- [ ] **Step 3: Verificar a movimentação**

Run: script Python stdlib que faz `assert destination.is_file()` e `assert not source.exists()` para os 13 pares do spec.

Expected: `13 moves verified`.

### Task 2: Criar os pontos de verdade e os índices

**Files:**
- Create: `docs/README.md`, `docs/STATUS.md`, `docs/history/README.md`
- Modify: `docs/DECISIONS.md`
- Create: `docs/forensics/2026-12-10-documentation-reconciliation.md`

**Interfaces:**
- Consome: novos destinos da Task 1 e evidências das duas auditorias.
- Produz: estados `accepted|rejected|pending|superseded`, quatro categorias de status e a taxonomia usada por todos os banners.

- [ ] **Step 1: Executar a checagem RED de estrutura**

Run: Python stdlib com asserts de existência para `docs/README.md`, `docs/STATUS.md` e `docs/history/README.md`.

Expected: FAIL por arquivos ausentes antes da criação.

- [ ] **Step 2: Consultar VP sem escrita e sem segredos**

Run: Python stdlib abrindo `file:data/ops.sqlite?mode=ro` via `sqlite3.connect(..., uri=True)`; consultar contagem/min/max de runs `completed` e métricas do run mais recente em `ict_vp_runs`.

Expected: consulta concluída sem escrita; registrar valores reais. Se o banco/tabela estiver indisponível, registrar `unavailable`, não inventar nem criar run.

- [ ] **Step 3: Escrever índices, STATUS, DECISIONS e a evidência inicial**

`STATUS.md` deve conter HEAD/branch/data e as quatro seções do spec, incluindo VP runs como evidência local sem aceite. `DECISIONS.md` deve conter IDs estáveis e os estados aprovados, incluindo a substituição da credencial única e ntfy pendente. Os índices devem explicar a taxonomia e mapear todos os 13 movidos. A evidência começa com escopo, base e consulta VP; resultados finais serão acrescentados na Task 8.

- [ ] **Step 4: Executar a checagem GREEN de estrutura**

Run: asserts para arquivos, cabeçalhos das quatro seções, IDs ADR, presença dos 13 destinos no índice histórico e frase explícita de que runs VP não equivalem a aceite.

Expected: todos os asserts passam.

### Task 3: Corrigir README e quick start operacional

**Files:**
- Modify: `README.md`
- Modify: `QUICK_START.md`

**Interfaces:**
- Consome: `docs/README.md`, `docs/STATUS.md`, `docs/DECISIONS.md`.
- Produz: caminho de entrada coerente para operadores e links para os pontos canônicos.

- [ ] **Step 1: Registrar os sintomas estáticos RED**

Run: buscas por `trades_history.v1.json`, `armada` + `confirmada`, `PRICE_APPROACHING`, lista antiga de três processos e ausência de links para `docs/STATUS.md`.

Expected: ocorrências/ausências confirmadas antes da edição.

- [ ] **Step 2: Reescrever as seções afetadas**

Atualizar pré-requisitos, oito papéis/logs/parada, storage, contrato de idea events, configurações sem consumidor, limitação Drex, candidatos `armada,na_zona`, catch-up `max(ICT_CATCHUP_MINUTES, 2×TF)`, `trade_history.v1.json`, páginas/endpoints, overlay VP e links documentais. Não prometer budget Drex nem eventos de proximidade.

- [ ] **Step 3: Verificar as correções**

Run: asserts textuais para os novos valores/links e ausência de `trades_history.v1.json`, `armada` + `confirmada` e da antiga lista de eventos de proximidade apresentada como ativa.

Expected: PASS; Python 3.14 e os oito papéis estão explícitos.

### Task 4: Corrigir fonte oficial e runbooks IA/VP

**Files:**
- Modify: `docs/OFFICIAL_SOURCE_OF_TRUTH.md`
- Modify: `docs/IA.md`
- Modify: `docs/ICT_VALUE_PROFILE_DIAGNOSTIC.md`

**Interfaces:**
- Consome: estado e consulta VP da Task 2.
- Produz: regras operacionais coerentes para validações posteriores.

- [ ] **Step 1: Atualizar a fonte oficial**

Trocar `py -3` por `py -3.14`, corrigir flat/preconfiguração, `alert_key`, `GET_ASSETS`, `RealtimeScanner`, fontes da aba VP e links para status. Incluir os testes Node VP como validação complementar, não fingir que existe `npm test`.

- [ ] **Step 2: Atualizar IA e VP**

Em IA, marcar v3 como implementado/selecionável e documentar a lacuna de budget Drex. Em VP, acrescentar reconciliação datada com os valores reais da Task 2, mantendo default `{}`, aceite pendente e Fases B/C não implementadas.

- [ ] **Step 3: Verificar estaticamente**

Run: asserts para `py -3.14`, `armada,na_zona` quando aplicável, v3 selecionável, limitação Drex e ausência de qualquer frase que declare aceite VP baseado somente nos runs.

Expected: PASS.

### Task 5: Tornar `.env.example` seguro e coerente

**Files:**
- Modify: `.env.example`
- Modify: `README.md` somente se algum valor/documentação exigir sincronização final.

**Interfaces:**
- Consome: defaults confirmados em `config.py` e inventário da auditoria.
- Produz: template fail-closed e conjunto de chaves usado pela checagem estática.

- [ ] **Step 1: Executar a checagem RED do template**

Run: parser Python stdlib de linhas `KEY=VALUE`, ignorando comentários, com asserts `OPERATIONAL_ALLOW_COMMANDS == "false"`, `NTFY_ENABLED == "false"`, `NTFY_TOPIC == ""` e ausência de `OPERATIONAL_API_OWNS_RUNTIME`.

Expected: FAIL antes da correção; não imprimir valores de `.env` real.

- [ ] **Step 2: Corrigir somente o template**

Aplicar os valores da seção 8 do spec, corrigir o comentário de auto-disable, usar 168 h no calendário e incluir as chaves já documentadas e as opções relevantes de segurança/custo. Documentar a limitação Drex sem afirmar que uma variável crie enforcement inexistente.

- [ ] **Step 3: Executar a checagem GREEN do template**

Run: mesmo parser, mais asserts para `OPERATIONAL_AUTO_DISABLE_WHEN_FLAT=true`, calendário `168`, `ICT_AI_CANDIDATE_STATES=armada,na_zona` e presença das 12 chaves que o README já apresentava.

Expected: PASS.

### Task 6: Reconciliar histórico, planos e referências

**Files:**
- Modify: todos os 13 documentos movidos na Task 1.
- Modify: `docs/forensics/2026-11-27-verificacao-auditoria-ict.md`
- Modify: `docs/forensics/2026-12-02-ict-value-profile-diagnostic-verification.md`
- Modify: `docs/superpowers/plans/2026-11-07-drex-systemone-abc.md` e `2026-11-07-drex-systemone-d.md`.
- Modify: `docs/superpowers/plans/2026-11-08-dashboard-improvements-protections.md`, `2026-11-15-market-context-producer.md` e `2026-11-16-forensic-ict-dst-persistence-plan.md`.
- Modify: `docs/superpowers/specs/2026-11-09-kronos-dash-design.md` e `docs/superpowers/plans/2026-11-09-kronos-dash.md`.
- Modify: `docs/superpowers/specs/2026-11-20-dst-shadow-filter-design.md` e `docs/superpowers/plans/2026-11-20-dst-shadow-filter-plan.md`.
- Modify: `docs/superpowers/specs/2026-12-02-ict-value-profile-diagnostic-design.md`, `docs/superpowers/plans/2026-12-02-ict-value-profile-diagnostic.md`, `docs/superpowers/specs/2026-12-04-ict-value-profile-tab-design.md` e `docs/superpowers/plans/2026-12-04-ict-value-profile-tab.md`.
- Modify: referências Markdown afetadas em `README.md` e `docs/**/*.md`; nunca em `recovered-worktrees/`.

**Interfaces:**
- Consome: destinos da Task 1 e taxonomia da Task 2.
- Produz: histórico navegável sem caminhos antigos e sem checkbox tratado como estado.

- [ ] **Step 1: Inventariar referências antigas**

Run: busca pelos 13 caminhos anteriores em `README.md` e `docs/**/*.md`, excluindo menções deliberadas no mapa de movimentação/evidência.

Expected: lista completa antes das substituições.

- [ ] **Step 2: Aplicar banners e addendums**

Cada movido recebe estado e links canônicos. Aplicar os casos específicos do spec: árvore D: superseded, Kronos rejected, Drex parcial, relatórios “sem commit” como fotografia, addendum `f6b1be0`, nota ICT 27/11 e divergência VP 1403×1406/revisão. Não reescrever os resultados originais.

- [ ] **Step 3: Atualizar referências**

Substituir caminhos antigos pelos destinos exatos, inclusive referências inline `docs/...` e links relativos quando existirem. Atualizar os planos Drex que referenciam seu spec movido.

- [ ] **Step 4: Verificar histórico e referências**

Run: script stdlib que resolve links Markdown locais e busca os caminhos antigos fora das exceções explícitas.

Expected: nenhum arquivo ausente e nenhuma referência operacional ao caminho antigo.

### Task 7: Revisar o diff antes da validação longa

**Files:**
- Review: todos os arquivos alterados; nenhum arquivo novo além dos previstos.

**Interfaces:**
- Consome: Tasks 1–6.
- Produz: diff limpo para a evidência final.

- [ ] **Step 1: Revisar escopo e whitespace**

Run: `git diff --check; git status --short; git diff --stat`

Expected: `git diff --check` sem erros; nenhuma alteração de código de produção, segredo ou arquivo fora do escopo.

- [ ] **Step 2: Revisar semanticamente os pontos críticos**

Ler as versões finais de `STATUS.md`, `DECISIONS.md`, README, fonte oficial e `.env.example`. Confirmar que problemas de código continuam identificados como problemas e que nenhuma aprovação humana foi inventada.

Expected: qualquer divergência encontrada é corrigida antes da Task 8.

### Task 8: Executar validações e fechar a evidência

**Files:**
- Modify: `docs/forensics/2026-12-10-documentation-reconciliation.md`
- Modify: `docs/STATUS.md` somente para registrar data/resultado da verificação real.

**Interfaces:**
- Consome: diff revisado na Task 7.
- Produz: evidência final com comandos, contagens, falhas e limites.

- [ ] **Step 1: Validar estrutura, links e diff**

Run novamente os checks das Tasks 1, 2, 5 e 6 e `git diff --check`.

Expected: todos os checks documentais passam; exceções históricas são explícitas.

- [ ] **Step 2: Executar Python e build**

Run: `py -3.14 -m pytest -q`  
Run: `npm run build`

Expected: comandos executados até o fim; registrar exit code, duração, passed/failed/skipped e build. Se houver falha não relacionada, não alterar produção nesta tarefa: reproduzir/registrar e manter a conclusão limitada.

- [ ] **Step 3: Executar regressões Node da aba VP**

Run: `node --test tests/ict_vp_chart.test.mjs tests/ict_vp_diagnostic.test.mjs tests/ict_vp_navigation.test.mjs`

Expected: registrar resultado real; não converter falha em skip.

- [ ] **Step 4: Fechar a evidência e o STATUS**

Acrescentar comandos/resultados, arquivos movidos, checagens e limites à evidência de 10/12. Atualizar somente a verificação factual de `STATUS.md`; não alterar aceite operacional.

- [ ] **Step 5: Verificação final do working tree**

Run: `git diff --check; git status --short`

Expected: diff sem whitespace errors; apenas documentação, `.env.example`, build ignorado e artefatos deliberadamente criados por esta tarefa. Nenhum commit.
