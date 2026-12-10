# DST Shadow Dashboard Integration Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Integrar uma visão somente leitura do experimento DST Shadow à página Estratégias/DEMA, mostrando estado, regras, cobertura e classificações hipotéticas sem alterar sinais, trades, alertas ou Drex.

**Architecture:** Um serviço Python novo será o adaptador de leitura entre `DstShadowStore` e a API. A rota GET `/api/dema-supertrend/shadow` usará os caminhos configurados, abrirá o arquivo experimental somente com `readonly=True`, deduplicará observações pela primeira versão canônica e devolverá uma página limitada por cursor. Um componente React novo será inserido abaixo do DST Board e tratará os estados de carregamento, arquivo ausente, protocolo inválido, vazio e dados disponíveis.

**Tech Stack:** Python, FastAPI, SQLite read-only, pytest, React 19, Vite e os componentes CSS existentes.

**Spec:** `docs/superpowers/specs/2026-11-20-dst-shadow-dashboard-design.md`

## Global Constraints

- Preservar DEMA(200), Supertrend(12, 3.0), entradas, stops, saídas, alertas e gate Drex atuais.
- O dashboard é observabilidade: não aplica filtros, não recomenda promoção e não mostra P/L, médias R ou IC do holdout.
- Usar `config.DST_SHADOW_DB_PATH` e `config.DST_SHADOW_MANIFEST_PATH`; não fixar caminhos no endpoint.
- O GET não pode criar, migrar, escrever ou abrir como gravável o arquivo shadow.
- A coleta permanece opt-in, fail-open e controlada fora do dashboard.
- Contagens de decisão são de observações canônicas de captura; revisões e conflitos são reportados separadamente e não inflacionam os totais.
- O estado do processo da API não deve ser apresentado como estado do worker; sem relógio broker válido, a fase deve ser `indeterminada`.
- Não adicionar dependências npm ou Python.

## Review Focus

- Arquivo inexistente: responder estado `not_collected` sem criar SQLite; coberto em `test_shadow_endpoint_missing_archive_does_not_create_file`.
- Arquivo inválido ou manifesto incompatível: responder erro de protocolo seguro, sem traceback nem derrubar a API; coberto em `test_shadow_endpoint_rejects_invalid_archive`.
- Observação revisada/conflito: contar apenas a primeira observação canônica por identidade e expor revisão à parte; coberto em `test_shadow_summary_deduplicates_revisions`.
- Cursor fora da página e limite excessivo: limitar a requisição e retornar `next_after_id` estável sem duplicar itens; coberto em `test_shadow_endpoint_paginates_observations`.
- Relógio broker ausente/ inválido: não inventar fase; responder `indeterminate`; coberto em `test_shadow_phase_is_indeterminate_without_valid_capture_clock`.

---

### Task 1: Adaptador de leitura e resumo DST Shadow

**Files:**
- Create: `services/dst_shadow_dashboard.py`
- Test: `tests/test_dst_shadow_dashboard.py`

**Interfaces:**
- Consumes: `config.DST_SHADOW_DB_PATH`, `config.DST_SHADOW_MANIFEST_PATH`, `DstShadowStore`, `load_manifest`, `broker_time`.
- Produces: `read_dashboard(*, db_path: Path, manifest_path: Path, after_id: int = 0, limit: int = 25) -> dict`.

- [ ] **Step 1: Escrever testes de contrato do adaptador**

  Criar fixtures temporárias com `DstShadowStore`, manifesto válido e batches/observações; verificar os cinco casos listados em Review Focus, além de resposta vazia para arquivo ausente e labels `kept`, `rejected` e `unknown` preservados.

- [ ] **Step 2: Rodar os testes para confirmar RED**

  Run: `python -m pytest tests/test_dst_shadow_dashboard.py -q`

  Expected: FAIL porque `services.dst_shadow_dashboard` e `read_dashboard` ainda não existem.

