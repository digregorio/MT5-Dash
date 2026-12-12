# Fase 3 & Fase 5 — Camada de IA Revisora de Contexto (Corrida Multi-Modelo + Drex)

> **Status:** implementada e em operação em **modo sombra** (`ICT_AI_GATE=false`). Reconciliado com a integração em 2026-12-12: v2 é o default, v3 está implementado e é selecionável para braços LLM, o default da central é Drex e os limites locais não são apresentados como aceite live.

A camada de IA avalia setups já detectados pelo motor ICT/SMC (e atua como gate/consulta via Drex no DEMA Supertrend e nos endpoints on-demand), citando apenas campos medidos pelo motor — nunca inventa preços nem sugere tamanho de posição. No pipeline ICT ela opera em **modo sombra**: as revisões aparecem na UI e no Centro de Comando (`/api/ict/ai/command`), mas não filtram nem reordenam sinais até que o gate atinja significância estatística (§Modo Sombra).

## Credenciais

- **Arquivo:** `.env.ai` (na raiz do projeto, gitignored).
- **Variáveis principais (escopo do projeto — nunca `VYCEAI_API_KEY`):**
  - `METATRADER_DASH_AI3_API_KEY` / `METATRADER_DASH_AI3_BASE_URL` (`https://integrate.api.nvidia.com/v1`) — **NVIDIA NIM**, provedor do chat genérico fora da central ICT e de eventuais braços LLM configurados;
  - provedores adicionais/legados mapeados em `services/ai/settings.py`; braços VyceAI e MiniMax foram removidos da central, e modelos removidos não podem ser reativados por configuração antiga;
  - `METATRADER_DASH_AI4_API_KEY` — chave dedicada do modelo de decisão `drex-max-finance` (Nace.AI `/systemone`).
- Chaves nunca aparecem em payload, log, SQLite ou mensagem de erro.

## Arquitetura

```text
EdgeFinder ──▶ services/ai/vyce_client.py ──▶ Provedor LLM primário / fallback NIM
                 ↑
Root ICT worker ─┴─▶ services/ict/ai_reviewer.py ─┬─▶ LLMs (review_v2 default / review_v3 selecionável)
                                                  └─▶ services/ai/drex_adapter.py ──▶ Nace.AI (/systemone)
                                                        ▲
DST risk gate (alert_worker.py) & API (/drex-query, /drex-scan)
```

### Componentes

| Componente | Arquivo | Função |
|---|---|---|
| Credenciais + roteamento | `services/ai/settings.py` | Lazy load de `.env.ai`, mapeamento de provedor primário e fallback por braço. |
| Transporte LLM | `services/ai/vyce_client.py` | POST JSON com `curl/8.5.0` UA, retries (429/5xx), circuit breaker por provedor e budgets persistentes. |
| Adaptador Drex + Policy | `services/ai/drex_adapter.py`, `drex_policy.py`, `drex_state.py` | Chamadas tipadas (`choice`/`score`) ao `/systemone` para revisão ICT (`review_idea`), gate DST (`dst_risk_gate`) e consultas/scan (`query_asset`, `scan_symbol`), carimbadas com `drex-state-v1`. |
| Prompts | `services/ict/prompts/review_v2.py`, `review_v3.py` | v2 default; v3 selecionável para braços LLM. v1/v1b permanecem históricos. |
| Payload + validação | `services/ict/review_payload.py` | Builder v2 default e v3 com contexto, validação estrita de caminhos/números decimais e `input_hash` SHA-256. |
| Reviewer | `services/ict/ai_reviewer.py` | Seleção de candidatos `live`, corrida multi-braço quando configurada, cache por estágio e publicação de `ict_ai_reviewer_status`. |
| Storage | `services/storage/sqlite_store.py` | Tabelas `ict_ai_reviews`, `drex_decisions` e ledger de tentativas/budget. |
| API | `api/main.py` | `/api/ict/ai/status`, `/api/ict/ai/command`, `/api/ict/ai/reviews`, `POST /api/ict/ai/review/{idea_id}`, `POST /api/ict/ai/drex-query`, `POST /api/ict/ai/drex-scan`. |

## Transporte e resiliência (`vyce_client.py`, `drex_adapter.py` & `ai_reviewer.py`)

