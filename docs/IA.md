# Fase 3 — IA/VyceAI (DeepSeek V4.1) como Revisor de Contexto

> **Status:** Implementada e validada (24/10/2026). Modo sombra ativo.

A Fase 3 adiciona uma revisora de contexto baseada em IA (DeepSeek V4.1 via VyceAI) ao pipeline ICT/SMC.
Ela avalia setups já detectados pelo motor, citando apenas os campos que o motor mediu — nunca inventa preços
nem sugere posição. Começa em **modo sombra**: a opinião aparece na UI, mas não filtra nem reordena nada até
ativar o gate (§3.5).

## Credencial

- **Arquivo:** `.env.ai` (na raiz do projeto, gitignored)
- **Variáveis (scopo do projeto — nunca `VYCEAI_API_KEY`):**
  - `METATRADER_DASH_AI_API_KEY` — a chave
  - `METATRADER_DASH_AI_BASE_URL` — `https://vyceai.com/v1` (padrão)
  - `METATRADER_DASH_AI_MODEL` — `deepseek-v4.1` (padrão)
- **Aliases root:** `config.py` expõe `AI_API_KEY` / `AI_BASE_URL` / `AI_MODEL`
- A chave nunca aparece em payload, log ou mensagem de erro.

## Arquitetura

```
Edgefinder ──▶ services/ai/vyce_client.py ──▶ VyceAI (https://vyceai.com/v1)
                 ↑
Root ICT worker ──┘
(ambos usam a mesma credencial)
```

### Componentes

| Componente | Arquivo | Função |
|---|---|---|
| Credencial + transporte | `services/ai/settings.py` | Lazy load de `.env.ai`, providers info |
| Transporte HTTP | `services/ai/vyce_client.py` | POST JSON com curl UA, retries (429/5xx), circuit breaker, budget diário |
| Prompt v1 | `services/ict/prompts/review_v1.py` | System prompt §7.1, contract v1, enums VERDICTS/CONVICTIONS |
| Payload + validação | `services/ict/review_payload.py` | Builder §7.2, validação estrita §3.4, hash de input |
| Reviewer processo | `services/ict/ai_reviewer.py` | Candidatos, cache, validação, shadow storage, status |
| Storage | `services/storage/sqlite_store.py` | Migração 4, tabela `ict_ai_reviews` + accessors |
| API | `api/main.py` | `/api/ict/ai/status`, `/api/ict/ai/reviews`, `POST /api/ict/ai/review/{idea_id}`; `_idea_view` embeda `ai_review` |

## Transporte (`vyce_client.py`)

- **User-Agent:** `curl/8.5.0` (a edge rejeita o UA padrão do Python — Cloudflare 1010)
- **Retries:** 2 tentativas com backoff (2s, 6s) para 429/500/502/503/504/timeout/empty
- **Circuit breaker:** após 5 falhas consecutativas, o client pára por 900s
- **Budget diário:** 300 chamadas (compartilhado entre worker e on-demand)
- **Budget horário:** 12 chamadas/hora
- **Cache:** por `input_hash` (SHA-256 do payload) — o mesmo input nunca paga duas vezes

## Payload (`review_payload.py`)

O payload `ict-review-input-v1` contém apenas o que o motor mediu:

- `idea_id`, `symbol`, `asset_class` (fx/metais/indices/energia/cripto)
- `levels` (entry, stop, zone_top/bottom, confirmation, targets)
- `structure` (MSS type, displacement)
- `sweep` (pool, class, wick ATR, raid bars)
- `location` (leg_pct, side, in_ote)
- `htf` (h4_bias, h4_leg_side)
- `liquidity` (opposing, beyond_stop)
- `stats.similar` (n, win_2r, ci95, exp_r) — usado só se n ≥ 30
- Checklist binário (htf_aligned, htf_liquidity_swept, etc.)

## Validação estrita (§3.4)

- Enums fechados: `verdict ∈ {operar, aguardar, descartar}`, `conviction ∈ {alta, media, baixa}`
- 1–3 razões, até 3 riscos, cada uma citando paths que existem no payload
- **Novo:** cada número escrito em `wait_for`, `invalidation`, `target` deve existir no payload (±1 tick)
- Summary: 1–60 palavras
- Reply inválido → retry uma vez com os erros descritos, depois `status=invalid`

## Reviewer (`ai_reviewer.py`)

- **Ciclo:** `run_cycle(limit=5)` — revisa candidatos uma vez por minuto
- **Candidatos:** ideias `source="live"`, estados `armada/na_zona`, tier ≥ watch ou prob > 0.5
- **Cache:** por `input_hash` — hit retorna imediatamente sem chamar a API
- **Retry:** reply inválido → retry com mensagens de erro (plan §3.4)
- **Shadow:** reviews nunca filtram/reordenam (`ICT_AI_GATE=false`)
- **Status:** publica `ict_ai_reviewer_status` no SQLite (state, provider, budget, breaker, stats)

## Modo Sombra (§3.5)

```
ICT_AI_GATE=false (padrão) → opinião visível, mas não filtra nada
```

O gate só ativa quando:

1. ≥ 100 revisões rotuladas (ideas resolvidas: `outcome ∈ {alvo, stop}`)
2. `exp_r(operar) > exp_r(aguardar/descartar)` com IC95 positivo

Enquanto isso, o `gate_ready` no status é `false`.

## Testes

- **Offline (226 testes):** `tests/test_ict_ai_reviewer.py`, `tests/test_ict_ai_api.py`
- **Smoke live:** `tests/test_ict_ai_smoke.py` (skipped offline, executa 1 chamada real quando a chave está configurada)
- **Edgefinder unificado:** `edgefinder-clone/tests/test_ai_commentary.py` (19 testes)

```bash
# Offline
py -m pytest tests/test_ict_ai_reviewer.py tests/test_ict_ai_api.py -v

# Smoke (necessita .env.ai com chave real)
py -m pytest tests/test_ict_ai_smoke.py -v
```

## Configuração do Sistema

```python
# config.py
ICT_AI_ENABLED = os.getenv("ICT_AI_ENABLED", "true")    # master switch
ICT_AI_MAX_REVIEWS_PER_DAY = 300                         # daily budget
ICT_AI_MAX_PER_HOUR = 12                                 # hourly cap
ICT_AI_GATE = os.getenv("ICT_AI_GATE", "false")          # shadow mode
ICT_AI_MIN_SCORE = 55                                    # tier >= watch
ICT_AI_CANDIDATE_STATES = ["armada", "na_zona"]
ICT_AI_CIRCUIT_THRESHOLD = 5                             # breaker failures
ICT_AI_CIRCUIT_COOLDOWN = 900                           # breaker cooldown (s)
ICT_AI_POLL_SECONDS = 60                                # cycle interval
```

## Execução

```bash
# Worker separado (auto-start no run_dashboard.bat)
py -u -m services.ict.ai_reviewer     # log: logs/ict_ai.log

# Single process mode (para debug)
py -m services.ict.ai_reviewer --once
```