- [ ] **Step 3: Implementar `read_dashboard`**

  Validar caminhos antes de abrir; carregar e validar o manifesto; para arquivo ausente retornar um payload estável com `available: false`, `status: "not_collected"`, `items: []` e nenhuma criação de arquivo. Para arquivo disponível, abrir `DstShadowStore(path, readonly=True, manifest=manifest)`, ler metadados/cobertura e batches sem mutação.

  O resumo deve conter `protocol`, `availability`, `phase`, `rules`, `coverage`, `observations` e `read_only: true`. Em `coverage`, incluir registros brutos, bytes/snapshots, `latest_capture_at`, contagens canônicas por candidato/decisão e conflitos. A observação canônica é a de menor `id` por `observation_identity`; a página deve retornar `items` com identidade, `features`, `decisions`, `unknown_reasons`, `recorded_at` e `next_after_id`. Limitar `limit` ao máximo fixo do serviço.

  Derivar a fase somente do timestamp broker-local mais recente e válido em batch/snapshot e das janelas do manifesto; sem timestamp válido, retornar `key: "indeterminate"`. Não calcular nem incluir métricas de R, recomendação, replay ou reconciliação.

- [ ] **Step 4: Rodar os testes para confirmar GREEN**

  Run: `python -m pytest tests/test_dst_shadow_dashboard.py -q`

  Expected: todos os testes do adaptador passam.

- [ ] **Step 5: Commitar o adaptador**

  ```bash
  git add services/dst_shadow_dashboard.py tests/test_dst_shadow_dashboard.py
  git commit -m "feat: add read-only DST shadow dashboard summary"
  ```

### Task 2: Endpoint FastAPI de observabilidade

**Files:**
- Modify: `api/main.py` junto às rotas `/api/dema-supertrend/*`
- Test: `tests/test_dst_shadow_dashboard_api.py`

**Interfaces:**
- Consumes: `read_dashboard` da Task 1 e query parameters `after_id`, `limit`.
- Produces: `GET /api/dema-supertrend/shadow?after_id=0&limit=25` com o contrato do adaptador e HTTP 200 para arquivo ausente.

- [ ] **Step 1: Escrever testes da rota**

  Usar `TestClient`, monkeypatch dos caminhos de `api.main.config` e um arquivo temporário. Verificar resposta 200 em arquivo ausente, `read_only`, paginação, erro seguro para manifesto/arquivo inválido e que a chamada não cria o banco. Verificar também que limite negativo/alto é rejeitado ou normalizado segundo o contrato escolhido, nunca permitindo leitura sem limite.

- [ ] **Step 2: Rodar os testes para confirmar RED**

  Run: `python -m pytest tests/test_dst_shadow_dashboard_api.py -q`

  Expected: FAIL porque a rota ainda não existe.

- [ ] **Step 3: Implementar a rota**

  Adicionar `@app.get("/api/dema-supertrend/shadow")` ao grupo DST. Declarar `after_id` e `limit` como query parameters com defaults seguros e teto definido pelo adaptador. Delegar toda a leitura a `read_dashboard`; converter `FileNotFoundError` em estado `not_collected` e erros de protocolo em HTTP 503 com mensagem curta e campo `code`, sem expor caminhos internos ou traceback.

- [ ] **Step 4: Rodar os testes da rota e o contrato existente**

  Run: `python -m pytest tests/test_dst_shadow_dashboard.py tests/test_dst_shadow_dashboard_api.py tests/test_api_contract.py -q`

  Expected: todos passam.

- [ ] **Step 5: Commitar a API**

  ```bash
  git add api/main.py tests/test_dst_shadow_dashboard_api.py
  git commit -m "feat: expose DST shadow dashboard read API"
  ```

### Task 3: Componente React e integração à página DEMA

**Files:**
- Create: `src/components/DstShadowPanel.jsx`
- Modify: `src/pages/Strategies.jsx`
- Modify: `src/styles.css` apenas se os componentes existentes não cobrirem o layout responsivo do painel

**Interfaces:**
- Consumes: `GET /api/dema-supertrend/shadow` e componentes `api`, `Badge`, `Panel`, `Table`, `num` de `src/lib.jsx`.
- Produces: painel visual abaixo do `DstBoard`, sem novo item de navegação e sem controles de ativação.