- **User-Agent:** `curl/8.5.0` (evita bloqueio Cloudflare 1010 no UA padrão do `urllib`).
- **Timeouts por perfil de modelo:** `120s` padrão (`ICT_AI_TIMEOUT`), `150s` para `glm-*` (`ICT_AI_MEDIUM_TIMEOUT`, uma retentativa); `ICT_AI_MAX_TOKENS = 4000`.
- **Fallback transparente:** falha de transporte no provedor primário aciona o modelo equivalente no provedor de fallback quando configurado (`via_fallback` auditado).
- **Circuit breaker:** abre após `5` falhas consecutivas por `900s` (`ICT_AI_CIRCUIT_THRESHOLD`, `ICT_AI_CIRCUIT_COOLDOWN`).
- **Budget dos LLMs:** `vyce_client.chat` chama `runtime.reserve_attempt` com `ICT_AI_MAX_REVIEWS_PER_DAY = 15000`, `ICT_AI_MAX_PER_HOUR = 1000` e o teto diário por braço `ICT_AI_MAX_PER_ARM_PER_DAY = 2500`. `AiReviewer._hour_slot()` também faz a pré-checagem do teto horário global no loop do reviewer, inclusive para Drex.
- **Caminho Drex:** `drex_adapter.review_idea` não usa `vyce_client.chat`; ele chama `_systemone`, que faz sua própria `runtime.reserve_attempt` com os limites diário, horário e por braço antes do POST. Há **testes offline** para essa reserva e para o gate do reviewer, mas isso **não é aceite de enforcement operacional** do Drex, nem validação de provider, quota remota ou cobrança real.
- **Opção legada:** `DREX_BUDGET_UNLIMITED` continua declarada em `config.py`, mas está **sem consumidor** no código atual; não desativa a reserva compartilhada. Sua remoção/reconciliação está pendente em `docs/STATUS.md`.
- **Candidatos automáticos default:** `ICT_AI_CANDIDATE_STATES=armada,na_zona`.
- **Cache por `(input_hash, model)`:** respostas válidas não pagam duas vezes; falhas determinísticas (`invalid`) expiram em `24h` (`ICT_AI_INVALID_CACHE_TTL_HOURS`) e falhas transitórias (`timeout`, `429`, `5xx`, `empty_content`) em `1h` (`ICT_AI_TRANSIENT_CACHE_TTL_HOURS`).

## Payload default (`review_payload.py` — `ict-review-input-v2`)

O payload `ict-review-input-v2` (`SCHEMA_VERSION = 1`) contém exclusivamente medições congeladas na detecção da ideia (23 chaves de topo, sem dados de conta):

- Identificação e estado: `idea_id`, `symbol`, `asset_class`, `direction`, `timeframe`, `confluent_timeframes`, `detected_at_server`, `state`, `setup_score`.
- `levels`: `entry`, `stop`, `zone_top`, `zone_bottom`, `confirmation`, `targets[]` (`name`, `price`, `r`).
- `structure`: `mss_type`, `bars_sweep_to_mss`, `displacement_atr`, `displacement_fvg`, `volume_ratio`.
- `sweep`: `pool`, `pool_class`, `wick_atr`, `raid_bars`.
- `location` (`leg_pct`, `in_ote`) e `zone` (`kind`, `height_atr`, `entered`).
- `htf`: `h4_bias` (`bullish`/`bearish`/`None`), `h4_trend`.
- `liquidity`: `opposing[]`, `beyond_stop[]`.
- `session` (`killzone_at_mss`, `killzone_now` lido de `gates.killzone_active`, `killzone`), `news` (`minutes_to_event`, `event`), `edgefinder` (`direction`).
- `po3`: `phase`, `sequence_ok`, `accumulation_bars`, `manipulation_wick_atr`, `distribution_disp_atr`, `killzone` (quando presente em `features.po3`).
- `volatility`: `atr_ratio`.
- `checklist[]` (6 itens binários, citáveis como `checklist.<id>`) e `stats` (`similar` quando calibrado; `symbol_30d: None`).

> **Implementado e selecionável (`ict-review-input-v3`):** `services/ict/prompts/review_v3.py` e o payload com contexto técnico determinístico já existem. O default permanece **v2** para preservar a corrida histórica; `ICT_REVIEW_PROMPT_VERSION=v3` seleciona `ict-review-input-v3 + review_v3` nos braços LLM. Braços `drex-*` continuam usando sua bateria/versionamento próprios (`drex-ict-battery-v1` ou `drex-ict-verdict-v1`). A análise de origem está em `docs/history/AI_AGENT_LENS_ANALISE_INTEGRACAO.md`; comparação v2×v3 continua em modo sombra e não liga o gate automaticamente.

## Validação estrita (`validate_review`)

