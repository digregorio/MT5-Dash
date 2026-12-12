# Round 2 — Itens restantes implementados (2026-09-27)

> **Reconciliação (2026-12-10):** `integrated/historical`. Resultados e contagens são fotografias de 27/09, não validação atual. Consulte [STATUS](../STATUS.md) e [DECISIONS](../DECISIONS.md); preservar a lista de itens deliberadamente não criados.

Complemento ao `docs/history/AUDIT_AND_IMPLEMENTATION_PLAN.md`. Todos os itens marcados como "ficou p/ próxima" foram implementados e verificados.

## 1. Job dedicado do calendário + backoff (D1-final)
- `services/economic_calendar_service.py`: `_consecutive_failures/_next_retry_at`, `backoff_delay_seconds()` 1h→6h→24h, nativo MT5 via bulk 2s, `get_cache_info()` expõe `consecutive_failures/next_retry_in_seconds/backoff_delay_seconds`.
- Novo `jobs/calendar_refresh.py`: `--once` (TTL-gated) e `--loop` (6h+jitter, MT5-free). Verificado: `--once` → `ok=True provider=forexfactory events=106`.
- `run_dashboard.bat`: inicia "Calendar Refresh" em `logs\calendar.log`. Hot loop de 60s (`notification_service`) já usava `ensure_fresh_async(mt5_service=None)`.

## 2. Fila MT5 dual priority (D1-final)
- `services/mt5_service.py`: `_mt5_queue` (high) + `_mt5_bulk_queue` (bulk, cap 50 com shed + `bulk_dropped`), `run_serialized(..., priority="high"|"bulk")`, loop drena high primeiro, `queue_depths()`.
- Roteado p/ bulk: `_get_rates` (6s), `_get_ticks` (4s), `GET_ASSETS`, nativo do calendário, `history_deals_get`. Safety/poll/close mantêm high.
- `operational_runtime.snapshot()` publica `mt5_queues`. Compat: `TypeError` fallback p/ doubles de teste sem `priority`.

## 3. SYNC_HISTORY async (D4-final)
- `POST /api/trade-history/sync` default async → `{status:queued, job_id, poll}`; `?wait=true` preserva legado bloqueante.
- Novo `GET /api/trade-history/sync/{job_id}` poll via `bridge.read_result`.
- `src/pages/Analysis.jsx`: confirmação → enfileira → poll 3s×40 sem travar a página + banner de progresso.

## 4. Carry com vol realizada + Volatility Regime (E1-final/E3)
- `enrichment_service._realized_vol_annualized()`: 20d/60d anualizada de `daily_sample` (provider primeiro, fonte por linha).
- `get_carry_scanner()`: `vol_20d_pct/vol_source/carry_per_vol` reais, sort preservado por `carry_pct` (compat teste), `retrieved_at=now`, `vol_realized_live`.
- Novo `get_volatility_regime(top)`: ranking 66 ativos por vol 20d, tertis `elevated/normal/low`, `vol_ratio_20_60`.
- Schemas: `CarryRow` (+3 opcionais), `CarryScannerResponse.vol_realized_live`, novas `VolatilityRegimeRow/Response`; rota `GET /api/volatility-regime`; páginas `vol-regime` + `carry-detail` (ReportDataPage genérica).

## 5. Limiter não-bloqueante (E1-final)
- `providers/twelvedata.RateLimiter.wait_time()` + `acquire(blocking)`; `blocking=False` levanta `rate_limited` em vez de dormir no request.
- `TwelveDataAdapter.fetch(..., blocking=True)` repassa; `market_data_service.fetch_live_snapshot/fetch_intraday_snapshot(blocking=False)` no request, jobs passam `True`. Fallback `TypeError` p/ FakeProviders de teste.

## QA
- Dash: `53 passed` + `vite build` OK.
- Edgefinder: `phase3+phase5 (39)` OK; `top_setups/carry/vol/heatmap/releases/limiter (28)` OK; `vite build` OK.
- Não criado de propósito (sem fonte licenciada): Walls por strike, AAII, Retail Sentiment, AI News, Geopolítico, BTC/GOLD ratio, Credit Spreads, GDP Forecast próprio, Eco Strength/Surprise próprios.