- [ ] **Step 1: Definir os estados visuais e o contrato de texto**

  O painel deve ter título “DST Shadow — observabilidade”, aviso persistente “somente observação; não bloqueia alertas, trades ou Drex”, status de arquivo/fase, regras chop/spike/combined, métricas de cobertura e tabela paginada de observações. Traduzir decisões para “seria mantida”, “seria rejeitada” e “dados insuficientes”; não usar cor como único indicador e não usar emoji como ícone estrutural.

- [ ] **Step 2: Implementar `DstShadowPanel`**

  Fazer polling independente em intervalo de 30s, mantendo o `DstBoard` funcional mesmo se a rota falhar. Tratar `not_collected`, `available`, protocolo inválido, loading, erro e vazio. Implementar anterior/próxima com `after_id`, desabilitar controles durante carregamento e mostrar contagens canônicas por candidato. Não incluir botão de habilitar, editar configuração, exportar ou executar análise.

- [ ] **Step 3: Inserir o painel em `Strategies.jsx`**

  Renderizar `<DstShadowPanel />` imediatamente após `<DstBoard />`, mantendo o quadro DEMA, console, backtest e ledger na mesma ordem funcional. Não alterar as props nem a lógica dos sinais existentes.

- [ ] **Step 4: Validar build e revisão visual estática**

  Run: `npm run build`

  Expected: build Vite concluído sem erros. Revisar que o painel usa o tema existente, não causa overflow no layout responsivo e mantém leitura acessível por texto, estados `aria-live` para atualização/erro e controles nativos de paginação.

- [ ] **Step 5: Commitar o frontend**

  ```bash
  git add src/components/DstShadowPanel.jsx src/pages/Strategies.jsx src/styles.css
  git commit -m "feat: show DST shadow observability in strategy dashboard"
  ```

### Task 4: Verificação integrada e documentação operacional

**Files:**
- Modify: `docs/experiments/dst-shadow-v1.md`
- Test: comandos de backend e frontend existentes

- [ ] **Step 1: Executar a suíte focada**

  Run: `python -m pytest tests/test_dst_shadow_filters.py tests/test_dst_shadow_store.py tests/test_dst_shadow_capture.py tests/test_dst_shadow_replay.py tests/test_dst_shadow_analysis.py tests/test_dst_shadow_cli.py tests/test_dst_shadow_dashboard.py tests/test_dst_shadow_dashboard_api.py tests/test_api_contract.py -q`

  Expected: zero falhas.

- [ ] **Step 2: Executar o build frontend**

  Run: `npm run build`

  Expected: exit code 0.

- [ ] **Step 3: Atualizar o runbook**

  Documentar a rota de observabilidade, o significado das contagens de captura, a fase `indeterminada`, o fato de que o dashboard não mostra performance nem altera o DST e o comando para consultar o relatório CLI oficial.

- [ ] **Step 4: Rodar `git diff --check` e revisar o status**

  Run: `git diff --check` e `git status --short`.

  Expected: sem whitespace errors; somente arquivos da integração e documentação intencionalmente modificados.

- [ ] **Step 5: Commitar documentação e verificação**

  ```bash
  git add docs/experiments/dst-shadow-v1.md
  git commit -m "docs: describe DST shadow dashboard observability"
  ```

## Self-review

- **Cobertura da especificação:** leitura configurável/read-only (Tasks 1–2), fase indeterminada sem relógio (Task 1), contagens canônicas e revisões separadas (Task 1), paginação limitada (Tasks 1–3), estados de erro/vazio/carregamento (Task 3), ausência de performance no dashboard e preservação do CLI (Tasks 1 e 4), sem controles operacionais (Task 3).
- **Tipos/contratos:** `read_dashboard` produz o payload consumido diretamente pela rota e pelo componente; `after_id`/`limit` têm o mesmo significado em todas as camadas.
- **Proporção:** quatro tarefas independentes com ciclos de teste próprios; nenhum replay, cálculo estatístico ou alteração de sinal foi incluído.