- Enums fechados: `verdict ∈ {operar, aguardar, descartar}`, `conviction ∈ {alta, media, baixa}`.
- 1–3 razões e até 3 riscos, cada qual citando caminhos existentes em `_paths(payload)` (incluindo atalhos `checklist.<id>` e listas sem índice).
- **Validação numérica (`_validate_text_numbers`):** todo token com separador decimal (`[.,]\d`) em `reasons`, `risks`, `wait_for`, `invalidation`, `target` e `summary` deve existir em `_numbers(payload)` dentro de `max(tick, |valor| * 1e-4)`; inteiros puros são isentos para evitar falsos `InvalidReview`.
- `summary`: 1–60 palavras.
- Resposta inválida dispara **1 retry** enviando a lista exata de violações (`retry_message`); persistindo erro, grava `status="invalid"`.

## Corrida de modelos e modo sombra (`ai_reviewer.py`)

- **Braço ativo default (`config.py`):** apenas `drex-max-finance`. O MiniMax (`minimaxai/minimax-m3.1-flash`) foi removido da central em 2026-12-09: `ICT_AI_REMOVED_ARMS` o exclui mesmo de `ICT_AI_MODELS` antigo, e os registros operacionais foram tratados por manutenção explícita com tombstone. O MiniMax permanece só como modelo default do chat genérico fora da central.
- **Manutenção seletiva explícita:** `py -3.14 -m services.ict.ai_maintenance --remove-underperformers --dry-run` mostra inventário; sem `--dry-run`, exclui somente os modelos autorizados, sem backup e sem normalizar decisões Drex. A instalação não apaga registros; a aplicação instala tombstones contra escritores antigos. Interrompa os escritores antes da manutenção real.
- **A/B de prompt:** pausado automaticamente enquanto houver `> 1` modelo na corrida. A versão fica fixa na **versão selecionada** — v2 por padrão ou v3 quando `ICT_REVIEW_PROMPT_VERSION=v3` — para não diluir a amostra por braço; Drex mantém sua bateria própria.
- **Modo sombra (`ICT_AI_GATE=false`):** nenhum braço bloqueia sinais no pipeline ICT; a promoção a gate exige amostra rotulada suficiente (`≥ 100` ideias resolvidas em `{alvo, stop}`) e `exp_r(operar) > exp_r(aguardar/descartar)` com IC95 positivo. Drex pode ter policy/gates próprios fora desse pipeline, conforme configuração explícita; isso não transforma a revisão sombra ICT em execução de ordens.

## Testes e execução

```powershell
# Suíte offline do revisor, API de IA e adaptador Drex (usar Python 3.14 neste host)
py -3.14 -m pytest tests/test_ict_ai_reviewer.py tests/test_ict_ai_api.py -q

# Smoke live (requer chaves reais em .env.ai e autorização explícita)
py -3.14 -m pytest tests/test_ict_ai_smoke.py -v

# Execução do worker (iniciado automaticamente pelo run_dashboard.bat)
py -3.14 -u -m services.ict.ai_reviewer
py -3.14 -m services.ict.ai_reviewer --once
```

# Contexto externo: estado e recuperação

O contrato operacional é `shared-contracts/context.v1.json`, publicado pelo EdgeFinder (`schema_version=1`, `contract="context"`). API e alert worker usam o mesmo leitor e `SHARED_CONTEXT_MAX_AGE_SECONDS`. `reason` distingue arquivo ausente/ilegível, JSON/schema inválido, timestamp inválido/futuro, expiração, produtor degradado e ausência de scores vivos; `usable` e `coverage` tornam a disponibilidade explícita. Timestamp de publicação naive legado significa UTC; aware é normalizado para UTC. Qualquer idade negativa é recusada.

O bloco técnico `features.context` (`market-context/v1`, relógio do servidor) é independente. Sua fixture `market_context.v1.json` nunca é fallback vivo. v2 e Drex continuam funcionando sem publicação externa; v3 preserva o bloco técnico e só acrescenta `external_context` quando o leitor o considera usável, com scores fixture excluídos.

Para exportar pelo produtor existente, a partir de `edgefinder-clone`:

```powershell
py -3.14 -m jobs.export_contracts --only context --target ../shared-contracts
```

Antes de iniciar qualquer processo, conferir o job `contracts` e seus erros/últimos timestamps em `edgefinder-clone/data/store/refresh_worker_status.json`, o caminho efetivo `STORE_DIR`, o lock `refresh_worker.lock` e o PID/comando do refresh worker existente. O job periódico já exporta contratos; não iniciar scanner ou refresh worker duplicado. Exportação bem-sucedida não basta: validar schema, timestamp, status de origem e cobertura viva em `/api/context`. API/testes nunca iniciam o produtor. Falha real permanece visível como motivo, não é mascarada por uma fixture ou um status saudável artificial.
